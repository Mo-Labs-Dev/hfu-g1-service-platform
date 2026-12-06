"""
Destinations for autonomous walking: named points on the Session 03 map
("Coffee machine", "Yaskawa robot", ...). Placed in G1 Studio by clicking the map -
no walking or teaching needed. G1 plans its own way there.
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
_ACTIVE_DIR = os.path.join(_DATA, "maps", "active")      # see lab_map_service: one map in use
FILE = os.path.expanduser(os.getenv(
    "G1_DESTINATIONS_FILE",
    os.path.join(_ACTIVE_DIR, "destinations.json") if os.path.isdir(_ACTIVE_DIR)
    else os.path.join(_DATA, "destinations.json")))
TEXT_FIELDS = ("title_en", "title_de", "arrival_en", "arrival_de")
MAX_TEXT = 400
# Place information (Shows & Missions -> Places): what happens here, what to watch out for, who helps.
# Anyone in Studio can edit it; G1 says it in the "Explain place" block of a show or tour.
INFO_FIELDS = ("about_en", "about_de", "safety_en", "safety_de", "contact")
MAX_INFO = 800

_lock = threading.Lock()


def _load(path: str | None = None) -> list[dict]:
    try:
        with open(path or FILE) as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items: list[dict], path: str | None = None) -> None:
    path = path or FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(items, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", (text or "").lower()).strip("_")
    return s[:40] or "destination"


def list_all(path: str | None = None) -> list[dict]:
    return _load(path)


def get(name: str, path: str | None = None) -> dict:
    for d in _load(path):
        if d["name"] == name:
            return d
    raise KeyError(name)


def upsert(body: dict, path: str | None = None) -> dict:
    title = str(body.get("title_en") or body.get("name") or "").strip()
    if not title:
        raise ValueError("A title is needed.")
    try:
        x, y = float(body["x"]), float(body["y"])
    except (KeyError, TypeError, ValueError):
        raise ValueError("x and y are needed.")
    if not (math.isfinite(x) and math.isfinite(y)):
        raise ValueError("Invalid position.")
    yaw = body.get("yaw")
    item = {"name": slug(body.get("name") or title), "x": round(x, 3), "y": round(y, 3),
            "yaw": None if yaw is None else round(float(yaw), 4)}
    for k in TEXT_FIELDS:
        item[k] = str(body.get(k) or "").strip()[:MAX_TEXT]
    if not item["title_de"]:
        item["title_de"] = item["title_en"] or title
    if not item["title_en"]:
        item["title_en"] = title
    with _lock:
        items = _load(path)
        old = next((d for d in items if d["name"] == item["name"]), None)
        for k in INFO_FIELDS + ("info_updated", "photo"):        # moving / renaming keeps the place information
            if (old or {}).get(k):
                item[k] = old[k]
        item["created"] = (old or {}).get("created") or time.strftime("%Y-%m-%d %H:%M:%S")
        items = [d for d in items if d["name"] != item["name"]] + [item]
        items.sort(key=lambda d: d["title_en"].lower())
        _save(items, path)
    return item


def update_info(name: str, body: dict, path: str | None = None) -> dict:
    """Edit only the place information (position and titles stay as they are)."""
    with _lock:
        items = _load(path)
        d = next((d for d in items if d["name"] == name), None)
        if d is None:
            raise KeyError(name)
        for k in INFO_FIELDS:
            if k in body:
                v = str(body.get(k) or "").strip()[: (80 if k == "contact" else MAX_INFO)]
                if v:
                    d[k] = v
                else:
                    d.pop(k, None)
        d["info_updated"] = time.strftime("%Y-%m-%d %H:%M:%S")
        _save(items, path)
    return d


# ---------------------------------------------------------------- place photo (Studio + visitor app)
MAX_PHOTO_BYTES = 15 * 1024 * 1024
PHOTO_MAX_SIDE = 1280


def photo_dir(path: str | None = None) -> str:
    return os.path.join(os.path.dirname(path or FILE), "place_photos")


def photo_path(name: str, path: str | None = None) -> str:
    return os.path.join(photo_dir(path), slug(name) + ".jpg")


def _to_jpeg(data: bytes) -> bytes:
    """Any phone photo -> upright JPEG, at most 1280 px, without EXIF (no GPS in the file)."""
    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)   # applies EXIF rotation
    if img is None:
        raise ValueError("Not a picture (use JPG or PNG).")
    h, w = img.shape[:2]
    scale = min(1.0, PHOTO_MAX_SIDE / max(h, w))
    if scale < 1.0:
        img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
    if not ok:
        raise ValueError("Could not save the picture.")
    return buf.tobytes()


def save_photo(name: str, data: bytes, path: str | None = None) -> dict:
    if not data:
        raise ValueError("Empty file.")
    if len(data) > MAX_PHOTO_BYTES:
        raise ValueError("Picture is too big (max 15 MB).")
    jpg = _to_jpeg(data)
    with _lock:
        items = _load(path)
        d = next((d for d in items if d["name"] == name), None)
        if d is None:
            raise KeyError(name)
        os.makedirs(photo_dir(path), exist_ok=True)
        target = photo_path(name, path)
        with open(target + ".tmp", "wb") as f:
            f.write(jpg)
        os.replace(target + ".tmp", target)
        d["photo"] = time.strftime("%Y%m%d%H%M%S")        # version: apps reload the new picture
        _save(items, path)
    return d


def delete_photo(name: str, path: str | None = None) -> dict:
    with _lock:
        items = _load(path)
        d = next((d for d in items if d["name"] == name), None)
        if d is None:
            raise KeyError(name)
        try:
            os.remove(photo_path(name, path))
        except FileNotFoundError:
            pass
        d.pop("photo", None)
        _save(items, path)
    return d


def explain_text(d: dict, lang: str = "en", extra: str = "") -> str:
    """What G1 says at a place: the activity, the safety note, who helps, plus an extra instruction."""
    de = lang == "de"
    title = d.get("title_de" if de else "title_en") or d.get("title_en") or d["name"].replace("_", " ")
    about = d.get("about_de" if de else "about_en") or d.get("about_en") or d.get("about_de") or ""
    parts = [about or (f"Das ist {title}." if de else f"This is {title}.")]
    safety = d.get("safety_de" if de else "safety_en") or d.get("safety_en") or d.get("safety_de") or ""
    if safety:
        parts.append(("Bitte beachten Sie: " if de else "Please note: ") + safety)
    if d.get("contact"):
        parts.append(f"Wenn Sie hier Hilfe brauchen, fragen Sie {d['contact']}." if de
                     else f"If you need help here, please ask {d['contact']}.")
    if extra:
        parts.append(extra)
    return " ".join(p.strip() for p in parts if p.strip())


def delete(name: str, path: str | None = None) -> None:
    with _lock:
        items = _load(path)
        keep = [d for d in items if d["name"] != name]
        if len(keep) == len(items):
            raise KeyError(name)
        _save(keep, path)
    try:
        os.remove(photo_path(name, path))
    except OSError:
        pass
