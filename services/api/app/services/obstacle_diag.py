"""
Obstacle diagnosis: why did G1 stop?

The guide service writes one record per stop (hfu_nav/runs/obstacles.jsonl): the LiDAR points around
G1 in its own frame (forward, side, height above floor) and which of them counted as "blocking".
Here each stop gets a rough verdict so we can tune the obstacle check before building the
local planner:
  real       a compact thing in the way (person, box, chair) - stopping was right
  own_body   points right in front of the chest at arm height - G1 probably saw its own arms/hands
  low        nearly all blocking points close to the floor (cables, feet, floor bumps, LiDAR on the floor)
  noise      only a few scattered points - one noisy scan / dust / reflections
  wall       a long straight row of points across the path - wall, door or table edge (map vs. reality)
"""
from __future__ import annotations

import json
import os
from collections import Counter

import numpy as np

OBSTACLES_FILE = os.path.expanduser(os.getenv(
    "G1_OBSTACLES_FILE", "~/Documents/Projekte/g1pilot-main/hfu_nav/runs/obstacles.jsonl"))

VERDICT_TEXT = {
    "real": "Real obstacle (person / thing) – stopping was right",
    "own_body": "Probably G1's own arms / hands – false stop",
    "low": "Close to the floor (cable, feet, bump) – probably a false stop",
    "noise": "Few scattered points (noise / reflection) – false stop",
    "wall": "Long edge across the path (wall, door, table) – map and reality differ",
}


def classify(rec: dict) -> str:
    hits = np.array([p[:3] for p in rec.get("points", []) if len(p) >= 4 and p[3] == 1], float)
    if len(hits) == 0:
        return "noise"
    fwd, side, h = hits[:, 0], hits[:, 1], hits[:, 2]
    n = len(hits)
    body = (fwd < 0.45) & (np.abs(side) < 0.35) & (h > 0.5) & (h < 1.3)
    if body.mean() > 0.6:
        return "own_body"
    if (h < 0.40).mean() > 0.7:
        return "low"
    spread = float(np.hypot(fwd - fwd.mean(), side - side.mean()).mean())
    if n < 15 and spread > 0.25:
        return "noise"
    if np.ptp(side) > 0.8 and np.std(fwd) < 0.12:
        return "wall"
    return "real"


def load(limit: int = 200, path: str | None = None) -> list[dict]:
    out = []
    try:
        with open(path or OBSTACLES_FILE, encoding="utf-8") as f:
            lines = f.readlines()[-limit:]
    except OSError:
        return []
    for i, line in enumerate(lines):
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if "eye" in r and "points" not in r:
            # camera verdict for the stop just before (written a moment later by the guide service)
            if out and out[-1].get("route") == r.get("route") and "eye" not in out[-1]:
                out[-1]["eye"] = r["eye"]
            continue
        r["verdict"] = classify(r)
        r["id"] = i
        out.append(r)
    return out


PHOTO_DIR = os.path.join(os.path.dirname(OBSTACLES_FILE), "obstacle_photos")


def photo_path(name: str) -> str:
    """Path of one camera photo of a stop; KeyError for anything that is not a plain photo name."""
    import re
    if not re.fullmatch(r"[0-9]{8}_[0-9]{6}_[0-9a-f]{4}\.jpg", name or ""):
        raise KeyError(name)
    p = os.path.join(PHOTO_DIR, name)
    if not os.path.isfile(p):
        raise KeyError(name)
    return p


def summary(limit: int = 200, path: str | None = None) -> dict:
    recs = load(limit, path)
    counts = Counter(r["verdict"] for r in recs)
    false_stops = sum(v for k, v in counts.items() if k in ("own_body", "low", "noise"))
    return {
        "stops": len(recs),
        "by_verdict": dict(counts),
        "false_share": round(false_stops / len(recs), 2) if recs else None,
        "texts": VERDICT_TEXT,
        "seen": dict(Counter((r.get("eye") or {}).get("kind", "no camera") for r in recs)),
        "items": [{k: r.get(k) for k in ("id", "t", "route", "kind", "pose", "turning", "n_hit", "verdict", "eye")}
                  for r in reversed(recs)],
    }


def get(i: int, path: str | None = None) -> dict:
    for r in load(200, path):
        if r["id"] == i:
            return r
    raise KeyError(i)
