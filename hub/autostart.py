#!/usr/bin/env python3
"""Start the hub without a window when you sign in to Windows.

    python hub/autostart.py install     register the task and start the hub (again after moving the folder)
    python hub/autostart.py remove      stop the hub and delete the task
"""
import os
import subprocess
import sys
import tempfile
from xml.sax.saxutils import escape

import conf

TASK = "Claude session hub"
# The trigger repeats every 5 minutes: a running hub ignores it (IgnoreNew), a crashed one comes back.
XML = """<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo><Description>Telegram hub for Claude Code sessions</Description></RegistrationInfo>
  <Triggers><LogonTrigger>
    <Repetition><Interval>PT5M</Interval><StopAtDurationEnd>false</StopAtDurationEnd></Repetition>
    <Enabled>true</Enabled><UserId>{user}</UserId>
  </LogonTrigger></Triggers>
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


def install(t):
    why = conf.missing(t)
    if why:
        sys.exit(why)
    try:
        conf.load(conf.BASE)
    except conf.ConfigError as e:
        sys.exit(str(e))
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


def remove(t):
    schtasks("/End")
    if not schtasks("/Delete", "/F"):
        sys.exit(t("The task was not deleted."))
    print(t("Autostart is removed, the hub is stopped. The settings are still in %s") % conf.BASE)


if __name__ == "__main__":
    conf.utf8()
    t = conf.language(conf.BASE)
    todo = {"install": install, "remove": remove}.get("".join(sys.argv[1:]))
    if not todo:
        sys.exit(t("python hub/autostart.py install — turn autostart on\npython hub/autostart.py remove — turn it off"))
    todo(t)
