# Draft: lodge-owned app port assignments

Status: design proposal. This document does not change the manifest schema,
allocate ports, migrate data, or alter app startup. Implementation and isolated
validation follow review of this contract.

## Problem and intended behavior

A repository's `woltspace.json` currently requires a fixed port. Two otherwise
independent apps can ship the same number and collide when installed together.
An app's network address is an installation property, not portable source code.

Make `port` optional. When a lodge first assigns an app a port, a supplied
manifest port is a preference: use it if available; otherwise assign a free
port. Save the result in lodge state and pass it to the process as `PORT`.
Never write the chosen value back into the repository's manifest.

For example, two apps prefer 4091. The first gets 4091; the second gets an
available port from the allocation pool. An app with no preference gets an
available port directly. Each keeps its own assignment after stopping and
starting the app, restarting the lodge, or rebooting the host.

## Manifest contract

```json
{
  "name": "example",
  "keeper": "example-wolt",
  "stack": "node",
  "start": "node server.js"
}
```

An optional `"port": 4091` requests a preferred initial port. Absence or null
means no preference. A present value must be a strict integer from 1024 through
65535; booleans, strings, zero, and out-of-range values are validation errors,
not reasons to silently discard malformed configuration. A valid but occupied
or lodge-reserved preference falls back to allocation.

Apps must bind the supplied `PORT` and fail if they cannot bind it. Commands that
hard-code a port, or frameworks that silently choose their own next port, do
not meet this contract. Author guidance must show how to enable strict binding
where a framework needs an explicit flag.

Changing or removing a manifest preference does not change an established
assignment. No `fixed_port` escape hatch is proposed in this first change;
external integrations needing a particular number use an explicit local
reassignment operation. That operation must either assign that exact number
or report a conflict, not silently pick another.

## Durable state and lifecycle

Add an `app_ports` table to `.space/lodge.db` through its versioned migration
mechanism. Suggested fields: `name` (primary key), `port` (unique),
`assigned_at`, and `source` (`preferred`, `allocated`, `migrated`, or `manual`).
The existing canonical app name is the installation key; duplicate installations
need different names. Renames require an explicit transfer, not inference.

Keep assignments separate from `apps_running`: the latter records run intent
and process/tunnel state, and explicit stop currently removes its row.

| Event | Assignment behavior |
| --- | --- |
| Install/register an app with a start command | Assign once and persist before reporting success |
| First start of a manually copied app | Assign if no installation record exists |
| List or inspect apps | Read-only; never allocate on GET |
| Static app without a start command | No port needed; assign when it first becomes runnable |
| Stop/start, process crash, lodge restart | Retain assignment |
| Source update or manifest preference edit | Retain assignment |
| Explicit local reassignment | Require stopped app; atomically replace assignment |
| Explicit uninstall | Stop owned process/tunnel, confirm exit, then release assignment |
| Missing, invalid, or temporarily unreadable manifest | Do not implicitly free its durable assignment |

Keep current app autostart/run-intent behavior. A saved assignment alone must
not start an app. A supported backup/restore preserves assignments while
clearing process identity as it does today. Restoring on another host may
produce conflicts that need explicit repair. A portable seed/export excludes
assignments: a fresh lodge allocates its own.

## Allocation and startup

1. Serialize assignment through the lodge database write transaction, with
   unique constraints on both app name and port. Re-read an existing assignment
   inside the transaction so concurrent installs cannot allocate twice.
2. For a new assignment, try the valid preferred port, then scan a bounded pool
   of 4000–5999 in deterministic order. Exclude all saved app assignments,
   outstanding migration reservations, platform-managed ports, and OS listeners.
   An exhausted pool produces a clear error; do not wrap forever.
3. Persist the assignment before launch. Do not hold a database transaction
   through dependency installation, process startup, or readiness waits.
4. Serialize start/stop/reassign for the same app across lodge processes. A second
   start must reuse the first start's outcome rather than spawn another child.
5. On an established assignment, if an unrelated process now owns the port,
   report a conflict with the assigned port and a repair action. Do not adopt
   that process, silently move the app, or attach a proxy/tunnel to the listener.
6. Supply `PORT`; start the app and verify readiness and owned listener identity
   before publishing its running endpoint or sharing it. A bind failure remains
   a failed start, with the assignment retained for diagnosis or explicit repair.

A database reservation coordinates lodge-managed apps; it cannot reserve a TCP
socket against unrelated programs. A free-port probe also has a race between
probe and bind. Check relevant IPv4/IPv6 and wildcard/loopback binding conflicts,
then handle late occupation as a failed start. Do not claim an open socket alone
proves that the intended app launched. Unknown process ownership must fail
closed for proxying, sharing, signalling, and automatic adoption.

A crash after assignment but before launch leaves a reusable assignment, not a
lost port. If the startup design introduces an in-progress record, it must be
recoverable after its owning process exits. Recovery must preserve the distinction
between a port reservation, run intent, and a verified running endpoint.

## Existing installations

Reconcile existing applications before allocating ports to new installations.
This must be resumable and must not restart running apps.

- Adopt a verified running app's actual runtime port first, even if its manifest
  differs. Preserve its process and URL. An unverified live process or ambiguous
  ownership becomes an explicit conflict requiring resolution; reserve the
  affected port and do not allocate it elsewhere.
- Preserve valid, nonconflicting preferences for existing stopped apps so an
  unrelated new installation cannot take their historical port first.
- For duplicate stopped preferences, choose a deterministic winner by canonical
  app name and allocate distinct ports to the others. A verified running owner
  always takes precedence over a stopped preference. Report all reassignment.
- If multiple live records claim the same port, do not infer ownership from row
  order or probe success. Report the conflict; do not move or kill a live app.
- For a stopped app whose historical port is occupied externally, assign another
  available port during initial reconciliation and report it. Once its assignment
  has been persisted, subsequent conflicts use the explicit-repair policy above.
- Re-running reconciliation must retain completed assignments. Never free ports
  simply because app discovery omitted a broken or temporarily missing manifest.

The migration must distinguish stale runtime rows from verified live processes
and must handle collision groups before publishing unique assignments. An
unresolved legacy claim needs a durable reservation/conflict record until it is
resolved, rather than being dropped because it cannot fit the unique table.

## API, routing, and author-facing transition

Expose `preferred_port` from the manifest and `assigned_port` from lodge state,
including for stopped apps. Preserve the existing `port` field's running-port
meaning during the transition; a preference alone is never a proxy destination.
Retain `configured_port` as a documented preference alias only for existing
consumers that need it, with a named removal step once those consumers migrate.
Show conflicts and the effective assignment in app status and doctor output.

Update together:

- `container/lib/apps.py`: optional schema field, allocation, lifecycle,
  restoration, and authoritative lookup.
- `container/lib/lodge_db.py`: migration and durable reservation constraints.
- `server/app.py` and app proxy/tunnel consumers: effective assignment and
  verified running endpoint rather than direct manifest-port access.
- `src/woltspace/seed.py`: stop assigning/writing ports into imported manifests;
  use the common registration path and exclude local assignments from exports.
- `src/woltspace/backup.py`: preserve assignments while disarming runtime state.
- App creation/install flows, templates, docs, and shipped app skills: remove
  “required, permanent manifest port”; document optional preference and `PORT`.
- Existing installers with private port-picking logic: use the lodge allocator
  when supported; declare the minimum required lodge version rather than shipping
  competing allocators or silently reverting to hard-coded ports.

This work does not modify any running lodge's synced skills or database. Those
changes ship through the reviewed platform implementation and normal upgrade.
Older platform versions require manifest ports: apps that omit them must declare
a compatible minimum platform version. Downgrade must use the database's schema
compatibility gate so an old reader cannot start apps using stale preferences.

## Acceptance tests for implementation

Run against disposable lodges inside containers, never live lodge data.

- Missing/null preference loads; strict invalid values fail with useful errors.
- Available preference wins; occupied/reserved preference and no preference
  allocate distinct free ports; pool exhaustion fails without partial assignment.
- Concurrent different-app installs and same-app starts do not duplicate
  assignments or children; allocation and restart are idempotent.
- Stop/start, lodge restart, reboot-style process loss, source updates, and
  preference edits retain assignments without changing run intent.
- Migration preserves verified running endpoints, reconciles stopped duplicates
  deterministically, fences ambiguous live claims, and resumes after interruption.
- External occupancy at allocation, after assignment, and between probe/bind
  never routes to an unrelated service; include IPv4 and IPv6 conflicts.
- Failed startup leaves a diagnosable assignment; unknown live ownership is
  preserved for repair rather than killed or advertised as ready.
- Reassignment is refused for a running/starting app; uninstall releases only
  after owned processes exit; missing manifests do not silently recycle ports.
- API, proxy, tunnel and user-facing links use the effective port consistently.
- Backup/restore retains assignments but no stale process authority; seed import
  allocates locally; incompatible downgrade is refused.

## Scope boundary

This proposal covers one lodge-managed HTTP server port per app. Additional
service ports, UDP/media ranges, container-internal ports, and coordinated
allocations across separate lodges sharing one host are separate work. External
listeners on the same host are checked, but a cross-lodge atomic allocator is
not claimed. SIP/media ports in voice applications are not reassigned by this
proposal.
