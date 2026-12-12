"""
Greeter: G1 greets visitors by itself, using the extra USB webcam (Logitech C310 on PC2, port 8771).

Every ~0.7 s: webcam picture -> YOLO (vision_service) -> is a PERSON close (big in the picture) in the middle?
  - present for DWELL seconds          -> a visitor, not someone walking past
  - G1 not busy (walking, show, pointing, already talking)
  - COOLDOWN since the last greeting, and the last visitor has LEFT (gone for ABSENT_S)
  - not in quiet hours
  -> G1 says one of the greeting texts (Studio -> Interaction -> Greeter), optional gesture:
     wave, or a HANDSHAKE (G1 holds out its right hand ~3 s, then lowers the arm by itself).

Modes: off | watch (only shows in Studio whom it WOULD greet - for tuning) | greet.
Speech only by default; gestures move the arm, so they are off unless chosen, and only when G1 stands still
(the teleop server also refuses them unless G1 is in walking mode, standing, no E-stop).
Each greeting: photo in data/greeter_photos (newest 100), line in data/greeter_log.jsonl, activity event.
"""
from __future__ import annotations

import json
import os
import random
import re
import threading
import time
import urllib.request

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
SETTINGS_FILE = os.path.join(_DATA, "greeter.json")
LOG_FILE = os.path.join(_DATA, "greeter_log.jsonl")
PHOTO_DIR = os.path.join(_DATA, "greeter_photos")
MAX_PHOTOS = 100
ABSENT_S = 6.0                 # nobody near for this long = the visitor has left
PERSON_CONF = 0.5
VISIT_MIN_S = 10.0             # the app's welcome page stays at least this long
VISIT_MAX_S = 300.0            # ... and at most 5 minutes
BUSY_STATES = {"walking", "going_home", "show", "pointing", "talking"}
GESTURES = ("none", "high_wave", "face_wave", "shake_hand", "high_five")
GESTURE_LINE = {"shake_hand": {"en": "Let's shake hands!", "de": "Lass uns die Hände schütteln!"},
                "high_five": {"en": "Give me a high five!", "de": "Gib mir fünf!"}}
FOCAL_PX = 554.0               # C310 at 640x480 (~60 deg wide): focal length in pixels
PERSON_H, PERSON_W = 1.7, 0.5  # m: typical body height / width with arms
EDGE_PX = 6                    # box touching the top/bottom edge = person cut off (too close / camera low)

DEFAULT = {
    "mode": "watch",           # start safe: only watch until it is tuned
    "webcam_url": "http://192.168.123.164:8771",
    "distance_m": 2.0,         # greet people closer than this
    "dwell_s": 0.8,
    "cooldown_s": 60,
    "lang": "en",
    "gesture": "none",         # none | high_wave | face_wave | shake_hand | high_five
    "quiet_from": "",          # "HH:MM" - no greetings between quiet_from and quiet_to
    "quiet_to": "",
    "greetings_en": [
        "Hello! I'm G1, the robot of the HFU lab. Nice to meet you!",
        "Hi there! Welcome to our robotics lab. Ask me anything.",
        "Hello! I'm G1. Would you like me to show you around the lab?",
    ],
    "greetings_de": [
        "Hallo! Ich bin G1, der Roboter des HFU-Labors. Schön, dich zu sehen!",
        "Hallo und willkommen in unserem Robotik-Labor. Frag mich gerne etwas.",
        "Hallo! Ich bin G1. Soll ich dir das Labor zeigen?",
    ],
}


def _hhmm(v) -> str:
    v = str(v or "").strip()
    if not v:
        return ""
    m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", v)
    if not m:
        raise ValueError(f"time '{v}' must be HH:MM")
    return f"{int(m.group(1)):02d}:{m.group(2)}"


def clean_settings(s: dict, base: dict | None = None) -> dict:
    out = dict(base or DEFAULT)
    s = s or {}
    if "mode" in s:
        if s["mode"] not in ("off", "watch", "greet"):
            raise ValueError("mode must be off, watch or greet")
        out["mode"] = s["mode"]
    if "webcam_url" in s:
        url = str(s["webcam_url"]).strip().rstrip("/")
        if not re.fullmatch(r"https?://[A-Za-z0-9.\-]+(:\d{1,5})?", url):
            raise ValueError("webcam_url must look like http://192.168.123.164:8771")
        out["webcam_url"] = url
    for k, lo, hi in (("distance_m", 0.8, 4.0), ("dwell_s", 0.2, 10.0), ("cooldown_s", 10, 3600)):
        if k in s:
            try:
                v = float(s[k])
            except (TypeError, ValueError):
                raise ValueError(f"{k} must be a number")
            if not lo <= v <= hi:
                raise ValueError(f"{k} must be {lo} - {hi}")
            out[k] = v
    if "lang" in s:
        if s["lang"] not in ("en", "de"):
            raise ValueError("lang must be en or de")
        out["lang"] = s["lang"]
    if "wave" in s:                                    # old setting: wave on/off
        out["gesture"] = "high_wave" if s["wave"] else "none"
    if "gesture" in s:
        if s["gesture"] not in GESTURES:
            raise ValueError("gesture must be none, high_wave, face_wave, shake_hand or high_five")
        out["gesture"] = s["gesture"]
    out.pop("wave", None)
    for k in ("quiet_from", "quiet_to"):
        if k in s:
            out[k] = _hhmm(s[k])
    for k in ("greetings_en", "greetings_de"):
        if k in s:
            texts = [" ".join(str(t).split())[:240] for t in (s[k] or []) if str(t).strip()][:20]
            if not texts:
                raise ValueError("at least one greeting text per language")
            out[k] = texts
    return out


def load_settings() -> dict:
    try:
        with open(SETTINGS_FILE) as f:
            return clean_settings(json.load(f))
    except (OSError, ValueError):
        return dict(DEFAULT)


def save_settings(change: dict) -> dict:
    s = clean_settings(change, load_settings())
    os.makedirs(_DATA, exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f, indent=1)
    os.replace(tmp, SETTINGS_FILE)
    return s


def in_quiet(s: dict, t=None) -> bool:
    a, b = s.get("quiet_from"), s.get("quiet_to")
    if not a or not b:
        return False
    t = t or time.localtime()
    now = f"{t.tm_hour:02d}:{t.tm_min:02d}"
    return a <= now < b if a < b else (now >= a or now < b)


def estimate_distance(x1, y1, x2, y2, W, H) -> float:
    """Metres from the box size. Uses the body height; when the person is cut off at the top or bottom
    of the picture (close, or the webcam sits low) the height is too small, so the width decides."""
    scale_x, scale_y = W / 640.0, H / 480.0
    h, w = max(1.0, y2 - y1), max(1.0, x2 - x1)
    d_h = PERSON_H * FOCAL_PX * scale_y / h
    d_w = PERSON_W * FOCAL_PX * scale_x / w
    cut = y1 <= EDGE_PX * scale_y or y2 >= H - EDGE_PX * scale_y
    return min(d_h, d_w) if cut else d_h


def nearest_person(result: dict, distance_m: float) -> dict | None:
    """Closest person in the middle 80 % of the picture, or None. Adds an estimated distance."""
    img = result.get("image") or {}
    W, H = float(img.get("width") or 0), float(img.get("height") or 0)
    if not W or not H:
        return None
    best = None
    for d in result.get("detections") or []:
        if d.get("label") != "person" or d.get("confidence", 0) < PERSON_CONF:
            continue
        b = d.get("bbox") or {}
        x1, y1, x2, y2 = (float(b.get(k, 0)) for k in ("x1", "y1", "x2", "y2"))
        cx = (x1 + x2) / 2 / W
        if y2 <= y1 or not 0.1 <= cx <= 0.9:
            continue
        dist = estimate_distance(x1, y1, x2, y2, W, H)
        if best is None or dist < best["distance_m"]:
            best = {"distance_m": round(dist, 2), "confidence": round(float(d["confidence"]), 2),
                    "box": [round(x1 / W, 3), round(y1 / H, 3), round(x2 / W, 3), round(y2 / H, 3)],
                    "near": dist <= distance_m}
    return best


class Greeter:
    """io: snapshot(url) -> jpeg bytes, detect(jpeg) -> YOLO dict, brain_state() -> str,
    say(text, lang), wave(), event(text, detail), save(jpeg, record) -> photo name."""

    def __init__(self, io, settings=load_settings, clock=time.monotonic, rand=random.choice):
        self.io, self.settings, self.clock, self.rand = io, settings, clock, rand
        self.lock = threading.Lock()
        self.present_since: float | None = None
        self.last_seen: float | None = None
        self.last_greet: float | None = None
        self.left_since_greet = True
        self.frame: bytes | None = None
        self.frame_t = 0.0                       # time.monotonic() of the last webcam picture
        self.state = {"mode": "off", "camera": "unknown", "person": None, "status": "", "would_greet": False,
                      "greetings_today": 0, "last_text": "",
                      # one "visit" = greeting -> visitor gone AND conversation over (app welcome page)
                      "visit": {"id": 0, "active": False, "since": None, "ended": "", "talking": False,
                                "heard": "", "reply": ""}}
        self.visit_start: float | None = None
        self._day = time.strftime("%Y-%m-%d")

    MIC_PAUSE_S = 4.0     # after a greeting the 'Hey G1' mic stays deaf this long (no self-talk)

    def snapshot(self) -> dict:
        with self.lock:
            return dict(self.state)

    def _set(self, **kw):
        with self.lock:
            self.state.update(kw)

    def tick(self) -> None:
        s = self.settings()
        now = self.clock()
        day = time.strftime("%Y-%m-%d")
        if day != self._day:
            self._day = day
            self._set(greetings_today=0)
        self._set(mode=s["mode"])
        if s["mode"] == "off":
            self._set(camera="off", person=None, status="Greeter is off", would_greet=False)
            self._end_visit("greeter off")
            return
        try:
            jpeg = self.io.snapshot(s["webcam_url"])
        except Exception as exc:
            self._set(camera="offline", person=None, would_greet=False,
                      status=f"webcam not reachable ({str(exc)[:80]})")
            return
        self.frame = jpeg
        self.frame_t = time.monotonic()
        t0 = time.monotonic()
        try:
            res = self.io.detect(jpeg)
            p = nearest_person(res, s["distance_m"])
            self._set(detect_ms=int((time.monotonic() - t0) * 1000), device=res.get("device", ""))
        except Exception as exc:
            self._set(camera="ok", person=None, status=f"detector error: {str(exc)[:80]}", would_greet=False)
            return

        if p and p["near"]:
            self.present_since = self.present_since or now
            self.last_seen = now
        elif self.last_seen is None or now - self.last_seen > ABSENT_S:
            if self.present_since is not None or self.last_seen is not None:
                self.left_since_greet = True
            self.present_since, self.last_seen = None, None

        status, ready = self._decide(s, now, p)
        self._set(camera="ok", person=p, status=status, would_greet=ready)
        if ready and s["mode"] == "greet":
            self._greet(s, now, jpeg, p)
        self._update_visit(now)

    # ---------------------------------------------------------------- visit (app welcome page)
    def _talk(self) -> dict:
        fn = getattr(self.io, "talk_state", None)
        try:
            return fn() if fn else {}
        except Exception:
            return {}

    def _update_visit(self, now: float) -> None:
        if self.visit_start is None:
            return
        talk = self._talk()
        with self.lock:
            v = dict(self.state["visit"])
        v["talking"] = bool(talk.get("talking"))
        if talk.get("heard_at", 0) >= v.get("since_mono", 1e18):
            v["heard"], v["reply"] = talk.get("heard", ""), talk.get("reply", "")
        with self.lock:
            self.state["visit"] = v
        age = now - self.visit_start
        if age > VISIT_MAX_S:
            return self._end_visit("timeout")
        if self.io.brain_state() in ("walking", "going_home", "show"):
            return self._end_visit("busy")               # visitor chose a guide / show: app follows that
        if age >= VISIT_MIN_S and self.left_since_greet and not v["talking"]:
            return self._end_visit("visitor left")

    def _start_visit(self, now: float) -> None:
        self.visit_start = now
        with self.lock:
            vid = self.state["visit"]["id"] + 1
            self.state["visit"] = {"id": vid, "active": True, "since": time.strftime("%Y-%m-%dT%H:%M:%S"),
                                   "since_mono": now, "ended": "", "talking": False, "heard": "", "reply": ""}

    def _end_visit(self, why: str) -> None:
        if self.visit_start is None:
            return
        self.visit_start = None
        with self.lock:
            self.state["visit"] = {**self.state["visit"], "active": False, "ended": why, "talking": False}

    def _decide(self, s, now, p):
        if not (p and p["near"]) or self.present_since is None:
            far = f" (nearest person {p['distance_m']:.1f} m)" if p else ""
            return f"nobody close{far}", False
        stay = now - self.present_since
        if stay < s["dwell_s"]:
            return f"person at {p['distance_m']:.1f} m - waiting {s['dwell_s'] - stay:.1f} s", False
        if not self.left_since_greet:
            return "already greeted this visitor", False
        if self.last_greet is not None and now - self.last_greet < s["cooldown_s"]:
            return f"pause - next greeting in {s['cooldown_s'] - (now - self.last_greet):.0f} s", False
        if in_quiet(s):
            return "quiet hours", False
        state = self.io.brain_state()
        if state in BUSY_STATES:
            return f"G1 is busy ({state})", False
        try:
            if getattr(self.io, "moving", None) and self.io.moving():
                return "G1 is walking - no greeting", False
        except Exception:
            pass
        return ("would greet now" if s["mode"] == "watch" else "greeting"), True

    def _greet(self, s, now, jpeg, p):
        lang = s["lang"]
        text = self.rand(s["greetings_de"] if lang == "de" else s["greetings_en"])
        gesture = s.get("gesture", "none")
        if gesture in GESTURE_LINE:
            text = f"{text} {GESTURE_LINE[gesture][lang]}"
        self.last_greet, self.left_since_greet = now, False
        self._start_visit(now)
        with self.lock:
            self.state["last_text"] = text
        try:
            self.io.say(text, lang)
        except Exception as exc:
            self._set(status=f"could not speak: {exc}")
            return
        try:
            self.io.quiet_mic(self.MIC_PAUSE_S + (8.0 if gesture != "none" else 0.0))
        except Exception:
            pass
        result = ""
        if gesture != "none":
            if self.io.brain_state() in ("idle_home", "idle_away"):
                try:
                    result = self.io.gesture(gesture) or "started"
                except Exception as exc:
                    result = f"refused: {exc}"
            else:
                result = "skipped: G1 not standing still at its place"
        rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "text": text, "lang": lang,
               "distance_m": p["distance_m"], "confidence": p["confidence"],
               "gesture": gesture, "gesture_result": result}
        try:
            rec["photo"] = self.io.save(jpeg, rec)
        except Exception:
            pass
        try:
            extra = f" + {gesture.replace('_', ' ')}" if gesture != "none" else ""
            self.io.event("Greeted a visitor" + extra, f"{p['distance_m']:.1f} m - \"{text[:60]}\"")
        except Exception:
            pass
        with self.lock:
            self.state["greetings_today"] += 1
            self.state["last_text"] = text
            self.state["last_gesture"] = f"{gesture}: {result}" if gesture != "none" else ""


# ---------------------------------------------------------------- real io
class RealIO:
    def snapshot(self, url: str) -> bytes:
        with urllib.request.urlopen(f"{url}/snapshot", timeout=2.5) as r:
            data = r.read()
        if not data:
            raise RuntimeError("empty picture")
        return data

    def detect(self, jpeg: bytes) -> dict:
        from app.services.vision_service import vision_service
        # people only (COCO class 0), smaller picture: fast enough for ~5 checks per second
        r = vision_service.detect(jpeg, confidence=0.4, imgsz=416, classes=[0])
        r["device"] = vision_service.device()
        return r

    def brain_state(self) -> str:
        try:
            from app.services import study_service
            if study_service.llm_mode() != "off":
                return "show"                                  # study session: no greetings
        except Exception:
            pass
        try:
            from app.services import dance_service
            if dance_service.get().running():
                return "show"                                  # G1 is dancing: no greeting
        except Exception:
            pass
        try:
            from app.services import brain_service
            b = brain_service.get()
            return (b.snapshot() or {}).get("state", "unknown") if b else "unknown"
        except Exception:
            return "unknown"

    def moving(self) -> bool:
        """Walked with the remote / operator joystick (not only guide or show)."""
        from app.services.motion_watch import watch
        return watch.moving()

    def say(self, text: str, lang: str) -> None:
        from app.services.brain_service import RobotHw
        RobotHw().say(text, lang)

    def talk_state(self) -> dict:
        """Is a 'Hey G1' conversation going on (or G1 still speaking)? + last question/answer."""
        from app.services import voice_listener
        lis = voice_listener.get()
        if lis is None:
            return {}
        now = lis.clock()
        st = lis.state
        talking = (st.get("conversation") and now < lis.talk_until) or now < lis.mute_until
        heard_at = st.get("last_turn_at", 0.0)
        return {"talking": bool(talking), "heard": st.get("last_command") or "", "reply": st.get("last_reply") or "",
                "heard_at": heard_at}

    def quiet_mic(self, seconds: float) -> None:
        from app.services import voice_listener
        lis = voice_listener.get()
        if lis is not None:
            end = lis.mute_until
            lis.speaking.append([lis.clock(), max(end, lis.clock()) + seconds])

    def gesture(self, name: str) -> str:
        """Ask the teleop server for the arm gesture (it checks walking mode / standing still / E-stop).
        Starts ~1.5 s after the greeting begins, so G1 first says 'Let's shake hands!'."""
        from app.services import robot_hub
        time.sleep(1.5)
        code, body = robot_hub.post_json(f"{robot_hub.TELEOP}/api/teleop/voice/gesture", {"gesture": name}, timeout=4)
        if code >= 400:
            raise RuntimeError((body or {}).get("detail", f"HTTP {code}"))
        return "started"

    def event(self, text: str, detail: str) -> None:
        from app.services import activity_service
        activity_service.add_event("interaction", text, detail)

    def save(self, jpeg: bytes, rec: dict) -> str:
        os.makedirs(PHOTO_DIR, exist_ok=True)
        name = time.strftime("%Y%m%d_%H%M%S") + ".jpg"
        with open(os.path.join(PHOTO_DIR, name), "wb") as f:
            f.write(jpeg)
        for old in sorted(p for p in os.listdir(PHOTO_DIR) if p.endswith(".jpg"))[:-MAX_PHOTOS]:
            try:
                os.remove(os.path.join(PHOTO_DIR, old))
            except OSError:
                pass
        with open(LOG_FILE, "a") as f:
            f.write(json.dumps({**rec, "photo": name}) + "\n")
        return name


def live_frame(max_age_s: float = 1.0) -> bytes:
    """Webcam picture for the app's live view while G1 walks: the Greeter's own picture when it is
    fresh (no second camera request), else one picture straight from the webcam."""
    g = get()
    if g.frame and time.monotonic() - g.frame_t <= max_age_s:
        return g.frame
    url = load_settings()["webcam_url"].rstrip("/")
    with urllib.request.urlopen(f"{url}/snapshot", timeout=2.5) as r:
        data = r.read()
    if not data:
        raise RuntimeError("webcam sent no picture")
    return data


def recent(n: int = 20) -> list[dict]:
    try:
        with open(LOG_FILE) as f:
            lines = f.readlines()[-n:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def photo_path(name: str) -> str:
    if not re.fullmatch(r"\d{8}_\d{6}\.jpg", name or ""):
        raise KeyError(name)
    p = os.path.join(PHOTO_DIR, name)
    if not os.path.isfile(p):
        raise KeyError(name)
    return p


greeter: Greeter | None = None


def get() -> Greeter:
    global greeter
    if greeter is None:
        greeter = Greeter(RealIO())
    return greeter


async def run_forever() -> None:
    import asyncio
    from fastapi.concurrency import run_in_threadpool
    g = get()
    while True:
        try:
            await run_in_threadpool(g.tick)
        except Exception as exc:
            print(f"[greeter] tick failed: {exc}")
        await asyncio.sleep(0.15 if g.snapshot().get("mode") != "off" else 2.0)
