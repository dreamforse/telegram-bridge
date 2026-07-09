#!/usr/bin/env python3
"""PreToolUse gate: honors a stop flag set by the ozon-bridge Telegram bot (/stop).

The bot writes ~/.claude/channels/ozon-bridge/stop.flag when the owner sends
/stop. This gate runs before every tool call; when a fresh flag exists it is
consumed and the tool call is denied with an instruction to wrap up — a soft
Ctrl+C from Telegram. Any inbound channel message clears the flag plugin-side,
so a stop never blocks the next task. Always exits 0.
"""
import json
import os
import sys
import time

_BASE = (os.environ.get("OZON_BRIDGE_STATE_DIR", "").strip()
         or os.path.join(os.path.expanduser("~"), ".claude", "channels", "ozon-bridge"))
FLAG = os.path.join(_BASE, "stop.flag")
MAX_AGE_S = 600  # ignore stale flags


def main() -> None:
    try:
        st = os.stat(FLAG)
    except OSError:
        return  # no flag — the common fast path
    age = time.time() - st.st_mtime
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
