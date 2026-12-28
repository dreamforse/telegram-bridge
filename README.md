**English** | [Русский](README.ru.md)

# telegram-bridge

Control the Claude Code sessions on your Windows computer or Mac from Telegram: send prompts, answer questions, approve
actions, review and undo changes.

The bridge is a small Python service (the *hub*) that runs on the computer where Claude Code runs. It works with Claude
Code background sessions. You can continue the same session at the computer at any time. When the hub types your message
into a session, the window of that session on the computer closes. Open it again: an unfinished text that stood there is
still in the input box. If you were typing at that moment in a session opened from `claude agents`, the rest of the phrase
lands in the field for a new session: clear it, do not press Enter.

```mermaid
flowchart LR
    you["You: private chat"] <--> tg["Telegram Bot API"]
    group["Group members"] <--> tg
    tg <--> hub["hub.py on your computer"]
    hub -- "types into the live session" --> s["Claude Code background sessions"]
    s -- "session list and transcripts" --> hub
```

What the private chat looks like, as a schematic:

```
Chat with the bot
├─ General                      /sessions, /digest, /usage, /groups, settings for new sessions
├─ ⚡ Fix the login form        this session is working
│     you   The form loses the password after an error
│     bot   live status with a Stop button, then the answer
├─ ❓ Update dependencies       this session is waiting for you
│     bot   🔐 The session asks for permission: ...
│           [Allow once]  [Deny]  [Full access until cancelled]
└─ a new topic                  starts a new session
```

## Features

- **Sessions.** Start a session from the phone, or connect one that already runs. Rename it, or fork it with its memory.
- **Live status.** Current tool, elapsed time, subagents and workflow progress, with a Stop button.
- **Questions and permissions as buttons.** This includes questions with several choices and answers in your own words.
- **Review.** `/diff` shows changed files page by page or as one HTML file, `/diff git` shows the Git working tree.
- **Undo.** `/rewind` returns the conversation, the files or both to the moment before a message. A rewind can be undone.
- **Settings per session.** Model, reasoning effort and permission mode.
- **Digest.** The question at the end of a long answer comes as a message of its own, with buttons. `/digest` lists all sessions that
  wait for you, with a link to each question. Answer there or in one message: `1 yes, 2 no`.
- **Side questions** with `/btw`, plan limits with `/usage`, and warnings at 80% and 95% of a limit.
- **Files and context.** Photos, documents, albums, replies, quotes and forwarded messages reach the session. Voice messages
  need a speech recognition function of your own.
- **Groups.** Members can ask Claude questions in a group chat with restricted tools.
- **Several bots** in one process, each in **English or Russian**.
- **Outages.** Messages wait on disk until Telegram or the session accepts them.

## Topics or one chat

| | Topics | One chat |
|---|---|---|
| Looks like | Every session has its own topic in the private chat with the bot | All sessions share one chat, `/chats` selects one |
| Suits | Several sessions at the same time | Usually one session, a plain chat |
| New session | Create a topic and write in it | `/new text` |
| Needs | Threaded Mode, turned on in @BotFather | Nothing |
| Setting | `HUB_LAYOUT=topics` (default) | `HUB_LAYOUT=single` |

To change the layout later, edit `HUB_LAYOUT` in `.env` and restart the hub. Connected sessions, groups and undo records
are kept.

## Requirements

- Windows or macOS. The hub types into live sessions through a pseudo terminal. Linux is not supported.
- Python 3.10 or newer from python.org. The Python that comes with macOS is older.
- Claude Code, signed in, in a version that has background sessions. The setup checks this.
- A Telegram bot used only by the hub. Two programs cannot poll one bot.

## Installation

1. In your project folder, run `claude` once and confirm that you trust the folder. Background sessions start only in
   trusted folders, and never in the home folder.
2. Create a bot in [@BotFather](https://t.me/BotFather). For topics, turn on *Threaded Mode* in Bot Settings and turn off
   *Disallow users to create new threads*. If you do not plan to use groups, also turn on *Restrict bot usage*.
3. Run:

```
git clone https://github.com/dreamforse/telegram-bridge
cd telegram-bridge
python -m pip install -r hub/requirements.txt
python hub/setup.py
python hub/hub.py
```

On a Mac, make an environment for the libraries first, outside of `Documents`, `Desktop` and `Downloads`. Activate it in every new terminal in which you
run the commands of this page:

```
python3 -m venv ~/.claude/channels/session-hub/venv
source ~/.claude/channels/session-hub/venv/bin/activate
```

`setup.py` checks Claude Code, asks for the language, token, proxy, layout and project folder, and finds your Telegram id:
you send the bot a code shown on the screen. It writes the settings to `~/.claude/channels/session-hub/.env`. All settings
are listed in [hub/README.md](hub/README.md#settings).

`hub.py` prints the bot name, the layout and the path of the log. Send the bot `/help` to see the commands.

## Autostart

Started as above, the hub stops when you close the window. To run it without a window whenever you are signed in to Windows:

```
python hub/autostart.py install
```

This creates the Task Scheduler task `Claude session hub` and starts it. The task starts the hub at sign-in, and again within
5 minutes if it is not running. The computer must be on, awake and signed in.

| To do this | Run |
|---|---|
| Update | `schtasks /Change /TN "Claude session hub" /DISABLE`, `schtasks /End /TN "Claude session hub"`, `git pull`, `python -m pip install -r hub/requirements.txt`, `schtasks /Change /TN "Claude session hub" /ENABLE`, `schtasks /Run /TN "Claude session hub"` |
| Restart after a change in `.env` | `python hub/autostart.py restart` |
| Pause | `schtasks /Change /TN "Claude session hub" /DISABLE`, then `schtasks /End /TN "Claude session hub"` |
| Resume | `schtasks /Change /TN "Claude session hub" /ENABLE`, then `schtasks /Run /TN "Claude session hub"` |
| Remove | `python hub/autostart.py remove` |

If you move the folder, run `install` again.

### Autostart on a Mac

`python hub/autostart.py install`, `restart` and `remove` work in the same way. `install` creates the agent `claude-session-hub` in `~/Library/LaunchAgents`. It starts
the hub at sign-in, and again within a minute if it has ended. The Mac must be awake: a closed MacBook sleeps, and messages wait until it wakes up.

macOS may not let a program without a window read `Documents`, `Desktop` and `Downloads`. If this repository is there, turn autostart on with `python hub/release.py`: the
hub then runs from a copy next to its settings. If your project is there, macOS may ask for access, or the project has to be moved.

| To do this | Run |
|---|---|
| Update | `git pull`, `python -m pip install -r hub/requirements.txt`, then `python hub/autostart.py restart`, or `python hub/release.py` if you use it |
| Pause | `launchctl bootout gui/$(id -u)/claude-session-hub`. The hub starts again at the next sign-in |
| Resume | `launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/claude-session-hub.plist` |

## Groups

Add the bot to a group yourself, and it starts to answer there. If someone else adds it, it stays silent and asks you first.
Members can only write messages. A group session has web search and, if you allow it, read access to one project folder. It
cannot run commands or change files. You manage groups with `/groups` in the private chat. Read
[the details and limits](hub/README.md#groups) before you open a folder to a group.

## Security model and limits

The hub gives a Telegram chat control over a program that can run commands on your computer.

- **In the private chat only the owner is heard.** Messages are accepted only from the numeric Telegram id in `OWNER_ID`.
  Whoever gets into that Telegram account can run commands on your computer, so use two-step verification there.
- **The bot token is a secret.** With it, someone can read incoming messages and write as the bot. It is stored in `.env`,
  and `setup.py` lets only your user of the computer read that file.
- **Text passes through Telegram** and is not end-to-end encrypted: prompts, answers, diffs and the files you send. The hub masks tokens, keys and
  passwords that it recognizes by pattern. This is not a guarantee.
- **Permissions are those of Claude Code.** New sessions start in `auto` mode unless you change `HUB_PERMISSION_MODE`.
  `/bypass` lets the session run anything without asking.
- **The owner of an extra bot has the same power as you.** All bots of the hub work with the same sessions.
- **Groups are open to their members.** Guests can write to a restricted session and see its answers. `ADMIN_IDS` are
  trusted people: they can turn the bot on in groups and manage it there.
- **Local copies.** `state.json` holds undelivered messages, the questions of the digest and your answers to them, `inbox/` received
  files, `rewind/` copies of files before a rewind. Files in the two folders are deleted after 30 days, except copies that an undo still needs.

Other limits:

- The hub relies on the terminal screen and on local files of Claude Code, which are not a stable interface. An update of
  Claude Code can break it.
- Delivery is not exactly once. If the connection breaks at the wrong moment, a message can arrive up to three times. It can
  be lost if the result stays unknown after three attempts.
- To change the model, effort or permission mode of an existing session, the hub continues it in a copy.
- `/rewind` returns only files that Claude Code tracks. It does not undo other effects of commands.
- Only one hub can run on a computer.

## Troubleshooting

Look first at the log, `~/.claude/channels/session-hub/hub.log`. An extra bot has its own in `bots/<name>/`. You can also
stop the task and run `python hub/hub.py` in a terminal: it prints start-up and connection problems there.

| Symptom | What to do |
|---|---|
| "The hub is already running." | Another copy runs, probably the autostart task. Stop it first |
| "Another program is already polling this bot" (409) | Stop the other program, or create a separate bot |
| "Telegram did not accept the bot token" | Copy the token again from @BotFather and run `python hub/setup.py` |
| "cannot connect to Telegram" | Check the network. If Telegram is blocked, set `TELEGRAM_PROXY` |
| "Claude Code is not found" | Install it, open a new terminal, check `claude --version`, then restart the hub |
| A session is not created, the folder is not trusted | Run `claude` once in that folder and confirm trust. The home folder cannot be used |
| "Telegram did not create a topic" | Turn on Threaded Mode in @BotFather, or set `HUB_LAYOUT=single` |
| The bot is silent in a group | Send `/on` there. To answer every message, it must be a group administrator or have Group Privacy turned off |
| The bot speaks English after an update | Set `HUB_LANG=ru` in the `.env` of every bot and restart |
| A message stays in the queue | Close an open dialog of that session in the terminal. If the bot has stopped trying, press *Try again* in the chat |

## Tests

The tests replace Telegram and Claude Code with stubs, so they do not prove that the hub works with a particular version of
Claude Code. GitHub Actions runs them on Windows and macOS with Python 3.10 and 3.13.

```
python hub/test_hub.py
```

If you change the code on the computer where your own hub runs, put it into use with one command:

```
python hub/release.py
```

It runs all tests, copies the last commit to `app` next to the settings of the hub, restarts the hub from there and watches its log for half a minute.
If the hub does not run well, the release before comes back by itself; `python hub/release.py back` does the same by hand. From then on the hub does not
change while you edit the code or run `git pull`.

## Repository

- [hub/](hub/README.md): the service, with a full description of commands, settings and internals.
- [legacy/](legacy/README.md): an older channel plugin, unsupported and kept for reference.

## License

[MIT](LICENSE)
