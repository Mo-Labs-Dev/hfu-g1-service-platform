"""Co-speech gestures: while G1 speaks a chat answer, its arms move like a person explaining.
The robot service (port 8005) does the motion with all its safety checks; this only switches it
on/off (data/talk_gestures.json, off until tested) and starts it for each spoken answer."""
from __future__ import annotations

import json
import os
import threading
import time

from app.services import robot_hub

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
FILE = os.path.join(_DATA, "talk_gestures.json")


def enabled() -> bool:
    try:
        with open(FILE) as f:
            return bool(json.load(f).get("enabled"))
    except (OSError, ValueError):
        return False


def set_enabled(on: bool) -> None:
    os.makedirs(_DATA, exist_ok=True)
    with open(FILE, "w") as f:
        json.dump({"enabled": bool(on)}, f)


def speech_seconds(text: str, ends_in_ms=None) -> float:
    """How long G1 will talk: the voice bridge's number when it is plausible, never less than
    the length of the text needs (the bridge sometimes reports only a short queue time)."""
    estimate = 0.075 * len(text or "") + 1.0
    if isinstance(ends_in_ms, int) and ends_in_ms > 0:
        return max(ends_in_ms / 1000.0, estimate)
    return estimate


_last = {"t": 0.0, "until": 0.0, "result": ""}


def allowed_now() -> str:
    """'' = gestures may start; else why not. Rules so nothing clashes:
    - study session: the study does its own body language (and the decision texts get none at all),
      only free answers in the question window with the local model get talking hands here
    - the robot service itself refuses while the arms are busy (pointing, carrying, operator arms) or
      G1 walks, and lets go at once when a handshake / wave starts from the app."""
    try:
        from app.services import study_service
        r = study_service.runner
        if r is not None and r.state.get("active"):
            if r.state.get("phase") == "questions" and study_service.llm_provider() == "local":
                return ""
            return "study session (own body language)"
    except Exception:
        pass
    return ""


def gesture_for(text: str, ends_in_ms=None) -> None:
    """Every time G1 speaks: hands move like a person explaining. Fire and forget - talking never waits."""
    if not enabled() or not (text or "").strip():
        return
    seconds = speech_seconds(text, ends_in_ms)
    if seconds < 2.5:                      # "Yes?" etc. - no gestures for very short answers
        return
    if allowed_now():
        return
    now = time.monotonic()
    if now < _last["until"] - 1.0 and now - _last["t"] < 1.0:
        return                             # the same sentence reported twice (two speak paths)

    def go():
        try:
            code, body = robot_hub.post_json(f"{robot_hub.PICK}/api/arm/gesture",
                                             {"name": "talk", "seconds": round(seconds + 0.3, 1)}, timeout=3)
            if code == 404:                # older robot service: the first talking motion
                code, body = robot_hub.post_json(f"{robot_hub.PICK}/api/pick/talk", {"seconds": seconds}, timeout=3)
            _last["result"] = "ok" if code == 200 else str((body or {}).get("detail", code))[:80]
        except Exception as exc:
            _last["result"] = str(exc)[:80]
    _last.update(t=now, until=now + seconds)
    threading.Thread(target=go, daemon=True).start()
