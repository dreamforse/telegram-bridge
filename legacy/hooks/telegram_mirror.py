#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""telegram_mirror.py — Claude Code Stop hook: mirror the final assistant turn to Telegram.

Section numbers (§) refer to TELEGRAM_MIRROR_SPEC.md, a historical document.
Stdlib-only. Hook mode: prints nothing, always exits 0.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import re
import sys
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

# ------------------------------------------------------------------ constants
# Per-agent instances: the launching `claude` process exports OZON_BRIDGE_STATE_DIR
# and every child (MCP server + these hooks) inherits it; default = the original channel.
CHANNEL_DIR = (os.environ.get("OZON_BRIDGE_STATE_DIR", "").strip()
               or os.path.join(os.path.expanduser("~"), ".claude", "channels", "ozon-bridge"))
ENV_PATH    = CHANNEL_DIR + r"\.env"
ACCESS_PATH = CHANNEL_DIR + r"\access.json"
KILL_SWITCH = CHANNEL_DIR + r"\mirror.off"

HOOKS_DIR   = os.path.join(os.path.expanduser("~"), ".claude", "hooks")
LOG_PATH    = HOOKS_DIR + r"\telegram_mirror.log"
STATE_PATH  = HOOKS_DIR + r"\telegram_mirror.state.json"
LOCK_PATH   = HOOKS_DIR + r"\telegram_mirror.lock"
SPOOL_PATH  = HOOKS_DIR + r"\telegram_mirror.failed.jsonl"

# escaped-quote serialization of <channel source="plugin:... inside the JSONL
GATE_SUBSTR   = b'<channel source=\\"plugin:'

API_URL_TMPL  = "https://api.telegram.org/bot{token}/sendMessage"
RICH_API_URL_TMPL = "https://api.telegram.org/bot{token}/sendRichMessage"
RICH_LIMIT    = 32768   # UTF-8 bytes per sendRichMessage InputRichMessage (10.1)
LIMIT_RAW     = 3900
SUFFIX_RESERVE = 24
MAX_CHUNKS    = 12
MAX_ENTITIES  = 90
HTTP_TIMEOUT  = 10
RETRIES       = 2
PACING_S      = 1.05
# 45 s (was 60): must leave a spool+ledger margin under the REGISTERED hook
# timeout. The live registration uses timeout=60; 60==DEADLINE_S meant Claude
# Code could kill the process exactly when the deadline logic was spooling +
# writing the ledger -> delivered chunks unrecorded -> double-post on re-fire.
DEADLINE_S    = 45.0
PREFIX_MAX_U16 = 64    # MIRROR_PREFIX cap (escaped u16 units) — keeps chunk 1 < 4096
LOCK_WAIT_S   = 40
LOCK_STALE_S  = 120
TAIL_PARSE_CAP = 4000
TAIL_READ_BYTES = 6 * 1024 * 1024   # bytes read from transcript tail (memory bound)
STATE_MAX_SESS = 20
STATE_MAX_KEYS = 300
LOG_MAX_BYTES  = 1_000_000
SKIP_TEXT_EXACT = "No response requested."
MANUAL_REPLY_RE = (r"^mcp__plugin_(?:ozon-bridge|telegram)_"
                   r"(?:ozon-bridge|telegram)__(?:reply|edit_message)$")
TRUNC_NOTICE = ("<i>⚠️ Ответ обрезан (лимит Telegram). "
                "Полный текст — в сессии Claude Code.</i>")

_TOKEN: str | None = None      # set once config is loaded; used by redact()


# ------------------------------------------------------------------ helpers
def u16len(s: str) -> int:
    """Telegram counts UTF-16 code units. NEVER budget with len()."""
    return len(s.encode("utf-16-le")) // 2


def u8len(s: str) -> int:
    """UTF-8 byte length — the budget unit for sendRichMessage (rich path)."""
    return len(s.encode("utf-8"))


def u8_hard_split(s: str, limit: int) -> list[str]:
    """Split by accumulated UTF-8 byte width — surrogate/codepoint-safe.
    Last-resort splitter for a single paragraph wider than RICH_LIMIT."""
    parts, cur, w = [], [], 0
    for ch in s:
        cw = len(ch.encode("utf-8"))
        if w + cw > limit and cur:
            parts.append("".join(cur))
            cur, w = [], 0
        cur.append(ch)
        w += cw
    if cur:
        parts.append("".join(cur))
    return parts


def esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def esc_attr(s: str) -> str:
    return esc(s).replace('"', "&quot;")


def strip_tags(html: str) -> str:
    return re.sub(r"<[^>]*>", "", html)


def html_unescape_min(s: str) -> str:
    s = re.sub(r"&#(\d+);", lambda m: chr(int(m.group(1))), s)
    s = re.sub(r"&#x([0-9a-fA-F]+);", lambda m: chr(int(m.group(1), 16)), s)
    return (s.replace("&quot;", '"').replace("&lt;", "<")
             .replace("&gt;", ">").replace("&amp;", "&"))


def html_to_plain(html: str) -> str:
    return html_unescape_min(strip_tags(html))


def u16_hard_split(s: str, limit: int) -> list[str]:
    """Split by accumulated UTF-16 width — cannot split a surrogate pair."""
    parts, cur, w = [], [], 0
    for ch in s:
        cw = u16len(ch)
        if w + cw > limit and cur:
            parts.append("".join(cur))
            cur, w = [], 0
        cur.append(ch)
        w += cw
    if cur:
        parts.append("".join(cur))
    return parts


def redact(s) -> str:
    s = str(s)
    if _TOKEN:
        s = s.replace(_TOKEN, "***TOKEN***")
    s = re.sub(r"bot[^/\s]+/", "bot***TOKEN***/", s)
    return s


def log(level: str, msg: str) -> None:
    try:
        os.makedirs(HOOKS_DIR, exist_ok=True)
        try:
            if os.path.exists(LOG_PATH) and os.path.getsize(LOG_PATH) > LOG_MAX_BYTES:
                os.replace(LOG_PATH, LOG_PATH + ".1")
        except OSError:
            pass
        line = "%s %-5s %s\n" % (
            time.strftime("%Y-%m-%dT%H:%M:%S"), level, redact(msg))
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def norm_path(p: str) -> str:
    """expanduser + MSYS /c/... -> C:\\... normalization."""
    p = os.path.expanduser(p or "")
    m = re.match(r"^/([A-Za-z])/(.*)$", p)
    if m:
        p = m.group(1).upper() + ":\\" + m.group(2).replace("/", "\\")
    return p


# ------------------------------------------------------------------ config
class Cfg:
    def __init__(self, token="", proxy="", chat_id="", prefix=None,
                 max_chunks=MAX_CHUNKS, force=False, rich=True,
                 thread_id=None):
        self.token = token
        self.proxy = proxy
        self.chat_id = chat_id
        self.prefix = prefix
        self.max_chunks = max_chunks
        self.force = force
        self.rich = rich          # MIRROR_RICH: hybrid sendRichMessage path
        self.thread_id = thread_id  # reply-to-origin topic (message_thread_id)


def load_env(path: str | None = None) -> dict:
    path = path or ENV_PATH
    cfg = {}
    try:
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), re.sub(r"\s+#\s.*", "", v).strip()     # a comment after the value
                if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                    v = v[1:-1]
                cfg[k] = v
    except OSError:
        pass
    return cfg


def resolve_chat_id(env: dict) -> str | None:
    chat_id = (env.get("MIRROR_CHAT_ID") or "").strip()
    if not chat_id:
        try:
            with open(ACCESS_PATH, encoding="utf-8") as f:
                chat_id = str(json.load(f)["allowFrom"][0])
        except Exception as e:
            log("ERROR", "chat_id unresolvable: %r" % (e,))
            return None
    if not re.fullmatch(r"-?\d+", chat_id):
        log("ERROR", "chat_id invalid (not an integer)")
        return None
    return chat_id


# ------------------------------------------------------------------ state / lock / spool
def load_state() -> dict:
    try:
        with open(STATE_PATH, encoding="utf-8") as f:
            st = json.load(f)
        if not isinstance(st, dict) or st.get("v") != 1 \
                or not isinstance(st.get("sessions"), dict):
            raise ValueError("bad schema")
        return st
    except FileNotFoundError:
        return {"v": 1, "sessions": {}}
    except Exception:
        log("WARN", "state corrupt -> reset")
        return {"v": 1, "sessions": {}}


def save_state(st: dict) -> None:
    sess = st.get("sessions", {})
    if len(sess) > STATE_MAX_SESS:
        keep = sorted(sess.items(), key=lambda kv: kv[1].get("ts", 0),
                      reverse=True)[:STATE_MAX_SESS]
        st["sessions"] = dict(keep)
        sess = st["sessions"]
    for s in sess.values():
        keys = s.get("keys", [])
        if len(keys) > STATE_MAX_KEYS:
            s["keys"] = keys[-STATE_MAX_KEYS:]
    try:
        os.makedirs(HOOKS_DIR, exist_ok=True)
        tmp = STATE_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(st, f, ensure_ascii=False)
        os.replace(tmp, STATE_PATH)
    except OSError as e:
        log("WARN", "state save failed: %r" % (e,))


def acquire_lock() -> bool:
    os.makedirs(HOOKS_DIR, exist_ok=True)
    deadline = time.monotonic() + LOCK_WAIT_S
    while True:
        try:
            fd = os.open(LOCK_PATH, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, ("%d %f" % (os.getpid(), time.time())).encode())
            os.close(fd)
            return True
        except FileExistsError:
            try:
                if time.time() - os.path.getmtime(LOCK_PATH) > LOCK_STALE_S:
                    os.remove(LOCK_PATH)
                    log("INFO", "stale lock broken")
                    continue
            except OSError:
                pass
            if time.monotonic() > deadline:
                log("WARN", "lock wait timeout -> proceeding (ledger guards)")
                return False
            time.sleep(0.5)
        except OSError as e:
            log("WARN", "lock error: %r -> proceeding" % (e,))
            return False


def release_lock() -> None:
    try:
        os.remove(LOCK_PATH)
    except OSError:
        pass


def spool(rec: dict) -> None:
    try:
        os.makedirs(HOOKS_DIR, exist_ok=True)
        with open(SPOOL_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    except OSError:
        pass


# ------------------------------------------------------------------ extraction
class Skip:
    def __init__(self, reason: str):
        self.reason = reason

    def __repr__(self):
        return "Skip(%r)" % self.reason


def _content_text(o: dict) -> str:
    """Content of a transcript line as a plain string (str or list of blocks)."""
    c = (o.get("message") or {}).get("content")
    if c is None:
        c = o.get("content")
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        parts = []
        for b in c:
            if isinstance(b, dict) and b.get("type") == "text":
                parts.append(b.get("text") or "")
        return "\n".join(parts)
    return ""


def is_real_user(o: dict) -> bool:
    """Exact predicate from spec §6.1 — ORDER MATTERS."""
    if o.get("type") != "user":
        return False
    if o.get("isSidechain"):
        return False
    if "toolUseResult" in o:
        return False
    c = (o.get("message") or {}).get("content")
    if isinstance(c, list):
        for b in c:
            if isinstance(b, dict) and b.get("type") == "tool_result":
                return False
    s = _content_text(o)
    # channel check BEFORE isMeta — Telegram channel lines carry isMeta:true
    origin = o.get("origin")
    if (isinstance(origin, dict) and origin.get("kind") == "channel") \
            or "<channel " in s:
        return True
    if o.get("isMeta"):
        return False
    if ("<task-notification>" in s or "<command-name>" in s
            or "<local-command-stdout>" in s):
        return False
    if re.sub(r"<system-reminder>.*?</system-reminder>", "", s,
              flags=re.S).strip() == "":
        return False
    return True


def _is_turn_assistant(o: dict) -> bool:
    return (o.get("type") == "assistant" and not o.get("isSidechain")
            and not o.get("isApiErrorMessage"))


def _numbered_blocks(assistant_objs: list) -> list:
    """§6.2 assembly: [(block_key, block_dict)] in chronological order."""
    blocks = []
    for a in assistant_objs:
        content = (a.get("message") or {}).get("content")
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        if not isinstance(content, list):
            continue
        uid = a.get("uuid")
        for idx, b in enumerate(content):
            if isinstance(b, dict):
                if uid is None:
                    # uuid-less line (theoretical): a shared "?" key would
                    # collide across turns -> derive key from content hash
                    kid = "h" + hashlib.sha256(
                        (b.get("text") or "").encode("utf-8")
                    ).hexdigest()[:12]
                else:
                    kid = uid
                blocks.append(("%s#%d" % (kid, idx), b))
    return blocks


def assemble_interim(user_obj: dict, assistant_objs: list) -> list:
    """v2.1 interim: completed narration = text blocks followed by a
    non-text/non-thinking block (i.e. a tool call) later in the turn.
    The trailing final answer is excluded — that is the Stop pass's job.
    Returns [(block_key, text)]; [] when nothing qualifies."""
    if user_obj.get("isCompactSummary"):
        return []
    blocks = _numbered_blocks(assistant_objs)
    last_action = -1
    for i, (_, b) in enumerate(blocks):
        if b.get("type") not in ("text", "thinking"):
            last_action = i
    if last_action < 0:
        return []
    manuals = [" ".join(str((b.get("input") or {}).get("text") or "").split())
               for _, b in blocks
               if b.get("type") == "tool_use" and
               re.fullmatch(MANUAL_REPLY_RE, str(b.get("name") or ""))]
    items = []
    for i, (key, b) in enumerate(blocks):
        if i >= last_action:
            break
        if b.get("type") != "text":
            continue
        txt = (b.get("text") or "").replace("\r\n", "\n").strip()
        if not txt or txt == SKIP_TEXT_EXACT:
            continue
        nt = " ".join(txt.split())
        if any(nt == m or (nt and nt in m) for m in manuals):
            continue
        items.append((key, txt))
    return items


def assemble_turn(user_obj: dict, assistant_objs: list):
    """§6.2/§6.3: -> list[(block_key, text)] or Skip. Order = chronological."""
    blocks = _numbered_blocks(assistant_objs)
    # trailing-text walk: skip thinking, collect text, stop at ANY other block
    trail = []
    for key, b in reversed(blocks):
        t = b.get("type")
        if t == "thinking":
            continue
        if t == "text":
            trail.insert(0, (key, b))
            continue
        break
    items = []
    for k, b in trail:
        txt = (b.get("text") or "").replace("\r\n", "\n")
        if txt.strip():
            items.append((k, txt.strip()))
    text = "\n\n".join(t for _, t in items).strip()
    if not text:
        return Skip("no-trailing-text")
    if user_obj.get("isCompactSummary") or text == SKIP_TEXT_EXACT:
        return Skip("compact-summary")
    # manual-duplicate: LAST manual reply/edit tool_use in the whole turn
    manual = None
    for _, b in blocks:
        if b.get("type") == "tool_use" and \
                re.fullmatch(MANUAL_REPLY_RE, str(b.get("name") or "")):
            manual = str((b.get("input") or {}).get("text") or "")
    if manual is not None:
        nt = " ".join(text.split())
        nm = " ".join(manual.split())
        if nt == nm or (nt and nt in nm):
            return Skip("manual-duplicate")
    return items


def _tail_turn(raw: bytes):
    """Lazy tail parse: -> (user_obj, assistant_objs) or Skip."""
    lines = raw.split(b"\n")
    assistant_rev = []
    last_user = None
    bad = parsed = 0
    for ln in reversed(lines):
        ln = ln.strip()
        if not ln:
            continue
        parsed += 1
        if parsed > TAIL_PARSE_CAP:
            break
        try:
            o = json.loads(ln)
        except Exception:
            bad += 1
            continue
        if not isinstance(o, dict):
            bad += 1
            continue
        if is_real_user(o):
            last_user = o
            break
        if _is_turn_assistant(o):
            assistant_rev.append(o)
    if bad > 50:
        log("WARN", "transcript: %d malformed lines in tail" % bad)
    if last_user is None:
        return Skip("no-user-line-in-tail")
    return last_user, list(reversed(assistant_rev))


def extract_turn(raw: bytes):
    """Lazy tail parse: -> list[(block_key, text)] or Skip."""
    tail = _tail_turn(raw)
    if isinstance(tail, Skip):
        return tail
    return assemble_turn(tail[0], tail[1])


# ------------------------------------------------------------------ reply-to-origin
# The inbound channel tag is serialized with backslash-escaped quotes
# (GATE_SUBSTR = b'<channel source=\\"plugin:'). These byte regexes tolerate
# BOTH the escaped raw form and an unescaped decoded form (\\? makes the
# backslash optional). chat_id may be negative (group chats). The open-tag
# regex isolates the tag so the message BODY can't pollute chat_id parsing.
_CHAN_OPEN_RE   = re.compile(rb'<channel\s+source=\\?"plugin:[^>]*>')
_CHAN_CHAT_RE   = re.compile(rb'chat_id=\\?"(-?\d+)\\?"')
_CHAN_THREAD_RE = re.compile(rb'message_thread_id=\\?"(\d+)\\?"')


def _is_channel_inbound(o: dict) -> bool:
    """True iff `o` is a GENUINE inbound channel message — a user-type line
    that is a real inbound (is_real_user) carrying the channel tag, or whose
    origin.kind=='channel'. Assistant-authored content (which may quote a
    literal <channel …> tag as an example) is NEVER inbound."""
    if o.get("type") != "user" or not is_real_user(o):
        return False
    origin = o.get("origin")
    if isinstance(origin, dict) and origin.get("kind") == "channel":
        return True
    return "<channel " in _content_text(o)


def _last_channel_inbound(raw: bytes):
    """The most-recent genuine inbound channel line's object, or None.
    Backward scan (so the FIRST hit is the LAST inbound), bounded by
    TAIL_PARSE_CAP. A cheap substring pre-filter skips the vast majority of
    lines without JSON-parsing them. Assistant echoes pass the pre-filter but
    are rejected by _is_channel_inbound (type != 'user')."""
    parsed = 0
    for ln in reversed(raw.split(b"\n")):
        ln = ln.strip()
        if not ln or b"<channel source=" not in ln:
            continue
        parsed += 1
        if parsed > TAIL_PARSE_CAP:
            break
        try:
            o = json.loads(ln)
        except Exception:
            continue
        if isinstance(o, dict) and _is_channel_inbound(o):
            return o
    return None


def resolve_destination(raw, payload: dict, env: dict):
    """Reply-to-origin routing. Destination = the chat_id (and topic) of the
    LAST GENUINE inbound ozon-bridge channel message in the transcript tail,
    so mirror output returns to where the human wrote — a group (negative id)
    or a DM. Only real inbound user lines are considered; an assistant message
    that reproduces a literal <channel …> tag can NOT hijack routing. Falls
    back to MIRROR_CHAT_ID / access.json (+ payload message_thread_id) when
    the tail carries no genuine inbound (proactive/background finishes).
    Returns (chat_id: str | None, thread_id: int | None)."""
    if isinstance(raw, (bytes, bytearray)):
        data = bytes(raw)
    elif isinstance(raw, str):
        data = raw.encode("utf-8", "replace")
    else:
        data = b""
    o = _last_channel_inbound(data) if data else None
    if o is not None:
        content = _content_text(o).encode("utf-8", "replace")
        tag = None
        for m in _CHAN_OPEN_RE.finditer(content):
            tag = m.group(0)         # isolate the channel OPEN tag
        if tag is not None:
            cm = _CHAN_CHAT_RE.search(tag)
            if cm:
                chat_id = cm.group(1).decode("ascii")
                tmatch = _CHAN_THREAD_RE.search(tag)
                thread_id = int(tmatch.group(1)) if tmatch else None
                return chat_id, thread_id
    return resolve_chat_id(env), payload.get("message_thread_id")


# ------------------------------------------------------------------ renderer
class Block:
    __slots__ = ("html", "kind", "pre_lang")

    def __init__(self, html: str, kind: str, pre_lang=None):
        self.html = html
        self.kind = kind          # para|heading|pre|quote|list|table_pre|table_cards|hr
        self.pre_lang = pre_lang

    def __repr__(self):
        return "Block(%s, %r)" % (self.kind, self.html[:60])


CTRL_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")
FENCE_OPEN_RE = re.compile(r"^( {0,3})(`{3,}|~{3,})[ \t]*([^`\s]*)")
ATX_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
HR_RE = re.compile(r"^ {0,3}(?:(?:-[ \t]*){3,}|(?:\*[ \t]*){3,}|(?:_[ \t]*){3,})$")
QUOTE_RE = re.compile(r"^ {0,3}>\s?(.*)$")
TABLE_DELIM_RE = re.compile(  # GFM allows single-dash cells (|-|-|);
    r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)*\|?\s*$")  # guarded by cell-count eq
BULLET_RE = re.compile(r"^(\s*)([-*+])\s+(.*)$")
ORDERED_RE = re.compile(r"^(\s*)(\d{1,9})[.)]\s+(.*)$")
TASK_RE = re.compile(r"^\[( |x|X)\]\s+(.*)$")
SETEXT_H1_RE = re.compile(r"^=+\s*$")
SETEXT_H2_RE = re.compile(r"^-{3,}\s*$")

CODE_SPAN_RE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)", re.S)
AUTOLINK_RE = re.compile(r"<(https?://[^<>\s]+)>")
PH_CODE_RE = re.compile(r"\x02c(\d+)\x03")
PH_LINK_RE = re.compile(r"\x02l(\d+)\x03")

FILE_REF_RE = re.compile(
    r'(?<![\w`"/\\])'
    r'((?:[A-Za-z]:\\|~[/\\]|\.{0,2}/)?[\w.\- \\/]*?[\w-]+\.'
    r'(?:py|pyw|js|mjs|ts|tsx|jsx|json|jsonl|md|rs|go|java|kt|c|h|cpp|hpp|cs'
    r'|rb|php|sh|bash|ps1|psm1|bat|yml|yaml|toml|ini|cfg|conf|env|css|scss'
    r'|html|xml|sql|txt|log|lock)'
    r'(?::\d+(?::\d+)?)?)'
    r'(?![\w.])')

LANG_ALIAS = {"py": "python", "py3": "python", "js": "javascript",
              "ts": "typescript", "tsx": "typescript", "sh": "bash",
              "shell": "bash", "zsh": "bash", "yml": "yaml", "c++": "cpp",
              "c#": "csharp", "ps1": "powershell", "ps": "powershell",
              "dockerfile": "docker"}
LANG_OK_RE = re.compile(r"^[A-Za-z0-9_+#.\-]{1,32}$")

GLYPHS = ("•", "◦", "▪", "‣")
HR_LINE = "─" * 18

# tags the chunker/sanitizer track
TOKEN_RE = re.compile(
    r"(</?(?:b|i|u|s|a|code|pre|blockquote|span)(?:\s[^>]*)?>)")
OPEN_TAG_RE = re.compile(r"<(?:b|i|u|s|a|code|pre|blockquote|span)\b")
_STYLE_TAG_RE = re.compile(r"(</?(?:b|i|u|s|span|a)\b[^>]*>)")

WIDE_RANGES = ((0x1100, 0x115F), (0x2E80, 0xA4CF), (0xAC00, 0xD7A3),
               (0xF900, 0xFAFF), (0xFE30, 0xFE4F), (0xFF00, 0xFF60),
               (0xFFE0, 0xFFE6), (0x2600, 0x27BF), (0x1F300, 0x1FAFF))


def dwidth(s: str) -> int:
    w = 0
    for ch in s:
        cp = ord(ch)
        w += 2 if any(a <= cp <= b for a, b in WIDE_RANGES) else 1
    return w


def normalize_md(text: str) -> str:
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = CTRL_RE.sub("", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _tagname(tag: str) -> str:
    m = re.match(r"</?([a-zA-Z]+)", tag)
    return m.group(1).lower() if m else ""


# ---------- inline engine (§8.4) ----------
def _emphasis(t: str) -> str:
    t = re.sub(r"\*\*\*(?=\S)(.+?)(?<=\S)\*\*\*", r"<b><i>\1</i></b>", t)
    t = re.sub(r"\*\*(?=\S)(.+?)(?<=\S)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<!\w)__(?=\S)(.+?)(?<=\S)__(?!\w)", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![\w*])",
               r"<i>\1</i>", t)
    t = re.sub(r"(?<![\w_])_(?=\S)(.+?)(?<=\S)_(?![\w_])", r"<i>\1</i>", t)
    t = re.sub(r"~~(?=\S)(.+?)(?<=\S)~~", r"<s>\1</s>", t)
    t = re.sub(r"\|\|(?=\S)(.+?)(?<=\S)\|\|",
               r'<span class="tg-spoiler">\1</span>', t)
    return t


def _scan_links(text: str, links: list) -> str:
    """Replace [text](url) / ![alt](url) with placeholders.
    Balanced-paren destination scanner (GFM allows (…) in URLs)."""
    out = []
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        is_img = ch == "!" and i + 1 < n and text[i + 1] == "["
        if ch == "[" or is_img:
            start = i + (2 if is_img else 1)
            j, depth = start, 1
            while j < n:
                if text[j] == "[":
                    depth += 1
                elif text[j] == "]":
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j < n and j + 1 < n and text[j + 1] == "(":
                label = text[start:j]
                k = j + 2
                pdepth = 0
                dest_end = None
                while k < n:
                    c = text[k]
                    if c == "(":
                        pdepth += 1
                    elif c == ")":
                        if pdepth == 0:
                            dest_end = k
                            break
                        pdepth -= 1
                    elif c in " \t":
                        dest_end = k
                        break
                    k += 1
                if dest_end is not None:
                    dest = text[j + 2:dest_end]
                    k2 = dest_end
                    while k2 < n and text[k2] != ")":
                        k2 += 1          # skip optional "title"
                    if k2 < n:
                        links.append((is_img, label, dest))
                        out.append("\x02l%d\x03" % (len(links) - 1))
                        i = k2 + 1
                        continue
        out.append(ch)
        i += 1
    return "".join(out)


def _render_label(label: str, codes: list) -> str:
    t = esc(label)
    t = _emphasis(t)
    # code inside a link label is demoted to plain (no <code> inside <a>)
    t = PH_CODE_RE.sub(lambda m: esc(codes[int(m.group(1))]), t)
    return t


def _plain_label(label: str, codes: list) -> str:
    return PH_CODE_RE.sub(lambda m: codes[int(m.group(1))], label)


def _link_html(link, codes) -> str:
    is_img, label, dest = link
    if is_img:
        alt = _plain_label(label, codes).strip() or "изображение"
        return '<a href="%s">🖼 %s</a>' % (esc_attr(dest), esc(alt))
    inner = _render_label(label, codes)
    if not dest.strip():
        return inner                      # [t]() -> plain t
    if not strip_tags(inner).strip():
        inner = esc(dest)                 # empty text -> URL as text
    return '<a href="%s">%s</a>' % (esc_attr(dest), inner)


def _file_ref_sub(m) -> str:
    ref = m.group(1)
    if "://" in ref:
        return ref
    prefix, core = "", ref
    if " " in core and not re.match(r"^[A-Za-z]:\\", core):
        # lazy class may swallow preceding words ("файл src/x.py") —
        # keep spaces only inside drive-letter paths (C:\Program Files\…)
        prefix, core = core.rsplit(" ", 1)
        prefix += " "
    if "/" in core or "\\" in core or re.search(r":\d+(?::\d+)?$", core):
        return prefix + "<code>%s</code>" % core   # already esc()-ed here
    return ref


def _restore_code(text: str, codes: list, ctx: str) -> str:
    """Restore code placeholders; demote to plain inside headings or open
    inline-style tags (code may not nest in b/i/u/s/span/a)."""
    parts = _STYLE_TAG_RE.split(text)
    depth = 0
    out = []
    for p in parts:
        if p and p.startswith("<") and _STYLE_TAG_RE.fullmatch(p):
            depth += -1 if p.startswith("</") else 1
            out.append(p)
            continue
        d = depth

        def _sub(m, _d=d):
            raw = codes[int(m.group(1))]
            if ctx == "heading" or _d > 0:
                return esc(raw)
            return "<code>%s</code>" % esc(raw)

        out.append(PH_CODE_RE.sub(_sub, p))
    return "".join(out)


def render_inline(text: str, ctx: str = "para") -> str:
    codes: list = []
    links: list = []

    def _code_sub(m):
        body = m.group(2)
        if len(body) >= 2 and body.startswith(" ") and body.endswith(" ") \
                and body.strip():
            body = body[1:-1]             # CommonMark one-space trim
        codes.append(body)
        return "\x02c%d\x03" % (len(codes) - 1)

    text = CODE_SPAN_RE.sub(_code_sub, text)          # 1 code spans out first
    text = _scan_links(text, links)                   # 2+3 images & links
    text = AUTOLINK_RE.sub(r"\1", text)               # 4 <url> -> bare text
    text = esc(text)                                  # 5 escape
    text = _emphasis(text)                            # 6 emphasis
    text = FILE_REF_RE.sub(_file_ref_sub, text)       # 7 file:line refs
    text = PH_LINK_RE.sub(                            # 8 restore links
        lambda m: _link_html(links[int(m.group(1))], codes), text)
    text = _restore_code(text, codes, ctx)            # 8 restore code
    return text


def plain_inline(s: str) -> str:
    """Inline pipeline emitting no tags (for table cells)."""
    return html_unescape_min(strip_tags(render_inline(s)))


# ---------- block renderers ----------
def render_heading(level: int, text: str) -> Block:
    inner = render_inline(text, ctx="heading")
    if level == 1:
        html = "<b><u>%s</u></b>" % inner
    elif level == 2:
        html = "<b>%s</b>" % inner
    elif level == 3:
        html = "<b><i>%s</i></b>" % inner
    else:
        html = "<i><u>%s</u></i>" % inner
    return Block(html, "heading")


def render_fence(body: str, lang: str) -> Block:
    lang = (lang or "").strip()
    if lang and LANG_OK_RE.match(lang):
        low = lang.lower()
        low = LANG_ALIAS.get(low, low)
        if LANG_OK_RE.match(low):
            return Block('<pre><code class="language-%s">%s</code></pre>'
                         % (low, esc(body)), "pre", low)
    return Block("<pre>%s</pre>" % esc(body), "pre", None)


def parse_fence(lines, i, n, blocks, dedent=0):
    def dd(l):
        k = 0
        while k < dedent and k < len(l) and l[k] == " ":
            k += 1
        return l[k:]

    m = FENCE_OPEN_RE.match(dd(lines[i]))
    fence, lang = m.group(2), m.group(3)
    close_re = re.compile(
        r"^ {0,3}" + re.escape(fence[0]) + "{%d,}\\s*$" % len(fence))
    body = []
    i += 1
    while i < n:
        cl = dd(lines[i])
        if close_re.match(cl):
            i += 1
            break
        body.append(cl)
        i += 1
    blocks.append(render_fence("\n".join(body), lang))
    return i


def split_row(line: str) -> list[str]:
    line = line.strip()
    if line.startswith("|"):
        line = line[1:]
    if line.endswith("|") and not line.endswith("\\|"):
        line = line[:-1]
    cells = re.split(r"(?<!\\)\|", line)
    return [c.strip().replace("\\|", "|") for c in cells]


def is_table_start(lines, i, n) -> bool:
    line = lines[i]
    if "|" not in line or i + 1 >= n:
        return False
    if not TABLE_DELIM_RE.match(lines[i + 1]):
        return False
    return len(split_row(lines[i + 1])) == len(split_row(line))


def _parse_aligns(delim_line: str) -> list[str]:
    out = []
    for cell in split_row(delim_line):
        c = cell.strip()
        if c.startswith(":") and c.endswith(":"):
            out.append("c")
        elif c.endswith(":"):
            out.append("r")
        else:
            out.append("l")
    return out


def render_table(header, aligns, rows) -> list[Block]:
    ncols = len(header)
    ph = [plain_inline(c) for c in header]
    prow = [[plain_inline(r[j]) if j < len(r) else "" for j in range(ncols)]
            for r in rows]
    widths = [max([dwidth(ph[j])] + [dwidth(r[j]) for r in prow])
              for j in range(ncols)]
    total = sum(widths) + 2 * (ncols - 1)
    single = all("\n" not in c for r in prow + [ph] for c in r)
    if ncols <= 4 and total <= 42 and single:
        def fmt(cells):
            out = []
            for j in range(ncols):
                c = cells[j] if j < len(cells) else ""
                pad = widths[j] - dwidth(c)
                a = aligns[j] if j < len(aligns) else "l"
                if a == "r":
                    out.append(" " * pad + c)
                elif a == "c":
                    out.append(" " * (pad // 2) + c + " " * (pad - pad // 2))
                else:
                    out.append(c + " " * pad)
            return "  ".join(out).rstrip()

        body_lines = [fmt(ph), "─" * total] + [fmt(r) for r in prow]
        return [Block("<pre>%s</pre>" % esc("\n".join(body_lines)),
                      "table_pre")]
    # wide mode: key-value cards
    cards = []
    for r in rows:
        card = ["<b>%s</b>" % render_inline(r[0] if r else "")]
        for j in range(1, ncols):
            cell = r[j] if j < len(r) else ""
            if not cell.strip():
                continue
            card.append("%s: %s" % (esc(ph[j] if j < len(ph) else ""),
                                    render_inline(cell)))
        cards.append("\n".join(card))
    body = "\n\n".join(cards)
    if len(rows) > 4:
        return [Block("<blockquote expandable>%s</blockquote>" % body,
                      "table_cards")]
    return [Block(body, "table_cards")]


def parse_table(lines, i, n, blocks):
    header = split_row(lines[i])
    aligns = _parse_aligns(lines[i + 1])
    i += 2
    rows = []
    while i < n and lines[i].strip() and "|" in lines[i]:
        rows.append(split_row(lines[i]))
        i += 1
    blocks.extend(render_table(header, aligns, rows))
    return i


def parse_quote(lines, i, n, blocks):
    qlines = []
    while i < n:
        m = QUOTE_RE.match(lines[i])
        if not m:
            break
        qlines.append(m.group(1))
        i += 1
    flat = []
    for ql in qlines:
        extra = 0
        while True:
            m2 = re.match(r"^ {0,3}>\s?(.*)$", ql)
            if m2:
                extra += 1
                ql = m2.group(1)
            else:
                break
        flat.append(("» " * extra) + ql)
    inner = md_to_blocks("\n".join(flat), _sanitize=False)
    group: list = []

    def flush_group():
        if not group:
            return
        body = "\n".join(g.html for g in group)
        vis = strip_tags(body)
        attr = " expandable" if (u16len(vis) > 400
                                 or vis.count("\n") + 1 > 5) else ""
        blocks.append(Block("<blockquote%s>%s</blockquote>" % (attr, body),
                            "quote"))
        group.clear()

    for ib in inner:
        if ib.kind in ("pre", "table_pre"):
            flush_group()
            blocks.append(ib)
        elif ib.kind == "quote":
            m = re.match(r"^<blockquote[^>]*>(.*)</blockquote>$",
                         ib.html, re.S)
            group.append(Block(m.group(1) if m else ib.html, "para"))
        else:
            group.append(ib)
    flush_group()
    return i


def parse_list(lines, i, n, blocks):
    counters: dict = {}
    out_lines: list = []
    last_text_col = None
    last_pad = ""

    def flush():
        if out_lines:
            blocks.append(Block("\n".join(out_lines), "list"))
            out_lines.clear()

    while i < n:
        line = lines[i]
        if not line.strip():
            j = i + 1
            while j < n and not lines[j].strip():
                j += 1
            if j < n and (BULLET_RE.match(lines[j])
                          or ORDERED_RE.match(lines[j])):
                i = j
                continue
            if j < n and last_text_col is not None and \
                    (len(lines[j]) - len(lines[j].lstrip(" "))) >= last_text_col:
                i = j
                continue      # continuation paragraph after a blank line
            break
        mb = BULLET_RE.match(line)
        mo = None if mb else ORDERED_RE.match(line)
        if not (mb or mo):
            lead = len(line) - len(line.lstrip(" "))
            if last_text_col is not None and lead >= last_text_col:
                ls = line.strip()
                if FENCE_OPEN_RE.match(ls):
                    flush()
                    i = parse_fence(lines, i, n, blocks, dedent=lead)
                    continue
                out_lines.append(last_pad + "  " + render_inline(ls))
                i += 1
                continue
            break
        m = mb or mo
        indent, text = m.group(1), m.group(3)
        depth = min(len(indent) // 2, 5)
        last_text_col = len(m.group(0)) - len(text)
        for d in [d for d in list(counters) if d > depth]:
            del counters[d]
        num = None
        if mo:
            counters[depth] = counters.get(depth, 0) + 1
            num = counters[depth]
        else:
            counters.pop(depth, None)
        glyph = GLYPHS[depth % len(GLYPHS)]
        tk = TASK_RE.match(text)
        if tk:
            glyph = "☑" if tk.group(1) in "xX" else "☐"
            text = tk.group(2)
            num = None
        last_pad = "   " * depth
        head = ("%d." % num) if num is not None else glyph
        out_lines.append("%s%s %s" % (last_pad, head, render_inline(text)))
        i += 1
    flush()
    return i


def _block_start(lines, i, n) -> bool:
    l = lines[i]
    return bool(FENCE_OPEN_RE.match(l) or ATX_RE.match(l) or HR_RE.match(l)
                or QUOTE_RE.match(l) or BULLET_RE.match(l)
                or ORDERED_RE.match(l) or is_table_start(lines, i, n))


def parse_para(lines, i, n, blocks):
    para = [lines[i]]
    i += 1
    while i < n:
        nl = lines[i]
        if not nl.strip():
            break
        if SETEXT_H1_RE.match(nl):
            blocks.append(render_heading(
                1, " ".join(x.strip() for x in para)))
            return i + 1
        if SETEXT_H2_RE.match(nl) and "|" not in para[-1]:
            blocks.append(render_heading(
                2, " ".join(x.strip() for x in para)))
            return i + 1
        if _block_start(lines, i, n):
            break
        para.append(nl)
        i += 1
    blocks.append(Block(render_inline("\n".join(para)), "para"))
    return i


def sanitize_nesting(html: str) -> str:
    """Safety net: close/reopen inline styles around code/pre (§8.7)."""
    parts = TOKEN_RE.split(html)
    out: list = []
    stack: list = []
    suspended: list = []
    inline_names = ("b", "i", "u", "s", "span", "a")
    for p in parts:
        if p and p.startswith("<") and TOKEN_RE.fullmatch(p):
            name = _tagname(p)
            if p.startswith("</"):
                out.append(p)
                for k in range(len(stack) - 1, -1, -1):
                    if _tagname(stack[k]) == name:
                        del stack[k]
                        break
                if name in ("code", "pre") and suspended:
                    reopen = suspended.pop()
                    out.extend(reopen)
                    stack.extend(reopen)
            else:
                if name in ("code", "pre"):
                    open_inline = [t for t in stack
                                   if _tagname(t) in inline_names]
                    for t in reversed(open_inline):
                        out.append("</%s>" % _tagname(t))
                        stack.remove(t)
                    suspended.append(open_inline)
                out.append(p)
                stack.append(p)
        else:
            out.append(p)
    return "".join(out)


def md_to_blocks(md: str, _sanitize: bool = True) -> list:
    md = normalize_md(md)
    if not md:
        return []
    lines = md.split("\n")
    blocks: list = []
    i, n = 0, len(lines)
    while i < n:
        line = lines[i]
        if not line.strip():
            i += 1
            continue
        if FENCE_OPEN_RE.match(line):
            i = parse_fence(lines, i, n, blocks)
            continue
        m = ATX_RE.match(line)
        if m:
            blocks.append(render_heading(len(m.group(1)), m.group(2)))
            i += 1
            continue
        if HR_RE.match(line):
            blocks.append(Block(HR_LINE, "hr"))
            i += 1
            continue
        if QUOTE_RE.match(line):
            i = parse_quote(lines, i, n, blocks)
            continue
        if is_table_start(lines, i, n):
            i = parse_table(lines, i, n, blocks)
            continue
        if BULLET_RE.match(line) or ORDERED_RE.match(line):
            i = parse_list(lines, i, n, blocks)
            continue
        i = parse_para(lines, i, n, blocks)
    if _sanitize:
        for b in blocks:
            if b.kind not in ("pre", "table_pre", "hr"):
                b.html = sanitize_nesting(b.html)
    return blocks


# ------------------------------------------------------------------ hybrid split
def split_code_segments(md: str) -> list:
    """Split markdown into ORDERED segments for the hybrid renderer:
      ('code', lang, body)  — a fenced code block (``` or ~~~)
      ('rich', markdown)    — everything else (prose/tables/lists/…)
    Order is preserved. Fence detection mirrors parse_fence(): >=3 backticks
    or tildes, up to 3 leading spaces, longer-outer-fence nesting (an inner
    ``` inside a ```` block stays in the body), and unclosed-at-EOF auto-close.
    The opening fence's indent is stripped from the body (CommonMark)."""
    md = (md or "").replace("\r\n", "\n").replace("\r", "\n")
    lines = md.split("\n")
    n = len(lines)
    segments: list = []
    rich_buf: list = []

    def flush_rich():
        text = "\n".join(rich_buf).strip("\n")
        rich_buf.clear()
        if text.strip():
            segments.append(("rich", text))

    i = 0
    while i < n:
        m = FENCE_OPEN_RE.match(lines[i])
        if m:
            indent = len(m.group(1))
            fence, lang = m.group(2), m.group(3)
            close_re = re.compile(
                r"^ {0,3}" + re.escape(fence[0]) + "{%d,}\\s*$" % len(fence))

            def dd(l):
                k = 0
                while k < indent and k < len(l) and l[k] == " ":
                    k += 1
                return l[k:]

            body: list = []
            i += 1
            while i < n:
                cl = dd(lines[i])
                if close_re.match(cl):
                    i += 1
                    break
                body.append(cl)
                i += 1
            flush_rich()
            segments.append(("code", (lang or "").strip(), "\n".join(body)))
            continue
        rich_buf.append(lines[i])
        i += 1
    flush_rich()
    return segments


def split_rich(md: str, limit: int = RICH_LIMIT) -> list[str]:
    """Chunk a rich segment on paragraph (\\n\\n) boundaries when it exceeds
    the UTF-8 byte limit. Rare — almost every segment fits in one message. A
    single paragraph wider than the limit is hard-split as a last resort."""
    if u8len(md) <= limit:
        return [md]
    parts: list = []
    cur: list = []
    curw = 0
    for para in md.split("\n\n"):
        pw = u8len(para)
        if pw > limit:
            if cur:
                parts.append("\n\n".join(cur))
                cur, curw = [], 0
            parts.extend(u8_hard_split(para, limit))
            continue
        add = pw + (2 if cur else 0)
        if curw + add > limit and cur:
            parts.append("\n\n".join(cur))
            cur, curw = [], 0
            add = pw
        cur.append(para)
        curw += add
    if cur:
        parts.append("\n\n".join(cur))
    return parts if parts else [md]


# ------------------------------------------------------------------ chunker
def _entities(s: str) -> int:
    return len(OPEN_TAG_RE.findall(s))


def _open_stack(frag: str) -> list:
    stack: list = []
    for tok in TOKEN_RE.findall(frag):
        name = _tagname(tok)
        if tok.startswith("</"):
            for k in range(len(stack) - 1, -1, -1):
                if _tagname(stack[k]) == name:
                    del stack[k]
                    break
        else:
            stack.append(tok)
    return stack


def _cut_index(s: str, budget: int) -> int:
    w = 0
    for idx, ch in enumerate(s):
        w += u16len(ch)
        if w > budget:
            return idx
    return len(s)


def _entity_cap_index(s: str, max_open: int) -> int:
    count = 0
    for m in OPEN_TAG_RE.finditer(s):
        count += 1
        if count > max_open:
            return m.start()
    return len(s)


def _pre_parts(html: str):
    m = re.match(r'^(<pre>(?:<code class="[^"]*">)?)', html)
    open_ = m.group(1) if m else "<pre>"
    close = "</code></pre>" if "<code" in open_ else "</pre>"
    body = html[len(open_):len(html) - len(close)]
    return open_, body, close


def split_pre(html: str, limit: int) -> list[str]:
    """Split a <pre> body on line boundaries; identical open/close on every
    part (close-and-reopen across chunks)."""
    open_, body, close = _pre_parts(html)
    budget = max(200, limit - u16len(open_) - u16len(close))
    parts: list = []
    cur: list = []
    curw = 0
    for line in body.split("\n"):
        lw = u16len(line)
        if lw > budget:
            if cur:
                parts.append(open_ + "\n".join(cur) + close)
                cur, curw = [], 0
            for seg in u16_hard_split(line, budget):
                parts.append(open_ + seg + close)
            continue
        add = lw + (1 if cur else 0)
        if curw + add > budget and cur:
            parts.append(open_ + "\n".join(cur) + close)
            cur, curw = [], 0
            add = lw
        cur.append(line)
        curw += add
    if cur:
        parts.append(open_ + "\n".join(cur) + close)
    return parts


def split_other(html: str, limit: int) -> list[str]:
    """Tag-balance-preserving split with cut preference:
    blank line > newline > sentence end > space > hard cut."""
    parts: list = []
    rest = html
    guard = 0
    # split on EITHER budget: u16 length OR entity count — a block under the
    # u16 limit but with >MAX_ENTITIES opening tags must still be split
    # (Telegram silently drops formatting past ~100 entities per message)
    while (u16len(rest) > limit
           or _entities(rest) > MAX_ENTITIES) and guard < 500:
        guard += 1
        budget = limit - 128
        hard = min(_cut_index(rest, budget),
                   _entity_cap_index(rest, MAX_ENTITIES - 6))
        if hard <= 0:
            hard = 1
        window = rest[:hard]
        cut = None
        for pat in ("\n\n", "\n", ". ", "! ", "? ", " "):
            p = window.rfind(pat)
            if p > max(16, hard // 4):
                cut = p if pat in ("\n\n", "\n") else p + len(pat)
                break
        if cut is None or cut <= 0:
            cut = hard
        head = rest[:cut]
        lt, gt = head.rfind("<"), head.rfind(">")
        if lt > gt:                       # would cut inside a <...> token
            cut = lt
            head = rest[:cut]
        me = re.search(r"&[A-Za-z#0-9]{0,8}$", head)
        if me and ";" not in head[me.start():]:   # inside an entity
            if me.start() > 0:
                cut = me.start()
                head = rest[:cut]
        stack = _open_stack(head)
        a_tags = [t for t in stack if _tagname(t) == "a"]
        if a_tags:                        # never cut inside <a>…</a>
            aidx = head.rfind(a_tags[-1])
            if aidx > 0:
                cut = aidx
                head = rest[:cut]
                stack = _open_stack(head)
        if cut <= 0:
            cut = hard
            head = rest[:cut]
            stack = _open_stack(head)
        closes = "".join("</%s>" % _tagname(t) for t in reversed(stack))
        piece = head.rstrip("\n ") + closes
        if strip_tags(piece).strip():
            parts.append(piece)
        rest = "".join(stack) + rest[cut:].lstrip("\n")
        if not strip_tags(rest).strip():
            rest = ""
            break
    if rest and strip_tags(rest).strip():
        parts.append(rest)
    return parts if parts else [html]


def chunk(blocks: list, prefix: str | None = None,
          max_chunks: int | None = None) -> list[str]:
    max_chunks = max_chunks or MAX_CHUNKS
    limit = LIMIT_RAW - SUFFIX_RESERVE
    pieces: list = []
    cur = ""

    def push():
        nonlocal cur
        if strip_tags(cur).strip():
            pieces.append(cur)
        cur = ""

    for b in blocks:
        h = b.html
        if not strip_tags(h).strip():
            continue
        joined = (cur + "\n\n" + h) if cur else h
        if u16len(joined) <= limit and _entities(joined) <= MAX_ENTITIES:
            cur = joined
            continue
        push()
        if u16len(h) <= limit and _entities(h) <= MAX_ENTITIES:
            cur = h
            continue
        if b.kind in ("pre", "table_pre"):
            sub = split_pre(h, limit)
        else:
            sub = split_other(h, limit)
        for p in sub[:-1]:
            pieces.append(p)
        cur = sub[-1] if sub else ""
        if cur and (u16len(cur) > limit or _entities(cur) > MAX_ENTITIES):
            # never push an over-budget remainder blindly — re-split it
            # (pre parts cannot exceed budgets; skip re-split for them)
            if b.kind not in ("pre", "table_pre"):
                sub = split_other(cur, limit)
                for p in sub[:-1]:
                    pieces.append(p)
                cur = sub[-1] if sub else ""
            if cur and (u16len(cur) > limit
                        or _entities(cur) > MAX_ENTITIES):
                push()      # last resort (guard-exhausted pathological input)
    push()
    if not pieces:
        return []
    if len(pieces) > max_chunks:
        pieces = pieces[:max_chunks - 1] + [TRUNC_NOTICE]
    if prefix:
        # reserve headroom: chunks are packed to LIMIT_RAW-SUFFIX_RESERVE, so
        # an unbounded owner-configured prefix could push chunk 1 past 4096
        if u16len(esc(prefix)) > PREFIX_MAX_U16:
            log("WARN", "MIRROR_PREFIX > %d u16 units (escaped) — truncated"
                % PREFIX_MAX_U16)
            while prefix and u16len(esc(prefix)) > PREFIX_MAX_U16:
                prefix = prefix[:-1]      # per-codepoint: surrogate-safe
        if prefix:
            pieces[0] = esc(prefix) + "\n" + pieces[0]
    if len(pieces) > 1:
        total = len(pieces)
        pieces = ["%s\n\n<i>(%d/%d)</i>" % (p, k, total)
                  for k, p in enumerate(pieces, 1)]
    return pieces


# ------------------------------------------------------------------ delivery
class SendResult:
    def __init__(self, ok, status=None, description="", message_id=None,
                 retry_after=None):
        self.ok = ok
        self.status = status
        self.description = description
        self.message_id = message_id
        self.retry_after = retry_after


def telegram_send(chunk_html: str, cfg: Cfg, plain: bool = False) -> SendResult:
    if cfg.proxy:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": cfg.proxy, "https": cfg.proxy}))
    else:
        opener = urllib.request.build_opener()
    params = {"chat_id": cfg.chat_id, "text": chunk_html,
              "link_preview_options": '{"is_disabled":true}'}
    if getattr(cfg, "thread_id", None) is not None:
        params["message_thread_id"] = str(cfg.thread_id)   # reply into topic
    if not plain:
        params["parse_mode"] = "HTML"
    body = urllib.parse.urlencode(params).encode("utf-8")
    req = urllib.request.Request(API_URL_TMPL.format(token=cfg.token),
                                 data=body)
    try:
        with opener.open(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        if data.get("ok"):
            return SendResult(True, 200, "",
                              (data.get("result") or {}).get("message_id"))
        return SendResult(False, 200, str(data.get("description", "")))
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            data = {}
        return SendResult(False, e.code, str(data.get("description", "")),
                          retry_after=(data.get("parameters") or {})
                          .get("retry_after"))
    except Exception as e:
        return SendResult(False, None, redact(repr(e)))


def telegram_send_rich(markdown: str, cfg: Cfg, thread_id=None) -> SendResult:
    """Rich path (Bot API 10.1): POST sendRichMessage with an InputRichMessage
    carrying native Markdown. Mirrors telegram_send()'s urllib+ProxyHandler
    transport. NEVER prints/logs the token (only redact()-ed on exception)."""
    if cfg.proxy:
        opener = urllib.request.build_opener(urllib.request.ProxyHandler(
            {"http": cfg.proxy, "https": cfg.proxy}))
    else:
        opener = urllib.request.build_opener()
    payload = {"chat_id": cfg.chat_id, "rich_message": {"markdown": markdown}}
    if thread_id is not None:
        payload["message_thread_id"] = thread_id
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        RICH_API_URL_TMPL.format(token=cfg.token), data=body,
        headers={"Content-Type": "application/json"})
    try:
        with opener.open(req, timeout=HTTP_TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
        if data.get("ok"):
            return SendResult(True, 200, "",
                              (data.get("result") or {}).get("message_id"))
        return SendResult(False, 200, str(data.get("description", "")))
    except urllib.error.HTTPError as e:
        try:
            data = json.loads(e.read().decode("utf-8", "replace"))
        except Exception:
            data = {}
        return SendResult(False, e.code, str(data.get("description", "")),
                          retry_after=(data.get("parameters") or {})
                          .get("retry_after"))
    except Exception as e:
        return SendResult(False, None, redact(repr(e)))


def _spool_chunk(session_id, cfg, reason, html):
    spool({"ts": time.time(), "session_id": session_id,
           "chat_id": cfg.chat_id, "reason": reason, "html": html})


def _send_one(chunk_html, cfg, send_func, session_id, idx, total, start):
    net_attempts = 0
    r429_used = False
    while True:
        if time.monotonic() - start > DEADLINE_S:
            log("ERROR", "deadline-abort at chunk %d/%d" % (idx + 1, total))
            _spool_chunk(session_id, cfg, "deadline", chunk_html)
            return False
        r = send_func(chunk_html, cfg, plain=False)
        if r.ok:
            log("INFO", "sent chunk %d/%d u16=%d message_id=%s"
                % (idx + 1, total, u16len(chunk_html), r.message_id))
            return True
        desc = (r.description or "").lower()
        if r.status == 400 and "parse entities" in desc:
            log("WARN", "html rejected: %s" % redact(r.description))
            r2 = send_func(html_to_plain(chunk_html), cfg, plain=True)
            if r2.ok:
                log("INFO", "plain fallback delivered %d/%d" % (idx + 1, total))
                return True
            log("ERROR", "plain fallback failed: %s" % redact(r2.description))
            _spool_chunk(session_id, cfg, "html-and-plain-rejected", chunk_html)
            return False
        if r.status == 400 and "too long" in desc:
            log("WARN", "too long (miscount?) — plain re-split")
            ok_all = True
            for piece in u16_hard_split(html_to_plain(chunk_html), 2000):
                rp = send_func(piece, cfg, plain=True)
                ok_all = ok_all and rp.ok
                time.sleep(PACING_S)
            if ok_all:
                return True
            _spool_chunk(session_id, cfg, "too-long-resplit-failed", chunk_html)
            return False
        if r.status == 429:
            if not r429_used:
                r429_used = True
                time.sleep(min(r.retry_after or 5, 15))
                continue
            _spool_chunk(session_id, cfg, "rate-limited", chunk_html)
            return False
        if r.status in (401, 403, 404):
            log("ERROR", "auth/api error %s: %s"
                % (r.status, redact(r.description)))
            _spool_chunk(session_id, cfg, "auth-%s" % r.status, chunk_html)
            return False
        if r.status == 400:
            r2 = send_func(html_to_plain(chunk_html), cfg, plain=True)
            if r2.ok:
                return True
            log("ERROR", "bad request: %s" % redact(r.description))
            _spool_chunk(session_id, cfg, "bad-request", chunk_html)
            return False
        # network error / 5xx: RETRIES with backoff 1 s then 3 s
        if net_attempts < RETRIES:
            time.sleep((1, 3)[min(net_attempts, 1)])
            net_attempts += 1
            continue
        log("ERROR", "send failed status=%s: %s"
            % (r.status, redact(r.description)))
        _spool_chunk(session_id, cfg, "network", chunk_html)
        return False


def deliver(chunks, cfg, send_func, session_id, start):
    delivered = 0
    for idx, ch in enumerate(chunks):
        if time.monotonic() - start > DEADLINE_S:
            log("ERROR", "deadline-abort before chunk %d/%d"
                % (idx + 1, len(chunks)))
            for rest in chunks[idx:]:
                _spool_chunk(session_id, cfg, "deadline", rest)
            break
        if not _send_one(ch, cfg, send_func, session_id, idx,
                         len(chunks), start):
            for rest in chunks[idx + 1:]:
                _spool_chunk(session_id, cfg, "aborted-after-failure", rest)
            break
        delivered += 1
        if idx < len(chunks) - 1:
            time.sleep(PACING_S)
    return delivered


def _deliver_rich_segment(md_seg, cfg, send_func, rich_send_func,
                          session_id, start, thread_id, prefix):
    """Deliver ONE rich segment via sendRichMessage (chunked on paragraph
    boundaries past RICH_LIMIT). If any rich POST is rejected (non-200 /
    ok=false), fall back to the EXISTING md->HTML converter path for what is
    not delivered yet. A 429 is waited out once first. Returns True iff
    delivered."""
    head = (prefix + "\n" + md_seg) if prefix else md_seg
    parts = split_rich(head)
    for idx, part in enumerate(parts):
        if time.monotonic() - start > DEADLINE_S:
            log("ERROR", "deadline-abort in rich segment")
            _spool_chunk(session_id, cfg, "deadline-rich", part)
            return False
        r = rich_send_func(part, cfg, thread_id)
        if r.status == 429:
            time.sleep(min(r.retry_after or 5, 15))
            r = rich_send_func(part, cfg, thread_id)
        if r.ok:
            log("INFO", "sent rich part %d/%d u8=%d message_id=%s"
                % (idx + 1, len(parts), u8len(part), r.message_id))
            if idx < len(parts) - 1:
                time.sleep(PACING_S)
            continue
        # FALLBACK: rich rejected -> HTML converter path for the rest
        if idx:                        # the prefix went with the first part
            md_seg, prefix = "\n\n".join(parts[idx:]), None
        log("WARN", "sendRichMessage failed status=%s (%s) -> HTML fallback"
            % (r.status, redact(r.description)))
        try:
            chunks = chunk(md_to_blocks(md_seg), prefix, cfg.max_chunks)
        except Exception:
            log("WARN", "rich-fallback renderer crash: %s"
                % redact(traceback.format_exc(limit=3)))
            chunks = [esc(p) for p in u16_hard_split(md_seg, 2000)]
        if not chunks or not strip_tags("".join(chunks)).strip():
            return True                # nothing renderable — treat as done
        delivered = deliver(chunks, cfg, send_func, session_id, start)
        return delivered == len(chunks)
    return True


def deliver_segments(segments, cfg, send_func, rich_send_func,
                     session_id, start, thread_id=None, prefix=None):
    """Deliver ordered rich/code segments (hybrid path):
      rich -> sendRichMessage (HTML fallback on failure)
      code -> HTML <pre><code> via the existing chunked HTML path.
    The prefix (MIRROR_PREFIX / interim ⚙️) is applied to the first segment
    that carries content. Returns True iff EVERY segment delivered — the
    caller marks the ledger only on True (mark-after-all-segments)."""
    first = True
    n = len(segments)
    for idx, seg in enumerate(segments):
        seg_prefix = prefix if first else None
        did_send = False
        if seg[0] == "code":
            _, lang, body = seg
            chunks = chunk([render_fence(body, lang)], seg_prefix,
                           cfg.max_chunks)
            if chunks:
                if deliver(chunks, cfg, send_func, session_id,
                           start) != len(chunks):
                    return False
                did_send = True
        else:
            md_seg = seg[1]
            if md_seg.strip():
                if not _deliver_rich_segment(md_seg, cfg, send_func,
                                             rich_send_func, session_id,
                                             start, thread_id, seg_prefix):
                    return False
                did_send = True
        if did_send:
            first = False
            if idx < n - 1:
                time.sleep(PACING_S)
    return True


# ------------------------------------------------------------------ pipeline
def _print_chunks(chunks):
    for i, c in enumerate(chunks, 1):
        print("--- chunk %d/%d u16=%d entities=%d ---"
              % (i, len(chunks), u16len(c), _entities(c)))
        print(c)


def _print_segments(segments, prefix=None):
    """Dry-run view of the hybrid split: '[RICH] …' / '[CODE lang] …' in
    order. Rich segments go to sendRichMessage; code to the HTML <pre> path."""
    if prefix:
        print("[PREFIX] %s" % prefix)
    for seg in segments:
        if seg[0] == "code":
            _, lang, body = seg
            print("[CODE %s] u8=%d lines=%d"
                  % (lang or "-", u8len(body), body.count("\n") + 1))
            print(body)
        else:
            md_seg = seg[1]
            print("[RICH] u8=%d parts=%d"
                  % (u8len(md_seg), len(split_rich(md_seg))))
            print(md_seg)


def _fallback(payload, cfg, send_func, session_id, start, dry,
              gate_ok=False):
    """gate_ok=True: the channel gate already PASSED on a readable transcript
    (§11 no-user-line-in-tail path) — stronger evidence than MIRROR_FORCE,
    so the force gate is bypassed. Missing-transcript callers keep the gate."""
    text = str(payload.get("last_assistant_message") or "").strip()
    if not text:
        return "fallback-empty"
    if text == SKIP_TEXT_EXACT:
        return "skip:compact-summary"
    if not cfg.force and not gate_ok:
        log("INFO", "fallback-no-gate (MIRROR_FORCE=1 to allow) sid=%s"
            % session_id[:8])
        return "skip:fallback-no-gate"
    key = "fb:" + hashlib.sha256(
        (session_id + text).encode("utf-8")).hexdigest()[:32]
    owned = acquire_lock()
    try:
        st = load_state()
        sess = st["sessions"].setdefault(
            session_id, {"keys": [], "ts": time.time()})
        if key in sess.get("keys", []):
            return "idempotent"
        try:
            chunks = chunk(md_to_blocks(text), cfg.prefix, cfg.max_chunks)
        except Exception:
            log("WARN", "renderer crash in fallback: %s"
                % redact(traceback.format_exc(limit=3)))
            chunks = [esc(p) for p in u16_hard_split(text, 2000)]
        if not chunks or not strip_tags("".join(chunks)).strip():
            return "empty-render"
        if dry:
            _print_chunks(chunks)
            return "mirror-dry"
        delivered = deliver(chunks, cfg, send_func, session_id, start)
        if delivered >= 1:
            sess["keys"] = list(sess.get("keys", [])) + [key]
            sess["ts"] = time.time()
            save_state(st)
        log("INFO", "sid=%s decision=mirror-fallback chunks=%d sent=%d"
            % (session_id[:8], len(chunks), delivered))
        return "mirror-fallback" if delivered else "mirror-failed"
    finally:
        if owned:               # never delete another process's live lock
            release_lock()


INTERIM_PREFIX = "⚙️"


def _run_interim(raw, cfg, send_func, rich_send_func, session_id, start,
                 dry, thread_id=None):
    """v2.1 PostToolUse pass: mirror completed narration blocks as they
    happen. Never touches the Stop path. A failed delivery simply leaves
    blocks unledgered — a later pass retries them; the final answer is
    still guaranteed by the Stop pass. Hybrid (cfg.rich) routes each block's
    prose to sendRichMessage and its code to the HTML <pre> path; a block is
    ledgered only after ALL its segments deliver."""
    tail = _tail_turn(raw)
    if isinstance(tail, Skip):
        return "interim-skip:" + tail.reason
    items = assemble_interim(tail[0], tail[1])
    if not items:
        return "interim-empty"
    if not acquire_lock():
        # another mirror process is mid-flight; the next pass picks these up
        return "interim-lock-busy"
    try:
        st = load_state()
        sess = st["sessions"].setdefault(
            session_id, {"keys": [], "ts": time.time()})
        known = set(sess.get("keys", []))
        fresh = [(k, t) for k, t in items if k not in known]
        if not fresh:
            return "interim-empty"
        sent = 0
        for key, text_md in fresh:
            if cfg.rich:
                try:
                    segments = split_code_segments(text_md)
                except Exception:
                    log("WARN", "interim splitter crash: %s -> legacy"
                        % redact(traceback.format_exc(limit=3)))
                    segments = None
                if segments is not None:
                    if not segments:
                        if not dry:
                            sess["keys"] = list(sess.get("keys", [])) + [key]
                            save_state(st)
                        continue
                    if dry:
                        _print_segments(segments, INTERIM_PREFIX)
                        sent += 1
                        continue
                    if not deliver_segments(segments, cfg, send_func,
                                            rich_send_func, session_id, start,
                                            thread_id, INTERIM_PREFIX):
                        log("WARN", "interim rich delivery failed sid=%s"
                            % session_id[:8])
                        break
                    sess["keys"] = list(sess.get("keys", [])) + [key]
                    sess["ts"] = time.time()
                    save_state(st)
                    sent += 1
                    continue
            # legacy per-block HTML path (MIRROR_RICH off / splitter crash)
            try:
                chunks = chunk(md_to_blocks(text_md), INTERIM_PREFIX,
                               cfg.max_chunks)
            except Exception:
                log("WARN", "interim renderer crash: %s — plain fallback"
                    % redact(traceback.format_exc(limit=3)))
                chunks = [esc(p) for p in u16_hard_split(text_md, 2000)]
            if not chunks or not strip_tags("".join(chunks)).strip():
                if not dry:                 # dry: never touch the real ledger
                    sess["keys"] = list(sess.get("keys", [])) + [key]
                    save_state(st)
                continue
            if dry:
                _print_chunks(chunks)   # dry: no ledger writes, no sends
                sent += 1
                continue
            delivered = deliver(chunks, cfg, send_func, session_id, start)
            if delivered < 1:
                log("WARN", "interim delivery failed sid=%s" % session_id[:8])
                break
            sess["keys"] = list(sess.get("keys", [])) + [key]
            sess["ts"] = time.time()
            save_state(st)
            sent += 1
        log("INFO", "sid=%s decision=interim blocks=%d sent=%d ms=%d"
            % (session_id[:8], len(fresh), sent,
               int((time.monotonic() - start) * 1000)))
        return "interim" if sent else "interim-failed"
    finally:
        release_lock()


def run(payload: dict, send_func=None, dry: bool = False,
        rich_send_func=None) -> str:
    """Top-level pipeline (§3). Returns a decision string for log/tests."""
    global _TOKEN
    send_func = send_func or telegram_send
    rich_send_func = rich_send_func or telegram_send_rich
    start = time.monotonic()
    ev = payload.get("hook_event_name")
    if ev not in (None, "Stop", "PostToolUse"):
        return "not-stop"
    if "agent_id" in payload:
        return "subagent"
    if os.path.exists(KILL_SWITCH):
        log("INFO", "kill-switch active")
        return "kill-switch"
    env = load_env()
    if str(env.get("MIRROR_ENABLED", "")).strip().lower() in ("0", "false",
                                                              "off"):
        return "disabled"
    token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    if token:
        _TOKEN = token
    if not token and not dry:
        log("ERROR", "config: no token")
        return "no-token"
    proxy = (env.get("TELEGRAM_PROXY") or "").strip()
    if not proxy:
        log("WARN", "config: no proxy — attempting direct (will fail loudly)")
    try:
        max_chunks = int(env.get("MIRROR_MAX_CHUNKS") or MAX_CHUNKS)
    except (TypeError, ValueError):
        max_chunks = MAX_CHUNKS
    # MIRROR_RICH: hybrid sendRichMessage path (default ON when key absent).
    rich_on = str(env.get("MIRROR_RICH", "1")).strip().lower() \
        not in ("0", "false", "off", "no")
    session_id = str(payload.get("session_id") or "unknown")
    # Read the transcript tail FIRST — reply-to-origin routing needs it.
    tp = norm_path(str(payload.get("transcript_path") or ""))
    raw = None
    if tp:
        try:
            with open(tp, "rb") as f:
                # Only the tail matters (gate substring + last-turn parse +
                # reply-to-origin tag). Bounding the read keeps peak memory
                # flat on huge, ever-growing transcripts.
                f.seek(0, os.SEEK_END)
                size = f.tell()
                f.seek(size - TAIL_READ_BYTES if size > TAIL_READ_BYTES else 0)
                raw = f.read()
        except OSError as e:
            log("WARN", "transcript unreadable: %r" % (e,))
    # Reply-to-origin: destination = chat_id (+ topic) of THIS turn's inbound
    # channel message; fall back to MIRROR_CHAT_ID/access.json (+ payload
    # thread) when the tail has no inbound tag.
    chat_id, thread_id = resolve_destination(raw, payload, env)
    if chat_id is None:
        if dry:
            chat_id = "0"
        else:
            log("ERROR", "config: no destination chat_id")
            return "no-chat-id"
    cfg = Cfg(token=token, proxy=proxy, chat_id=chat_id,
              prefix=(env.get("MIRROR_PREFIX") or "").strip() or None,
              max_chunks=max_chunks,
              force=str(env.get("MIRROR_FORCE", "")).strip() == "1",
              rich=rich_on, thread_id=thread_id)
    if raw is None:
        if ev == "PostToolUse":
            return "interim-skip:no-transcript"
        return _fallback(payload, cfg, send_func, session_id, start, dry)
    if GATE_SUBSTR not in raw:
        log("DEBUG", "gate-no-channel sid=%s" % session_id[:8])
        return "gate-no-channel"
    if ev == "PostToolUse":
        decision = _run_interim(raw, cfg, send_func, rich_send_func,
                                session_id, start, dry, cfg.thread_id)
        del raw
        return decision
    if dry:
        print("[DEST chat_id=%s thread_id=%s]" % (cfg.chat_id, cfg.thread_id))
    res = extract_turn(raw)
    del raw
    if isinstance(res, Skip):
        if res.reason == "no-user-line-in-tail":
            # §11: tail exceeded TAIL_PARSE_CAP but the channel gate DID pass
            # on this transcript -> engage last_assistant_message fallback,
            # bypassing the MIRROR_FORCE gate (gate evidence is stronger)
            log("INFO", "no-user-line-in-tail -> fallback sid=%s"
                % session_id[:8])
            return _fallback(payload, cfg, send_func, session_id, start,
                             dry, gate_ok=True)
        log("INFO", "skip: %s sid=%s" % (res.reason, session_id[:8]))
        return "skip:" + res.reason
    owned = acquire_lock()
    try:
        st = load_state()
        sess = st["sessions"].setdefault(
            session_id, {"keys": [], "ts": time.time()})
        known = set(sess.get("keys", []))
        items = list(res)
        while items and items[0][0] in known:
            items.pop(0)
        if not items:
            log("DEBUG", "idempotent sid=%s" % session_id[:8])
            return "idempotent"
        text_md = "\n\n".join(t for _, t in items).strip()
        new_keys = [k for k, _ in items]

        if cfg.rich:
            # HYBRID: split into ordered rich/code segments. Prose -> native
            # sendRichMessage (HTML fallback on failure); code -> HTML <pre>.
            # Ledger the whole turn only after EVERY segment delivers.
            try:
                segments = split_code_segments(text_md)
            except Exception:
                log("WARN", "splitter crash: %s — legacy HTML path"
                    % redact(traceback.format_exc(limit=3)))
                segments = None
            if segments is not None:
                if not segments:
                    return "empty-render"
                if dry:
                    _print_segments(segments, cfg.prefix)
                    return "mirror-dry"
                ok = deliver_segments(segments, cfg, send_func, rich_send_func,
                                      session_id, start, cfg.thread_id,
                                      cfg.prefix)
                if ok:
                    sess["keys"] = list(sess.get("keys", [])) + new_keys
                    sess["ts"] = time.time()
                    save_state(st)
                    log("INFO", "sid=%s decision=mirror-rich segments=%d "
                        "chars=%d ms=%d"
                        % (session_id[:8], len(segments), len(text_md),
                           int((time.monotonic() - start) * 1000)))
                    return "mirror"
                log("ERROR", "sid=%s hybrid delivery incomplete — "
                    "keys unmarked (retry next pass)" % session_id[:8])
                return "mirror-failed"

        plain_fb = False
        try:
            chunks = chunk(md_to_blocks(text_md), cfg.prefix, cfg.max_chunks)
        except Exception:
            log("WARN", "renderer crash: %s — plain fallback"
                % redact(traceback.format_exc(limit=3)))
            chunks = [esc(p) for p in u16_hard_split(text_md, 2000)]
            plain_fb = True
        if not chunks or not strip_tags("".join(chunks)).strip():
            return "empty-render"
        if dry:
            _print_chunks(chunks)
            return "mirror-dry"
        delivered = deliver(chunks, cfg, send_func, session_id, start)
        if delivered >= 1:
            sess["keys"] = list(sess.get("keys", [])) + new_keys
            sess["ts"] = time.time()
            save_state(st)
        else:
            log("ERROR", "0 chunks delivered — nothing marked in ledger")
        log("INFO",
            "sid=%s decision=mirror blocks=%d chars=%d chunks=%d sent=%d "
            "ms=%d%s" % (session_id[:8], len(new_keys), len(text_md),
                         len(chunks), delivered,
                         int((time.monotonic() - start) * 1000),
                         " plain" if plain_fb else ""))
        if delivered == len(chunks):
            return "mirror"
        return "mirror-partial" if delivered else "mirror-failed"
    finally:
        if owned:               # never delete another process's live lock
            release_lock()


# ------------------------------------------------------------------ replay
def replay_all(path: str, verbose: bool = True):
    """Whole-file replay: per-turn mirror/skip(reason) + totals."""
    with open(path, "rb") as f:
        raw = f.read()
    objs = []
    bad = 0
    for ln in raw.split(b"\n"):
        ln = ln.strip()
        if not ln:
            continue
        try:
            o = json.loads(ln)
        except Exception:
            bad += 1
            continue
        if isinstance(o, dict):
            objs.append(o)
    turns = []
    cur = None
    for o in objs:
        if is_real_user(o):
            cur = (o, [])
            turns.append(cur)
        elif cur is not None and _is_turn_assistant(o):
            cur[1].append(o)
    stats: dict = {}
    max_chars = 0
    # Baseline convention (research 560/391/169): "skip" counts only
    # turns with NO trailing text; compact-summary / manual-duplicate
    # turns DO have trailing text -> counted as mirror here (they are
    # still skipped live; annotated below).
    live_only = ("compact-summary", "manual-duplicate")
    for idx, (u, asst) in enumerate(turns, 1):
        res = assemble_turn(u, asst)
        if isinstance(res, Skip):
            if res.reason in live_only:
                decision = "mirror (live-skip:%s)" % res.reason
            else:
                decision = "skip:" + res.reason
        else:
            decision = "mirror"
            max_chars = max(max_chars,
                            len("\n\n".join(t for _, t in res)))
        stats[decision] = stats.get(decision, 0) + 1
        if verbose:
            print("turn %4d: %s" % (idx, decision))
    total = len(turns)
    mirrors = sum(v for k, v in stats.items() if k.startswith("mirror"))
    print("TOTALS: turns=%d mirror=%d skip=%d bad_lines=%d max_chars=%d"
          % (total, mirrors, total - mirrors, bad, max_chars))
    for k in sorted(stats):
        if k != "mirror":
            print("  %s: %d" % (k, stats[k]))
    return total, mirrors, total - mirrors, max_chars


# ------------------------------------------------------------------ demo doc
DEMO_MD = r'''# Telegram Mirror — демо форматирования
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
'''


# ------------------------------------------------------------------ CLI / hook
def _install_socket_guard():
    import socket

    def _blocked(*a, **k):
        raise RuntimeError("network disabled (selftest/dry-run)")

    socket.socket = _blocked
    socket.create_connection = _blocked


def _selftest() -> int:
    _install_socket_guard()
    import importlib.util
    import unittest
    test_path = os.path.join(HOOKS_DIR, "test_telegram_mirror.py")
    if not os.path.exists(test_path):
        print("selftest: %s not found" % test_path)
        return 1
    spec_ = importlib.util.spec_from_file_location(
        "test_telegram_mirror", test_path)
    mod = importlib.util.module_from_spec(spec_)
    sys.modules["test_telegram_mirror"] = mod
    spec_.loader.exec_module(mod)
    suite = unittest.defaultTestLoader.loadTestsFromModule(mod)
    result = unittest.TextTestRunner(
        verbosity=1, stream=sys.stdout).run(suite)
    return 0 if result.wasSuccessful() else 1


def _demo(dry: bool = False, send_func=None) -> int:
    global _TOKEN
    env = load_env()
    token = (env.get("TELEGRAM_BOT_TOKEN") or "").strip()
    if token:
        _TOKEN = token
    chunks = chunk(md_to_blocks(DEMO_MD), None)
    if dry:
        _print_chunks(chunks)
        return 0
    if not token:
        print("demo: no token configured")
        return 1
    chat_id = resolve_chat_id(env)
    if not chat_id:
        print("demo: chat_id unresolvable")
        return 1
    cfg = Cfg(token=token, proxy=(env.get("TELEGRAM_PROXY") or "").strip(),
              chat_id=chat_id)
    delivered = deliver(chunks, cfg, send_func or telegram_send,
                        "demo", time.monotonic())
    print("demo: delivered %d/%d chunks" % (delivered, len(chunks)))
    return 0 if delivered == len(chunks) else 1


def _hook_main():
    """Hook mode: silent, ALWAYS exits 0."""
    try:
        sys.stdout = io.StringIO()      # null sinks: nothing can reach
        sys.stderr = io.StringIO()      # Claude Code's hook-JSON parser
        data = b""
        try:
            data = sys.stdin.buffer.read()
        except Exception:
            pass
        payload = None
        try:
            payload = json.loads(data.decode("utf-8", "replace"))
            if not isinstance(payload, dict):
                payload = None
        except Exception:
            payload = None
        if payload is None:
            log("WARN", "bad-stdin")
        else:
            run(payload)
    except BaseException:
        try:
            log("ERROR", "hook crash: " + redact(traceback.format_exc()))
        except BaseException:
            pass
    sys.exit(0)


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    try:
        os.makedirs(HOOKS_DIR, exist_ok=True)
    except OSError:
        pass
    if not argv:
        _hook_main()                    # never returns
        return 0
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    args = list(argv)

    def val(flag):
        if flag in args:
            k = args.index(flag)
            if k + 1 < len(args):
                return args[k + 1]
        return None

    if "--selftest" in args:
        return _selftest()
    if "--render" in args:
        path = norm_path(val("--render") or "")
        with open(path, encoding="utf-8") as f:
            md = f.read()
        _print_chunks(chunk(md_to_blocks(md), None))
        return 0
    if "--demo" in args:
        if "--dry-run" in args:
            _install_socket_guard()
        return _demo(dry="--dry-run" in args)
    if "--dry-run" in args:
        _install_socket_guard()         # zero network in dry-run, guaranteed
        tr = val("--transcript")
        sf = val("--stdin-file")
        if tr:
            payload = {"transcript_path": norm_path(tr),
                       "session_id": "dry", "hook_event_name": "Stop"}
        elif sf:
            with open(norm_path(sf), encoding="utf-8") as f:
                payload = json.load(f)
        else:
            payload = json.loads(sys.stdin.read() or "{}")
        if "--all-turns" in args:
            path = norm_path(str(payload.get("transcript_path") or ""))
            replay_all(path)
            return 0
        decision = run(payload, dry=True)
        print("decision: %s" % decision)
        return 0
    print("usage: telegram_mirror.py [--dry-run [--transcript X] "
          "[--all-turns] [--stdin-file F]] | [--render F.md] | "
          "[--demo [--dry-run]] | [--selftest]")
    return 2


if __name__ == "__main__":
    if len(sys.argv) == 1:
        _hook_main()                    # always exits 0
    else:
        sys.exit(main())
