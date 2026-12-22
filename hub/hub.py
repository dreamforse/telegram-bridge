#!/usr/bin/env python3
"""Session hub: one Telegram private-chat topic per Claude Code background session.

Reads   `claude agents --json --all` (state) and the session transcript (*.jsonl).
Writes  to a live session: types into `claude attach <id>` through a pseudo
        terminal, so the process, its timers and background tasks stay alive;
        to a finished one: `claude --resume <sessionId> --bg -- <text>`.
        Resuming a session that is still alive makes a COPY of it, such a copy
        is discarded.
        Model, effort and permission mode are fixed when a session is created, so
        changing them continues the talk in a copy and moves the topic to that copy.
Config  ~/.claude/channels/session-hub/.env: TELEGRAM_BOT_TOKEN, OWNER_ID,
        TELEGRAM_PROXY, HUB_CWD, HUB_PERMISSION_MODE.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime

import requests

import changes
from groups import Groups, guest_safe

HOME = os.path.expanduser("~")
BASE = os.environ.get("SESSION_HUB_DIR") or os.path.join(HOME, ".claude", "channels", "session-hub")
STATE = os.path.join(BASE, "state.json")
INBOX = os.path.join(BASE, "inbox")
HUBS, LOCK = [], threading.RLock()       # several bots in one process share the sessions
LOCK_PORT = 47619
SYNC_S = 3
DRAFT_REFRESH_S = 4       # the timer in the status line ticks; a draft itself lives ~30 s
RICH_CHARS = 12000        # rich limit is 32768 bytes; Cyrillic takes 2 bytes per letter
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

SECRET_RE = re.compile(
    r"\b\d{8,11}:[\w-]{34,}|\b(?:sk|xai|ghp|gho|glpat|github_pat)[-_][\w-]{16,}|\bAIza[\w-]{30,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)")
ASSIGN_RE = re.compile(r"(?i)\b(\w*(?:password|passwd|secret|token|api_?key|пароль)\w*\s*[=:]\s*)(?!\*)[^\s`'\"|]{6,}")


def redact(s):
    return ASSIGN_RE.sub(r"\1***", SECRET_RE.sub("***", s or ""))


def split_md(text, limit=RICH_CHARS):
    """Split on paragraph/line borders; a code fence cut in half is closed and reopened."""
    out, cur, fence = [], "", None
    for line in text.splitlines(keepends=True):
        while len(line) > limit:
            line, rest = line[:limit], line[limit:]
            out.append(cur + line) if cur else out.append(line)
            cur, line = "", rest
        if len(cur) + len(line) > limit:
            out.append(cur + ("```" if fence else ""))
            cur = (fence + "\n") if fence else ""
        if line.lstrip().startswith("```"):
            fence = None if fence else line.strip()
        cur += line
    if cur.strip():
        out.append(cur)
    return out


def tool_line(name, inp):
    inp = inp or {}
    what = (inp.get("description") or inp.get("file_path") or inp.get("pattern")
            or inp.get("query") or inp.get("skill") or inp.get("command") or "")
    what = " ".join(str(what).split())
    if inp.get("file_path"):
        what = os.path.basename(what.replace("\\", "/"))
    return redact("⚙️ %s%s" % (name.split("__")[-1], (": " + what[:110]) if what else ""))


def parse_peer(origin):
    if isinstance(origin, dict) and origin.get("kind") == "peer" and origin.get("body"):
        return [("peer", origin.get("name") or "другая сессия", origin.get("from") or "", origin["body"].strip())]
    return []


def parse_output(c):
    """What a console command such as /context printed, without colors."""
    out = re.sub(r"\x1b\[[0-9;]*m", "", c[22:].split("</local-command-stdout>")[0]).strip()
    out = re.sub(r"(?m)^(?:[⛀⛁⛶⛝] ?){10} *", "", out)       # the picture of /context, unreadable on a phone
    out = re.sub(r"(?m)^ {10,}", "", re.sub(r"\n{3,}", "\n\n", out)).strip()
    return [("out", out)] if out else []


def quote(text, limit=1500):
    text = text if len(text) <= limit else text[:limit] + "…"
    return "> " + text.replace("\n", "\n> ")


def parse_entry(d):
    """Transcript line -> list of ('text', str, final) | ('tool', str) | ('user', str) | ('note', str)
    | ('peer', sender name, sender address, str) | ('sent', address, str) | ('out', str)."""
    if d.get("isSidechain"):
        return []
    if d.get("type") == "user" and parse_peer(d.get("origin")):
        return parse_peer(d["origin"])
    if d.get("isMeta") or d.get("isCompactSummary"):
        return []
    if d.get("type") == "system" and str(d.get("content")).startswith("<local-command-stdout>"):
        return parse_output(d["content"])
    if d.get("type") == "system":
        icon = {"away_summary": "※", "scheduled_task_fire": "⏰", "compact_boundary": "🗜"}.get(d.get("subtype"))
        return [("note", "%s %s" % (icon, d["content"].replace(" (turn off recaps in /config)", "")))] if icon and d.get("content") else []
    m = d.get("message") or {}
    c = m.get("content")
    if d.get("type") == "attachment":        # a message that arrived in the middle of a turn
        a = d.get("attachment") or {}
        if a.get("type") != "queued_command":
            return []
        peer = parse_peer(a.get("origin"))
        text = a.get("prompt")
        if isinstance(text, list):               # text with images
            text = "\n".join(x.get("text", "") for x in text if isinstance(x, dict) and x.get("type") == "text")
        text = changes.unwrap(text) if isinstance(text, str) else ""
        return peer or ([("user", text)] if text and not text.startswith("<") else [])
    if d.get("type") == "user":
        if isinstance(c, str) and c.startswith("<local-command-stdout>"):
            return parse_output(c)
        if isinstance(c, list) and not any(b.get("type") == "tool_result" for b in c if isinstance(b, dict)):
            c = "\n".join(b.get("text", "") for b in c if isinstance(b, dict) and b.get("type") == "text")
        c = changes.unwrap(c) if isinstance(c, str) else ""
        return [("user", c)] if c and not c.startswith(("<", "[Request interrupted")) else []
    if d.get("type") != "assistant" or not isinstance(c, list):
        return []
    out = []
    for b in c:
        if (b.get("text") or "").strip() == "No response requested.":
            continue                     # synthetic line that appears after an interrupted turn
        if b.get("type") == "thinking" and (b.get("thinking") or "").strip():
            out.append(("think", b["thinking"].strip()))
        elif b.get("type") == "text" and (b.get("text") or "").strip():
            out.append(("text", b["text"].strip(), m.get("stop_reason") == "end_turn"))
        elif b.get("type") == "tool_use":
            i = b.get("input") or {}
            if b.get("name") == "SendMessage" and i.get("message"):
                out.append(("sent", str(i.get("to")), str(i["message"])))
            out.append(("tool", tool_line(b.get("name") or "?", b.get("input"))))
    return out


def tool_command(inp):
    """First lines of the command itself, shown under the running step."""
    cmd = str((inp or {}).get("command") or "").strip()
    if not cmd:
        return ""
    lines = cmd.splitlines()
    return redact("\n".join("   " + x[:90] for x in lines[:3]) + ("\n   …" if len(lines) > 3 else ""))


def when(entry):
    """Entry timestamp -> unix time."""
    try:
        return datetime.fromisoformat(entry["timestamp"].replace("Z", "+00:00")).timestamp()
    except (KeyError, ValueError, AttributeError):
        return time.time()


def dur(sec):
    sec = max(0, int(sec))
    return "%dч %dм" % (sec // 3600, sec % 3600 // 60) if sec >= 3600 else (
        "%dм %dс" % (sec // 60, sec % 60) if sec >= 60 else "%dс" % sec)


def new_live():
    return {"steps": [], "tokens": {}, "start": time.time(), "draft": 0, "at": 0}


def track(lv, d):
    """Collect what the status line shows: steps, their time, tokens of the turn."""
    if d.get("isSidechain"):
        return
    m = d.get("message") or {}
    c = m.get("content")
    if d.get("type") == "user" and isinstance(c, str) and not d.get("isMeta"):
        lv.update(steps=[], tokens={}, start=when(d))
    elif d.get("type") == "user" and isinstance(c, list):
        for b in c:
            for st in lv["steps"]:
                if isinstance(b, dict) and b.get("tool_use_id") == st["id"]:
                    st["end"], st["err"] = when(d), bool(b.get("is_error"))
    elif d.get("type") == "assistant" and isinstance(c, list):
        n = (m.get("usage") or {}).get("output_tokens") or 0     # repeated for every block of a message
        lv["tokens"][m.get("id")] = max(n, lv["tokens"].get(m.get("id"), 0))
        for b in c:
            if b.get("type") == "tool_use":
                lv["steps"] = (lv["steps"] + [{
                    "id": b.get("id"), "line": tool_line(b.get("name") or "?", b.get("input"))[2:].strip(),
                    "cmd": tool_command(b.get("input")), "at": when(d), "end": None, "err": False}])[-30:]


def status_text(lv, now=None):
    now, out = now or time.time(), []
    for st in lv["steps"][-5:]:
        if st["end"]:
            out.append("%s %s · %s" % ("❌" if st["err"] else "✅", st["line"], dur(st["end"] - st["at"])))
        else:
            out.append("⏺ %s · %s" % (st["line"], dur(now - st["at"])) + ("\n" + st["cmd"] if st["cmd"] else ""))
    tok = sum(lv["tokens"].values())
    out.append("✻ Работаю %s%s" % (dur(now - lv["start"]), " · ↓ %s токенов" % (
        "%.1fк" % (tok / 1000) if tok >= 1000 else tok) if tok else ""))
    return "\n".join(out)


def last_tool(path):
    """What a subagent is doing now: the last tool call in its transcript."""
    try:
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - 60000))
            lines = f.read().splitlines()
    except OSError:
        return ""
    for raw in reversed(lines):
        if b'"tool_use"' not in raw:
            continue
        try:
            c = json.loads(raw)["message"]["content"]
            return next(tool_line(b["name"], b.get("input"))[2:].strip() for b in c if b.get("type") == "tool_use")
        except (ValueError, KeyError, TypeError, StopIteration):
            continue
    return ""


def running_agents(sid, now=None, root=None):
    """Unfinished workflows and subagents of a session, from the files Claude Code keeps:
    ([{id, name, phases, at, agents: [{label, phase, at, done, path}]}], [{label, at, path}])."""
    now, flows, solo = now or time.time(), [], []
    for base in glob.glob(os.path.join(root or os.path.join(HOME, ".claude", "projects"), "*", sid)):
        for d in glob.glob(os.path.join(base, "subagents", "workflows", "wf_*")):
            run, journal = os.path.basename(d), os.path.join(d, "journal.jsonl")
            files = glob.glob(os.path.join(d, "*"))
            seen = max([os.path.getmtime(f) for f in files] or [0])
            end = os.path.join(base, "workflows", run + ".json")
            if now - seen > 900 or os.path.isfile(end) and os.path.getmtime(end) >= seen - 1:
                continue
            agents = {}
            try:
                with open(journal, encoding="utf-8") as f:
                    for raw in f:
                        try:
                            j = json.loads(raw)
                        except ValueError:
                            continue
                        path = os.path.join(d, "agent-%s.jsonl" % j.get("agentId"))
                        if j.get("type") == "started":
                            meta = path[:-6] + ".meta.json"
                            agents[j["agentId"]] = {"label": j.get("label") or "агент", "phase": j.get("phase"), "done": False,
                                                    "at": os.path.getctime(meta) if os.path.isfile(meta) else now, "path": path}
                        elif j.get("agentId") in agents:
                            agents[j["agentId"]]["done"] = True
            except OSError:
                continue
            script = glob.glob(os.path.join(os.path.dirname(os.path.dirname(base)), "*", sid, "workflows", "scripts", "*-%s.js" % run))
            head = ""
            if script:
                with open(script[0], encoding="utf-8") as f:
                    head = f.read(4000).split("\n}")[0]
            flows.append({"id": run, "name": os.path.basename(script[0])[:-len(run) - 4] if script else run,
                          "phases": re.findall(r"title:\s*['\"]([^'\"]+)", head), "at": os.path.getctime(journal),
                          "agents": list(agents.values())})
        for meta in glob.glob(os.path.join(base, "subagents", "agent-*.meta.json")):
            path = meta[:-10] + ".jsonl"
            try:
                if now - os.path.getmtime(path) > 600:
                    continue
                with open(meta, encoding="utf-8") as f:
                    m = json.load(f)
            except (OSError, ValueError):
                continue
            if not m.get("finished"):
                solo.append({"label": m.get("description") or m.get("agentType") or "агент", "at": os.path.getctime(meta), "path": path})
    return flows, solo


def agents_text(flows, solo, now=None):
    now, out = now or time.time(), []

    def line(a):
        return "   ⏺ %s · %s%s" % (a["label"][:50], dur(now - a["at"]), "".join("\n      " + x[:70] for x in [last_tool(a["path"])] if x))
    for f in flows:
        done, live = sum(a["done"] for a in f["agents"]), [a for a in f["agents"] if not a["done"]]
        cur = next((a["phase"] for a in reversed(live or f["agents"]) if a["phase"]), None)
        out.append("🧩 %s · %s" % (f["name"], dur(now - f["at"])))
        if f["phases"]:
            at = f["phases"].index(cur) if cur in f["phases"] else 0
            out.append("   " + " → ".join(("✅ " if i < at else "▶ " if i == at else "") + p for i, p in enumerate(f["phases"][:6])))
        out.append("   Агенты: готово %d из %d" % (done, len(f["agents"])))
        out += [line(a) for a in live[:5]] + (["   … и ещё %d" % (len(live) - 5)] if len(live) > 5 else [])
    if solo:
        out += ["🤖 Агенты"] + [line(a) for a in solo[:5]]
    return "\n".join(out)


def is_busy(s):
    """A live process that is neither idle nor waiting for a person."""
    return bool(s and s.get("pid") and s.get("status") not in ("idle", "waiting"))


MODELS = ["fable", "opus", "sonnet", "haiku"]
EFFORTS = ["low", "medium", "high", "xhigh", "max", "ultracode"]
MODES = ["auto", "bypassPermissions", "acceptEdits", "plan", "manual"]
OPTIONS = {"model": MODELS, "effort": EFFORTS, "mode": MODES}
FLAG = {"model": "--model", "effort": "--effort", "mode": "--permission-mode"}
TITLE = {"model": "Модель", "effort": "Усилие", "mode": "Права"}
DROP = {"-n", "--name", "--model", "--effort", "--permission-mode"}


def merge_flags(saved, opts):
    """Saved start flags of a session with the changed options put on top."""
    out, i, cur = [], 0, {}
    saved = list(saved or [])
    if "--dangerously-skip-permissions" in saved:
        saved = [a for a in saved if a != "--dangerously-skip-permissions"] + ["--permission-mode", "bypassPermissions"]
    while i < len(saved):
        if saved[i] in DROP and i + 1 < len(saved):
            cur[saved[i]] = saved[i + 1]
            i += 2
        else:
            out.append(saved[i])
            i += 1
    for key, flag in FLAG.items():
        val = opts.get(key) or cur.get(flag)
        if val:
            out += [flag, val]
    return out


def open_questions(lines):
    """Questions of the last AskUserQuestion call that has no answer yet."""
    tid, qs = None, None
    for raw in lines:
        if b"AskUserQuestion" not in raw and tid is None:
            continue
        try:
            d = json.loads(raw)
        except ValueError:
            continue
        c = (d.get("message") or {}).get("content")
        if d.get("isSidechain") or d.get("isMeta") or c is None:
            continue
        if d.get("type") == "user":
            if isinstance(c, str) or any(b.get("tool_use_id") == tid for b in c if isinstance(b, dict)):
                tid, qs = None, None
        elif d.get("type") == "assistant" and isinstance(c, list):
            for b in c:
                if b.get("type") == "tool_use" and b.get("name") == "AskUserQuestion":
                    tid, qs = b.get("id"), (b.get("input") or {}).get("questions")
    return (tid, qs) if tid and qs else (None, None)


def clock(ts):
    try:
        t = datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone()
    except ValueError:
        return ""
    return t.strftime("%H:%M" if t.date() == datetime.now().date() else "%d.%m %H:%M")


def digest(path):
    try:
        with open(path, "rb") as f:
            return hashlib.sha256(f.read()).hexdigest()
    except OSError:
        return None


def meter(p):
    n = max(0, min(10, round(p / 10)))
    return ("🟥" if p >= 95 else "🟧" if p >= 80 else "🟩") * n + "⬜" * (10 - n)


def parse_usage(out):
    """Text of /usage -> ([(name, percent, reset)], notes)."""
    names = {"Current session": "Текущие 5 часов", "Current week (all models)": "Неделя, все модели"}
    limits = []
    for n, p, rest in re.findall(r"(?m)^(Current [^:\n]+): (\d+)% used(.*)$", out):
        reset = re.search(r"resets (.+?)(?: \(|$)", rest)
        limits.append((names.get(n) or n.replace("Current week (", "Неделя, ").rstrip(")"), int(p), reset[1] if reset else "?"))
    m = re.search(r"sign-in can end at any time from now until (\S+?)\.?\s", out)
    return limits, ["Вход в Claude истекает %s. На компьютере выполни `claude auth login`." % m[1]] if m else []


def side_answer(screen):
    """Answer in the /btw window: between the line with the question and the hint line."""
    lines = re.split(r"▔{20,}", screen)[-1].split("\n")
    end = max((i for i, x in enumerate(lines) if "esc to close" in x), default=len(lines))
    start = next((i for i, x in enumerate(lines) if x.strip().startswith("/btw")), -1) + 1
    while start < end and lines[start].strip():      # a long question takes several lines
        start += 1
    return "\n".join(re.sub(r"^ {1,4}", "", x.rstrip()) for x in lines[start:end]).strip() or None


class Console:
    """`claude attach` on a virtual screen: read what is shown, press keys."""

    def __init__(self, sid, rows=60):
        import pyte
        from winpty import PtyProcess
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}
        self.screen, self.guard = pyte.Screen(120, rows), threading.Lock()
        self.stream = pyte.Stream(self.screen)
        self.p = PtyProcess.spawn(["claude", "attach", sid[:8]], cwd=HOME, env=env, dimensions=(rows, 120))
        threading.Thread(target=self.reader, daemon=True).start()

    def reader(self):
        try:
            while True:
                data = self.p.read(65536)
                with self.guard:
                    self.stream.feed(data)
        except Exception:
            pass                             # the client was closed

    def __enter__(self):
        return self

    def __exit__(self, *a):
        self.p.terminate(force=True)

    def text(self):
        with self.guard:
            return "\n".join(x.rstrip() for x in self.screen.display)

    def wait(self, test, sec):
        end = time.time() + sec
        while time.time() < end:
            time.sleep(0.4)
            if test(self.text()):
                time.sleep(0.4)
                return bool(test(self.text()))
        return False

    def press(self, key):
        self.p.write(key)
        time.sleep(1)

    def type(self, text):
        """Paste and press Enter, but only after the text is visible in the input box."""
        self.p.write("\x1b[200~" + text.replace("\x1b", "") + "\x1b[201~")
        want = re.sub(r"\s+", "", text)[-12:]
        if not self.wait(lambda t: want in re.sub(r"\s+", "", t), 5):
            return False
        self.press("\r")
        return True


def spawned_id(out):
    m = re.search(r"backgrounded\s+\S+\s+([0-9a-f]{8})", out)
    return m.group(1) if m else None


class Hub(Groups):
    def __init__(self, base=None):
        self.base = base or BASE
        self.state = os.path.join(base, "state.json") if base else STATE
        self.env = {}
        for line in open(os.path.join(self.base, ".env"), encoding="utf-8"):
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                self.env[k] = v
        self.owner = int(self.env["OWNER_ID"])
        self.cwd = self.env.get("HUB_CWD") or HOME
        self.mode = self.env.get("HUB_PERMISSION_MODE") or "auto"
        self.lock = LOCK
        self.single = self.env.get("HUB_LAYOUT") == "single"     # one chat instead of topics
        self.sessions = {}      # sessionId -> last `claude agents` row
        self.hide = self.env.get("HUB_HIDE_PREFIX")      # sessions with such names get no topics
        self.tidy = False
        self.icon_ids = {}
        self.agents = {}                     # sessionId -> running_agents()
        self.asides = set()                  # sessions with an open /btw window
        self.usage_at = 0
        self.username = None
        self.metas = {}         # sessionId -> (transcript size, parsed details)
        self.live = {}          # sessionId -> runtime-only data (draft, activity)
        try:
            self.st = json.load(open(self.state, encoding="utf-8"))
        except FileNotFoundError:
            self.st = {"offset": 0, "known": None, "links": {}, "topic_names": {}}

        for key, val in (("defaults", {}), ("replaced", []), ("peers", {}), ("alerts", {}), ("places", {}), ("cur", None), ("msgs", {})):
            self.st.setdefault(key, val)
        for ln in self.st["links"].values():
            for key, val in (("opts", {}), ("ask", None), ("since", ""), ("card", None)):
                ln.setdefault(key, val)
        self.groups_init()
        HUBS.append(self)

    # ---- places ---------------------------------------------------------------
    # A positive number is a topic of the private chat. A negative one is a place without a topic:
    # a session in the "one chat" layout or a group.
    def new_place(self, chat):
        n = min([0] + [int(k) for k in self.st["places"]]) - 1
        self.st["places"][str(n)] = {"chat": chat}
        return n

    def where(self, topic):
        p = self.st["places"].get(str(topic)) if topic else None
        thread = p.get("thread") if p else topic
        return dict({"chat_id": p["chat"] if p else self.owner}, **({"message_thread_id": thread} if thread else {}))

    def me(self):
        if not self.username:
            self.username = (self.api("getMe").get("result") or {}).get("username")
        return self.username

    def quiet(self, topic):
        """Only final answers go to a group and to the sessions that are not open in the one chat."""
        return bool(self.group_of(topic)) or self.single and topic != self.st["cur"]

    # ---- plumbing -------------------------------------------------------------
    def log(self, *a):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + redact(" ".join(str(x) for x in a))
        with open(os.path.join(self.base, "hub.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def save(self):
        with self.lock:
            tmp = self.state + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.st, f, ensure_ascii=False, indent=1)
            os.replace(tmp, self.state)

    def api(self, method, _read=40, **params):
        url = "https://api.telegram.org/bot%s/%s" % (self.env["TELEGRAM_BOT_TOKEN"], method)
        proxies = {"https": self.env["TELEGRAM_PROXY"]} if self.env.get("TELEGRAM_PROXY") else None
        r = {}
        for _ in range(3):
            try:
                r = requests.post(url, json=params, proxies=proxies, timeout=(15, _read)).json()
            except requests.exceptions.ConnectTimeout:
                continue                    # nothing was sent: safe to repeat
            except (requests.exceptions.RequestException, ValueError) as e:
                # the text of the exception holds the URL with the token: log the type only
                return {"ok": False, "description": type(e).__name__}
            wait = (r.get("parameters") or {}).get("retry_after")
            if r.get("ok") or not wait or method.endswith("Draft"):
                break
            time.sleep(min(wait, 30) + 1)
        if not r.get("ok") and method != "getUpdates" and "not modified" not in str(r.get("description")):
            self.log("tg", method, r.get("description"))
        return r

    def claude(self, *args, cwd=None, timeout=60, extra=None):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}
        env.update(extra or {})
        p = subprocess.run(["claude", *args], cwd=cwd or HOME, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        return p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")

    def refresh(self):
        out = self.claude("agents", "--json", "--all")
        rows = json.loads(out[out.index("["):out.rindex("]") + 1])
        self.sessions = {r["sessionId"]: r for r in rows
                         if r.get("kind") == "background" and r.get("sessionId")
                         and not (self.hide and str(r.get("name")).startswith(self.hide))}
        return self.sessions

    # ---- sending --------------------------------------------------------------
    def say(self, thread, text, silent=False, buttons=None, reply_to=None):
        base, group = dict(self.where(thread), disable_notification=silent), self.group_of(thread)
        if group:
            text = guest_safe(text, self.private)
            reply_to = reply_to or self.st["places"][str(thread)].pop("reply", None)
        elif self.single and thread and thread != self.st["cur"]:
            text = "▫️ **%s**\n\n%s" % ((self.by_topic(thread)[1] or {}).get("name"), text)
        if reply_to:
            base["reply_parameters"] = {"message_id": reply_to, "allow_sending_without_reply": True}
        res = {}
        parts = split_md(redact(text))
        for i, part in enumerate(parts):
            kb = {"reply_markup": {"inline_keyboard": buttons}} if buttons and i == len(parts) - 1 else {}
            res = self.api("sendRichMessage", rich_message={"markdown": part}, **base, **kb)
            if not res.get("ok") and "Timeout" not in str(res.get("description")):
                if re.search(r"thread not found|TOPIC_(DELETED|ID_INVALID)", str(res.get("description"))):
                    self.unlink_topic(thread)
                    return res
                for j in range(0, len(part), 4000):
                    res = self.api("sendMessage", text=part[j:j + 4000], **base, **kb)
            if self.single and thread and not group and res.get("ok"):       # a reply goes to the same session
                self.st["msgs"] = dict(list(self.st["msgs"].items())[-300:], **{str(res["result"]["message_id"]): thread})
        return res

    def draft(self, sid, link, force=False):
        lv = self.live.setdefault(sid, new_live())
        now, busy = time.time(), is_busy(self.sessions.get(sid)) or force
        if not force and now - lv["at"] < DRAFT_REFRESH_S:
            return
        lv["draft"] = lv["draft"] or int(now * 10) % 2000000000 + 1
        lv["at"] = now
        if self.group_of(link["topic"]):
            return self.api("sendChatAction", action="typing", **self.where(link["topic"]))
        if self.quiet(link["topic"]):
            return
        self.api("sendMessageDraft", **self.where(link["topic"]),
                 draft_id=lv["draft"], text="\n\n".join(x for x in (
                     agents_text(*self.agents.get(sid, ([], []))), status_text(lv, now) if busy else "") if x)[:4000],
                 can_stop=bool(busy))         # Esc does not stop a background workflow

    def watch_agents(self, sid, ln):
        """Refresh the list of running agents; tell when a workflow has ended."""
        before, self.agents[sid] = self.agents.get(sid, ([], [])), running_agents(sid)
        live = {f["id"] for f in self.agents[sid][0]}
        for f in before[0]:
            if f["id"] in live:
                continue
            end = glob.glob(os.path.join(HOME, ".claude", "projects", "*", sid, "workflows", f["id"] + ".json"))
            try:
                with open(end[0], encoding="utf-8") as h:
                    d = json.load(h)
            except (IndexError, OSError, ValueError):
                continue
            self.say(ln["topic"], "%s Воркфлоу **%s**: %s · агентов %s · %s · %dк токенов" % (
                "🧩" if d.get("status") == "completed" else "⚠️", f["name"],
                {"completed": "готово", "failed": "ошибка", "killed": "остановлен"}.get(d.get("status"), d.get("status")),
                d.get("agentCount"), dur((d.get("durationMs") or 0) / 1000), (d.get("totalTokens") or 0) / 1000), silent=True)
        return bool(live)

    # ---- topics ---------------------------------------------------------------
    def link(self, sid, name, topic=None, from_start=False):
        with self.lock:
            if sid in self.st["links"]:
                return self.st["links"][sid]
            if not topic and self.single:
                topic = self.new_place(self.owner)
            if not topic:
                r = self.api("createForumTopic", chat_id=self.owner, name=(name or sid[:8])[:128])
                if not r.get("ok"):
                    return None
                topic = r["result"]["message_thread_id"]
            path = self.transcript(sid)
            ln = {"topic": topic, "name": name, "queue": [], "sent": [], "asked": None, "opts": {},
                  "ask": None, "since": "", "card": None, "offset": 0 if from_start or not path else os.path.getsize(path)}
            self.st["links"][sid] = ln
            self.st["known"] = sorted(set(self.st["known"] or []) | {sid})
            self.save()
            return ln

    def session_ref(self, name):
        """Name of a session, as a link when it has a topic."""
        name = re.sub(r" \[[0-9a-f]+\]$", "", name)
        label = "другая сессия" if name.startswith(("uds:", "bridge:")) else re.sub(r"[\[\]*`]", "", name)
        for ln in self.st["links"].values():
            if ln["name"] == name and ln["topic"] > 0 and self.me():
                return "[«%s»](https://t.me/%s/%d)" % (label, self.username, ln["topic"])
        return "**«%s»**" % label

    def by_topic(self, topic):
        for sid, ln in self.st["links"].items():
            if ln["topic"] == topic:
                return sid, ln
        return None, None

    def unlink_topic(self, topic):
        with self.lock:
            sid, _ = self.by_topic(topic)
            if sid:
                del self.st["links"][sid]
                self.live.pop(sid, None)
                self.save()
                self.log("unlinked", sid[:8])

    @staticmethod
    def transcript(sid):
        f = glob.glob(os.path.join(HOME, ".claude", "projects", "*", sid + ".jsonl"))
        return max(f, key=os.path.getmtime) if f else None

    def tail(self, sid, size=2_000_000):
        path = self.transcript(sid)
        if not path:
            return []
        with open(path, "rb") as f:
            f.seek(max(0, os.path.getsize(path) - size))
            return f.read().splitlines()

    def last_answer(self, sid):
        last = None
        for raw in self.tail(sid):
            try:
                for e in parse_entry(json.loads(raw)):
                    last = e[1] if e[0] == "text" else last
            except ValueError:
                pass
        return last

    @staticmethod
    def job(sid):
        """Extra details; not a stable interface, so everything read here is optional."""
        try:
            return json.load(open(os.path.join(HOME, ".claude", "jobs", sid[:8], "state.json"), encoding="utf-8"))
        except (OSError, ValueError):
            return {}

    def meta(self, sid):
        """Model, effort, mode, branch and context size from the transcript tail."""
        path = self.transcript(sid)
        size = os.path.getsize(path) if path else 0
        if self.metas.get(sid, (None,))[0] == size:
            return self.metas[sid][1]
        out = {}
        for raw in self.tail(sid):
            if not any(k in raw for k in (b'"assistant"', b'"permissionMode"', b'"ultra_effort_',
                                             b"<local-command-stdout>Ultracode on")):
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if d.get("isSidechain"):
                continue
            text = (d.get("message") or {}).get("content")
            if isinstance(text, str) and text.startswith("<local-command-stdout>Ultracode on"):
                out["ultra"] = True
            kind = str((d.get("attachment") or {}).get("type"))
            if kind.startswith("ultra_effort_"):
                out["ultra"] = kind == "ultra_effort_enter"
            if d.get("permissionMode"):
                out["mode"] = d["permissionMode"]
            m = d.get("message") or {}
            if d.get("type") == "assistant" and str(m.get("model", "")).startswith("claude"):
                u = m.get("usage") or {}
                out.update(model=m["model"], effort=d.get("effort"), branch=d.get("gitBranch"),
                           context=sum(u.get(k) or 0 for k in (
                               "input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens")))
        self.metas[sid] = (size, out)
        return out

    @staticmethod
    def state_name(r):
        if is_busy(r):
            return "🟢 работает"
        if r.get("status") == "waiting":
            return "❓ ждёт решения"
        return "🟡 ждёт тебя" if r.get("state") == "blocked" else "⚪ свободна"

    def card_text(self, sid, ln):
        r, m, pend = self.sessions.get(sid) or {}, self.meta(sid), ln["opts"]
        cwd = r.get("cwd") or "?"

        def opt(key, now):
            now = str(now or "?")
            return "%s → **%s** (со следующего сообщения)" % (now, pend[key]) if pend.get(key) else now
        rows = [("Состояние", self.state_name(r)), ("Проект", os.path.basename(cwd.rstrip("\\/"))),
                ("Папка", "`%s`" % cwd), ("Ветка", m.get("branch") or "—"),
                ("Модель", opt("model", m.get("model"))), ("Усилие", opt("effort", (m.get("effort") or "?") + (" + ultracode" if m.get("ultra") else ""))),
                ("Права", opt("mode", m.get("mode"))),
                ("Контекст", "%d тыс. токенов" % round(m.get("context", 0) / 1000)),
                ("ID", "`%s`" % sid[:8])]
        head = "**%s**" % (r.get("name") or ln["name"] or sid[:8])
        doing = " ".join(str(self.job(sid).get("detail") or "").split())[:200].replace("|", "/")
        return redact("%s\n\n| | |\n|---|---|\n%s%s" % (
            head, "\n".join("| %s | %s |" % x for x in rows), ("\n\n" + doing) if doing else ""))

    def card(self, sid, ln, new=False):
        """Pinned summary of the session; edited in place when something changes."""
        lv = self.live.setdefault(sid, new_live())
        if not new and not ln["card"] and ln["topic"] < 0:
            return
        if not new and ln["card"] and time.time() - lv.get("card_at", 0) < 30:
            return
        text = self.card_text(sid, ln)
        if not new and ln["card"]:
            lv["card_at"] = time.time()
            if text != lv.get("card"):
                lv["card"] = text
                self.api("editMessageText", chat_id=self.where(ln["topic"])["chat_id"], message_id=ln["card"],
                         rich_message={"markdown": text})
            return
        r = self.api("sendRichMessage", **self.where(ln["topic"]),
                     disable_notification=True, rich_message={"markdown": text})
        if r.get("ok"):
            ln["card"] = r["result"]["message_id"]
            lv["card"], lv["card_at"] = text, time.time()
            if ln["topic"] > 0:
                self.api("pinChatMessage", chat_id=self.owner, message_id=ln["card"], disable_notification=True)
            self.save()

    # ---- rename and fork --------------------------------------------------------
    def rename(self, sid, ln, name):
        name = " ".join(name.split())[:100]
        if not name:
            return self.say(ln["topic"], "Напиши так: `/rename новое имя`")
        with self.lock:
            row = self.refresh().get(sid) or {}
            if row.get("status") == "waiting":
                return self.say(ln["topic"], "Сначала ответь на вопрос сессии, потом переименую.")
            if row.get("pid"):
                ok = self.keys(sid, "/rename " + name)
            else:
                ok = spawned_id(self.claude("--resume", sid, "--bg", "--", "/rename " + name, cwd=row.get("cwd"))) == sid[:8]
            for _ in range(12):
                if not ok or (self.refresh().get(sid) or {}).get("name") == name:
                    break
                time.sleep(0.5)
            ok = (self.sessions.get(sid) or {}).get("name") == name
            if ok:
                ln["name"] = name
                if ln["topic"] > 0:
                    self.api("editForumTopic", chat_id=self.owner, message_thread_id=ln["topic"], name=name)
                self.save()
            return self.say(ln["topic"], "✏️ Сессия и тема теперь «%s»." % name if ok else
                            "⚠️ Имя пока не сменилось. Если сессия занята, сменится после хода.", silent=True)

    def fork(self, sid, ln, text):
        """A second session with the same history; the original goes on by itself."""
        with self.lock:
            row = self.refresh().get(sid) or {}
            if not self.transcript(sid):
                return self.say(ln["topic"], "В этой сессии ещё нечего продолжать.")
            flags = self.flags_of(sid, ln)
            names = {r.get("name") for r in self.sessions.values()}
            base = re.sub(r" · форк( \d+)?$", "", row.get("name") or ln["name"] or sid[:8])
            name = next(n for n in (base + " · форк" + (" %d" % i if i > 1 else "") for i in range(1, 99)) if n not in names)
            since = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
            out = self.claude("--resume", sid, "--bg", "--fork-session", "-n", name, *flags,
                              *(["--", text] if text else []), cwd=row.get("cwd"))
            sid8, new = spawned_id(out), None
            for _ in range(10):
                new = next((s for s in self.refresh() if sid8 and s.startswith(sid8)), None)
                if new or not sid8:
                    break
                time.sleep(1)
            if not new or new == sid:
                self.log("fork failed", sid[:8], out[:300])
                return self.say(ln["topic"], "⚠️ Форк не создался.")
            f = self.link(new, name, from_start=True)
            if not f:
                return None
            f.update(since=since, icon="📁")
            f["sent"] += [text] if text else []
            self.card(new, f)
            self.say(f["topic"], "🍴 Форк сессии %s: та же память, дальше они живут отдельно.%s" % (
                self.session_ref(ln["name"]), "" if text else " Пиши, что делаем."), silent=True)
            self.say(ln["topic"], "🍴 Создал %s." % self.session_ref(name), silent=True)
            self.save()
            return new

    # ---- screen of a live session ----------------------------------------------
    def console(self, sid, rows=200):
        return Console(sid, rows)

    def aside(self, sid, ln, question):
        """/btw: a side question. The session does not stop and does not remember it."""
        if not question:
            return self.say(ln["topic"], "Напиши так: `/btw вопрос`. Сессия не отвлечётся и не запомнит его.")
        with self.lock:
            row = self.refresh().get(sid) or {}
            if not row.get("pid"):
                return self.say(ln["topic"], "Сессия сейчас закрыта. Спроси обычным сообщением, оно её поднимет.")
            if row.get("status") == "waiting" or sid in self.asides:
                return self.say(ln["topic"], "Сейчас не выйдет: в сессии открыт вопрос или прошлый `/btw`.")
            self.asides.add(sid)
        threading.Thread(target=self.aside_work, args=(sid, ln, " ".join(question.split())), daemon=True).start()

    def aside_work(self, sid, ln, question):
        answer = None
        try:
            with self.console(sid) as c:
                if c.wait(lambda t: "❯" in t, 12) and c.type("/btw " + question):
                    if c.wait(lambda t: "esc to close" in t.split("▔▔▔")[-1] and "to copy" in t, 120):
                        answer = side_answer(c.text())
                    c.press("\x1b")
        except Exception as e:
            self.log("btw", type(e).__name__, str(e)[:200])
        finally:
            self.asides.discard(sid)
        self.say(ln["topic"], "💭 Вопрос в сторону\n\n%s\n\n%s" % (quote(question, 300), answer) if answer else
                 "⚠️ Ответ на `/btw` прочитать не удалось.")

    # ---- permission prompt -------------------------------------------------------
    def allow_once(self, sid, ln):
        """Press "1. Yes" in the open prompt, if it is still the one the owner saw."""
        with self.lock:
            row = self.refresh().get(sid) or {}
            if row.get("waitingFor") != "permission prompt" or self.job(sid).get("needs") != ln["asked"]:
                return self.say(ln["topic"], "Запрос уже неактуален.", silent=True)
            with self.console(sid, 60) as c:
                ok = c.wait(lambda t: re.search(r"❯ 1\. Yes\s*$", t, re.M), 10)
                if ok:
                    c.press("\r")
            return self.say(ln["topic"], "✅ Разрешил один раз." if ok else
                            "⚠️ Не нашёл кнопку на экране. Разреши на компьютере: `claude attach %s`" % sid[:8], silent=True)

    # ---- limits ------------------------------------------------------------------
    def usage(self, topic=None, alert=False):
        """Plan limits. `claude -p /usage` answers without a model call."""
        limits, notes = parse_usage(self.claude("-p", "/usage", "--strict-mcp-config", "--no-session-persistence",
                                                cwd=self.cwd, timeout=90))
        if not alert:
            if not limits:
                return self.say(topic, "⚠️ Claude не отдал лимиты. Попробуй ещё раз через минуту.")
            return self.say(topic, "**📊 Лимиты Claude**\n\n" + "\n\n".join(
                "**%s** · %d%%\n%s\n*сброс %s*" % (n, p, meter(p), reset) for n, p, reset in limits)
                + "".join("\n\n⚠️ " + x for x in notes))
        for name, p, reset in limits:
            step = 95 if p >= 95 else 80 if p >= 80 else 0
            key = name + "|" + reset
            if step > self.st["alerts"].get(key, 0):
                self.st["alerts"] = dict(list(self.st["alerts"].items())[-20:], **{key: step})
                self.save()
                self.say(None, "%s **%s: %d%% лимита**\n%s\n*сброс %s*" % (
                    "🔴" if step == 95 else "🟠", name, p, meter(p), reset))

    # ---- changes -----------------------------------------------------------------
    def lines(self, sid):
        path = self.transcript(sid)
        if not path:
            return []
        with open(path, "rb") as f:
            return f.read().splitlines(keepends=True)

    def changed(self, sid, scope):
        """scope: a - the whole session, l - since the last message, g - git."""
        cwd = (self.sessions.get(sid) or {}).get("cwd") or self.cwd
        if scope == "g":
            try:
                r = subprocess.run(["git", "-c", "core.quotepath=off", "diff", "HEAD", "--no-color", "--no-ext-diff"],
                                   cwd=cwd, capture_output=True, timeout=40, creationflags=NO_WINDOW)
                return changes.from_git(r.stdout.decode("utf-8", "replace")), cwd
            except (OSError, subprocess.SubprocessError) as e:
                self.log("git diff", str(e)[:200])
                return [], cwd
        prompts, edits = changes.prompts_and_edits(self.lines(sid))
        return changes.net(edits, len(prompts) - 1 if scope == "l" else -1), cwd

    def show_diff(self, topic, scope="a", idx=None, pg=0, msg=None):
        sid, ln = self.by_topic(topic)
        if not sid:
            return self.say(topic, "Эта команда работает в теме с сессией.")
        files, cwd = self.changed(sid, scope)
        cb = lambda *a: "df:" + ":".join(str(x) for x in (topic,) + a)
        if idx is not None and idx < len(files):
            f = files[idx]
            pp = changes.pages(f["lines"])
            pg = min(pg, len(pp) - 1)
            text = "**📄 %s**\n%s +%d −%d%s\n\n```diff\n%s\n```" % (
                changes.short(f["file"], cwd), changes.bar(f["add"], f["rem"]), f["add"], f["rem"],
                " · стр. %d из %d" % (pg + 1, len(pp)) if len(pp) > 1 else "",
                "\n".join(pp[pg]).replace("```", "ʼʼʼ"))
            nav = [{"text": t, "callback_data": cb(scope, idx, n)} for t, n in (("◀", pg - 1), ("▶", pg + 1))
                   if 0 <= n < len(pp)]
            near = [{"text": t, "callback_data": cb(scope, n, 0)} for t, n in (("⬆ Пред. файл", idx - 1),
                    ("⬇ След. файл", idx + 1)) if 0 <= n < len(files)]
            kb = [x for x in (nav, near) if x] + [[{"text": "← К списку", "callback_data": cb(scope)}]]
        else:
            names = {"a": "вся сессия", "l": "последний ход", "g": "git, не закоммичено"}
            add, rem = sum(f["add"] for f in files), sum(f["rem"] for f in files)
            text = "**📝 Изменения** · %s\n\n" % names[scope]
            if files:
                text += "Файлов: %d · **+%d −%d**\n\n| | Файл | |\n|---|---|---|\n" % (len(files), add, rem)
                text += "\n".join("| %s | `%s`%s | +%d −%d |" % (
                    changes.bar(f["add"], f["rem"]), changes.short(f["file"], cwd).replace("|", "/"),
                    " 🆕" if f["new"] else " ⚠️" if f["foreign"] else "", f["add"], f["rem"]) for f in files[:30])
                if any(f["foreign"] for f in files):
                    text += "\n\n⚠️ — файл потом менял кто-то ещё."
            else:
                text += "Изменений нет."
            if scope != "g":
                text += "\n\n*Правки через Bash сюда не попадают, их видно в «Git».*"
            kb = [[{"text": "%s  +%d −%d" % (os.path.basename(f["file"])[:36], f["add"], f["rem"]),
                    "callback_data": cb(scope, i, 0)}] for i, f in enumerate(files[:12])]
            kb.append([{"text": ("• " if k == scope else "") + t, "callback_data": cb(k)}
                       for k, t in (("l", "Последний ход"), ("a", "Сессия"), ("g", "Git"))])
            if files:
                kb.append([{"text": "🌐 Открыть целиком", "style": "primary", "callback_data": cb(scope, "html")}])
        if not msg:
            return self.say(topic, text, buttons=kb, silent=True)
        return self.api("editMessageText", chat_id=self.owner, message_id=msg,
                        rich_message={"markdown": redact(text)}, reply_markup={"inline_keyboard": kb})

    def send_diff_page(self, topic, scope):
        sid, ln = self.by_topic(topic)
        files, cwd = self.changed(sid, scope) if sid else ([], "")
        if not files:
            return self.say(topic, "Изменений нет.")
        page = changes.page(ln["name"] or sid[:8], time.strftime("Изменения на %d.%m.%Y %H:%M"), files, cwd)
        return self.document(topic, time.strftime("diff-%m%d-%H%M.html"), redact(page).encode("utf-8"),
                             "Файлов: %d. Открой в браузере." % len(files))

    def document(self, topic, name, data, caption):
        try:
            proxies = {"https": self.env["TELEGRAM_PROXY"]} if self.env.get("TELEGRAM_PROXY") else None
            return requests.post("https://api.telegram.org/bot%s/sendDocument" % self.env["TELEGRAM_BOT_TOKEN"], proxies=proxies,
                                 data=dict(self.where(topic), caption=caption, disable_notification=True), files={"document": (name, data)}, timeout=60).json()
        except (requests.RequestException, ValueError) as e:
            self.log("sendDocument", type(e).__name__)
            return self.say(topic, "⚠️ Файл отправить не удалось.")

    # ---- rewind ------------------------------------------------------------------
    def rewind_menu(self, sid, ln):
        prompts, edits = changes.prompts_and_edits(self.lines(sid))
        if len(prompts) < 2:
            return self.say(ln["topic"], "Откатывать пока нечего.")
        kb = []
        for i in range(len(prompts) - 1, max(0, len(prompts) - 9), -1):
            n = len({e["file"] for e in edits if e["turn"] == i})
            kb.append([{"text": "%s  %s%s" % (clock(prompts[i]["ts"]), " ".join(prompts[i]["text"].split())[:40],
                                             "  · 📄%d" % n if n else ""),
                        "callback_data": "rw:%d:%s" % (ln["topic"], prompts[i]["uuid"][:13])}])
        return self.say(ln["topic"], "**⏪ Откат**\n\nВыбери своё сообщение: вернусь к моменту **перед** ним. "
                        "Сначала покажу, что изменится.", buttons=kb, silent=True)

    def rewind_point(self, sid, key):
        lines = self.lines(sid)
        prompts, edits = changes.prompts_and_edits(lines)
        i = next((i for i, p in enumerate(prompts) if p["uuid"].startswith(key)), None)
        return (None,) * 5 if i is None else (lines, prompts, i, prompts[i], changes.net(edits, i))

    def rewind_preview(self, sid, ln, key):
        _, prompts, i, p, files = self.rewind_point(sid, key)
        if not p:
            return self.say(ln["topic"], "Этого сообщения в сессии уже нет.")
        cwd = (self.sessions.get(sid) or {}).get("cwd") or self.cwd
        text = "**⏪ Вернуться к моменту перед этим?**\n\n%s\n\nСессия забудет твоих сообщений: %d." % (
            quote(p["text"], 300), len(prompts) - i)
        if files:
            text += "\n\nФайлы, которые вернутся назад:\n" + "\n".join("- `%s` +%d −%d%s%s" % (
                changes.short(f["file"], cwd), f["add"], f["rem"], " 🆕 будет удалён" if f["new"] else "",
                " ⚠️ потом менял кто-то ещё, эти правки тоже пропадут" if f["foreign"] else "") for f in files[:20])
        text += "\n\n*Правки через Bash не откатываются. Откат можно отменить кнопкой.*"
        cb = lambda w: "rwd:%d:%s:%s" % (ln["topic"], key, w)
        kb = [[{"text": "💬 Только разговор", "callback_data": cb("t")}]]
        if files:
            kb += [[{"text": "💬📄 Разговор и файлы", "style": "danger", "callback_data": cb("b")}],
                   [{"text": "📄 Только файлы", "callback_data": cb("f")}]]
        return self.say(ln["topic"], text, buttons=kb, silent=True)

    def rewind(self, sid, ln, key, what):
        with self.lock:
            row = self.refresh().get(sid) or {}
            lines, _, _, p, files = self.rewind_point(sid, key)
            if not p:
                return self.say(ln["topic"], "Этого сообщения в сессии уже нет.")
            if is_busy(row) or row.get("status") == "waiting" or self.background_tasks(sid):
                return self.say(ln["topic"], "Сначала дождись конца хода и фоновых задач или нажми «Стоп»: "
                                "откат перезапускает сессию.")
            cwd = row.get("cwd") or self.cwd
            undo = {"sid": None, "files": [], "flags": self.flags_of(sid, ln)}
            if row.get("pid") and not self.halt(sid):        # neither rewind works on a live process
                return self.say(ln["topic"], "⚠️ Сессия не остановилась, попробуй ещё раз.")
            row = dict(row, pid=None)
            if what in "bf" and files:
                undo["files"] = self.backup([f["file"] for f in files])
                out = self.claude("-p", "--resume", sid, "--rewind-files", p["uuid"], cwd=cwd,
                                  extra={"CLAUDE_CODE_ENABLE_SDK_FILE_CHECKPOINTING": "1"})
                if "Files rewound" not in out:
                    self.log("rewind files", sid[:8], out[:300])
                    return self.say(ln["topic"], "⚠️ Файлы откатить не вышло, разговор я не трогал:\n```\n%s\n```" % out[-400:])
                for f in undo["files"]:
                    f["now"] = digest(f["path"])
            if what in "bt":
                new = self.cut(sid, ln, row, lines[:p["line"]], cwd)
                if not new:
                    self.restore(undo["files"])
                    return self.say(ln["topic"], "⚠️ Разговор откатить не вышло, вернул всё как было.")
                undo["sid"], sid = sid, new
            else:
                self.claude("--resume", sid, "--bg", cwd=cwd)            # wake it up again
            undo["at"] = len(self.lines(sid))
            ln["undo"] = undo
            self.save()
            return self.say(ln["topic"], "⏪ Готово: %s. Твоё сообщение было таким, можно поправить и отправить снова:\n\n%s" % (
                {"b": "разговор и файлы вернулись", "t": "разговор вернулся, файлы не тронуты",
                 "f": "файлы вернулись, разговор прежний"}[what], quote(p["text"])),
                buttons=[[{"text": "↩️ Отменить откат", "callback_data": "rwu:%d" % ln["topic"]}]])

    def cut(self, sid, ln, row, lines, cwd):
        """Continue from a shorter copy of the transcript. The original stays on disk for the undo."""
        new, old = str(uuid.uuid4()), self.transcript(sid)
        flags = self.flags_of(sid, ln)
        if row.get("pid") and not self.halt(sid):
            return None
        path = os.path.join(os.path.dirname(old), new + ".jsonl")
        with open(path, "wb") as f:
            f.write(b"".join(lines).replace(sid.encode(), new.encode()))
        history = os.path.join(HOME, ".claude", "file-history")
        if os.path.isdir(os.path.join(history, sid)):
            shutil.copytree(os.path.join(history, sid), os.path.join(history, new))
        out = self.claude("--resume", new, "--bg", "-n", row.get("name") or ln["name"], *flags, cwd=cwd)
        sid8, got = spawned_id(out), None
        for _ in range(10):
            got = next((s for s in self.refresh() if sid8 and s.startswith(sid8)), None)
            if got or not sid8:
                break
            time.sleep(1)
        if not got:
            self.log("rewind failed", sid[:8], out[:300])
            os.remove(path)
            return None
        self.move(sid, got, ln)
        self.retire(sid)
        return got

    def flags_of(self, sid, ln):
        g = self.group_of(ln["topic"])
        if g:
            return self.group_flags(g)
        m = self.meta(sid)
        opts = {k: v for k, v in (("effort", "ultracode" if m.get("ultra") else m.get("effort")), ("mode", m.get("mode"))) if v}
        flags = merge_flags(self.job(sid).get("respawnFlags"), dict(opts, **ln["opts"]))
        return flags if "--model" in flags or not m.get("model") else flags + ["--model", m["model"]]

    def move(self, sid, new, ln):
        """The topic follows the talk to another session."""
        path = self.transcript(new)
        ln.update(opts={}, queue=[], ask=None, asked=None,
                  since=time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
                  offset=os.path.getsize(path) if path else 0)
        self.st["links"][new] = self.st["links"].pop(sid)
        self.others(sid, new, ln)
        self.st["known"] = sorted(set(self.st["known"]) | {new})
        self.st["replaced"] = [s for s in self.st["replaced"] if s != new] + [sid]
        self.live.pop(sid, None)
        self.save()
        self.log("moved", sid[:8], "->", new[:8])

    def others(self, sid, new, ln):
        for o in HUBS:
            if o is self:
                continue
            o.st["known"] = sorted(set(o.st["known"] or []) | {new}) if sid in o.st["links"] else o.st["known"]
            if sid in o.st["links"]:
                x = o.st["links"][new] = o.st["links"].pop(sid)
                x.update(opts={}, ask=None, asked=None, since=ln["since"], offset=ln["offset"])
                o.live.pop(sid, None)
                o.st["replaced"] = [s for s in o.st["replaced"] if s != new] + [sid]
                o.save()
        for g in self.st["groups"].values():
            for c in g["chats"]:
                c["sid"] = new if c["sid"] == sid else c["sid"]

    def backup(self, paths):
        """Copies of the files before a rewind: [{path, copy}], copy is None for a missing file."""
        folder = os.path.join(os.path.dirname(self.state), "rewind", time.strftime("%Y%m%d-%H%M%S"))
        os.makedirs(folder, exist_ok=True)
        out = []
        for i, p in enumerate(paths):
            copy = os.path.join(folder, "%d-%s" % (i, os.path.basename(p))) if os.path.isfile(p) else None
            if copy:
                shutil.copy2(p, copy)
            out.append({"path": p, "copy": copy})
        return out

    def restore(self, files):
        """Undo of a file rewind. Files changed since then are left alone and returned."""
        left = []
        for f in files:
            if digest(f["path"]) != f.get("now", digest(f["path"])):
                left.append(f["path"])
            elif f["copy"]:
                os.makedirs(os.path.dirname(f["path"]), exist_ok=True)
                shutil.copy2(f["copy"], f["path"])
            elif os.path.isfile(f["path"]):
                os.remove(f["path"])
        return left

    def rewind_undo(self, sid, ln):
        with self.lock:
            u, row = ln.get("undo"), self.refresh().get(sid) or {}
            if not u:
                return self.say(ln["topic"], "Отменять нечего.")
            if is_busy(row) or self.background_tasks(sid):
                return self.say(ln["topic"], "Сессия работает. Останови её и нажми ещё раз.")
            fresh = changes.prompts_and_edits(self.lines(sid)[u["at"]:])[0]
            left = self.restore(u["files"])
            if u["sid"]:
                cwd = row.get("cwd") or self.cwd
                if row.get("pid") and not self.halt(sid):
                    return self.say(ln["topic"], "⚠️ Сессия не остановилась, попробуй ещё раз.")
                saved = [] if self.job(u["sid"]).get("respawnFlags") else ["-n", row.get("name") or ln["name"], *u["flags"]]
                out = self.claude("--resume", u["sid"], "--bg", *saved, cwd=cwd)
                if spawned_id(out) != u["sid"][:8]:
                    self.log("undo failed", out[:300])
                    return self.say(ln["topic"], "⚠️ Прежний разговор не поднялся. Он цел: `claude --resume %s`" % u["sid"])
                self.move(sid, u["sid"], ln)
                self.refresh()
                self.retire(sid)
            ln["undo"] = None
            self.save()
            return self.say(ln["topic"], "↩️ Вернул как было до отката." + (
                "\n\nФайлы изменились после отката, их не тронул:\n" + "\n".join("- `%s`" % x for x in left) if left else "")
                + ("\n\nНаписанное после отката осталось в `claude --resume %s`" % sid if fresh and u["sid"] else ""))

    # ---- topic icon -------------------------------------------------------------
    def icons(self):
        """Free topic icons: emoji without the variation selector -> custom emoji id."""
        if not self.icon_ids:
            for x in self.api("getForumTopicIconStickers").get("result") or []:
                self.icon_ids.setdefault(x["emoji"].replace("\ufe0f", ""), x["custom_emoji_id"])
        return self.icon_ids

    def show_icon(self, ln, row):
        """⚡ works, ❓ waits for a decision, otherwise the icon chosen by the owner (or 💬)."""
        want = "⚡" if is_busy(row) else "❓" if row.get("status") == "waiting" else ln.get("icon") or "💬"
        if ln["topic"] > 0 and want != ln.get("shown") and want in self.icons():
            r = self.api("editForumTopic", chat_id=self.owner, message_thread_id=ln["topic"],
                         icon_custom_emoji_id=self.icons()[want])
            if r.get("ok") or "not modified" in str(r.get("description")).lower():
                ln["shown"] = want

    def choose_icon(self, topic, val):
        sid, ln = self.by_topic(topic)
        if not ln or topic < 0:
            return self.say(topic, "Иконку можно задать в теме с сессией.")
        val = val.replace("\ufe0f", "")
        if val != "off" and val not in self.icons():
            keys = list(self.icons())[:96]       # Telegram allows 100 buttons
            kb = [[{"text": k, "callback_data": "ico:%d:%s" % (topic, k)} for k in keys[i:i + 8]]
                  for i in range(0, len(keys), 8)]
            return self.say(topic, ("Такой иконки у Telegram нет. " if val else "") + "Выбери иконку темы:", buttons=kb)
        with self.lock:
            ln["icon"] = None if val == "off" else val
            self.show_icon(ln, self.refresh().get(sid) or {})
            self.save()
        return self.say(topic, "Иконка темы: %s. Во время работы будет ⚡, при вопросе ❓." % (ln["icon"] or "💬"), silent=True)

    # ---- questions -------------------------------------------------------------
    def ask(self, sid, ln, tid, questions):
        ln["ask"] = {"id": tid, "n": int(time.time()) % 100000, "qs": questions, "i": 0,
                     "answers": [], "picked": [], "msg": None}
        self.show_question(ln)

    def question_view(self, ln):
        a = ln["ask"]
        q, total = a["qs"][a["i"]], len(a["qs"])
        opts = q.get("options") or []
        text = "❓ %s**%s**\n\n%s\n\nНажми кнопку или напиши свой вариант." % (
            "(%d из %d) " % (a["i"] + 1, total) if total > 1 else "", q.get("question"),
            "\n".join("%d. **%s**%s" % (i + 1, o.get("label"), " — " + o["description"] if o.get("description") else "")
                      for i, o in enumerate(opts)))
        kb = [[{"text": ("✅ " if i in a["picked"] else "") + "%d. %s" % (i + 1, str(o.get("label"))[:50]),
                "callback_data": "q:%d:%d:%d:%d" % (ln["topic"], a["n"], a["i"], i)}] for i, o in enumerate(opts)]
        if q.get("multiSelect"):
            kb.append([{"text": "Готово", "style": "success",
                        "callback_data": "q:%d:%d:%d:done" % (ln["topic"], a["n"], a["i"])}])
        return redact(text), kb

    def show_question(self, ln):
        text, kb = self.question_view(ln)
        r = self.say(ln["topic"], text, buttons=kb)
        ln["ask"]["msg"] = (r.get("result") or {}).get("message_id")
        self.save()

    def close_question(self, ln, note):
        a = ln["ask"]
        if a and a["msg"]:
            q = a["qs"][min(a["i"], len(a["qs"]) - 1)].get("question")
            self.api("editMessageText", chat_id=self.owner, message_id=a["msg"],
                     rich_message={"markdown": redact("❓ **%s**\n\n%s" % (q, note))})

    def answer(self, sid, ln, text):
        """Answer to the current question; the last one sends all answers to the session."""
        a = ln["ask"]
        self.close_question(ln, "✅ " + text)
        a["answers"].append(text)
        a["i"], a["picked"], a["msg"] = a["i"] + 1, [], None
        if a["i"] < len(a["qs"]):
            return self.show_question(ln)
        body = "Ответы на твои вопросы:\n" + "\n".join(
            "- «%s»: %s" % (q.get("question"), v) for q, v in zip(a["qs"], a["answers"]))
        ln["ask"] = None
        if not self.deliver(sid, body):
            ln["queue"].append(body)
        self.save()

    def on_question_button(self, topic, n, i, what):
        sid, ln = self.by_topic(int(topic))
        a = ln and ln["ask"]
        if not a or a["n"] != int(n) or a["i"] != int(i):
            return "Этот вопрос уже закрыт."
        q = a["qs"][a["i"]]
        if what != "done" and q.get("multiSelect"):
            a["picked"] = sorted(set(a["picked"]) ^ {int(what)})
            text, kb = self.question_view(ln)
            self.api("editMessageText", chat_id=self.owner, message_id=a["msg"],
                     rich_message={"markdown": text}, reply_markup={"inline_keyboard": kb})
            self.save()
            return None
        picked = a["picked"] if what == "done" else [int(what)]
        if not picked:
            return "Ничего не выбрано."
        self.answer(sid, ln, ", ".join(str(q["options"][k]["label"]) for k in picked))
        return None

    # ---- options ---------------------------------------------------------------
    def ultracode_live(self, topic):
        """Ultracode can be switched on inside a live session, without a restart.
        (Plain `/effort <level>` is not typed: it would also change the user's default.)"""
        with self.lock:
            sid, ln = self.by_topic(topic)
            row = self.refresh().get(sid) or {}
            if not row.get("pid") or row.get("status") == "waiting":
                return False
            path = self.transcript(sid)
            offset = os.path.getsize(path) if path else 0
            if not self.keys(sid, "/effort ultracode"):
                return False
            ln["opts"].pop("effort", None)
            on = False
            for _ in range(16):
                with open(self.transcript(sid), "rb") as f:
                    f.seek(offset)
                    on = b"Ultracode on" in f.read()
                if on:
                    break
                time.sleep(0.5)
            self.save()
            self.say(topic, "⚡ **Ultracode включён** в этой сессии, без перезапуска. Расход токенов заметно вырастет."
                     if on else "⚡ Команду ultracode передал, включится после текущего хода.")
            return True

    def choose(self, topic, key, val):
        """/model, /effort, /mode: for the session of the topic, or defaults for new ones."""
        _, ln = self.by_topic(topic) if topic else (None, None)
        if not val:
            kb = [[{"text": v, "callback_data": "opt:%d:%s:%s" % (topic or 0, key, v)}] for v in OPTIONS[key]]
            return self.say(topic, "%s %s:" % (TITLE[key], "этой сессии" if ln else "для новых сессий"), buttons=kb)
        val = {"bypass": "bypassPermissions", "default": "manual"}.get(val, val)
        if val not in OPTIONS[key] and not (key == "model" and re.fullmatch(r"claude-[\w.-]+", val)):
            return self.say(topic, "Не знаю «%s». Можно: %s." % (val, ", ".join(OPTIONS[key])))
        if val == "ultracode" and ln and self.ultracode_live(topic):
            return None
        with self.lock:
            (ln["opts"] if ln else self.st["defaults"])[key] = val
            self.save()
        warn = "\n\n⚠️ Сессия будет выполнять любые команды без спроса. Вернуть: /bypass off" \
            if val == "bypassPermissions" else ""
        return self.say(topic, "%s: **%s** — %s.%s" % (
            TITLE[key], val, "со следующего сообщения в этой теме" if ln else "для новых сессий", warn))

    # ---- session control --------------------------------------------------------
    def halt(self, sid):
        """Stop the process and wait until it is really gone."""
        self.claude("stop", sid[:8])
        for _ in range(20):
            if not (self.refresh().get(sid) or {}).get("pid"):
                time.sleep(1.5)          # the daemon releases the session slightly later
                return True
            time.sleep(0.5)
        return False

    def background_tasks(self, sid):
        """Shells/monitors running inside the session: `stop` would kill them."""
        return int((self.job(sid).get("inFlight") or {}).get("tasks") or 0)

    def keys(self, sid, text=None, esc=False):
        """Type into a live session like a person at the keyboard. The process is not restarted."""
        if sid in self.asides:
            return False
        from winpty import PtyProcess
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}
        p, buf = PtyProcess.spawn(["claude", "attach", sid[:8]], cwd=HOME, env=env, dimensions=(40, 160)), []

        def reader():
            try:
                while True:
                    buf.append(p.read(65536))
            except Exception:
                pass                         # the client was closed
        threading.Thread(target=reader, daemon=True).start()

        def plain(start=0):
            t = re.sub(r"\x1b\][^\x07]*\x07|\x1b\[[0-9;?<>=]*[ -/]*[@-~]", "", "".join(buf[start:]))
            return re.sub(r"\s+", "", t)
        try:
            end, last = time.time() + 12, -1
            while time.time() < end:         # wait for the first full screen
                if len(plain()) > 100 and (len(buf) == last or "❯" in plain()):
                    break
                last = len(buf)
                time.sleep(0.4)
            time.sleep(0.5)
            if esc:
                p.write("\x1b")
                time.sleep(1)
            if text is None:
                return True
            mark = len(buf)
            p.write("\x1b[200~" + text.replace("\x1b", "") + "\x1b[201~")
            want = re.sub(r"\s+", "", text)[-12:]
            for _ in range(20):
                time.sleep(0.25)
                seen = plain(mark)
                # Enter only after the text is visible in the input box: in an open
                # dialog it would press the selected button instead
                if want in seen or "Pastedtext" in seen:
                    p.write("\r")
                    time.sleep(1)
                    return True
            self.log("typed text is not visible", sid[:8])
            return False
        finally:
            p.terminate(force=True)

    def landed(self, sid, text, offset):
        """The session has written the message (or queued it) to its transcript."""
        want = json.dumps(text.strip(), ensure_ascii=False)[1:-1][:200].encode("utf-8")
        for _ in range(16):
            path = self.transcript(sid)
            if path:
                with open(path, "rb") as f:
                    f.seek(offset)
                    data = f.read()
                if want in data or (text.startswith("/") and b"<command-name>" in data):
                    return True
            time.sleep(0.5)
        return False

    def deliver(self, sid, text):
        with self.lock:
            ln, row = self.st["links"][sid], self.refresh().get(sid) or {}
            g = self.group_of(ln["topic"])
            if g and not row.get("cwd"):
                row = dict(row, name=ln["name"], cwd=self.group_cwd(str(self.st["places"][str(ln["topic"])]["chat"]), g))
            if ln["opts"] and not self.background_tasks(sid) and not is_busy(row):
                if row.get("pid") and not self.halt(sid):
                    return False
                return self.deliver_to_copy(sid, ln, row, text)
            if row.get("pid"):
                if row.get("status") == "waiting":       # close the dialog, then talk
                    self.keys(sid, esc=True)
                    for _ in range(10):
                        if self.refresh().get(sid, {}).get("status") != "waiting":
                            break
                        time.sleep(0.5)
                    else:
                        return False
                path = self.transcript(sid)
                offset = os.path.getsize(path) if path else 0
                ln["sent"] = (ln["sent"] + [text])[-20:]
                if not self.keys(sid, text):
                    ln["sent"].remove(text)
                    return False
                if text.startswith("/"):
                    time.sleep(1)
                    if self.refresh().get(sid, {}).get("waitingFor") == "dialog open":
                        self.keys(sid, esc=True)
                        self.say(ln["topic"], "Команда `%s` открывает окно, оно работает только на компьютере. "
                                 "Окно я закрыл." % text.split()[0])
                        self.save()
                        return True
                if not self.landed(sid, text, offset):
                    # Enter was pressed, so a repeat could send it twice: only tell the owner
                    self.log("no trace of the message", sid[:8])
                    not g and self.say(ln["topic"], "⏳ Команду передал, ответ придёт, когда сессия её выполнит."
                             if text.startswith("/") else "⚠️ Напечатал сообщение в сессию, но не вижу его в журнале. "
                             "Проверь на компьютере, прежде чем повторять.")
                self.draft(sid, ln, force=True)
                self.save()
                return True
            if g and "--restricted" not in (self.job(sid).get("respawnFlags") or []):
                return self.deliver_to_copy(sid, ln, row, text)      # never wake it without the limits
            for _ in range(2):
                out = self.claude("--resume", sid, "--bg", "--", text, cwd=row.get("cwd"))
                new = spawned_id(out)
                if new and new == sid[:8]:
                    ln["sent"] = (ln["sent"] + [text])[-20:]
                    self.live.pop(sid, None)
                    self.draft(sid, ln, force=True)
                    self.save()
                    return True
                self.log("deliver problem", sid[:8], out[:200])
                if new:                  # a copy was started: remove our copy, try again
                    self.claude("stop", new)
                    self.claude("rm", new)
                    self.st["known"] = sorted(set(self.st["known"]) | {
                        s for s in self.refresh() if s.startswith(new)})
                time.sleep(2)
            return False

    def retire(self, sid):
        """Take the stopped original of a moved talk off the session list. The transcript stays
        on disk (`claude --resume`). A session with its own worktree is left alone."""
        job = self.job(sid)
        if (self.sessions.get(sid) or {}).get("pid") or any("worktree" in k.lower() and v for k, v in job.items()):
            return
        self.log("retire", sid[:8], self.claude("rm", sid[:8]).strip()[:150])

    def deliver_to_copy(self, sid, ln, row, text):
        """Continue the talk in a copy started with the new options; the topic follows it."""
        flags = self.flags_of(sid, ln)
        since = time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime())
        name = row.get("name") or ln["name"] or sid[:8]
        out = self.claude("--resume", sid, "--bg", "-n", name, *flags, "--", text, cwd=row.get("cwd"))
        sid8, new = spawned_id(out), None
        for _ in range(10):
            new = next((s for s in self.refresh() if sid8 and s.startswith(sid8)), None)
            if new or not sid8:
                break
            time.sleep(1)
        if not new or new == sid:
            self.log("copy failed", sid[:8], out[:300])
            return False
        ln.update(opts={}, since=since, offset=0, sent=(ln["sent"] + [text])[-20:])
        self.st["links"][new] = self.st["links"].pop(sid)
        self.others(sid, new, ln)
        self.st["known"] = sorted(set(self.st["known"]) | {new})
        self.st["replaced"].append(sid)
        self.live.pop(sid, None)
        self.save()
        self.log("moved", sid[:8], "->", new[:8], " ".join(flags))
        self.draft(new, ln, force=True)
        self.retire(sid)
        return True

    def send_or_queue(self, sid, ln, text, msg_id):
        with self.lock:
            if ln["ask"] and not is_busy(self.refresh().get(sid)):
                return self.answer(sid, ln, text)
            if ln["opts"] and (is_busy(self.sessions.get(sid)) or self.background_tasks(sid)):
                self.say(ln["topic"], "Сообщение передаю сейчас. Новые настройки применю позже: для них сессию надо "
                         "перезапустить, а в ней идёт работа.", silent=True)
            if not self.deliver(sid, text):
                ln["queue"].append(text)
                self.save()
                self.say(ln["topic"], "🕓 Сейчас передать не вышло, повторю сам.", silent=True, reply_to=msg_id)

    def new_session(self, text, name=None, topic=None, flags=None, cwd=None):
        with self.lock:                  # sync must not see the session before it is linked
            name = (name or " ".join(text.split())[:40]).strip()
            flags = flags or merge_flags(["--permission-mode", self.mode], self.st["defaults"])
            out = self.claude("--bg", "-n", name, *flags, "--", text, cwd=cwd or self.cwd)
            sid8, sid = spawned_id(out), None
            for _ in range(10):
                sid = next((s for s in self.refresh() if sid8 and s.startswith(sid8)), None)
                if sid or not sid8:
                    break
                time.sleep(1)
            if not sid:
                self.log("spawn failed", out[:300])
                self.say(None if self.group_of(topic) else topic, "⚠️ Не удалось создать сессию:\n```\n%s\n```" % out[:500])
                return None
            ln = self.link(sid, name, topic, from_start=True)
            if ln:
                if self.single and not topic:
                    self.st["cur"] = ln["topic"]
                ln["sent"].append(text)
                self.card(sid, ln)
                self.draft(sid, ln, force=True)
                self.save()
            return sid

    # ---- incoming -------------------------------------------------------------
    def fetch(self, file_id, name):
        r = self.api("getFile", file_id=file_id)
        if not r.get("ok"):
            return None
        url = "https://api.telegram.org/file/bot%s/%s" % (self.env["TELEGRAM_BOT_TOKEN"], r["result"]["file_path"])
        try:
            data = requests.get(url, proxies={"https": self.env.get("TELEGRAM_PROXY")}, timeout=(15, 90)).content
        except requests.exceptions.RequestException:
            return None
        os.makedirs(INBOX, exist_ok=True)
        path = os.path.join(INBOX, "%d_%s" % (time.time() * 1000, re.sub(r"[^\w.\-]+", "_", name)[-80:]))
        with open(path, "wb") as f:
            f.write(data)
        return path

    def content(self, m):
        """Message -> prompt text. Voice is transcribed, files are saved and passed as paths."""
        text = m.get("text") or m.get("caption") or ""
        if m.get("voice"):
            path = self.fetch(m["voice"]["file_id"], "voice.ogg")
            if path:
                sys.path.insert(0, os.path.join(HOME, ".claude", "channels", "agents", "_runtime"))
                try:
                    import tools
                    text = tools.stt_transcribe(open(path, "rb").read())
                    self.say(m.get("message_thread_id"), "🎙 " + text, silent=True, reply_to=m["message_id"])
                except Exception as e:
                    self.log("stt", type(e).__name__)
        f = m.get("document") or m.get("video") or m.get("audio") or (m.get("photo") or [None])[-1]
        if f:
            path = self.fetch(f["file_id"], f.get("file_name") or ("photo.jpg" if m.get("photo") else "file.bin"))
            if path:
                text = (text + "\n\nФайл от пользователя из Telegram: " + path).strip()
            else:
                self.say(m.get("message_thread_id"), "⚠️ Файл не скачался (лимит бота 20 МБ).")
        return text.strip()

    def on_message(self, m):
        if (m.get("from") or {}).get("id") != self.owner or m["chat"]["type"] != "private":
            return
        topic = m.get("message_thread_id")
        if self.single:
            topic = self.st["msgs"].get(str((m.get("reply_to_message") or {}).get("message_id"))) or self.st["cur"]
            if topic and not self.by_topic(topic)[0]:
                topic = self.st["cur"] = None
            m = dict(m, message_thread_id=topic)
        if m.get("forum_topic_edited"):          # the owner renamed the topic in Telegram
            name = m["forum_topic_edited"].get("name")
            sid, ln = self.by_topic(topic)
            return self.rename(sid, ln, name) if sid and name and name != ln["name"] else None
        if m.get("forum_topic_created"):
            t = m["forum_topic_created"]
            if not t.get("is_name_implicit"):
                self.st["topic_names"][str(topic)] = t["name"]
                self.save()
            return
        sid, ln = self.by_topic(topic) if topic else (None, None)
        cmd = (m.get("text") or "").split("@")[0].split()
        cmd = cmd[0].lower() if cmd else ""
        if cmd in ("/start", "/help"):
            return self.say(topic, "**Хаб сессий Claude**\n\n- Тема = сессия: пиши в тему, ответ придёт сюда же.\n"
                            "- Новая тема = новая сессия.\n- /sessions — подключить уже идущие сессии.\n"
                            "- /info — карточка сессии; вне темы — сводка по всем.\n"
                            "- /model, /effort, /mode — настройки этой сессии; вне темы — для новых.\n"
                            "- /bypass и /bypass off — дать полный доступ и вернуть обычный.\n"
                            "- /rename имя — переименовать (или просто переименуй тему).\n"
                            "- /fork [текст] — новая тема с той же памятью.\n- /diff — что изменено в файлах, /rewind — откат, его можно отменить.\n- /btw вопрос — спросить, не отвлекая сессию.\n- /usage — лимиты.\n- /icon — смайлик темы; ⚡ и ❓ ставятся сами.\n- /stop — прервать текущий ход (как Esc).\n- /unlink — отвязать тему, сессию не трогать.\n\n"
                            "- /groups — группы, где бот отвечает.\n"
                            + ("- /chats — выбрать сессию, /new — начать новую. Ответ на сообщение уходит в его сессию.\n" if self.single else "")
                            + "\nДругие команды с косой чертой, например /compact, уходят в саму сессию.")
        if cmd == "/groups":
            return self.groups_menu()
        if cmd == "/new" and self.single:
            self.st["cur"] = None
            self.save()
            rest = (m["text"].split(None, 1) + [""])[1].strip()
            return self.new_session(rest) if rest else self.say(None, "Следующее сообщение начнёт новую сессию.")
        if cmd in ("/sessions", "/chats") and self.single:
            return self.choose_chat()
        if cmd == "/sessions":
            return self.list_sessions(topic)
        if cmd == "/info":
            return self.card(sid, ln, new=True) if sid else self.overview(topic)
        arg = ((m.get("text") or "").split() + ["", ""])[1]
        if cmd[1:] in OPTIONS:
            return self.choose(topic, cmd[1:], arg)
        if cmd in ("/rename", "/fork"):
            if not sid:
                return self.say(topic, "Эта команда работает в теме с сессией.")
            rest = (m["text"].split(None, 1) + [""])[1].strip()
            return self.rename(sid, ln, rest) if cmd == "/rename" else self.fork(sid, ln, rest)
        if cmd in ("/usage", "/cost"):
            return self.usage(topic)
        if cmd in ("/diff", "/rewind", "/undo", "/btw"):
            if not sid:
                return self.say(topic, "Эта команда работает в теме с сессией.")
            if cmd == "/btw":
                return self.aside(sid, ln, (m["text"].split(None, 1) + [""])[1].strip())
            self.refresh()
            return self.show_diff(topic, "g" if arg == "git" else "a") if cmd == "/diff" else self.rewind_menu(sid, ln)
        if cmd == "/icon":
            return self.choose_icon(topic, arg)
        if cmd == "/bypass":
            return self.choose(topic, "mode", "auto" if arg.lower() == "off" else "bypassPermissions")
        if cmd in ("/stop", "/unlink"):
            if not sid:
                return self.say(topic, "В этой теме нет сессии.")
            return self.stop(sid) if cmd == "/stop" else (
                self.say(topic, "Отвязал. Сессия продолжает жить сама."), self.unlink_topic(topic))
        text = self.content(m)
        if not text:
            return
        if sid:
            self.send_or_queue(sid, ln, text, m["message_id"])
        else:
            self.new_session(text, self.st["topic_names"].pop(str(topic), None), topic)

    def stop(self, sid):
        """Esc: break the current turn, keep the process with its timers and background tasks."""
        with self.lock:
            ln = self.st["links"].get(sid)
            if not ln:
                return
            dropped, ln["queue"], ln["ask"] = len(ln["queue"]), [], None
            row = self.refresh().get(sid) or {}
            active = is_busy(row) or row.get("status") == "waiting"
            if active:
                self.keys(sid, esc=True)
                for _ in range(10):
                    row = self.refresh().get(sid) or {}
                    active = is_busy(row) or row.get("status") == "waiting"
                    if not active:
                        break
                    time.sleep(0.5)
            self.live.pop(sid, None)
            self.save()
            self.say(ln["topic"], ("⚠️ Ход не прервался, попробуй ещё раз." if active else
                                   "⏹ Прервал. Таймеры и фоновые задачи не тронуты, пиши дальше.")
                     + (" Снято с очереди: %d." % dropped if dropped else ""))

    def overview(self, topic):
        with self.lock:
            rows = []
            for sid, r in self.refresh().items():
                if sid not in self.st["replaced"]:
                    m = self.meta(sid)
                    rows.append("| %s%s | %s | %s | %s | %s |" % (
                        "📌 " if sid in self.st["links"] else "", (r.get("name") or r["id"]).replace("|", "/")[:45],
                        self.state_name(r), os.path.basename((r.get("cwd") or "?").rstrip("\\/")),
                        (m.get("model") or "?").replace("claude-", ""), "%dк" % round(m.get("context", 0) / 1000)))
        self.say(topic, "**Сессии: %d** (📌 — есть тема)\n\n| Сессия | Состояние | Проект | Модель | Контекст |\n"
                 "|---|---|---|---|---|\n%s" % (len(rows), "\n".join(rows)))

    def choose_chat(self):
        """The one chat: pick the session it talks to."""
        with self.lock:
            rows = [(s, r) for s, r in self.refresh().items() if s not in self.st["replaced"]
                    and not any(s in o.st["links"] and o.group_of(o.st["links"][s]["topic"]) for o in HUBS)]
            cur, _ = self.by_topic(self.st["cur"])
        icon = lambda r: "🟢" if is_busy(r) else "🟡" if r.get("state") == "blocked" else "⚪"
        rows.sort(key=lambda x: (not x[1].get("pid"), -(x[1].get("startedAt") or 0)))
        kb = [[{"text": "%s%s %s" % ("✅ " if s == cur else "", icon(r), (r.get("name") or s[:8])[:50]),
                "callback_data": "sel:" + s[:8]}] for s, r in rows[:40]]
        self.say(None, "С какой сессией говорить (🟢 работает, 🟡 ждёт тебя, ⚪ свободна)?\n\n*Ответ на сообщение бота уходит "
                 "в ту сессию, от которой оно пришло.*", buttons=kb + [[{"text": "➕ Новая", "callback_data": "sel:new", "style": "primary"}]])

    def select(self, key):
        with self.lock:
            sid = next((s for s in self.refresh() if s.startswith(key)), None)
            if not sid:
                self.st["cur"] = None
                self.save()
                return self.say(None, "Следующее сообщение начнёт новую сессию." if key == "new" else "Этой сессии уже нет.")
            ln = self.st["links"].get(sid) or self.link(sid, self.sessions[sid].get("name"))
            self.st["cur"] = ln["topic"]
            self.save()
            last = self.last_answer(sid)
            self.card(sid, ln, new=True)
            self.say(ln["topic"], "Последний ответ:\n\n" + last if last else "Сессия открыта, пиши.", silent=True)

    def list_sessions(self, topic):
        with self.lock:
            rows = [r for s, r in self.refresh().items()
                    if s not in self.st["links"] and s not in self.st["replaced"]]
        icon = lambda r: "🟢" if is_busy(r) else "🟡" if r.get("state") == "blocked" else "⚪"
        rows.sort(key=lambda r: -(r.get("startedAt") or 0))
        kb = [[{"text": "%s %s" % (icon(r), (r.get("name") or r["id"])[:55]),
                "callback_data": "link:" + r["id"]}] for r in rows[:40]]
        if len(kb) > 1:
            kb.append([{"text": "Подключить все (%d)" % len(rows), "callback_data": "linkall:", "style": "primary"}])
        self.say(topic, "Подключить сессию (🟢 работает, 🟡 ждёт тебя, ⚪ закончила):" if kb
                 else "Все сессии уже подключены.", buttons=kb or None)

    def on_callback(self, q):
        if (q.get("from") or {}).get("id") != self.owner:
            return
        act, _, rest = (q.get("data") or "").partition(":")
        if act == "q":
            with self.lock:
                note = self.on_question_button(*rest.split(":"))
            return self.api("answerCallbackQuery", callback_query_id=q["id"], **({"text": note} if note else {}))
        self.api("answerCallbackQuery", callback_query_id=q["id"])
        if act == "opt":
            topic, key, val = rest.split(":", 2)
            return self.choose(int(topic) or None, key, val)
        if act == "sel" and self.single:
            return self.select(rest)
        if act == "g":
            cid, key, val = (rest.split(":", 2) + [""])[:3]
            return self.group_button(cid, key, val, (q.get("message") or {}).get("message_id"))
        if act == "gadd":
            chat = self.st.get("offers", {}).pop(rest, None)
            return self.group_panel(self.group_add(chat)[0]) if chat else None
        if act == "df":
            a, msg = rest.split(":"), (q.get("message") or {}).get("message_id")
            self.refresh()
            if a[2:] == ["html"]:
                return self.send_diff_page(int(a[0]), a[1])
            return self.show_diff(int(a[0]), a[1], int(a[2]) if len(a) > 2 else None, int(a[3]) if len(a) > 3 else 0, msg)
        if act in ("rw", "rwd", "rwu"):
            a = rest.split(":")
            sid, ln = self.by_topic(int(a[0]))
            if not sid:
                return
            self.refresh()
            return (self.rewind_preview(sid, ln, a[1]) if act == "rw" else
                    self.rewind(sid, ln, a[1], a[2]) if act == "rwd" else self.rewind_undo(sid, ln))
        if act == "ico":
            topic, val = rest.split(":", 1)
            return self.choose_icon(int(topic), val)
        if act == "linkall":
            for sid in list(self.refresh()):
                if sid not in self.st["links"] and sid not in self.st["replaced"]:
                    self.adopt(sid, silent=True)
            return
        sid = next((s for s in list(self.st["links"]) + list(self.sessions) if s.startswith(rest)), None)
        if act == "link" and sid and sid not in self.st["links"]:
            self.adopt(sid)
        elif act == "once" and sid in self.st["links"]:
            self.allow_once(sid, self.st["links"][sid])
        elif act in ("grant", "deny") and sid in self.st["links"]:
            with self.lock:
                ln = self.st["links"][sid]
                if self.refresh().get(sid, {}).get("waitingFor") != "permission prompt":
                    return self.say(ln["topic"], "Запрос уже неактуален.", silent=True)
                if act == "grant":
                    if self.background_tasks(sid):
                        return self.say(ln["topic"], "⚠️ В сессии идут фоновые задачи, а полный доступ требует "
                                        "перезапуска. Разреши на компьютере: `claude attach %s`" % sid[:8])
                    ln["opts"]["mode"] = "bypassPermissions"
                self.deliver(sid, "Разрешаю. Повтори действие и продолжай." if act == "grant"
                             else "Не разрешаю это действие. Не повторяй его, предложи другой путь.")
    def adopt(self, sid, silent=False):
        """Give an existing session its topic: pinned card plus the last answer."""
        with self.lock:
            last = self.last_answer(sid)
            ln = self.link(sid, (self.sessions.get(sid) or {}).get("name"))
            if ln:
                self.card(sid, ln)
                self.say(ln["topic"], ("Последний ответ сессии:\n\n" + last) if last else "Подключено.", silent=silent)

    def handle(self, u):
        if u.get("message"):
            private = u["message"]["chat"]["type"] == "private"
            (self.on_message if private else self.on_group)(u["message"])
        elif u.get("my_chat_member"):
            self.on_member(u["my_chat_member"])
        elif u.get("callback_query"):
            self.on_callback(u["callback_query"])
        elif u.get("stopped_message_generation"):
            g = u["stopped_message_generation"]
            if g["chat"]["id"] == self.owner:
                sid, _ = self.by_topic(self.st["cur"] if self.single else g.get("message_thread_id"))
                if sid:
                    self.stop(sid)

    # ---- loops ----------------------------------------------------------------
    def pump(self, sid, ln):
        """Send everything new in the transcript to the topic."""
        path = self.transcript(sid)
        if not path or os.path.getsize(path) <= ln["offset"]:
            return
        with open(path, "rb") as f:
            f.seek(ln["offset"])
            data = f.read()
        data = data[:data.rfind(b"\n") + 1]      # keep a half-written line for the next pass
        lv = self.live.setdefault(sid, new_live())
        for raw in data.splitlines(keepends=True):
            ln["offset"] += len(raw)
            try:
                entry = json.loads(raw)
                if ln["since"] and str(entry.get("timestamp") or "") < ln["since"]:
                    continue                 # history that was copied from the previous session
                events = parse_entry(entry)
            except ValueError:
                continue
            track(lv, entry)
            for e in events:
                if e[0] == "tool" or self.quiet(ln["topic"]) and not (e[0] == "text" and e[2]):
                    continue                 # tools are shown in the status line
                if e[0] in ("peer", "sent"):
                    if e[0] == "peer":
                        self.st["peers"][e[2]] = e[1]        # address -> name, for the replies
                        head = "📨 Из сессии " + self.session_ref(e[1])
                    else:
                        head = "📤 В сессию " + self.session_ref(self.st["peers"].get(e[1], e[1]))
                    self.say(ln["topic"], head + "\n\n" + quote(e[-1]), silent=True)
                    lv["draft"] = 0
                    continue
                if e[0] == "out":
                    if not e[1].startswith(("Ultracode on", "Session renamed", "Compacted")):
                        self.say(ln["topic"], "```\n%s\n```" % e[1][:6000].replace("```", "") if "\n" in e[1] else e[1],
                                 silent=True)
                    continue
                if e[0] == "think":          # the terminal shows it as "... · summary"
                    self.say(ln["topic"], "💭 *%s*" % " ".join(e[1].replace("*", "").split())[:1500], silent=True)
                    lv["draft"] = 0
                    continue
                if e[0] == "note":
                    self.say(ln["topic"], "*%s*" % e[1].replace("*", ""), silent=True)
                elif e[0] == "user":
                    if e[1] in ln["sent"]:
                        ln["sent"].remove(e[1])
                    else:
                        self.say(ln["topic"], "> 💻 " + e[1][:600].replace("\n", "\n> "), silent=True)
                else:
                    self.save()              # offset first: a crash must not repeat messages
                    self.say(ln["topic"], e[1], silent=not e[2])
                    lv["draft"] = 0          # the message replaced the draft on the screen
                    if sid not in self.st["links"]:
                        return
        self.save()

    def sync(self):
        with self.lock:
            rows = self.refresh()
            if not self.tidy:                    # originals left by an earlier version
                self.tidy = True
                for sid in self.st["replaced"]:
                    if sid in rows:
                        self.retire(sid)
            if self.st["known"] is None:         # first run: old sessions only through /sessions
                self.st["known"] = sorted(rows)
                self.save()
            for sid, r in rows.items():
                if self.single or any(sid in o.st["links"] and o.group_of(o.st["links"][sid]["topic"]) for o in HUBS):
                    continue                 # the one chat takes sessions by /chats; groups are apart
                if sid not in self.st["known"]:
                    ln = self.link(sid, r.get("name"), from_start=True)
                    if ln:
                        self.card(sid, ln)
            for sid, ln in list(self.st["links"].items()):
                r = rows.get(sid) or {}
                self.pump(sid, ln)
                if sid in self.st["links"]:
                    self.card(sid, ln)
                if sid not in self.st["links"]:
                    continue
                if r.get("name") and r["name"] != ln["name"]:
                    ln["name"] = r["name"]
                    if ln["topic"] > 0:
                        self.api("editForumTopic", chat_id=self.owner, message_thread_id=ln["topic"],
                                 name=r["name"][:128])
                flows = self.watch_agents(sid, ln) if r.get("pid") and not self.quiet(ln["topic"]) else False
                self.show_icon(ln, dict(r, status="busy") if flows and r.get("status") == "idle" else r)
                if flows and r.get("status") == "idle":
                    self.draft(sid, ln)      # the session waits, its workflow works
                if is_busy(r):
                    ln["asked"] = None
                    self.draft(sid, ln)
                    continue
                waiting = r.get("status") == "waiting"
                if waiting and self.group_of(ln["topic"]):
                    self.log("group session waits", sid[:8], r.get("waitingFor"))
                    self.keys(sid, esc=True)         # a guest must never open or answer a dialog
                    continue
                tid, qs = open_questions(self.tail(sid)) if waiting else (None, None)
                if ln["ask"] and ln["ask"]["id"] != tid:
                    self.close_question(ln, "Закрыт: отвечено на компьютере или вышло время.")
                    ln["ask"] = None
                if tid and not ln["ask"]:
                    self.ask(sid, ln, tid, qs)
                what = r.get("waitingFor") if waiting and not tid else None
                need = None if what in (None, "dialog open") else self.job(sid).get("needs") or what
                if need and need != ln["asked"] and what == "permission prompt":
                    self.say(ln["topic"], "🔐 Сессия просит разрешение:\n\n%s" % quote(str(need), 800),
                             buttons=[[{"text": "Разрешить один раз", "style": "success", "callback_data": "once:" + sid[:8]}],
                                      [{"text": "Отклонить", "callback_data": "deny:" + sid[:8]}],
                                      [{"text": "Полный доступ до отмены", "style": "danger", "callback_data": "grant:" + sid[:8]}]])
                elif need and need != ln["asked"]:
                    self.say(ln["topic"], "❓ Сессия ждёт ответа:\n\n%s\n\nОтветь сообщением." % quote(str(need), 800))
                ln["asked"] = need
                if waiting:
                    continue                 # queued text must not close an open dialog
                if ln["queue"]:
                    text, ln["queue"] = "\n\n".join(ln["queue"]), []
                    if not self.deliver(sid, text):
                        ln["queue"] = [text]
            self.save()

    def sync_loop(self):
        while True:
            try:
                self.sync()
                if self is HUBS[0] and time.time() - self.usage_at > 1800:
                    self.usage_at = time.time()
                    threading.Thread(target=self.usage, kwargs={"alert": True}, daemon=True).start()
            except Exception as e:
                self.log("sync", type(e).__name__, str(e)[:200])
            time.sleep(SYNC_S)

    def run(self):
        self.api("deleteMyCommands")             # the full list is for the owner's private chat only
        self.api("setMyCommands", scope={"type": "chat", "chat_id": self.owner}, commands=[
            {"command": "chats", "description": "Выбрать сессию"} if self.single else
            {"command": "sessions", "description": "Подключить идущие сессии"},
            {"command": "groups", "description": "Группы и их настройки"},
            {"command": "info", "description": "Карточка сессии или сводка по всем"},
            {"command": "model", "description": "Модель"},
            {"command": "effort", "description": "Усилие рассуждений"},
            {"command": "mode", "description": "Режим прав"},
            {"command": "rename", "description": "Переименовать сессию и тему"},
            {"command": "fork", "description": "Продолжить с той же памятью в новой теме"},
            {"command": "compact", "description": "Сжать контекст сессии"},
            {"command": "context", "description": "Чем занят контекст"},
            {"command": "diff", "description": "Что сессия изменила в файлах"},
            {"command": "rewind", "description": "Откатить разговор и файлы"},
            {"command": "btw", "description": "Быстрый вопрос, не отвлекая сессию"},
            {"command": "usage", "description": "Лимиты Claude"},
            {"command": "goal", "description": "Работать, пока условие не выполнено"},
            {"command": "loop", "description": "Повторять по расписанию: /loop 30m проверь…"},
            {"command": "recap", "description": "Короткая сводка сессии"},
            {"command": "icon", "description": "Смайлик темы"},
            {"command": "bypass", "description": "Полный доступ (off — вернуть auto)"},
            {"command": "stop", "description": "Прервать текущий ход (как Esc)"},
            {"command": "unlink", "description": "Отвязать тему от сессии"},
            {"command": "help", "description": "Как это работает"}])
        self.log("start cwd=%s mode=%s links=%d" % (self.cwd, self.mode, len(self.st["links"])))
        threading.Thread(target=self.sync_loop, daemon=True).start()
        while True:
            r = self.api("getUpdates", offset=self.st["offset"], timeout=25,
                         allowed_updates=["message", "callback_query", "stopped_message_generation", "my_chat_member"])
            if not r.get("ok"):
                self.log("poll", r.get("description"))
                time.sleep(5)
                continue
            for u in r["result"]:
                self.st["offset"] = u["update_id"] + 1
                self.save()
                try:
                    self.handle(u)
                except Exception as e:
                    self.log("update", type(e).__name__, str(e)[:200])


if __name__ == "__main__":
    guard = socket.socket()
    try:
        guard.bind(("127.0.0.1", LOCK_PORT))     # one hub per machine
    except OSError:
        sys.exit("session hub is already running")
    extra = [os.path.dirname(p) for p in sorted(glob.glob(os.path.join(BASE, "bots", "*", ".env")))]
    bots = [Hub()] + [Hub(d) for d in extra]     # every bot has its own folder, token and state
    for b in bots[1:]:
        threading.Thread(target=b.run, daemon=True).start()
    bots[0].run()
