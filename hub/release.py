#!/usr/bin/env python3
"""Put the last commit of this folder into the running hub: test it, copy it, restart the hub, look whether it works. With a way back.

    python hub/release.py            all tests, a copy, the restart, the check; if the hub does not run well, the release before comes back
    python hub/release.py back       the release before
    python hub/release.py status     which release runs

The hub then runs from a folder of its own, "app" next to its settings. So it does not change while somebody works on the code here.
"""
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time

import autostart
import conf

APP, BEFORE, NEW = (os.path.join(conf.BASE, x) for x in ("app", "app.before", "app.new"))
LOG, NOTE = os.path.join(conf.BASE, "hub.log"), "release.txt"
WATCH_S = 30              # so long the log of the new release is watched
PARTS = 4                 # processes for the tests
NETWORK = re.compile(r"ConnectionError|Timeout|Too Many Requests|ProxyError|SSLError")


def git(*args):
    p = subprocess.run(["git", "-C", conf.HERE, *args], capture_output=True)
    if p.returncode:
        sys.exit(p.stderr.decode("utf-8", "replace").strip() or "git %s" % args[0])
    return p.stdout


def note(folder):
    try:
        with open(os.path.join(folder, NOTE), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return None


def tests(folder):
    """All tests of this folder in some processes at once. They get empty settings: some of them clean the folder of the hub. -> what has failed"""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
        env = dict(os.environ, SESSION_HUB_DIR=os.path.join(d, "settings"), PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1")
        os.mkdir(env["SESSION_HUB_DIR"])
        code = "import unittest, test_hub; print('\\n'.join(t.id() for s in unittest.defaultTestLoader.loadTestsFromModule(test_hub) for t in s))"
        names = subprocess.run([sys.executable, "-c", code], cwd=folder, env=env, capture_output=True, text=True, encoding="utf-8").stdout.split()
        if len(names) < 2:
            return "the tests cannot be loaded"
        run = []
        for i in range(PARTS):               # a file: a command line holds only some of the names
            path = os.path.join(d, "%d.py" % i)
            with open(path, "w", encoding="utf-8") as f:
                f.write("import sys, unittest\nsys.path.insert(0, %r)\nsys.exit(not unittest.TextTestRunner(verbosity=0).run(unittest.defaultTestLoader.loadTestsFromNames(%r))"
                        ".wasSuccessful())\n" % (folder, names[i::PARTS]))
            out = open(path + ".out", "wb")
            run.append((subprocess.Popen([sys.executable, path], cwd=folder, env=env, stdout=out, stderr=out, stdin=subprocess.DEVNULL), out, path + ".out"))
        bad = []
        for p, out, path in run:
            code = p.wait()
            out.close()
            if code:
                with open(path, encoding="utf-8", errors="replace") as f:
                    bad.append(f.read()[-3000:])
        print("%d tests" % len(names))
        return "\n".join(bad)


def copy():
    """The last commit, not the files that lie here: what runs can always be found again."""
    if git("status", "--porcelain", "--", ".").strip():
        sys.exit("There are changes without a commit. Commit them first.")
    shutil.rmtree(NEW, ignore_errors=True)
    with tempfile.TemporaryFile() as f:
        f.write(git("archive", "--format=tar", "HEAD", "."))
        f.seek(0)
        with tarfile.open(fileobj=f) as tar:
            tar.extractall(os.path.join(NEW, "hub"), **({"filter": "data"} if hasattr(tarfile, "data_filter") else {}))
    with open(os.path.join(NEW, NOTE), "w", encoding="utf-8") as f:
        f.write("%s, %s" % (git("log", "-1", "--format=%h %s").decode("utf-8", "replace").strip(), time.strftime("%Y-%m-%d %H:%M")))


def move(old, new):
    for last in [False] * 20 + [True]:       # a program that has just ended still holds the folder for a moment
        try:
            return os.rename(old, new)
        except OSError:
            if last:
                raise
            time.sleep(0.5)


def quiet(seconds=60):
    """Wait until the hub is not in the middle of a message of the owner: one that it is typing into a session would be cut in two, and the rest of it lost."""
    calm = 0
    for _ in range(seconds):
        busy = False
        for path in [os.path.join(conf.BASE, "state.json")] + glob.glob(os.path.join(glob.escape(conf.BASE), "bots", "*", "state.json")):
            try:
                with open(path, encoding="utf-8") as f:
                    st = json.load(f)
                busy = busy or bool(st.get("doing") or st.get("work") or any(a.get("doing") for a in (st.get("asks") or {}).get("mail") or []))
            except FileNotFoundError:
                continue
            except (OSError, ValueError):    # it is being written
                busy = True
        calm = 0 if busy else calm + 1
        if calm > 2:
            return
        time.sleep(1)


def change(*moves):
    """Stop the hub, rename folders, start it. If a folder cannot be renamed, everything is as before."""
    done = []
    autostart.pause()                        # or the task would start the hub in the middle of it
    try:
        quiet()
        autostart.stop()
        guard = conf.lock(wait=20)
        if not guard:
            sys.exit("The hub does not stop. Close its window if it is open in a terminal.")
        guard.close()
        for old, new in moves:
            move(old, new)
            done.append((new, old))
    except OSError as e:
        for new, old in reversed(done):
            move(new, old)
        print("⚠️ A folder is in use, nothing was changed: %s" % e)
        return False
    finally:
        autostart.resume()
        start()
    return True


def start():
    """The task points to the same folder after every release, so it is registered only once."""
    task = autostart.program()
    if not os.path.isdir(APP) or os.path.join(APP, "hub", "hub.py").lower() in task.lower():
        autostart.run()
    else:
        subprocess.run([sys.executable, os.path.join(APP, "hub", "autostart.py"), "install"])


def works(offset):
    """Watch the log from this place on. -> None or what is wrong"""
    began, lines = time.time(), []
    while time.time() - began < WATCH_S + 20:
        time.sleep(1)
        try:
            with open(LOG, "rb") as f:
                f.seek(offset if os.path.getsize(LOG) >= offset else 0)              # the log can begin anew
                lines = f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            continue
        starts = [x for x in lines if " start cwd=" in x]
        errors = [x for x in lines if re.search(r"\b[A-Z]\w*(?:Error|Exception)\b", x) and not NETWORK.search(x)]
        if len(starts) > 1:
            return "it started %d times" % len(starts)
        if len(errors) > 2:
            return "\n".join(errors[-3:])
        if starts and time.time() - began > WATCH_S:
            probe = conf.lock()
            if probe:
                probe.close()
                return "it has ended"
            return None
    return "it has not started: %s" % (lines[-1] if lines else "nothing in the log")


def place():
    return os.path.getsize(LOG) if os.path.isfile(LOG) else 0


def swap():
    """The current release and the one before change places."""
    shutil.rmtree(NEW, ignore_errors=True)
    offset = place()
    return works(offset) if change((APP, NEW), (BEFORE, APP), (NEW, BEFORE)) else "the folders are in use"


def release():
    print("Tests...", flush=True)
    bad = tests(conf.HERE)
    if bad:
        sys.exit(bad + "\n\nNothing was changed in the running hub.")
    copy()
    first, offset, state = not os.path.isdir(APP), place(), os.path.join(conf.BASE, "state.json")
    if os.path.isfile(state):
        shutil.copy2(state, state + ".release")          # as it was before the new code has touched it
    if not first:
        shutil.rmtree(BEFORE, ignore_errors=True)
    if not change(*([] if first else [(APP, BEFORE)]), (NEW, APP)):
        sys.exit(1)
    print("Started, I watch the log for %d seconds..." % WATCH_S, flush=True)
    why = works(offset)
    if why and not first:
        print("The new release does not run well:\n%s\n\nI go back to the one before." % why)
        why = swap()
        sys.exit("The release before runs again: %s" % note(APP) if not why else "⚠️ The release before does not run either:\n%s" % why)
    if why:
        sys.exit("It does not run well:\n%s" % why)
    if os.path.isfile(os.path.join(conf.dot("skills"), "telegram-file", "SKILL.md")):          # they name the place of send.py
        subprocess.run([sys.executable, os.path.join(APP, "hub", "send.py"), "--install-skill"], stdout=subprocess.DEVNULL)
    print("The hub runs: %s\nBack to the release before: python hub/release.py back" % note(APP))


def back():
    if not os.path.isdir(BEFORE):
        sys.exit("There is no release before.")
    why = swap()
    sys.exit(why) if why else print("The hub runs: %s" % note(APP))


def status():
    print("runs: %s\nbefore: %s" % (note(APP) or "the code of a working folder", note(BEFORE) or "none"))


if __name__ == "__main__":
    conf.utf8()
    if os.name != "nt" and not conf.MAC:
        sys.exit("Only for the autostart of Windows and macOS. Elsewhere: git pull, then restart the hub.")
    todo = {"": release, "back": back, "status": status}.get("".join(sys.argv[1:]))
    todo() if todo else sys.exit(__doc__)
