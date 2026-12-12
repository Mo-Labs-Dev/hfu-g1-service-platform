"""Find the lab manager (Herr Bejan) in the head webcam picture so G1 can point at him.

- Detection: OpenCV YuNet, recognition: OpenCV SFace (both from opencv_zoo, run on the CPU).
- Reference: photos the operator uploads in Studio -> only the face embeddings and a small face crop
  are kept in data/face/ (never committed). "Remove all" deletes them.
- OFF until the operator ticks "consent confirmed" AND switches it on. Without that nothing is
  compared at all and G1 points to the configured side as before.
- Visitors' faces: only compared live in memory, never stored, never logged. The log gets only
  "found / not found, angle, score".
- Information only - never a safety function. If anything fails, the study falls back to the side.
"""
from __future__ import annotations

import json
import os
import threading
import time

import numpy as np

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
FACE_DIR = os.path.join(_DATA, "face")
MODEL_DIR = os.path.join(_DATA, "models")
DET_MODEL = os.path.join(MODEL_DIR, "face_detection_yunet_2023mar.onnx")
REC_MODEL = os.path.join(MODEL_DIR, "face_recognition_sface_2021dec.onnx")
SETTINGS_FILE = os.path.join(FACE_DIR, "face.json")
REFS_FILE = os.path.join(FACE_DIR, "refs.npy")

MAX_REFS = 8
MIN_FACE_PX = 28
SFACE_COSINE = 0.363            # OpenCV's published SFace cosine threshold for "same person"
DEFAULTS = {
    "enabled": False,
    "consent_confirmed": False,
    "consent_by": "",
    "consent_at": "",
    "hfov_deg": 50.0,            # Logitech C310 is about 50 deg horizontally (60 deg diagonal)
    "mirrored": False,           # True if the webcam picture is mirrored (left/right swapped)
    "offset_deg": 0.0,           # fine tune if G1 always points a bit too far left / right
    "threshold": SFACE_COSINE,
    "turn_to_find": False,       # not in the picture -> G1 turns slowly on the spot towards his side to find him
    "turn_max_deg": 120.0,       # at most this far (and back again)
    "turn_invert": False,        # tick if "turn left" makes G1 turn right
}

_lock = threading.RLock()
_nets = {"det": None, "rec": None, "err": ""}
_last = {"t": 0.0, "result": None}


# ------------------------------------------------------------------ settings & refs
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
    return _clean(out)


def _clean(s: dict) -> dict:
    s["enabled"] = bool(s.get("enabled"))
    s["consent_confirmed"] = bool(s.get("consent_confirmed"))
    s["consent_by"] = str(s.get("consent_by") or "")[:80]
    s["consent_at"] = str(s.get("consent_at") or "")[:40]
    s["hfov_deg"] = max(20.0, min(120.0, float(s.get("hfov_deg") or 50.0)))
    s["mirrored"] = bool(s.get("mirrored"))
    s["offset_deg"] = max(-20.0, min(20.0, float(s.get("offset_deg") or 0.0)))
    s["threshold"] = max(0.25, min(0.7, float(s.get("threshold") or SFACE_COSINE)))
    s["turn_to_find"] = bool(s.get("turn_to_find"))
    s["turn_max_deg"] = max(20.0, min(180.0, float(s.get("turn_max_deg") or 120.0)))
    s["turn_invert"] = bool(s.get("turn_invert"))
    return s


def save_settings(changes: dict) -> dict:
    with _lock:
        s = load_settings()
        for k in ("enabled", "hfov_deg", "mirrored", "offset_deg", "threshold", "turn_to_find", "turn_max_deg",
                  "turn_invert"):
            if k in changes:
                s[k] = changes[k]
        if "consent_confirmed" in changes:
            ok = bool(changes["consent_confirmed"])
            s["consent_confirmed"] = ok
            s["consent_by"] = str(changes.get("consent_by") or "")[:80] if ok else ""
            s["consent_at"] = time.strftime("%Y-%m-%d %H:%M") if ok else ""
            if not ok:
                s["enabled"] = False
        s = _clean(s)
        if s["enabled"] and not s["consent_confirmed"]:
            s["enabled"] = False
        os.makedirs(FACE_DIR, exist_ok=True)
        _write_private(SETTINGS_FILE, json.dumps(s, indent=2).encode())
        return s


def _write_private(path: str, data: bytes):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, path)


def load_refs() -> np.ndarray:
    try:
        arr = np.load(REFS_FILE)
        return arr.reshape(-1, arr.shape[-1]).astype(np.float32)
    except (OSError, ValueError):
        return np.zeros((0, 128), np.float32)


def _save_refs(arr: np.ndarray):
    os.makedirs(FACE_DIR, exist_ok=True)
    tmp = REFS_FILE + ".tmp.npy"
    np.save(tmp, arr.astype(np.float32))
    os.chmod(tmp, 0o600)
    os.replace(tmp, REFS_FILE)


def crop_path(i: int) -> str:
    return os.path.join(FACE_DIR, f"ref_{int(i)}.jpg")


def clear_all() -> dict:
    """Delete every reference (embeddings + face crops) and switch recognition off."""
    with _lock:
        for name in os.listdir(FACE_DIR) if os.path.isdir(FACE_DIR) else []:
            if name.startswith("ref_") or name.startswith("refs."):
                try:
                    os.remove(os.path.join(FACE_DIR, name))
                except OSError:
                    pass
        return save_settings({"enabled": False})


def remove_ref(i: int) -> dict:
    with _lock:
        refs = load_refs()
        if not 0 <= i < len(refs):
            raise ValueError("no such photo")
        refs = np.delete(refs, i, axis=0)
        crops = [crop_path(k) for k in range(len(refs) + 1)]
        try:
            os.remove(crops[i])
        except OSError:
            pass
        for k in range(i + 1, len(crops)):          # keep crop numbers in step with the embeddings
            if os.path.exists(crops[k]):
                os.replace(crops[k], crops[k - 1])
        if len(refs):
            _save_refs(refs)
        else:
            try:
                os.remove(REFS_FILE)
            except OSError:
                pass
        return status()


# ------------------------------------------------------------------ models
def models_present() -> bool:
    return os.path.isfile(DET_MODEL) and os.path.isfile(REC_MODEL)


def _get_nets():
    """(detector, recognizer) or raises RuntimeError with a plain reason."""
    with _lock:
        if _nets["det"] is not None:
            return _nets["det"], _nets["rec"]
        if not models_present():
            raise RuntimeError("face models missing - run services/api/scripts/install_face_models.sh")
        import cv2
        if not hasattr(cv2, "FaceDetectorYN") or not hasattr(cv2, "FaceRecognizerSF"):
            raise RuntimeError(f"OpenCV {cv2.__version__} is too old (needs 4.5.4+)")
        try:
            det = cv2.FaceDetectorYN.create(DET_MODEL, "", (320, 240), 0.8, 0.3, 50)
            rec = cv2.FaceRecognizerSF.create(REC_MODEL, "")
        except Exception as exc:                     # broken download etc.
            raise RuntimeError(f"face models could not be loaded: {exc}") from exc
        _nets.update(det=det, rec=rec, err="")
        return det, rec


def _decode(jpeg: bytes):
    import cv2
    img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError("not a picture")
    return img


def _faces(img) -> list:
    det, _ = _get_nets()
    h, w = img.shape[:2]
    scale = 1.0
    if w > 960:                                       # big photos: detect on a smaller copy
        import cv2
        scale = 960.0 / w
        small = cv2.resize(img, (960, int(round(h * scale))))
    else:
        small = img
    with _lock:
        det.setInputSize((small.shape[1], small.shape[0]))
        _, faces = det.detect(small)
    if faces is None:
        return []
    out = []
    for f in faces:
        f = np.array(f, np.float32)
        f[:14] /= scale
        if f[2] >= MIN_FACE_PX and f[3] >= MIN_FACE_PX:
            out.append(f)
    return out


def _feature(img, face) -> tuple[np.ndarray, np.ndarray]:
    _, rec = _get_nets()
    with _lock:
        crop = rec.alignCrop(img, face)
        feat = rec.feature(crop)
    v = np.asarray(feat, np.float32).reshape(-1)
    n = float(np.linalg.norm(v)) or 1.0
    return v / n, crop


# ------------------------------------------------------------------ enrol / match
def enrol(jpeg: bytes) -> dict:
    """Add one photo of the lab manager. Exactly one face must be in it (the biggest is NOT
    guessed - a group photo is refused so nobody else ends up as reference)."""
    img = _decode(jpeg)
    faces = _faces(img)
    if not faces:
        raise ValueError("no face found in the photo - use a clear, front-facing photo")
    if len(faces) > 1:
        raise ValueError(f"{len(faces)} faces in the photo - use a photo with only Herr Bejan")
    feat, crop = _feature(img, faces[0])
    import cv2
    with _lock:
        refs = load_refs()
        if len(refs) >= MAX_REFS:
            raise ValueError(f"at most {MAX_REFS} photos - remove one first")
        if len(refs) and refs.shape[1] != feat.shape[0]:
            refs = np.zeros((0, feat.shape[0]), np.float32)
        refs = np.vstack([refs, feat[None, :]])
        _save_refs(refs)
        ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok:
            _write_private(crop_path(len(refs) - 1), buf.tobytes())
    return status()


def match_faces(img, refs: np.ndarray, threshold: float) -> list[dict]:
    """Every face in the picture with its best similarity to the references (memory only)."""
    out = []
    for f in _faces(img):
        feat, _ = _feature(img, f)
        score = float(np.max(refs @ feat)) if len(refs) else 0.0
        out.append({"box": [float(v) for v in f[:4]], "score": round(score, 3), "match": score >= threshold})
    return out


def bearing(cx: float, width: int, s: dict) -> float:
    """Image x -> degrees, + = G1's right (the camera looks straight ahead from the head)."""
    rel = cx / float(width) - 0.5
    if s.get("mirrored"):
        rel = -rel
    return round(rel * float(s["hfov_deg"]) + float(s.get("offset_deg", 0.0)), 1)


def active() -> bool:
    s = load_settings()
    return s["enabled"] and s["consent_confirmed"] and len(load_refs()) > 0 and models_present()


def _frame() -> bytes:
    from app.services import greeter_service
    return greeter_service.live_frame(max_age_s=0.4)


def locate(tries: int = 3, frame_source=None, gap_s: float = 0.15) -> dict:
    """Look for the lab manager now. {found, angle, score, faces, reason}. Nothing is stored."""
    s = load_settings()
    if not (s["enabled"] and s["consent_confirmed"]):
        return {"found": False, "reason": "face recognition is off"}
    refs = load_refs()
    if not len(refs):
        return {"found": False, "reason": "no reference photo"}
    grab = frame_source or _frame
    reason, seen = "not in view", 0
    t0 = time.monotonic()
    for k in range(max(1, int(tries))):
        try:
            img = _decode(grab())
            faces = match_faces(img, refs, s["threshold"])
        except RuntimeError as exc:
            return {"found": False, "reason": str(exc)}
        except Exception as exc:
            reason = f"camera: {exc}"
            faces = []
        seen = max(seen, len(faces))
        hits = [f for f in faces if f["match"]]
        if hits:
            best = max(hits, key=lambda f: f["score"])
            x, _, w, _ = best["box"]
            res = {"found": True, "angle": bearing(x + w / 2.0, img.shape[1], s), "score": best["score"],
                   "faces": len(faces), "ms": int((time.monotonic() - t0) * 1000)}
            _last.update(t=time.time(), result=res)
            return res
        if k + 1 < tries:
            time.sleep(gap_s)
    res = {"found": False, "reason": reason, "faces": seen, "ms": int((time.monotonic() - t0) * 1000)}
    _last.update(t=time.time(), result=res)
    return res


def test_picture(frame_source=None) -> tuple[dict, bytes]:
    """For the operator's "Test now": result + the current picture with boxes (green = him).
    The picture is only sent to Studio, not saved."""
    import cv2
    s = load_settings()
    img = _decode((frame_source or _frame)())
    refs = load_refs()
    faces = match_faces(img, refs, s["threshold"]) if len(refs) else [
        {"box": [float(v) for v in f[:4]], "score": 0.0, "match": False} for f in _faces(img)]
    best = max((f for f in faces if f["match"]), key=lambda f: f["score"], default=None)
    for f in faces:
        x, y, w, h = (int(round(v)) for v in f["box"])
        col = (80, 200, 80) if f is best else (160, 160, 160)
        cv2.rectangle(img, (x, y), (x + w, y + h), col, 2)
        cv2.putText(img, f"{f['score']:.2f}", (x, max(12, y - 4)), cv2.FONT_HERSHEY_SIMPLEX, 0.5, col, 1)
    res = {"found": best is not None, "faces": len(faces),
           "would_use": bool(s["enabled"] and s["consent_confirmed"])}
    if best:
        x, _, w, _ = best["box"]
        res.update(angle=bearing(x + w / 2.0, img.shape[1], s), score=best["score"])
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
    return res, (buf.tobytes() if ok else b"")


def status() -> dict:
    s = load_settings()
    n = len(load_refs())
    if not models_present():
        why = "face models are not installed"
    elif not s["consent_confirmed"]:
        why = "waiting for consent"
    elif not n:
        why = "no reference photo"
    elif not s["enabled"]:
        why = "switched off"
    else:
        why = "on"
    return {**s, "refs": n, "models": models_present(), "active": why == "on", "why": why,
            "last": _last["result"], "last_t": _last["t"]}
