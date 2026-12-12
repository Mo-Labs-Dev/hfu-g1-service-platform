"""Someone says "Hi G1" / "Hallo" -> G1 greets like a person: it finds the person with the webcam and
raises an open hand towards them (or waves when it sees nobody), and says hello.

- Only pure greetings ("hallo", "hi G1", "guten Morgen") - a greeting with a question goes to the chat.
- Never during a study session (the voice listener does not even get here then).
- Arm moves go through the robot's arm service with all its checks (walking mode, standing still, no
  E-stop, arms not busy; a handshake from the app takes over at once).
- A real handshake only when someone asks for it AND "Handshake allowed" is on in Studio (off by default).
"""
from __future__ import annotations

import re
import time

GREETING = re.compile(
    r"^(hi|hello|hallo|hey|hallöchen|hey there|guten (morgen|tag|abend)|moin( moin)?|servus|grüß gott|"
    r"grüezi|good (morning|afternoon|evening)|hello there|hi there|na)( (g1|g ?one|gee one|roboter|robot|du|"
    r"zusammen|everyone|all))?$")
HANDSHAKE_KEYS = ("shake_hand", "high_five")
REPLY = {
    "de": ["Hallo! Schön, dass Sie da sind. Wie kann ich Ihnen helfen?",
           "Hallo und herzlich willkommen im Labor!", "Hallo! Ich freue mich, Sie zu sehen."],
    "en": ["Hello! Nice to see you. How can I help you?", "Hi, and welcome to our lab!",
           "Hello! I'm happy to see you."],
}
_n = {"i": 0}
last: dict = {}


def is_greeting(text: str) -> bool:
    t = re.sub(r"[^\wäöüß ]+", " ", (text or "").lower())
    t = " ".join(t.split())
    return bool(t) and len(t.split()) <= 4 and bool(GREETING.match(t))


def find_person() -> dict | None:
    """Nearest person in the webcam picture -> {yaw, pitch, distance_m} (camera geometry from Studio)."""
    from app.services import greeter_service, object_service
    g = greeter_service.get()
    jpeg = greeter_service.live_frame(max_age_s=0.5)
    res = g.io.detect(jpeg)
    p = greeter_service.nearest_person(res, 4.0)
    if not p:
        return None
    x1, y1, x2, y2 = p["box"]
    geo = object_service.camera_geometry()
    # aim at the upper body (about chest height), not the middle of the box (legs are often cut off)
    yaw, pitch = object_service.bearing((x1 + x2) / 2 * 640, (y1 + (y2 - y1) * 0.3) * 480, 640, 480, geo)
    return {"yaw": yaw, "pitch": pitch, "distance_m": p["distance_m"]}


def greet(lang: str, hw=None) -> tuple[str, float]:
    """Body language + spoken hello. Returns (reply, seconds) like the voice listener's dispatch."""
    from app.services import interaction_control, robot_hub
    de = lang == "de"
    reply = REPLY["de" if de else "en"][_n["i"] % 3]
    _n["i"] += 1
    how = "no arms"
    if interaction_control.load_settings()["greet_hands"]:
        person = None
        try:
            person = find_person()
        except Exception as exc:
            how = f"camera: {str(exc)[:60]}"
        try:
            if person and 0.6 <= person["distance_m"] <= 4.0:
                arm = "right" if person["yaw"] >= 0 else "left"
                code, body = robot_hub.post_json(
                    f"{robot_hub.PICK}/api/arm/point_side",
                    {"yaw": person["yaw"], "pitch": max(-5.0, min(15.0, person["pitch"])), "seconds": 2.5, "arm": arm},
                    timeout=3)
                how = (f"open hand to person at {person['yaw']:+.0f} deg, {person['distance_m']:.1f} m"
                       if code == 200 else f"refused: {(body or {}).get('detail', code)}")
            else:
                code, body = robot_hub.post_json(f"{robot_hub.PICK}/api/arm/gesture",
                                                 {"name": "wave", "seconds": 5}, timeout=3)
                how = "wave" if code == 200 else f"wave refused: {(body or {}).get('detail', code)}"
        except Exception as exc:
            how = f"arms: {str(exc)[:60]}"
    try:                                       # gestures False: the greeting gesture is already running
        code, body = robot_hub.post_json(f"{robot_hub.VOICE}/speak", {"text": reply, "lang": lang, "gestures": False},
                                         timeout=5)
        ends = (body or {}).get("ends_in_ms") if isinstance(body, dict) else None
    except Exception:
        ends = None
    last.update(t=time.time(), how=how, lang=lang)
    try:
        interaction_control.record("mic", "(greeting)", reply, lang, None, spoke=True, note=how[:60])
    except Exception:
        pass
    return reply, (ends / 1000.0 if isinstance(ends, int) else 0.08 * len(reply) + 0.8)


def handshake_allowed() -> bool:
    from app.services import interaction_control
    return interaction_control.load_settings()["handshake"]
