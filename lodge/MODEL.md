# The Lodge page: what a chat is

For anyone who changes how chats, sessions or groups behave in `lodge/` or `container/connectors/phone/`, wolt or
person. `RULES.md` says how to build; this says what was decided, and why, so the next change does not undo it by
accident. A change that goes against a line here is a change to this file first, in the same PR, with the reason.

## Sessions are the truth

1. **A chat is a session.** A one-wolt chat is the message view of one session and stays with it. The page shows
   what the lodge runs; it does not invent a conversation that outlives its session.
2. **A new session is a new chat.** Nothing swaps the session under an open chat. When a session is over, its chat
   is read-only and says so, with a way to the chat that follows it.
3. **Mail to a chat whose session is over is refused, out loud.** It is never moved quietly to another session.
   What you were sending (words, files, a voice note) is kept and goes into the new chat.
4. **A session that stopped is resumed by its chat's own button**, or wakes with the next message when the lodge can
   do that by itself (`auto_resumable`). When it cannot, the chat says so.
5. **Changing a wolt's model means a new session**, so a new chat. The page does not switch models mid-session.

## Groups

6. **A group chat is one chat with several seats; each seat is one wolt's session.** Seat sessions are not rows of
   their own in the list.
7. **Each message has its own audience.** With no mention, an owner's message goes to every unpaused member.
   A wolt's message without a mention wakes nobody. An explicit `@` addresses only the named members, subject
   to the pause rules below. Naming anyone outside the group means nobody gets the message.
8. **Pause is per group and the owner's.** A paused wolt is skipped by plain messages; the owner naming it still
   reaches it; another wolt naming it does not.
9. **Who a message is for is fixed when it is written.** A later delivery or retry never widens it, so a wolt that
   comes back is not woken by what was said while it was away. It gets its catch-up with its next message.
10. **Controls that need one wolt are not offered in a group.** New session, Sessions and Site stay out of a group's
    actions menu; the wolts' card (pause, terminal) is there instead.

## One of each

11. **One list.** Active on top, Recent under it, one scroll. No tabs, no "Earlier": what is over is in Recent, once.
    A group is Active while a seat runs. Recent is a fold that starts closed, and a search looks inside it. There
    is no switch that filters the list.
    A newer Woltspace release is offered at the top of the list and in the ☰ menu, and only when there is one: on
    the installed release line it installs from the page; a newer line has migration notes and
    does not. Either one has "Ask a wolt": the update, done with you by a wolt you pick. The offer is always open: no tap to read it. The one on the list can be
    put away for that release; the menu keeps it.
12. **One rule for a chat's name**, everywhere it is shown: the owner's rename, else the session's title, else its
    first words.
13. **One head line per chat**: who is on the other end and how it stands. A one-wolt chat shows its session, state
    and model; a group shows its seats. The same card behind it on a phone and on the desk.
14. **One search**: the Cmd+K menu. The list has no second search box.

## Ask a wolt

A place in the page that needs a wolt's help writes the request and hands it over (`src/askWolt.ts`). The New message
sheet opens as "Ask a wolt" with the request in the box: you pick the wolt, change the words if you like, and send.
It is a chat like any other from there. The page never picks the wolt for you. First use: the update offer.

## The desk's sidebar

15. **Shown or hidden, nothing in between, nothing on hover.** Its button stays at the same place in both states.
    Cmd+B and dragging its edge do the same. Open is the start.
16. **Hidden, it leaves its places as a thin column of icons.** It does not show chats there.
17. **A chat's terminal is its other face**, a switch in its head, not a separate place. In a group the terminal
    face starts on every running seat, tiled, and can be narrowed to one.

## How these were decided

- Prefer the simplest thing that matches what the lodge actually does. If the page needs a paragraph to explain a
  state, the state is wrong.
- Take the pattern people already know from other chat and desktop apps before inventing one.
- A control earns its place by being used; a tab, a fold or a second way to do the same thing is removed.
- Try it in a throwaway lodge and look at it at phone and desk width before it goes on anyone's lodge.

## Not decided yet

- Adding and removing a wolt in an existing group (an added wolt has no session until its first message).
- A screen for all sessions; stopping a session lives in the chat's card until then.
- Whether a tap on a wolt's buttons in a group should go only to the wolt that offered them.
