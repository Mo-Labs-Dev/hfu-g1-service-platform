"""
Map chooser (Studio -> Navigation): all lab maps on the robot, a preview and a short note per map
("Recommended - use Session 06"), and switching the map G1 walks on.

Switching runs the same script as by hand (g1_daily/g1_map_use.sh NAME --yes): every map keeps its
own HOME / route alignment, destinations and no-go zones; the localizer + guide restart on the new
map; the Studio backend restarts at the end (so the script runs detached and writes a log).
Only while G1 stands still: no guide walk, no show. PIN like every other map change.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
MAPS_DIR = os.path.join(_DATA, "maps")
NOTES_FILE = os.path.join(_DATA, "map_notes.json")
PREVIEW_DIR = os.path.join(_DATA, "map_previews")
SWITCH_LOG = os.path.join(_DATA, "map_switch.log")
DAILY_DIR = os.path.expanduser(os.getenv("G1_DAILY_DIR", "~/Documents/Projekte/g1pilot-main/g1_daily"))
CONTAINER = os.getenv("G1_CONTAINER", "g1pilot-dev")
ROBOT_MAPS = "/ros2_ws/maps/hfu_lab_full"
NAME_RE = re.compile(r"^nav2d_[A-Za-z0-9_\-]{1,80}$")
MAX_NOTE = 300

DEFAULT_NOTES = {
    "nav2d_session_06_glim_inside": {"title": "Session 06 – clean lab map (GLIM)", "recommended": True,
                                     "note": "Recommended – use this one. Clean GLIM map of the whole lab "
                                             "(Dec 2026), only the inside of the lab."},
    "nav2d_session03": {"title": "Session 03 – first map", "recommended": False,
                        "note": "Older map from the first recording. Keep as a backup."},
}

_lock = threading.Lock()


# ---------------------------------------------------------------- helpers (robot side)
def _docker(args: list[str], timeout: float = 8.0) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, timeout=timeout)


def robot_maps(runner=_docker) -> list[str]:
    """Map folders on the robot (each with map.yaml + map.pgm)."""
    cmd = (f"for d in {ROBOT_MAPS}/nav2d_*; do b=$(basename \"$d\"); [ \"$b\" = nav2d_active ] && continue; "
           f"[ -f \"$d/map.yaml\" ] && [ -f \"$d/map.pgm\" ] && echo \"$b\"; done")
    try:
        r = runner(["exec", CONTAINER, "bash", "-lc", cmd])
    except Exception:
        return []
    return sorted({ln.strip() for ln in (r.stdout or "").splitlines() if NAME_RE.match(ln.strip())})


def active_map() -> str:
    link = os.path.join(MAPS_DIR, "active")
    if os.path.islink(link):
        return os.path.basename(os.path.realpath(link))
    return "nav2d_session03"


def valid(name: str) -> bool:
    return bool(NAME_RE.match(name or "")) and name != "nav2d_active"


# ---------------------------------------------------------------- notes
def load_notes(path: str | None = None) -> dict:
    try:
        with open(path or NOTES_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def note_for(name: str, notes: dict | None = None) -> dict:
    notes = load_notes() if notes is None else notes
    base = {"title": name.replace("nav2d_", "").replace("_", " "), "note": "", "recommended": False}
    base.update(DEFAULT_NOTES.get(name, {}))
    base.update({k: v for k, v in (notes.get(name) or {}).items() if k in ("title", "note", "recommended")})
    return base


def save_note(name: str, body: dict, path: str | None = None) -> dict:
    path = path or NOTES_FILE
    if not valid(name):
        raise ValueError("unknown map name")
    title = " ".join(str(body.get("title") or "").split())[:80]
    note = " ".join(str(body.get("note") or "").split())[:MAX_NOTE]
    rec = bool(body.get("recommended"))
    with _lock:
        notes = load_notes(path)
        if rec:                                   # only one map is "recommended"
            for k in list(notes):
                notes[k] = {**notes[k], "recommended": False}
            for k, v in DEFAULT_NOTES.items():
                if v.get("recommended") and k != name:
                    notes[k] = {**notes.get(k, {}), "recommended": False}
        notes[name] = {"title": title or note_for(name, notes)["title"], "note": note, "recommended": rec,
                       "updated": time.strftime("%Y-%m-%d %H:%M:%S")}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path + ".tmp", "w") as f:
            json.dump(notes, f, indent=1, ensure_ascii=False)
        os.replace(path + ".tmp", path)
    return note_for(name, notes)


# ---------------------------------------------------------------- preview
def preview_path(name: str, runner=_docker) -> str | None:
    """PNG of the map: Studio's copy, else a cached copy from the robot (made once)."""
    if not valid(name):
        return None
    for p in (os.path.join(MAPS_DIR, name, "map_preview.png"), os.path.join(PREVIEW_DIR, name + ".png")):
        if os.path.isfile(p):
            return p
    os.makedirs(PREVIEW_DIR, exist_ok=True)
    out = os.path.join(PREVIEW_DIR, name + ".png")
    try:
        r = runner(["cp", f"{CONTAINER}:{ROBOT_MAPS}/{name}/map_preview.png", out], timeout=15)
        if r.returncode == 0 and os.path.isfile(out):
            return out
        pgm = os.path.join(PREVIEW_DIR, name + ".pgm")
        r = runner(["cp", f"{CONTAINER}:{ROBOT_MAPS}/{name}/map.pgm", pgm], timeout=15)
        if r.returncode == 0 and os.path.isfile(pgm):
            import cv2
            img = cv2.imread(pgm, cv2.IMREAD_GRAYSCALE)
            os.remove(pgm)
            if img is not None:
                cv2.imwrite(out, img)
                return out
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- switching
class Switcher:
    def __init__(self, log_path: str | None = None, spawn=None, clock=time.time):
        self.log_path, self.clock = log_path or SWITCH_LOG, clock
        self.spawn = spawn or self._spawn
        self.pid: int | None = None
        self.target: str | None = None
        self.started: float | None = None

    def _spawn(self, name: str) -> int:
        script = os.path.join(DAILY_DIR, "g1_map_use.sh")
        if not os.path.isfile(script):
            raise RuntimeError(f"g1_map_use.sh not found in {DAILY_DIR}")
        log = open(self.log_path, "w")
        p = subprocess.Popen(["bash", script, name, "--yes"], stdout=log, stderr=subprocess.STDOUT,
                             stdin=subprocess.DEVNULL, start_new_session=True,     # survives the backend restart
                             env={**os.environ, "G1_MAP_YES": "1"})
        return p.pid

    def running(self) -> bool:
        if self.pid is None:
            return False
        try:
            os.kill(self.pid, 0)
        except OSError:
            return False
        try:                                              # zombie child of this process = finished
            with open(f"/proc/{self.pid}/stat") as f:
                return f.read().split()[2] != "Z"
        except OSError:
            return True

    def start(self, name: str, busy_reason=None) -> dict:
        if not valid(name):
            raise ValueError("unknown map name")
        if self.running():
            raise RuntimeError("A map switch is already running.")
        if name == active_map():
            raise ValueError(f"{name} is already in use.")
        why = busy_reason() if busy_reason else None
        if why:
            raise RuntimeError(why)
        self.target, self.started = name, self.clock()
        self.pid = self.spawn(name)
        return self.status()

    def status(self) -> dict:
        try:
            with open(self.log_path) as f:
                lines = [ln.rstrip() for ln in f.readlines()][-40:]
        except OSError:
            lines = []
        text = "\n".join(lines)
        if self.running():
            state = "running"
        elif "MAP SWITCH DONE" in text:
            state = "done"
        elif any("✘" in ln for ln in lines):
            state = "failed"
        else:
            state = "idle" if not lines else "unknown"
        clean = [re.sub(r"\x1b\[[0-9;]*m", "", ln) for ln in lines]
        return {"state": state, "target": self.target, "log": clean[-15:]}


switcher = Switcher()


def busy_reason() -> str | None:
    """G1 must stand still: no guide walk, no show / mission."""
    try:
        from app.services import robot_hub
        g = robot_hub.guide_status() if hasattr(robot_hub, "guide_status") else None
        if isinstance(g, dict) and g.get("state") in ("starting", "guiding", "explaining", "blocked",
                                                       "replanning", "returning", "arrived"):
            return "G1 is walking a route - stop it first."
    except Exception:
        pass
    try:
        from app.services import show_service
        if show_service.runner is not None and show_service.runner.busy:
            return "A show / mission is running - stop it first."
    except Exception:
        pass
    return None


def overview(runner=_docker) -> dict:
    active = active_map()
    names = set(robot_maps(runner)) | {active}
    notes = load_notes()
    maps = []
    for n in sorted(names):
        info = note_for(n, notes)
        maps.append({"name": n, **info, "active": n == active,
                     "in_studio": os.path.isfile(os.path.join(MAPS_DIR, n, "map.pgm"))})
    maps.sort(key=lambda m: (not m["active"], not m["recommended"], m["name"]))
    return {"active": active, "maps": maps, "switch": switcher.status()}
