#!/usr/bin/env python3
"""Session hub: one Telegram private-chat topic per Claude Code background session.

Reads   `claude agents --json --all` (state) and the session transcript (*.jsonl).
Writes  `claude stop <id>`, then `claude --resume <sessionId> --bg -- <text>`.
        Resuming a session that is still alive makes a COPY of it, so delivery
        always waits until the old process is gone, and a copy is discarded.
        Model, effort and permission mode are fixed when a session is created, so
        changing them continues the talk in a copy and moves the topic to that copy.
Config  ~/.claude/channels/session-hub/.env: TELEGRAM_BOT_TOKEN, OWNER_ID,
        TELEGRAM_PROXY, HUB_CWD, HUB_PERMISSION_MODE.
"""
import glob
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time

import requests

HOME = os.path.expanduser("~")
BASE = os.environ.get("SESSION_HUB_DIR") or os.path.join(HOME, ".claude", "channels", "session-hub")
STATE = os.path.join(BASE, "state.json")
INBOX = os.path.join(BASE, "inbox")
LOCK_PORT = 47619
SYNC_S = 3
DRAFT_REFRESH_S = 18      # a draft lives ~30 s, so it is refreshed while the session works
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


def parse_entry(d):
    """Transcript line -> list of ('text', str, final) | ('tool', str) | ('user', str)."""
    if d.get("isSidechain") or d.get("isMeta"):
        return []
    m = d.get("message") or {}
    c = m.get("content")
    if d.get("type") == "user":
        if isinstance(c, str) and c.strip() and not c.lstrip().startswith("<"):
            return [("user", c.strip())]
        return []
    if d.get("type") != "assistant" or not isinstance(c, list):
        return []
    out = []
    for b in c:
        if (b.get("text") or "").strip() == "No response requested.":
            continue                     # synthetic line that appears after an interrupted turn
        if b.get("type") == "text" and (b.get("text") or "").strip():
            out.append(("text", b["text"].strip(), m.get("stop_reason") == "end_turn"))
        elif b.get("type") == "tool_use":
            out.append(("tool", tool_line(b.get("name") or "?", b.get("input"))))
    return out


def is_busy(s):
    """A live process that is neither idle nor waiting for a person."""
    return bool(s and s.get("pid") and s.get("status") not in ("idle", "waiting"))


MODELS = ["fable", "opus", "sonnet", "haiku"]
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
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


def spawned_id(out):
    m = re.search(r"backgrounded\s+\S+\s+([0-9a-f]{8})", out)
    return m.group(1) if m else None


class Hub:
    def __init__(self):
        self.env = {}
        for line in open(os.path.join(BASE, ".env"), encoding="utf-8"):
            if "=" in line and not line.startswith("#"):
                k, v = line.strip().split("=", 1)
                self.env[k] = v
        self.owner = int(self.env["OWNER_ID"])
        self.cwd = self.env.get("HUB_CWD") or HOME
        self.mode = self.env.get("HUB_PERMISSION_MODE") or "auto"
        self.lock = threading.RLock()
        self.sessions = {}      # sessionId -> last `claude agents` row
        self.metas = {}         # sessionId -> (transcript size, parsed details)
        self.live = {}          # sessionId -> runtime-only data (draft, activity)
        try:
            self.st = json.load(open(STATE, encoding="utf-8"))
        except FileNotFoundError:
            self.st = {"offset": 0, "known": None, "links": {}, "topic_names": {}}

        for key, val in (("defaults", {}), ("replaced", [])):
            self.st.setdefault(key, val)
        for ln in self.st["links"].values():
            for key, val in (("opts", {}), ("ask", None), ("since", ""), ("card", None)):
                ln.setdefault(key, val)

    # ---- plumbing -------------------------------------------------------------
    def log(self, *a):
        line = time.strftime("%Y-%m-%d %H:%M:%S ") + redact(" ".join(str(x) for x in a))
        with open(os.path.join(BASE, "hub.log"), "a", encoding="utf-8") as f:
            f.write(line + "\n")

    def save(self):
        with self.lock:
            tmp = STATE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.st, f, ensure_ascii=False, indent=1)
            os.replace(tmp, STATE)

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
        if not r.get("ok") and method != "getUpdates":
            self.log("tg", method, r.get("description"))
        return r

    def claude(self, *args, cwd=None, timeout=60):
        env = {k: v for k, v in os.environ.items() if not k.startswith(("CLAUDE", "ANTHROPIC"))}
        p = subprocess.run(["claude", *args], cwd=cwd or HOME, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=timeout, creationflags=NO_WINDOW)
        return p.stdout.decode("utf-8", "replace") + p.stderr.decode("utf-8", "replace")

    def refresh(self):
        out = self.claude("agents", "--json", "--all")
        rows = json.loads(out[out.index("["):out.rindex("]") + 1])
        self.sessions = {r["sessionId"]: r for r in rows
                         if r.get("kind") == "background" and r.get("sessionId")}
        return self.sessions

    # ---- sending --------------------------------------------------------------
    def say(self, thread, text, silent=False, buttons=None, reply_to=None):
        base = {"chat_id": self.owner, "disable_notification": silent}
        if thread:
            base["message_thread_id"] = thread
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
        return res

    def draft(self, sid, link, force=False):
        lv = self.live.setdefault(sid, {"acts": [], "draft": 0, "at": 0, "dirty": False})
        now = time.time()
        if not (force or (lv["dirty"] and now - lv["at"] > 2) or now - lv["at"] > DRAFT_REFRESH_S):
            return
        lv["draft"] = lv["draft"] or int(now * 10) % 2000000000 + 1
        lv["at"], lv["dirty"] = now, False
        self.api("sendMessageDraft", chat_id=self.owner, message_thread_id=link["topic"],
                 draft_id=lv["draft"], text="\n".join(lv["acts"][-6:]) or "⏳ работаю…", can_stop=True)

    # ---- topics ---------------------------------------------------------------
    def link(self, sid, name, topic=None, from_start=False):
        with self.lock:
            if sid in self.st["links"]:
                return self.st["links"][sid]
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
            if b'"assistant"' not in raw and b'"permissionMode"' not in raw:
                continue
            try:
                d = json.loads(raw)
            except ValueError:
                continue
            if d.get("isSidechain"):
                continue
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
                ("Модель", opt("model", m.get("model"))), ("Усилие", opt("effort", m.get("effort"))),
                ("Права", opt("mode", m.get("mode"))),
                ("Контекст", "%d тыс. токенов" % round(m.get("context", 0) / 1000)),
                ("ID", "`%s`" % sid[:8])]
        head = "**%s**" % (r.get("name") or ln["name"] or sid[:8])
        doing = " ".join(str(self.job(sid).get("detail") or "").split())[:200].replace("|", "/")
        return redact("%s\n\n| | |\n|---|---|\n%s%s" % (
            head, "\n".join("| %s | %s |" % x for x in rows), ("\n\n" + doing) if doing else ""))

    def card(self, sid, ln, new=False):
        """Pinned summary of the session; edited in place when something changes."""
        lv = self.live.setdefault(sid, {"acts": [], "draft": 0, "at": 0, "dirty": False})
        if not new and ln["card"] and time.time() - lv.get("card_at", 0) < 30:
            return
        text = self.card_text(sid, ln)
        if not new and ln["card"]:
            lv["card_at"] = time.time()
            if text != lv.get("card"):
                lv["card"] = text
                self.api("editMessageText", chat_id=self.owner, message_id=ln["card"],
                         rich_message={"markdown": text})
            return
        r = self.api("sendRichMessage", chat_id=self.owner, message_thread_id=ln["topic"],
                     disable_notification=True, rich_message={"markdown": text})
        if r.get("ok"):
            ln["card"] = r["result"]["message_id"]
            lv["card"], lv["card_at"] = text, time.time()
            self.api("pinChatMessage", chat_id=self.owner, message_id=ln["card"], disable_notification=True)
            self.save()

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
    def choose(self, topic, key, val):
        """/model, /effort, /mode: for the session of the topic, or defaults for new ones."""
        _, ln = self.by_topic(topic) if topic else (None, None)
        if not val:
            kb = [[{"text": v, "callback_data": "opt:%d:%s:%s" % (topic or 0, key, v)}] for v in OPTIONS[key]]
            return self.say(topic, "%s %s:" % (TITLE[key], "этой сессии" if ln else "для новых сессий"), buttons=kb)
        val = {"bypass": "bypassPermissions", "default": "manual"}.get(val, val)
        if val not in OPTIONS[key] and not (key == "model" and re.fullmatch(r"claude-[\w.-]+", val)):
            return self.say(topic, "Не знаю «%s». Можно: %s." % (val, ", ".join(OPTIONS[key])))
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

    def deliver(self, sid, text):
        with self.lock:
            ln, row = self.st["links"][sid], self.sessions.get(sid) or {}
            for _ in range(2):
                if row.get("pid") and not self.halt(sid):
                    break
                if ln["opts"]:
                    return self.deliver_to_copy(sid, ln, row, text)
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
                row = self.refresh().get(sid) or {}
            return False

    def deliver_to_copy(self, sid, ln, row, text):
        """Continue the talk in a copy started with the new options; the topic follows it."""
        flags = merge_flags(self.job(sid).get("respawnFlags"), dict(
            {k: v for k, v in self.meta(sid).items() if k == "effort"}, **ln["opts"]))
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
        self.st["known"] = sorted(set(self.st["known"]) | {new})
        self.st["replaced"].append(sid)
        self.live.pop(sid, None)
        self.save()
        self.log("moved", sid[:8], "->", new[:8], " ".join(flags))
        self.draft(new, ln, force=True)
        return True

    def send_or_queue(self, sid, ln, text, msg_id):
        with self.lock:
            if ln["ask"] and not is_busy(self.refresh().get(sid)):
                return self.answer(sid, ln, text)
            tasks = self.background_tasks(sid)
            if is_busy(self.sessions.get(sid)) or ln["queue"] or tasks:
                ln["queue"].append(text)
                self.save()
                why = "в сессии идут фоновые задачи" if tasks else "сессия занята"
                self.say(ln["topic"], "🕓 В очереди: %s. Отправлю, когда освободится." % why, silent=True,
                         reply_to=msg_id, buttons=[[{"text": "Прервать и отправить",
                                                     "callback_data": "now:" + sid[:8], "style": "danger"}]])
            elif not self.deliver(sid, text):
                self.say(ln["topic"], "⚠️ Не смог передать сообщение, повтори через минуту.", reply_to=msg_id)

    def new_session(self, text, name=None, topic=None):
        with self.lock:                  # sync must not see the session before it is linked
            name = (name or " ".join(text.split())[:40]).strip()
            flags = merge_flags(["--permission-mode", self.mode], self.st["defaults"])
            out = self.claude("--bg", "-n", name, *flags, "--", text, cwd=self.cwd)
            sid8, sid = spawned_id(out), None
            for _ in range(10):
                sid = next((s for s in self.refresh() if sid8 and s.startswith(sid8)), None)
                if sid or not sid8:
                    break
                time.sleep(1)
            if not sid:
                self.log("spawn failed", out[:300])
                self.say(topic, "⚠️ Не удалось создать сессию:\n```\n%s\n```" % out[:500])
                return None
            ln = self.link(sid, name, topic, from_start=True)
            if ln:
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
                            "- /stop — остановить сессию этой темы.\n- /unlink — отвязать тему, сессию не трогать.\n\n"
                            "Другие команды с косой чертой, например /compact, уходят в саму сессию.")
        if cmd == "/sessions":
            return self.list_sessions(topic)
        if cmd == "/info":
            return self.card(sid, ln, new=True) if sid else self.overview(topic)
        arg = ((m.get("text") or "").split() + ["", ""])[1]
        if cmd[1:] in OPTIONS:
            return self.choose(topic, cmd[1:], arg)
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
        with self.lock:
            ln = self.st["links"].get(sid)
            if ln:
                dropped, ln["queue"], ln["ask"] = len(ln["queue"]), [], None
                ok = self.halt(sid)
                self.live.pop(sid, None)
                self.save()
                self.say(ln["topic"], ("⏹ Остановил. Память цела: напиши сюда, и сессия продолжит."
                                       if ok else "⚠️ Сессия не остановилась за 10 с.")
                         + (" Сообщений снято с очереди: %d." % dropped if dropped else ""))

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
        if act == "linkall":
            for sid in list(self.refresh()):
                if sid not in self.st["links"] and sid not in self.st["replaced"]:
                    self.adopt(sid, silent=True)
            return
        sid = next((s for s in list(self.st["links"]) + list(self.sessions) if s.startswith(rest)), None)
        if act == "link" and sid and sid not in self.st["links"]:
            self.adopt(sid)
        elif act in ("grant", "deny") and sid in self.st["links"]:
            with self.lock:
                ln = self.st["links"][sid]
                if self.refresh().get(sid, {}).get("status") != "waiting":
                    return self.say(ln["topic"], "Запрос уже неактуален.", silent=True)
                if act == "grant":
                    ln["opts"]["mode"] = "bypassPermissions"
                self.deliver(sid, "Разрешаю. Повтори действие и продолжай." if act == "grant"
                             else "Не разрешаю это действие. Не повторяй его, предложи другой путь.")
        elif act == "now" and sid in self.st["links"]:
            with self.lock:
                ln = self.st["links"][sid]
                text, ln["queue"] = "\n\n".join(ln["queue"]), []
                if text and not self.deliver(sid, text):
                    ln["queue"] = [text]
                self.save()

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
            self.on_message(u["message"])
        elif u.get("callback_query"):
            self.on_callback(u["callback_query"])
        elif u.get("stopped_message_generation"):
            g = u["stopped_message_generation"]
            if g["chat"]["id"] == self.owner:
                sid, _ = self.by_topic(g.get("message_thread_id"))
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
        lv = self.live.setdefault(sid, {"acts": [], "draft": 0, "at": 0, "dirty": False})
        for raw in data.splitlines(keepends=True):
            ln["offset"] += len(raw)
            try:
                entry = json.loads(raw)
                if ln["since"] and str(entry.get("timestamp") or "") < ln["since"]:
                    continue                 # history that was copied from the previous session
                events = parse_entry(entry)
            except ValueError:
                continue
            for e in events:
                if e[0] == "tool":
                    lv["acts"], lv["dirty"] = (lv["acts"] + [e[1]])[-12:], True
                elif e[0] == "user":
                    if e[1] in ln["sent"]:
                        ln["sent"].remove(e[1])
                    else:
                        self.say(ln["topic"], "> 💻 " + e[1][:600].replace("\n", "\n> "), silent=True)
                else:
                    self.save()              # offset first: a crash must not repeat messages
                    self.say(ln["topic"], e[1], silent=not e[2])
                    lv.update(acts=[], draft=0)
                    if sid not in self.st["links"]:
                        return
        self.save()

    def sync(self):
        with self.lock:
            rows = self.refresh()
            if self.st["known"] is None:         # first run: old sessions only through /sessions
                self.st["known"] = sorted(rows)
                self.save()
            for sid, r in rows.items():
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
                    self.api("editForumTopic", chat_id=self.owner, message_thread_id=ln["topic"],
                             name=r["name"][:128])
                if is_busy(r):
                    ln["asked"] = None
                    self.draft(sid, ln)
                    continue
                waiting = r.get("status") == "waiting"
                tid, qs = open_questions(self.tail(sid)) if waiting else (None, None)
                if ln["ask"] and ln["ask"]["id"] != tid:
                    self.close_question(ln, "Закрыт: отвечено на компьютере или вышло время.")
                    ln["ask"] = None
                if tid and not ln["ask"]:
                    self.ask(sid, ln, tid, qs)
                need = None if tid or not waiting else (
                    self.job(sid).get("needs") or r.get("waitingFor") or "решение")
                if need and need != ln["asked"]:
                    self.say(ln["topic"], "🔐 Сессия ждёт разрешения или решения:\n\n> %s\n\nМожно ответить и текстом."
                             % str(need)[:800].replace("\n", "\n> "),
                             buttons=[[{"text": "Дать полный доступ и продолжить", "style": "danger",
                                        "callback_data": "grant:" + sid[:8]}],
                                      [{"text": "Отклонить", "callback_data": "deny:" + sid[:8]}]])
                ln["asked"] = need
                if waiting:
                    continue                 # queued text must not close an open dialog
                if ln["queue"] and not self.background_tasks(sid):
                    text, ln["queue"] = "\n\n".join(ln["queue"]), []
                    if not self.deliver(sid, text):
                        ln["queue"] = [text]
            self.save()

    def sync_loop(self):
        while True:
            try:
                self.sync()
            except Exception as e:
                self.log("sync", type(e).__name__, str(e)[:200])
            time.sleep(SYNC_S)

    def run(self):
        self.api("setMyCommands", commands=[
            {"command": "sessions", "description": "Подключить идущие сессии"},
            {"command": "info", "description": "Карточка сессии или сводка по всем"},
            {"command": "model", "description": "Модель"},
            {"command": "effort", "description": "Усилие рассуждений"},
            {"command": "mode", "description": "Режим прав"},
            {"command": "bypass", "description": "Полный доступ (off — вернуть auto)"},
            {"command": "stop", "description": "Остановить сессию этой темы"},
            {"command": "unlink", "description": "Отвязать тему от сессии"},
            {"command": "help", "description": "Как это работает"}])
        self.log("start cwd=%s mode=%s links=%d" % (self.cwd, self.mode, len(self.st["links"])))
        threading.Thread(target=self.sync_loop, daemon=True).start()
        while True:
            r = self.api("getUpdates", offset=self.st["offset"], timeout=25,
                         allowed_updates=["message", "callback_query", "stopped_message_generation"])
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
    Hub().run()
