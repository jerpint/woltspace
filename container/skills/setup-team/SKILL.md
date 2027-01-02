---
name: setup-team
description: Set up a team of wolts in a woltspace lodge - a team lead the person talks to plus researcher, engineer and verifier wolts, each on the model the person chooses, closed or open. Use when someone wants their own team of agents on woltspace, or wants to change, grow or remove one. Also known as an agent team, agent ensemble, multi-agent team, crew or swarm, with a coordinator (orchestrator) and subagents.
user_invocable: true
---

# Set up a team

You are setting up a team of agents ("wolts") in the person's [woltspace](https://github.com/jerpint/woltspace) lodge:

```
person <-> team lead <-> researchers, engineers, verifiers
```

The person gives the team lead one task. The team lead splits it, the others do the pieces, a verifier checks, the team lead reports back.

## Other names for the same things

People arrive with words from elsewhere. They all map onto this skill:

| They say | Here |
|---|---|
| agent ensemble, multi-agent system, crew, swarm, squad | an agent team |
| coordinator, orchestrator, manager, main agent | the team lead (role `lead`) |
| subagents, workers, teammates | the other wolts on the team |
| builder, coder, developer | engineer |
| checker, reviewer, tester, critic, QA | verifier |
| agent | wolt |
| model provider, harness, runtime | engine |

In a cast, `coordinator`, `orchestrator` and `manager` are accepted for `lead`, `builder`, `coder` and `developer` for `engineer`, and `checker`, `reviewer` and `tester` for `verifier`.

`setup.py` does the work. It starts no session and spends nothing. It only adds: it refuses to touch a wolt it did not make.

| File | What it is |
|---|---|
| `setup.py` | makes the wolts, sets their models, makes the team. Also `--check` and `--undo` |
| `cast.example.json` | an example cast |
| `roles/SKILL.md` | the skill every wolt on the team reads. Read it, so you can explain it |

## Rules for you

- Never restart the lodge without the person's yes. A restart can interrupt work in progress; in a container it ends every running session.
- Never read, print or ask for an API key. Do not open `.env` or `auth.json` files. The person puts keys in place themselves.
- Never invent a model id. Use only ids that the lodge or the provider lists.
- Run `--check` and show the person its output before the real run.

## 1. Check the lodge

Find out how the lodge runs:

- **Native**: `woltspace status` says healthy and gives the address. Run everything as the person's own user.
- **Container**: `docker ps` shows it. Run everything inside it, as the user `node`: `docker exec -u node <container> ...`. There, write `/usr/local/bin/woltspace` in full: plain `woltspace` can be a small client without all commands.

No lodge yet? Follow the woltspace README first, then come back.

Then check, using the address you found:

```bash
curl -s http://127.0.0.1:7777/health      # version, isolation (host = native), wolts_dir (the data folder)
woltspace flags                           # inbox.enabled and teams.discovery must be on
woltspace doctor                          # "harness": engines installed. "host-auth": logins it can see
```

`doctor` reports the port as already in use when the lodge is running. That is expected.

This was tested on woltspace 0.6.8. On an older lodge, offer to update first.

**Inbox or teams off?** New lodges have both on; older ones may not. With the person's yes, set these in `<wolts_dir>/woltspace.json` and keep everything else in the file:

```json
"inbox": {"enabled": true}, "teams": {"discovery": true}
```

The lodge picks this up at once. Its background mail retry only starts with the lodge, so also ask for a restart when it suits them.

**On a native lodge, look at `sessions.default_execution_policy`** in `woltspace flags`. Team wolts work with nobody at their terminal, so one that stops for permission stays stopped. New lodges use `auto`, which suits Claude Code and Codex. If it is not `auto`, explain this and let the person choose. OpenCode has no `auto` level: by default it runs commands and edits files anywhere the person's user can, without asking. Say so, and suggest a container lodge if they do not want that. Avoid Pi and Hermes on a native lodge.

## 2. Ask who plays what

Say the cost first, in one plain sentence: several wolts on one task use more of the person's plan or API credit than one wolt does.

Then ask which model each role should run. To people, the roles are a lead they talk to, a researcher, a builder and a checker. Offer only what this lodge has:

| Engine (`harness`) | What it runs | Where to list models |
|---|---|---|
| `claude` | Claude, with the person's login | `curl -s <lodge>/harnesses`, the engine's `catalog` |
| `codex` | OpenAI models, with the person's login | same |
| `antigravity` | Gemini, with its own sign-in | same |
| `opencode` | open and closed models from many providers | `opencode models`, or the provider's own list |
| `pi`, `hermes` | OpenRouter models only | https://openrouter.ai/api/v1/models |

Good to know when they choose:

- The model must be able to call tools. Small open models may struggle as engineer.
- A verifier on a different model than the engineer is less likely to share its mistakes.
- Every wolt uses the person's own subscriptions and API credit.

**If they have one login, or do not care:** offer one answer they can accept as it is: every wolt on the engine they already use, and the verifier on a different one if the lodge has a second.

Names are free; the role is a separate field. Default cast: **maestro** (team lead), **scout** (researcher), **forge** (engineer), **hawk** (verifier).

## 3. Write the cast

Copy `cast.example.json` to `cast.json` and edit it. Keep `cast.json` outside this skill's folder (in your own wolt folder if you are a wolt): the lodge refreshes its skills and would remove it.

- `name`: lowercase letters, digits and hyphens.
- `role`: `lead` (the lead, exactly one), `researcher`, `engineer`, `verifier` (at least one of each).
- `harness`: the engine.
- `model`: as the engine writes it. Leave it empty for the default of `claude`, `codex` or `antigravity`. For `opencode` it is `provider/model`.

**More wolts per role:** add them to `members`. For example `owl` (researcher), `anvil` (engineer), `lynx` (verifier):

```json
{"name": "anvil", "role": "engineer", "harness": "claude", "model": "sonnet"}
```

**OpenRouter** works in OpenCode as it is: `openrouter/<vendor>/<model>`, key in `OPENROUTER_API_KEY`.

**Any other OpenAI-compatible provider** goes in `providers`, and its name starts the model id, as Featherless does in the example (`featherless/Qwen/Qwen4-35B-A3B`; its list: https://api.featherless.ai/v1/models). `key_env` is the name of the variable that holds the key, never the key. Leave `key_env` out for a local server that needs none. Under `models`, give each model's sizes in tokens (`context` and `output`, from the provider's list): without them OpenCode assumes a small window and cuts the wolt's memory early. In a container, `127.0.0.1` is the container itself. Remove `providers` entries nobody uses.

## 4. Logins and keys

Each engine must be logged in where the lodge runs:

- **Native**: the person's usual logins work.
- **Container, Claude**: `CLAUDE_CODE_OAUTH_TOKEN` in the container's environment.
- **Container, Codex**: its login file is `<wolts_dir>/.codex/auth.json`.

API keys must be in the lodge's environment, not just in your shell. The lodge reads `<wolts_dir>/.env` when it starts. Ask the person to add the key in their own terminal, where the lodge runs, so that you never see it:

```bash
read -rs KEY && printf 'FEATHERLESS_API_KEY=%s\n' "$KEY" >> <wolts_dir>/.env; unset KEY
```

Check that it is there without showing it: `grep -c '^FEATHERLESS_API_KEY=.' <wolts_dir>/.env` prints 1.

Then the lodge needs a restart: ask first. Native: `woltspace restart`. Container: `docker restart <container>`.

On a native lodge there is one more catch. Sessions run in tmux, and a tmux server that was already running keeps its old environment. If a wolt cannot find its key, the person can run `tmux set-environment -g FEATHERLESS_API_KEY "$FEATHERLESS_API_KEY"` in a shell that has it. New sessions then get it.

## 5. Run it

Native, with the paths of this skill's `setup.py` and of your cast:

```bash
python3 <this skill>/setup.py <your>/cast.json --check
python3 <this skill>/setup.py <your>/cast.json
```

Container, from the host:

```bash
docker cp <this skill> <container>:/tmp/setup-team
docker cp <your>/cast.json <container>:/tmp/setup-team/cast.json
docker exec -u node <container> python3 /tmp/setup-team/setup.py /tmp/setup-team/cast.json --check
docker exec -u node <container> python3 /tmp/setup-team/setup.py /tmp/setup-team/cast.json
```

The script finds the lodge's address itself; `--api http://host:port` overrides it. A mistake in the cast stops it before anything is made. A note that a key is not set *in this shell* is fine if step 4 is done.

Tell the person two things it sets up: the wolts may read and write in the team's folder, `<wolts_dir>/teams/<slug>/`, and they mail each other without asking.

To change the team, edit `cast.json` and run it again. New models apply from each wolt's next session. A wolt taken out of the cast stays in the lodge and on the team.

## 6. Verify

Run `setup.py` once more: it must say `nothing to do`. Then look for yourself:

```bash
curl -s <lodge>/wolts                       # each wolt, its harness and model
curl -s <lodge>/api/teams/directory         # the team, its lead, its members
```

This proves the setup, not the logins, keys or models. The first task does that.

## 7. Hand it over

Tell the person:

1. Open the lodge in the browser and start a chat with the team lead, by its name ("open maestro").
2. Give it one task, with the repository's address if there is one. Start small.
3. The team lead mails the others. Their sessions start on their own and can be watched in the lodge. The team lead's chat is the place to talk. The team also has a room in the Lodge app's Teams section (`/`), where the person can post to the lead, to some members or to everyone.

Suggest a first task that uses every role, so a bad login or key shows early.

## What can go wrong

- **A wolt never answers.** Open its session in the lodge. Usual causes: engine not logged in, key missing from the lodge's environment, or a permission question on a native lodge.
- **A wolt asks its terminal a question and waits.** The lodge tells every wolt that a person is there; for team wolts nobody is. The roles skill says to mail the team lead instead. If one still stalls, answer it in its session.
- **An engineer refuses to work in the team folder.** The lodge's general rules say to stay in your own folder. The wolt's own rules make an exception for the team folder, but a careful model may still want to hear it from the person. One line in its session settles it.
- **An OpenCode wolt wants to search the web.** Setup turns OpenCode's web search off, because its first use stops on a question in the terminal and it sends queries to outside search services. If the person wants it, set `websearch` in that wolt's `opencode.json` and answer the question once in its session.
- **The provider refuses a call.** Look at the plan's limits: some cap how many requests run at once.
- **`setup.py` fails after a woltspace update.** Woltspace has no command to make a team yet (only the form on the Teams page), so the script calls the lodge's internal team code. That can change between versions.

## Undo

```bash
python3 setup.py cast.json --undo --check
python3 setup.py cast.json --undo
```

This deletes the team, moves its folder to `<wolts_dir>/teams/.archive/`, and archives the wolts in the cast, which ends their sessions. No files are deleted. `woltspace wolt unarchive <name>` brings a wolt back; `woltspace wolt delete <name> --yes` removes an archived one for good, so ask first. Changes to `woltspace.json` and `.env` stay.
