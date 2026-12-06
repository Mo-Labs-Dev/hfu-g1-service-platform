"""
Personal space: when a person comes too close, G1 kindly asks them to keep their distance and the
visitor app shows a full page ("Please keep about 2 metres away from me - for your safety").

  distance   nearest person in front of G1's webcam (Greeter detector, estimated from the picture;
             needs the Greeter on - otherwise "no camera")
  how close  space_moving_m while G1 walks / moves its arms / shows / dances,
             space_standing_m while it just stands (people talk to it then) - Settings page
  when       closer than that for HOLD_S -> warning ON (spoken once, again after REPEAT_*_S if they
             stay); farther than limit + CLEAR_MARGIN_M (or nobody seen) for CLEAR_S -> OFF

  handshake  greeting and safety work together: when G1 itself invites contact (handshake / high
             five from the Greeter or a visitor's request) the reminder pauses for CONTACT_GRACE_S
             - only while G1 stands; while it moves the distance always counts

This is courtesy and information, never a safety function: G1's own stop rules and the
operator's remote stay in charge.

  GET /api/space   {"active", "distance_m", "keep_m", "moving", "camera", "text_en", "text_de", ...}
"""
from __future__ import annotations

import threading
import time

HOLD_S = 1.0
CLEAR_S = 2.0
CLEAR_MARGIN_M = 0.3
REPEAT_STANDING_S = 30.0
REPEAT_MOVING_S = 12.0
FRESH_S = 3.0
MOVING_STATES = ("walking", "going_home", "pointing", "show")
CONTACT_GESTURES = ("shake_hand", "high_five", "hug")
CONTACT_GRACE_S = 20.0
GREET_FIRST_S = 10.0       # a new visitor is greeted FIRST; the reminder waits until the greeting is said
GREET_WAIT_MAX_S = 8.0     # ... but never longer than this (greeter paused / busy -> reminder anyway)

_WORDS_EN = {0.5: "half a metre", 1.0: "one metre", 1.5: "one and a half metres", 2.0: "two metres",
             2.5: "two and a half metres", 3.0: "three metres", 3.5: "three and a half metres", 4.0: "four metres"}
_WORDS_DE = {0.5: "einen halben Meter", 1.0: "einen Meter", 1.5: "eineinhalb Meter", 2.0: "zwei Meter",
             2.5: "zweieinhalb Meter", 3.0: "drei Meter", 3.5: "dreieinhalb Meter", 4.0: "vier Meter"}


def metres(m: float, lang: str) -> str:
    key = min(_WORDS_EN, key=lambda k: abs(k - m))
    return (_WORDS_DE if lang == "de" else _WORDS_EN)[key]


def texts(keep_m: float, moving: bool) -> dict:
    en_m, de_m = metres(keep_m, "en"), metres(keep_m, "de")
    if moving:
        return {"en": f"For your safety, please keep about {en_m} away from me while I am moving. Thank you!",
                "de": f"Zu Ihrer Sicherheit halten Sie bitte etwa {de_m} Abstand, während ich mich bewege. Danke!"}
    return {"en": f"For your safety, please keep about {en_m} away from me. Thank you!",
            "de": f"Zu Ihrer Sicherheit halten Sie bitte etwa {de_m} Abstand zu mir. Danke!"}


class Space:
    """io: person() -> (distance_m | None, camera_state), moving() -> bool, say(text, lang),
    lang() -> 'en'|'de', settings() -> dict, emit(event dict),
    contact() -> True while G1 itself invites contact (handshake / high five)."""

    def __init__(self, io, clock=time.monotonic):
        self.io, self.clock = io, clock
        self.lock = threading.Lock()
        self.close_since: float | None = None
        self.clear_since: float | None = None
        self.last_spoken: float | None = None
        self.last_contact: float | None = None
        self.greet_wait_since: float | None = None
        self.state = {"active": False, "distance_m": None, "keep_m": None, "moving": False,
                      "camera": "unknown", "enabled": True, "text_en": "", "text_de": "", "warnings_today": 0}
        self._day = time.strftime("%Y-%m-%d")

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.state)

    def _set(self, **kw):
        with self.lock:
            self.state.update(kw)

    def tick(self) -> None:
        s = self.io.settings()
        now = self.clock()
        if time.strftime("%Y-%m-%d") != self._day:
            self._day = time.strftime("%Y-%m-%d")
            self._set(warnings_today=0)
        if not s.get("space_enabled", True):
            self.close_since = self.clear_since = None
            self._set(enabled=False, active=False, distance_m=None)
            return
        dist, camera = self.io.person()
        moving = bool(self.io.moving())
        keep = float(s["space_moving_m"] if moving else s["space_standing_m"])
        try:
            if getattr(self.io, "contact", None) and self.io.contact():
                self.last_contact = now
        except Exception:
            pass
        invited = (not moving and self.last_contact is not None and now - self.last_contact < CONTACT_GRACE_S)
        try:
            greeting = bool(getattr(self.io, "greeting_first", None) and self.io.greeting_first())
        except Exception:
            greeting = False
        if greeting and dist is not None and dist < keep:
            self.greet_wait_since = self.greet_wait_since if self.greet_wait_since is not None else now
            if now - self.greet_wait_since > GREET_WAIT_MAX_S:
                greeting = False                          # greeting is not coming: remind anyway
        elif not greeting:
            self.greet_wait_since = None
        invited = invited or (not moving and greeting)
        t = texts(keep, moving)
        self._set(enabled=True, camera=camera, distance_m=None if dist is None else round(dist, 2),
                  keep_m=keep, moving=moving, text_en=t["en"], text_de=t["de"], contact=invited)
        active = self.snapshot()["active"]
        if invited:                       # G1 asked for a handshake: coming close is welcome now
            self.close_since = self.clear_since = None
            if active:
                self._set(active=False)
                self.io.emit({"type": "space", "data": {"active": False}})
            return
        if dist is not None and dist < keep:
            self.clear_since = None
            self.close_since = self.close_since if self.close_since is not None else now
            if not active and now - self.close_since >= HOLD_S:
                self._set(active=True, warnings_today=self.snapshot()["warnings_today"] + 1)
                self.io.emit({"type": "space", "data": {"active": True, "keep_m": keep, "distance_m": round(dist, 2)}})
                active = True
            if active:
                try:
                    if getattr(self.io, "light", None):
                        self.io.light("attention")        # orange head light while too close
                except Exception:
                    pass
                repeat = REPEAT_MOVING_S if moving else REPEAT_STANDING_S
                if self.last_spoken is None or now - self.last_spoken >= repeat:
                    lang = self.io.lang()
                    try:
                        self.io.say(t["de" if lang == "de" else "en"], lang)
                    except Exception:
                        pass
                    self.last_spoken = now
            return
        self.close_since = None
        if active and (dist is None or dist >= keep + CLEAR_MARGIN_M):
            self.clear_since = self.clear_since if self.clear_since is not None else now
            if now - self.clear_since >= CLEAR_S:
                self._set(active=False)
                self.clear_since = None
                self.io.emit({"type": "space", "data": {"active": False}})
        elif not active:
            self.clear_since = None


# ---------------------------------------------------------------- wiring
class RealIO:
    def __init__(self, broadcast=None):
        self.broadcast = broadcast or (lambda ev: None)

    def settings(self):
        from app.services import settings_service
        return settings_service.load()

    def person(self):
        try:
            from app.services import greeter_service
            g = greeter_service.get()
            snap = g.snapshot()
            if snap.get("mode") == "off":
                return None, "off"
            if time.monotonic() - g.frame_t > FRESH_S:
                return None, snap.get("camera", "offline")
            p = snap.get("person")
            return (float(p["distance_m"]) if p else None), "ok"
        except Exception:
            return None, "error"

    def contact(self):
        """G1 invites contact right now: a handshake / high five is playing, or the Greeter just
        greeted with one."""
        try:
            from app.services import robot_hub
            st = robot_hub.get_json(f"{robot_hub.TELEOP}/api/teleop/status", timeout=0.8)
            if isinstance(st, dict) and st.get("gesture") in CONTACT_GESTURES:
                return True
        except Exception:
            pass
        try:
            from app.services import greeter_service
            g = greeter_service.get()
            if greeter_service.load_settings().get("gesture") in CONTACT_GESTURES and g.last_greet is not None \
                    and g.clock() - g.last_greet < CONTACT_GRACE_S:
                return True
        except Exception:
            pass
        return False

    def greeting_first(self):
        """The Greeter is about to greet this person, or is greeting right now: hello first,
        the distance reminder only afterwards."""
        try:
            from app.services import greeter_service
            g = greeter_service.get()
            snap = g.snapshot()
            if snap.get("mode") != "greet":
                return False
            if g.last_greet is not None and g.clock() - g.last_greet < GREET_FIRST_S:
                return True                                   # greeting is being said
            st = str(snap.get("status") or "")
            # about to greet: the person is waiting out the short dwell time, or greeting now
            return st.startswith("person at") or st == "greeting"
        except Exception:
            return False

    def moving(self):
        try:
            from app.services.motion_watch import watch
            if watch.moving():                      # also walked with the remote
                return True
        except Exception:
            pass
        try:
            from app.services import brain_service
            b = brain_service.get()
            if b is not None and b.state in MOVING_STATES:
                return True
        except Exception:
            pass
        try:
            from app.services import robot_hub
            st = robot_hub.get_json(f"{robot_hub.PICK}/api/arm/status", timeout=0.8)
            if isinstance(st, dict) and st.get("active"):
                return True
        except Exception:
            pass
        try:
            from app.services import dance_service
            d = dance_service.get().snapshot()
            if d.get("state") in ("starting", "dancing"):
                return True
        except Exception:
            pass
        return False

    def lang(self):
        try:
            from app.services import settings_service
            forced = settings_service.forced_robot_lang()
            if forced:
                return forced
            from app.services import greeter_service
            return greeter_service.load_settings().get("lang", "en")
        except Exception:
            return "en"

    def say(self, text, lang):
        """Queued: the reminder never cuts off or blocks a greeting / an answer."""
        from app.services import robot_hub
        from app.services.content_service import _tell_listener
        code, body = robot_hub.post_json(f"{robot_hub.VOICE}/speak",
                                         {"text": text, "lang": lang, "queue": True}, timeout=5)
        if code < 400:
            _tell_listener(text, body or {})

    def light(self, state):
        from app.services.head_light import light
        light.set(state, ttl=6.0)

    def emit(self, ev):
        try:
            self.broadcast(ev)
        except Exception:
            pass


_space: Space | None = None


def get() -> Space:
    global _space
    if _space is None:
        _space = Space(RealIO())
    return _space


def start(broadcast=None) -> Space:
    global _space
    _space = Space(RealIO(broadcast))
    return _space


async def run_forever() -> None:
    import asyncio
    from fastapi.concurrency import run_in_threadpool
    while True:
        try:
            await run_in_threadpool(get().tick)
        except Exception as exc:
            print(f"[space] tick failed: {exc}")
        await asyncio.sleep(0.5)
