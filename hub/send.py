#!/usr/bin/env python3
"""Send files from a Claude Code session to its owner in Telegram. The hub must be running; only the standard library is used.

    python hub/send.py report.pdf table.csv --caption "What it is"
    python hub/send.py --install-skill     tell all sessions of Claude Code about this command

Exit code: 0 sent, 1 not sent, 2 unknown (do not repeat it, ask the owner).
"""
import argparse
import json
import os
import sys
import time
import uuid

BASE = os.environ.get("SESSION_HUB_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "channels", "session-hub")
SKILL = """---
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


def install():
    folder = os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude"), "skills", "telegram-file")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "SKILL.md")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(SKILL.format(python=sys.executable.replace("\\", "/"), script=os.path.abspath(__file__).replace("\\", "/")))
    print(path)


def send(path, caption, sid, wait):
    folder = os.path.join(BASE, "send")
    os.makedirs(folder, exist_ok=True)
    name = os.path.join(folder, uuid.uuid4().hex)
    with open(name + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"session": sid, "path": os.path.abspath(path), "caption": caption}, f, ensure_ascii=False)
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
        return "unknown", "the hub is still sending the file, it may arrive later"


def main():
    for f in (sys.stdout, sys.stderr):
        f.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(description="Send files to the owner in Telegram.")
    p.add_argument("files", nargs="*")
    p.add_argument("--caption", default="")
    p.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID", ""), help="id of another session")
    p.add_argument("--wait", type=int, default=100, help="seconds to wait for the result of each file")
    p.add_argument("--install-skill", action="store_true")
    a = p.parse_args()
    if a.install_skill:
        return install()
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
