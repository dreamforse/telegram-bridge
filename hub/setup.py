#!/usr/bin/env python3
"""First-run setup: asks for the bot token and the layout, finds your Telegram id, writes .env."""
import getpass
import os
import subprocess
import sys

import requests

BASE = os.environ.get("SESSION_HUB_DIR") or os.path.join(os.path.expanduser("~"), ".claude", "channels", "session-hub")


def api(token, proxy, method, **params):
    try:
        return requests.post("https://api.telegram.org/bot%s/%s" % (token, method), json=params, timeout=(15, 70),
                             proxies={"https": proxy} if proxy else None).json()
    except (requests.RequestException, ValueError) as e:
        return {"ok": False, "description": type(e).__name__}      # the text of the exception holds the token


def find_owner(token, proxy):
    """The first person who writes to the bot in private and is confirmed at the keyboard."""
    offset = None
    print("Напишите боту любое сообщение, жду...")
    while True:
        r = api(token, proxy, "getUpdates", timeout=50, allowed_updates=["message"], **({"offset": offset} if offset else {}))
        if not r.get("ok"):
            sys.exit("Telegram: %s" % r.get("description"))
        for u in r["result"]:
            offset = u["update_id"] + 1
            m = u.get("message") or {}
            if (m.get("chat") or {}).get("type") != "private":
                continue
            who = m["from"]
            name = " ".join(x for x in (who.get("first_name"), who.get("last_name")) if x)
            if input("Это вы: %s (id %d)? [д/н] " % (name, who["id"])).strip().lower() in ("д", "да", "y", "yes"):
                api(token, proxy, "getUpdates", offset=offset, timeout=0)
                return who["id"]


def main():
    env = os.path.join(BASE, ".env")
    if os.path.exists(env) and input("%s уже есть. Заменить? [д/н] " % env).strip().lower() not in ("д", "да", "y", "yes"):
        return
    print("Создайте бота в @BotFather и скопируйте токен.")
    token = getpass.getpass("Токен (не отображается): ").strip()
    proxy = input("Прокси, если Telegram недоступен напрямую (Enter — без него): ").strip()
    me = api(token, proxy, "getMe")
    if not me.get("ok"):
        sys.exit("Бот не отвечает: %s" % me.get("description"))
    print("Бот: @%s\n\nКак показывать сессии?\n  1. Темы: у каждой сессии своя тема в личке с ботом"
          "\n  2. Один чат: сессию выбирает команда /chats" % me["result"]["username"])
    single = input("Выбор [1]: ").strip() == "2"
    while not single and not (me.get("result") or {}).get("has_topics_enabled"):
        print("Без Threaded Mode темы не создаются. Включите его: @BotFather → Bot Settings → Threaded Mode, "
              "и выключите «Disallow users to create new threads».")
        single = input("Enter — проверить ещё раз, 2 — один чат: ").strip() == "2"
        me = api(token, proxy, "getMe")
    cwd = input("Папка для новых сессий [%s]: " % os.path.expanduser("~")).strip() or os.path.expanduser("~")
    if not os.path.isdir(cwd):
        sys.exit("Нет такой папки: " + cwd)
    owner = find_owner(token, proxy)
    os.makedirs(BASE, exist_ok=True)
    rows = [("TELEGRAM_BOT_TOKEN", token), ("OWNER_ID", owner), ("HUB_LAYOUT", "single" if single else "topics"), ("HUB_CWD", cwd),
            ("HUB_PERMISSION_MODE", "auto")] + ([("TELEGRAM_PROXY", proxy)] if proxy else [])
    fd = os.open(env, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        f.write("".join("%s=%s\n" % r for r in rows))
    if os.name == "nt":
        subprocess.run(["icacls", env, "/inheritance:r", "/grant:r", "%s:F" % getpass.getuser()], stdout=subprocess.DEVNULL)
    print("\nГотово: %s\nЗапуск: python %s" % (env, os.path.join(os.path.dirname(os.path.abspath(__file__)), "hub.py")))


if __name__ == "__main__":
    main()
