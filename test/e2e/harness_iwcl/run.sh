#!/usr/bin/env bash
# IWCL end-to-end across Woltspace's open harnesses (opencode, pi, hermes), in a throwaway container.
#
#   test/e2e/harness_iwcl/run.sh <env-file> [core-checkout]
#
# The checkout defaults to the one this script lives in.
# <env-file> holds OPENROUTER_API_KEY=... (passed with --env-file; never printed).
# Env knobs: IWCL_MODEL (openrouter/qwen/qwen4-35b-a3b), IWCL_HARNESSES ("opencode pi hermes"),
#   IWCL_PORT (free port in 18000-18999), IWCL_OUT (data + logs), IWCL_TAG (woltspace-lab:open-harnesses-test),
#   IWCL_SKIP_BUILD=1 (reuse IWCL_TAG), IWCL_KEEP=1 (leave the container up), IWCL_BOOT_TIMEOUT (300),
#   IWCL_SETTLE (60, seconds after boot before sending), IWCL_TIMEOUT (600, for the round trips),
#
# Never touches a real lodge: no host `woltspace`, no localhost:7777, only one bind mount (a new folder).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ENVFILE="${1:?usage: run.sh <env-file> [core-checkout]}"
CORE="$(cd "${2:-$HERE/../../..}" && pwd)"
MODEL="${IWCL_MODEL:-openrouter/qwen/qwen4-35b-a3b}"
read -r -a HARNESSES <<< "${IWCL_HARNESSES:-opencode pi hermes}"
TAG="${IWCL_TAG:-woltspace-lab:open-harnesses-test}"
TEST_TAG="$TAG"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="${IWCL_OUT:-${TMPDIR:-/tmp}/iwcl-test-$STAMP}"
NAME="iwcl-test-lodge-$STAMP"
BOOT_TIMEOUT="${IWCL_BOOT_TIMEOUT:-300}"
SETTLE="${IWCL_SETTLE:-60}"
TIMEOUT="${IWCL_TIMEOUT:-600}"

log() { printf '[iwcl %s] %s\n' "$(date +%H:%M:%S)" "$*" >&2; }
die() { log "FAIL: $*"; exit 1; }

# --- guards: the owner's lodge is never in reach --------------------------------------------------
[ -f "$ENVFILE" ] || die "env file not found: $ENVFILE"
grep -q '^OPENROUTER_API_KEY=.' "$ENVFILE" || die "env file has no OPENROUTER_API_KEY"
REAL="$HOME/.woltspace"
mkdir -p "$OUT"; OUT="$(cd "$OUT" && pwd -P)"
case "$OUT/" in "$REAL"/*|"$HOME/") die "IWCL_OUT must not be inside $REAL or be the home folder" ;; esac
[ -e "$OUT/data" ] && die "$OUT/data exists; give IWCL_OUT a new folder"
mkdir -p "$OUT/data" "$OUT/panes"
DATA="$OUT/data"

port_free() { ! lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1 && ! docker ps --format '{{.Ports}}' | grep -q ":$1->"; }
if [ -z "${IWCL_PORT:-}" ]; then
    for p in $(seq 18700 18999); do port_free "$p" && { IWCL_PORT=$p; break; }; done
fi
PORT="${IWCL_PORT:?no free port in 18700-18999}"
case "$PORT" in 7777) die "port 7777 belongs to the real lodge" ;; esac
port_free "$PORT" || die "port $PORT is taken"

# --- images -----------------------------------------------------------------------------------------
if [ "${IWCL_SKIP_BUILD:-0}" != 1 ]; then
    log "building $TAG from $CORE (USE_LOCAL=true) -> $OUT/build.log"
    docker build -f "$CORE/container/Dockerfile" --build-arg USE_LOCAL=true -t "$TAG" "$CORE" \
        > "$OUT/build.log" 2>&1 || die "image build failed (tail $OUT/build.log)"
fi
log "harness versions: $(docker run --rm --entrypoint sh "$TAG" -c 'echo "opencode $(opencode --version) | pi $(pi --version) | $(hermes --version | head -1)"' 2>&1 | tail -1)"

# --- lodge ------------------------------------------------------------------------------------------
# inbox.enabled + native_hints: mail is hinted through each engine's native path, not a tmux paste.
# conversation_log keeps message bodies so the tokens can be checked after the ack.
cat > "$DATA/woltspace.json" <<'EOF'
{
  "inbox": {"enabled": true, "native_hints": true},
  "conversation_log": {"enabled": true}
}
EOF

cleanup() {
    docker logs "$NAME" > "$OUT/lodge.log" 2>&1 || true
    if [ "${IWCL_KEEP:-0}" = 1 ]; then log "kept container $NAME (remove: docker rm -f $NAME)"
    else docker rm -f "$NAME" >/dev/null 2>&1 || true; log "removed $NAME"; fi
    log "data and logs: $OUT"
}
trap cleanup EXIT

log "starting $NAME on 127.0.0.1:$PORT (data $DATA)"
docker run -d --name "$NAME" --label iwcl-test=1 --env-file "$ENVFILE" \
    -e WOLTSPACE_WOLTS_DIR=/workspace/wolts -e WOLTSPACE_LODGE_AUTH=0 -e WOLTSPACE_PUBLIC_TUNNEL=false \
    -v "$DATA:/workspace/wolts" -p "127.0.0.1:$PORT:7777" "$TEST_TAG" > /dev/null

dx() { docker exec -i -u node "$NAME" "$@"; }
api() { dx curl -sS -m 30 -X "$1" "http://localhost:7777$2" -H 'Content-Type: application/json' ${3:+-d "$3"}; }
probe() { dx woltspace-python - "$@" < "$HERE/probe.py"; }
py() { uv run --no-project --quiet python3 "$@"; }

for _ in $(seq 1 90); do api GET /health >/dev/null 2>&1 && break; sleep 2; done
api GET /health >/dev/null 2>&1 || die "lodge never answered /health (see $OUT/lodge.log)"
log "lodge up: woltspace $(dx cat /workspace/woltspace/.version 2>/dev/null || echo '?')"

# --- wolts + sessions -------------------------------------------------------------------------------
for h in "${HARNESSES[@]}"; do
    log "creating wolt $h (harness $h, model $MODEL)"
    api POST /sessions/new/create "{\"name\":\"$h\",\"type\":\"otter\",\"harness\":\"$h\",\"model\":\"$MODEL\"}" \
        > "$OUT/create-$h.json"
    py -c 'import json,sys; d=json.load(open(sys.argv[1])); sys.exit(0 if d.get("name") else 1)' "$OUT/create-$h.json" \
        || { log "create $h failed: $(head -c 400 "$OUT/create-$h.json")"; }
done
date +%s > "$OUT/t_create"

log "waiting up to ${BOOT_TIMEOUT}s for each session: running, native ready, boot prompt delivered"
deadline=$(( $(date +%s) + BOOT_TIMEOUT ))
: > "$OUT/boot.jsonl"
while :; do
    probe sessions > "$OUT/sessions.json" 2>>"$OUT/probe.err" || true
    if py "$HERE/analyze.py" boot "$OUT" "${HARNESSES[@]}"; then break; fi
    [ "$(date +%s)" -ge "$deadline" ] && { log "boot timeout; continuing to collect what happened"; break; }
    sleep 3
done
snap() {  # pane snapshots, named by phase
    for row in $(py "$HERE/analyze.py" panes "$OUT"); do
        dx tmux capture-pane -p -J -S -200 -t "${row#*=}" > "$OUT/panes/${row%%=*}-$1.txt" 2>/dev/null || true
    done
}
snap boot

log "settling ${SETTLE}s so the boot turns can finish"
sleep "$SETTLE"
snap settled

# --- IWCL round trips -------------------------------------------------------------------------------
# The tester asks each wolt to IWCL the next one a token: opencode->pi, pi->hermes, hermes->opencode.
n=${#HARNESSES[@]}
: > "$OUT/sends.tsv"
for i in "${!HARNESSES[@]}"; do
    h=${HARNESSES[$i]}; to=${HARNESSES[$(( (i + 1) % n ))]}; token="IWCL-OK-$h"
    msg="This is an automated IWCL test. Using IWCL (your woltspace-iwcl skill), send the wolt named \`$to\` a message whose whole body is exactly: $token
Run: woltspace session send $to with that body on stdin (single-quoted heredoc). Do not reply to me and do nothing else."
    log "tester -> $h: ask to send $token to $to"
    printf '%s\n' "$msg" | dx woltspace session send "$h" --from iwcl-tester > "$OUT/send-$h.out" 2>&1 \
        || log "send to $h exited non-zero: $(head -c 300 "$OUT/send-$h.out")"
    printf '%s\t%s\t%s\t%s\n' "$h" "$to" "$token" "$(date +%s)" >> "$OUT/sends.tsv"
done

log "waiting up to ${TIMEOUT}s for every message to be delivered and acknowledged"
deadline=$(( $(date +%s) + TIMEOUT ))
while :; do
    probe mail > "$OUT/mail.json" 2>>"$OUT/probe.err" || true
    if py "$HERE/analyze.py" done "$OUT" "${HARNESSES[@]}"; then break; fi
    [ "$(date +%s)" -ge "$deadline" ] && { log "round-trip timeout"; break; }
    sleep 5
done
sleep 5
probe mail > "$OUT/mail.json" 2>>"$OUT/probe.err" || true
probe sessions > "$OUT/sessions.json" 2>>"$OUT/probe.err" || true
snap final
docker logs "$NAME" > "$OUT/lodge.log" 2>&1 || true
py "$HERE/analyze.py" table "$OUT" "${HARNESSES[@]}" | tee "$OUT/result.txt"
grep -q '^RESULT: PASS' "$OUT/result.txt"
