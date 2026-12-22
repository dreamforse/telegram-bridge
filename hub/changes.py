"""What a session changed: read from its transcript, shown as text and as one HTML page.

Only the Edit/Write tools leave a record there. Changes made by shell commands do not.
"""
import difflib
import html
import json
import os
import re


def unwrap(text):
    """Claude Code puts pasted text into a tag; for the reader it is an ordinary message."""
    return re.sub(r"</?pasted_content\b[^>]*>\n?", "", text).strip()


def prompts_and_edits(lines):
    """Transcript lines -> (prompts, edits), both in time order.

    prompt: {uuid, line, text, ts}; edit: {turn, file, before, after, new, patch}. `turn` is the index of
    the prompt that caused the edit; `before` and `after` are None if unknown (files above about 10 KB)."""
    prompts, edits = [], []
    for n, raw in enumerate(lines):
        if b'"user"' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if d.get("type") != "user" or d.get("isSidechain"):
            continue
        r = d.get("toolUseResult")
        if isinstance(r, dict) and r.get("filePath") and "structuredPatch" in r:
            edits.append({"turn": len(prompts) - 1, "file": r["filePath"], "before": r.get("originalFile"),
                          "after": after(r), "new": r.get("type") == "create", "patch": r["structuredPatch"] or []})
            continue
        c = (d.get("message") or {}).get("content")
        if isinstance(c, list):
            c = "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
        c = unwrap(c) if isinstance(c, str) else ""
        if (not c or d.get("isMeta") or d.get("isCompactSummary") or c.startswith(("<", "[Request interrupted"))
                or (d.get("origin") or {}).get("kind") not in (None, "human")):
            continue
        prompts.append({"uuid": d.get("uuid"), "line": n, "text": c, "ts": d.get("timestamp") or ""})
    return prompts, edits


def after(r):
    if isinstance(r.get("content"), str):
        return r["content"]
    old, new, text = r.get("oldString"), r.get("newString"), r.get("originalFile")
    if None in (old, new, text) or (old and old not in text):
        return None
    return text.replace(old, new) if r.get("replaceAll") else text.replace(old, new, 1)


def checkpoint(lines, uuid):
    """What `claude --rewind-files` does for a message: {path: name of the saved copy that comes back}.
    None: the file did not exist, False: unknown. The whole result is None if there is no checkpoint."""
    points, seen = {}, {}
    for raw in lines:
        if b'"file-history-' not in raw:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        if not str(d.get("type")).startswith("file-history-"):
            continue
        s = d.get("snapshot") or d
        files = s.get("trackedFileBackups") or ({d["trackingPath"]: d.get("backup")} if d.get("trackingPath") else {})
        files = {p: b if isinstance(b, dict) else {} for p, b in files.items()}
        key = d.get("snapshotMessageId") or s.get("messageId") or d.get("messageId")
        points[key] = files if d.get("snapshot") else {**points.get(key, {}), **files}
        for p, b in files.items():           # a file that was not known yet returns to its first copy
            if not seen.get(p):
                seen[p] = b if b.get("version") == 1 else {}
    if uuid not in points:
        return None
    return {p: points[uuid].get(p, b).get("backupFileName", False) for p, b in seen.items()}


def read(path):
    try:
        with open(path, encoding="utf-8-sig", newline="") as f:
            return f.read().replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError):
        return None


def split(text):
    text = (text or "").replace("\r\n", "\n")
    return text[:-1 if text.endswith("\n") else None].split("\n") if text else []


def flat(rows):
    """Recorded patches hold two spaces for every leading tab."""
    return [re.sub(r"^\t+", lambda m: "  " * len(m[0]), x.rstrip("\r")) for x in rows]


def walk(text, edits, back=False):
    """Lines of the text after the recorded patches, or before them (back). None if they do not fit."""
    if text is None:
        return None
    rows = flat(split(text))
    for e in reversed(edits) if back else edits:
        for h in reversed(e["patch"]):
            old, new = (flat(x[1:] for x in h["lines"] if x[:1] not in (c, "\\")) for c in "+-")
            was, now, at = (new, old, h["newStart"]) if back else (old, new, h["oldStart"])
            at = max(at - 1, 0)
            if rows[at:at + len(was)] != was:
                return None
            rows[at:at + len(was)] = now
    return rows


def rebuild(es, disk):
    """(diff, foreign) of edits whose full texts are not all in the transcript."""
    n, here = len(es), None if disk is None else flat(split(disk))
    known = [(k + 1, e["after"]) for k, e in enumerate(es)] + [(k, e["before"]) for k, e in enumerate(es)]
    known = sorted((x for x in known if x[1] is not None), key=lambda x: x[0])      # (number of edits done, text)
    k, text = known[0] if known else (n, disk)
    start = [] if es[0]["new"] else walk(text, es[:k], True)
    k, text = known[-1] if known else (n, disk)
    end = walk(text, es[k:])
    foreign = here != end if known else None     # the only text is the one on disk: nothing to compare with
    if end is None and es[0]["new"]:
        end, foreign = here or [], True
    if start is not None and end is not None:
        return compare(start, end), foreign
    return (["@@ -%d,%d +%d,%d @@" % tuple(h[x] for x in ("oldStart", "oldLines", "newStart", "newLines")) if x is None else x
             for e in es for h in e["patch"] for x in [None] + h["lines"]],
            True if walk(disk, es[-1:], True) is None else None)


def compare(a, b):
    return list(difflib.unified_diff(a, b, n=3, lineterm=""))[2:]


def entry(path, lines, new=False, foreign=False):
    return {"file": path, "lines": lines, "new": new, "foreign": foreign,
            "add": sum(x[:1] == "+" for x in lines), "rem": sum(x[:1] == "-" for x in lines)}


def net(edits, first_turn=0):
    """Total change per file from the given turn on:
    [{file, lines (unified diff), add, rem, new, foreign}]. `foreign`: the file on disk is no longer
    what the session wrote, so someone else (or a shell command) changed it afterwards. None: unknown."""
    files = {}
    for e in edits:
        if e["turn"] >= first_turn:
            files.setdefault(os.path.normcase(e["file"]), []).append(e)
    out = []
    for es in files.values():
        first, end, disk = es[0], es[-1]["after"], read(es[0]["file"])
        if end is not None and (first["new"] or first["before"] is not None):
            lines = compare(split(first["before"]), split(end))
            foreign = disk is None or split(disk) != split(end)
        else:
            lines, foreign = rebuild(es, disk)
        if lines:
            out.append(entry(first["file"], lines, first["new"] and first["before"] is None, foreign))
    return out


def untracked(t, root, names):
    """New files that git does not know yet -> the same list as net()."""
    out = []
    for name in names:
        path = os.path.join(root, name)
        try:
            kb, text = os.path.getsize(path) // 1024, None
            if os.path.islink(path) or not os.path.isfile(path):
                lines = [" (%s)" % t("link or folder")]
            else:
                text = read(path) if kb < 200 else None
                lines = [" (%s)" % (t("binary or large file, %d KB") % kb)] if text is None or "\0" in text else compare([], split(text))
        except OSError:
            lines = [" (%s)" % t("the file cannot be read")]
        out.append(entry(name, lines, True))
    return out


def from_git(text):
    """`git diff` output -> the same list as net()."""
    out = []
    for part in re.split(r"(?m)^(?=diff --git )", text)[1:]:
        head, _, body = part.partition("\n@@")
        name = re.search(r"(?m)^\+\+\+ b/(.+?)\t?$", head) or re.search(r"(?m)^--- a/(.+?)\t?$", head)
        if name and body:
            out.append(entry(name[1], ("@@" + body).rstrip("\n").split("\n"), "new file mode" in head))
    return out


def short(path, root):
    try:
        rel = os.path.relpath(path, root) if os.path.isabs(path) else path
    except ValueError:                       # another drive
        rel = path
    return (path if rel.startswith("..") else rel).replace("\\", "/")


def bar(add, rem, size=5):
    """GitHub-like squares."""
    total = add + rem
    if not total:
        return ""
    n = min(size, total)
    g = round(n * add / total)
    g = min(max(g, 1 if add else 0), n - (1 if rem else 0))
    return "🟩" * g + "🟥" * (n - g) + "⬜" * (size - n)


def pages(lines, limit=2800):
    """Split a diff into screens, at hunk borders where possible."""
    out, cur, size = [], [], 0
    for x in lines:
        x = x[:400]
        if cur and (size + len(x) > limit or (x.startswith("@@") and size > limit * 0.6)):
            out.append(cur)
            cur, size = [], 0
        cur.append(x)
        size += len(x) + 1
    return out + [cur] if cur else out or [[]]


CSS = """
:root{--bg:#f6f7f9;--card:#fff;--fg:#1c2128;--dim:#66707c;--line:#dfe3e8;--add:#e3f7e8;--add2:#a9e6b8;--rem:#fdeaea;--rem2:#f6b9b9;--hunk:#eaf1fd}
@media(prefers-color-scheme:dark){:root{--bg:#0f1318;--card:#171c23;--fg:#dde3ea;--dim:#8b96a3;--line:#2a323c;--add:#12301d;--add2:#1f6336;--rem:#3a1a1d;--rem2:#7d2b32;--hunk:#1a2638}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:16px/1.45 system-ui,sans-serif}
main{max-width:1100px;margin:auto;padding:16px 12px 60px}h1{font-size:22px;margin:8px 0 2px}.dim{color:var(--dim)}
.a{color:#2da44e}.r{color:#e5534b}nav{margin:14px 0}nav a{display:flex;gap:10px;padding:7px 0;border-bottom:1px solid var(--line);color:inherit;text-decoration:none}
nav a span:first-child{flex:1;overflow-wrap:anywhere}details{background:var(--card);border:1px solid var(--line);border-radius:10px;margin:14px 0;overflow:hidden}
summary{position:sticky;top:0;background:var(--card);padding:11px 14px;cursor:pointer;font-weight:600;border-bottom:1px solid var(--line);overflow-wrap:anywhere}
table{border-collapse:collapse;width:100%;font:13px/1.5 ui-monospace,Consolas,monospace}td{padding:0 8px;vertical-align:top;white-space:pre-wrap;overflow-wrap:anywhere}
td.n{width:1%;min-width:38px;text-align:right;color:var(--dim);user-select:none;white-space:nowrap}
tr.add{background:var(--add)}tr.rem{background:var(--rem)}tr.add b{background:var(--add2);font-weight:inherit}tr.rem b{background:var(--rem2);font-weight:inherit}
tr.h td{background:var(--hunk);color:var(--dim);padding:3px 8px}
"""


def mark(a, b):
    """Two versions of a line -> html with the changed words in <b>."""
    ta, tb = re.findall(r"\w+|\s+|[^\w\s]", a), re.findall(r"\w+|\s+|[^\w\s]", b)
    m = difflib.SequenceMatcher(None, ta, tb, autojunk=False)
    if len(ta) + len(tb) > 600 or m.ratio() < 0.4:
        return html.escape(a), html.escape(b)
    x, y = [], []
    for op, i, j, k, n in m.get_opcodes():
        p, q = html.escape("".join(ta[i:j])), html.escape("".join(tb[k:n]))
        x.append(p if op == "equal" or not p else "<b>%s</b>" % p)
        y.append(q if op == "equal" or not q else "<b>%s</b>" % q)
    return "".join(x), "".join(y)


def rows(lines):
    old = new = 0
    i, out = 0, []
    row = '<tr class="%s"><td class="n">%s</td><td class="n">%s</td><td>%s</td></tr>'
    while i < len(lines):
        x = lines[i]
        h = re.match(r"@@ -(\d+)(?:,\d+)? \+(\d+)", x)
        if h:
            old, new = int(h[1]), int(h[2])
            out.append('<tr class="h"><td colspan="3">%s</td></tr>' % html.escape(x))
        elif x[:1] in "+-" and x:
            rem = []
            while i < len(lines) and lines[i][:1] == "-":
                rem.append(lines[i][1:])
                i += 1
            add = []
            while i < len(lines) and lines[i][:1] == "+":
                add.append(lines[i][1:])
                i += 1
            pairs = [mark(a, b) for a, b in zip(rem, add)]
            for k, t in enumerate(rem):
                out.append(row % ("rem", old, "", "-" + (pairs[k][0] if k < len(pairs) else html.escape(t))))
                old += 1
            for k, t in enumerate(add):
                out.append(row % ("add", "", new, "+" + (pairs[k][1] if k < len(pairs) else html.escape(t))))
                new += 1
            continue
        elif not x.startswith("\\"):
            out.append(row % ("", old, new, html.escape(x) or " "))
            old, new = old + 1, new + 1
        i += 1
    return "".join(out)


def page(t, title, subtitle, files, root):
    nav, body = [], []
    for i, f in enumerate(files):
        name = html.escape(short(f["file"], root))
        nums = '<span class="a">+%d</span> <span class="r">−%d</span>' % (f["add"], f["rem"])
        nav.append('<a href="#f%d"><span>%s</span><span>%s</span></a>' % (i, name, nums))
        body.append('<details open id="f%d"><summary>%s %s%s</summary><table>%s</table></details>' % (
            i, name, nums, ' <span class="dim">%s</span>' % t("new") if f["new"] else "", rows(f["lines"])))
    return ('<!doctype html><html lang="%s"><meta charset="utf-8"><meta name="viewport" content="width=device-width,'
            'initial-scale=1"><title>%s</title><style>%s</style><main><h1>%s</h1><div class="dim">%s</div><nav>%s</nav>%s</main></html>'
            % (t.code, html.escape(title), CSS, html.escape(title), html.escape(subtitle), "".join(nav), "".join(body)))
