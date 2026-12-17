# Woltspace 0.6.6

Python **0.6.6** is a patch on the 0.6 line. The separately distributed
**@woltspace/tui remains at 0.6.0**; no npm release is required.

A lodge on 0.6.x moves with a plain `woltspace update`. lodge.db is not
changed, and an existing lodge keeps every setting it has. Coming from 0.6.4
or earlier? Read the
[0.6.5 notes](https://github.com/jerpint/woltspace/releases/tag/v0.6.5)
first: that release moved the Lodge to the lodge's own address.

## Safer settings

- **A settings file that can't be read is left alone.** Before, a few writers
  replaced a `woltspace.json`, `wolt.json` or app manifest they could not
  parse with a nearly empty one, so one bad write could lose every lodge
  setting. Every writer now goes through one locked edit that refuses a
  broken or unreadable file and says so (#796).
- Settings locks live in `.space/run/settings-locks/` under the lodge's data
  folder, keyed the same way on the host and in a container (#796).

## The Lodge

- **The Lodge no longer stalls when the lodge is busy.** The Lodge connector
  used to ask the lodge for its wolt list while holding its own lock, so a
  slow lodge (for example while it starts a session) could freeze messages
  and pages for up to five seconds. The list is now cached and refreshed off
  the message loop; a wolt made elsewhere is found on first use (#798).
- **Backups of the Lodge's chats are one clean snapshot.** `phone.db` is
  copied whole, without its push keys in an unencrypted backup. A restore
  clears pending pushes and outgoing queues, keeps every chat, page and read
  mark, and an older backup gets any table it is missing on first start
  (#799).

## New lodges start with newer defaults

A lodge created on 0.6.6 starts with the inbox, native delivery hints and
team discovery on, sessions in Auto where the engine offers it, an
eight-hour idle timeout, and app sharing and container sudo off. These are
written into the new lodge's `woltspace.json` and `.env` when it is made.
**Existing lodges are unchanged**: nothing is rewritten on upgrade (#800).

## Tests

- Tests can no longer start a real `cloudflared` quick tunnel, and a run
  fails loudly if one is left behind (#797).

## Upgrade notes

- Nothing to do. Going back to 0.6.5 needs no step either.
