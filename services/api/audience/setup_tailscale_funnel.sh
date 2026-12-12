#!/usr/bin/env bash
# Fixed public https address for the visitor pages (permanent QR code), with Tailscale Funnel.
#   cd ~/Documents/Projekte/hfu-g1-studio/services/api && ./audience/setup_tailscale_funnel.sh
# Only the audience gateway (127.0.0.1:8030 -> /lab, /visit and their data paths) is published -
# never Studio or the robot's API. Undo: sudo tailscale funnel --https=443 off
set -euo pipefail
cd "$(dirname "$0")/.."
PORT=8030

if ! command -v tailscale >/dev/null; then
  echo "== installing Tailscale (official script) =="
  curl -fsSL https://tailscale.com/install.sh | sh
fi
if ! tailscale status >/dev/null 2>&1; then
  echo "== log in: open the link that appears, sign in, then come back =="
  sudo tailscale up --hostname=g1-lab
fi
curl -fs -o /dev/null "http://127.0.0.1:$PORT/lab" || { echo "FAIL: audience gateway on :$PORT not running (systemctl --user start g1-audience)"; exit 1; }

echo "== publishing the gateway with Funnel =="
echo "   (first time: Tailscale may print a link to allow Funnel / HTTPS for this tailnet - open it, allow, run again)"
sudo tailscale funnel --bg "$PORT"

NAME=$(tailscale status --json | python3 -c 'import json,sys; print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')
URL="https://$NAME"
mkdir -p data
echo "$URL" > data/public_url.txt
echo "== checking $URL/lab =="
for i in 1 2 3 4 5 6; do
  if curl -fs -o /dev/null "$URL/lab"; then echo "ok   $URL/lab is online"; break; fi
  sleep 5
done
code=$(curl -s -o /dev/null -w "%{http_code}" "$URL/api/robots" || true)
echo "ok   robot API not reachable from outside (HTTP $code, must be 404)"
echo
echo "Fixed address: $URL  -> Studio > Interaction > Visitor page shows the QR code to print."
