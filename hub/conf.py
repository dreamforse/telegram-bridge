"""What hub.py, setup.py and autostart.py share: the .env file, the Claude Code program and its folder."""
import importlib.util
import os
import re
import shutil
import subprocess
import sys

HOME = os.path.expanduser("~")
BASE = os.environ.get("SESSION_HUB_DIR") or os.path.join(HOME, ".claude", "channels", "session-hub")
HERE = os.path.dirname(os.path.abspath(__file__))
INSTALL = 'python -m pip install -r "%s"' % os.path.join(HERE, "requirements.txt")
NO_CLAUDE = "Claude Code не найден: команды claude нет в PATH. Установите его, откройте новый терминал и проверьте: claude --version"
# Variables of the user: sign-in, provider, folders. Everything else named CLAUDE* belongs to the session that started us.
KEEP_RE = re.compile(r"CLAUDE_CONFIG_DIR|CLAUDE_CODE_(?:OAUTH_TOKEN$|USE_|SKIP_\w*AUTH|CLIENT_|CERT_STORE|API_KEY_HELPER|GIT_BASH_PATH"
                     r"|MAX_|DISABLE_|ENABLE_|PROXY_|SUBAGENT_MODEL)")


class ConfigError(Exception):
    """The text is for the user."""


def utf8():
    """Output to a pipe has the encoding of the system, which may have no Cyrillic. Under pythonw there is no output."""
    for f in (sys.stdout, sys.stderr, sys.stdin):
        if f and not f.isatty():
            f.reconfigure(encoding="utf-8", errors="replace")


def missing():
    """Why the hub cannot work in this Python, or None."""
    if os.name != "nt":
        return "Хаб работает только в Windows."
    if sys.version_info < (3, 10):
        return "Нужен Python 3.10 или новее, сейчас %d.%d." % sys.version_info[:2]
    no = [m for m in ("requests", "pyte", "winpty") if not importlib.util.find_spec(m)]
    return "Не хватает библиотек: %s. Выполните:\n  %s" % (", ".join(no), INSTALL) if no else None


# ---- .env -----------------------------------------------------------------------
def value(v):
    """Quotes and a comment after the value are not a part of it."""
    m = re.fullmatch(r"""\s*(["'])(.*?)\1\s*(?:#.*)?""", v)
    return m[2] if m else re.sub(r"(?:^|\s+)#\s.*", "", v).strip()


def read(path):
    """-> lines of the file. Notepad and PowerShell may add a mark or write UTF-16."""
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig").splitlines()
    except UnicodeDecodeError:
        raise ConfigError("%s: сохраните файл в кодировке UTF-8." % path) from None


def key(line):
    """Name of the setting in this line, or None."""
    return line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None


def parse(lines):
    return {key(x): value(x.split("=", 1)[1]) for x in lines if key(x)}


def load(base):
    """Settings of one bot. ConfigError says what to correct."""
    path = os.path.join(base, ".env")
    if not os.path.isfile(path):
        raise ConfigError("Нет файла настроек %s. %s" % (path, "Рядом лежит .env.txt: уберите из имени «.txt»." if os.path.isfile(path + ".txt")
                          else "Создайте его: python \"%s\"" % os.path.join(HERE, "setup.py")))
    env = parse(read(path))
    if not env.get("TELEGRAM_BOT_TOKEN"):
        raise ConfigError("%s: не заполнен TELEGRAM_BOT_TOKEN." % path)
    if not re.fullmatch("[0-9]+", env.get("OWNER_ID", "")):
        raise ConfigError("%s: OWNER_ID — ваш числовой id в Telegram, сейчас %s." % (path, "там не число" if env.get("OWNER_ID") else "его нет"))
    return env


def explain(r):
    """A failed answer of Telegram, or the type of a network error -> what to do about it."""
    code, why = r.get("error_code"), str(r.get("description"))
    if code in (401, 404):
        return "Telegram не принял токен бота (%s). Скопируйте его заново в @BotFather." % why
    if code == 409:
        return ("у бота включён webhook, снимите его методом deleteWebhook" if "webhook" in why else
                "этого бота уже опрашивает другая программа. Остановите её или возьмите другого бота") + " (%s)." % why
    if why in ("InvalidSchema", "InvalidProxyURL", "InvalidURL", "LocationParseError"):
        return "адрес прокси не подходит (%s). Нужен http://узел:порт или socks5h://узел:порт; для SOCKS выполните:\n  %s" % (why, INSTALL)
    if code is None:
        return "нет связи с Telegram (%s). Если он недоступен напрямую, нужен прокси (TELEGRAM_PROXY)." % why
    return why


# ---- Claude Code ----------------------------------------------------------------
def dot(*parts):
    """A path in the folder of Claude Code."""
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude"), *parts)


def claude_json():
    return os.path.join(os.environ.get("CLAUDE_CONFIG_DIR") or HOME, ".claude.json")


def cli_env():
    """The environment without the marks of a Claude Code session in which the hub may have been started."""
    return {k: v for k, v in os.environ.items() if not k.upper().startswith("CLAUDE") or KEEP_RE.match(k.upper())}


def program():
    """Full path of claude.exe or None. npm puts only claude.cmd into PATH; a .cmd is never run, because cmd.exe
    would execute parts of a message as commands. The program that it starts is taken instead."""
    path = shutil.which("claude")
    if not path or not path.lower().endswith((".cmd", ".bat")):
        return path
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            found = re.findall(r'"%(?:~dp0|dp0%)[\\/]*([^"%]*claude[^"%]*\.exe)"', f.read(), re.I)
    except OSError:
        found = []
    for x in found + [r"node_modules\@anthropic-ai\claude-code\bin\claude.exe"]:
        x = os.path.normpath(os.path.join(os.path.dirname(path), x.replace("\\", os.sep)))
        if os.path.isfile(x):
            return x
    return None


def user_sid():
    """The name alone may be unknown to icacls and Task Scheduler, the SID never is."""
    out = subprocess.run(["whoami", "/user", "/fo", "csv", "/nh"], capture_output=True).stdout
    return re.findall(rb"S-1-[\d-]+", out)[-1].decode()
