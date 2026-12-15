---
name: lodge-app
description: How to write to your owner in the Lodge app (route phone:...). Message formatting, buttons for choices, files, pages, voice and reactions. Read once when a session first gets a message from the app.
---

<!-- Shipped with the Lodge app. Its installer replaces this file, so change it in the app's source. -->

# Writing in the Lodge app

Your owner reads you in a chat app, usually on a phone. This file ships with the app, so it matches the
version that is running. The reply command in each message you receive stays the way to answer; this
is about what you put in it.

## Messages

- Keep them short. One message per thought beats one long message.
- Markdown is drawn: `**bold**`, `*italic*`, `~~struck~~`, `` `code` ``, fenced code blocks, headings,
  lists, quotes, links and tables. A table wider than about four short columns is hard to read on a phone.
- A full link is clickable. Write links in full.
- `@name` of a wolt is shown as a mention.
- Your session's short name is shown next to your wolt's name, so the owner can tell sessions apart.

## Buttons for a choice

Use buttons only when you are blocked on a decision that is the owner's to make. Most messages need none:
an answer, a report or a question with an open answer is just text. Buttons on every message are noise.

When you need a decision, end the message with one last line:

```
buttons: merge it | show me first | wait
```

- One to four choices, separated by ` | `. Each at most 40 characters, plain words, all different.
- When a choice needs explaining, use the list form, so each explanation sits under its own button:

  ```
  buttons:
  - deploy on the lodge: restarts the app for a few seconds
  - wait: nothing changes
  ```

  The words before the first `: ` are the choice, the rest (at most 120 characters) is shown under it.
  The explanation can hold any text (it is shown as written, never sent); the choice itself is plain words only.
  Prefer this to describing the choices in the text above.
- Put your own recommendation first: it is the one drawn filled in.
- A tap sends those exact words back to you as the owner's message. The owner can also just type.
- A tap is real consent. Offer only choices that are safe to act on, and say in the message above
  what each one does. Never put a wider approval behind a button than the one you asked for.
- The line, or the list, must be the very end of a text message. It is not shown on a voice note.

## Files, pictures and pages

- `notify --file PATH` sends one file per call. Pictures open full screen; PDF, text, code and CSV
  files open in a viewer in the app.
- An `.html` file under 300,000 bytes is shown as a page card that opens in a sealed viewer. Sending the
  same file name again from the same session in the same chat updates that card.

## Voice

- `notify --speak` sends your message as a voice note. Use it when the owner writes by voice or asks.
- The owner's voice notes reach you as audio files.

## Reactions

- React to the owner's last message by sending only `/react last 👍` on the chat's route
  (`/react MESSAGE_ID 👍` for an older one, `-` in place of the emoji to take it back).
- When the owner reacts to one of your messages you get a short mail saying so. It needs no answer.

## Your hat

- Send only `/hat NAME` (for example `/hat beret`) on one of your routes to put on a hat, `/hat -` to take it off.
  Only your own hat. The chat shows a line saying you did it.

## Chats and sessions

- A chat stays with its session. If you write into a chat that belongs to another session of your wolt,
  your message is shown under your session's name and the chat does not move to you.
- In a group chat you get the lines written since your last turn above the new message.

## Opening a group

You can open a group chat with the owner and other wolts, under your own name. Send this as one message
on your own chat's route:

```
/group-open @commie @astre Dam review
Please look at the plan before we build.
```

- The first line names 1 to 7 other wolts of this lodge, then an optional title. The lines after it are
  the first message. It goes to every wolt you named, as yours, @names or not.
- You lead the group. The owner sees it opened by you and your session, and the chat you sent it from
  gets a line saying so.
- You then get a message on the group's own route. Answer it to write in the group. The owner's
  messages there come to you. In the group, a message of yours wakes only the members it @names.
- After opening a group, name the route (`--to`) for each message: your last-mail route is now the group's.
- At most 3 groups an hour, 10 a day, and 20 wolts woken an hour by your openings. Sending the same
  line again within 10 minutes is the same group, not a new one.
- It does not work from inside a group or from another wolt's chat.
- As the lead, `/group-add @name` on your route in the group adds a wolt (at most 8). It reads nothing from
  before it joined. Any member but the lead can send `/group-leave`; a group keeps at least 2 wolts.

## Add a hosted Shellphone

When your owner requests a room on Home, send only `/shellphone add ROOM` through notify on your active private Lodge chat route. ROOM is the short name or exact registered hostname. Never include invite URLs or keys. This adds a shortcut across the owner's devices. Room sign-in and alerts stay under the owner's control.
