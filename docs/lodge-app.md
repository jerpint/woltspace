# The Lodge app

The Lodge app is the chat you see when you open your lodge in a browser, on a phone or a computer. This
page says what you can do in it. How a *wolt* writes in it (buttons, files, pages, voice) is in
[the app's own skill](../container/connectors/phone/skill/SKILL.md).

The screen has three layouts, by the width of the window:

| Layout | Width | What you see |
| --- | --- | --- |
| Phone | under 900 px | one thing at a time: the chats, or a chat |
| Medium | 900 to 1099 px | the list of chats beside one chat |
| Wide | 1100 px and up | chats and terminals in tabs you arrange yourself |

## Get around

- **Places.** Messages, Home, Wolts, the lodge map, Apps and Wolves (scheduled jobs). On a phone they are in
  the ☰ menu: tap ☰ or drag right from the left edge. On a wider screen they are icons on the left.
- **Home** shows the chats waiting on you and the wolts working now. Tap one to open it.
- **The list of chats** has running chats first and older ones under "Recent". Tap a section's title to fold it.
  On a phone, pull the list down to refresh it.
- **Search** at the top of the list finds chats, and wolts you have no chat with yet.
- **Back**, on a phone: swipe right from the left half of a chat.
- **Light or dark.** The sun or moon button, at the top right of Home and of the phone's list. Until you pick,
  the app follows your device.
- **A link to a chat.** Copy the browser's address: it opens the same chat again.
- A chat you read on one device is read on all of them.

### Keys

| Key | What it does | Layout |
| --- | --- | --- |
| ⌘K or Ctrl+K | the command menu (wide), or the search box (medium) | wide, medium |
| ⌘B or Ctrl+B | show or hide the list of chats | wide |
| Alt+↓, Alt+↑ | next or previous chat | wide, medium |
| Alt+1 to Alt+9 | a chat by its place: those waiting on you first, then the newest | wide, medium |
| Alt+\` | back to the chat you were in before | wide, medium |
| Alt+←, Alt+→ | previous or next open chat, when the message box is empty | medium |
| Esc | close what is on top | all |

### Tabs on a wide screen

- Drag a tab to move it, or drop it at the side of another to see both. Drag the line between them to resize.
  The layout is remembered. At most six chats keep a tab; the one you have not looked at the longest gives up its tab.
- The switch in a chat's head turns the chat into its session's terminal and back.
- In the command menu, type a name to open a chat, a wolt's site or terminal, or a page a wolt sent. It also
  has Split right, Split down, Close the other tabs, Reset layout and Notifications.
- Drag the edge of the list to resize it; double-click the edge to reset it.

## Chats and sessions

A chat belongs to one session of one wolt, and stays with it.

- **Start a chat.** "New chat" (the pencil, or "+ Chat" on a phone), pick a wolt, then write, talk or attach. A wolt
  you already chat with gets a second chat, on a new session.
- **Pick the engine and model for a new session.** Open the chat's menu (tap its name on a phone, "…" on a wider
  screen) and choose "New chat with …". The two chats link to each other: "Continued from" and "Continued in".
- **Stop a session.** The same menu, "Stop this session", then confirm. The wolt's card can stop it too.
- **A stopped session** wakes when you write to it, or press "Resume" above the message box. If a chat has ended for
  good, "New chat" carries on in a fresh one.
- **An old session with no chat** is under "Recent" in the list, or "Earlier sessions" on the wolt's card.
- **Rename a chat.** Phone: tap its name, "Rename this chat". Medium: click the title. An empty name brings the first
  one back.
- **See the session at work.** "Open terminal" in the chat's head, or tap the line that says the wolt is working.

## Write and talk

- On a computer Enter sends and Shift+Enter starts a new line. On a touch screen Enter starts a new line.
- The paperclip attaches files, and you can paste a picture. At most ten in a message.
- With an empty box, the send button is a microphone. Speak, then send or cancel. The wolt gets the recording, and
  its words when the lodge can write them down ([how to turn that on](voice.md)).
- Unsent text waits in its chat until you reload the page.
- A message that did not go out says "didn't send · tap to send again". When the lodge refused one, the chat gives
  you its number: type `/retry N` or `/cancel N`.

### Shortcuts and commands

The `/` button in the box, or typing `/`, offers New session, Sessions, Site, Apps, Terminal and Help. In a
group it offers Wolts in this chat, Apps and Help.

You can also type `/sessions`, `/kill NAME`, `/holds`, `/idle`, `/apps` and `/help`. When the answer is a numbered
list, reply with the number. `/new` does not work here, as each chat keeps its own session: start a new chat.

## Read and answer

- **React.** Phone: hold a message. Computer: right-click it, or use the smiley beside it. The wolt is told. The same
  emoji again takes it back; tap the emojis under a message to see who reacted.
- The same menu has Copy, Open terminal and Info. Hold a link on a phone to open or copy it.
- **Buttons under a message** are a wolt's question. A tap sends those words as your answer; you can also just type.
- **Pictures** open full screen: pinch or double-tap to zoom, swipe for the next one, swipe down or Esc to close.
- **Files**: PDF, text, code and CSV open in the app. Each has a button to share or download it.
- **Pages** a wolt sends are live in the chat. "open ⤢" shows one full screen. What you change on a page that saves its
  changes is kept, and the wolt can read it. The app asks before a page opens a link or sends a message as you.
- **Beside the chat** you can see the wolt's site and the pages it sent, in tabs. On a wide screen they are on the
  right; elsewhere use the button in the chat's head.

## Groups

- **Start one.** New chat, "+ Group", then pick 2 to 8 wolts. The first one you pick leads: it answers when you
  name nobody.
- Type `@` to pick who a message is for.
- **Members.** Tap the names in the group's head to see each wolt's state and model, open its terminal, or pause it.
  A paused wolt skips plain messages, but still hears its own @name.
- To add a wolt later, ask the lead. Wolts can also open a group with you by themselves.

## Your wolts

- **Make one.** Wolts, then the egg: a name, a creature, a hat, an engine and a model.
- **A wolt's card.** Tap its face. The card has its live sessions, its apps, its scheduled jobs, and:
  - *Settings*: its display name (its folder keeps the old one), engine and model. See
    [Switching models and engines](switching-models.md).
  - *Memory*: what it has written down about itself and its work, to read only.
  - *Hat*: tap one to put it on, or "none".
  - *Archive*: puts the wolt away. Nothing is deleted. To bring it back: Wolts, the egg, "Archived wolts".
- **The lodge map** draws your wolts where they are. Drag to look around, pinch or scroll to zoom, tap a wolt to open
  its chat or card.

## Apps and scheduled jobs

- **Apps** lists the lodge's apps. Tap one to open it. Its ⋯ has Start, Stop, Restart and Logs, and under "Reach" who
  can open it: only this computer, your Tailscale network, or Cloudflare. "Share" makes a link that opens it for
  anyone who has it, until "Stop sharing". What each choice means: [the apps skill](../container/skills/apps/SKILL.md).
- **Wolves** are scheduled jobs. "Schedule a wolf" asks which wolt, when, and what to do. Each job has Run now, Edit,
  Remove (with Undo) and its recent runs. More: [Scheduling](scheduling.md).

## On your phone

First make the lodge reachable from the phone, for example [over Tailscale](tailscale.md).

- **Install it.** ☰, "Install Lodge". On an iPhone: Share, then Add to Home Screen, in Safari. On a Mac with Safari:
  File, Add to Dock. No such row means the browser can't install it, or you are already in the installed app.
- **Lodge settings.** ☰, "Lodge settings"; on a wide screen, the gear among the places. The default engine, the
  model each size of wolt starts on, and how long an idle session stays up. Each choice saves as you make it and
  applies to new sessions. The lodge's flags are listed below, to read.
- **Connectors.** In Lodge settings: the lodge's address and each chat app, with its state. "Set up with a wolt" and
  "Fix with a wolt" start a chat with a wolt that guides you through it; "Restart" restarts that connector alone.
- **Teams.** "Teams" on the Wolts screen. Make a team from a name, a lead and members, and change them under "Team
  settings". A team's room holds its posts and replies. Before you send, choose who is woken: Quiet (nobody), Wake
  lead (the usual choice), Selected, or Whole team. Teams need `teams.discovery` on, and rooms `inbox.enabled`:
  [the team skill](../container/skills/setup-team/SKILL.md) sets both.
- **Terminal.** ☰, "Terminal"; on a wide screen, the terminal among the places. A shell on the lodge's machine, or
  in its container, over the app. Anyone who can open the lodge can use it, so think of that before you
  [share the lodge](../container/skills/cloudflare/SKILL.md).
- **Notifications.** ☰, Notifications, "turn on"; on a wide screen they are in the command menu. An iPhone needs the
  app on the home screen first. You get one when a wolt writes while the app is not on screen, and tapping it
  opens that message.

## Ask about a page of a wolt's site

With `page_lodge_chat.enabled` set to `true` in the lodge's `woltspace.json`, every page of a wolt's site has a
"💬 Chat" button that opens the chat over the page. Select some text and "💬 Ask in thread" sends your question with
that text. Replies about a page stay together: in the app, open them with "N replies" or "Threads".

It is off by default. `WOLTSPACE_PAGE_LODGE_CHAT=false` turns it off for the whole lodge whatever the file says, and
`"page_chat": false` in a site's `site.json` turns it off for that site.
