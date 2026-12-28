"""What hub.py, setup.py and autostart.py share: the .env file, the Claude Code program and its folder."""
import importlib.util
import os
import re
import shutil
import socket
import subprocess
import sys
import time

from lang import EN, Lang, N

HOME = os.path.expanduser("~")
BASE = os.environ.get("SESSION_HUB_DIR") or os.path.join(HOME, ".claude", "channels", "session-hub")
HERE = os.path.dirname(os.path.abspath(__file__))
MAC = sys.platform == "darwin"
INSTALL = 'python -m pip install -r "%s"' % os.path.join(HERE, "requirements.txt")
LOCK_PORT = 47619
NO_CLAUDE = N("Claude Code is not found: there is no claude command in PATH. Install it, open a new terminal and check: claude --version")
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


def lock(wait=0):
    """One hub per machine, and no setup next to it. -> a socket to keep until the end, or None. wait: seconds. After schtasks /End the old hub
    lives for about a second more, and a new one is here after a third of a second."""
    end = time.time() + wait
    while True:
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", LOCK_PORT))
            return s
        except OSError:
            s.close()
        if time.time() >= end:
            return None
        time.sleep(0.25)


def normal_priority():
    """Windows starts a scheduled task as a background program: the disk serves it last, and its memory is the first to be moved out. On a
    busy computer such a hub stands still for minutes, and what it starts inherits this. -> True if nothing has failed"""
    if os.name != "nt":
        return True
    import ctypes
    kernel, nt = ctypes.WinDLL("kernel32"), ctypes.WinDLL("ntdll")
    kernel.GetCurrentProcess.restype = ctypes.c_void_p
    kernel.SetPriorityClass.argtypes = ctypes.c_void_p, ctypes.c_ulong
    nt.NtSetInformationProcess.argtypes = ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, ctypes.c_ulong
    me, done = kernel.GetCurrentProcess(), []
    done.append(kernel.SetPriorityClass(me, 0x20) != 0)          # NORMAL_PRIORITY_CLASS
    for what, normal in ((33, 2), (39, 5)):  # ProcessIoPriority, ProcessPagePriority
        done.append(nt.NtSetInformationProcess(me, what, ctypes.byref(ctypes.c_ulong(normal)), 4) == 0)
    return all(done)


def own_console():
    """pythonw has no console, and winpty makes a hidden one for every `claude attach` without closing all its handles: each leaves a conhost.exe with
    a hidden window until the hub ends. With a console of our own nothing is left behind. -> True if there is one now"""
    if os.name != "nt":
        return True
    import ctypes
    kernel, user = ctypes.WinDLL("kernel32"), ctypes.WinDLL("user32")
    kernel.GetConsoleWindow.restype, user.ShowWindow.argtypes = ctypes.c_void_p, (ctypes.c_void_p, ctypes.c_int)
    if kernel.GetConsoleCP():                # started in a terminal
        return True
    if hasattr(kernel, "AllocConsoleWithOptions"):       # Windows 11 24H2 and newer: a console without a window
        class Options(ctypes.Structure):
            _fields_ = [("mode", ctypes.c_int), ("use_show", ctypes.c_int), ("show", ctypes.c_ushort)]
        got = ctypes.c_int(0)
        if kernel.AllocConsoleWithOptions(ctypes.byref(Options(2, 0, 0)), ctypes.byref(got)) == 0 and got.value:
            return True
    if not kernel.AllocConsole():
        return False
    user.ShowWindow(kernel.GetConsoleWindow(), 0)
    return True


def missing(t):
    """Why the hub cannot work in this Python, or None."""
    if os.name != "nt" and not MAC:
        return t("The hub works only on Windows and macOS.")
    if sys.version_info < (3, 10):
        return t("Python 3.10 or newer is needed, this is %d.%d.") % sys.version_info[:2]
    no = [m for m in ("requests", "pyte", "ptyprocess" if MAC else "winpty") if not importlib.util.find_spec(m)]
    return t("Some libraries are missing: %s. Run:\n  %s") % (", ".join(no), INSTALL) if no else None


# ---- .env -----------------------------------------------------------------------
def value(v):
    """Quotes and a comment after the value are not a part of it."""
    m = re.fullmatch(r"""\s*(["'])(.*?)\1\s*(?:#.*)?""", v)
    return m[2] if m else re.sub(r"(?:^|\s+)#\s.*", "", v).strip()


def read(path, t=EN):
    """-> lines of the file. Notepad and PowerShell may add a mark or write UTF-16."""
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return raw.decode("utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig").splitlines()
    except UnicodeDecodeError:
        raise ConfigError(t("%s: save this file in UTF-8.") % path) from None


def key(line):
    """Name of the setting in this line, or None."""
    return line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None


def parse(lines):
    return {key(x): value(x.split("=", 1)[1]) for x in lines if key(x)}


def language(base):
    """The language of a bot, also when its other settings are wrong or missing."""
    try:
        return Lang(parse(read(os.path.join(base, ".env"))).get("HUB_LANG"))
    except (OSError, ConfigError):
        return EN


def load(base, t=None):
    """Settings of one bot. ConfigError says what to correct, in the language t or in that of the bot."""
    path, t = os.path.join(base, ".env"), t or language(base)
    if not os.path.isfile(path):
        raise ConfigError(t("There is no settings file %s. %s") % (path, t("There is a .env.txt next to it: remove \".txt\" from its name.")
                          if os.path.isfile(path + ".txt") else t("Create it: python \"%s\"") % os.path.join(HERE, "setup.py")))
    env = parse(read(path, t))
    if not env.get("TELEGRAM_BOT_TOKEN"):
        raise ConfigError(t("%s: TELEGRAM_BOT_TOKEN is empty.") % path)
    if not re.fullmatch("[0-9]+", env.get("OWNER_ID", "")):
        raise ConfigError(t("%s: OWNER_ID must be your numeric Telegram id, but it %s.") % (
            path, t("is not a number") if env.get("OWNER_ID") else t("is missing")))
    return env


def explain(t, r):
    """A failed answer of Telegram, or the type of a network error -> what to do about it."""
    code, why = r.get("error_code"), str(r.get("description"))
    if code in (401, 404):
        return t("Telegram did not accept the bot token (%s). Copy it again from @BotFather.") % why
    if code == 409:
        return (t("The bot has a webhook, remove it with the deleteWebhook method") if "webhook" in why else
                t("Another program is already polling this bot. Stop that program or use another bot")) + " (%s)." % why
    if why in ("InvalidSchema", "InvalidProxyURL", "InvalidURL", "LocationParseError"):
        return t("The proxy address does not work (%s). It must look like http://host:port or socks5h://host:port; for SOCKS run:\n  %s") % (why, INSTALL)
    if code is None:
        return t("Cannot connect to Telegram (%s). If Telegram is blocked in your network, set a proxy (TELEGRAM_PROXY).") % why
    return "Telegram: " + why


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
