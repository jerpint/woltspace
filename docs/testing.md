# Test and package checks

CI runs focused release checks on Python 3.11 and 3.13 with Node 22, the Node
suite, and Python/npm package builds. The full historical suite is being
refactored and is not currently a release gate. Package verification compares
bundled Python modules, platform skills, shared-skill documentation and TUI
JavaScript with the checkout, checks the notify executable in both Python
artifacts, and checks Python/TUI runtime versions against both Docker pins.
These checks do not publish packages or exercise authenticated agents.

For checkout tests, install Python and both Node dependency sets:

```sh
python -m pip install '.[test]'
npm ci
npm ci --prefix tui
export PYTHONPATH="$PWD:$PWD/src:$PWD/container/lib"
export WOLTSPACE_DIR="$PWD"
python -m pytest -q test/test_release_workflow.py test/test_lodge_skills.py test/test_skills_sync.py \
  test/test_session_target_api.py test/test_execution_policy.py \
  test/test_auto_grants_cli.py test/test_lodge_grants.py test/test_wolf_runs.py \
  test/test_iwcl_cli.py test/test_native_cli_shadowing.py test/test_cli_lore.py test/test_wolf_cli.py \
  test/test_notify_cli.py test/test_dig_cli.py test/test_update_cli.py test/test_native_session_cli.py \
  test/test_backup.py test/test_inbox.py test/test_inbox_api.py test/test_inbox_core_independent.py \
  test/test_inbox_wake.py test/test_inbox_paste.py test/test_inbox_review_fixes.py test/test_inbox_flow.py test/test_inbox_flow_independent.py \
  test/test_inbox_stop_independent.py test/test_inbox_rearm_order_independent.py \
  test/test_inbox_unknown_independent.py test/test_inbox_summary.py test/test_native_adapters.py \
  test/test_iwcl_inbox.py test/test_chat_lodge_inbox.py test/test_inbox_notice.py \
  test/test_restore_guard.py test/test_restore_guard_independent.py \
  test/test_native_doctor.py \
  test/test_outbox.py test/test_notification_types.py test/test_notify_file_core.py \
  test/test_notify_file_telegram.py test/test_notify_file_route.py \
  test/test_closed_loop.py::TestRegressions::test_notify_footer_appended \
  test/test_closed_loop.py::TestRegressions::test_notify_script_executable \
  test/test_closed_loop.py::TestRegressions::test_den_reply_footer_consistent \
  test/test_native_resilience.py \
  test/test_native_surfaces.py test/test_telegram_loop.py \
  test/test_notify_file_slack.py test/test_telegram_reply_caption.py \
  test/test_input_ready.py test/test_telegram_spawn_with_message.py \
  test/test_boot_context_cap.py \
  test/test_wolts.py::TestCredentials
npm test
```

Run as an ordinary user so permission tests can exercise unreadable files. Git
metadata is required by the tracked-source environment scans. `tmux` enables
local process integration checks. Source/API fixtures must explicitly select
host or external isolation, use temporary data and authentication paths, and
stub external processes or HTTP calls unless that behavior is the test subject.
Site and onboarding probes disable the public tunnel; tunnel configuration and
process behavior have separate tests.

## Keep tests away from a real lodge

Clearing `WOLTSPACE_*` variables does not isolate a run. Without
`WOLTSPACE_WOLTS_DIR`, the data root falls back to `~/.woltspace/wolts`, which
is the default lodge. A test or trial build that opens `lodge.db` there runs
its migrations on real data. A breaking migration raises `meta.min_schema`,
and the installed build then refuses to start.

- Give every run its own `HOME` and `WOLTSPACE_WOLTS_DIR` under a temporary
  directory, and confirm them with `woltspace paths` before running anything.
- Run unreleased branches, migrations and trial installs in a container whose
  only data mount is a throwaway folder. Never mount the real `wolts_dir`.
- Never let two builds with different migrations use the same data root.
- Afterwards, check the real lodge read-only:
  `sqlite3 "file:<wolts_dir>/.space/lodge.db?mode=ro" "SELECT value FROM meta WHERE key='min_schema'"`.
  It must be unchanged.

The livereload subprocess probe explicitly closes its websocket and waits for
the ASGI handler to finish before leaving TestClient's websocket context.
TestClient otherwise cancels that handler immediately after sending the
disconnect, which can leave a native file-watch worker running at interpreter
exit. The probe still requires a clean subprocess exit; it does not bypass
shutdown. This exercises graceful disconnect, not forced server cancellation.

The historical suite can be investigated with `python -m pytest test -q` in an
isolated checkout/environment. Some groups depend on a running lodge, Telegram
configuration, or authenticated agents. Existing `requires_*` markers and
explicit live-send/real-spawn opt-ins guard those groups. Do not enable those
opt-ins against personal services for an ordinary CI run. The clean-environment
baseline and targeted checks are different claims: a successful focused run
does not establish that the full suite or live agent flows passed.

CI selects the repaired source-contract cases from `test_closed_loop.py` and the
credential fixture group from `test_wolts.py`. Other closed-loop cases still
assume a writable deployed `/workspace/wolts` environment. The full wolts file
also has a pre-existing assertion that a raccoon resolves to literal `opus`,
which disagrees with the current model catalog in observed runs. Those groups
remain part of the parked historical suite; expanding the focused selection
requires resolving those environment and model assumptions first.

## Open harnesses end to end

`test/e2e/harness_iwcl/` builds this checkout's image and runs OpenCode, Pi
and Hermes wolts in a throwaway container lodge. They pass tokens to each
other over IWCL, on their native inbox paths. Run it when bumping a harness
version or changing how sessions start or receive mail. It needs Docker and
an OpenRouter key; see its README.
