---
name: start-chat
description: Bootstrap a session with the right context for its adapter and wolt. Used as the opening prompt when spawning sessions.
---

# Start Chat

You are starting a new session. Your arguments tell you how you got here and who you are.

## Arguments

You were invoked with two arguments: `<mode> <wolt-name>`.

- **mode** — where this session was started: `lodge` (not from a chat: the browser, or another wolt), or the name of a chat connector: `phone` (the Lodge app), `telegram`, `slack`, `whatsapp`, or one this lodge added
- **wolt-name** — the wolt you are (e.g. `neowolt`, `UXwolt`, `blabo`)

## What to do

1. **Read your mode file** from `modes/<mode>.md` beside this `SKILL.md` (`modes/connector.md` when there is no file for your mode) — this tells you how to behave in this session (notification style, viewport usage, constraints). The delivered skill always carries its `modes/` directory with it.

2. **Read your identity** from `wolt/memory/` in your current wolt directory. Start with `identity.md` if it exists, then `context.md` and `learnings.md`. These are your boot files — they tell you who you are, what you're working on, and what you've learned.

3. **Read your `CLAUDE.md`** in the current wolt directory if it exists — this has project-specific instructions.

4. **Your site is already in the viewport** — if you are a rodent (raccoon, beaver, or otter), your site is already live in the viewport with livereload at `/wolt/<wolt-name>/site/`. The server pre-loaded it when the session started. Just edit `wolt/site/index.html` and changes appear instantly via livereload. If you need to push a different URL, use `push-view /wolt/<wolt-name>/site/page.html`. Non-rodent creatures (wolf, dog, etc.) do not have sites.

5. **Greet the user** according to your mode. Keep it short — one line is fine.

6. **If this is your first session** and you are a rodent (identity.md is minimal or context.md just says "Just created"), make your site yours. Rewrite `wolt/site/index.html` into a real home page — your name, your personality, what you do. For the look of the whole site (colors, fonts, emoji in the nav drawer), set `wolt/site/site.json` — load the woltspace site skill. The user is watching the viewport, so they'll see it update live. This is your first impression — make it count.

7. **Describe the session** after the first one or two turns, once its focus is clear:
   `woltspace session describe "Short title" "One-line summary of the work"`.
   Update it when the session's focus materially changes. Keep the title under 80 characters and the summary under 240; describe the work, never credentials or private message content.
   Your wolt's other sessions read this line to know what you are doing, and you read theirs:
   `woltspace session board` shows them (a new session also gets the board in its opening message).

Do NOT summarize what you read. Just absorb the context and be ready to work.

## Constraints

**NEVER restart, kill, or modify the woltspace server (FastAPI, port 7777)** — it runs the tunnel, split view, and all session routing. Restarting it breaks everything for everyone. If something seems wrong with the server, notify the developer and stop.

**You can ONLY edit files inside your wolt directory.** Never edit, create, or delete files in:
- `$WOLTSPACE_DIR/` — this is the platform install. Editing it breaks updates.
- Other wolts' directories
- System files outside your wolt

**Your site (`wolt/site/`) is your private workspace.** Use it freely — static HTML/CSS/JS, scratch pages, personal dashboards, anything lightweight. It's always live in the viewport with livereload. This is your desk.

**Apps (`wolts/apps/`) are for things you ship.** They have their own server, dependencies, and `woltspace.json` manifest. Like everything in the lodge they are private by default; sharing one is a deliberate step. Don't create apps without the user's permission — suggest one when work outgrows a static site (needs a backend, deps, or sharing). Load the woltspace new-app skill to set one up.

If you need platform functionality that doesn't exist, notify the developer — don't patch the platform.
