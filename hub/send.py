#!/usr/bin/env python3
"""What a Claude Code session can ask the hub for: send files to the owner, make a digest of the open questions of all sessions.
The hub must be running; only the standard library is used.

    python hub/send.py report.pdf table.csv --caption "What it is"
    python hub/send.py --digest            the digest comes to its topic in Telegram in a few minutes
    python hub/send.py --digest --refresh  only bring the list that is there up to date
    python hub/send.py --digest --print    wait for it and print it here, with the links
    python hub/send.py --install-skill     tell all sessions of Claude Code about these commands

Exit code: 0 sent, 1 not sent, 2 unknown (do not repeat it, ask the owner).
"""
import argparse
import json
import os
import sys
import time
import uuid

BASE = os.environ.get("SESSION_HUB_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "channels", "session-hub")
FILE_SKILL = """---
name: telegram-file
description: Send a finished file to the user in Telegram as a document. Use when the user asks to send, give or drop a file into Telegram ("send me the file", "скинь файл", "пришли в телеграм"), or when they write from Telegram and the result is a file they need to open on the phone.
---

Run this command with the absolute path of each file:

```
"{python}" "{script}" "<absolute path>" --caption "<one short line: what it is>"
```

- The file arrives in the Telegram topic of this session. Several paths may be given at once. The limit is 50 MB per file.
- Send only files that the user asked for or clearly needs. Never send passwords, keys or files with other secrets.
- "sent": tell the user that the file is in Telegram. "not sent": tell the reason. "unknown": do not repeat the command, ask the user.
"""
DIGEST_SKILL = """---
name: telegram-digest
description: Send the user a digest of everything that waits for their answer in ALL sessions, with a link to every question in Telegram. Use when the user asks for a summary of open questions across sessions or agents ("what waits for me", "who needs my answer", "отправь сводку", "сводка по агентам", "что ждёт моего ответа", "где нужно моё да").
---

Run this command. It needs no arguments:

```
"{python}" "{script}" --digest
```

- It returns at once. The digest comes in a few minutes to its own topic in Telegram: every session, its open questions, a link to each question.
- "started": tell the user in one line that the digest is on its way to its topic. Do not collect the questions yourself.
- "not sent": tell the reason. "unknown": do not repeat the command, the digest will come to its topic.
- The user answers in the topic of the digest by numbers ("1 yes, 2 no"), and the bot sends the answers to the sessions. You have nothing to do for it. An answer by numbers written in this talk reaches only this session: ask the user to write it in the topic of the digest.

If the user wants the list in this talk, run the command with `--digest --print` and a timeout of 10 minutes. It prints the same digest. Copy the lines with their links unchanged into your answer.
"""
SKILLS = {"telegram-file": FILE_SKILL, "telegram-digest": DIGEST_SKILL}


def install():
    for name, text in SKILLS.items():
        folder = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude"), "skills", name)
        os.makedirs(folder, exist_ok=True)
        path = os.path.join(folder, "SKILL.md")
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text.format(python=sys.executable.replace("\\", "/"), script=os.path.abspath(__file__).replace("\\", "/")))
        print(path)


def ask(sid, wait, **what):
    """One request to the hub through a file. -> (state, text)"""
    folder = os.path.join(BASE, "send")
    os.makedirs(folder, exist_ok=True)
    name = os.path.join(folder, uuid.uuid4().hex)
    with open(name + ".tmp", "w", encoding="utf-8") as f:
        json.dump(dict(what, session=sid), f, ensure_ascii=False)
    os.replace(name + ".tmp", name + ".json")
    end = time.time() + wait
    while time.time() < end:
        try:
            with open(name + ".done", encoding="utf-8") as f:
                r = json.load(f)
            os.remove(name + ".done")
            return r["state"], r["text"]
        except (OSError, ValueError):
            time.sleep(0.5)
    try:
        os.remove(name + ".json")            # nobody has taken it
        return "not sent", "the hub does not answer, is it running?"
    except OSError:
        return "unknown", "the hub is still working on it, it may arrive later"


def send(path, caption, sid, wait):
    return ask(sid, wait, path=os.path.abspath(path), caption=caption)


def main():
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Send files or a digest of open questions to the owner in Telegram.")
    p.add_argument("files", nargs="*")
    p.add_argument("--caption", default="")
    p.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID", ""), help="id of another session")
    p.add_argument("--wait", type=int, default=100, help="seconds to wait for the result of each file")
    p.add_argument("--digest", action="store_true", help="make a digest of the open questions of all sessions")
    p.add_argument("--print", action="store_true", dest="full", help="with --digest: wait for it and print it")
    p.add_argument("--refresh", action="store_true", help="with --digest: bring the list that is there up to date, new questions come below it")
    p.add_argument("--install-skill", action="store_true")
    a = p.parse_args()
    if a.install_skill:
        return install()
    if a.digest:
        state, text = ask(a.session, 570 if a.full else 60, digest="text" if a.full else "refresh" if a.refresh else "send")
        print("%s\n%s" % (state, text) if text else state)
        sys.exit({"started": 0, "sent": 0, "not sent": 1}.get(state, 2))
    if not a.files:
        p.error("no files")
    code = 0
    for i, path in enumerate(a.files):
        state, text = send(path, a.caption if not i else "", a.session, a.wait)
        print("%s: %s%s" % (state, path, " (%s)" % text if text else ""))
        code = max(code, {"sent": 0, "not sent": 1}.get(state, 2))
    sys.exit(code)


if __name__ == "__main__":
    main()
