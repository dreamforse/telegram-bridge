# telegram-bridge

Telegram как пульт для Claude Code: пишите сессиям с телефона, отвечайте на их вопросы, смотрите изменения,
откатывайте, управляйте моделью и правами. Работает с фоновыми сессиями, которые идут на вашем компьютере.

## Что выбрать

| | Темы | Один чат |
|---|---|---|
| Как выглядит | У каждой сессии своя тема в личке с ботом | Все сессии в одном чате, нужную выбирает `/chats` |
| Кому подходит | Ведёте несколько сессий сразу | Обычно одна сессия, нужен простой чат |
| Новая сессия | Создайте тему и напишите | `/new текст` |
| Что нужно от бота | Включить Threaded Mode в @BotFather | Ничего |
| Настройка | `HUB_LAYOUT=topics` | `HUB_LAYOUT=single` |

Остальные возможности одинаковы, формат можно сменить позже: поменяйте `HUB_LAYOUT`,
удалите `state.json` рядом с `.env` и подключите сессии заново. В обоих бота можно добавить в **группу**:
вы управляете, участники только пишут, доступа к командам и правке файлов у группы нет.

## Установка

Нужны Windows, Python 3.10+ и Claude Code с выполненным входом. На Linux и macOS не работает: ввод в живую сессию
сделан через Windows ConPTY.

```
pip install -r hub/requirements.txt
python hub/setup.py      # спросит токен, формат и папку, сам определит ваш id
python hub/hub.py
```

Все команды, группы, несколько ботов и устройство описаны в [hub/README.md](hub/README.md).

**Важно.** Бот выполняет ваши сообщения на вашем компьютере, а тексты сессий проходят через Telegram.
Не давайте никому токен и включите Restrict bot usage в @BotFather, если не пользуетесь группами.

---

Ниже описан прежний плагин канала (`plugin/`, `hooks/`). Новым пользователям он не нужен. Не включайте его на том же
боте, что и хаб: два поллера на одном токене мешают друг другу.

# Прежний плагин


Telegram ↔ Claude Code мост: MCP-плагин канала + зеркальные hooks. Превращает
Telegram-бота в полноценный пульт управления сессией Claude Code.

## Возможности

| Функция | Как работает |
|---|---|
| Входящие сообщения | бот (aiogram, long-polling) → MCP channel-notification → сессия |
| Авто-зеркало ответов | `Stop`-hook: финальный текст ответа → markdown→Telegram-HTML → чат |
| ⚙️ Промежуточные сообщения | `PostToolUse`-hook: завершённые рабочие комментарии летят по ходу |
| Голос → текст | плагин сам скачивает voice и транскрибирует через Gemini (Vertex AI) |
| Фото/файлы | в обе стороны (`reply` c `files`, входящие фото/документы) |
| `/stop` | мягкий Ctrl+C: флаг → `PreToolUse`-гейт блокирует следующее действие |
| `/sess` | запрос статуса сессии (доставляется как обычное сообщение) |
| `/reload` | перечитать `.env` канала на лету |
| Доступ | pairing/allowlist (`skills/access`), приватные команды — только владельцу |

## Структура

```
plugin/            # MCP-плагин (ставится в marketplace Claude Code)
  .claude-plugin/plugin.json
  .mcp.json        # stdio-сервер: python mcp_server.py
  mcp_server.py    # aiogram-бот + MCP-сервер в одном процессе
  mcp_access.py    # pairing / allowlist / gate
  skills/access/   # /ozon-bridge:access — управление доступом
hooks/             # ставятся в ~/.claude/hooks/ + регистрация в settings.json
  telegram_mirror.py       # Stop + PostToolUse зеркало (md→TG HTML, чанкер 4096 UTF-16)
  test_telegram_mirror.py  # 82 теста (unittest, без сети)
  stop_gate.py             # PreToolUse гейт для /stop
  TELEGRAM_MIRROR_SPEC.md  # полная спека зеркала
```

## Установка

1. Плагин: положить `plugin/` в marketplace и включить в `settings.json`
   (`enabledPlugins` + `allowedChannelPlugins`, `channelsEnabled: true`).
2. Конфиг канала `~/.claude/channels/ozon-bridge/.env`:
   ```
   TELEGRAM_BOT_TOKEN=<токен бота>
   TELEGRAM_PROXY=http://127.0.0.1:10809   # если api.telegram.org блокирован
   GEMINI_SA_KEY=<путь к JSON сервис-аккаунта Google>  # для голосовых
   MIRROR_CHAT_ID=<chat_id владельца>      # иначе возьмётся из access.json
   ```
3. Hooks: скопировать `hooks/*` в `~/.claude/hooks/` и зарегистрировать:
   ```json
   "hooks": {
     "PreToolUse":  [{"hooks": [{"type": "command", "command": "python \"~/.claude/hooks/stop_gate.py\"",       "timeout": 10}]}],
     "PostToolUse": [{"hooks": [{"type": "command", "command": "python \"~/.claude/hooks/telegram_mirror.py\"", "timeout": 60, "async": true}]}],
     "Stop":        [{"hooks": [{"type": "command", "command": "python \"~/.claude/hooks/telegram_mirror.py\"", "timeout": 60, "async": true}]}]
   }
   ```
   (пути указывать абсолютные под свою машину)
4. Зависимости: `pip install aiogram mcp anyio aiohttp-socks google-auth requests`
5. Тесты: `python hooks/test_telegram_mirror.py` (82, сеть не нужна).

## Заметки по безопасности

- Секреты живут ТОЛЬКО в `~/.claude/channels/ozon-bridge/` (`.env`,
  `gemini_sa.json`) — в репо их нет и быть не должно.
- Приватные команды (`/stop`, `/sess`, `/reload`) отвечают только
  allowlisted-владельцу; pairing-механика для новых отправителей.
- Зеркало fail-safe: любой сбой → exit 0, сессия никогда не блокируется;
  HTML-reject → plain-text fallback; kill-switch: файл `mirror.off` в папке
  канала.
