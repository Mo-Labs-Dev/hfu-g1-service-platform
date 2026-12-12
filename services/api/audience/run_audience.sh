#!/usr/bin/env bash
# Secure online link for the study's audience page: gateway (127.0.0.1:8030) + Cloudflare quick tunnel (https).
# The tunnel reaches ONLY the gateway, and the gateway passes only the audience page through (see audience_gateway.py).
# The random https address is written to data/audience_url.txt -> Robo Studio puts it into the QR code.
DIR=$(cd "$(dirname "$0")" && pwd)
API=$(dirname "$DIR")
URLFILE="$API/data/audience_url.txt"
mkdir -p "$API/data"
rm -f "$URLFILE"
python3 "$DIR/audience_gateway.py" &
GW=$!
trap 'rm -f "$URLFILE"; kill $GW 2>/dev/null' EXIT INT TERM
command -v cloudflared >/dev/null || { echo "cloudflared is not installed - run install_audience.sh"; exit 1; }
cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8030 2>&1 | while IFS= read -r line; do
  echo "$line"
  url=$(printf '%s' "$line" | grep -o 'https://[a-z0-9-]*\.trycloudflare\.com' | head -1)
  if [ -n "$url" ]; then
    printf '%s\n' "$url" > "$URLFILE.tmp" && mv "$URLFILE.tmp" "$URLFILE"
    echo "AUDIENCE LINK: $url/visit"
  fi
done
