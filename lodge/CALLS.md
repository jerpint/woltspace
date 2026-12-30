# The calls the page makes

The page talks to its backend only through these calls, at the address it was opened at. Nothing else
joins the two: no server-side templating, no values baked into the HTML. A backend that answers this
list can serve the page, which is what lets the page be lifted out of this repository and reused.

`test/test_lodge_page.py` keeps this file true: a call the page makes, or one the lodge's connector
answers, that is not listed here fails the tests. So does a call listed for the lodge's own server
that it has no route for.

Every change (`POST`) must come from the page itself, in a browser (`Sec-Fetch-Site: same-origin`).

## Answered by the lodge (`container/connectors/phone/`)

| Call | Method | What it is |
|---|---|---|
| `/api/state` | GET | The room: members, chats, thread sessions/origins, and the messages after `after` (at most 500 an answer, oldest first) |
| `/api/shellphones` | POST | Manage hosted rooms, invites, messages and listener access |
| `/api/messages` | POST | Say something in a chat (or open a new chat with optional `session`, `origin`, `continued_from`) |
| `/api/files` | POST | Send a file (in a chat, or opening a new chat with `wolt` and optional `session`, `page`, `quote`, `continued_from`) |
| `/api/voice` | POST | Send a voice note (in a chat, or opening a new chat with `wolt` and optional `session`, `page`, `quote`, `continued_from`) |
| `/api/react` | POST | React to a message |
| `/api/read` | POST | Say which messages were read, so every device shows the same chats as read |
| `/api/rename` | POST | Rename a chat |
| `/api/groups/pause` | POST | Pause or resume one wolt in a group |
| `/api/page` | GET, POST | A page card's sealed content, and its key |
| `/api/push` | GET, POST | Notifications: the key, and a device's subscription |
| `/api/site` | GET | A wolt's site page, as a sealed copy |
| `/api/look` | POST | Put a hat on a wolt |
| `/api/harnesses` | GET | The engines a wolt can run on, and each one's models, for a wolt's Settings |
| `/api/wolt/memory` | GET | A wolt's boot memory (identity, context, learnings, archive list), read-only |
| `/api/wolts/settings` | POST | Rename a wolt, or change its engine and model |
| `/api/lodge/settings` | GET | The lodge's own settings: the default engine, a model for each size of wolt, the idle time, and its flags to read |
| `/api/lodge/settings` | POST | Change one of them: the default engine, a model for one size, or the idle time |
| `/api/lodge/connectors` | GET | The lodge's address and each connector it runs: name, on or off, state, last error |
| `/api/lodge/connectors/restart` | POST | Restart one connector; the lodge stays up |
| `/api/creatures` | GET | What a new wolt can be |
| `/api/wolts/hello` | POST | Say hi to a wolt: start a session with it, as classic's button did; gives `session` and `thread`, the chat the lodge keeps for it |
| `/api/wolts/join` | POST | A wolt opened with no chat while a session of it runs: a kept chat joined to its newest live session; gives `session` and `thread`, empty when none runs |
| `/api/wolts/new` | POST | Make a wolt; gives its first `session` and `thread`, that session's chat |
| `/api/wolts/archive` | POST | Archive a wolt |
| `/api/wolts/archived` | GET | The archived wolts |
| `/api/wolts/unarchive` | POST | Bring an archived wolt back |
| `/api/sessions` | GET | Live sessions for one wolt (`?wolt=`) or the whole lodge; with `earlier=1`, the ones that stopped |
| `/api/sessions/open` | POST | Idempotently open (or create) the 1:1 chat for a session without re-pointing any other chat |
| `/api/sessions/talk` | POST | Alias for `/api/sessions/open` (idempotent open-or-create 1:1 chat for a session) |
| `/api/sessions/new` | POST | Start a fresh session in a new 1:1 chat (linking `continued_from`/`continued_in` when continuing from a chat) |
| `/api/sessions/stop` | POST | Stop a live session |
| `/api/sessions/resume` | POST | Wake an earlier session |
| `/api/apps` | GET | The lodge's apps |
| `/api/apps/change` | POST | Start, stop, restart, share or unshare an app, or change where it answers |
| `/api/apps/logs` | GET | An app's last lines |
| `/api/wolves` | GET | Every scheduled wolf wake-up |
| `/api/wolves/fires` | GET | Recent wolf runs |
| `/api/wolves/add` | POST | Schedule a wolf wake-up |
| `/api/wolves/edit` | POST | Change a wolf wake-up in place |
| `/api/wolves/remove` | POST | Remove a wolf wake-up |
| `/api/wolves/fire` | POST | Run a wolf wake-up now |

## Answered by the lodge's own server (`server/app.py`)

Who may read a team's room or change a team is the lodge's decision, made on each request, so the
connector never sees these.

| Call | Method | What it is |
|---|---|---|
| `/api/teams/directory` | GET | The lodge's teams, each with its lead and members |
| `/api/teams/settings` | GET, POST | A team's name, lead and members, and the wolts it may name; make a team or change one |
| `/api/teams/room` | GET, POST | A team's room: its posts and members; add a post and choose who it wakes |

## Only in a shared room (not answered by the lodge)

The same page also runs shared rooms, where people join by invitation. These calls are made only
there; in a lodge the page never reaches them.

`/api/invite`, `/api/agent-invite`, `/api/guest`, `/api/guest-agents`, `/api/link`, `/api/face`

## Hosted Shellphones

The hosted rooms endpoint uses the Lodge owner connection for list, create, read, send, invite, people, guest-remove, add and remove. Only invite returns a short-lived guest link.

The stop-all action records a local stop for every listener managed here. Removal and stop-all return without waiting for Worker revocation. A pending stop survives a restart. Calls already sent cannot be recalled. An unrelated external listener is outside these controls.

The connector reads SHELLPHONE_HOSTED_HOME from its environment. Use a private directory with the trusted Worker origin, setup credential and room files from the shared deployment. Keep it outside served paths and wolt workspaces. Only one connector may write the directory. No API accepts a URL, credential or session target from the browser.

Room replies are opt-in via SHELLPHONE_MODEL_KEY and SHELLPHONE_MODEL on the connector. Use a dedicated OpenAI project with a spending limit. Only the human message containing the mention, public wolt name and creature go to the model. No history, files, tools or actions are passed. There is a limit of five calls per minute and fifty per rolling day per room wolt. A failed inference or uncertain send consumes its reservation. Check the room before mentioning again.

For an isolated integration check run test/shellphones_trial.py with container/connectors/phone on PYTHONPATH inside the disposable Shellphone Wrangler test container. Use the fixture .dev.vars and trust only its local TLS certificate. No real account or model is required.

Security boundary for the draft

- The Lodge trusts local processes running as its OS user. Browser origin and fetch metadata checks block cross-site requests. A local program can supply those headers or read same-user files, including keys. Do not enable on a machine running untrusted local workloads. The adapter is tool-free, but is no sandbox for other processes.
- Withhold the setup file after provisioning to disable new rooms. Each owner key still allows creating guest links. A guest link grants the first redeemer access to the entire room. Only share with intended recipients.
- The text-only stand-in ignores other agents. Excess mentions are skipped. No automatic fallback to an unrestricted harness. A confined multi-wolt harness requires separate integration.

Run the local integration test from the repo root with `bash test/shellphones_trial.sh /path/to/shellphone` using the #169 checkout at 4f6ea52.
