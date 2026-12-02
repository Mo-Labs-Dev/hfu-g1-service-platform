"""
G1 brain (behaviour manager) v1 - one place that knows what G1 is doing and decides what it may do.

  * state      offline / safety_stop / manual / walking / going_home / pointing / show / talking /
               idle_home / idle_away / lost  (computed every second from the robot services)
  * may_move() one motion gate for everything (E-stop, walking mode, joystick, nothing else moving,
               for walking also: guide mode on, localization good, FAST-LIO position sane)
  * voice / app commands that always work:  "stop" · "go home" · "battery?" · "status report" ·
               "follow me" (answers: coming soon)
  * policies   (only when autonomy is switched ON in Studio, except the safety stop):
      - position lost while walking  -> stop + say so                    (always, safety)
      - battery critical while away  -> say so + walk back HOME
      - standing away from HOME for N minutes with nobody talking -> walk back HOME
Settings: data/autonomy.json (Studio -> Autonomy, PIN).
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
SETTINGS_FILE = os.path.expanduser(os.getenv("G1_AUTONOMY_FILE", os.path.join(_DATA, "autonomy.json")))
DEFAULT = {
    "enabled": False,                  # autonomous behaviours (return home, battery) - off until tested
    "auto_restart": True,              # watchdog restarts non-motion services
    "go_home_on_critical_battery": True,
    "return_home_after_min": 0,        # 0 = off
    "stop_on_position_lost": True,
    "voice_commands": True,
    "home_radius_m": 0.6,
    "walk_engine": "classic",          # "classic" (own A* guide) or "nav2"
    "auto_walking_mode": True,         # start LiDAR/FAST-LIO/guide by itself when G1 stands still on HOME
}
ACTIVE_WALK = ("starting", "planning", "recovering", "walking", "guiding", "blocked", "returning", "turning", "aligning",
               "replanning", "waiting", "speaking", "arrived")
ACTIVE_ARM = ("looking", "moving", "approach", "hover", "pointing", "returning")
_lock = threading.Lock()


# ---------------------------------------------------------------- settings
def load_settings() -> dict:
    s = dict(DEFAULT)
    try:
        with open(SETTINGS_FILE) as f:
            d = json.load(f)
        if isinstance(d, dict):
            s.update({k: d[k] for k in DEFAULT if k in d})
    except (OSError, ValueError):
        pass
    return s


def save_settings(change: dict) -> dict:
    with _lock:
        s = load_settings()
        for k in ("enabled", "auto_restart", "go_home_on_critical_battery", "stop_on_position_lost", "voice_commands",
                  "auto_walking_mode"):
            if change.get(k) is not None:
                s[k] = bool(change[k])
        if change.get("walk_engine") is not None:
            if change["walk_engine"] not in ("classic", "nav2"):
                raise ValueError("walk_engine must be classic or nav2")
            s["walk_engine"] = change["walk_engine"]
        if change.get("return_home_after_min") is not None:
            v = int(change["return_home_after_min"])
            if not 0 <= v <= 60:
                raise ValueError("return_home_after_min must be 0 - 60")
            s["return_home_after_min"] = v
        os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
        tmp = SETTINGS_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(s, f, indent=2)
        os.replace(tmp, SETTINGS_FILE)
    return s


# ---------------------------------------------------------------- voice / app commands
def _words(text: str) -> list[str]:
    return re.findall(r"[a-zäöüß0-9]+", (text or "").lower())


STOP_WORDS = {"stop", "stopp", "halt", "anhalten", "freeze"}
STOP_PHRASES = ("stand still", "stop walking", "stop moving", "bleib stehen", "steh still", "stehen bleiben", "hör auf")
HOME_PHRASES = ("go home", "go back home", "go back to your place", "go to your place", "return home", "back home",
                "geh nach hause", "zurück nach hause", "geh zurück", "geh an deinen platz", "nach hause")
BATTERY_PHRASES = ("battery", "akku", "batterie", "how much power", "wie viel strom")
STATUS_PHRASES = ("status report", "system check", "system status", "statusbericht", "systemcheck", "are all systems",
                  "are your systems", "systemstatus")
FOLLOW_PHRASES = ("follow me", "come with me", "folge mir", "folg mir", "komm mit")


QUESTION_WORDS = {"how", "where", "what", "when", "why", "which", "who", "wie", "wo", "was", "wann", "warum",
                  "welche", "welcher", "wer"}


def classify(text: str) -> str | None:
    t = " ".join(_words(text))
    w = t.split()
    if not w:
        return None
    question = w[0] in QUESTION_WORDS            # "where is the bus stop" / "wie komme ich nach Hause" -> no command
    if not question and ((len(w) <= 3 and (w[0] in STOP_WORDS or w[-1] in STOP_WORDS))
                         or any(p in t for p in STOP_PHRASES)):
        return "stop"
    if not question and any(p in t for p in FOLLOW_PHRASES):
        return "follow"
    if not question and any(p in t for p in HOME_PHRASES) and len(w) <= 7:
        return "home"
    if any(p in t for p in STATUS_PHRASES):
        return "status"
    if any(p in t for p in BATTERY_PHRASES) and len(w) <= 10:
        return "battery"
    return None


class Brain:
    """hw: object with health() -> (checks{id: state,detail}, robot{}), now() -> activity now,
    stop_all(), go_home(lang) -> (ok, why), say(text, lang), home() -> {x,y,yaw}|None,
    battery_level() -> str, last_talk_age() -> seconds|None."""

    def __init__(self, hw, settings=load_settings, emit=None, clock=time.monotonic):
        self.hw, self.settings, self.clock = hw, settings, clock
        self.emit = emit or (lambda kind, text, detail="", level="info": None)
        self.state, self.since, self.detail = "starting", clock(), ""
        self.away_since: float | None = None
        self.lost_ticks = 0
        self.battery_home_done = False
        self.idle_home_done = False
        self.last_action = ""

    # ------------------------------------------------------------ motion gate
    def may_move(self, kind: str = "any", by_show: bool = False) -> tuple[bool, str]:
        checks, robot = self.hw.health()
        st = lambda cid: (checks.get(cid) or ("unknown", ""))[0]
        if st("teleop") == "fail":
            return False, "the walking control (teleop) is not running"
        if robot.get("estop"):
            return False, "the E-stop is active"
        if robot.get("fsm") != 500:
            return False, "I am not in walking mode"
        if robot.get("joystick"):
            return False, "someone is using the joystick"
        now = self.hw.now() or {}
        walk, arm, show = now.get("walk") or {}, now.get("arm") or {}, now.get("show") or {}
        if walk.get("state") in ACTIVE_WALK:
            return False, "I am already walking"
        if arm.get("state") in ACTIVE_ARM:
            return False, "my arm is moving"
        if not by_show and show.get("state") in ("running", "waiting"):
            return False, "a show is running"
        if kind in ("walk", "home"):
            if st("guide") != "ok":
                return False, "guide mode is not started"
            if self.settings().get("walk_engine") == "nav2" and st("nav2") not in ("ok", "warn"):
                return False, "Nav2 is selected but not running (Autonomy → Start Nav2)"
            if st("position") == "fail":
                return False, "my FAST-LIO position is broken – restart guide mode on HOME"
            if st("localizer") == "fail":
                return False, "I don't know where I am on the map"
            if kind == "walk" and self.hw.battery_level() == "critical":
                return False, "my battery is too low – I can only walk back home"
        return True, ""

    # ------------------------------------------------------------ commands
    def command(self, text: str, lang: str = "en") -> str | None:
        """Returns the reply if the text is a brain command, else None (-> normal handling)."""
        s = self.settings()
        kind = classify(text)
        if kind is None or (not s["voice_commands"] and kind != "stop"):
            return None
        de = lang == "de"
        if kind == "stop":
            self.hw.stop_all()
            self._act("Stopped by voice / app command", text)
            return "Okay, ich bleibe stehen." if de else "Okay, I'm stopping."
        if kind == "follow":
            return ("Folgen kann ich noch nicht – das lerne ich im Dezember. Ich kann Sie aber führen: "
                    "sagen Sie zum Beispiel 'Bring mich zur Kaffeemaschine'." if de else
                    "I can't follow people yet – I'm learning that in December. But I can guide you: "
                    "say for example 'take me to the coffee machine'.")
        if kind == "battery":
            soc = (self.hw.health()[1] or {}).get("battery")
            if soc is None:
                return "Ich kann meinen Akku gerade nicht lesen." if de else "I can't read my battery right now."
            return f"Mein Akku ist bei {round(soc)} Prozent." if de else f"My battery is at {round(soc)} percent."
        if kind == "status":
            checks, _ = self.hw.health()
            bad = [cid for cid, (state, _d) in checks.items() if state == "fail"]
            if not bad:
                return "Alle Systeme laufen." if de else "All my systems are running."
            names = ", ".join(b.replace("_", " ") for b in bad)
            return f"Probleme mit: {names}." if de else f"I have a problem with: {names}."
        if kind == "home":
            # by distance, not by state: right after "Hey G1, go home" the state is "talking"
            if self.state == "idle_home" or self.home_distance() is not None and \
                    self.home_distance() <= self.settings()["home_radius_m"]:
                return "Ich bin schon an meinem Platz." if de else "I'm already at my place."
            ok, why = self.may_move("home")
            if not ok:
                return f"Ich kann gerade nicht laufen: {why}." if de else f"I can't walk right now: {why}."
            ok, why = self.hw.go_home(lang)
            if not ok:
                return f"Das ging nicht: {why}." if de else f"That did not work: {why}."
            self._act("Going home (command)", text)
            return "Okay, ich gehe zurück an meinen Platz." if de else "Okay, I'm going back to my place."
        return None

    def home_distance(self) -> float | None:
        pose, home = (self.hw.now() or {}).get("pose"), self.hw.home()
        if pose and home and all(k in pose for k in ("x", "y")):
            return math.hypot(pose["x"] - home["x"], pose["y"] - home["y"])
        return None

    # ------------------------------------------------------------ state + policies
    def _compute(self) -> tuple[str, str]:
        checks, robot = self.hw.health()
        now = self.hw.now() or {}
        walk, arm, show = now.get("walk") or {}, now.get("arm") or {}, now.get("show") or {}
        st = lambda cid: (checks.get(cid) or ("unknown", ""))[0]
        if st("teleop") == "fail":
            return "offline", "walking control not running"
        if robot.get("estop"):
            return "safety_stop", "E-stop active"
        if walk.get("state") in ACTIVE_WALK:
            if st("position") == "fail" or st("localizer") == "fail":
                return "lost", "position lost while walking"
            route = str(walk.get("route") or "")
            if route.strip() in ("home",) or walk.get("state") == "returning":
                return "going_home", walk.get("message", "")
            return "walking", f"{walk.get('state')} – {route}"
        if arm.get("state") in ACTIVE_ARM:
            return "pointing", str(arm.get("target") or "")
        if show.get("state") in ("running", "waiting"):
            return "show", str(show.get("label") or show.get("title") or "")
        if robot.get("fsm") != 500 or robot.get("joystick"):
            return "manual", "joystick / not in walking mode"
        age = self.hw.last_talk_age()
        if age is not None and age < 20:
            return "talking", ""
        pose, home = (now.get("pose") or None), self.hw.home()
        if pose and home and all(k in pose for k in ("x", "y")):
            d = math.hypot(pose["x"] - home["x"], pose["y"] - home["y"])
            r = self.settings()["home_radius_m"]
            return ("idle_home", "at HOME") if d <= r else ("idle_away", f"{d:.1f} m from HOME")
        return "idle_home" if st("guide") == "off" else "idle_away", ""

    def tick(self) -> None:
        state, detail = self._compute()
        now = self.clock()
        if state != self.state:
            self.state, self.since = state, now
            self.emit("brain", f"G1 is now: {state.replace('_', ' ')}", detail)
        self.detail = detail
        s = self.settings()
        # safety: position lost while walking -> stop (2 ticks to ignore one bad reading)
        self.lost_ticks = self.lost_ticks + 1 if state == "lost" else 0
        if self.lost_ticks == 2 and s["stop_on_position_lost"]:
            self.hw.stop_all()
            self.hw.say("I lost my position. I'm stopping here.", "en")
            self._act("Safety stop: position lost while walking", detail, "warn")
        # away-from-home bookkeeping
        if state == "idle_away":
            if self.away_since is None:
                self.away_since = now
        elif state in ("idle_home", "going_home"):
            self.away_since = None
            self.idle_home_done = False
            if state == "idle_home":
                self.battery_home_done = False
        if not s["enabled"]:
            return
        if state == "idle_away" and s["go_home_on_critical_battery"] and not self.battery_home_done \
                and self.hw.battery_level() == "critical":
            self.battery_home_done = True
            ok, why = self.may_move("home")
            if ok:
                self.hw.say("My battery is low. I'm going back to my place.", "en")
                ok, why = self.hw.go_home("en")
            self._act("Battery critical: going home" if ok else f"Battery critical, could not go home: {why}", "",
                      "warn")
        elif state == "idle_away" and s["return_home_after_min"] > 0 and not self.idle_home_done \
                and self.away_since is not None and now - self.away_since >= 60 * s["return_home_after_min"]:
            self.idle_home_done = True
            ok, why = self.may_move("home")
            if ok:
                ok, why = self.hw.go_home("en")
            self._act(f"Nobody here for {s['return_home_after_min']} min: going home" if ok
                      else f"Wanted to go home but: {why}", "")

    def _act(self, text: str, detail: str = "", level: str = "info") -> None:
        self.last_action = f"{time.strftime('%H:%M:%S')} {text}"
        self.emit("brain", text, detail, level)

    def snapshot(self) -> dict:
        return {"state": self.state, "detail": self.detail, "for_s": round(self.clock() - self.since),
                "away_for_s": round(self.clock() - self.away_since) if self.away_since is not None else None,
                "last_action": self.last_action, "settings": self.settings()}


# ---------------------------------------------------------------- the real robot
class RobotHw:
    def health(self):
        from app.services import health_service
        w = health_service.get()
        if w is None:
            return {}, {}
        snap = w.snapshot()
        return {c["id"]: (c["state"], c["detail"]) for c in snap["checks"]}, snap["robot"] or {}

    def now(self):
        from app.services import activity_service
        return activity_service.tracker.now

    def stop_all(self):
        from app.services import robot_hub, show_service
        if show_service.runner is not None:
            show_service.runner.stop()
        for fn in (robot_hub.guide_cancel, robot_hub.pick_stop):
            try:
                fn()
            except Exception:
                pass

    def home(self):
        try:
            from app.services.lab_map_service import lab_map
            h = lab_map.alignment().get("home")
            return {"x": float(h["x"]), "y": float(h["y"]), "yaw": float(h.get("yaw") or 0)} if h else None
        except Exception:
            return None

    def go_home(self, lang: str):
        from app.services import robot_hub
        h = self.home()
        if not h:
            return False, "HOME is not set on the Lab Map"
        payload = {**h, "name": "home", "title_en": "my place", "title_de": "meinen Platz",
                   "arrival_en": "I'm back at my place.", "arrival_de": "Ich bin wieder an meinem Platz.",
                   "lang": lang}
        try:
            code, data = robot_hub.guide_goto(payload)
        except Exception as exc:
            return False, str(exc)
        return (code < 400), ("" if code < 400 else str((data or {}).get("detail", code)))

    def say(self, text, lang):
        try:
            from app.services import content_service
            content_service.say_on_g1(text, lang)
        except Exception:
            pass

    def battery_level(self):
        try:
            from app.services.battery_watch import watch
            return watch.level
        except Exception:
            return "unknown"

    def last_talk_age(self):
        from app.services import interaction_control
        items = interaction_control.recent(1)
        if not items:
            return None
        try:
            t = time.mktime(time.strptime(items[-1]["t"], "%Y-%m-%dT%H:%M:%S"))
            return time.time() - t
        except (KeyError, ValueError):
            return None


brain: Brain | None = None


def get() -> Brain | None:
    return brain


def start(broadcast=None) -> Brain:
    global brain
    from app.services import activity_service

    def emit(kind, text, detail="", level="info"):
        activity_service.add_event(kind, text, detail, level)
        if broadcast and brain is not None:
            broadcast({"type": "brain", "data": brain.snapshot()})
    brain = Brain(RobotHw(), emit=emit)
    return brain


def command(text: str, lang: str = "en") -> str | None:
    return brain.command(text, lang) if brain is not None else None


async def run_forever() -> None:
    import asyncio
    from fastapi.concurrency import run_in_threadpool
    while True:
        try:
            if brain is not None:
                await run_in_threadpool(brain.tick)
        except Exception as exc:
            print(f"[brain] tick failed: {exc}")
        try:                                           # automatic walking mode (walkmode_service)
            from app.services import walkmode_service
            await run_in_threadpool(walkmode_service.get().tick)
        except Exception as exc:
            print(f"[walkmode] tick failed: {exc}")
        await asyncio.sleep(1.0)
