#!/usr/bin/env python3
"""Start the hub without a window when you sign in: a task of Task Scheduler on Windows, an agent of launchd on a Mac.

    python hub/autostart.py install     register the task and start the hub (again after moving the folder)
    python hub/autostart.py restart     stop the hub, start it again and check that it runs
    python hub/autostart.py remove      stop the hub and delete the task
"""
import os
import plistlib
import subprocess
import sys
import tempfile
import time
from xml.sax.saxutils import escape

import conf

TASK = "Claude session hub"
LABEL = "claude-session-hub"
PLIST = os.path.join(conf.HOME, "Library", "LaunchAgents", LABEL + ".plist")
STOP = "launchctl bootout gui/$(id -u)/%s" % LABEL if conf.MAC else 'schtasks /End /TN "%s"' % TASK            # for a person to type
# The trigger repeats every 5 minutes: a running hub ignores it (IgnoreNew), a crashed one comes back.
# The repeat of a LogonTrigger begins only at the next sign-in, so the TimeTrigger does the same from the moment of the installation.
XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Telegram hub for Claude Code sessions</Description></RegistrationInfo>
  <Triggers><LogonTrigger>
    <Repetition><Interval>PT5M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
    <Enabled>true</Enabled><UserId>{user}</UserId>
  </LogonTrigger><TimeTrigger>
    <Repetition><Interval>PT5M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
    <StartBoundary>2020-01-01T00:00:00</StartBoundary><Enabled>true</Enabled>
  </TimeTrigger></Triggers>
  <Principals><Principal id="Author"><UserId>{user}</UserId><LogonType>InteractiveToken</LogonType><RunLevel>LeastPrivilege</RunLevel></Principal></Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <StartWhenAvailable>true</StartWhenAvailable>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>5</Priority>
  </Settings>
  <Actions Context="Author"><Exec><Command>{python}</Command><Arguments>"{hub}"</Arguments><WorkingDirectory>{folder}</WorkingDirectory></Exec></Actions>
</Task>
"""


def task_xml(user, python):
    return XML.format(user=escape(user), python=escape(python), hub=escape(os.path.join(conf.HERE, "hub.py")), folder=escape(conf.HERE))


def schtasks(*args):
    return subprocess.run(["schtasks", *args, "/TN", TASK]).returncode == 0      # it prints its errors itself


def agent():
    """The file for launchd. It starts the hub at sign-in and again when it has ended, but not more often than once a minute."""
    env = {k: os.environ[k] for k in ("PATH", "SESSION_HUB_DIR", "CLAUDE_CONFIG_DIR") if os.environ.get(k)}          # launchd knows nothing of the shell
    return plistlib.dumps({
        "Label": LABEL, "ProgramArguments": [sys.executable, os.path.join(conf.HERE, "hub.py")], "WorkingDirectory": conf.HERE,
        "EnvironmentVariables": env, "RunAtLoad": True, "KeepAlive": True, "ThrottleInterval": 60,
        "ProcessType": "Interactive",        # or the Mac slows it down as a background program
        "AbandonProcessGroup": True})        # the sessions that the hub has started live on when it ends


def launchctl(*args):
    return subprocess.run(["/bin/launchctl", *args], capture_output=True).returncode == 0


def domain():
    return "gui/%d" % os.getuid()


def loaded():
    return launchctl("print", "%s/%s" % (domain(), LABEL))


def pause():
    """The hub is not started by itself until resume(). An agent of launchd that is stopped does not come back anyway."""
    return conf.MAC or schtasks("/Change", "/DISABLE")


def resume():
    return conf.MAC or schtasks("/Change", "/ENABLE")


def stop():
    if not conf.MAC:
        return schtasks("/End")
    launchctl("bootout", "%s/%s" % (domain(), LABEL))
    for _ in range(40):                      # it answers before the agent is really gone, and a new one is refused until then
        if not loaded():
            return True
        time.sleep(0.25)
    return False


def run():
    if not conf.MAC:
        return schtasks("/Run")
    return os.path.isfile(PLIST) and (loaded() or launchctl("bootstrap", domain(), PLIST))


def program():
    """What autostart runs, as text, or nothing if it is off."""
    if conf.MAC:
        try:
            with open(PLIST, "rb") as f:
                return "\n".join(plistlib.load(f)["ProgramArguments"])
        except (OSError, KeyError, plistlib.InvalidFileException):
            return ""
    return subprocess.run(["schtasks", "/Query", "/TN", TASK, "/XML"], capture_output=True).stdout.decode("utf-8", "replace").replace("\0", "")


def install_mac(t):
    os.makedirs(os.path.dirname(PLIST), exist_ok=True)
    stop()
    with open(PLIST, "wb") as f:
        f.write(agent())
    if not run():
        sys.exit(t("The task was not started. Turn autostart on: python hub/autostart.py install"))
    if any(conf.HERE.startswith(os.path.join(conf.HOME, x) + os.sep) for x in ("Desktop", "Documents", "Downloads")):
        print(t("⚠️ macOS may not let a program without a window read this folder: %s. If the hub does not start, run python hub/release.py: "
                "it starts the hub from a copy.") % conf.HERE)
    print(t("Done: the hub starts without a window when you sign in to the Mac. Log: %s\n"
            "If the hub is already open in a terminal, close it: autostart will start its own within a minute.") % os.path.join(conf.BASE, "hub.log"))


def install(t):
    why = conf.missing(t)
    if why:
        sys.exit(why)
    try:
        conf.load(conf.BASE)
    except conf.ConfigError as e:
        sys.exit(str(e))
    if conf.MAC:
        return install_mac(t)
    python = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    if not os.path.isfile(python):
        sys.exit(t("There is no file %s: install Python from python.org.") % python)
    if os.environ.get("SESSION_HUB_DIR"):
        print(t("SESSION_HUB_DIR must be a permanent Windows variable (use setx), or the task will not see it."))
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "task.xml")
        with open(path, "w", encoding="utf-16") as f:
            f.write(task_xml(conf.user_sid(), python))
        if not schtasks("/Create", "/F", "/XML", path):
            sys.exit(t("The task was not created. If access was denied, open a terminal as administrator of the same account."))
    schtasks("/Run")
    print(t("Done: the hub starts without a window when you sign in to Windows. Log: %s\n"
            "If the hub is already open in a terminal, close it: the task will start its own within 5 minutes.") % os.path.join(conf.BASE, "hub.log"))


def restart(t):
    stop()
    guard = conf.lock(wait=20)               # it is free when the old hub has really stopped
    if not guard:
        sys.exit(t("The old hub does not stop. Close its window if it is open in a terminal."))
    guard.close()
    if not run():
        sys.exit(t("The task was not started. Turn autostart on: python hub/autostart.py install"))
    for _ in range(40):
        time.sleep(0.5)
        probe = conf.lock()
        if not probe:
            return print(t("The hub runs again."))
        probe.close()
    sys.exit(t("The hub has not started. Log: %s") % os.path.join(conf.BASE, "hub.log"))


def remove(t):
    stop()
    if conf.MAC and os.path.isfile(PLIST):
        os.remove(PLIST)
    elif conf.MAC or not schtasks("/Delete", "/F"):
        sys.exit(t("The task was not deleted."))
    print(t("Autostart is removed, the hub is stopped. The settings are still in %s") % conf.BASE)


if __name__ == "__main__":
    conf.utf8()
    t = conf.language(conf.BASE)
    todo = {"install": install, "restart": restart, "remove": remove}.get("".join(sys.argv[1:]))
    if not todo:
        sys.exit(t("python hub/autostart.py install — turn autostart on\npython hub/autostart.py restart — restart the hub\npython hub/autostart.py remove — turn it off"))
    todo(t)
