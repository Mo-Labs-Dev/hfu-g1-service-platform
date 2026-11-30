"""
Health watchdog - checks every robot service every 5 s, like g1_status.sh but all the time.

States per check: ok / warn / fail / off ("off" = not started on purpose, e.g. guide mode before
G1 stands on HOME).

Self-healing: services that never move the robot (voice, camera, status bridge, vision, telemetry)
are restarted automatically when they stay down (with back-off: max 3 restarts per 30 min each).
Services that can move G1 (teleop, guide / FAST-LIO, point demo) are NEVER restarted automatically -
Studio shows a warning and a button, the operator decides.

Extra sanity check: FAST-LIO can diverge (position -1.7e14 m, seen 23 Nov) - then walking is blocked
until guide mode is restarted with G1 on HOME.
"""
from __future__ import annotations

import math
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor

DAILY_DIR = os.path.expanduser(os.getenv("G1_DAILY_DIR", "~/Documents/Projekte/g1pilot-main/g1_daily"))
CONTAINER = os.getenv("G1_CONTAINER", "g1pilot-dev")
PERIOD_S = 5.0
RESTART_WINDOW_S = 30 * 60
RESTART_MAX = 3
RESTART_GAP_S = 120

# id, label, restart name (G1_ONLY) or None, process pattern to kill first, fails before restart
SERVICES = [
    ("voice", "Voice (speech output)", "voice", "g1_voice_bridge.py", 3),
    ("camera", "Camera bridge", "camera", "g1_camera_bridge.py", 4),
    ("status", "Status bridge", "status", "g1_status_bridge.py", 3),
    ("teleop", "Teleop / walking control", None, None, 0),
    ("vision", "Vision (describe / find)", "vision", "vision_service.py", 24),
    ("telemetry", "Telemetry (battery)", "telemetry", "telemetry_service.py", 3),
    ("pick", "Point demo (arm)", None, None, 0),
    ("mic", "“Hey G1” microphone", None, None, 0),
    ("ollama", "Local AI (Ollama)", None, None, 0),
    ("guide", "Guide / autonomous walking", None, None, 0),
    ("localizer", "Map localization", None, None, 0),
    ("position", "FAST-LIO position", None, None, 0),
    ("nav2", "Nav2 (planner + controller)", None, None, 0),
]
LABELS = {s[0]: s[1] for s in SERVICES}


def _finite_small(v) -> bool:
    try:
        return math.isfinite(float(v)) and abs(float(v)) < 500
    except (TypeError, ValueError):
        return False


def probe() -> tuple[dict, dict]:
    """One round of checks -> ({id: (state, detail)}, robot facts). Pure I/O, no side effects."""
    from app.services import robot_hub
    from app.services.interaction_service import OLLAMA_MODEL, OLLAMA_URL

    def get(url, t=2.0):
        try:
            return robot_hub.get_json(url, timeout=t)
        except Exception:
            return None

    urls = {
        "voice": "http://127.0.0.1:8766/health",
        "camera": "http://127.0.0.1:8770/status",
        "status": "http://127.0.0.1:8767/health",
        "teleop": f"{robot_hub.TELEOP}/api/teleop/status",
        "vision": f"{robot_hub.VISION}/api/vision/health",
        "telemetry": "http://127.0.0.1:8004/api/telemetry",
        "pick": f"{robot_hub.PICK}/api/pick/status",
        "ollama": f"{OLLAMA_URL}/api/tags",
        "guide": f"{robot_hub.GUIDE}/api/guide/status",
        "localizer": f"{robot_hub.LOCALIZER}/api/loc/status",
        "guide_pose": f"{robot_hub.GUIDE}/api/guide/pose",
        "nav2": f"{robot_hub.NAV2}/api/nav2/status",
    }
    with ThreadPoolExecutor(max_workers=len(urls)) as ex:
        res = dict(zip(urls, ex.map(get, urls.values())))

    r: dict[str, tuple[str, str]] = {}
    v = res["voice"]
    r["voice"] = ("ok", "Piper ready") if v and "piper" in str(v.get("engine", "")) else ("fail", "not reachable")
    c = res["camera"]
    r["camera"] = ("fail", "not reachable") if c is None else \
        ("ok", "frames arriving") if c.get("camera_connected") else ("warn", "running, but no camera frames")
    r["status"] = ("ok", "") if res["status"] is not None else ("fail", "not reachable")
    t = res["teleop"]
    if t is None:
        r["teleop"] = ("fail", "not reachable – joystick, Robot Show and walking are off")
    elif t.get("estop"):
        r["teleop"] = ("warn", "E-stop active")
    elif t.get("fsm_id") is None:
        r["teleop"] = ("warn", "robot state unknown (restart teleop after a G1 restart)")
    else:
        r["teleop"] = ("ok", f"FSM {t.get('fsm_id')}" + (" (walking mode)" if t.get("fsm_id") == 500 else ""))
    vi = res["vision"]
    r["vision"] = ("ok", "") if vi and "ok" in str(vi).lower() else ("fail", "not reachable") if vi is None else ("warn", "loading")
    te = res["telemetry"]
    r["telemetry"] = ("ok", f"battery {te.get('soc')} %") if te and te.get("soc") is not None else ("fail", "no battery data")
    p = res["pick"]
    r["pick"] = ("ok", p.get("state", "")) if p else ("fail", "not reachable")
    try:
        from app.services import voice_listener
        lst = voice_listener.get()
        st = lst.state if lst else {}
        if not lst:
            r["mic"] = ("off", "listener not running")
        elif not st.get("enabled"):
            r["mic"] = ("off", "paused in Studio")
        elif st.get("mic") == "ok":
            r["mic"] = ("ok", st.get("model", ""))
        else:
            r["mic"] = ("warn", str(st.get("mic") or "no audio – Unitree app: Wake-up Conversation Mode"))
    except Exception as exc:
        r["mic"] = ("warn", str(exc))
    o = res["ollama"]
    if o is None:
        r["ollama"] = ("fail", "not reachable")
    else:
        names = [m.get("name", "") for m in o.get("models", [])]
        r["ollama"] = ("ok", OLLAMA_MODEL) if any(n.split(":")[0] == OLLAMA_MODEL.split(":")[0] for n in names) \
            else ("warn", f"model {OLLAMA_MODEL} missing")
    g = res["guide"]
    r["guide"] = ("off", "guide mode not started") if g is None else ("ok", g.get("state", ""))
    lo = res["localizer"]
    if lo is None:
        r["localizer"] = ("off", "not started") if g is None else ("fail", "localizer not reachable")
    else:
        q = lo.get("quality")
        fit = lo.get("fitness")
        detail = f"{q}, match {round(fit * 100)} %" if isinstance(fit, (int, float)) else str(q)
        r["localizer"] = ("ok" if q == "good" else "warn" if q in ("weak", "init", "starting") else "fail", detail)
    gp = res["guide_pose"]
    sess = (gp or {}).get("session")
    age = (gp or {}).get("age_s")
    if g is None:
        r["position"] = ("off", "guide mode not started")
    elif not sess:
        r["position"] = ("warn", "no FAST-LIO position yet")
    elif not (_finite_small(sess[0]) and _finite_small(sess[1])):
        r["position"] = ("fail", "FAST-LIO position broken – walk G1 to HOME, restart guide mode")
    elif isinstance(age, (int, float)) and age > 3:
        r["position"] = ("fail", f"FAST-LIO not updating ({age:.0f} s) – restart guide mode")
    else:
        r["position"] = ("ok", f"{float(sess[0]):.2f}, {float(sess[1]):.2f} m from HOME")
    n2 = res["nav2"]
    if n2 is None:
        r["nav2"] = ("off", "not started")
    elif not n2.get("nav2_ready"):
        r["nav2"] = ("warn", "bridge up, Nav2 not ready yet")
    else:
        r["nav2"] = ("ok", ("DRY RUN – G1 stands · " if n2.get("dry_run") else "") + str(n2.get("state", "")))
    robot = {
        "fsm": (t or {}).get("fsm_id"), "estop": bool((t or {}).get("estop")),
        "joystick": bool((t or {}).get("teleop_active")),
        "battery": (te or {}).get("soc"), "guide_state": (g or {}).get("state"),
        "localization": (lo or {}).get("quality"),
    }
    return r, robot


class Watchdog:
    """Keeps state between rounds, decides restarts. probe / restart / emit are injectable for tests."""

    def __init__(self, probe_fn=probe, restart_fn=None, emit=None, clock=time.monotonic,
                 auto_restart=lambda: True, busy=lambda: False):
        self.probe_fn = probe_fn
        self.restart_fn = restart_fn or restart_service
        self.emit = emit or (lambda kind, text, detail="", level="info": None)
        self.clock, self.auto_restart, self.busy = clock, auto_restart, busy
        self.checks: dict[str, dict] = {}
        self.robot: dict = {}
        self.restarts: dict[str, list[float]] = {}
        self.updated = None
        self._lock = threading.RLock()         # re-entrant: never deadlock, even if emit() calls snapshot()
        self._restarting: set[str] = set()

    def tick(self) -> None:
        results, robot = self.probe_fn()
        now = self.clock()
        changes = []
        with self._lock:
            self.robot = robot
            for cid, (state, detail) in results.items():
                c = self.checks.setdefault(cid, {"id": cid, "label": LABELS.get(cid, cid), "state": None,
                                                 "detail": "", "since": now, "fails": 0, "ever_ok": False})
                prev = c["state"]
                c["detail"] = detail
                c["fails"] = c["fails"] + 1 if state == "fail" else 0
                c["ever_ok"] = c["ever_ok"] or state == "ok"
                if state != prev:
                    c["state"], c["since"] = state, now
                    if prev is not None:
                        changes.append((dict(c), prev))
            self.updated = time.strftime("%Y-%m-%dT%H:%M:%S")
        # announce AFTER releasing the lock: emit() reads snapshot(), which takes the lock again
        for c, prev in changes:
            self._announce(c, prev)
        self._maybe_restart(now)

    def _announce(self, c: dict, prev: str) -> None:
        if c["state"] == "fail":
            self.emit("system", f"{c['label']}: problem", c["detail"], "warn")
        elif c["state"] == "ok" and prev in ("fail", "warn"):
            self.emit("system", f"{c['label']}: OK again", c["detail"], "ok")
        elif c["state"] == "warn" and prev == "ok":
            self.emit("system", f"{c['label']}: warning", c["detail"], "warn")

    def _maybe_restart(self, now: float) -> None:
        if not self.auto_restart() or self.busy():
            return
        for cid, _label, name, pattern, need in SERVICES:
            if not name:
                continue
            c = self.checks.get(cid)
            if not c or c["state"] != "fail" or c["fails"] < need or cid in self._restarting:
                continue
            hist = [t for t in self.restarts.get(cid, []) if now - t < RESTART_WINDOW_S]
            self.restarts[cid] = hist
            if len(hist) >= RESTART_MAX or (hist and now - hist[-1] < RESTART_GAP_S):
                continue
            hist.append(now)
            with self._lock:
                c["fails"] = 0
            self._restarting.add(cid)
            self.emit("system", f"Restarting {c['label']} automatically", f"attempt {len(hist)} of {RESTART_MAX}", "warn")

            def run(cid=cid, name=name, pattern=pattern):
                try:
                    ok = self.restart_fn(name, pattern)
                    if not ok:
                        self.emit("system", f"Restart of {LABELS[cid]} failed", "see ~/g1_logs/backend.log", "warn")
                finally:
                    self._restarting.discard(cid)
            threading.Thread(target=run, daemon=True).start()

    def snapshot(self) -> dict:
        with self._lock:
            checks = [dict(self.checks[s[0]], restarts=len(self.restarts.get(s[0], [])),
                           auto=bool(s[2])) for s in SERVICES if s[0] in self.checks]
        states = [c["state"] for c in checks]
        overall = "fail" if "fail" in states else "warn" if "warn" in states else "ok" if checks else "unknown"
        for c in checks:
            c.pop("since", None)
            c.pop("fails", None)
        return {"overall": overall, "checks": checks, "robot": self.robot, "updated": self.updated}

    def state_of(self, cid: str) -> str | None:
        c = self.checks.get(cid)
        return c["state"] if c else None


def restart_service(name: str, pattern: str | None) -> bool:
    """Kill (if running but broken) and start ONE non-motion service via g1_start_all.sh."""
    try:
        if pattern:
            subprocess.run(["docker", "exec", CONTAINER, "pkill", "-TERM", "-f", pattern],
                           timeout=15, capture_output=True)
            time.sleep(2)
        p = subprocess.run(["bash", os.path.join(DAILY_DIR, "g1_start_all.sh")], timeout=120, capture_output=True,
                           text=True, env=dict(os.environ, G1_ONLY=name, TERM="dumb"), stdin=subprocess.DEVNULL)
        print(f"[health] restart {name}: rc={p.returncode} {p.stdout[-300:]}")
        return p.returncode == 0
    except Exception as exc:
        print(f"[health] restart {name} failed: {exc}")
        return False


watchdog: Watchdog | None = None


def get() -> Watchdog | None:
    return watchdog


def start(broadcast=None) -> Watchdog:
    global watchdog
    from app.services import activity_service, system_control as sc

    def emit(kind, text, detail="", level="info"):
        activity_service.add_event(kind, text, detail, level)
        if broadcast and watchdog is not None:
            broadcast({"type": "health", "data": watchdog.snapshot()})

    def auto():
        from app.services import brain_service
        return brain_service.load_settings()["auto_restart"]

    watchdog = Watchdog(emit=emit, auto_restart=auto, busy=lambda: sc.system_control.running is not None)
    return watchdog


async def run_forever() -> None:
    import asyncio
    from fastapi.concurrency import run_in_threadpool
    while True:
        try:
            if watchdog is not None:
                await run_in_threadpool(watchdog.tick)
        except Exception as exc:
            print(f"[health] tick failed: {exc}")
        await asyncio.sleep(PERIOD_S)
