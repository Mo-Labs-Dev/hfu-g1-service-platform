"""Find a station's machine (coffee machine, printer, robot cell ...) in the head webcam picture and
work out where G1 has to point - at the whole machine or at one of its parts.

- The operator uploads 1-3 photos of each machine in Studio (photo 1 = main photo) and marks the
  parts on the main photo (box + name, e.g. "water tank", "buttons", "cup").
- Matching: SIFT features + homography (OpenCV, CPU, no download). A fixed lab with textured
  machines is exactly what this method is good at; it needs no training.
- Result: machine outline, part centres, and for each the bearing (yaw + = G1's right, pitch + = up)
  from the camera geometry set in Studio (field of view, mirrored, correction).
- Information only - if the machine is not found, G1 simply does not point at it.
Machine photos are not personal data; they stay in data/objects/ (not committed).
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import threading
import time

import numpy as np

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
OBJ_DIR = os.path.join(_DATA, "objects")
SETTINGS_FILE = os.path.join(OBJ_DIR, "settings.json")
STATION_RE = re.compile(r"^S\d{1,2}$")
MAX_REFS = 3
MAX_PARTS = 12
MAX_SIDE = 960

DEFAULTS = {
    "point_machine": True,        # point at the machine when G1 starts explaining it
    "gestures_explain": True,     # natural talking movements while explaining
    "gestures_questions": True,   # inviting gesture when the question window opens, talking while answering
    "cam_pitch_deg": 0.0,         # head camera tilt (+ = looks up); G1's head looks straight ahead
    "part_spread": 1.5,           # parts: angle from the machine's middle x this, so the hand visibly moves
                                  # between parts (people exaggerate a little when showing things too)
    "min_inliers": 14,
}

_lock = threading.RLock()
_cache: dict = {}                 # (sid) -> {"mtime", "refs": [(kp_xy, desc, w, h)]}
_last: dict = {}                  # sid -> last result (for the operator screen)


# ------------------------------------------------------------------ settings
def load_settings() -> dict:
    try:
        with open(SETTINGS_FILE) as f:
            data = json.load(f)
    except (OSError, ValueError):
        data = {}
    out = dict(DEFAULTS)
    for k in DEFAULTS:
        if k in data:
            out[k] = data[k]
    out["point_machine"] = bool(out["point_machine"])
    out["gestures_explain"] = bool(out["gestures_explain"])
    out["gestures_questions"] = bool(out["gestures_questions"])
    out["cam_pitch_deg"] = max(-30.0, min(30.0, float(out["cam_pitch_deg"] or 0.0)))
    out["min_inliers"] = int(max(8, min(60, int(out["min_inliers"] or 14))))
    out["part_spread"] = max(1.0, min(2.5, float(out["part_spread"] or 1.0)))
    return out


def save_settings(changes: dict) -> dict:
    with _lock:
        s = load_settings()
        for k in DEFAULTS:
            if k in changes:
                s[k] = changes[k]
        os.makedirs(OBJ_DIR, exist_ok=True)
        with open(SETTINGS_FILE, "w") as f:
            json.dump(s, f, indent=2)
        return load_settings()


def camera_geometry() -> dict:
    """Field of view / mirrored / correction are shared with the face pointing settings."""
    from app.services import face_service
    fs = face_service.load_settings()
    return {"hfov_deg": fs["hfov_deg"], "mirrored": fs["mirrored"], "offset_deg": fs["offset_deg"],
            "cam_pitch_deg": load_settings()["cam_pitch_deg"]}


# ------------------------------------------------------------------ per-station machine
def _sdir(sid: str) -> str:
    if not STATION_RE.match(str(sid)):
        raise ValueError("bad station")
    return os.path.join(OBJ_DIR, sid)


def _meta_path(sid):
    return os.path.join(_sdir(sid), "meta.json")


def ref_path(sid: str, i: int) -> str:
    return os.path.join(_sdir(sid), f"ref_{int(i)}.jpg")


def load_meta(sid: str) -> dict:
    try:
        with open(_meta_path(sid)) as f:
            m = json.load(f)
    except (OSError, ValueError):
        m = {}
    refs = [r for r in (m.get("refs") or []) if isinstance(r, dict)][:MAX_REFS]
    parts = []
    for p in (m.get("parts") or [])[:MAX_PARTS]:
        try:
            box = [max(0.0, min(1.0, float(v))) for v in p["box"]][:4]
            name = " ".join(str(p.get("name", "")).split())[:40]
            if name and len(box) == 4 and box[2] > 0.005 and box[3] > 0.005:
                parts.append({"name": name, "box": box})
        except (KeyError, TypeError, ValueError):
            continue
    return {"name": " ".join(str(m.get("name", "")).split())[:60], "refs": refs, "parts": parts}


def _save_meta(sid: str, m: dict):
    os.makedirs(_sdir(sid), exist_ok=True)
    tmp = _meta_path(sid) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(m, f, indent=2)
    os.replace(tmp, _meta_path(sid))
    with _lock:
        _cache.pop(sid, None)


def set_info(sid: str, name: str | None = None, parts: list | None = None) -> dict:
    m = load_meta(sid)
    if name is not None:
        m["name"] = " ".join(str(name).split())[:60]
    if parts is not None:
        m["parts"] = parts
        _save_meta(sid, m)
        m = load_meta(sid)                         # cleaned
    _save_meta(sid, m)
    return describe(sid)


def _decode(jpeg: bytes):
    import cv2
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not a picture")
    h, w = img.shape[:2]
    if max(h, w) > MAX_SIDE:
        s = MAX_SIDE / float(max(h, w))
        img = cv2.resize(img, (int(round(w * s)), int(round(h * s))), interpolation=cv2.INTER_AREA)
    return img


def _features(gray):
    import cv2
    if hasattr(cv2, "SIFT_create"):
        det, kind = cv2.SIFT_create(nfeatures=1500), "sift"
    else:                                            # very old OpenCV
        det, kind = cv2.ORB_create(nfeatures=2000), "orb"
    kp, desc = det.detectAndCompute(gray, None)
    return kp, desc, kind


def add_ref(sid: str, jpeg: bytes) -> dict:
    import cv2
    img = _decode(jpeg)
    kp, desc, _ = _features(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    if desc is None or len(kp) < 40:
        raise ValueError("too few details in this photo - take it closer, sharp, with the whole machine")
    m = load_meta(sid)
    if len(m["refs"]) >= MAX_REFS:
        raise ValueError(f"at most {MAX_REFS} photos per machine - remove one first")
    i = len(m["refs"])
    os.makedirs(_sdir(sid), exist_ok=True)
    cv2.imwrite(ref_path(sid, i), img, [cv2.IMWRITE_JPEG_QUALITY, 90])
    m["refs"].append({"w": int(img.shape[1]), "h": int(img.shape[0]), "features": len(kp)})
    _save_meta(sid, m)
    return describe(sid)


def remove_ref(sid: str, i: int) -> dict:
    m = load_meta(sid)
    if not 0 <= i < len(m["refs"]):
        raise ValueError("no such photo")
    m["refs"].pop(i)
    try:
        os.remove(ref_path(sid, i))
    except OSError:
        pass
    for k in range(i + 1, MAX_REFS):
        if os.path.exists(ref_path(sid, k)):
            os.replace(ref_path(sid, k), ref_path(sid, k - 1))
    if i == 0:
        m["parts"] = []                             # parts belong to the main photo
    _save_meta(sid, m)
    return describe(sid)


def clear(sid: str) -> dict:
    shutil.rmtree(_sdir(sid), ignore_errors=True)
    with _lock:
        _cache.pop(sid, None)
        _last.pop(sid, None)
    return describe(sid)


def describe(sid: str) -> dict:
    m = load_meta(sid)
    return {"station": sid, **m, "ready": bool(m["refs"]), "last": _last.get(sid)}


def overview(station_ids: list[str]) -> dict:
    return {"settings": load_settings(), "camera": camera_geometry(),
            "stations": {sid: describe(sid) for sid in station_ids}}


# ------------------------------------------------------------------ matching
def _refs(sid: str):
    import cv2
    m = load_meta(sid)
    try:
        mtime = os.path.getmtime(_meta_path(sid))
    except OSError:
        return m, []
    with _lock:
        c = _cache.get(sid)
        if c and c["mtime"] == mtime:
            return m, c["refs"]
    out = []
    for i in range(len(m["refs"])):
        img = cv2.imread(ref_path(sid, i), cv2.IMREAD_GRAYSCALE)
        if img is None:
            continue
        kp, desc, kind = _features(img)
        if desc is None:
            continue
        out.append((np.float32([k.pt for k in kp]), desc, img.shape[1], img.shape[0], kind))
    with _lock:
        _cache[sid] = {"mtime": mtime, "refs": out}
    return m, out


def _convex_ok(quad: np.ndarray, w: int, h: int) -> bool:
    import cv2
    q = quad.reshape(-1, 2)
    if not cv2.isContourConvex(q.astype(np.float32)):
        return False
    area = cv2.contourArea(q.astype(np.float32))
    return 0.004 * w * h < area < 1.5 * w * h


def bearing(x: float, y: float, w: int, h: int, geo: dict) -> tuple[float, float]:
    rx = x / float(w) - 0.5
    if geo.get("mirrored"):
        rx = -rx
    hf = math.radians(float(geo["hfov_deg"]))
    vf = 2.0 * math.atan(math.tan(hf / 2.0) * h / float(w))
    yaw = math.degrees(math.atan(2.0 * rx * math.tan(hf / 2.0))) + float(geo.get("offset_deg", 0.0))
    pitch = math.degrees(math.atan(2.0 * (0.5 - y / float(h)) * math.tan(vf / 2.0))) + float(geo.get("cam_pitch_deg", 0.0))
    return round(yaw, 1), round(pitch, 1)


def match(sid: str, img, geo: dict | None = None) -> dict:
    """Find the machine of station sid in a BGR picture. Pure computation (no camera)."""
    import cv2
    m, refs = _refs(sid)
    if not refs:
        return {"found": False, "reason": "no photo of this machine"}
    geo = geo or camera_geometry()
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    kp, desc, kind = _features(gray)
    h, w = gray.shape[:2]
    if desc is None or len(kp) < 10:
        return {"found": False, "reason": "picture has too few details (dark or blurred?)"}
    pts = np.float32([k.pt for k in kp])
    norm = cv2.NORM_L2 if kind == "sift" else cv2.NORM_HAMMING
    bf = cv2.BFMatcher(norm)
    best = None
    min_in = load_settings()["min_inliers"]
    for ri, (rpts, rdesc, rw, rh, rkind) in enumerate(refs):
        if rkind != kind or len(rdesc) < 2:
            continue
        pairs = bf.knnMatch(rdesc, desc, k=2)
        good = [a for a, *rest in (p for p in pairs if len(p) == 2) if a.distance < 0.75 * rest[0].distance]
        if len(good) < min_in:
            continue
        src = np.float32([rpts[g.queryIdx] for g in good]).reshape(-1, 1, 2)
        dst = np.float32([pts[g.trainIdx] for g in good]).reshape(-1, 1, 2)
        H, mask = cv2.findHomography(src, dst, cv2.RANSAC, 5.0)
        if H is None:
            continue
        inl = int(mask.sum())
        if inl < min_in:
            continue
        corners = cv2.perspectiveTransform(np.float32([[0, 0], [rw, 0], [rw, rh], [0, rh]]).reshape(-1, 1, 2), H)
        if not _convex_ok(corners, w, h):
            continue
        if best is None or inl > best[0]:
            best = (inl, ri, H, corners, rw, rh, len(good))
    if best is None:
        return {"found": False, "reason": "machine not in view"}
    inl, ri, H, corners, rw, rh, ngood = best
    quad = corners.reshape(-1, 2)
    c = cv2.perspectiveTransform(np.float32([[[rw / 2.0, rh / 2.0]]]), H)[0][0]      # true middle of the machine
    cx, cy = float(c[0]), float(c[1])
    yaw, pitch = bearing(cx, cy, w, h, geo)
    res = {"found": True, "ref": ri, "inliers": inl, "score": round(inl / max(ngood, 1), 2),
           "quad": [[round(float(x), 1), round(float(y), 1)] for x, y in quad],
           "center": [round(cx, 1), round(cy, 1)], "yaw": yaw, "pitch": pitch, "w": w, "h": h, "parts": []}
    if ri == 0:                                       # parts are marked on the main photo
        for p in m["parts"]:
            bx, by, bw, bh = p["box"]
            c = cv2.perspectiveTransform(np.float32([[[(bx + bw / 2) * rw, (by + bh / 2) * rh]]]), H)[0][0]
            px, py = float(c[0]), float(c[1])
            if -0.1 * w <= px <= 1.1 * w and -0.1 * h <= py <= 1.1 * h:
                py_, pp_ = bearing(px, py, w, h, geo)
                res["parts"].append({"name": p["name"], "xy": [round(px, 1), round(py, 1)], "yaw": py_, "pitch": pp_})
    return res


def _frame() -> bytes:
    from app.services import greeter_service
    return greeter_service.live_frame(max_age_s=0.4)


def locate(sid: str, tries: int = 2, frame_source=None, gap_s: float = 0.2) -> dict:
    """Look for the machine of station sid now (a few pictures)."""
    if not load_meta(sid)["refs"]:
        return {"found": False, "reason": "no photo of this machine"}
    grab = frame_source or _frame
    res = {"found": False, "reason": "camera"}
    t0 = time.monotonic()
    for k in range(max(1, tries)):
        try:
            res = match(sid, _decode(grab()))
        except Exception as exc:
            res = {"found": False, "reason": f"camera: {exc}"}
        if res.get("found"):
            break
        if k + 1 < tries:
            time.sleep(gap_s)
    res["ms"] = int((time.monotonic() - t0) * 1000)
    res["t"] = time.time()
    _last[sid] = res
    return res


def machine_target(res: dict) -> dict:
    """Where to point for "the machine": a part named Maschine / machine if marked, else the photo's middle."""
    for p in res.get("parts") or []:
        if p["name"].strip().lower() in ("maschine", "machine"):
            return p
    return res


def aim(res: dict, part: dict | None = None) -> dict:
    """Where the hand goes: {yaw, pitch, arm}. One arm for the whole machine (its side of the body), parts
    spread out from the machine's middle by part_spread."""
    m = machine_target(res)
    arm = "right" if m["yaw"] >= 0 else "left"
    if part is None or part is m:
        return {"yaw": m["yaw"], "pitch": m["pitch"], "arm": arm}
    k = load_settings()["part_spread"]
    return {"yaw": round(m["yaw"] + (part["yaw"] - m["yaw"]) * k, 1),
            "pitch": round(m["pitch"] + (part["pitch"] - m["pitch"]) * k, 1), "arm": arm}


def _ascii(t: str) -> str:
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue"), ("ß", "ss")):
        t = t.replace(a, b)
    return t.encode("ascii", "replace").decode()


def find_part(res: dict, name: str) -> dict | None:
    """Part by name (case/space-insensitive, also a prefix like 'tank' for 'water tank')."""
    key = " ".join(str(name).lower().split())
    if not key or not res.get("found"):
        return None
    parts = res.get("parts") or []
    for p in parts:
        if p["name"].lower() == key:
            return p
    for p in parts:
        n = p["name"].lower()
        if key in n or n in key:
            return p
    return None


def draw(img, res: dict | None, face: list | None = None):
    """Overlay for the operator screen: machine outline + parts (+ face boxes, green = lab manager)."""
    import cv2
    if res and res.get("found"):
        q = np.int32([[int(x), int(y)] for x, y in res["quad"]])
        cv2.polylines(img, [q], True, (119, 155, 0), 3)
        cx, cy = (int(v) for v in res["center"])
        cv2.drawMarker(img, (cx, cy), (119, 155, 0), cv2.MARKER_CROSS, 22, 2)
        for p in res.get("parts") or []:
            x, y = (int(v) for v in p["xy"])
            cv2.circle(img, (x, y), 9, (0, 190, 255), -1)
            cv2.circle(img, (x, y), 9, (255, 255, 255), 2)
            name = _ascii(p["name"])                      # OpenCV fonts have no umlauts
            cv2.putText(img, name, (x + 12, y + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (0, 0, 0), 3)
            cv2.putText(img, name, (x + 12, y + 5), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1)
    for f in face or []:
        x, y, w, h = (int(round(v)) for v in f["box"])
        col = (80, 200, 80) if f.get("match") else (170, 170, 170)
        cv2.rectangle(img, (x, y), (x + w, y + h), col, 2)
    return img
