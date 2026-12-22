#!/usr/bin/env python3
"""PreToolUse gate: honors a stop flag set by the ozon-bridge Telegram bot (/stop).

The bot writes ~/.claude/channels/ozon-bridge/stop.flag when the owner sends
/stop. This gate runs before every tool call; when a fresh flag exists it is
consumed and the tool call is denied with an instruction to wrap up — a soft
Ctrl+C from Telegram. Any delivered channel message clears the flag plugin-side,
so a stop never blocks the next task. Always exits 0.

The hook is registered for every session of the computer, so a flag is taken
only by a session that has received messages from the channel. A session that
has not received any yet cannot be stopped this way.
"""
import json
import os
import sys
import time

_BASE = (os.environ.get("OZON_BRIDGE_STATE_DIR", "").strip()
         or os.path.join(os.path.expanduser("~"), ".claude", "channels", "ozon-bridge"))
FLAG = os.path.join(_BASE, "stop.flag")
MAX_AGE_S = 600  # ignore stale flags
TAG = b'<channel source=\\"plugin:'  # as it is escaped in the transcript


def is_channel_session() -> bool:
    """Has this session received a message from the channel? True if unknown."""
    try:
        path = json.loads(sys.stdin.buffer.read())["transcript_path"]
        with open(os.path.expanduser(path), "rb") as f:
            for line in f:
                if TAG in line:
                    o = json.loads(line)
                    if o.get("type") == "user" and "toolUseResult" not in o:
                        return True
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return False


def main() -> None:
    try:
        st = os.stat(FLAG)
    except OSError:
        return  # no flag — the common fast path
    age = time.time() - st.st_mtime
    if age <= MAX_AGE_S and not is_channel_session():
        return  # leave the flag for the session it is meant for
    try:
        os.remove(FLAG)  # consume regardless of freshness
    except OSError:
        pass
    if age > MAX_AGE_S:
        return
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "Пользователь отправил /stop через Telegram: остановись сейчас. "
                "Сверни текущую работу в 1-2 предложения (что успел / что осталось) "
                "и жди следующего сообщения. Не начинай новых действий."
            ),
        }
    }))


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
