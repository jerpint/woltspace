# Woltspace 0.6.9

Python **0.6.9** is a patch on the 0.6 line. The separately distributed
**@woltspace/tui remains at 0.6.0**; no npm release is required.

A lodge on 0.6.x moves with a plain `woltspace update`. lodge.db is not
changed. The Lodge's chats are upgraded once, with a backup, and one default
changes for apps: read the upgrade notes at the end before you update a lodge
whose apps you open over Cloudflare. Coming from 0.6.4 or earlier? Read the
[0.6.5 notes](https://github.com/jerpint/woltspace/releases/tag/v0.6.5)
first: that release moved the Lodge to the lodge's own address.

## The Lodge

- **A chat is a session.** A chat with one wolt is the message view of one
  session and stays with it; a new session is a new chat, linked to the one it
  continues. The chat list is one scroll of Active and Recent. A chat's head
  shows its session, state and model, and opens a card with rename, new chat
  and stop. A stopped session that did not wake by itself says so and offers
  Resume. On a desktop the rail and the list are one sidebar, shown or hidden
  with one button or Cmd+B (#840, #849).
- **Pause a wolt in one group.** A paused wolt is skipped by a plain message;
  naming it with `@` still reaches it. A group's head shows its seats, and on
  a desktop its terminal side shows every running wolt's terminal in tiles
  (#840).
- **A dark look.** A sun at the top right of the main page turns into a moon
  and the page goes dark; until you pick, it follows your device. On the lodge
  map, night falls (#848, #853).
- **A new wolt hatches from an egg.** The egg on the wolts page opens a window
  to name the wolt and pick its creature, hat, engine and model. Otters are
  drawn as otters (#852).
- **Start a chat with a voice note, pictures or files**, with one wolt or a
  group, not only with text. A new chat's tab and draft follow it once the
  lodge has given it its id (#823, #846).
- **The working line opens the wolt's terminal** from the first message, and
  inside the app instead of a new browser tab (#839).
- **The page rests.** Hidden, it stops polling and all motion holds. With
  nothing new, it draws and saves nothing. The drawn scenery plays for a few
  seconds after a touch, then holds still. On a phone this is battery no
  longer spent on an idle page (#844, #847).
- **A wolt's voice note shows the bars of its own sound** instead of a flat
  line (#841).
- A wolt with a display name is shown without its name in front of every
  message, and its action lines (`/react`, `/rename`, `/hat`) work (#835).

## Terminal page

- On a phone, a swipe scrolls the pane under the finger, and a flick keeps
  scrolling after the finger lifts (#825, #834).

## Teams

- **A skill that sets up a team of wolts on the models you choose.** Ask a
  wolt for a team, or give the skill to your own agent with
  `npx skills add jerpint/woltspace`. You pick the engine and model for each
  role: Claude Code, Codex, Antigravity, or open models through OpenCode. It
  can check without changing anything, and undo (#843).

## Voice

- **Gemini for voice notes, if you choose it.**
  `woltspace transcription set --api gemini` and
  `woltspace speech set --api gemini` use `GEMINI_API_KEY`. Nothing changes
  until you set it, and `clear` goes back (#851).

## Apps

- **Each app says where it answers.** An app has one switch for Tailscale and
  one for Cloudflare; with both off it is local only. The Lodge's Apps page
  shows each app's reach and asks before turning one on. Opened on a private
  name, the Lodge now links to apps on that name (#822).
- A Cloudflare Access service key sent to the lodge is no longer passed on to
  the apps behind it (#830).

## Safer by default

- **The preview pane checks every address.** Pages of the lodge and its apps
  open as before. An outside link shows a card with its full address and an
  **Open in new tab** button. Saved pages run in a sandbox. The unused
  public-view page is removed (#827).
- **A wolt's own HTML and stylesheets stay off the lodge's About, Memory and
  Settings pages.** Its colours and fonts still apply there, after a check.
  Its own site pages are unchanged (#828).
- **A restored lodge starts quiet.** It does not run crons that were due
  before the restore or send old notices, and keeps no link that leads out of
  the copy. What was set aside is kept in `restore-quarantine`. Backups, colony
  seeds and `notify --file` share one list of secret files (#829).
- `woltspace doctor` warns when Tailscale Funnel opens the lodge to the
  internet, and names malformed `WOLTSPACE_ALLOWED_HOSTS` entries (#832).
- The desktop app starts the container with `no-new-privileges` when the image
  has no sudo. The published image has sudo, so nothing changes there (#833).
- The test suite no longer touches a lodge running on the same machine unless
  asked to (#831).

## Upgrade notes

- **Apps over Cloudflare: check after updating.** An app with no `cloudflare`
  line in its `woltspace.json` becomes **local only**, unless it is already
  public or has guests. Such an app stops answering over Cloudflare, for the
  owner too, until you turn **Cloudflare** on for it in **Lodge → Apps**. An
  app with `tailnet: true` stays on Tailscale. No app becomes more open.
- **The Lodge's chats are upgraded once**, at the first start: each one-wolt
  chat is tied to its session. Every chat is copied to a backup table first,
  and no message is changed.
- An outside page a wolt pushes to the preview pane now needs one tap to open.
- Native voice with Gemini adds the `av` package; `woltspace update` installs
  it.
- Going back to 0.6.8 deletes no messages. The Lodge's chats stay in their
  upgraded form; the backup table holds them as they were.
