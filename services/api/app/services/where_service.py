""""Where are we?" for the visitor pages: a simple 2D floor plan of the lab with G1's live dot, the lab's
places as pins and "You are here: at the coffee machine".

Deliberately simple and coarse for the public pages: the plain floor plan (no 3D scan), positions only as
0..1 on that picture, the place names visitors already see on the page. Nothing else of the map.
"""
from __future__ import annotations

import math
import threading
import time

NEAR_M = 2.5          # within this distance: "at <place>", else "near <place>"
_cache = {"png": None, "crop": None, "t": 0.0}
_lock = threading.Lock()


def _geom():
    from app.services.lab_map_service import lab_map
    info = lab_map.info()
    return info, info["content_px"]


def floor_png() -> bytes:
    """The lab floor plan for phones: cropped to the lab, light walls, floor white, outside transparent."""
    import cv2
    import numpy as np
    with _lock:
        if _cache["png"] is not None and time.time() - _cache["t"] < 600:
            return _cache["png"]
        from app.services.lab_map_service import lab_map
        lab_map._load()
        g = lab_map._grid
        c0, r0, c1, r1 = lab_map.content_px()
        g = g[r0:r1, c0:c1]
        img = np.zeros(g.shape + (4,), np.uint8)
        img[g >= 250] = (255, 255, 255, 255)                     # floor
        img[g <= 50] = (110, 120, 116, 255)                      # walls / furniture (grey-green, BGRA)
        scale = max(1, int(round(900 / max(g.shape))))           # crisp on phones
        img = cv2.resize(img, (g.shape[1] * scale, g.shape[0] * scale), interpolation=cv2.INTER_NEAREST)
        ok, buf = cv2.imencode(".png", img)
        _cache.update(png=buf.tobytes(), crop=(c0, r0, c1, r1), t=time.time())
        return _cache["png"]


def to_uv(x: float, y: float, info: dict, crop) -> tuple[float, float]:
    """Map metres -> 0..1 on the cropped floor plan (u right, v down)."""
    res = info["resolution"]
    ox, oy = info["origin"]
    col = (x - ox) / res
    row = info["height_px"] - 1 - (y - oy) / res
    c0, r0, c1, r1 = crop
    return round((col - c0) / max(1, c1 - c0), 4), round((row - r0) / max(1, r1 - r0), 4)


def _title(d: dict, de: bool) -> str:
    return (d.get("title_de") if de else d.get("title_en")) or d.get("title_en") or d["name"].replace("_", " ")


def where(lang: str = "de", next_place: str | None = None) -> dict:
    """{map: bool, robot: {u, v, yaw} | None, places: [{name, title, u, v}], here: {...} | None, next}"""
    from app.services import destinations_service, robot_hub
    from app.services.lab_map_service import lab_map
    de = lang == "de"
    try:
        info, crop = _geom()
    except Exception:
        return {"map": False, "robot": None, "places": [], "here": None}
    places = []
    dests = destinations_service.list_all()
    for d in dests:
        try:
            u, v = to_uv(float(d["x"]), float(d["y"]), info, crop)
        except (KeyError, TypeError, ValueError):
            continue
        if -0.05 <= u <= 1.05 and -0.05 <= v <= 1.05:
            places.append({"name": d["name"], "title": _title(d, de), "u": u, "v": v})
    robot, here = None, None
    try:
        gp = None
        try:
            gp = robot_hub.guide_pose()
        except Exception:
            pass
        try:
            lp = robot_hub.loc_pose()
        except Exception:
            lp = None
        pose = (lab_map.combine_live(gp, lp) or {}).get("pose")
    except Exception:
        pose = None
    if pose and pose.get("x") is not None:
        x, y = float(pose["x"]), float(pose["y"])
        u, v = to_uv(x, y, info, crop)
        robot = {"u": u, "v": v, "yaw": round(float(pose.get("yaw") or 0.0), 2)}
        best = None
        for d in dests:
            try:
                dist = math.hypot(float(d["x"]) - x, float(d["y"]) - y)
            except (KeyError, TypeError, ValueError):
                continue
            if best is None or dist < best[0]:
                best = (dist, d)
        if best:
            dist, d = best
            here = {"name": d["name"], "title": _title(d, de), "at": dist <= NEAR_M, "distance_m": round(dist, 1)}
    nxt = None
    if next_place:
        nd = next((d for d in dests if d["name"] == next_place), None)
        if nd:
            nxt = {"name": nd["name"], "title": _title(nd, de)}
    return {"map": True, "robot": robot, "places": places, "here": here, "next": nxt}
