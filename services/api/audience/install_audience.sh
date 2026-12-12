#!/usr/bin/env bash
# Run ON THE THOR once:  bash install_audience.sh
# Installs cloudflared (ARM64 .deb) if missing and a user service that keeps the secure audience link running.
set -e
DIR=$(cd "$(dirname "$0")" && pwd)
if ! command -v cloudflared >/dev/null; then
  echo "== installing cloudflared (needs sudo once)"
  curl -fL -o /tmp/cloudflared-linux-arm64.deb \
    https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-arm64.deb
  sudo dpkg -i /tmp/cloudflared-linux-arm64.deb
fi
cloudflared --version
chmod +x "$DIR/run_audience.sh"
mkdir -p ~/.config/systemd/user
cat > ~/.config/systemd/user/g1-audience.service <<UNIT
[Unit]
Description=G1 study audience page - secure online link (gateway + Cloudflare quick tunnel)
After=network-online.target

[Service]
ExecStart=$DIR/run_audience.sh
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
UNIT
systemctl --user daemon-reload
systemctl --user enable --now g1-audience.service
echo "== waiting for the link ..."
for i in $(seq 1 30); do
  [ -s "$DIR/../data/audience_url.txt" ] && break
  sleep 1
done
if [ -s "$DIR/../data/audience_url.txt" ]; then
  echo "AUDIENCE LINK: $(cat "$DIR/../data/audience_url.txt")/visit"
  echo -n "check (should print 404 for robot control): "
  curl -s -o /dev/null -w "%{http_code}\n" "$(cat "$DIR/../data/audience_url.txt")/api/study/state"
else
  echo "no link yet - see: journalctl --user -u g1-audience -n 30"
fi
