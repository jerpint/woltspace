# Commands in chat apps

What you can type to your lodge from Telegram, Slack and WhatsApp. Only the lodge's owner can use them. The Lodge app
has buttons for most of it: see [its shortcuts](lodge-app.md#shortcuts-and-commands).

A message with no command goes to the chat's *active wolt*, in its *active session*. With no session yet, one
starts.

| Command | What it does |
| --- | --- |
| `/wolt` | show the wolts and pick who this chat talks to |
| `/wolt NAME` | talk to that wolt; your next message starts a session |
| `/new` | a fresh session with the active wolt |
| `/new NAME` | a fresh session with another wolt |
| `/new ?` | pick an engine for a fresh session |
| `/new ENGINE`, `/new NAME ENGINE` | the same without the picker; the wolt's usual engine does not change |
| `/sessions` | running sessions, with a link to each |
| `/holds` | sessions kept up by a hold, with a button to release each |
| `/idle` | how long idle sessions stay up, for the whole lodge |
| `/kill SESSION` | stop a session |
| `/apps` | the lodge's apps; open, start or stop one |
| `/help` | this list |

In `/sessions`, 💬 moves this chat to that session, ⏹ stops it, ▶ marks the one you are in and 📌 one that is held.

- **Reply to a wolt's message** and your reply goes to the session that wrote it, even when another one is active.
- **Voice notes** are written down first, so they need [voice set up](voice.md). Pictures and files are passed on.

## What differs by app

- **Slack**: `/apps` is `/wapps`. Inside a thread, type `!` in place of `/`, for example `!wolt`.
- **WhatsApp**: there are no buttons. Choices come as a numbered list, and you answer with the number.
- **The Lodge app**: a chat stays with its session, so `/new` and moving a chat to another session do not apply.

To connect one: [Telegram](../container/skills/setup-telegram/SKILL.md), [Slack](../container/skills/setup-slack/SKILL.md)
or [WhatsApp](../container/skills/setup-whatsapp/SKILL.md).

## The dog

A dog is an optional helper at the door of the lodge. Ask it in plain words, or write `@dog` first when a wolt is active.
It can find, start and stop sessions, say what a wolt remembers, pass a message on, list apps and scheduled jobs, run
a job now, look for an update, open an issue on Woltspace's GitHub and draw a picture.

It uses a model of its own, billed apart from your wolts. How to add one:
[the Telegram skill](../container/skills/setup-telegram/SKILL.md), "Optional: a dog".
