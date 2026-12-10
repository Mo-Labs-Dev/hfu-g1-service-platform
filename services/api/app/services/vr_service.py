"""VR teleop (HTC Vive Focus 3) as seen from Studio.

The teleop program itself (hfu_teleop.py in ~/xr_teleoperate/teleop, conda env "tv") runs outside Studio:
  * DRY RUN can be started / stopped here (user service g1-vr-dry). Nothing goes to G1 in a dry run.
  * REAL G1 is started only in a terminal (`python hfu_teleop.py --real`, with its checklist).
    Studio shows its status and can always QUIT it (q) - it never starts real following.
Information only - the remote's stop is the safety function.
"""
from __future__ import annotations

import csv
import io
import json
import os
import subprocess
import threading
import time
import urllib.error
import urllib.request

XR_URL = os.environ.get("HFU_XR_URL", "http://127.0.0.1:8020").rstrip("/")
UNIT = "g1-vr-dry.service"
LOG_DIR = os.path.expanduser(os.environ.get("HFU_XR_LOG_DIR", "~/xr_teleoperate/teleop/logs"))

_busy = threading.Lock()
_note = {"text": "", "t": 0.0}


def _say(text: str):
    _note.update(text=text, t=time.time())


def _get(path: str, timeout: float = 1.0) -> dict | None:
    try:
        with urllib.request.urlopen(XR_URL + path, timeout=timeout) as r:
            return json.loads(r.read().decode() or "{}")
    except Exception:
        return None


def _post(path: str, body: dict, timeout: float = 2.0) -> tuple[int, dict]:
    req = urllib.request.Request(XR_URL + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as exc:
        try:
            return exc.code, json.loads(exc.read().decode() or "{}")
        except ValueError:
            return exc.code, {}
    except Exception as exc:
        return 0, {"detail": str(exc)}


def _systemctl(*args, timeout: float = 15.0) -> tuple[int, str]:
    try:
        p = subprocess.run(["systemctl", "--user", *args], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=timeout)
        return p.returncode, p.stdout.strip()
    except Exception as exc:
        return 1, str(exc)


def service_state() -> str:
    """active / inactive / activating / failed / missing"""
    code, out = _systemctl("show", UNIT, "-p", "LoadState,ActiveState", "--value", timeout=5)
    lines = out.split()
    if code != 0 or not lines or lines[0] == "not-found":
        return "missing"
    return lines[1] if len(lines) > 1 else "inactive"


def status() -> dict:
    xr = _get("/status")
    svc = service_state()
    if xr and xr.get("teleop"):
        owner = "studio" if svc in ("active", "activating") else "terminal"
    elif svc in ("active", "activating"):
        owner = "starting"
    else:
        owner = None
    return {"running": bool(xr), "owner": owner, "service": svc, "xr": xr or {},
            "note": _note["text"] if time.time() - _note["t"] < 60 else ""}


def start_dry() -> dict:
    """Start the dry run (no commands to G1) and enable following once it is up."""
    if not _busy.acquire(blocking=False):
        raise RuntimeError("busy - try again in a moment")
    try:
        st = status()
        if st["service"] == "missing":
            raise RuntimeError("g1-vr-dry service is not installed (run robot/vr_teleop/install_vr_studio.sh)")
        if st["running"] or st["owner"]:
            raise RuntimeError("VR teleop is already running" + (" in a terminal" if st["owner"] == "terminal" else ""))
        code, out = _systemctl("start", UNIT)
        if code != 0:
            raise RuntimeError(f"could not start: {out[-300:]}")
        _say("starting dry run …")
    finally:
        _busy.release()
    threading.Thread(target=_enable_when_ready, daemon=True).start()
    return status()


def _enable_when_ready(timeout_s: float = 90.0):
    t0 = time.time()
    while time.time() - t0 < timeout_s:
        xr = _get("/status")
        if xr and xr.get("teleop"):
            if xr.get("run_mode") != "dry":
                _say("not a dry run - start following only in the terminal")
                return
            time.sleep(2.0)                        # Unitree's script needs a moment after the key hook
            code, body = _post("/control", {"key": "r"})
            _say("dry run ready - put on the headset" if code == 200 else f"start failed: {body.get('detail')}")
            return
        if service_state() in ("failed", "inactive"):
            _say("dry run stopped while starting - see journalctl --user -u g1-vr-dry")
            return
        time.sleep(1.0)
    _say("dry run did not come up in 90 s")


def stop() -> dict:
    """Quit (q) - arms go home in a real run - then stop the Studio service. Always allowed."""
    code, body = _post("/control", {"key": "q"})
    st = status()
    if st["service"] in ("active", "activating"):
        def later():
            time.sleep(6.0)
            if service_state() in ("active", "activating"):
                _systemctl("stop", UNIT)
            _say("stopped")
        threading.Thread(target=later, daemon=True).start()
        _say("quitting …")
    elif code == 200:
        _say("quit sent to the terminal run")
    else:
        _say(f"nothing to stop ({body.get('detail', 'not running')})")
    return status()


# ------------------------------------------------------------------ session log (written by hfu_teleop_stats.py)
def sessions(n: int = 100) -> list[dict]:
    out = []
    try:
        with open(os.path.join(LOG_DIR, "current.json")) as f:
            cur = json.load(f)
            cur["live"] = True
            out.append(cur)
    except (OSError, ValueError):
        pass
    try:
        with open(os.path.join(LOG_DIR, "hfu_teleop_sessions.jsonl")) as f:
            lines = f.readlines()[-n:]
    except OSError:
        lines = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


CSV_FIELDS = ["id", "mode", "input", "start", "end", "duration_s", "connected_s", "following_s", "following_pct",
              "clamped_s", "clamped_pct_of_following", "rate_limited_s", "engages", "releases", "link_drops",
              "clamp_events", "headset_connects"]


def sessions_csv() -> str:
    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=CSV_FIELDS, extrasaction="ignore")
    w.writeheader()
    for row in sessions(10000):
        if not row.get("live"):
            w.writerow(row)
    return buf.getvalue()
