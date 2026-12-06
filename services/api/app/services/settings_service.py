"""Robo Studio settings (Administration -> Settings).

  studio_lang   "en" | "de"          language of the Studio pages (all users)
  robot_lang    "auto" | "en" | "de" language G1 answers in ("auto" = the visitor's language)
  mic_enabled   bool                 "Hey G1" microphone on/off (kept after a restart)
  space_*       personal space: on/off, distance while standing / while moving (m)
  G1 speaker volume lives on the robot itself (voice bridge GET/POST /volume).
"""
from __future__ import annotations

import json
import os
import threading

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
FILE = os.path.join(_DATA, "studio_settings.json")
DEFAULT = {"studio_lang": "en", "robot_lang": "auto", "mic_enabled": True,
           # personal space: G1 asks people (and the app shows a full page) to keep this distance
           "space_enabled": True, "space_standing_m": 1.0, "space_moving_m": 2.0}
_lock = threading.Lock()


def clean(change: dict) -> dict:
    out = {}
    if "studio_lang" in change:
        if change["studio_lang"] not in ("en", "de"):
            raise ValueError("studio_lang must be en or de")
        out["studio_lang"] = change["studio_lang"]
    if "robot_lang" in change:
        if change["robot_lang"] not in ("auto", "en", "de"):
            raise ValueError("robot_lang must be auto, en or de")
        out["robot_lang"] = change["robot_lang"]
    if "mic_enabled" in change:
        if not isinstance(change["mic_enabled"], bool):
            raise ValueError("mic_enabled must be true or false")
        out["mic_enabled"] = change["mic_enabled"]
    if "space_enabled" in change:
        if not isinstance(change["space_enabled"], bool):
            raise ValueError("space_enabled must be true or false")
        out["space_enabled"] = change["space_enabled"]
    for k in ("space_standing_m", "space_moving_m"):
        if k in change:
            try:
                v = round(float(change[k]), 1)
            except (TypeError, ValueError):
                raise ValueError(f"{k} must be a number")
            if not 0.5 <= v <= 4.0:
                raise ValueError(f"{k} must be between 0.5 and 4 m")
            out[k] = v
    return out


def load(path: str | None = None) -> dict:
    try:
        with open(path or FILE, encoding="utf-8") as f:
            data = json.load(f)
        return {**DEFAULT, **clean({k: v for k, v in data.items() if k in DEFAULT})}
    except (OSError, ValueError):
        return dict(DEFAULT)


def save(change: dict, path: str | None = None) -> dict:
    path = path or FILE
    with _lock:
        s = {**load(path), **clean(change)}
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(s, f, indent=2)
        os.replace(tmp, path)
    apply(s, change)
    return s


def forced_robot_lang() -> str | None:
    """None = G1 answers in the visitor's language; else always this language."""
    lang = load()["robot_lang"]
    return None if lang == "auto" else lang


def apply(s: dict, change: dict | None = None) -> None:
    """Push the settings into the running services."""
    change = s if change is None else change
    if "mic_enabled" in change:
        try:
            from app.services import voice_listener
            lis = voice_listener.get()
            if lis is not None:
                lis.state["enabled"] = bool(s["mic_enabled"])
        except Exception:
            pass
    if "robot_lang" in change and s["robot_lang"] in ("en", "de"):
        try:
            from app.services import greeter_service
            greeter_service.save_settings({"lang": s["robot_lang"]})
        except Exception:
            pass


# ---------------------------------------------------------------- G1 speaker (voice bridge)
def get_volume() -> dict:
    from app.services import robot_hub
    try:
        body = robot_hub.get_json(f"{robot_hub.VOICE}/volume", timeout=3.0) or {}
    except Exception as exc:
        return {"volume": None, "error": f"voice bridge not reachable ({str(exc)[:60]})"}
    if not isinstance(body.get("volume"), int):
        return {"volume": None, "error": body.get("error") or "voice bridge has no volume control yet (install the voice update)"}
    return {"volume": body["volume"], "error": ""}


def set_volume(volume: int) -> dict:
    from app.services import robot_hub
    if not isinstance(volume, int) or not 0 <= volume <= 100:
        raise ValueError("volume must be 0-100")
    code, body = robot_hub.post_json(f"{robot_hub.VOICE}/volume", {"volume": volume}, timeout=4.0)
    if code >= 400 or not isinstance(body, dict) or not isinstance(body.get("volume"), int):
        msg = body.get("error") if isinstance(body, dict) else None
        raise RuntimeError(msg or f"voice bridge answered HTTP {code}")
    return {"volume": body["volume"], "error": ""}


def test_sentence(lang: str) -> str:
    return ("Hallo! So laut spreche ich jetzt." if lang == "de"
            else "Hello! This is how loud I speak now.")


# ---------------------------------------------------------------- camera help while walking
# The walking code (hfu_nav/teach_repeat/obstacle_eye.py) reads this file at every stop.
CAMERA_SOURCES = ("off", "head", "webcam")
# same list as the walking code: things G1 simply walks around
WALK_AROUND = {"chair", "bench", "potted plant", "suitcase", "backpack", "handbag", "bottle", "cup", "box",
               "dining table", "couch", "bicycle", "umbrella", "tv", "laptop", "bed", "toilet", "refrigerator",
               "oven", "microwave", "sink", "vase", "sports ball", "skateboard", "fire hydrant", "dog", "cat"}


def camera_eye_file() -> str:
    from app.services.update_service import ROBOT_ROOT
    return os.path.expanduser(os.getenv("G1_CAMERA_EYE_FILE", str(ROBOT_ROOT / "hfu_nav" / "nav2" / "camera_eye.json")))


def _webcam_url() -> str:
    try:
        from app.services import greeter_service
        return greeter_service.load_settings()["webcam_url"]
    except Exception:
        return "http://192.168.123.164:8771"


def get_camera_eye(path: str | None = None) -> dict:
    path = path or camera_eye_file()
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        src = data.get("source") if data.get("source") in CAMERA_SOURCES else "head"
    except (OSError, ValueError, AttributeError):
        src = "off"                      # g1_start_guide.sh starts with the camera off (G1_GUIDE_CAMERA=0)
    return {"source": src, "webcam_url": _webcam_url()}


def set_camera_eye(source: str, path: str | None = None) -> dict:
    if source not in CAMERA_SOURCES:
        raise ValueError("source must be off, head or webcam")
    path = path or camera_eye_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"source": source, "webcam_url": _webcam_url()}, f, indent=2)
    os.replace(tmp, path)
    return get_camera_eye(path)


def judge(result: dict) -> dict:
    """Same rule as the walking code: what is in the middle 70 % of the picture?"""
    W = (result.get("image") or {}).get("width") or 0
    mid = []
    for d in result.get("detections") or []:
        b = d.get("bbox") or {}
        cx = (float(b.get("x1", 0)) + float(b.get("x2", 0))) / 2
        if not W or 0.15 * W <= cx <= 0.85 * W:
            mid.append(d)
    people = [d for d in mid if d.get("label") == "person" and d.get("confidence", 0) >= 0.45]
    if people:
        return {"kind": "person", "label": "person"}
    things = [d for d in mid if d.get("label") in WALK_AROUND and d.get("confidence", 0) >= 0.40]
    if things:
        best = max(things, key=lambda d: d.get("confidence", 0))
        return {"kind": "object", "label": best.get("label", "")}
    return {"kind": "clear" if not mid else "unknown", "label": ""}


def check_camera_eye(source: str) -> dict:
    """Take one picture from the chosen camera and say what G1 would decide right now."""
    import time
    import urllib.request

    from app.services import robot_hub
    from app.services.vision_service import vision_service
    if source not in ("head", "webcam"):
        raise ValueError("choose the head camera or the webcam")
    url = (robot_hub.CAMERA if source == "head" else _webcam_url()).rstrip("/")
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(f"{url}/snapshot", timeout=3) as r:
            jpeg = r.read()
    except Exception as exc:
        raise RuntimeError(f"camera not reachable ({url}): {str(exc)[:60]}")
    res = vision_service.detect(jpeg, confidence=0.35)
    out = judge(res)
    out.update(ms=int((time.monotonic() - t0) * 1000),
               seen=sorted({d.get("label", "") for d in res.get("detections") or []}))
    return out
