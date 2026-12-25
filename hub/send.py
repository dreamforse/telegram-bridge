#!/usr/bin/env python3
"""What a Claude Code session can ask the hub for: send files to the owner, show the list of the sessions that wait for him.
The hub must be running; only the standard library is used.

    python hub/send.py report.pdf table.csv --caption "What it is"
    python hub/send.py --digest            the list comes anew, as the last message of its topic in Telegram
    python hub/send.py --digest --print    print it here, with the links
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
description: Show the user which sessions wait for their answer, as one list in Telegram with a link to every question. Use when the user asks for a summary of open questions across sessions or agents ("what waits for me", "who needs my answer", "отправь сводку", "сводка по агентам", "что ждёт моего ответа", "где нужно моё да").
---

The list is always up to date in its own topic in Telegram. This command sends it anew, as the last message there:

```
"{python}" "{script}" --digest
```

- "sent": tell the user in one line that the list is in its topic. Do not collect the questions yourself.
- "not sent": tell the reason. "unknown": do not repeat the command.
- The user taps a question and answers there with a button or in his own words, or writes "1 yes; 2 no" under the list. The bot passes it on, you have nothing to do for it. An answer by numbers written in this talk reaches only this session.

If the user wants the list in this talk, run the command with `--digest --print` and copy the lines with their links unchanged into your answer.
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
    p = argparse.ArgumentParser(description="Send files or the list of waiting sessions to the owner in Telegram.")
    p.add_argument("files", nargs="*")
    p.add_argument("--caption", default="")
    p.add_argument("--session", default=os.environ.get("CLAUDE_CODE_SESSION_ID", ""), help="id of another session")
    p.add_argument("--wait", type=int, default=100, help="seconds to wait for the result of each file")
    p.add_argument("--digest", action="store_true", help="send the list of the sessions that wait for the owner")
    p.add_argument("--print", action="store_true", dest="full", help="with --digest: print it here instead")
    p.add_argument("--install-skill", action="store_true")
    a = p.parse_args()
    if a.install_skill:
        return install()
    if a.digest:
        state, text = ask(a.session, 60, digest="text" if a.full else "send")
        print("%s\n%s" % (state, text) if text else state)
        sys.exit({"sent": 0, "not sent": 1}.get(state, 2))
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
