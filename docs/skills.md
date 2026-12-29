# Skills

A skill is a folder with a `SKILL.md` file that teaches an agent how to do one job. Wolts can use skills from several places at once.

**Do the skills you already have still work?** Yes, on a lodge that runs directly on your machine. A wolt is your own Claude Code, Codex or other engine, so it keeps the skills that come with it and the ones you added. Woltspace adds to them and removes nothing.

The skills Woltspace adds are only for using Woltspace: sending you a message, showing a page, setting a schedule. Skills for your own work, such as how you build software or write reports, are yours to add.

## What a wolt can use

| Skills | Who has them | Where they live |
|---|---|---|
| The engine's own | Every wolt on that engine | Inside the engine |
| Your personal ones | You, and wolts on an engine that reads that folder | Your home folder, such as `~/.claude/skills` |
| Woltspace's | Every wolt | Added for you, and updated with Woltspace |
| Lodge skills | Every wolt in the lodge, on every engine | `~/.woltspace/wolts/.space/shared-skills` |
| A wolt's own | That wolt | `.claude/skills` in the wolt's folder |

## Where to put a skill

- **Every wolt should know it:** make it a [lodge skill](shared-skills.md). It reaches all your wolts, whatever engine they run on. Good for house rules, such as how you use GitHub.
- **Only one wolt needs it:** give it to that wolt.
- **You also use it outside Woltspace:** keep it in your home folder.

You don't need to add the same skill to each wolt.

## Add one

Ask a wolt:

> Make a lodge skill for how we write release notes. Ask me what matters first.

> Learn how to file my expenses and save it as your own skill.

> Turn my skill in ~/.claude/skills/code-style into a lodge skill.

Or add the folder yourself. A lodge skill's name starts with `lodge-`; [shared lodge skills](shared-skills.md#add-a-skill) has the format. For one wolt, any other name works:

```text
~/.woltspace/wolts/mossy/.claude/skills/file-expenses/SKILL.md
```

Don't start a wolt's own skill with `woltspace-`. That prefix belongs to Woltspace, which replaces or removes those folders.

A new skill shows up in the wolt's **next session**. One that is already open may not see it.

## When a personal skill doesn't show up

- **The lodge runs in a container.** It can't see your home folder, so your personal skills aren't there. Make them lodge skills. The engine's own skills still work. See [run a lodge in a container](containers.md).
- **The wolt runs on Hermes.** Each wolt has its own Hermes home, so skills in your `~/.hermes` aren't used. Make them lodge skills.
- **The engine reads another folder.** Each engine has its own places to look. It reads at least these:

  | Engine | Personal skills it reads |
  |---|---|
  | Claude Code | `~/.claude/skills` |
  | Codex | `~/.codex/skills`, `~/.agents/skills` |
  | OpenCode | `~/.config/opencode/skills`, `~/.claude/skills`, `~/.agents/skills` |
  | Pi | `~/.pi/agent/skills`, `~/.agents/skills` |
  | Antigravity | `~/.agents/skills` |
  | Hermes | none |

To see what a wolt has, ask it: "Which skills do you have?"

## More

- [Shared lodge skills](shared-skills.md): the format, updates, and a different version for one wolt
- [Skill delivery](skills-delivery.md): how Woltspace's own skills reach each engine, for contributors
