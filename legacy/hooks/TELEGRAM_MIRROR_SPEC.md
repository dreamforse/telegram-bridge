# telegram_mirror.py — implementation spec v2.0 (historical)

> **Historical document, not a description of the current code.** It was written before the mirror moved to
> `sendRichMessage` and was not updated. Where it differs from `telegram_mirror.py`, the code is right. It is kept
> because comments in the code refer to its section numbers. Paths, ids and names in it are placeholders.

Single-file, **Python 3.14 stdlib-only** Claude Code Stop hook at
`C:\Users\user\.claude\hooks\telegram_mirror.py`.
Mirrors the assistant's final text of every finished main-conversation turn to Telegram chat `111111111`
(bot @example_bot) through the mandatory local proxy `http://127.0.0.1:10809`, rendered as Telegram HTML.

---

## 0. Non-negotiable invariants (violating any = failed implementation)

1. **Hook mode ALWAYS exits 0.** The entire hook path is wrapped in `try/except BaseException` (catches stray `SystemExit` too); the only way out is a final `sys.exit(0)`. Exit 2 would block Claude from stopping; any other non-zero shows a visible "Stop hook error" — both forbidden.
2. **Hook mode prints NOTHING to stdout or stderr.** First statement in hook mode: `sys.stdout = io.StringIO(); sys.stderr = io.StringIO()` (null sinks) so accidental prints can never be parsed as hook-JSON by Claude Code (malformed async-hook stdout crashed sessions before v2.1.202).
3. **The bot token NEVER appears** in stdout, stderr, log, state, spool, or exception text. Every string that reaches the log passes `redact()` (§12) — *including* `repr(exception)`: urllib errors embed the request URL containing `/bot<token>/`, the #1 leak vector.
4. **Never double-post** (per-block uuid ledger + lock serialization + manual-MCP-reply dedup).
5. **Never lose a turn silently**: HTML rejected → plain-text resend of the same chunk; network dead → token-free spool file + ERROR log; transcript unreadable → gated `last_assistant_message` fallback.
6. **No network in `--dry-run` / `--selftest`** (sender is injectable; selftest additionally monkeypatches `socket.socket` to raise). Live sends only in hook mode and `--demo`.
7. All hard-coded paths are Windows `C:\...` raw strings. Any path from stdin passes `os.path.expanduser()` and MSYS normalization (`^/([A-Za-z])/` → `X:\`) before `open()`.
8. The script never touches `settings.json` (orchestrator registers the hook, §13).

---

## 1. Files & constants

```python
CHANNEL_DIR = r"C:\Users\user\.claude\channels\ozon-bridge"
ENV_PATH    = CHANNEL_DIR + r"\.env"          # TELEGRAM_BOT_TOKEN, TELEGRAM_PROXY, MIRROR_* keys
ACCESS_PATH = CHANNEL_DIR + r"\access.json"   # chat_id fallback = allowFrom[0]; NEVER read 'pending' (foreign id!)
KILL_SWITCH = CHANNEL_DIR + r"\mirror.off"    # existence disables the mirror instantly

HOOKS_DIR   = r"C:\Users\user\.claude\hooks" # os.makedirs(exist_ok=True) at startup — dir does NOT exist yet
LOG_PATH    = HOOKS_DIR + r"\telegram_mirror.log"          # rotate at 1 MB -> .log.1 (one generation)
STATE_PATH  = HOOKS_DIR + r"\telegram_mirror.state.json"   # idempotency ledger
LOCK_PATH   = HOOKS_DIR + r"\telegram_mirror.lock"         # O_CREAT|O_EXCL lock file
SPOOL_PATH  = HOOKS_DIR + r"\telegram_mirror.failed.jsonl" # undelivered payloads (token-free), manual replay

# GATE: the transcript JSONL serializes the channel tag with an ESCAPED quote:
#   raw bytes contain   <channel source=\"plugin:ozon-bridge:ozon-bridge\" ...
# so the matchable byte pattern is:
GATE_SUBSTR   = b'<channel source=\\"plugin:'   # matches BOTH plugin:ozon-bridge AND historical plugin:telegram
# (a literal-quote pattern b'<channel source="plugin:...' would NEVER match — known Design-A bug)

API_URL_TMPL  = "https://api.telegram.org/bot{token}/sendMessage"
LIMIT_RAW     = 3900   # UTF-16 units of RAW html per chunk; raw >= visible => visible < 4096 guaranteed
SUFFIX_RESERVE= 24     # reserved for "\n\n<i>(k/N)</i>"
MAX_CHUNKS    = 12     # config-overridable; beyond -> truncation notice
MAX_ENTITIES  = 90     # opening-tag count per chunk (MTProto caps ~100 server-side)
HTTP_TIMEOUT  = 10     # seconds per request
RETRIES       = 2      # network retries per chunk, backoff 1 s then 3 s
PACING_S      = 1.05   # sleep between chunks (Telegram: 1 msg/s per chat)
DEADLINE_S    = 45.0   # wall-clock budget; checked before every network attempt & between chunks.
                       # MUST stay <= (registered hook timeout − ~15 s): the ledger is written AFTER
                       # deliver() returns, so if the hook process is killed at the deadline the
                       # delivered chunks go unrecorded and the next Stop re-fires them (double-post).
                       # 45 s is safe under both the spec'd timeout 90 (§13) and a legacy timeout 60.
PREFIX_MAX_U16= 64     # MIRROR_PREFIX cap in ESCAPED u16 units; longer values truncated + WARN
                       # (chunks pack to 3876; an unbounded prefix pushed chunk 1 past 4096 → 400)
LOCK_WAIT_S   = 40     # poll 0.5 s; lock mtime older than 120 s = stale -> break it
TAIL_PARSE_CAP= 4000   # max JSONL lines parsed backwards from EOF
STATE_MAX_SESS= 20     # prune oldest sessions
STATE_MAX_KEYS= 300    # per-session ledger cap (FIFO)
SKIP_TEXT_EXACT = "No response requested."
MANUAL_REPLY_RE = r"^mcp__plugin_(?:ozon-bridge|telegram)_(?:ozon-bridge|telegram)__(?:reply|edit_message)$"
                  # react / download_attachment intentionally NOT matched
```

Universal helper: `u16len(s) = len(s.encode('utf-16-le')) // 2` — Telegram counts UTF-16 code units
(Cyrillic = 1, emoji/astral = 2). Every hard split iterates Python chars accumulating u16 widths, which makes
splitting inside a surrogate pair structurally impossible. **Never budget with Python `len()`.**

---

## 2. CLI contract

```
python telegram_mirror.py                       # hook mode: stdin = Stop-hook JSON; silent; ALWAYS exit 0
python telegram_mirror.py --dry-run             # full pipeline, sender prints chunks; stdin = same JSON
python telegram_mirror.py --dry-run --transcript C:\path\x.jsonl
                                                # extraction+render on an arbitrary file (synthesizes a stdin
                                                #   dict {"transcript_path":..., "session_id":"dry"})
python telegram_mirror.py --dry-run --all-turns --transcript X
                                                # whole-file replay: per-turn mirror/skip(reason) + totals;
                                                #   on the FROZEN fixture hooks\fixtures\transcript_snapshot.jsonl
                                                #   must reproduce EXACTLY 566/396/170 (max_chars 3287);
                                                #   on the LIVE (growing) transcript only bounds apply:
                                                #   total>=566, mirror>=395, skip>=169 (the -1 slack: ONLY
                                                #   the last in-flight turn may flip mirror<->skip as blocks
                                                #   append) — never pin exact counts against a live file
python telegram_mirror.py --dry-run --stdin-file C:\path\hook.json   # replay a captured stdin payload
python telegram_mirror.py --render FILE.md      # render arbitrary markdown -> print chunks (converter debug)
python telegram_mirror.py --demo                # LIVE send of DEMO_MD (§18) — the one sanctioned network use
                                                #   outside hook mode; orchestrator runs it once
python telegram_mirror.py --demo --dry-run      # print DEMO chunks, no network
python telegram_mirror.py --selftest            # embedded unittest suite, zero network (socket guard);
                                                #   exit 1 on failure is ALLOWED (never runs under the hook)
```

Mode detection: any argv flag → CLI mode; no argv → hook mode. CLI modes first call
`sys.stdout.reconfigure(encoding="utf-8", errors="replace")` (console is cp1251); hook mode nulls stdout instead.

---

## 3. Hook-mode pipeline (top-level `run(payload, send_func, dry=False) -> str` — returns a decision string for log/tests)

```
 1. read stdin bytes -> decode utf-8/replace -> json.loads       (fail => log WARN, return "bad-stdin")
 2. guards: hook_event_name not in (None,"Stop") => return; "agent_id" in payload => return "subagent"
    (stop_hook_active / background_tasks / session_crons / prompt_id / effort: OPTIONAL, ignored —
     we never block, so no loop risk; fields are version-dependent v2.1.145+/196+)
 3. kill-switch: os.path.exists(KILL_SWITCH) => return "kill-switch"
 4. load .env (§4). MIRROR_ENABLED in ("0","false","off") => return. No token => log ERROR, return
 5. resolve chat_id: MIRROR_CHAT_ID or access.json allowFrom[0]; validate re.fullmatch(r"-?\d+", chat_id);
    fail => log ERROR, return
 6. transcript_path: expanduser(); MSYS normalize; if missing/unreadable => FALLBACK path (§11)
 7. read transcript ONCE: raw = open(path,"rb").read()           (~0.12 s for 168 MB; reused for gate AND parse)
 8. gate: GATE_SUBSTR not in raw => return "gate-no-channel"     (log DEBUG)
 9. extract turn (§6) => (text_md, block_keys) | skip(reason) => return on skip
10. acquire lock (§7); RE-load state under lock; drop the longest ledger-known PREFIX of block_keys;
    all known => release, return "idempotent"; else text_md = concatenation of the remaining NEW blocks only
    (delivers appended text when a /goal-style stop-hook loop extends the same turn)
11. render markdown -> HTML blocks (§8) -> chunks (§9); empty visible text => release, return "empty-render"
12. deliver chunks (§10): pacing, retries, plain-text fallback, deadline
13. if >=1 chunk delivered: append the delivered block_keys to ledger, atomic-write state;
    spool any undelivered remainder. if 0 delivered: spool ALL, log ERROR, do NOT mark
14. release lock (finally); one INFO summary line:
    sid=00000000 decision=mirror blocks=2 chars=1226 chunks=1 sent=1 ms=1840
```

---

## 4. Config loading

Own `.env` parser (~15 lines): read `ENV_PATH` as utf-8-sig; per line: strip; skip empty/`#`; split on first
`=`; strip whitespace and one layer of matching `'`/`"` quotes from the value.

| key | required | semantics |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | yes | missing/empty → log ERROR `config: no token`, return. Register with `redact()` immediately |
| `TELEGRAM_PROXY` | expected (`http://127.0.0.1:10809`) | absent → log WARN, attempt direct anyway (api.telegram.org is blocked from this machine → it fails into spool+ERROR, which is the correct *loud* failure) |
| `MIRROR_CHAT_ID` | no | fallback `str(json.load(ACCESS_PATH)["allowFrom"][0])` = `111111111`. NEVER `pending` (contains a foreign user id 2222222222) |
| `MIRROR_ENABLED` | no | `"0"/"false"/"off"` case-insensitive → disabled |
| `MIRROR_PREFIX` | no | optional string prepended as its own first line of chunk 1; **capped at `PREFIX_MAX_U16`=64 escaped u16 units** (truncated + WARN) — chunks pack to 3876 units, so an unbounded prefix would push chunk 1 past 4096 |
| `MIRROR_MAX_CHUNKS` | no | int override of MAX_CHUNKS |
| `MIRROR_FORCE` | no | `"1"` → allow the ungated fallback path (§11) |

The token is never passed via argv or env to children (there are no children).

---

## 5. Gate

Single byte-substring scan of the already-read `raw`: `GATE_SUBSTR in raw` (§1). This matches the
JSON-escaped serialization of any `<channel source="plugin:…">` line — i.e. the session has actually
received ≥1 Telegram channel message, under either the current `plugin:ozon-bridge` or the historical
`plugin:telegram` name. Full-file scan on 167.8 MB ≈ 0.11 s. Console-only sessions are never mirrored.

---

## 6. Extraction (validated on the frozen snapshot 2026-07-07: 566 real turns → 396 mirror / 170 skip; original research baseline was 560/391/169 on an earlier state of the same file)

Parse lazily **from the end**: `raw.split(b"\n")`, iterate reversed, at most `TAIL_PARSE_CAP` lines,
`json.loads` per line inside try/except (malformed line → skip + count; >50 bad → WARN). Accumulate assistant
lines into a reversed buffer until the first (= chronologically last) **real user** line is found; reverse the
buffer. Typical scan < 300 lines. No real-user line within the cap → `skip("no-user-line-in-tail")`.

### 6.1 `is_real_user(o)` — exact predicate (ORDER MATTERS)

```python
o.get("type") == "user" and not o.get("isSidechain")
and content has NO {"type":"tool_result"} block  (equivalently: "toolUseResult" not in o)
and:
  s = content-as-string   # content may be str OR list of text blocks -> join .text fields
  if o.get("origin",{}).get("kind") == "channel" or "<channel " in s:  True
      # CRITICAL: checked BEFORE isMeta — Telegram channel lines carry isMeta:true;
      # a naive isMeta filter silently kills the mirror in Telegram-driven sessions
  elif o.get("isMeta"): False
  elif "<task-notification>" in s or "<command-name>" in s or "<local-command-stdout>" in s: False
      # local-command lines have isMeta:false — content check is REQUIRED
  elif re.sub(r"<system-reminder>.*?</system-reminder>", "", s, flags=re.S).strip() == "": False
  else: True    # typed human input or "[Request interrupted by user]"
```

Bookkeeping line types (`last-prompt`, `ai-title`, `mode`, `permission-mode`, `queue-operation`,
`file-history-snapshot`, `attachment`, `system`) never match (`type != "user"`); never assume they carry
`uuid`/`message`.

### 6.2 Turn assembly & trailing-text walk

Keep only lines with `type=="assistant" and not isSidechain and not isApiErrorMessage`; flatten
`message.content` blocks in order, tagging each with key `f'{line["uuid"]}#{block_index}'`.
If a line has **no `uuid`** (theoretical hardening — real transcripts always carry one), the key is derived
from a content hash instead: `"h" + sha256(block_text)[:12] + "#idx"` — a shared literal `"?"` would collide
across turns and silently mark a later turn as already-delivered.

```
trail = []
for b in reversed(blocks):
    if b["type"] == "thinking": continue          # skip thinking
    if b["type"] == "text":     trail.insert(0, b); continue
    break        # ANY other block (tool_use, fallback, unknown) ends the walk
text = "\n\n".join(t.text for t in trail if t.text.strip()); normalize \r\n -> \n; strip()
```

Because the walk stops at any `tool_use`, a turn that **ends** with a manual `ozon-bridge reply` is
automatically skipped (no double-post); text *after* a manual reply mirrors only the delta
(observed-correct `mirror+after-manual`).

### 6.3 Skip rules (in order, each logged with its reason)

1. `no-trailing-text` — empty trail (covers turn-final manual replies AND rapid-fire channel turns with zero assistant lines between user lines — only the LAST turn is ever considered).
2. `compact-summary` — last-user line has `isCompactSummary:true`, or `text == SKIP_TEXT_EXACT`.
3. `manual-duplicate` — among the turn's `tool_use` blocks find names matching `MANUAL_REPLY_RE` (fullmatch); take the LAST one's input text; if `norm(trail_text) == norm(manual)` or `norm(trail_text)` is a substring of `norm(manual)` (`norm` = `" ".join(s.split())`) → skip.
4. `idempotent` — §3 step 10 (per-block ledger).

---

## 7. State & concurrency

State schema (atomic write: same-dir `.tmp` + `os.replace`):
```json
{"v":1,"sessions":{"<session_id>":{"keys":["<line-uuid>#<idx>","fb:<hash>", "..."],"ts":1730000000}}}
```
Corrupt/missing state → treat as `{}`, log WARN (worst case: one duplicate message). Prune: keep ≤
`STATE_MAX_SESS` sessions (newest `ts`), ≤ `STATE_MAX_KEYS` keys per session (FIFO).

Lock: `os.open(LOCK_PATH, O_CREAT|O_EXCL|O_WRONLY)`, write `pid ts`, close. On `FileExistsError`:
lock mtime older than 120 s → delete + retake (stale, crashed run); else poll 0.5 s up to `LOCK_WAIT_S`;
on timeout log WARN and **proceed anyway** — the ledger still prevents double-posts, and proceeding cannot
drop a *newer* turn (exiting could). Release (`os.remove`) in `finally` **only if this invocation actually
acquired the lock** (`owned = acquire_lock()`): a run that proceeded after a wait-timeout must NOT delete
the still-running holder's live lock (that would de-serialize the holder and reopen a double-post window);
crashed holders are handled by the 120 s stale-mtime rule, not by unowned removal. The global lock also
serializes sends across concurrent sessions — free rate-limit compliance.

---

## 8. Renderer: GFM → Telegram HTML

### 8.0 Legal Telegram HTML (exhaustive — anything else 400s the WHOLE message)

`<b> <strong> <i> <em> <u> <ins> <s> <strike> <del> <span class="tg-spoiler"> <tg-spoiler> <a href>
<code> <pre> <pre><code class="language-X"> <blockquote> <blockquote expandable>`.
No `<br>` (use `\n`), no `<p>/<ul>/<li>/<hN>/<hr>/<table>/<img>`.
Escapes: only `& < >` → `&amp; &lt; &gt;` — uniformly, INCLUDING inside code/pre bodies; `&quot;` in
attribute values; **no other named entities** (`&nbsp;`/`&mdash;` → 400); numeric entities OK.
Nesting: b/i/u/s/spoiler nest freely with each other and inside `<a>`; **nothing nests inside `code`/`pre`,
and `code`/`pre` may not sit inside b/i/u/s/spoiler**; blockquotes never nest; standalone `<code>` takes no
class (language only as `<pre><code class="language-X">`).

Escape helpers: `esc(s) = s.replace('&','&amp;').replace('<','&lt;').replace('>','&gt;')`;
`esc_attr` additionally `"` → `&quot;`. **Every** text fragment is emitted through exactly one of them; tags
are concatenated only around already-escaped content — double-escaping is structurally impossible.

### 8.1 Pipeline

```
normalize(text)   # \r\n|\r -> \n; strip control chars [\x00-\x08\x0b\x0c\x0e-\x1f] (placeholders use \x02/\x03);
                  # collapse 3+ consecutive \n to 2 (max one blank line)
blocks = parse_blocks(text)              # 8.2 line-oriented state machine
html   = [render_block(b) for b in blocks]   # list of Block{html, kind, pre_lang}
                  # kind ∈ {para, heading, pre, quote, list, table_pre, table_cards, hr}
```

### 8.2 Block grammar (priority order, exact rules)

1. **Fenced code**: open ``^( {0,3})(`{3,}|~{3,})[ \t]*([^`\s]*)`` — remember fence char + length; close = line with same char, `>=` length, only whitespace after. Body stored verbatim (nested shorter fences survive). Unclosed at EOF → auto-close.
2. **ATX heading**: `^(#{1,6})\s+(.*?)\s*#*\s*$`.
3. **Setext**: paragraph line + `^=+\s*$` → h1; + `^-{3,}\s*$` → h2 only if the previous line is a plain paragraph line (not list item / table row) — otherwise the dashes are hr/table-delimiter.
4. **HR**: `^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$`.
5. **Blockquote**: consecutive `^ {0,3}>\s?(.*)$`; content re-parsed recursively (headings/lists/fences inside quotes work); `>>` depth recorded.
6. **Table**: a `|`-line whose NEXT line matches `^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$` (single-dash cells `|-|` are valid GFM; the cell-count-equality check against the header row is the guard against false positives); consume subsequent `|` rows. Cells: split on `|` not preceded by `\`; trim; unescape `\|`.
7. **List item**: bullet `^(\s*)([-*+])\s+(.*)$`, ordered `^(\s*)(\d{1,9})[.)]\s+(.*)$`; task prefix `^\[( |x|X)\]\s+` on item text. Depth = `len(indent)//2` (cap 5). Continuation lines indented ≥ marker width join the item; a fence inside an item is parsed as a fence (emitted as sibling `pre`).
8. **Paragraph**: everything else; single `\n` inside a paragraph is PRESERVED (assistant line breaks are deliberate — no re-wrapping).

### 8.3 Mapping table (normative)

| GFM | Telegram HTML |
|---|---|
| `# H1` | `<b><u>{inline}</u></b>` — blank line forced before & after |
| `## H2` | `<b>{inline}</b>` — blank line before |
| `### H3` | `<b><i>{inline}</i></b>` |
| `####`–`######` | `<i><u>{inline}</u></i>` |
| `**b**` / `__b__` | `<b>…</b>` |
| `*i*` / `_i_` | `<i>…</i>` (word-bounded `_` protects snake_case) |
| `***bi***` | `<b><i>…</i></b>` (matched BEFORE `**`) |
| `~~s~~` | `<s>…</s>` |
| `\|\|spoiler\|\|` | `<span class="tg-spoiler">…</span>` |
| `` `code` `` | `<code>esc(code)</code>` (no inner markdown, ever) |
| ```` ```lang ```` fence | `<pre><code class="language-{lang}">esc(body)</code></pre>`; no/invalid lang → `<pre>esc(body)</pre>` |
| `[t](u)` | `<a href="{esc_attr(u)}">{inline, code demoted}</a>` |
| `![alt](u)` | `<a href="{esc_attr(u)}">🖼 {esc(alt or "изображение")}</a>` |
| bare `https?://…` | **left as escaped plain text** — Telegram's server auto-adds url entities, previews disabled anyway; removes a whole class of escaping bugs |
| `<https://…>` autolink | angle brackets dropped → bare URL plain text (else `&lt;` artifacts) |
| `- item` | `{indent}{glyph} {inline}` — glyphs by depth `•` `◦` `▪` `‣` (cycle); indent = 3 spaces × depth |
| `1. item` | `{indent}{n}. {inline}` — **renumbered sequentially per level** (fixes markdown "1. 1. 1.") |
| `- [ ]` / `- [x]` | `☐ {inline}` / `☑ {inline}` (U+2610/U+2611 replace the bullet glyph) |
| `> quote` | `<blockquote>{rendered}</blockquote>`; **expandable** if visible content > 400 u16 units OR > 5 lines |
| nested `>>` | flattened into ONE blockquote; extra depth prefixed `» ` (Telegram cannot nest quotes) |
| `---`/`***`/`___` hr | `──────────` (10 × U+2500) as its own paragraph |
| table | §8.5 — aligned `<pre>` when narrow, key-value cards when wide |
| `path/file.py:123` refs | `<code>{esc(ref)}</code>` (§8.4 step 7) |
| 3+ blank lines | 1 blank line |
| emoji / RU text | pass through untouched |
| raw HTML / `&nbsp;` in source | neutralized by `esc()` → displayed literally; never forwarded as tags/entities |

Language class sanitation: token must match `[A-Za-z0-9_+#.-]{1,32}`; lowercase; alias map
`{py:python, py3:python, js:javascript, ts:typescript, tsx:typescript, sh:bash, shell:bash, zsh:bash,
yml:yaml, "c++":cpp, "c#":csharp, ps1:powershell, ps:powershell, dockerfile:docker}`; failure → bare `<pre>`.

### 8.4 Inline engine (paragraphs, headings, list items, quote lines, table cells — NEVER code bodies)

Placeholders `\x02c{n}\x03` / `\x02l{n}\x03` (control chars pre-stripped from input ⇒ collision-free).
Order is load-bearing:

1. **Code spans out first**: `` (?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`) `` (non-greedy, single paragraph); double-backtick spans supported; trim one space per CommonMark. → placeholder.
2. **Images** `![alt](url)` → placeholder.
3. **Links** `[text](url "title"?)` — destination via a **balanced-paren scanner** (GFM allows `(…)` in URLs): from `(`, depth counter, stop at depth-0 `)` or whitespace; optional `"title"` dropped. Link text rendered with styles (step 6) but **code demoted to plain** (code may not nest in `<a>` reliably). → placeholder.
4. *(bare URLs intentionally not wrapped — see mapping table; `<url>` autolinks unwrapped to bare text here.)*
5. **`esc()`** the remaining text.
6. **Emphasis** on the escaped text (markers `* _ ~ |` unaffected by escaping), longest-first:
   - `\*\*\*(?=\S)(.+?)(?<=\S)\*\*\*` → `<b><i>\1</i></b>`
   - `\*\*(?=\S)(.+?)(?<=\S)\*\*` and `(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)` → `<b>…</b>`
   - `(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])` → `<i>…</i>`
   - `(?<![\w_])_(?=\S)(.+?)(?<=\S)_(?![\w_])` → `<i>…</i>`
   - `~~(?=\S)(.+?)(?<=\S)~~` → `<s>…</s>`;  `\|\|(?=\S)(.+?)(?<=\S)\|\|` → `<span class="tg-spoiler">…</span>`
   - Unbalanced markers simply don't match → stay literal (correct).
7. **file:line refs** (plain text only — placeholders shield URLs/code): pattern
   `` (?<![\w`"/\\])((?:[A-Za-z]:\\|~[/\\]|\.{0,2}/)?[\w.\- \\/]*?[\w-]+\.(?:py|pyw|js|mjs|ts|tsx|jsx|json|jsonl|md|rs|go|java|kt|c|h|cpp|hpp|cs|rb|php|sh|bash|ps1|psm1|bat|yml|yaml|toml|ini|cfg|conf|env|css|scss|html|xml|sql|txt|log|lock)(?::\d+(?::\d+)?)?)(?![\w.]) `` — wrap in `<code>` **only if** the match contains a path separator OR a `:line` suffix (bare `setup.py` mid-sentence stays plain); skip matches containing `://`.
8. **Restore placeholders**: links as `<a href="…">…</a>`; code as `<code>esc(raw)</code>` — **except inside headings/emphasis context**, where code restores as plain `esc(raw)` (Telegram forbids code inside b/i/u/s; visual hierarchy wins, inner tag dropped).

### 8.5 Tables — two-mode strategy

`dwidth(s)`: per-char display width; CJK/fullwidth/emoji ranges (U+1100–115F, U+2E80–A4CF, U+AC00–D7A3,
U+F900–FAFF, U+FE30–FE4F, U+FF00–FF60, U+FFE0–FFE6, U+2600–27BF, U+1F300–1FAFF) count 2, else 1.
Cells first reduced via `plain_inline()` (inline pipeline emitting no tags: code→bare, links→text,
emphasis markers dropped).

**Narrow mode** (`ncols ≤ 4` AND Σcolwidth + 2·(ncols−1) ≤ 42 AND all cells single-line): aligned monospace
inside `<pre>`: header row, `─`×total rule, data rows; gap 2 spaces; alignment from the delimiter row
(`---:` right, `:--:` center, else left); padding computed with `dwidth` so RU/emoji columns stay aligned;
whole body `esc()`-ed (pre cannot contain entities).

**Wide mode** (anything else): key-value cards, first column = record title:
`<b>{row.col1 inline}</b>` then `{hdr}: {cell inline}` lines; empty cells omitted; rows separated by one blank
line; **> 4 data rows → all cards wrapped in one `<blockquote expandable>`** (collapsed data wall).

### 8.6 Blockquotes & lists

- Fence inside a markdown quote: close the blockquote, emit `<pre>` as a sibling, reopen a new blockquote for the remainder (pre-inside-blockquote unreliable; quotes must not nest).
- List continuation paragraphs emit as their own lines indented to the item's text column; fences/tables inside items emit as sibling blocks. Mixed ordered/bullet nesting supported; task glyph overrides bullet.

### 8.7 Nesting sanitizer (final pass per block)

Tokenizer `re.split(r'(</?(?:b|i|u|s|a|code|pre|blockquote|span)[^>]*>)', html)` drives a stack scan;
on `<code>`/`<pre>` opening while inline-style tags are open → emit closes (reverse order), the code element,
then re-opens. Our HTML is well-formed by construction, so this is a safety net; the same tokenizer powers the
chunker's balance logic and the selftest validator.

---

## 9. Chunker (4096-safe, tag-balanced, fence-aware)

**Measure = `u16len(raw_html)`** — raw length ≥ visible length, so visible < 4096 is guaranteed with zero
tag-strip arithmetic (historical max turn = 3,287 chars; packing waste is irrelevant).

1. Greedy packing of whole Blocks joined by `\n\n` while `u16len ≤ LIMIT_RAW − SUFFIX_RESERVE` **and** opening-tag count (`<(b|i|u|s|a|code|pre|blockquote|span)\b`) ≤ `MAX_ENTITIES`.
2. Oversized single block — "oversized" means over EITHER budget: `u16len > limit` **or** entity count > `MAX_ENTITIES` (a block under the u16 limit but with >90 opening tags — e.g. 150 tiny links — must still split: Telegram silently drops formatting past ~100 entities per message):
   - **pre**: split *body* on line boundaries into groups so `open + group + close ≤ limit`; each group re-wrapped with the IDENTICAL `<pre><code class=…>`/`</code></pre>` (close-and-reopen across chunks — any other split 400s BOTH chunks). Single monster line → hard char-split by accumulated u16 width. (Pre parts carry ≤ 2 entities — the entity budget cannot bind here.)
   - **other blocks**: `split_other` loops while `u16len(rest) > limit OR entities(rest) > MAX_ENTITIES`; per-iteration cut point = min(u16-budget cut, entity-cap cut at MAX_ENTITIES−6). Cut preference: blank line → newline → sentence end (`. `, `! `, `? `) → space → hard cut. Compute the open-tag stack at the cut (tokenizer §8.7): (a) prefer cuts with empty stack; (b) else append missing closes in reverse order at the cut and reopen the same stack (with original attributes — `href`, `expandable`, `class`) at the next piece's start; (c) **never cut inside `<a>…</a>`** — move the cut before the anchor. If a hard cut would land inside a `<…>` token, move it back before `<`.
   - The packer never `push()`es an over-budget remainder blindly: if the last sub-piece still exceeds a budget it is re-split via `split_other` (final fall-through push only for guard-exhausted pathological input).
3. Suffix pass: if N > 1 append `\n\n<i>({k}/{N})</i>` to every chunk. `MIRROR_PREFIX` (if set) prepended as its own first line of chunk 1 — after truncation to `PREFIX_MAX_U16`=64 **escaped** u16 units (WARN logged; per-codepoint trim so `&`→`&amp;` expansion is counted and surrogate pairs can't split); worst-case chunk 1 = 3876 + 65 + 24 < 4096.
4. If N > MAX_CHUNKS: keep first MAX_CHUNKS−1, final chunk = `<i>⚠️ Ответ обрезан (лимит Telegram). Полный текст — в сессии Claude Code.</i>`.

**Invariants (property-tested):** every chunk `1 ≤ u16len(raw) ≤ 4000`; tokenizer-verified tag balance;
`<pre><code>` attrs identical across splits; stripped-tags visible text non-empty; concatenated visible text
== original modulo reopen tags/suffixes; entity count ≤ 90; no split inside `<a>` or a surrogate pair.

---

## 10. Delivery (stdlib urllib through the mandatory proxy)

```python
opener = urllib.request.build_opener(urllib.request.ProxyHandler(
    {"http": proxy, "https": proxy})) if proxy else urllib.request.build_opener()
# api.telegram.org is BLOCKED directly from this machine (RU) — the ProxyHandler is effectively mandatory.
body = urllib.parse.urlencode({
    "chat_id": chat_id, "text": chunk_html, "parse_mode": "HTML",
    "link_preview_options": '{"is_disabled":true}',   # legacy disable_web_page_preview REMOVED in Bot API 7.0
}).encode()
resp = opener.open(urllib.request.Request(API_URL_TMPL.format(token=token), data=body), timeout=HTTP_TIMEOUT)
```

Per chunk (deadline checked before every attempt; breach → spool remainder, log `deadline-abort`, stop):

1. Success = HTTP 200 + body `ok:true`; log `message_id` at INFO.
2. **400 with "can't parse entities"** → resend the SAME chunk **plain**: `strip_tags` (`<[^>]*>` → ""), unescape the 4 named + numeric entities, **no parse_mode**. Plain ≤ limit guaranteed (visible ≤ raw). Log the 400 description at WARN (its offsets are UTF-8 *bytes*, not UTF-16 units — for converter debugging). **The turn is never lost to a render bug.**
3. **400 "message is too long"** (shouldn't occur) → plain re-split at 2000 u16 units, send pieces.
4. **429** → sleep `min(parameters.retry_after, 15)`, one retry.
5. **401/403/404** (bad token / bot blocked) → log ERROR (redacted), no retry, spool this + remaining chunks, stop.
6. **URLError / timeout / ConnectionError / 5xx** → `RETRIES` retries, backoff 1 s then 3 s; final failure → spool this + remaining chunks, log ERROR, stop.
7. `time.sleep(PACING_S)` between chunks (1 msg/s per chat).

Spool record (JSONL append, **token-free**): `{"ts","session_id","chat_id","reason","html"}` — manual replay
only; no auto-flush (keeps ordering simple and the hook path minimal).
Ledger update: mark delivered block keys iff ≥1 chunk delivered (prevents duplicate re-sends of the delivered
part); undelivered remainder is spooled + logged — nothing silent.

Renderer crash safety net: if `render`/`chunk` raise, fall back to sending `esc(raw_text)` split plain at
2000 units, no tags; if that also fails → spool + log.

`--dry-run` injects a printing `send_func` (chunk index, u16len, entity count, full HTML) and never builds an
opener; `--demo` shares the live path.

---

## 11. Fallback path (transcript missing/unreadable or no real-user line in tail)

Use `payload["last_assistant_message"]` (strip; apply the same skip rules; empty → return). Idempotency key
`"fb:" + sha256(session_id + text)[:32]` in the same ledger. Two distinct triggers with different gating:

1. **Transcript missing/unreadable** — the channel gate could NOT run → mirror **only if `MIRROR_FORCE=1`**
   in .env; otherwise `skip("fallback-no-gate")` at INFO — prevents mirroring console-only sessions.
2. **`no-user-line-in-tail`** (tail exceeded `TAIL_PARSE_CAP`, e.g. a huge tool-use burst) — the transcript
   WAS readable and the channel gate **already passed** on it, which is stronger evidence than
   `MIRROR_FORCE`; `run()` routes this Skip into the fallback with `gate_ok=True`, **bypassing** the force
   gate (a plain skip here silently dropped a legitimate Telegram-session turn).

When the transcript IS readable and the tail parse succeeds, it is always authoritative
(`last_assistant_message` is never preferred: the transcript provides uuids + manual-reply dedup).

---

## 12. Logging & redaction

- Append UTF-8 to `LOG_PATH`, format `2026-07-07T12:00:01 INFO  msg`. Before append: size > 1 MB → `os.replace(LOG_PATH, LOG_PATH + ".1")`.
- `redact(s)`: replaces the token value and any `bot[^/\s]+/` URL fragment with `***TOKEN***`; applied INSIDE `log()` so no call site can leak — including `repr(exception)` (urllib errors embed the request URL).
- INFO: gate verdicts, skip reasons, chunk count + per-chunk u16len, message_ids, one summary line per run. Message content: ≤ 80-char single-line gist only, and only at DEBUG.
- Log writes wrapped in `try/except OSError: pass` — a locked/unwritable log must never break the hook.

---

## 13. settings.json registration (ORCHESTRATOR applies; the script NEVER touches settings)

```json
{
  "hooks": {
    "Stop": [
      {
        "hooks": [
          {
            "type": "command",
            "command": "python",
            "args": ["C:\\Users\\user\\.claude\\hooks\\telegram_mirror.py"],
            "timeout": 90,
            "async": true
          }
        ]
      }
    ]
  }
}
```

Rationale: **exec form** (`args` present) spawns `python.exe` directly — no Git Bash, no MSYS path mangling,
no profile stdout pollution; `.cmd`/`.bat` shims would not work, `python.exe` does. `async:true` → never
blocks the UI, cannot block/decide; print nothing (pre-v2.1.202 malformed async stdout crashed sessions).
Stop supports **no `matcher`** (silently ignored) and **no `if`** (a hook with `if` set never runs on Stop).
Register once (user file = project file on this box). Verify with `/hooks`; live settings edits are picked up
by the file watcher. **Timeout rule: hook timeout ≥ DEADLINE_S + ~15 s spool/ledger margin** — the ledger is
written only after `deliver()` returns, so killing the process exactly at the internal deadline loses the
delivered-chunk record and the next Stop double-posts. With DEADLINE_S=45 the spec'd timeout 90 gives ample
margin; a legacy `timeout: 60` registration is also tolerable (45 + worst-case in-flight ladder < 60+).

⚠️ **Known deployment deviation (found in review 2026-07-07):** settings.json currently registers the hook
as a shell-string `"command": "python \"C:\\...\\telegram_mirror.py\""` with `timeout: 60` — NOT the exec
form above. DEADLINE_S was lowered 60→45 in code to close the kill/ledger race under that registration, but
the orchestrator should still re-register per the JSON above (exec form + timeout 90) at next sign-off.

Orchestrator live sequence: 1) `--selftest` all green → 2) `--dry-run --all-turns --transcript
C:\Users\user\.claude\hooks\fixtures\transcript_snapshot.jsonl` reproduces EXACTLY 566/396/170
(the frozen fixture; on the live transcript expect only bounds ≥566/≥395/≥169 — it grows, and the last
in-flight turn may flip mirror↔skip as blocks append) →
3) `--demo`, visual check on a phone → 4) register hook → 5) say "test" in the session → exactly one
mirrored turn, no duplicate on the next turn.

---

## 14. Failure matrix

| Failure | Detection | Behavior | Owner-visible |
|---|---|---|---|
| stdin empty / not JSON | json error | log WARN, exit 0 | log |
| fired in subagent | `agent_id` present | exit 0 | — |
| kill-switch `mirror.off` | exists() | exit 0 | log INFO |
| `.env` missing / no token | config | log ERROR, exit 0 | log |
| chat_id unresolvable | access.json fail / regex | log ERROR, exit 0 | log |
| transcript missing | OSError | fallback §11 trigger 1 (MIRROR_FORCE-gated) | log |
| no real-user line in tail cap | extract Skip | fallback §11 trigger 2 (gate already passed → ungated) | log |
| malformed transcript lines | per-line json err | skip lines, count, continue | log (>50 → WARN) |
| gate substring absent | bytes scan | exit 0 | log DEBUG |
| proxy down / refused | URLError | 2 retries (1 s/3 s) → spool + ERROR | log + spool |
| proxy missing in .env | config | WARN + direct attempt → fails loudly into spool | log + spool |
| bad token / bot blocked | HTTP 401/403/404 | no retry, spool, ERROR (redacted) | log + spool |
| HTML rejected | 400 can't-parse | plain-text resend of same chunk — **delivery guaranteed** | WARN; msg arrives unformatted |
| message too long (miscount) | 400 too-long | plain re-split at 2000 units | plain parts |
| rate-limited | 429 retry_after | sleep ≤15 s, one retry | delayed part |
| deadline breach (>60 s) | monotonic check | spool remainder, log, exit 0 | `(k/N)` gap + spool |
| huge turn | chunk count > 12 | truncation notice chunk | notice in TG |
| state corrupt | JSONDecodeError | reset `{}`, WARN | worst case one duplicate |
| lock held | mtime fresh | wait ≤40 s → proceed (ledger guards) | log WARN |
| stale lock (crashed run) | mtime > 120 s | break, proceed | log |
| Stop re-fired same turn | ledger hit | skip, or send only NEW appended blocks | log DEBUG |
| rapid-fire user msgs | trail empty | skip `no-trailing-text` | log DEBUG |
| turn ends with manual MCP reply | tool_use stops walk | auto-skip | no double-post |
| final text == manual reply text | norm-compare | skip `manual-duplicate` | no double-post |
| compact-continuation turn | isCompactSummary / exact text | skip | log |
| renderer crash on exotic input | try/except | plain `esc(raw)` chunks, no tags; else spool | unformatted but delivered |
| log unwritable | OSError | swallowed | none |
| crash anywhere else | BaseException | log traceback (redacted), exit 0 | log |

---

## 15. Testing plan (all offline; `--selftest` = embedded `unittest`, socket guard active)

### 15.1 TestConverter — exact-output corpus (~35 cases)
1. Headings h1–h6 incl. inline markup + trailing `###` + setext `===`/`---` disambiguation.
2. Emphasis: `***x***`, `**a *b* c**`, `~~del~~`, `||спойлер||`; unbalanced `**x` stays literal; `snake_case_word` NOT italicized; `__b__`/`_i_` word-bounded.
3. Inline code with `&<>`; double-backtick `` ``a`b`` ``; code inside heading/bold demoted to plain (nesting rule).
4. Fences: python-tagged; no-lang; **nested fences** (4-backtick outer, 3-backtick inner intact); unclosed at EOF; `~~~`; bogus language sanitized; alias map (`py`→python, `ps1`→powershell).
5. Lists: 3-level bullets with glyph cycle; ordered renumbering (`1. 1. 1.` → `1. 2. 3.`); mixed nesting; tasks ☐/☑; multi-paragraph item; fence inside item → sibling pre.
6. Tables: narrow 3-col RU+emoji → `<pre>` with dwidth-verified alignment incl. right-aligned numerics; wide 5-col → cards; >4 rows → wrapped in expandable blockquote; escaped `\|`; cell with inline markdown.
7. Blockquotes: short → plain; >5 lines / >400 units → `expandable`; `>>` flattened with `»`; quote containing fence → sibling pre; no nested blockquote in output ever.
8. Links: parens-in-URL `(Bot_(disambiguation))`; title dropped; empty text → URL as text; `[t]()` → plain `t`; image → `🖼`; bare URL stays escaped plain text; `<https://…>` unwrapped; link text with bold; link text with code → demoted.
9. `&<>` torture: `a<b && c>d`; literal `&nbsp;` → `&amp;nbsp;`; literal `<div>`/`<b>` in prose escaped; source already containing `&amp;` not double-escaped wrongly.
10. file:line refs: `C:\Users\user\x.py:42`, `src/a/b.ts:17:3` wrapped; bare `setup.py` mid-sentence NOT wrapped; ref inside URL untouched.
11. hr variants; 5 blank lines → 1; RU/emoji passthrough with correct u16 accounting (emoji = 2); whole-message emptiness guard; `MIRROR_PREFIX`; part-suffix.
12. Validator (§15.4) passes on EVERY corpus output.

### 15.2 TestChunker — property tests
Seeded random docs (300 iterations) of mixed corpus blocks + adversarial giants (8k-char paragraph, one
5,000-char and one 60,000-char code block, 200-link paragraph, emoji-dense RU text). Assert §9 invariants:
every chunk `u16len(raw) ≤ 4000`, tokenizer tag balance, `<pre><code class=…>` identical attrs across splits,
visible-text reassembly, entity count ≤ 90, no cut inside `<a>`, suffix numbering, MAX_CHUNKS truncation notice.
**Entity-cap-under-u16-limit regressions**: a single paragraph of 150 tiny links (`[a](uN)`, ~2k u16 units)
and one of 200 short bold fragments — both far below the u16 limit but > 90 entities — must split into
multiple chunks each ≤ `MAX_ENTITIES` (suffix-stripped). **Prefix-cap regression**: a 300-char `MIRROR_PREFIX`
(and a 300×`&` one exercising escape expansion) must yield chunk 1 < 4096 u16 units, prefix truncated to 64
escaped units.

### 15.3 TestExtraction — embedded mini-JSONL fixtures (one per taxonomy row)
Channel line `isMeta:true`+`origin.kind=channel` ⇒ REAL user; `toolUseResult` line ⇒ not; `<task-notification>`;
`<command-name>`/`<local-command-stdout>` (isMeta:false!) ⇒ not; `[Request interrupted by user]` ⇒ real;
compact-summary skip; `No response requested.` skip; turn ending in `mcp__plugin_ozon-bridge_ozon-bridge__reply`
⇒ `no-trailing-text`; text-after-manual-reply ⇒ mirrors only tail; same-text manual reply ⇒ `manual-duplicate`;
react/download_attachment do NOT count as replies; thinking skipped; `isApiErrorMessage` excluded; `fallback`
block ends walk; multi-line message.id joined `\n\n`; rapid-fire ⇒ empty; malformed line mid-file tolerated;
per-block ledger: re-fire ⇒ 0 sends, appended block ⇒ only new text; uuid-less lines get content-hash keys
(same text ⇒ same key, different turns never collide); `no-user-line-in-tail` ⇒ fallback engaged without the
force gate (missing transcript stays gated); foreign fresh lock survives a wait-timeout run (both paths).
**Frozen-snapshot replay** (auto-skip if fixture absent): `--dry-run --all-turns --transcript
hooks\fixtures\transcript_snapshot.jsonl` ⇒ **EXACTLY 566 turns → 396 mirror / 170 skip**, max text
3,287 chars, zero > 4096. The fixture is a one-time copy of the live transcript (2026-07-07) and is NEVER
regenerated. **Live-transcript bounds** (auto-skip if absent): the live file only gets bound assertions —
total ≥ 566, mirror ≥ 395, skip ≥ 169, mirror+skip == total, max_chars < 4096, skip-reason set ⊆
{no-trailing-text, compact-summary, manual-duplicate} — never exact counts (it grows every turn; exact
pinning made the shipped suite red). The −1 slack on the partitions exists because ONLY the last in-flight
turn can flip mirror↔skip while its blocks are still being appended (observed: frozen skip=170 → live 169
after that turn gained trailing text); all earlier turns are final.

### 15.4 HTML validator (test helper, reused by chunker tests)
Scanner: (a) only whitelisted tags/attrs of §8.0 (`a` only `href`; `span` only `class="tg-spoiler"`; `code`
class only `language-…` and only directly inside `pre`; `blockquote` only bare `expandable`); (b) stack-checked
nesting; (c) no nested blockquote, nothing inside code/pre, no code/pre inside b/i/u/s/spoiler/a; (d) no bare
`&` (regex `&(?!(?:amp|lt|gt|quot|#\d+|#x[0-9a-fA-F]+);)` must not match); (e) no unescaped `<`/`>` outside tags.

### 15.5 TestRobustness / TestDelivery (injected `send_func` / mocked opener)
Fake responses: 200 ok; 400 can't-parse ⇒ plain fallback body has no tags and no parse_mode; 400 too-long ⇒
re-split; 429 retry_after=2 ⇒ sleep ≤15; URLError×3 ⇒ spool written, ledger NOT marked; 401 ⇒ single attempt +
spool; deadline breach ⇒ abort + spool. `run()` with: garbage stdin, missing transcript (±MIRROR_FORCE),
corrupt state, held lock (thread), .env without token, unwritable log ⇒ no exception escapes, stdout empty,
exit path reaches 0, state consistent. **Token-leak test**: inject the token into a fake exception message ⇒
assert log/spool/state/captured stdout contain no token substring; log shows `***TOKEN***`.

---

## 16. Acceptance rubric (10 points)

**Correctness — 4.0**
- 1.0 — frozen-fixture replay reproduces EXACTLY 566 turns → 396 mirror / 170 skip (max_chars 3287); live transcript satisfies the bounds (≥566/≥395/≥169, mirror+skip==total, reason-set unchanged).
- 1.0 — converter corpus (§15.1) exact-match, validator-clean on every case.
- 0.75 — chunker properties (§15.2) hold over the full randomized run incl. 60k code block.
- 0.75 — idempotency/dedup: re-fired Stop ⇒ 0 sends; appended-text continuation ⇒ only new blocks; state survives restart.
- 0.5 — manual-reply matrix: turn-final reply skipped; identical-text reply deduped; after-manual delta mirrored; react/download don't count.

**Robustness — 2.5**
- 1.0 — fault suite (§15.5): exit 0 and empty stdout in EVERY case, no exception escapes.
- 0.75 — degradation: forced 400 ⇒ plain text delivered; network down ⇒ spool + loud ERROR; renderer crash ⇒ plain esc'd delivery.
- 0.75 — concurrency: parallel invocations ⇒ no double-send, lock always released, stale lock broken; kill-switch and `MIRROR_ENABLED=0` disable within one invocation.

**Rendering beauty — 2.5** (judged on the live `--demo` message on a phone client)
- 0.5 — heading hierarchy distinct (h1 bold+underline / h2 bold / h3 bold-italic), correct spacing, no stray `#`.
- 0.5 — tables: narrow table pixel-aligned incl. RU/emoji widths and right-aligned numerics; wide table = clean cards; long card-set collapsed in expandable quote.
- 0.5 — lists: 3 nesting levels with distinct glyphs, renumbered ordered lists, ☐/☑ tasks, clean indentation.
- 0.5 — code: language-highlighted block, nested-fence fidelity, 5k block split with seamless close/reopen (both parts highlighted).
- 0.5 — long quote arrives collapsed (expandable); hr rule line; links (incl. parenthesized URLs) clickable; bare URLs auto-linked by client; no preview cards; no visible escape artifacts (`&amp;` etc.); emoji intact; spoiler taps open.

**Security + performance — 1.0**
- 0.5 — token-leak scan: after selftest + dry-run + mocked delivery, grep of log/spool/state/stdout for the token finds nothing; redacted-exception path proven.
- 0.25 — socket guard proves zero network in `--dry-run`/`--selftest`.
- 0.25 — hook-mode local processing (read + gate + tail-parse + render) ≤ 2 s on the live 167.8 MB transcript; typical end-to-end 2–4 s; worst case < 90 s async timeout.

---

## 17. Performance notes & implementation order

Read the transcript **once** as bytes (0.12–0.15 s for 168 MB); reuse for gate (substring) and tail parse
(`split(b"\n")`, reversed, json.loads only until the last real-user line; typical < 300 lines ⇒ < 0.3 s).
Memory: one ~170 MB bytes buffer, freed on exit. Console cp1251 handled per §2.

Build order (each step lands with its tests):
1. Skeleton: constants, `u16len`/`esc`/`esc_attr`/`redact`, logger+rotation, hook-mode BaseException wrapper + stdout nulling (invariants 1–3).
2. Config loaders (.env, access.json), kill-switch, guards.
3. Extraction (predicate → turn slice → trail walk → skip rules → manual dedup) + fixtures §15.3.
4. State ledger + lock (atomic write, prune, stale-break, proceed-on-timeout).
5. Renderer (block machine → inline pipeline → tables/dwidth → sanitizer) + corpus §15.1 + validator §15.4.
6. Chunker + properties §15.2.
7. Delivery: injectable `send_func`, retry/fallback ladder, spool, deadline.
8. CLI modes + DEMO_MD; robustness suite §15.5; full `--selftest` green; real-snapshot replay.
9. Hand to orchestrator: settings registration (§13) + one live `--demo`.

Key signatures:
```python
def run(payload: dict, send_func=telegram_send, dry: bool = False) -> str   # decision string
def is_real_user(obj: dict) -> bool
def extract_turn(raw: bytes) -> tuple[str, list[str]] | Skip                # (markdown, block_keys)
def md_to_blocks(md: str) -> list[Block]        # Block{html:str, kind:str, pre_lang:str|None}
def render_inline(text: str, ctx: str = "para") -> str                      # ctx: para|heading|linktext|cell
def sanitize_nesting(html: str) -> str
def chunk(blocks: list[Block], prefix: str | None) -> list[str]
def telegram_send(chunk_html: str, cfg: Cfg, plain: bool = False) -> SendResult
def strip_tags(html: str) -> str
def u16len(s: str) -> int
def load_state() / save_state() / acquire_lock() / release_lock() / spool(record)
```
Single file, ~1000 lines: constants → helpers → config → gate → extraction → renderer → chunker → delivery →
state/lock → CLI (`main`) → `DEMO_MD` → embedded unittest classes → `if __name__ == "__main__": main()`
(hook path inside `main` always ends in `sys.exit(0)`).

---

## 18. DEMO_MD (embedded verbatim constant — exercises every renderer feature; the long quote is
deliberately 7 `>` lines — over the >5-line threshold of §8.3 — so the live demo actually shows an
`expandable` blockquote alongside the plain short one)

````markdown
# Telegram Mirror — демо форматирования
## Заголовок H2
### Заголовок H3 *с курсивом*
Обычный текст: **жирный**, *курсив*, ~~зачёркнутый~~, `inline code`, ||спойлер||,
эмодзи 📋✅🚀, спецсимволы: a < b && b > c, RU/EN mix, snake_case_не_курсив.

- уровень 1
  - уровень 2 с **жирным**
    - уровень 3 `с кодом`
- [x] сделано
- [ ] не сделано

1. первый
1. второй (renumber)
   1. вложенный

> Короткая цитата.

> Длинная цитата для expandable: строка 1,
> строка 2 — продолжение длинной цитаты,
> строка 3 — ещё одно продолжение,
> строка 4 — цитата всё тянется,
> строка 5 — почти у порога,
> строка 6 — порог (5 строк) пройден: этот блок должен
> свернуться в expandable blockquote, потому что он длиннее порога.

```python
def hello(name: str) -> str:
    # комментарий с <тегами> & амперсандом
    return f"Привет, {name}!"
```

| Модель | AUC | n |
|---|---:|---:|
| judge | 0.83 | 787 |
| entropy | 0.60 | 442 |

| Very long column header one | Second header | Third header | Fourth | Fifth |
|---|---|---|---|---|
| Длинное значение ячейки номер один | значение два | значение три | четыре | пять |

---
Ссылка: [Bot API](https://core.telegram.org/bots/api), со скобками:
[wiki](https://en.wikipedia.org/wiki/Bot_(disambiguation)), голый URL https://example.com.
Файл: C:\Users\user\.claude\hooks\telegram_mirror.py:42 и src/app/main.ts:17.
````
