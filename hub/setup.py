#!/usr/bin/env python3
"""First-run setup: asks for the language, the bot token and the layout, finds your Telegram id, writes .env.
Started again, it keeps every setting that it does not ask about."""
import getpass
import json
import os
import re
import secrets
import subprocess
import sys
import time

import autostart
import conf
import lang
from groups import trusted

t = lang.EN                                  # main() asks for the language
if __name__ == "__main__":
    conf.utf8()
    t = conf.language(conf.BASE)
    if conf.missing(t):
        sys.exit(conf.missing(t))
import requests  # noqa: E402

BASE = conf.BASE


def api(token, proxy, method, **params):
    try:
        return requests.post("https://api.telegram.org/bot%s/%s" % (token, method), json=params, timeout=(15, 70),
                             proxies={"https": proxy} if proxy else None).json()
    except (requests.RequestException, ValueError) as e:
        return {"ok": False, "description": type(e).__name__}      # the text of the exception holds the token


def yes(question):
    return bool(re.fullmatch("(?i)y|yes|д|да", input(question + t(" [y/n] ")).strip()))


def ask_language(old):
    """The question itself is in all languages."""
    codes = ["en", *lang.CATALOGUES]
    print(" / ".join(lang.every(lang.N("Language"))))
    for i, code in enumerate(codes):
        print("  %d. %s" % (i + 1, lang.CATALOGUES[code].NAME if i else "English"))
    got = input("[%d]: " % (codes.index(lang.Lang(old).code) + 1)).strip()
    return lang.Lang(dict(zip("123456789", codes)).get(got, got or old))


def find_owner(token, proxy):
    """The person who sends the bot the code shown at this keyboard. A name could be copied by a stranger."""
    offset, code, told = None, "%08d" % secrets.randbelow(10 ** 8), None
    print(t("Send this code to the bot in a private chat: %s\nWaiting...") % code)
    while True:
        r = api(token, proxy, "getUpdates", timeout=50, allowed_updates=["message"], **({"offset": offset} if offset else {}))
        if not r.get("ok"):
            if (r.get("error_code") or 500) < 500 and r["error_code"] != 429:
                sys.exit(conf.explain(t, r))
            if told != r.get("description"):
                told = r.get("description")
                print(t("%s\nTrying again, press Ctrl+C to stop.") % conf.explain(t, r))
            time.sleep((r.get("parameters") or {}).get("retry_after") or 3)
            continue
        for u in r["result"]:
            offset = u["update_id"] + 1
            m = u.get("message") or {}
            if (m.get("chat") or {}).get("type") != "private":
                continue
            if (m.get("text") or "").split()[-1:] == [code]:
                api(token, proxy, "getUpdates", offset=offset, timeout=0)
                return m["from"]["id"]
            print(t("Got a message without the code, still waiting for the code %s") % code)


def check_claude():
    """Stop with an explanation if Claude Code cannot be used."""
    exe = conf.program()
    if not exe:
        sys.exit(t(conf.NO_CLAUDE))

    def run(*args):
        return subprocess.run([exe, *args], env=conf.cli_env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    try:
        if b"[" not in run("agents", "--json", "--all").stdout:
            sys.exit(t("Claude Code does not list background sessions. Update it: claude update"))
        if run("auth", "status").returncode:
            sys.exit(t("Claude Code is not signed in. Run claude, sign in and start this setup again."))
    except (OSError, subprocess.SubprocessError) as e:
        sys.exit(t("Claude Code does not start (%s): %s") % (type(e).__name__, exe))


def ask_folder(old):
    """The folder for new sessions. Claude Code starts nothing in the background in the home folder or in one it does not trust."""
    while True:
        text = input(t("Project folder for new sessions%s: ") % (" [%s]" % old if old else "")).strip().strip('"\'') or old
        cwd = os.path.abspath(os.path.expanduser(text)) if text else ""
        if not cwd:
            print(t("Enter a folder, for example %s") % os.path.join(conf.HOME, "projects", "my-app"))
        elif not os.path.isdir(cwd):
            print(t("There is no such folder: %s") % cwd)
        elif os.path.normcase(cwd) == os.path.normcase(conf.HOME):
            print(t("The home folder cannot be used: Claude Code does not run background sessions in it. Enter a folder inside it."))
        else:
            break
    while not trusts(cwd):
        print(t("Claude Code does not trust this folder yet, so a background session will not start in it. Open a second terminal:\n  cd \"%s\"\n"
                "  claude\nand confirm that you trust the folder.") % cwd)
        if input(t("Enter — check again, 2 — continue anyway: ")).strip() == "2":
            break
    return cwd


def trusts(path):
    try:
        with open(conf.claude_json(), encoding="utf-8") as f:
            return trusted(path, json.load(f))
    except (OSError, ValueError):
        return False


def merged(lines, new):
    """Lines of .env with the new values; None removes a setting. Comments and other settings stay."""
    out, new = [], dict(new)
    done = set(new)
    row = lambda k, v: ['%s="%s"' % (k, v) if re.search(r"(?:^|\s)#\s", str(v)) else "%s=%s" % (k, v)] if v is not None else []
    for x in lines:
        k = conf.key(x)
        out += row(k, new.pop(k)) if k in new else [] if k in done else [x]
    return out + [y for k, v in new.items() for y in row(k, v)]


def protect(path):
    """Only the current user may read the file."""
    if os.name != "nt":
        os.chmod(path, 0o600)
        return True
    try:
        return subprocess.run(["icacls", path, "/inheritance:r", "/grant:r", "*%s:F" % conf.user_sid()], capture_output=True).returncode == 0
    except (OSError, IndexError):
        return False


def write_env(path, lines):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    if os.path.exists(tmp):
        os.remove(tmp)
    os.close(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    if not protect(tmp):                     # before the token gets into the file
        print(t("⚠️ Could not restrict access to the file. Check who can read it: %s") % path)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def main():
    global t
    guard = conf.lock()                      # autostart must not start the hub in the middle: both would read the same bot
    if not guard:
        sys.exit(t("The hub is running, and only one program can read the messages of the bot. Stop the hub and start this setup again: "
                   "close its window or run\n  %s") % autostart.STOP)
    path = os.path.join(BASE, ".env")
    lines = conf.read(path) if os.path.exists(path) else []
    old = conf.parse(lines)
    t = ask_language(old.get("HUB_LANG"))
    if lines and not yes(t("%s already exists. Change it? Settings that I do not ask about will stay.") % path):
        return
    print(t("Checking Claude Code..."))
    check_claude()
    print(t("Create a bot in @BotFather and copy its token."))
    ask = getpass.getpass if sys.stdin.isatty() else input
    while True:
        token = ask(t("Token (not shown%s): ") % (t(", Enter — keep the current one") if old.get("TELEGRAM_BOT_TOKEN") else "")).strip()
        token = token or old.get("TELEGRAM_BOT_TOKEN", "")
        if not re.fullmatch(r"\d+:[\w-]{30,}", token, re.A):
            print(t("This does not look like a token. A token looks like 123456789:AAE... Paste it with Cmd+V.") if conf.MAC else
                  t("This does not look like a token. A token looks like 123456789:AAE... Paste it with the right mouse button."))
            continue
        proxy = input(t("Proxy, if Telegram is blocked in your network: http://host:port or socks5h://host:port (Enter — %s): ") % (
            t("keep the current one, \"-\" — no proxy") if old.get("TELEGRAM_PROXY") else t("no proxy"))).strip() or old.get("TELEGRAM_PROXY", "")
        proxy = "" if proxy == "-" else proxy
        me = api(token, proxy, "getMe")
        if me.get("ok"):
            break
        print(t("The bot does not answer: %s\nLet's try again, press Ctrl+C to stop.") % conf.explain(t, me))
    print(t("Bot: @%s\n\nHow do you want to see the sessions?\n  1. Topics: every session has its own topic in the private chat with the bot\n"
            "  2. One chat: you choose a session with the /chats command") % me["result"]["username"])
    was = "2" if old.get("HUB_LAYOUT") == "single" else "1"
    single = (input(t("Your choice [%s]: ") % was).strip() or was) == "2"
    while not single and not (me.get("result") or {}).get("has_topics_enabled"):
        print(t("Topics need Threaded Mode. Turn it on: @BotFather → Bot Settings → Threaded Mode, and turn off \"Disallow users to create new "
                "threads\"."))
        single = input(t("Enter — check again, 2 — one chat: ")).strip() == "2"
        me = api(token, proxy, "getMe")
    cwd = ask_folder(old.get("HUB_CWD"))
    owner = find_owner(token, proxy)
    write_env(path, merged(lines, {
        "HUB_LANG": t.code, "TELEGRAM_BOT_TOKEN": token, "OWNER_ID": owner, "HUB_LAYOUT": "single" if single else "topics", "HUB_CWD": cwd,
        "HUB_PERMISSION_MODE": old.get("HUB_PERMISSION_MODE") or "auto", "TELEGRAM_PROXY": proxy or None}))
    print((t("\nDone: %s\nStart in this window:     python \"%s\"\nStart when you sign in:   python \"%s\" install") if conf.MAC else
           t("\nDone: %s\nStart in this window:     python \"%s\"\nStart with Windows:       python \"%s\" install\n"
             "If autostart is on, the hub starts by itself within 5 minutes.")) % (
        path, os.path.join(conf.HERE, "hub.py"), os.path.join(conf.HERE, "autostart.py")))
    groups = os.path.join(BASE, "groups")
    if not trusts(groups):
        os.makedirs(groups, exist_ok=True)
        print(t("\nIf you add the bot to a group, confirm once that you trust this folder too:\n  cd \"%s\"\n  claude") % groups)


if __name__ == "__main__":
    try:
        main()
    except conf.ConfigError as e:
        sys.exit(str(e))
    except (EOFError, KeyboardInterrupt):
        sys.exit(t("\nStopped, the settings are not changed."))
