**English** | [Русский](README.ru.md)

# Session hub

Reference for the hub: commands, settings, groups and internals. For installation, autostart, security and troubleshooting
see the [main page](../README.md).

## Commands

| Command | What it does |
|---|---|
| `/sessions` | Topics layout: connect sessions that already run |
| `/digest` | Topics layout: the sessions that wait for your answer, with a link to every question. See [Digest](#digest) |
| `/chats`, `/new [text]` | One-chat layout: choose a session, start a new one |
| `/info` | Card of the session, or a summary of all sessions |
| `/model`, `/effort`, `/mode` | Settings of this session. Outside topics, or right after `/new` in one chat: settings for new sessions |
| `/window 250k` | Context size at which Claude Code compacts the talk: from `100k` to `1m`, or `auto`. For this session only |
| `/sound` | Sound of notifications for this session or for all: `all`, `need` (only questions, permission requests and warnings) or `off` |
| `/view` | What comes between the answers: `all`, `brief` or `answers`. In a topic for this session, in the general chat for all. See [How it behaves](#how-it-behaves) |
| `/questions` | Questions of the sessions: `once` (buttons one time, under the question itself), `repeat` (with a reminder too) or `list` (only in the list). In a topic for this session, in the general chat for all. See [Digest](#digest) |
| `/bypass`, `/bypass off` | Full access without questions, and back to `HUB_PERMISSION_MODE` |
| `/rename name` | Rename the session. In the topics layout you can also rename the topic |
| `/fork [text]` | New session with the same memory |
| `/diff`, `/diff git` | Changes made by the session, or changes in the Git working tree |
| `/rewind` (or `/undo`) | Return the conversation, the files or both to the moment before a message |
| `/btw question` | Side question. The session does not stop and does not remember it |
| `/usage` (or `/cost`) | Plan limits. Warnings at 80% and 95% come by themselves, as does a warning when a disk has less than 5 GB left |
| `/icon` | Topics layout: your own icon of the topic. ⚡ (working) and ❓ (waiting for you) appear automatically |
| `/groups` | Groups and their settings |
| `/stop` | Stop the current turn, like Esc, and cancel what the session has not begun |
| `/unlink` | Disconnect the session from the chat. The session goes on |
| `/help` | Short help |

Other slash commands, such as `/compact`, `/context`, `/goal`, `/loop` or `/recap`, go to the session, and their output comes
back to the chat. The hub closes windows that work only in the terminal, such as `/config`, and tells you about it.

A message that begins with `!`, such as `! python check.py`, runs as a command of the shell, as if you had typed it into the session. The hub
types it once. If that does not work, it says so and never repeats it by itself: a command that changes something must not run twice.

## How it behaves

- **New sessions.** In the topics layout, a background session started on the computer gets a topic by itself.
- **Questions** come as buttons. You can choose several options or reply with your own text.
- **Permission requests** offer: allow once, deny, full access until cancelled. The buttons act only on the request that is
  shown and disappear when it is closed.
- **Progress.** The status line shows tools, subagents and workflow phases. Thinking summaries (💭) arrive without sound.
- **What comes between the answers** is your choice, `/view`:
  - `all` (at first): every thought, every step and every letter between sessions is a message of its own, without sound.
  - `brief`: while the session works, its thought stands in the status line. Before the answer comes one folded message with all steps ("Steps: 5"), without
    sound. What the session writes to other sessions stands there too; a letter that it gets comes as a message, between the steps before it and those after it.
  - `answers`: nothing comes, neither thoughts, steps and letters nor what was typed on the computer, and the status line shows only the tools and the time.

  Answers, questions, permission requests, warnings and errors, files and the output of your own commands come in every view, and so do the words that the
  session says right before a question. A change in the middle of work loses nothing and repeats nothing: after `brief` → `all` the collected steps
  come before the next message, after a change to `answers` they are dropped. "As for all sessions" takes the setting of one session back.
- **Stop** cancels everything that you have sent before it and the session has not begun: texts, files, answers from buttons. The bot shows what
  already waited inside the session, also what was typed there on the computer, with a button to pass it on after all.
- **Messages between sessions** are shown in both topics with a link to the other one.
- **Replies and quotes** are passed to the session as context. A forwarded text is marked as someone else's and is never
  treated as a command. An album, or a long text split by Telegram, arrives as one message.
- **Files** up to 20 MB (the limit of Telegram for bots) are saved on the computer, and the session gets the path.
- **Edits** of a message that was already passed to the session are not passed on. The bot tells you so.
- **`/diff`** uses the session transcript, so changes made through Bash are visible only in `/diff git`. That view covers the
  whole repository, including up to 100 new files that Git does not track yet and does not ignore.
- **`/rewind`** shows first which files will change. Claude Code restores every file that it tracks, also if Bash or you
  changed it later. Rewinds are undone one at a time, starting with the latest, up to 10 for a session.

## Topics and one chat

`HUB_LAYOUT=topics` (default) gives every session a topic. With `HUB_LAYOUT=single` all sessions share one chat: `/chats`
selects a session, `/new [text]` starts one, and a reply to a message of the bot goes to the session that the message came
from. Sessions that are not selected send only their final answers, with the name of the session.

## Settings

`python hub/setup.py` writes the main settings to `~/.claude/channels/session-hub/.env`. When run again, it keeps what it does
not ask about. Stop the hub first: close its window or run `schtasks /End /TN "Claude session hub"` (on a Mac `launchctl bootout gui/$(id -u)/claude-session-hub`). Two programs cannot read the
messages of one bot. You can also edit the file by hand and restart the hub.

```
TELEGRAM_BOT_TOKEN=<token of the bot>
OWNER_ID=<your numeric Telegram id>
HUB_LANG=en
HUB_LAYOUT=topics
HUB_CWD=C:/projects/my-app
```

A value may be in quotes. A comment after a value starts with ` # `, with spaces around the sign.

**Keys of `.env`**

| Key | Default | Meaning |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | required | Token of a bot that nothing else polls |
| `OWNER_ID` | required | Numeric Telegram id of the owner |
| `HUB_LANG` | `en` | Language of the bot: `en` or `ru` |
| `HUB_LAYOUT` | `topics` | `topics` or `single` |
| `HUB_CWD` | home folder | Folder for new sessions. Set it: Claude Code does not start background sessions in the home folder |
| `HUB_PERMISSION_MODE` | `auto` | Mode of new sessions and of `/bypass off`: `auto`, `acceptEdits`, `plan`, `manual` or `bypassPermissions` |
| `TELEGRAM_PROXY` | none | Proxy for Telegram: `http://host:port` or `socks5h://host:port` |
| `ADMIN_IDS` | none | Numeric ids of more group administrators, separated by commas. Anything but numbers makes the whole list invalid |
| `HUB_HIDE_PREFIX` | none | Sessions whose names start with this text are not listed and get no topics |
| `HUB_ANSWERS_MODEL` | `haiku` | Model that suggests answers to the questions of the sessions, see [Digest](#digest); `off` turns it off |
| `HUB_STT` | see [Voice messages](#voice-messages) | Speech recognition function: `<file.py>:<function>` |

**Environment variables**

| Variable | Meaning |
|---|---|
| `SESSION_HUB_DIR` | Another folder instead of `~/.claude/channels/session-hub`. For autostart, set it permanently with `setx`; on a Mac `autostart.py install` remembers it |
| `CLAUDE_CONFIG_DIR` | Folder of Claude Code instead of `~/.claude`. The hub reads transcripts there. Its own folder does not move |
| `ANTHROPIC_*`, `CLAUDE_CODE_OAUTH_TOKEN`, `CLAUDE_CODE_USE_*`, `CLAUDE_CODE_SKIP_*AUTH`, `CLAUDE_CODE_CLIENT_*`, `CLAUDE_CODE_CERT_STORE`, `CLAUDE_CODE_API_KEY_HELPER*` | Sign-in and provider, passed to Claude Code. **If `ANTHROPIC_API_KEY` is set, sessions may be billed to that key** |
| `CLAUDE_CODE_GIT_BASH_PATH`, `CLAUDE_CODE_MAX_*`, `CLAUDE_CODE_DISABLE_*`, `CLAUDE_CODE_ENABLE_*`, `CLAUDE_CODE_PROXY_*`, `CLAUDE_CODE_SUBAGENT_MODEL*` | Also passed to Claude Code |

The hub removes other variables that start with `CLAUDE`, because they may belong to the session that started it. All variables
with other names are passed on.

### Several bots

One process serves several bots. The main bot uses `session-hub/.env`, the others use `session-hub/bots/<name>/.env`. Create
those files by hand. Each needs its own token and all its own settings, including `OWNER_ID`, `HUB_LANG` and `HUB_LAYOUT`.
All bots work with the same sessions, so the owner of any of them can run commands on this computer. A bot with wrong
settings is skipped, and the main bot reports it.

### Voice messages

Speech recognition is not included. Connect a function that takes the bytes of an OGG/Opus file and returns the text:

```
HUB_STT=C:/tools/stt.py:transcribe
```

The hub runs this function in its own process. Without the setting it uses the function `stt_transcribe` from
`~/.claude/channels/agents/_runtime/tools.py`, if that file exists. If recognition fails, the bot tells you.

## Groups

The bot answers in a group if the owner or an administrator from `ADMIN_IDS` added it. If someone else added it, the bot stays
silent and asks the owner. Members can only write messages, their commands are ignored.

- The owner changes the settings with `/groups` in the private chat: model, effort, access, project, when to answer, chats, on
  and off.
- In the group, administrators can use `/on`, `/off`, `/new`, `/stop`, `/model`, `/effort`, `/when mention|all` and `/settings`.
- An anonymous administrator is an ordinary member for the bot, because Telegram does not say who it is.
- Questions go to the session one at a time. The answer goes to the topic and to the person who asked.
- The session gets only text from a group. It is told that a photo or file was attached, but does not see it.
- A member who is not an administrator can send 20 messages per hour.
- A group session cannot be connected to a private chat in any bot of the hub.

Before the first use, run `claude` once in `~/.claude/channels/session-hub/groups` and confirm that you trust the folder.

What limits a group session:

- It always runs with `--restricted --safe-mode --strict-mcp-config` and an explicit list of tools: web search only, or web
  search and reading one folder. It cannot run commands or change files.
- Read access opens **every** file of the project folder to the members. The home folder, its parents, `~/.claude` and the
  folder of the hub cannot be opened.
- Claude Code adds the e-mail of the account to the context by itself. The hub removes from the answers this e-mail, the name of the
  Windows user and the paths of the home folder, the hub and the open project. A short or common user name (`max`, `admin`) is
  hidden only inside paths. This filter is not a guarantee: it misses other paths and unusual encodings.

## Digest

Many sessions ask you something, and the questions drown in their topics. Three things help:

- **The question stands alone and is highlighted.** If a long answer ends with a question, the hub sends this part as a message of its own. The
  questions in it have a coloured background, like a selected quote.
- **Suggested answers.** A small model reads this one message and writes up to three answers that fit exactly this question, for example "Yes,
  install it tonight" and "Not before Monday". The message waits some seconds for them and comes with its buttons. A button sends the text that
  stands on it, after 10 seconds: a second tap within this time cancels it. Under them:
  "✍️ My own answer" opens the input field, "🕓 Later" (tomorrow, in 3 or 7 days), "🗑 Remove". Or just write in the topic: that closes the
  question too. If an answer from a button has not left yet, it goes together with your words, before them; a command from a button does not run then.
- **`/digest` is one list of all sessions that wait for you**, in a topic of its own. Every line says what the matter is and quotes the session,
  and the question in the quote is a link to its topic. What only you can do yourself, like paying a bill, stands below
  the questions. The list
  keeps itself up to date in its place; `/digest` or "⬇️ Send the list again" brings it to the end of its topic. Topics of waiting sessions also
  get the icon ❓, even while a command or a workflow of the session still runs in the background.

Where the questions stand is your choice, `/questions`:

- `once` (at first): the buttons stand under the question in the message of the session, and the question does not come again.
- `repeat`: a question that has moved up comes once more at the end of its topic, short and with its buttons, at most every half an hour.
- `list`: the topics have no buttons. The questions stand in the list, and you answer there by number. Permission requests and the button "▶️ Run" stay in
  the topics.

A change works for the next questions: those that have come already keep their buttons.

You can answer from the list as well, in one message: `1. yes; 2. I pay it myself; 5-7. later`, or every answer on a line of its own. Leave out
the numbers that you do not want to answer now. The hub shows what goes where and sends it after you press the button. If your message has more
than one reading, it asks. No agent reads this topic, only the hub: it understands numbers and buttons. In the topic of the session your answer
then stands as a reply that quotes the question.

When you answer the newest question of a session, its older ones leave the list: a session repeats what it still needs. They stand below as "Taken off
without an answer", with buttons that put them back. What you have postponed and what only you can do yourself stays in the list, and a reply to one
question answers only that one. If the session has not taken your answer, or you take it back, the question stays in the list, with its buttons.

Sleeping sessions wake up one after another, more of them at a time while there is free memory. If a session waits for a permission, your answer waits too: a text would refuse the request.
An answer that could not leave for two hours is not sent by itself any more, the hub asks you first.

If a session asks you to run a line such as `! python install.py yes`, the question gets the button "▶️ Run". The command comes word for word from the
message, where you can read all of it, and runs in the session after 10 seconds, once. Read it first: it has all your rights. If the session waits for a
permission at that moment or the hub was stopped, the command is not run later, the hub tells you. There is no button for commands that ask for a
password, and none for a command that is masked in the message.

What you write in the common list ("All") of a phone has no topic. To answer a question from there, press "✍️ My own answer"; a short "yes" without
that does not start a new session, the hub asks who it is for.

Which sessions wait is decided by Claude Code itself: the same state that `claude agents` shows. The small model reads only the last message of a
session that waits, without tools and without your settings, and writes the reminder and the answers: about 3,000 tokens of Haiku for a question,
which count towards your limits. `HUB_ANSWERS_MODEL=off` turns it off, the other buttons stay. A session that ends with "Shall I …? I recommend yes" is listed too. If a question
stands before the last sentence, or the session went on at once, the small model says whether it asks you; without this model the list does not see such
questions. It never sees sessions without a topic and sessions of groups.

Any session can show you the list. `python hub/send.py --install-skill` teaches them: tell a session "send me the digest". `python
hub/send.py --digest --print` prints it with the links.

How the links work: Telegram opens a message of a private chat by its number in **your** account, and the Bot API tells only the number in the
account of the bot. A new topic shows a number of your account, so the hub makes a topic right before such a message and deletes it at once. If
a message was sent without that, the hub adds a short one that replies to it: the link leads there, and a tap on its quote marks the words in
the message itself.

## Files from sessions

A session can send you a finished file: "send me the report in Telegram". Teach all sessions the command once:

```
python hub/send.py --install-skill
```

This writes the skills `telegram-file` and `telegram-digest` into the skills folder of Claude Code. Run it again after moving the hub. The file arrives in
the topic of the session, or in the general chat with the name of the session if it has no topic. The limit of Telegram is 50 MB.
Folders, empty files, and names that look like secrets (`.env`, keys, password databases) are refused. This stops mistakes, not a
hostile program. Sessions of groups cannot send files. You can also run the command yourself: `python hub/send.py file.pdf`.

## How it works

- State of the sessions: `claude agents --json --all`. Texts: the transcripts `~/.claude/projects/*/<id>.jsonl`.
- The hub types a message into the live session through `claude attach` in a pseudo terminal (ConPTY on Windows, a pty on macOS), so timers and
  background tasks go on. Stop is Esc. A closed session is started again with `--resume`.
- Claude Code fixes the model, effort and permission mode when a session starts. To change them, the hub waits
  until the session is idle, stops it, writes the new start options into its job file and starts the same session again: the
  id, memory and working folder stay. The job file is internal to Claude Code. If it cannot be used, and always in groups, the
  hub continues the conversation in a copy, moves the topic to it and removes the old session from the list. If the start of
  the copy is not confirmed, the hub tells you and does not send the message again, because it may already be running.
  `/effort ultracode` is switched on in the live session and works together with any effort; `/effort ultracode-off` ends it.
- Claude Code holds ultracode only in the process, so a session would lose it in its sleep. The hub writes it into the start flags of the sleeping
  session, also if you have switched it on in the terminal, and does the same with the effort of a session that has none of its own. `/fork` and a rewind of the conversation always make a new session.
- Outgoing messages stay in `state.json` until Telegram accepts them. If it is unknown whether a message arrived, the hub
  repeats it at most twice. After other server errors it makes up to 6 attempts in about 5 minutes. Then the bot tells you that
  the message may be missing.
- If a session does not accept a message, the message waits in a queue. After 8 attempts in about 15 minutes the bot asks
  whether to try again or remove it. A message that was being handled when the hub restarted is not repeated: the owner gets a
  warning.

Files in `~/.claude/channels/session-hub/`:

| File | Contents |
|---|---|
| `.env` | Settings and the token |
| `state.json`, `state.json.bak` | Connected sessions, messages on their way, questions of the digest with your answers; and the previous version. A damaged file is set aside as `state.json.bad-<time>` |
| `app`, `app.before`, `state.json.release` | After `release.py`: the code that runs, the one before, and the state as it was at that moment |
| `hub.log`, `hub.log.1` | Log, up to 2 MB, and its previous part |
| `inbox/` | Received files, kept for 30 days |
| `send/` | Requests of `send.py`, deleted after the answer |
| `rewind/` | Copies of files made before a rewind, kept for 30 days or while an undo needs them |
| `groups/` | Empty working folders of group sessions |
| `bots/<name>/` | The same for an extra bot. Received files of all bots are in the main `inbox/` |
