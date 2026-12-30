#!/usr/bin/env bash
# Pass the checkout of woltspace/shellphone #169. Copy only the Worker sources.
set -euo pipefail
src=${1:?Supply the path to the Shellphone checkout}
root=$(cd "$(dirname "$0")/.." && pwd)
id=$(docker run --rm -d -w /tmp/host -e CI=true -e WRANGLER_SEND_METRICS=false node:22 sleep 600)
trap 'docker stop -t 1 "$id" >/dev/null' EXIT
docker exec "$id" mkdir /worker
for file in worker.js join.html wrangler.jsonc; do
  docker cp "$src/cloud/$file" "$id:/worker/"
done
docker cp "$src/tests/cloud/start.sh" "$id:/start.sh"
docker cp "$root/container/connectors/phone/shellphones.py" "$id:/tmp/host/"
docker cp "$root/test/shellphones_trial.py" "$id:/tmp/host/"
docker exec "$id" npm install --ignore-scripts --no-audit --no-fund wrangler@4.61.0 @durable-streams/server-cloudflare@0.1.1
docker exec "$id" bash /start.sh
docker exec "$id" bash -ec '
  openssl s_client -connect 127.0.0.1:8787 </dev/null 2>/dev/null | openssl x509 >/tmp/public.pem
  SSL_CERT_FILE=/tmp/public.pem python3 shellphones_trial.py
'
