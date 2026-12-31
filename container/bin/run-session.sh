#!/usr/bin/env bash
# Single runtime wrapper for agent sessions — fresh spawns AND resumes.
#
# Usage:
#   run-session.sh <session-name> [--prompt-key <key> | prompt]            fresh spawn
#   run-session.sh <session-name> --resume [--prompt-key <key> | prompt]   resume
#
# The session must already exist in the registry (start_session creates it).
# Everything else — wolt, dir, model, harness, adapter routing — is read from
# the registry. The agent command itself comes from `session-reg prepare`,
# the only place harness CLI syntax lives. Lifecycle (exit code, viewport
# reset) is closed out here for both modes.

set -euo pipefail

# Log session startup for debugging — capture errors if the session dies instantly
WOLTSPACE_WOLTS_ROOT="${WOLTSPACE_WOLTS_DIR:-${WOLTS_DIR:-/workspace/wolts}}"
SESSION_LOG="$WOLTSPACE_WOLTS_ROOT/.space/logs/session-boot.log"
mkdir -p "$(dirname "$SESSION_LOG")"
exec 2> >(tee -a "$SESSION_LOG" >&2)

SESSION_NAME="$1"
shift
MODE="spawn"
if [ "${1:-}" = "--resume" ]; then
    MODE="resume"
    shift
fi
PROMPT_KEY=""
PROMPT=""
if [ "${1:-}" = "--prompt-key" ]; then
    PROMPT_KEY="${2:-}"
    if [ -z "$PROMPT_KEY" ]; then
        echo "run-session.sh: --prompt-key requires a key" >&2
        exit 1
    fi
    # A boot that stops before `prepare` has read the prompt must not leave it behind.
    trap 'rm -f -- "$WOLTSPACE_WOLTS_ROOT/.space/.cache/launch-prompts/${PROMPT_KEY##*/}.prompt"' EXIT
else
    # Legacy positional prompt: a server still running pre-update code may invoke this script during an update.
    PROMPT="${1:-}"
fi

echo "[$(date -Iseconds)] $MODE session: $SESSION_NAME" >> "$SESSION_LOG"

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
SESSION_REG="$SCRIPT_DIR/session-reg"

WORK_DIR=$($SESSION_REG get-field "$SESSION_NAME" dir 2>/dev/null || echo "")
WOLT=$($SESSION_REG get-field "$SESSION_NAME" wolt 2>/dev/null || echo "")

if [ -n "$WORK_DIR" ]; then
    cd "$WORK_DIR"
fi
# Both spellings of every renamed variable. The platform reads the
# WOLTSPACE_* names; skills and tools written against the old ones keep
# working until 1.0. See docs/environment.md.
export WOLTSPACE_WOLT_SESSION="$SESSION_NAME"
export WOLT_SESSION="$SESSION_NAME"
if [ -n "$WOLT" ]; then
    export WOLTSPACE_WOLT_NAME="$WOLT"
    export WOLT_NAME="$WOLT"
    export WOLTSPACE_WOLT_HOME="$WOLTSPACE_WOLTS_ROOT/$WOLT"
fi
export WOLTSPACE_WORKDIR="$WORK_DIR"

# The lodge inbox's reader for this session (none while the inbox is off):
# only in this process's environment, never argv, logs or a trace. A grant
# that fails stops the launch, its fixed code in the boot log: the session's
# earlier readers stay unrevoked.
{ set +x; } 2>/dev/null
WOLTSPACE_INBOX_TOKEN=$($SESSION_REG inbox-grant "$SESSION_NAME")
if [ -n "$WOLTSPACE_INBOX_TOKEN" ]; then export WOLTSPACE_INBOX_TOKEN; else unset WOLTSPACE_INBOX_TOKEN; fi

# Build the agent command. On spawn this also stamps harness_session_id
# (used later for --resume) and a title into the registry.
if [ -n "$PROMPT_KEY" ]; then
    CMD=$($SESSION_REG prepare "$SESSION_NAME" "$MODE" --prompt-key "$PROMPT_KEY")
    trap - EXIT
else
    CMD=$($SESSION_REG prepare "$SESSION_NAME" "$MODE" "$PROMPT")
fi

# Some harnesses (codex) assign their own session id — poll for it in the
# background and stamp the registry so resume works. Immediate no-op for
# harnesses with preset ids (claude).
if [ "$MODE" = "spawn" ]; then
    ($SESSION_REG discover-id "$SESSION_NAME" > /dev/null 2>&1 &)
fi

# Harnesses that can't take the boot prompt on the CLI (opencode: --prompt
# races model resolution and a leading "/" strands in the command palette)
# get it pasted in once the TUI paints. `prepare` above stamped it as
# pending_boot_prompt — immediate no-op for everyone else. Both modes:
# a dead-tmux resume delivers its prompt this way too. Logged (not /dev/null)
# so a "TUI never painted, prompt still pending" timeout is observable.
(echo "[$(date -Iseconds)] deliver-prompt $SESSION_NAME: $($SESSION_REG deliver-prompt "$SESSION_NAME" 2>&1)" >> "$SESSION_LOG" 2>&1 &)

# Run the agent — capture exit code
EXIT_CODE=0
eval "$CMD" || EXIT_CODE=$?

# Update registry with final status
$SESSION_REG finish "$SESSION_NAME" "$EXIT_CODE" > /dev/null 2>&1 || true

# Reset viewport to placeholder so it doesn't show "not found" for dead content
$SESSION_REG update "$SESSION_NAME" "viewport_url=/placeholder.html" > /dev/null 2>&1 || true
