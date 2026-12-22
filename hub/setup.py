#!/usr/bin/env python3
"""First-run setup: asks for the bot token and the layout, finds your Telegram id, writes .env.
Started again, it keeps every setting that it does not ask about."""
import getpass
import json
import os
import re
import secrets
import subprocess
import sys
import time

import conf
from groups import trusted

if conf.missing() and __name__ == "__main__":
    conf.utf8()
    sys.exit(conf.missing())
import requests  # noqa: E402

BASE = conf.BASE


def api(token, proxy, method, **params):
    try:
        return requests.post("https://api.telegram.org/bot%s/%s" % (token, method), json=params, timeout=(15, 70),
                             proxies={"https": proxy} if proxy else None).json()
    except (requests.RequestException, ValueError) as e:
        return {"ok": False, "description": type(e).__name__}      # the text of the exception holds the token


def yes(question):
    return input(question + " [д/н] ").strip().lower() in ("д", "да", "y", "yes")


def find_owner(token, proxy):
    """The person who sends the bot the code shown at this keyboard. A name could be copied by a stranger."""
    offset, code, told = None, "%08d" % secrets.randbelow(10 ** 8), None
    print("Отправьте боту в личку этот код: %s\nЖду..." % code)
    while True:
        r = api(token, proxy, "getUpdates", timeout=50, allowed_updates=["message"], **({"offset": offset} if offset else {}))
        if not r.get("ok"):
            if (r.get("error_code") or 500) < 500 and r["error_code"] != 429:
                sys.exit("Telegram: " + conf.explain(r))
            if told != r.get("description"):
                told = r.get("description")
                print("Telegram: %s\nПовторяю, Ctrl+C — прервать." % conf.explain(r))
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
            print("Пришло сообщение без кода, жду код %s" % code)


def check_claude():
    """Stop with an explanation if Claude Code cannot be used."""
    exe = conf.program()
    if not exe:
        sys.exit(conf.NO_CLAUDE)

    def run(*args):
        return subprocess.run([exe, *args], env=conf.cli_env(), stdin=subprocess.DEVNULL, capture_output=True, timeout=60)
    try:
        if b"[" not in run("agents", "--json", "--all").stdout:
            sys.exit("Claude Code не показывает фоновые сессии. Обновите его: claude update")
        if run("auth", "status").returncode:
            sys.exit("Claude Code не выполнил вход. Запустите claude, войдите и повторите настройку.")
    except (OSError, subprocess.SubprocessError) as e:
        sys.exit("Claude Code не запускается (%s): %s" % (type(e).__name__, exe))


def ask_folder(old):
    """The folder for new sessions. Claude Code starts nothing in the background in the home folder or in one it does not trust."""
    while True:
        text = input("Папка проекта для новых сессий%s: " % (" [%s]" % old if old else "")).strip().strip('"\'') or old
        cwd = os.path.abspath(os.path.expanduser(text)) if text else ""
        if not cwd:
            print("Укажите папку, например %s" % os.path.join(conf.HOME, "projects", "my-app"))
        elif not os.path.isdir(cwd):
            print("Нет такой папки: " + cwd)
        elif os.path.normcase(cwd) == os.path.normcase(conf.HOME):
            print("Домашняя папка не подходит: Claude Code не запускает в ней фоновые сессии. Укажите папку внутри неё.")
        else:
            break
    while not trusts(cwd):
        print("Claude Code ещё не доверяет этой папке, фоновая сессия в ней не запустится. Откройте второй терминал:\n"
              '  cd "%s"\n  claude\nи подтвердите доверие.' % cwd)
        if input("Enter — проверить ещё раз, 2 — продолжить так: ").strip() == "2":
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
        print("⚠️ Не вышло ограничить доступ к файлу. Проверьте, кто может его читать: %s" % path)
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    os.replace(tmp, path)


def main():
    path = os.path.join(BASE, ".env")
    lines = []
    if os.path.exists(path):
        if not yes("%s уже есть. Изменить? Настройки, о которых я не спрошу, останутся." % path):
            return
        lines = conf.read(path)
    old = conf.parse(lines)
    print("Проверяю Claude Code...")
    check_claude()
    print("Создайте бота в @BotFather и скопируйте токен.")
    ask = getpass.getpass if sys.stdin.isatty() else input
    while True:
        token = ask("Токен (не отображается%s): " % (", Enter — прежний" if old.get("TELEGRAM_BOT_TOKEN") else "")).strip() or old.get("TELEGRAM_BOT_TOKEN", "")
        if not re.fullmatch(r"\d+:[\w-]{30,}", token, re.A):
            print("Это не похоже на токен, он выглядит как 123456789:AAE... Вставьте его правой кнопкой мыши.")
            continue
        proxy = input("Прокси, если Telegram недоступен напрямую: http://узел:порт или socks5h://узел:порт (Enter — %s): " % (
            "прежний, «-» — без него" if old.get("TELEGRAM_PROXY") else "без него")).strip() or old.get("TELEGRAM_PROXY", "")
        proxy = "" if proxy == "-" else proxy
        me = api(token, proxy, "getMe")
        if me.get("ok"):
            break
        print("Бот не отвечает: %s\nПопробуем ещё раз, Ctrl+C — прервать." % conf.explain(me))
    print("Бот: @%s\n\nКак показывать сессии?\n  1. Темы: у каждой сессии своя тема в личке с ботом"
          "\n  2. Один чат: сессию выбирает команда /chats" % me["result"]["username"])
    was = "2" if old.get("HUB_LAYOUT") == "single" else "1"
    single = (input("Выбор [%s]: " % was).strip() or was) == "2"
    while not single and not (me.get("result") or {}).get("has_topics_enabled"):
        print("Без Threaded Mode темы не создаются. Включите его: @BotFather → Bot Settings → Threaded Mode, "
              "и выключите «Disallow users to create new threads».")
        single = input("Enter — проверить ещё раз, 2 — один чат: ").strip() == "2"
        me = api(token, proxy, "getMe")
    cwd = ask_folder(old.get("HUB_CWD"))
    owner = find_owner(token, proxy)
    write_env(path, merged(lines, {
        "TELEGRAM_BOT_TOKEN": token, "OWNER_ID": owner, "HUB_LAYOUT": "single" if single else "topics", "HUB_CWD": cwd,
        "HUB_PERMISSION_MODE": old.get("HUB_PERMISSION_MODE") or "auto", "TELEGRAM_PROXY": proxy or None}))
    print('\nГотово: %s\nЗапуск в этом окне:       python "%s"\nЗапуск вместе с Windows:  python "%s" install\nЕсли хаб уже работает, перезапустите его.' % (
        path, os.path.join(conf.HERE, "hub.py"), os.path.join(conf.HERE, "autostart.py")))
    groups = os.path.join(BASE, "groups")
    if not trusts(groups):
        os.makedirs(groups, exist_ok=True)
        print('\nЕсли добавите бота в группу, один раз подтвердите доверие и этой папке:\n  cd "%s"\n  claude' % groups)


if __name__ == "__main__":
    conf.utf8()
    try:
        main()
    except conf.ConfigError as e:
        sys.exit(str(e))
    except (EOFError, KeyboardInterrupt):
        sys.exit("\nПрервано, настройки не изменены.")
