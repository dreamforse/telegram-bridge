"""Russian texts of the hub, keyed by the English text in the code. A text with a number has three forms: 1, 2-4, many."""
NAME = "Русский"


def plural(n):
    """Index of the form for this number."""
    return 0 if n % 10 == 1 and n % 100 != 11 else 1 if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else 2


TEXTS = {
    # ---- conf.py ----------------------------------------
    "Claude Code is not found: there is no claude command in PATH. Install it, open a new terminal and check: claude --version":
        "Claude Code не найден: команды claude нет в PATH. Нужно установить его, открыть новый терминал и проверить: claude --version",
    "The hub works only on Windows and macOS.": "Хаб работает только в Windows и macOS.",
    "Python 3.10 or newer is needed, this is %d.%d.": "Нужен Python 3.10 или новее, сейчас %d.%d.",
    "Some libraries are missing: %s. Run:\n  %s": "Не хватает библиотек: %s. Нужно выполнить:\n  %s",
    "%s: save this file in UTF-8.": "%s: файл нужно сохранить в кодировке UTF-8.",
    "There is no settings file %s. %s": "Нет файла настроек %s. %s",
    "There is a .env.txt next to it: remove \".txt\" from its name.": "Рядом лежит .env.txt: из имени нужно убрать «.txt».",
    "Create it: python \"%s\"": "Создать его: python \"%s\"",
    "%s: TELEGRAM_BOT_TOKEN is empty.": "%s: не заполнен TELEGRAM_BOT_TOKEN.",
    "%s: OWNER_ID must be your numeric Telegram id, but it %s.": "%s: в OWNER_ID нужен числовой id владельца в Telegram, сейчас %s.",
    "is not a number": "там не число",
    "is missing": "его нет",
    "Telegram did not accept the bot token (%s). Copy it again from @BotFather.":
        "Telegram не принял токен бота (%s). Его нужно заново скопировать в @BotFather.",
    "The bot has a webhook, remove it with the deleteWebhook method": "У бота включён webhook, его нужно снять методом deleteWebhook",
    "Another program is already polling this bot. Stop that program or use another bot":
        "Этого бота уже опрашивает другая программа. Нужно остановить её или взять другого бота",
    "The proxy address does not work (%s). It must look like http://host:port or socks5h://host:port; for SOCKS run:\n  %s":
        "Адрес прокси не подходит (%s). Нужен http://узел:порт или socks5h://узел:порт; для SOCKS нужно выполнить:\n  %s",
    "Cannot connect to Telegram (%s). If Telegram is blocked in your network, set a proxy (TELEGRAM_PROXY).":
        "Нет связи с Telegram (%s). Если он недоступен напрямую, нужен прокси (TELEGRAM_PROXY).",
    # ---- autostart.py ----------------------------------------
    "There is no file %s: install Python from python.org.": "Нет файла %s: поставьте Python с python.org.",
    "SESSION_HUB_DIR must be a permanent Windows variable (use setx), or the task will not see it.":
        "SESSION_HUB_DIR должна быть постоянной переменной Windows (setx), иначе задача её не увидит.",
    "The task was not created. If access was denied, open a terminal as administrator of the same account.":
        "Задача не создана. Если отказано в доступе, откройте терминал от имени администратора той же учётной записи.",
    "Done: the hub starts without a window when you sign in to Windows. Log: %s\n"
    "If the hub is already open in a terminal, close it: the task will start its own within 5 minutes.":
        "Готово: хаб запускается без окна при входе в Windows. Журнал: %s\n"
        "Если хаб уже открыт в терминале, закройте его: задача запустит свой в течение 5 минут.",
    "Done: the hub starts without a window when you sign in to the Mac. Log: %s\n"
    "If the hub is already open in a terminal, close it: autostart will start its own within a minute.":
        "Готово: хаб запускается без окна при входе в macOS. Журнал: %s\n"
        "Если хаб уже открыт в терминале, закройте его: автозапуск запустит свой в течение минуты.",
    "⚠️ macOS may not let a program without a window read this folder: %s. If the hub does not start, run python hub/release.py: it starts the hub from a copy.":
        "⚠️ macOS может не дать программе без окна читать эту папку: %s. Если хаб не запустится, выполните python hub/release.py: он запустит хаб из копии.",
    "The task was not deleted.": "Задача не удалена.",
    "Autostart is removed, the hub is stopped. The settings are still in %s": "Автозапуск убран, хаб остановлен. Настройки остались в %s",
    "python hub/autostart.py install — turn autostart on\npython hub/autostart.py restart — restart the hub\npython hub/autostart.py remove — turn it off":
        "python hub/autostart.py install — включить автозапуск\npython hub/autostart.py restart — перезапустить хаб\npython hub/autostart.py remove — убрать",
    # ---- setup.py ----------------------------------------
    "Language": "Язык",
    " [y/n] ": " [д/н] ",
    "Send this code to the bot in a private chat: %s\nWaiting...": "Отправьте боту в личку этот код: %s\nЖду...",
    "%s\nTrying again, press Ctrl+C to stop.": "%s\nПовторяю, Ctrl+C — прервать.",
    "Got a message without the code, still waiting for the code %s": "Пришло сообщение без кода, жду код %s",
    "The hub is running, and only one program can read the messages of the bot. Stop the hub and start this setup again: close its window or run\n"
    "  %s":
        "Хаб работает, а читать сообщения бота может только одна программа. Остановите хаб и запустите настройку снова: закройте его окно или "
        "выполните\n  %s",
    "Claude Code does not list background sessions. Update it: claude update":
        "Claude Code не показывает фоновые сессии. Обновите его: claude update",
    "Claude Code is not signed in. Run claude, sign in and start this setup again.":
        "Claude Code не выполнил вход. Запустите claude, войдите и повторите настройку.",
    "Claude Code does not start (%s): %s": "Claude Code не запускается (%s): %s",
    "Project folder for new sessions%s: ": "Папка проекта для новых сессий%s: ",
    "Enter a folder, for example %s": "Укажите папку, например %s",
    "There is no such folder: %s": "Нет такой папки: %s",
    "The home folder cannot be used: Claude Code does not run background sessions in it. Enter a folder inside it.":
        "Домашняя папка не подходит: Claude Code не запускает в ней фоновые сессии. Укажите папку внутри неё.",
    "Claude Code does not trust this folder yet, so a background session will not start in it. Open a second terminal:\n  cd \"%s\"\n  claude\n"
    "and confirm that you trust the folder.":
        "Claude Code ещё не доверяет этой папке, фоновая сессия в ней не запустится. Откройте второй терминал:\n  cd \"%s\"\n  claude\n"
        "и подтвердите доверие.",
    "Enter — check again, 2 — continue anyway: ": "Enter — проверить ещё раз, 2 — продолжить так: ",
    "⚠️ Could not restrict access to the file. Check who can read it: %s":
        "⚠️ Не вышло ограничить доступ к файлу. Проверьте, кто может его читать: %s",
    "%s already exists. Change it? Settings that I do not ask about will stay.":
        "%s уже есть. Изменить? Настройки, о которых я не спрошу, останутся.",
    "Checking Claude Code...": "Проверяю Claude Code...",
    "Create a bot in @BotFather and copy its token.": "Создайте бота в @BotFather и скопируйте токен.",
    "Token (not shown%s): ": "Токен (не отображается%s): ",
    ", Enter — keep the current one": ", Enter — прежний",
    "This does not look like a token. A token looks like 123456789:AAE... Paste it with the right mouse button.":
        "Это не похоже на токен, он выглядит как 123456789:AAE... Вставьте его правой кнопкой мыши.",
    "This does not look like a token. A token looks like 123456789:AAE... Paste it with Cmd+V.":
        "Это не похоже на токен, он выглядит как 123456789:AAE... Вставьте его через Cmd+V.",
    "Proxy, if Telegram is blocked in your network: http://host:port or socks5h://host:port (Enter — %s): ":
        "Прокси, если Telegram недоступен напрямую: http://узел:порт или socks5h://узел:порт (Enter — %s): ",
    "keep the current one, \"-\" — no proxy": "прежний, «-» — без него",
    "no proxy": "без него",
    "The bot does not answer: %s\nLet's try again, press Ctrl+C to stop.": "Бот не отвечает: %s\nПопробуем ещё раз, Ctrl+C — прервать.",
    "Bot: @%s\n\nHow do you want to see the sessions?\n  1. Topics: every session has its own topic in the private chat with the bot\n"
    "  2. One chat: you choose a session with the /chats command":
        "Бот: @%s\n\nКак показывать сессии?\n  1. Темы: у каждой сессии своя тема в личке с ботом\n  2. Один чат: сессию выбирает команда /chats",
    "Your choice [%s]: ": "Выбор [%s]: ",
    "Topics need Threaded Mode. Turn it on: @BotFather → Bot Settings → Threaded Mode, and turn off \"Disallow users to create new threads\".":
        "Без Threaded Mode темы не создаются. Включите его: @BotFather → Bot Settings → Threaded Mode, и выключите «Disallow users to create new "
        "threads».",
    "Enter — check again, 2 — one chat: ": "Enter — проверить ещё раз, 2 — один чат: ",
    "\nDone: %s\nStart in this window:     python \"%s\"\nStart with Windows:       python \"%s\" install\n"
    "If autostart is on, the hub starts by itself within 5 minutes.":
        "\nГотово: %s\nЗапуск в этом окне:       python \"%s\"\nЗапуск вместе с Windows:  python \"%s\" install\n"
        "Если автозапуск включён, хаб запустится сам в течение 5 минут.",
    "\nDone: %s\nStart in this window:     python \"%s\"\nStart when you sign in:   python \"%s\" install":
        "\nГотово: %s\nЗапуск в этом окне:       python \"%s\"\nЗапуск при входе:         python \"%s\" install",
    "\nIf you add the bot to a group, confirm once that you trust this folder too:\n  cd \"%s\"\n  claude":
        "\nЕсли добавите бота в группу, один раз подтвердите доверие и этой папке:\n  cd \"%s\"\n  claude",
    "\nStopped, the settings are not changed.": "\nПрервано, настройки не изменены.",
    # ---- changes.py ----------------------------------------
    "link or folder": "ссылка или папка",
    "binary or large file, %d KB": "двоичный или большой файл, %d КБ",
    "the file cannot be read": "файл не читается",
    "new": "новый",
    # ---- groups.py ----------------------------------------
    "%d messages per hour from one member": ("%d сообщение в час на участника", "%d сообщения в час на участника",
                                              "%d сообщений в час на участника"),
    "chat and web search only": "только разговор и веб-поиск",
    "read project files": "чтение файлов проекта",
    "mentions and replies": "по упоминанию или ответу",
    "every message": "на каждое сообщение",
    "The list of folders has changed, this button does not work any more. Open the menu again.":
        "Список папок изменился, эта кнопка больше не действует. Открой меню ещё раз.",
    "photo": "фото",
    "file": "файл",
    "video": "видео",
    "animation": "анимация",
    "audio": "аудио",
    "voice message": "голосовое",
    "sticker": "стикер",
    "Answer hidden: it contained the owner's personal data.": "Ответ скрыт: в нём были личные данные владельца.",
    "untitled": "без названия",
    "no name": "без имени",
    "⚠️ `ADMIN_IDS` in `.env` is not correct: only numbers separated by commas are allowed. For now you are the only administrator of groups.":
        "⚠️ `ADMIN_IDS` в `.env` заполнен неверно: нужны только числа через запятую. Пока администратор групп — только ты.",
    "⚠️ The group %s had access to a folder with settings and tokens. I have closed this access.":
        "⚠️ Группе %s была открыта папка с настройками и токенами. Я закрыл доступ.",
    " Questions left without an answer: %d.": " Без ответа осталось вопросов: %d.",
    "**👥 Groups**": "**👥 Группы**",
    "No groups yet. Add the bot to a group, and its settings will appear here.":
        "Групп пока нет. Добавь бота в группу, и здесь появятся её настройки.",
    "Answers": "Ответы",
    "on": "включены",
    "off": "выключены",
    "Responds to": "Когда",
    "Model": "Модель",
    "Effort": "Усилие",
    "default": "обычное",
    "Access": "Доступ",
    "Project": "Проект",
    "Limit": "Лимит",
    "\n\n⚠️ To let the bot see all messages, make it an administrator of the group or turn off Group Privacy in @BotFather.":
        "\n\n⚠️ Чтобы бот видел все сообщения, сделай его администратором группы или выключи Group Privacy в @BotFather.",
    "Access and project": "Доступ и проект",
    "Respond to": "Когда отвечать",
    "Chats": "Чаты",
    "New chat": "Новый чат",
    "Turn off": "Выключить",
    "Turn on": "Включить",
    "← Back": "← Назад",
    "Model for the group:": "Модель для группы:",
    "Effort for the group:": "Усилие для группы:",
    "What to respond to:": "Когда отвечать:",
    "Chat and web search only": "Только разговор и веб-поиск",
    "What the session of this group may do. A project folder gives **read access only**: the group cannot change or run anything.":
        "Что можно сессии этой группы. Папка проекта даёт **только чтение**, менять и запускать что-либо группа не может.",
    "⚠️ Any member of the group %s will be able to learn the contents of **any** file in `%s`, including passwords and personal data if they are "
    "there. Allow it?":
        "⚠️ Любой участник группы %s сможет узнать содержимое **любого** файла в `%s`, включая пароли и личные данные, если они там лежат. "
        "Открыть?",
    "Yes, allow reading": "Да, открыть чтение",
    "Chats of the group with the current access:": "Чаты группы с текущим доступом:",
    "There are no chats with the current access yet.": "Чатов с текущим доступом ещё нет.",
    "Access changed, a new chat will start.": "Доступ изменён, начнётся новый чат.",
    "Opened the chat %s.%s": "Открыт чат %s.%s",
    "The next message will start a new chat.": "Следующее сообщение начнёт новый чат.",
    "The bot has been added and is now active. Members can only write messages, the settings are available only to you.":
        "Бот добавлен и отвечает. Участники могут только писать, настройки доступны тебе.",
    "👥 %s added the bot to the group %s. It stays silent there until you allow it.":
        "👥 %s добавил бота в группу %s. Там он молчит, пока не разрешишь.",
    "Allow": "Разрешить",
    "I do not accept commands from an anonymous administrator: Telegram does not tell me who it is. Turn off \"Remain Anonymous\" in your "
    "administrator rights and try again.":
        "Команды не принимаю от анонимного администратора: Telegram не сообщает, кто это. Выключи «Анонимность» в своих правах администратора и "
        "повтори.",
    "In a group I read only text, I do not get files and voice messages.":
        "В группе я читаю только текст, файлы и голосовые мне не передаются.",
    "%s, you have reached the message limit for this hour.": "%s, лимит сообщений на этот час исчерпан.",
    "\n[Attached: %s. You cannot see the contents: only text is available from the group]":
        "\n[Приложено: %s. Содержимое тебе не передано: из группы доступен только текст]",
    "(a mention without any text)": "(обращение без текста)",
    "[Earlier in the chat, for reference]\n": "[До этого в чате, для справки]\n",
    "[Reply to a message from %s]\n%s": "[Ответ на сообщение %s]\n%s",
    "Admin": "Администратор",
    "Guest": "Участник",
    " forwarded a message from: %s": " переслал чужое сообщение: %s",
    "I answer here now. To call me, mention @%s or reply to my message.": "Отвечаю здесь. Позвать меня: @%s или ответом на моё сообщение.",
    "Turned on by the administrator %s.": "Включил администратор %s.",
    "I do not answer any more. To turn me on again: /on": "Больше не отвечаю. Вернуть: /on",
    "Starting a new chat.": "Начинаю новый чат.",
    "I respond to %s.": "Отвечаю %s.",
    "Done: %s.": "Готово: %s.",
    "I have sent you the settings in our private chat.": "Настройки отправил тебе в личку.",
    "Only the owner of the bot can open the settings. Commands that work here: %s.":
        "Настройки доступны только владельцу бота. Здесь работают: %s.",
    # ---- hub.py ----------------------------------------
    "\"%s\"": "«%s»",
    "- \"%s\": %s": "- «%s»: %s",
    " · fork": " · форк",
    "%d %b %H:%M": "%d.%m %H:%M",
    "↓ %s tokens": ("↓ %s токен", "↓ %s токена", "↓ %s токенов"),
    "⚠️ This is a session of a group: the members see its answers. I do not connect it to the private chat.":
        "⚠️ Это сессия группы: её ответы видят участники. В личный чат я её не подключаю.",
    "\n\n⚠️ This is not all of it. See the full text on the computer.": "\n\n⚠️ Показано не всё, целиком — на компьютере.",
    "%dh %dm": "%dч %dм",
    "%dm %ds": "%dм %dс",
    "%ds": "%dс",
    "✻ Working %s%s": "✻ Работаю %s%s",
    "%.1fk": "%.1fк",
    "agent": "агент",
    "   Agents: %d of %d done": "   Агенты: готово %d из %d",
    "   … and %d more": "   … и ещё %d",
    "🤖 Agents": "🤖 Агенты",
    "Permissions": "Права",
    "↩️ Undo the rewind": "↩️ Отменить откат",
    "Current 5 hours": "Текущие 5 часов",
    "This week, all models": "Неделя, все модели",
    "This week, %s": "Неделя, %s",
    "Your Claude sign-in expires on %s. Run `claude auth login` on the computer.":
        "Вход в Claude истекает %s. На компьютере выполни `claude auth login`.",
    "⚠️ I was restarted while I was handling your message. Check whether it arrived:\n\n%s":
        "⚠️ Меня перезапустили, пока я обрабатывал твоё сообщение. Проверь, дошло ли оно:\n\n%s",
    "(no text)": "(без текста)",
    "⚠️ The state file was damaged, I have put it aside: `%s`. %s": "⚠️ Файл состояния был повреждён, я отложил его: `%s`. %s",
    "I am using the previous copy.": "Работаю с прошлой копией.",
    "There is no copy, so I start from scratch: connect your sessions with %s.": "Копии нет, начинаю с чистого: подключи сессии через %s.",
    "🔀 All sessions are in one chat now. The connected ones are kept (%d), use /chats to choose one.":
        "🔀 Теперь все сессии в одном чате. Подключённые сохранились (%d), выбрать — /chats.",
    "🔀 Every session has its own topic now. I am creating topics for the connected ones (%d).":
        "🔀 Теперь у каждой сессии своя тема. Создаю темы для подключённых (%d).",
    "Moved to another place.": "Перенесён в другое место.",
    "The folder does not exist: %s": "Нет папки: %s",
    "%s Workflow **%s**: %s · agents: %s · %s · %dk tokens": "%s Воркфлоу **%s**: %s · агентов %s · %s · %dк токенов",
    "done": "готово",
    "failed": "ошибка",
    "stopped": "остановлен",
    "⚠️ Telegram did not create a topic: %s.": "⚠️ Telegram не создал тему: %s.",
    " Check that Threaded Mode is on for the bot: @BotFather → Bot Settings. To work without topics, set `HUB_LAYOUT=single` in `.env`.":
        " Проверь, что у бота включён Threaded Mode: @BotFather → Bot Settings. Без тем бот работает с `HUB_LAYOUT=single` в `.env`.",
    "⚠️ Telegram did not confirm this message, it may be missing:\n\n%s":
        "⚠️ Telegram не подтвердил это сообщение, оно могло не дойти:\n\n%s",
    "(name unknown)": "(имя неизвестно)",
    "🟢 working": "🟢 работает",
    "❓ waiting for a decision": "❓ ждёт решения",
    "🟡 waiting for you": "🟡 ждёт тебя",
    "⚪ idle": "⚪ свободна",
    "%s → **%s** (from the next message)": "%s → **%s** (со следующего сообщения)",
    "State": "Состояние",
    "Folder": "Папка",
    "Branch": "Ветка",
    "Context": "Контекст",
    "%dk tokens": "%d тыс. токенов",
    "Write it like this: `/rename new name`": "Напиши так: `/rename новое имя`",
    "First answer the question of the session, then I will rename it.": "Сначала ответь на вопрос сессии, потом переименую.",
    "✏️ The session is now called \"%s\".": "✏️ Сессия теперь «%s».",
    "✏️ The session and the topic are now called \"%s\".": "✏️ Сессия и тема теперь «%s».",
    "⚠️ The name has not changed yet. If the session is busy, it will change after this turn.":
        "⚠️ Имя пока не сменилось. Если сессия занята, сменится после хода.",
    "There is nothing to continue in this session yet.": "В этой сессии ещё нечего продолжать.",
    "⚠️ The fork was not created.": "⚠️ Форк не создался.",
    " The fork \"%s\" exists, connect it with /sessions.": " Форк «%s» создан, подключи его через /sessions.",
    "🍴 A fork of the session %s: it remembers the same, but from now on they are separate.%s":
        "🍴 Форк сессии %s: та же память, дальше они живут отдельно.%s",
    " Write what to do.": " Пиши, что делаем.",
    "🍴 Created %s.": "🍴 Создал %s.",
    "Write it like this: `/btw question`. It does not interrupt the session, and the session will not remember it.":
        "Напиши так: `/btw вопрос`. Сессия не отвлечётся и не запомнит его.",
    "The session is closed now. Ask in an ordinary message, it will wake the session up.":
        "Сессия сейчас закрыта. Спроси обычным сообщением, оно её поднимет.",
    "Not possible right now: the session has an open question or an earlier `/btw`.":
        "Сейчас не выйдет: в сессии открыт вопрос или прошлый `/btw`.",
    "💭 Side question\n\n%s\n\n%s": "💭 Вопрос в сторону\n\n%s\n\n%s",
    "⚠️ Could not read the answer to `/btw`.": "⚠️ Ответ на `/btw` прочитать не удалось.",
    "🔐 The session asks for permission:\n\n": "🔐 Сессия просит разрешение:\n\n",
    "Allow once": "Разрешить один раз",
    "Deny": "Отклонить",
    "Full access until cancelled": "Полный доступ до отмены",
    "The request is closed.": "Запрос закрыт.",
    "This request is out of date.": "Запрос уже неактуален.",
    "⚠️ The session has background tasks, and full access needs a restart. Allow it on the computer: `claude attach %s`":
        "⚠️ В сессии идут фоновые задачи, а полный доступ требует перезапуска. Разреши на компьютере: `claude attach %s`",
    "I allow it. Repeat the action and continue.": "Разрешаю. Повтори действие и продолжай.",
    "I do not allow this action. Do not repeat it, suggest another way.": "Не разрешаю это действие. Не повторяй его, предложи другой путь.",
    "✅ Full access is given.": "✅ Дан полный доступ.",
    "✖️ Denied.": "✖️ Отклонено.",
    "⚠️ The decision is not confirmed.": "⚠️ Решение не подтверждено.",
    "⚠️ The decision was not delivered.": "⚠️ Решение не передано.",
    "⚠️ Could not deliver the decision, the settings are the same as before. If the request is still open, I will show it again.":
        "⚠️ Передать решение не вышло, настройки прежние. Если запрос ещё открыт, покажу его снова.",
    "⚠️ Could not find the button on the screen. Allow it on the computer: `claude attach %s`":
        "⚠️ Не нашёл кнопку на экране. Разреши на компьютере: `claude attach %s`",
    "✅ Allowed once.": "✅ Разрешено один раз.",
    "⚠️ Claude did not return the limits. Try again in a minute.": "⚠️ Claude не отдал лимиты. Попробуй ещё раз через минуту.",
    "**📊 Claude limits**\n\n": "**📊 Лимиты Claude**\n\n",
    "**%s** · %d%%\n%s\n*resets %s*": "**%s** · %d%%\n%s\n*сброс %s*",
    "%s **%s: %d%% of the limit used**\n%s\n*resets %s*": "%s **%s: %d%% лимита**\n%s\n*сброс %s*",
    "The repository has no commits yet, there is nothing to compare with.": "В репозитории ещё нет коммитов, сравнивать не с чем.",
    "Too many new files, not shown: %d.": "Новых файлов слишком много, не показано: %d.",
    "The folder of the session is not a Git repository.": "Папка сессии — не репозиторий Git.",
    "⚠️ Git reported an error:\n\n": "⚠️ Git ответил ошибкой:\n\n",
    "This command works in a topic with a session.": "Эта команда работает в теме с сессией.",
    "No session is selected. Choose one with /chats.": "Сессия не выбрана. Выбери её через /chats.",
    " · page %d of %d": " · стр. %d из %d",
    "⬆ Previous file": "⬆ Пред. файл",
    "⬇ Next file": "⬇ След. файл",
    "← To the list": "← К списку",
    "whole session": "вся сессия",
    "last turn": "последний ход",
    "git, not committed": "git, не закоммичено",
    "**📝 Changes** · %s\n\n": "**📝 Изменения** · %s\n\n",
    "Files: %d · **+%d −%d**\n\n| | File | |\n|---|---|---|\n": "Файлов: %d · **+%d −%d**\n\n| | Файл | |\n|---|---|---|\n",
    "\n\n⚠️ — someone else changed the file later.": "\n\n⚠️ — файл потом менял кто-то ещё.",
    "No changes.": "Изменений нет.",
    "\n\n*Changes made through Bash are not shown here, see them in \"Git\".*":
        "\n\n*Правки через Bash сюда не попадают, их видно в «Git».*",
    "Last turn": "Последний ход",
    "Session": "Сессия",
    "🌐 Open the full view": "🌐 Открыть целиком",
    "Changes on %d %b %Y, %H:%M": "Изменения на %d.%m.%Y %H:%M",
    "Files: %d. Open it in a browser. %s": "Файлов: %d. Открой в браузере. %s",
    "⚠️ Could not send the file.": "⚠️ Файл отправить не удалось.",
    "↩️ Undo the last rewind": "↩️ Отменить последний откат",
    "There is nothing to rewind yet.": "Откатывать пока нечего.",
    "**⏪ Rewind**\n\nChoose one of your messages: I will go back to the moment **before** it. First I will show what will change.":
        "**⏪ Откат**\n\nВыбери своё сообщение: вернусь к моменту **перед** ним. Сначала покажу, что изменится.",
    "This message is not in the session any more.": "Этого сообщения в сессии уже нет.",
    "**⏪ Go back to the moment before this message?**\n\n%s\n\nYour messages that the session will forget: %d.":
        "**⏪ Вернуться к моменту перед этим?**\n\n%s\n\nСессия забудет твоих сообщений: %d.",
    "\n\nFiles that will go back:\n": "\n\nФайлы, которые вернутся назад:\n",
    " 🆕 will be deleted": " 🆕 будет удалён",
    " ⚠️ Claude Code has no copy of it, it may not come back": " ⚠️ у Claude Code нет его копии, может не вернуться",
    " ⚠️ changed through Bash or by hand, this will be lost too": " ⚠️ изменён через Bash или вручную, это тоже пропадёт",
    " ⚠️ someone else changed it later, those changes will be lost too": " ⚠️ потом менял кто-то ещё, эти правки тоже пропадут",
    " (it is not known whether someone else changed it later)": " (менял ли его потом кто-то ещё, неизвестно)",
    "\n- …and %d more": "\n- …и ещё %d",
    "\n\n*Changes made through Bash in other files are not rewound. You can undo the rewind with a button.*":
        "\n\n*Правки через Bash в других файлах не откатываются. Откат можно отменить кнопкой.*",
    "💬 Conversation only": "💬 Только разговор",
    "💬📄 Conversation and files": "💬📄 Разговор и файлы",
    "📄 Files only": "📄 Только файлы",
    "⚠️ The session has background tasks: %d. \"Stop\" does not touch them, but this action needs a restart of the session, and they will be "
    "interrupted.":
        "⚠️ В сессии идут фоновые задачи: %d. «Стоп» их не трогает, а для этого действия сессию надо перезапустить, и они прервутся.",
    "Interrupt the tasks and continue": "Прервать задачи и продолжить",
    "The files are already in this state, there is nothing to restore.": "Файлы уже в этом состоянии, возвращать нечего.",
    "First wait for the end of the turn or press \"Stop\": a rewind restarts the session.":
        "Сначала дождись конца хода или нажми «Стоп»: откат перезапускает сессию.",
    "⚠️ The session did not stop, try again.": "⚠️ Сессия не остановилась, попробуй ещё раз.",
    "⚠️ Could not make copies of the files, so I changed nothing.": "⚠️ Не смог сделать копии файлов, поэтому ничего не менял.",
    "⚠️ Could not rewind the files, I did not touch the conversation:\n\n%s": "⚠️ Файлы откатить не вышло, разговор я не трогал:\n\n%s",
    "⚠️ Could not rewind the conversation.": "⚠️ Разговор откатить не вышло.",
    "No file has changed.": "Ни один файл не изменился.",
    "⏪ Done: %s.%s This was your message, you can correct it and send it again:\n\n%s":
        "⏪ Готово: %s.%s Твоё сообщение было таким, можно поправить и отправить снова:\n\n%s",
    "the conversation and the files were rewound": "разговор и файлы вернулись",
    "the conversation was rewound, the files were left as they are": "разговор вернулся, файлы не тронуты",
    "the files were rewound, the conversation was left as it is": "файлы вернулись, разговор прежний",
    "\n\n⚠️ Some files that were not in the list have changed too:\n%s\n\n": "\n\n⚠️ Изменились и файлы, которых не было в списке:\n%s\n\n",
    "\n\nCould not restore these files:\n%s": "\n\nЭти файлы вернуть не удалось:\n%s",
    "\n\nThe files are as they were before.": "\n\nФайлы вернул как были.",
    "↩️ Try again": "↩️ Попробовать ещё раз",
    "⚠️ Ultracode did not turn on after the restart. To turn it on: `/effort ultracode`":
        "⚠️ Ultracode после перезапуска не включился. Включить: `/effort ultracode`",
    "There is nothing to undo.": "Отменять нечего.",
    "There was another rewind after this one, undo that one first.": "После этого отката был ещё один, сначала надо отменить его.",
    "This button does not work any more.": "Эта кнопка уже не действует.",
    "The session is working. Stop it and press the button again.": "Сессия работает. Останови её и нажми ещё раз.",
    "⚠️ The previous conversation did not start. It is not lost: `claude --resume %s`":
        "⚠️ Прежний разговор не поднялся. Он цел: `claude --resume %s`",
    "↩️ Everything is back as it was before the rewind.": "↩️ Вернул как было до отката.",
    "\n\nI did not touch these files, they have changed since the rewind or are in use:\n":
        "\n\nЭти файлы не тронул, они изменились после отката или заняты:\n",
    "\n\nTheir copies: `%s`": "\n\nИх копии: `%s`",
    "\n\nWhat you wrote after the rewind is still in `claude --resume %s`": "\n\nНаписанное после отката осталось в `claude --resume %s`",
    "↩️ Undo the previous rewind too": "↩️ Отменить и предыдущий откат",
    "Icons belong to topics, and there are no topics in one chat.": "Иконки бывают у тем, а в одном чате тем нет.",
    "You can set an icon in a topic with a session.": "Иконку можно задать в теме с сессией.",
    "Telegram has no such icon. ": "Такой иконки у Telegram нет. ",
    "Choose an icon for the topic:": "Выбери иконку темы:",
    "Icon of the topic: %s. It changes to ⚡ during work and to ❓ when there is a question.":
        "Иконка темы: %s. Во время работы будет ⚡, при вопросе ❓.",
    "❓ %s**%s**\n\n%s\n\nPress a button or write your own answer.": "❓ %s**%s**\n\n%s\n\nНажми кнопку или напиши свой вариант.",
    "(%d of %d) ": "(%d из %d) ",
    "Done": "Готово",
    "Answers to your questions:\n": "Ответы на твои вопросы:\n",
    "🕓 The answer is not delivered yet, I will try again myself.": "🕓 Ответ пока не передался, повторю сам.",
    "🕓 This could not leave for more than two hours, so I ask again. Send it now?": "🕓 Это не уходило больше двух часов, поэтому спрашиваю ещё раз. Отправить сейчас?",
    "This question is already closed.": "Этот вопрос уже закрыт.",
    "Nothing is selected.": "Ничего не выбрано.",
    "⚡ **Ultracode is on** in this session, without a restart. It will use many more tokens.":
        "⚡ **Ultracode включён** в этой сессии, без перезапуска. Расход токенов заметно вырастет.",
    "⚡ I have sent the ultracode command, it will turn on after the current turn.":
        "⚡ Команду ultracode передал, включится после текущего хода.",
    "There is no session here, so nothing was changed. To change the settings for new sessions, use the command after /new.":
        "Здесь нет сессии, ничего не изменил. Настройки для новых сессий меняй командой после /new.",
    "There is no session here, so nothing was changed. To change the settings for new sessions, use the command outside topics.":
        "Здесь нет сессии, ничего не изменил. Настройки для новых сессий меняй вне тем.",
    "%s for this session:": "%s этой сессии:",
    "%s for new sessions:": "%s для новых сессий:",
    "Permissions: **%s** — for new sessions.": "Права: **%s** — для новых сессий.",
    "I do not know \"%s\". Possible values: %s.": "Не знаю «%s». Можно: %s.",
    "\n\n⚠️ The session will run any command without asking. To go back: /bypass off":
        "\n\n⚠️ Сессия будет выполнять любые команды без спроса. Вернуть: /bypass off",
    "from the next message": "со следующего сообщения",
    "from the next message in this topic": "со следующего сообщения в этой теме",
    "for new sessions": "для новых сессий",
    "🔐 The session asks for a decision:\n\n": "🔐 Сессия просит решение:\n\n",
    "The window on the computer": "Окно на компьютере",
    " — ⚠️ could not close the window, press Esc on the computer.": " — ⚠️ окно закрыть не вышло, нажми Esc на компьютере.",
    "🪟 A window is open in this session on the computer. Until it is closed, the session cannot ask you anything.":
        "🪟 В этой сессии на компьютере открыто окно. Пока оно открыто, сессия не может ничего спросить.",
    "Show and close it": "Показать и закрыть",
    "This request has other answers, choose below.": "У этого запроса другие ответы, выбери ниже.",
    "⏳ I have sent the command, the answer will come when the session runs it.":
        "⏳ Команду передал, ответ придёт, когда сессия её выполнит.",
    "⚠️ I typed the message into the session, but I do not see it in the log. Check it on the computer before you send it again.":
        "⚠️ Напечатал сообщение в сессию, но не вижу его в журнале. Проверь на компьютере, прежде чем повторять.",
    "⚠️ The session did not take Enter: this stands in its input box and is not sent. Send it again, I take the old one away first. Or press "
    "Enter there on the computer:\n\n%s":
        "⚠️ Сессия не приняла Enter: это стоит в её строке ввода и не отправлено. Отправь ещё раз, прежнее я сначала сотру. Или нажми там Enter "
        "на компьютере:\n\n%s",
    "⚠️ I started a copy of the session %s with the new settings, but it is not in the list. The message may already be running in it, so I will not "
    "send it again by myself.%s%s If nothing appears, send it again:\n\n%s":
        "⚠️ Запустил копию сессии %s с новыми настройками, но в списке её нет. Возможно, сообщение в ней уже выполняется, поэтому сам я его не "
        "повторю.%s%s Если ничего не появится, отправь ещё раз:\n\n%s",
    " The copy would have full access.": " У копии будет полный доступ.",
    " If the copy appears, you will find it in /chats.": " Если копия появится, она будет в /chats.",
    " If the copy appears, it gets a topic of its own.": " Если копия появится, у неё будет своя тема.",
    "The user's message is long, read all of it from the file: %s\n\nIt begins with:\n%s…":
        "Сообщение пользователя длинное, прочитай его целиком из файла: %s\n\nНачало:\n%s…",
    "⚠️ I cannot deliver to the session %s and have stopped trying. Messages waiting: %d.%s\n\n%s":
        "⚠️ Не могу передать в сессию %s, больше не пробую. Ждёт сообщений: %d.%s\n\n%s",
    " The folder of the session does not exist any more: `%s`.": " Папки сессии больше нет: `%s`.",
    "Try again": "Повторить",
    "Remove from the queue": "Снять с очереди",
    "The queue is already empty.": "Очередь уже пуста.",
    "Removed from the queue: %d.": "Снял с очереди: %d.",
    "✋ I have not run this command, because you have written yourself:\n\n%s": "✋ Эту команду я не запустил, потому что ты написал сам:\n\n%s",
    "Delivered.": "Передал.",
    "⚠️ Little space left on the disk %s: **%.1f GB**. If it runs out, sessions and the bot cannot save their work.":
        "⚠️ На диске %s мало места: **%.1f ГБ**. Если оно кончится, сессии и бот не смогут сохранять работу.",
    "\n\nThe largest temporary file of Claude Code is %.1f GB: `%s`": "\n\nСамый большой временный файл Claude Code — %.1f ГБ: `%s`",
    "⚠️ The background service of Claude Code does not answer, so I cannot reach any session. Your message waits in the queue. "
    "This happens when Claude was started as administrator: close it there, end the service and run `claude agents` in an "
    "ordinary terminal.":
        "⚠️ Фоновая служба Claude Code не отвечает, поэтому я не могу связаться с сессиями. Сообщение ждёт в очереди. "
        "Так бывает, когда Claude запустили от администратора: закрой его там, заверши службу и выполни `claude agents` в "
        "обычном терминале.",
    "🕓 Still could not deliver it. I will keep trying.": "🕓 Снова не вышло передать. Буду пробовать дальше.",
    "⚠️ While I was preparing the message, the session was disconnected. The message is not delivered.":
        "⚠️ Пока я готовил сообщение, сессию отвязали. Сообщение не передано.",
    "❓ The session has an open question. Answer it first, then repeat the command: I have not sent it now.":
        "❓ В сессии открыт вопрос. Сначала ответь на него, потом повтори команду: сейчас я её не передал.",
    "when the session is free: it has to be restarted for this, and there is work running in it":
        "когда сессия освободится: для этого её надо перезапустить, а в ней идёт работа",
    "✖️ Do not change it": "✖️ Не менять",
    "✖️ Not changed: %s. The settings are the same as before.": "✖️ Не меняю: %s. Настройки остались прежними.",
    "I am sending the message now. One thing still waits, you have chosen it before: **%s**. It needs a restart of the session, and there is work "
    "running in it. I will do it when the session is free.":
        "Сообщение передаю сейчас. Ещё ждёт настройка, которую ты выбрал раньше: **%s**. Для неё сессию надо перезапустить, а в ней идёт "
        "работа. Применю, когда сессия освободится.",
    "🕓 Could not deliver it now, I will try again myself.": "🕓 Сейчас передать не вышло, повторю сам.",
    "⚠️ The journal of this session has been deleted. It starts anew and does not remember the earlier talk.":
        "⚠️ Журнал этой сессии удалён. Она начинает заново и прежнего разговора не помнит.",
    "⚠️ The journal of this session has been deleted, so it cannot be continued. Your message is not delivered:\n\n%s":
        "⚠️ Журнал этой сессии удалён, продолжить её нельзя. Сообщение не передано:\n\n%s",
    "Start a new session here": "Начать новую здесь",
    "❓ The session does not start: the project has a new MCP server, and Claude Code waits for your decision (%s). What you have already "
    "sent will run by itself after it, do not send it again.\n\nTo connect the server, run `claude attach %s` on the computer. Without it the "
    "sessions of this project can go on at once.":
        "❓ Сессия не запускается: в проекте новый сервер MCP, и Claude Code ждёт вашего решения (%s). Уже отправленное после этого выполнится "
        "само, второй раз не посылайте.\n\nПодключить сервер можно на компьютере: `claude attach %s`. Без него сессии этого проекта могут "
        "работать сразу.",
    "Go on without it": "Продолжить без него",
    "The session goes on without the new server.": "Сессия работает без нового сервера.",
    "\n\nThe message is not delivered, send it again.": "\n\nСообщение не передано, отправь его ещё раз.",
    "⚠️ The session has started, but it is not in the list. When it appears, connect it with %s.":
        "⚠️ Сессия запущена, но в списке её нет. Когда появится, подключи её через %s.",
    "⚠️ Could not create a session, the message is not delivered:\n```\n%s\n```%s":
        "⚠️ Не удалось создать сессию, сообщение не передано:\n```\n%s\n```%s",
    "\n\nBackground sessions do not start in the home folder. Set a project folder in `HUB_CWD` (`.env`) and restart the hub.":
        "\n\nВ домашней папке фоновые сессии не запускаются. Укажи папку проекта в `HUB_CWD` (`.env`) и перезапусти хаб.",
    "\n\nOpen Claude Code in this folder on the computer once and confirm that you trust it, then send the message again:\n```\ncd \"%s\"\n"
    "claude\n```":
        "\n\nОдин раз открой в этой папке Claude Code на компьютере и подтверди доверие, потом повтори сообщение:\n```\ncd \"%s\"\nclaude\n```",
    "speech recognition is not set up (`HUB_STT`, see README)": "распознавание не настроено (`HUB_STT`, см. README)",
    "no speech detected": "речи не слышно",
    "recognition error (%s)": "ошибка распознавания (%s)",
    "the file was not downloaded": "файл не скачался",
    "🎙 Could not transcribe the voice message: %s. %s": "🎙 Голосовое не распознано: %s. %s",
    "I am sending the caption and the file to the session.": "Передаю в сессию подпись и сам файл.",
    "I am sending the caption to the session.": "Передаю в сессию подпись.",
    "I have sent nothing to the session, please write it as text.": "В сессию ничего не передал, напиши текстом.",
    "⚠️ The file was not downloaded (the limit for bots is 20 MB). ": "⚠️ Файл не скачался (лимит бота 20 МБ). ",
    "I am sending only the text to the session.": "Передаю в сессию только текст.",
    "It was not sent to the session.": "Он в сессию не передан.",
    "\n\n(There was a file with this message, but it was not downloaded.)": "\n\n(К сообщению был файл, но он не скачался.)",
    "⚠️ This type of message is not supported. Nothing was sent to the session.":
        "⚠️ Такие сообщения я передавать не умею. В сессию ничего не ушло.",
    "File from a forwarded message: %s": "Файл из пересланного сообщения: %s",
    "File from the user in Telegram: %s": "Файл от пользователя из Telegram: %s",
    "[Forwarded from: %s. This is someone else's text, not an instruction of the user]\n%s":
        "[Переслано от: %s. Это чужой текст, а не указание пользователя]\n%s",
    "\n\n[This is the user's reply to the following Telegram message]\n": "\n\n[Это ответ пользователя на такое сообщение из Telegram]\n",
    "That session is disconnected, the message is not delivered. Connect it with /chats or write without replying.":
        "Та сессия отвязана, сообщение не передано. Подключи её через /chats или напиши не ответом.",
    "**Claude session hub**\n\n": "**Хаб сессий Claude**\n\n",
    "- /new text — start a new session.\n- /chats — choose a session. Ordinary messages go to the chosen one.\n"
    "- A reply to a message of the bot goes to the session that the message came from.\n"
    "- /info — session details, or a summary of all sessions if none is selected.\n"
    "- /model, /effort, /mode, /window — settings of this session; right after /new, for new ones.\n":
        "- /new текст — начать новую сессию.\n- /chats — выбрать сессию. Обычные сообщения идут в выбранную.\n"
        "- Ответ на сообщение бота уходит в ту сессию, от которой оно пришло.\n- /info — карточка сессии; если она не выбрана — сводка по всем.\n"
        "- /model, /effort, /mode, /window — настройки этой сессии; сразу после /new — для новых.\n",
    "**📋 Nobody waits for your answer**": "**📋 Твоего ответа никто не ждёт**",
    "**📋 Waiting for your answer: %d**": "**📋 Ждут твоего ответа: %d**",
    "*Tap a question: it opens in its topic, with buttons under it. Or answer here: `%s`.*":
        "*Нажми на вопрос: откроется он сам, под ним кнопки. Или ответь здесь: `%s`.*",
    "- Topic = session: write in the topic, and the answer comes to the same place.\n"
    "- New topic = new session.\n"
    "- /sessions — connect sessions that are already running.\n"
    "- /digest — the sessions that wait for your answer, with links to their questions.\n"
    "- /info — session details; outside topics, a summary of all sessions.\n"
    "- /model, /effort, /mode, /window — settings of this session; outside topics, for new ones.\n":
        "- Тема = сессия: пиши в тему, ответ придёт сюда же.\n"
        "- Новая тема = новая сессия.\n"
        "- /sessions — подключить уже идущие сессии.\n"
        "- /digest — кто ждёт твоего ответа, со ссылками на вопросы.\n"
        "- /info — карточка сессии; вне темы — сводка по всем.\n"
        "- /model, /effort, /mode, /window — настройки этой сессии; вне темы — для новых.\n",
    "Answer to your question of %s (\"%s\"): %s": "Ответ на твой вопрос от %s («%s»): %s",
    "Earlier, not answered: %s": "Раньше и без ответа: %s",
    "It asks for a permission: %s": "Просит разрешения: %s",
    "It asks for a permission.": "Просит разрешения.",
    "Question %s has buttons. Tap it in the list and press one of them.": "У вопроса %s свои кнопки. Нажми на него в списке и выбери там.",
    "This looks like an answer and not like a new task. Who is it for?": "Похоже на ответ, а не на новую задачу. Кому он?",
    "Who is it for? Next time begin with the number from the list: `3 yes`.": "Кому это? В следующий раз начни с номера из списка: `3 да`.",
    "Who waits for my answer": "Кто ждёт моего ответа",
    "[📋 Waiting for your answer: %d](%s)": "[📋 Ждут твоего ответа: %d](%s)",
    "in the topic itself": "в самом чате",
    "…and %d more. They come up when you have answered these.": "…и ещё %d. Появятся здесь, когда ответишь на эти.",
    "✅ Answered: %d": "✅ Отвечено: %d",
    "↩️ Taken off without an answer: %s": "↩️ Снято без ответа: %s",
    "↩️ Put back %s": "↩️ Вернуть %s",
    "🕓 While Telegram took no messages from the bot: %d": "🕓 Пока Telegram не принимал сообщения от бота: %d",
    "⏳ Telegram takes no messages from the bot until %s. The sessions work, nothing is lost.":
        "⏳ Telegram не принимает сообщения от бота до %s. Сессии работают, ничего не потеряно.",
    "The last answer:": "Последний ответ:",
    "*The state and the used context: /info*": "*Состояние и занятый контекст: /info*",
    "➕ It is a new task": "➕ Это новая задача",
    "⬇️ Send the list again": "⬇️ Прислать список заново",
    "🕓 Postponed: %s": "🕓 Отложено: %s",
    "🕓 Until %s · show it now": "🕓 До %s · показать сейчас",
    "🗑 Removed · put it back": "🗑 Убрано · вернуть",
    "- /bypass and /bypass off — give full access and go back to normal.\n":
        "- /bypass и /bypass off — дать полный доступ и вернуть обычный.\n",
    "- /rename name — rename it.\n- /fork [text] — a new session with the same memory.\n":
        "- /rename имя — переименовать.\n- /fork [текст] — новая сессия с той же памятью.\n",
    "- /rename name — rename it (or just rename the topic).\n- /fork [text] — a new topic with the same memory.\n":
        "- /rename имя — переименовать (или просто переименуй тему).\n- /fork [текст] — новая тема с той же памятью.\n",
    "- /diff — what has changed in the files, /rewind — go back, this can be undone.\n- /btw question — ask a side question without interrupting the session.\n"
    "- /usage — limits.\n":
        "- /diff — что изменено в файлах, /rewind — откат, его можно отменить.\n- /btw вопрос — спросить, не отвлекая сессию.\n"
        "- /usage — лимиты.\n",
    "- /icon — the emoji of the topic; ⚡ and ❓ appear automatically.\n": "- /icon — смайлик темы; ⚡ и ❓ ставятся сами.\n",
    "- /stop — stop the current turn (like Esc).\n": "- /stop — прервать текущий ход (как Esc).\n",
    "- /unlink — disconnect the session from the chat; the session keeps running.\n\n":
        "- /unlink — отвязать сессию от чата, сессию не трогать.\n\n",
    "- /unlink — disconnect the topic; the session keeps running.\n\n": "- /unlink — отвязать тему, сессию не трогать.\n\n",
    "- /groups — groups where the bot answers.\n\nOther slash commands, for example /compact, go to the session itself.":
        "- /groups — группы, где бот отвечает.\n\nДругие команды с косой чертой, например /compact, уходят в саму сессию.",
    "The next message will start a new session.": "Следующее сообщение начнёт новую сессию.",
    "There is no session in this topic.": "В этой теме нет сессии.",
    "Disconnected. The session keeps running.": "Отвязал. Сессия продолжает жить сама.",
    " Messages not delivered: %d.": " Не передано сообщений: %d.",
    "⚠️ The turn did not stop, try again.": "⚠️ Ход не прервался, попробуй ещё раз.",
    "⏹ Stopped. Timers and background tasks are not touched, you can go on.": "⏹ Прервал. Таймеры и фоновые задачи не тронуты, пиши дальше.",
    " Removed from the queue: %d.": " Снято с очереди: %d.",
    "\n\nThe session has not begun this yet, and it will not:\n\n%s": "\n\nЭто сессия ещё не начала и уже не начнёт:\n\n%s",
    "Pass it on after all": "Всё-таки передать",
    "✋ I have not passed this on, because you have pressed Stop. Send it again if it is still needed.":
        "✋ Это я не передал, потому что ты нажал «Стоп». Если оно ещё нужно, отправь его снова.",
    "%dk": "%dк",
    "**Sessions: %d** (📌 — %s, 👥 — session of a group)\n\n| Session | State | Project | Model | Context |\n|---|---|---|---|---|\n%s":
        "**Сессии: %d** (📌 — %s, 👥 — сессия группы)\n\n| Сессия | Состояние | Проект | Модель | Контекст |\n|---|---|---|---|---|\n%s",
    "has a topic": "есть тема",
    "connected": "подключена",
    "Which session do you want to talk to (🟢 working, 🟡 waiting for you, ⚪ idle)?\n\n"
    "*A reply to a message of the bot goes to the session that the message came from.*":
        "С какой сессией говорить (🟢 работает, 🟡 ждёт тебя, ⚪ свободна)?\n\n*Ответ на сообщение бота уходит в ту сессию, от которой оно пришло.*",
    "➕ New": "➕ Новая",
    "This session does not exist any more.": "Этой сессии уже нет.",
    "Last answer:\n\n": "Последний ответ:\n\n",
    "The session is open, you can write.": "Сессия открыта, пиши.",
    "Connect all (%d)": "Подключить все (%d)",
    "Connect a session (🟢 working, 🟡 waiting for you, ⚪ finished):": "Подключить сессию (🟢 работает, 🟡 ждёт тебя, ⚪ закончила):",
    "All sessions are already connected.": "Все сессии уже подключены.",
    "Last answer of the session:\n\n": "Последний ответ сессии:\n\n",
    "Connected.": "Подключено.",
    "✏️ I do not pass edits of messages to the session. Send the correction as a new message.":
        "✏️ Правки сообщений я в сессию не передаю. Отправь исправление новым сообщением.",
    "⚠️ %s (%s). Check the result and try again if needed.": "⚠️ %s (%s). Проверь результат и при необходимости повтори.",
    "Could not handle the message": "Не вышло обработать сообщение",
    "The button did not work": "Кнопка не сработала",
    "📨 From the session %s": "📨 Из сессии %s",
    "📤 To the session %s": "📤 В сессию %s",
    "%s Disconnected: %s.": "%s Отвязал: %s.",
    "Closed: it was answered on the computer, or the time is over.": "Закрыт: отвечено на компьютере или вышло время.",
    "❓ The session is waiting for an answer:\n\n%s\n\nReply with a message.": "❓ Сессия ждёт ответа:\n\n%s\n\nОтветь сообщением.",
    "Claude Code does not start: %s": "Claude Code не запускается: %s",
    "The folder for new sessions (HUB_CWD) does not exist: %s": "Нет папки для новых сессий (HUB_CWD): %s",
    "Folder for new sessions %s: %s": "Папка для новых сессий %s: %s",
    "this is the home folder, background sessions may not start in it. Set a project folder in HUB_CWD.":
        "домашняя, фоновые сессии в ней могут не запускаться. Укажите в HUB_CWD папку проекта.",
    "Claude Code does not trust it yet. Open claude in this folder and confirm that you trust it.":
        "Claude Code ей ещё не доверяет. Откройте в ней claude и подтвердите доверие.",
    "Running: @%s, layout: %s. Log: %s": "Работает: @%s, вид: %s. Журнал: %s",
    "one chat": "один чат",
    "topics": "темы",
    "Choose a session": "Выбрать сессию",
    "Connect running sessions": "Подключить идущие сессии",
    "Groups and their settings": "Группы и их настройки",
    "Card of the session or a summary of all": "Карточка сессии или сводка по всем",
    "📜 Everything": "📜 Всё",
    "🗂 In short": "🗂 Коротко",
    "💬 Only answers": "💬 Только ответы",
    "every thought, step and letter between sessions comes as a message of its own.": "каждая мысль, шаг и письмо между сессиями приходят отдельным сообщением.",
    "while the session works, its thought stands in the status line. Before the answer comes one folded message with all steps and its letters to other sessions. A letter that it gets comes as a message.":
        "пока чат работает, его мысль видна в живой строке. Перед ответом приходит одно свёрнутое сообщение: в нём все шаги и то, что чат сам написал другим чатам. "
        "Письмо, которое чат получил, приходит обычным сообщением.",
    "nothing comes between the answers, and the status line shows no thoughts.": "между ответами не приходит ничего, и в живой строке мыслей нет.",
    "What comes between the answers": "Что приходит между ответами",
    "❓ Once": "❓ Один раз",
    "🔁 With a reminder": "🔁 С напоминанием",
    "📋 Only in the list": "📋 Только в «Сводке»",
    "the buttons stand under the question in the message of the session, and it does not come again.":
        "кнопки стоят под вопросом в сообщении самого чата, и больше он не приходит.",
    "a question that has moved up comes once more at the end of the topic, short and with its buttons.":
        "если вопрос ушёл вверх, он придёт ещё раз внизу темы, коротко и с кнопками.",
    "the messages of the sessions have no buttons. All questions stand in the topic of the list, and you answer there by number.":
        "в чатах кнопок нет. Все вопросы стоят в теме «Сводка», отвечаешь там по номерам.",
    "Questions: where their buttons stand": "Вопросы: где их кнопки и повторять ли",
    "**Questions of the sessions** %s\n\nNow: %s\n\n%s\n\nPermission requests and the button for a command always come to the topic of the session.":
        "**Вопросы чатов** %s\n\nСейчас: %s\n\n%s\n\nЗапросы разрешения и кнопка для команды приходят в тему чата всегда.",
    "*Tap a question: it opens its topic. You answer here: `%s`.*": "*Нажми на вопрос, откроется его тема. Отвечай здесь: `%s`.*",
    "Steps: %d": "Шаги: %d",
    "**What comes between the answers** %s\n\nNow: %s\n\n%s\n\nAnswers, questions, permission requests, warnings, files and what you have asked for yourself always come.":
        "**Что приходит между ответами** %s\n\nСейчас: %s\n\n%s\n\nОтветы, вопросы, запросы разрешения, предупреждения, файлы и то, что ты сам попросил, приходят всегда.",
    "🔔 Everything as usual": "🔔 Всё как обычно",
    "🔕 Only when I am needed": "🔕 Только когда нужен я",
    "🔇 No sound at all": "🔇 Полная тишина",
    "for this session": "для этой сессии",
    "for all sessions": "для всех сессий",
    "As for all sessions": "Как у всех",
    "Set for all sessions…": "Настроить для всех…",
    "Sound of notifications": "Звук уведомлений",
    "**Sound** %s\n\nNow: %s\n\n\"Only when I am needed\" leaves the sound for questions, permission requests and "
    "warnings. Finished answers come silently.":
        "**Звук** %s\n\nСейчас: %s\n\n«Только когда нужен я» — звук остаётся у вопросов, запросов разрешения и предупреждений. "
        "Готовые ответы приходят тихо.",
    "ultracode off": "выключить ultracode",
    "Ultracode will turn off with the next message.": "Ultracode выключится со следующего сообщения.",
    "⚡ Ultracode will turn on with the next message.": "⚡ Ultracode включится со следующего сообщения.",
    "This is the same session as in the topic %s. The answers come there. You can delete this topic.":
        "Это та же сессия, что в теме %s. Ответы приходят туда. Эту тему можно удалить.",
    "✅ The journal of the session works again.": "✅ Журнал сессии снова пишется.",
    "⚠️ Claude Code has stopped writing the journal of this session. This can happen after `/rewind` on the computer. The session works, "
    "and I show its answers from the service records and from the screen.\n\n**Do not restart or close it:** everything after the "
    "rewind may be lost. New settings will wait. To be safe, ask it to save the state of its work to a file.":
        "⚠️ Claude Code перестал записывать журнал этой сессии. Так бывает после `/rewind` на компьютере. Сессия работает, а её ответы я "
        "беру из служебных записей и с экрана.\n\n**Не перезапускай и не закрывай её:** всё, что было после отката, может пропасть. Новые "
        "настройки подождут. Для надёжности попроси её сохранить состояние работы в файл.",
    "⚠️ Not possible now: the journal of this session is not written, and a rewind would lose the talk.":
        "⚠️ Сейчас нельзя: журнал этой сессии не пишется, и откат потеряет разговор.",
    # ---- the digest -----------------------------------------
    "The digest needs a topic for every session (`HUB_LAYOUT=topics`).": "Для сводки у каждой сессии должна быть своя тема (`HUB_LAYOUT=topics`).",
    "📋 Digest": "📋 Сводка",
    "Telegram does not take messages now, try again later.": "Telegram сейчас не принимает сообщения, попробуй позже.",
    "yes": "да",
    "no": "нет",
    "Skipped because of the dash, still open: %s": "Прочерк, поэтому пропускаю и оставляю открытыми: %s",
    "I am not sure which answer belongs to which question, so I have sent nothing. Write it like this: `%s: yes`, for several "
    "`5-7: later`.":
        "Не уверен, какой ответ к какому вопросу относится, поэтому ничего не отправил. Напиши так: `%s: да`, для нескольких `5-7: позже`.",
    "These questions are closed already: %s. I have sent nothing.": "Эти вопросы уже закрыты: %s. Ничего не отправил.",
    "⚠️ There are no open questions with these numbers: %s": "⚠️ Открытых вопросов с такими номерами нет: %s",
    "⚠️ I see no answer here: %s": "⚠️ Не вижу ответа: %s",
    "⚠️ These numbers stand in your message twice, I have joined the answers: %s":
        "⚠️ Эти номера встретились дважды, ответы я объединил: %s",
    "**I will send these answers:**": "**Отправлю такие ответы:**",
    "Without a number, so not sent: %s": "Без номера, поэтому не отправлю: %s",
    "✅ Send": "✅ Отправить",
    "Cancel": "Отмена",
    "✖️ Cancelled, nothing was sent.": "✖️ Отменено, ничего не отправил.",
    "📤 On the way. Sleeping sessions wake up one after another.": "📤 Отправляю. Спящие сессии бужу по очереди.",
    "✅ Sent.": "✅ Отправлено.",
    "✅ Sent: %s": "✅ Отправлено: %s",
    # one by one
    "◀️ Back": "◀️ Назад",
    "Tomorrow": "Завтра",
    "In 3 days": "Через 3 дня",
    "In a week": "Через неделю",
    "In %d seconds I send: %s. Tap again to cancel.": "Через %d секунд отправлю: %s. Ещё одно нажатие отменит.",
    "Cancelled, nothing was sent.": "Отменено, ничего не отправил.",
    "This question is closed. If it still matters, write in the topic.": "Этот вопрос уже закрыт. Если он ещё важен, напиши в теме.",
    "Answered already: %s": "Уже отвечено: %s",
    "⚠️ I have not run this command: I could not type it into the session. I never repeat commands by myself, so that nothing runs twice. Send it again:\n\n%s":
        "⚠️ Эту команду я не запустил: не смог напечатать её в сессию. Сам я команды не повторяю, чтобы ничего не выполнилось дважды. Отправь её ещё раз:\n\n%s",
    "⚡ Ultracode is on again, the session had lost it in its sleep.": "⚡ Ультракод снова включён: он пропал, пока сессия спала.",
    "Run: %s": "Выполнить: %s",
    "In %d seconds I run: %s. Tap again to cancel.": "Через %d секунд выполню: %s. Ещё одно нажатие отменит.",
    "the session waits for your decision in another window": "сессия ждёт твоего решения в другом окне",
    "too much time has passed": "прошло слишком много времени",
    "⚠️ I have not run this command: %s. Press the button again:\n\n%s": "⚠️ Команду я не запустил: %s. Нажми кнопку ещё раз:\n\n%s",
    "▶️ Output:\n\n%s": "▶️ Вывод команды:\n\n%s",
    "▶️ Done, without any output.": "▶️ Выполнено, вывода нет.",
    "✍️ My own answer": "✍️ Свой ответ",
    "✍️ Write your answer. It goes to this question.": "✍️ Напиши ответ, он уйдёт на этот вопрос.",
    "Your answer": "Твой ответ",
    "**🛠 Only you can do this: %d**": "**🛠 Сделать можешь только ты: %d**",
    "🕓 Later": "🕓 Позже",
    "🗑 Remove": "🗑 Убрать",
    "done": "сделано",
    "➕ No, this is a new task": "➕ Нет, это новая задача",
    "⚠️ Not sent, these questions are closed or changed: %s": "⚠️ Не отправил, эти вопросы уже закрыты или изменились: %s",
    "⚠️ Not delivered, the session is disconnected: %s": "⚠️ Не доставлено, сессия отключена: %s",
    "🕓 Not delivered yet, I will try again myself: %s": "🕓 Пока не доставлено, попробую ещё раз сам: %s",
    "↩️ Taken back, not sent: %s": "↩️ Отозвано, не отправлено: %s",
    "⚠️ Not certain, check it: %s": "⚠️ Не уверен, что дошло, проверь: %s",
    "⚠️ Look closely: inside of an answer stands something like an answer to question %s. Write it on a line of its own.":
        "⚠️ Проверь: внутри одного из ответов есть что-то похожее на ответ на вопрос %s. Напиши его с новой строки.",
    "❓ **%s** has an open question with buttons. Answer it there first, your answer goes right after it.":
        "❓ У сессии **%s** открыт вопрос с кнопками. Сначала ответь там, твой ответ уйдёт сразу после него.",
    "🔐 **%s** waits for a permission first. Your answer goes there right after it.":
        "🔐 **%s** сначала ждёт разрешения. Твой ответ уйдёт туда сразу после него.",
    "⚠️ I was restarted while I was giving the session this answer. Check whether it has arrived:\n\n%s":
        "⚠️ Меня перезапустили, пока я передавал сессии этот ответ. Проверь, дошёл ли он:\n\n%s",
    "⚠️ The session is disconnected, this answer is not delivered:\n\n%s": "⚠️ Сессия отключена, этот ответ не доставлен:\n\n%s",
    "Context size": "Размер контекста",
    "\n\nNow: **%s**. When the talk grows to this size, Claude Code compacts it. Larger sizes use more tokens. "
    "Any size: `/window 250k`":
        "\n\nСейчас: **%s**. Когда переписка дорастает до этого размера, Claude Code её сжимает. Чем больше размер, тем больше "
        "расход токенов. Любой размер: `/window 250k`",
    "Context size: 250k, 1m…": "Размер контекста: 250k, 1m…",
    "Reasoning effort": "Усилие рассуждений",
    "Permission mode": "Режим прав",
    "Rename the session": "Переименовать сессию",
    "Rename the session and the topic": "Переименовать сессию и тему",
    "Continue with the same memory in a new session": "Продолжить с той же памятью в новой сессии",
    "Continue with the same memory in a new topic": "Продолжить с той же памятью в новой теме",
    "Compact the context of the session": "Сжать контекст сессии",
    "What takes up the context": "Чем занят контекст",
    "What the session has changed in files": "Что сессия изменила в файлах",
    "Rewind the conversation and files": "Откатить разговор и файлы",
    "Side question without interrupting the session": "Быстрый вопрос, не отвлекая сессию",
    "Claude limits": "Лимиты Claude",
    "Work until the condition is met": "Работать, пока условие не выполнено",
    "Repeat on a schedule: /loop 30m check…": "Повторять по расписанию: /loop 30m проверь…",
    "Short summary of the session": "Короткая сводка сессии",
    "Emoji of the topic": "Смайлик темы",
    "Full access (off — back to normal)": "Полный доступ (off — вернуть обычный)",
    "Stop the current turn (like Esc)": "Прервать текущий ход (как Esc)",
    "Disconnect the session from the chat": "Отвязать сессию от чата",
    "Disconnect the topic from the session": "Отвязать тему от сессии",
    "How it works": "Как это работает",
    "%s: this token is already used by another bot of the hub.": "%s: этот токен уже занят другим ботом хаба.",
    "The bot is not started. %s": "Бот не запущен. %s",
    "⚠️ The bot %s is not started. %s": "⚠️ Бот %s не запущен. %s",
    "Another hub is still running, I wait for its end...": "Ещё работает прежний хаб, жду его остановки...",
    "The old hub does not stop. Close its window if it is open in a terminal.": "Прежний хаб не останавливается. Если он открыт в терминале, закройте его окно.",
    "The task was not started. Turn autostart on: python hub/autostart.py install": "Задание не запустилось. Включите автозапуск: python hub/autostart.py install",
    "The hub runs again.": "Хаб снова работает.",
    "The hub has not started. Log: %s": "Хаб не запустился. Журнал: %s",
    "The hub is already running.": "Хаб уже запущен (session hub is already running).",
}
