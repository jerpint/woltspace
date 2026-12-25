#!/bin/bash
# Run the woltspace test suite.
#
# Usage:
#   ./test/run-tests.sh              # all tests
#   ./test/run-tests.sh unit          # pure-Python tests only (no server/tmux needed)
#   ./test/run-tests.sh integration   # requires running server + tmux
#   ./test/run-tests.sh closed-loop   # full chain: telegram + server + tmux + registry
#   ./test/run-tests.sh agent         # haiku in the loop (costs API tokens)
#   ./test/run-tests.sh live          # requires TELEGRAM_BOT_TOKEN (hits real API)
#   ./test/run-tests.sh -k "pattern"  # pass any pytest args
#
# Environment:
#   TELEGRAM_BOT_TOKEN  — set to run live Telegram API tests
#   TEST_CHAT_ID        — dedicated test group; required by the opt-in tier. Never
#                         discovered from the registry: a test that would message a
#                         real person skips unless you name the chat yourself.
#   WOLTSPACE_TEST_REAL_SPAWN=1 — let tests boot real agent processes
#   WOLTSPACE_TEST_LIVE_SEND=1  — let tests send real Telegram messages
#   Server on :7777     — required for integration tests (auto-skipped if down)
#   TEST_VERBOSE=1      — post every test result to test group (default: on)
#   TEST_VERBOSE=0      — summary only

set -eo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
WOLTSPACE_DIR="$(dirname "$SCRIPT_DIR")"

cd "$WOLTSPACE_DIR"

# Non-eval .env key reader (last matching KEY=value wins; never sources).
_env_file_value() {
  local file="$1" key="$2" line value="" found="" first=1
  if [ -r "$file" ]; then
    while IFS= read -r line || [ -n "$line" ]; do
      line="${line%$'\r'}"
      if [ "$first" = 1 ]; then
        line="${line#$'\xef\xbb\xbf'}"
        first=0
      fi
      line="${line#"${line%%[![:space:]]*}"}"
      case "$line" in
        "${key}="*)
          found=1
          value="${line#*=}"
          ;;
      esac
    done < "$file"
  fi
  if [ -n "$found" ]; then
    case "$value" in
      \"*\") value="${value#\"}"; value="${value%\"}" ;;
      \'*\') value="${value#\'}"; value="${value%\'}" ;;
    esac
    printf '%s' "$value"
    return 0
  fi
  return 1
}

TIER="${1:-all}"

# Load only named test keys from .env when opted into non-unit tiers; never source.
WOLTS_DIR="${WOLTSPACE_WOLTS_DIR:-${WOLTS_DIR:-/workspace/wolts}}"
if [ "$TIER" != "unit" ] && [ -r "$WOLTS_DIR/.env" ]; then
  for _key in TELEGRAM_BOT_TOKEN TEST_CHAT_ID OPENROUTER_API_KEY ANTHROPIC_API_KEY OPENAI_API_KEY; do
    if [ -z "${!_key:-}" ]; then
      if _val="$(_env_file_value "$WOLTS_DIR/.env" "$_key")"; then
        export "$_key=$_val"
      fi
    fi
  done
  unset _key _val
fi

# Ensure deps — the test extra of the root project owns pytest and the bot
# libraries the adapters import.
uv sync --quiet --extra test --project "$WOLTSPACE_DIR"

# ---------------------------------------------------------------------------
# Telegram test group notifications
# ---------------------------------------------------------------------------
TEST_VERBOSE="${TEST_VERBOSE:-1}"

_tg_send() {
  local msg="$1"
  if [ -z "$TEST_CHAT_ID" ] || [ -z "$TELEGRAM_BOT_TOKEN" ]; then
    return 0
  fi
  # Escape JSON special chars
  msg=$(printf '%s' "$msg" | python3 -c 'import sys,json; print(json.dumps(sys.stdin.read())[1:-1])')
  printf 'url = "https://api.telegram.org/bot%s/sendMessage"\n' "$TELEGRAM_BOT_TOKEN" | \
    curl -s --config - -X POST \
      -H "Content-Type: application/json" \
      -d "{\"chat_id\": \"${TEST_CHAT_ID}\", \"text\": \"${msg}\"}" > /dev/null 2>&1 || true
}

_run_tests() {
  local tier="$1"; shift
  local OUTPUT RC
  OUTPUT=$("$@" 2>&1) && RC=0 || RC=$?
  echo "$OUTPUT"

  if [ "$TEST_VERBOSE" = "1" ] && [ -n "$TEST_CHAT_ID" ] && [ -n "$TELEGRAM_BOT_TOKEN" ]; then
    # Send individual test results
    local test_lines
    test_lines=$(echo "$OUTPUT" | grep -E "^test/.*PASSED|^test/.*FAILED|^test/.*SKIPPED|^test/.*ERROR")
    if [ -n "$test_lines" ]; then
      # Build a single message with all results
      local msg="🧪 ${tier} tests:"$'\n'
      while IFS= read -r line; do
        if echo "$line" | grep -q "PASSED"; then
          msg+="  ✅ $(echo "$line" | sed 's/ PASSED.*//')"$'\n'
        elif echo "$line" | grep -q "FAILED"; then
          msg+="  ❌ $(echo "$line" | sed 's/ FAILED.*//')"$'\n'
        elif echo "$line" | grep -q "SKIPPED"; then
          msg+="  ⏭️ $(echo "$line" | sed 's/ SKIPPED.*//')"$'\n'
        elif echo "$line" | grep -q "ERROR"; then
          msg+="  💥 $(echo "$line" | sed 's/ ERROR.*//')"$'\n'
        fi
      done <<< "$test_lines"
      local summary
      summary=$(echo "$OUTPUT" | grep -E "=.*(passed|failed|error)" | tail -1)
      local emoji="✅"
      [ "$RC" != "0" ] && emoji="❌"
      msg+="${emoji} ${summary}"
      _tg_send "$msg"
    fi
  else
    # Summary only
    local summary
    summary=$(echo "$OUTPUT" | grep -E "passed|failed|error" | tail -1)
    local emoji="✅"
    [ "$RC" != "0" ] && emoji="❌"
    _tg_send "${emoji} ${tier} tests: ${summary}"
  fi

  return $RC
}

# Route to test tier
case "$TIER" in
  unit)
    echo "=== Unit tests (no external deps) ==="
    _run_tests "unit" uv run --extra test --project "$WOLTSPACE_DIR" pytest test/test_bot_core.py test/test_session_lifecycle.py::TestSessionRegistry test/test_woltspace_apps.py test/test_wolf.py test/test_trust_dir.py -k "Unit" -v "${@:2}"
    ;;
  integration)
    echo "=== Integration tests (requires server + tmux) ==="
    export WOLTSPACE_WOLTS_DIR="$WOLTS_DIR"
    export WOLTSPACE_TEST_ALLOW_LIVE=1
    export WOLTSPACE_TEST_SERVER=1
    _run_tests "integration" uv run --extra test --project "$WOLTSPACE_DIR" pytest test/test_server_health.py test/test_session_lifecycle.py test/test_telegram_loop.py::TestNotifyRoundTrip -v "${@:2}"
    ;;
  closed-loop)
    echo "=== Closed-loop tests (full chain: telegram + server + tmux + registry) ==="
    export WOLTSPACE_WOLTS_DIR="$WOLTS_DIR"
    export WOLTSPACE_TEST_ALLOW_LIVE=1
    export WOLTSPACE_TEST_SERVER=1
    _run_tests "closed-loop" uv run --extra test --project "$WOLTSPACE_DIR" pytest test/test_closed_loop.py -v "${@:2}"
    ;;
  agent)
    echo "=== Agent loop tests (haiku in the loop — costs API tokens) ==="
    echo "  decision: mocked tools, ~\$0.01/test"
    echo "  scenario: multi-turn convos, ~\$0.05/test"
    echo "  live: real sessions spawned, ~\$0.50/test"
    _run_tests "agent" uv run --extra test --project "$WOLTSPACE_DIR" pytest test/test_agent_loop.py -v "${@:2}"
    ;;
  live)
    echo "=== Live tests (requires TELEGRAM_BOT_TOKEN) ==="
    _run_tests "live" uv run --extra test --project "$WOLTSPACE_DIR" pytest test/test_telegram_loop.py::TestTelegramAPI -v "${@:2}"
    ;;
  opt-in)
    # The seams nothing else covers: a real agent spawn, a real Telegram
    # round-trip, real revival. Skipped by default because they boot agent
    # processes and message a real chat — not because they are optional.
    # Run this before every release.
    echo "=== Opt-in integration probes (real spawns + real Telegram sends) ==="
    if [ -z "${TEST_CHAT_ID:-}" ]; then
      echo "  ✗ TEST_CHAT_ID not set — point it at your dedicated test group, never a real chat"
      exit 1
    fi
    if [ -z "${TELEGRAM_BOT_TOKEN:-}" ]; then
      echo "  ✗ TELEGRAM_BOT_TOKEN not set"
      exit 1
    fi
    echo "  chat: $TEST_CHAT_ID — every message lands here"
    echo "  wolt: test-shadow — created and removed per test; no real wolt is touched"
    export WOLTSPACE_WOLTS_DIR="$WOLTS_DIR"
    export WOLTSPACE_TEST_ALLOW_LIVE=1
    export WOLTSPACE_TEST_SERVER=1
    export WOLTSPACE_TEST_REAL_SPAWN=1
    export WOLTSPACE_TEST_LIVE_SEND=1  # also unlocks the live getUpdates probes
    _run_tests "opt-in" uv run --extra test --project "$WOLTSPACE_DIR" pytest \
      test/test_server_health.py test/test_closed_loop.py test/test_telegram_loop.py \
      -v "${@:2}"
    ;;
  all)
    echo "=== Full test suite ==="
    _run_tests "all" uv run --extra test --project "$WOLTSPACE_DIR" pytest test/ -v "${@:2}"
    ;;
  *)
    # Pass everything as pytest args
    _run_tests "custom" uv run --extra test --project "$WOLTSPACE_DIR" pytest test/ -v "$@"
    ;;
esac
