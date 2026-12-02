"""
No-go zones for G1 (Lab Map): areas and virtual walls G1 must never walk into.

Stored where the robot code reads them (one file for both walking engines):
  <g1pilot>/hfu_nav/nav2/keepout.json
  - classic engine (hfu_nav/autonav/planner.py): re-reads the file before every plan -> instant
  - Nav2: hfu_nav/nav2/make_nav2_map.py turns the zones into walls when Nav2 starts
Format and rules are the same as hfu_nav/autonav/keepout.py (kept in sync by the tests).
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import uuid

from app.services.update_service import ROBOT_ROOT  # noqa: F401 (also used by the tests)

KEEPOUT_FILE = os.path.expanduser(os.getenv("G1_KEEPOUT_FILE", str(ROBOT_ROOT / "hfu_nav" / "nav2" / "keepout.json")))
MAX_ZONES, MAX_POINTS = 50, 100
KEEPOUT_MARGIN = 0.25          # same as the planner: G1's body stays out of the zone

_lock = threading.Lock()


def _num(v) -> float:
    x = float(v)
    if not math.isfinite(x) or abs(x) > 1000:
        raise ValueError("coordinate out of range")
    return round(x, 3)


def clean_zone(z: dict) -> dict:
    """Validated zone or ValueError with a message for the operator."""
    if not isinstance(z, dict):
        raise ValueError("zone must be an object")
    kind = z.get("kind", "area")
    if kind not in ("area", "line"):
        raise ValueError("kind must be 'area' or 'line'")
    name = " ".join(str(z.get("name") or "").split())[:60] or ("No-go area" if kind == "area" else "Virtual wall")
    raw = z.get("points") or []
    if not isinstance(raw, list) or len(raw) > MAX_POINTS:
        raise ValueError(f"'{name}': 2 - {MAX_POINTS} points")
    try:
        pts = [[_num(p[0]), _num(p[1])] for p in raw]
    except (TypeError, ValueError, IndexError):
        raise ValueError(f"'{name}': invalid point")
    need = 3 if kind == "area" else 2
    if len(pts) < need:
        raise ValueError(f"'{name}': an {'area needs 3' if kind == 'area' else 'wall needs 2'}+ points")
    try:
        width = min(2.0, max(0.05, float(z.get("width", 0.2))))
    except (TypeError, ValueError):
        width = 0.2
    zid = re.sub(r"[^a-zA-Z0-9_-]", "", str(z.get("id") or ""))[:40] or uuid.uuid4().hex[:8]
    out = {"id": zid, "name": name, "kind": kind, "points": pts, "enabled": z.get("enabled", True) is not False}
    if kind == "line":
        out["width"] = round(width, 2)
    return out


def load() -> dict:
    try:
        with open(KEEPOUT_FILE) as f:
            data = json.load(f)
        zones = data.get("zones", []) if isinstance(data, dict) else []
    except (OSError, ValueError):
        return {"zones": [], "updated": None, "file": KEEPOUT_FILE}
    good = []
    for z in zones[:MAX_ZONES] if isinstance(zones, list) else []:
        try:
            good.append(clean_zone(z))
        except ValueError:
            continue
    return {"zones": good, "updated": data.get("updated") if isinstance(data, dict) else None, "file": KEEPOUT_FILE}


def save(zones: list) -> dict:
    if not isinstance(zones, list) or len(zones) > MAX_ZONES:
        raise ValueError(f"max {MAX_ZONES} zones")
    clean = [clean_zone(z) for z in zones]
    ids = [z["id"] for z in clean]
    if len(set(ids)) != len(ids):
        raise ValueError("duplicate zone id")
    data = {"version": 1, "updated": time.strftime("%Y-%m-%dT%H:%M:%S"), "zones": clean}
    with _lock:
        os.makedirs(os.path.dirname(KEEPOUT_FILE), exist_ok=True)
        if os.path.isfile(KEEPOUT_FILE):                      # one step back, in case of a mistake
            try:
                os.replace(KEEPOUT_FILE, KEEPOUT_FILE + ".bak")
            except OSError:
                pass
        tmp = KEEPOUT_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(data, f, indent=1)
        os.replace(tmp, KEEPOUT_FILE)
    return {**data, "file": KEEPOUT_FILE}


# ---------------------------------------------------------------- geometry (for warnings)
def _inside(x, y, pts) -> bool:
    inside = False
    n = len(pts)
    for i in range(n):
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % n]
        if (y1 > y) != (y2 > y) and x < (x2 - x1) * (y - y1) / (y2 - y1) + x1:
            inside = not inside
    return inside


def _seg_dist(x, y, a, b) -> float:
    (ax, ay), (bx, by) = a, b
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 < 1e-12 else max(0.0, min(1.0, ((x - ax) * dx + (y - ay) * dy) / L2))
    return math.hypot(x - (ax + t * dx), y - (ay + t * dy))


def zone_hits(z: dict, x: float, y: float, margin: float = KEEPOUT_MARGIN) -> bool:
    if not z.get("enabled", True):
        return False
    pts = z["points"]
    grow = margin + (z.get("width", 0.2) / 2 if z["kind"] == "line" else 0.0)
    segs = list(zip(pts, pts[1:])) + ([(pts[-1], pts[0])] if z["kind"] == "area" else [])
    if any(_seg_dist(x, y, a, b) <= grow for a, b in segs):
        return True
    return z["kind"] == "area" and _inside(x, y, pts)


def conflicts(zones: list[dict], places: list[dict]) -> list[str]:
    """Warnings: HOME / destinations that G1 could no longer reach because they lie in a zone."""
    out = []
    for p in places:
        for z in zones:
            if zone_hits(z, p["x"], p["y"]):
                out.append(f"{p['title']} lies in '{z['name']}' - G1 can't walk there any more.")
                break
    return out


def places() -> list[dict]:
    out = []
    try:
        from app.services.lab_map_service import lab_map
        h = lab_map.alignment().get("home")
        if h:
            out.append({"title": "HOME", "x": float(h["x"]), "y": float(h["y"])})
    except Exception:
        pass
    try:
        from app.services import destinations_service as dest
        for d in dest.list_all():
            out.append({"title": d.get("title_en") or d.get("name"), "x": float(d["x"]), "y": float(d["y"])})
    except Exception:
        pass
    return out
