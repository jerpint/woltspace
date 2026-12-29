#!/usr/bin/env bash
# Started by your lodge. Wakes the try lodge, then stands between it and the app's address.
# Stopping the app stops the go-between; `docker stop woltspace-try` stops the try lodge.
set -euo pipefail
cd "$(dirname "$0")"
docker start woltspace-try >/dev/null
exec python3 -I relay.py
