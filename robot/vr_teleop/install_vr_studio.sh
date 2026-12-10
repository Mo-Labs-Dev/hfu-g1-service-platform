#!/usr/bin/env bash
# VR teleop update: copies our files into ~/xr_teleoperate/teleop and installs the Studio dry-run service.
# Run on the Thor from this folder, in a normal terminal (conda available):   ./install_vr_studio.sh
set -euo pipefail
SRC="$(cd "$(dirname "$0")" && pwd)"
DST="$HOME/xr_teleoperate/teleop"
[ -f "$DST/teleop_hand_and_arm.py" ] || { echo "FAIL: $DST/teleop_hand_and_arm.py not found"; exit 1; }

# 1) files
BK="$DST/hfu_backup_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BK"
for f in hfu_teleop.py hfu_televuer.py hfu_xr_server.py hfu_xr_page.html hfu_teleop_stats.py; do
  [ -f "$DST/$f" ] && cp "$DST/$f" "$BK/"
  if [ "$SRC" != "$DST" ]; then cp "$SRC/$f" "$DST/$f"; fi
  echo "ok   $f"
done
mkdir -p "$DST/logs"

# 2) python of the conda env "tv"
PY=""
if [ "${CONDA_DEFAULT_ENV:-}" = "tv" ] && [ -x "${CONDA_PREFIX:-}/bin/python" ]; then PY="$CONDA_PREFIX/bin/python"; fi
if [ -z "$PY" ] && command -v "${CONDA_EXE:-conda}" >/dev/null 2>&1; then
  PY=$("${CONDA_EXE:-conda}" run -n tv python -c 'import sys; print(sys.executable)' 2>/dev/null | tail -1 || true)
fi
for c in "$HOME"/miniconda3/envs/tv/bin/python "$HOME"/anaconda3/envs/tv/bin/python "$HOME"/miniforge3/envs/tv/bin/python; do
  [ -z "$PY" ] && [ -x "$c" ] && PY="$c"
done
[ -n "$PY" ] && [ -x "$PY" ] || { echo "FAIL: conda env 'tv' not found"; exit 1; }
echo "ok   python $PY"
"$PY" -c "import aiohttp, sshkeyboard" || { echo "FAIL: aiohttp / sshkeyboard missing in env tv"; exit 1; }

# 3) Studio dry-run service (started only from Studio; never REAL)
mkdir -p "$HOME/.config/systemd/user"
cat > "$HOME/.config/systemd/user/g1-vr-dry.service" <<UNIT
[Unit]
Description=G1 VR teleop - DRY RUN for Robo Studio (nothing is sent to G1)

[Service]
WorkingDirectory=%h/xr_teleoperate/teleop
Environment=PYTHONUNBUFFERED=1
Environment=PATH=$(dirname "$PY"):/usr/local/bin:/usr/bin:/bin
ExecStart=$PY hfu_teleop.py --dry
KillSignal=SIGINT
TimeoutStopSec=10
Restart=no
UNIT
systemctl --user daemon-reload
echo "ok   service g1-vr-dry (Studio > Robots > VR Teleop starts it; not started at boot)"
echo
echo "REAL G1 stays terminal-only:  cd $DST && conda activate tv && python hfu_teleop.py --real"
