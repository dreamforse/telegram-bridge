**English** | [Русский](README.ru.md)

# Legacy channel plugin

This is the first version of the bridge: a Claude Code channel plugin (`plugin/`) and hooks that mirror answers to Telegram
(`hooks/`). It is **unsupported and kept for reference**. For new installations use the [session hub](../hub/README.md).

`ozon-bridge` is a historical name. It has nothing to do with any marketplace. It stays because installed copies depend on it
for their state folder, `~/.claude/channels/ozon-bridge/`. Never run the plugin and the hub on the same bot.

| Part | Purpose |
|---|---|
| `plugin/mcp_server.py` | Telegram bot (aiogram) and MCP channel server in one process |
| `plugin/mcp_access.py`, `plugin/skills/access/` | Pairing codes and allowlists |
| `hooks/telegram_mirror.py` | `Stop` and `PostToolUse` hook: sends answers and interim comments to Telegram |
| `hooks/stop_gate.py` | `PreToolUse` hook: makes `/stop` work |
| `hooks/TELEGRAM_MIRROR_SPEC.md` | Historical design document, not updated with the code |

## Notes for existing installations

- There is no marketplace file and no installer here. The plugin was run from a private marketplace.
- The bridge starts only in the session whose `claude` was started with `--channels` or
  `--dangerously-load-development-channels` naming `ozon-bridge`. In every other session it exits at once. In an organization,
  channels must also be allowed in managed settings.
- The hooks are registered in `settings.json` with absolute paths. They run in every session on the computer and ignore
  sessions without messages from the channel. `/stop` therefore works only after the session has received its first message
  from Telegram.
- The file `mirror.off` in the state folder turns the mirror off.

## Settings

The plugin reads `.env` in the state folder, and environment variables take precedence. The mirror reads only `.env`.
`OZON_BRIDGE_STATE_DIR` must be an environment variable.

| Name | Meaning |
|---|---|
| `TELEGRAM_BOT_TOKEN` | Token of the bot, required |
| `TELEGRAM_PROXY` | Proxy. Without it the plugin uses `HTTPS_PROXY`, then `HTTP_PROXY` |
| `GEMINI_SA_KEY` | Google service account file for voice transcription |
| `OZON_BRIDGE_STATE_DIR` | Another state folder |
| `OZON_BRIDGE_FORCE=1` | Start the bridge without checking the channel flag |
| `MIRROR_CHAT_ID` | Chat for answers without an incoming message. Default: the first id in `access.json` |
| `MIRROR_ENABLED=0` | Turn the mirror off |
| `MIRROR_PREFIX` | Text before every mirrored answer |
| `MIRROR_RICH=0` | Send HTML messages instead of rich messages |
| `MIRROR_MAX_CHUNKS` | Most messages for one HTML text, default 12 |
| `MIRROR_FORCE=1` | Mirror the last answer also when the transcript cannot be read |

## Tests

```
python -m pip install -r legacy/plugin/requirements.txt
python legacy/plugin/test_access.py
python legacy/hooks/test_telegram_mirror.py
```
