#!/usr/bin/env bash
# Set up the try lodge as an app of your own lodge. Run it once, from a checkout of this branch:
#   bash try-app/setup.sh <keeper-wolt> <your lodge's data folder, e.g. ~/.woltspace/wolts>
# It builds the try lodge (its own image, container and data) and writes apps/try-910. Needs Docker, git and npm,
# and a lodge that runs on the computer itself (not inside a container).
set -euo pipefail
keeper=${1:?usage: setup.sh <keeper-wolt> <data folder>}; wolts=${2:?usage: setup.sh <keeper-wolt> <data folder>}
src=$(cd "$(dirname "$0")/.." && pwd)
app=$wolts/apps/try-910
[ -d "$wolts/apps" ] || mkdir -p "$wolts/apps"
[ -e "$app" ] && { echo "$app is already there" >&2; exit 1; }
cd "$src"
(cd lodge && npm ci && npm run build)
tar --exclude=node_modules --exclude=./.git -cf - . |
  docker build -f container/Dockerfile -t woltspace-try --build-arg USE_LOCAL=true --build-arg WOLTSPACE_ENGINES=claude -
mkdir -p "$app/data/.claude"
docker create --name woltspace-try \
  -e HOST_UID="$(id -u)" -e HOST_GID="$(id -g)" -e WOLTSPACE_WOLT_NAME=pip -e WOLTSPACE_PUBLIC_TUNNEL=false \
  -e ENABLE_TELEGRAM_BOT=false -e ENABLE_SLACK_BOT=false -e WOLTSPACE_ALLOWED_HOSTS=localhost:7798 \
  -v "$app/data:/workspace/wolts" -v "$app/data/.claude:/home/node/.claude" \
  -p 127.0.0.1:7798:7777 --memory 4g woltspace-try >/dev/null
cp try-app/relay.py try-app/start.sh "$app/"
: > "$app/origins"
cat > "$app/woltspace.json" <<EOF
{
  "name": "try-910",
  "description": "PR 910 in a lodge of its own, to try",
  "stack": "python",
  "port": 4910,
  "start": "bash start.sh",
  "keeper": "$keeper",
  "public": false
}
EOF
echo "Ready. Now:"
echo "  1. woltspace app access try-910      (shows the app's address, or what is missing)"
echo "  2. put that address, e.g. https://try-910.example.com, on a line of $app/origins"
echo "  3. woltspace app start try-910, open the address, open the terminal there and /login"
