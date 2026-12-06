"""
Show mode - demo scripts built from blocks in G1 Studio and run with one button.

Blocks (steps):
  say      G1 says a sentence (EN/DE), arms gesture if switched on
  ask      G1 answers a question like a visitor asked it (AI or fixed speaking-card answer)
  gesture  wave / clap / heart / ...  (teleop visitor gesture, robot standing)
  walk     walk autonomously to a saved Lab Map destination (map localizer + planner)
  point    point at the object / target A / target B on the table (camera-guided arm)
  wait     pause N seconds
  pause    wait until the operator presses "Continue" (e.g. "let visitors ask questions")
  home     walk back to HOME (Lab Map)
  goto     walk to any point on the map (x, y), no saved destination needed
  battery  check the battery: below N % G1 walks home and the mission ends there

Missions = shows with
  repeat    run the steps N times (0 = until Stop), e.g. a patrol or an open-house loop
  schedule  start automatically on chosen days at chosen times (only when the G1 brain allows motion)
  target    "robot" (G1) or "sim" (the Simulated robot on the Lab Map - test a mission without G1)

Run modes: "auto" (step after step) or "step" (operator presses Continue after every step).
Safety: every motion step runs the same preflight as Robot Show / guide (E-stop, walking mode,
no joystick, nothing else moving); Stop cancels guide + arm at once; any failed step ends the
show. The remote stays in the operator's hand - the show never replaces it.

Shows: data/shows.json. Every run: data/show_runs.jsonl (Evaluation).
"""
from __future__ import annotations

import json
import math
import os
import re
import threading
import time
import uuid

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
SHOWS_FILE = os.path.expanduser(os.getenv("G1_SHOWS_FILE", os.path.join(_DATA, "shows.json")))
RUNS_FILE = os.path.expanduser(os.getenv("G1_SHOW_RUNS_FILE", os.path.join(_DATA, "show_runs.jsonl")))

GESTURES = ("high_wave", "face_wave", "clap", "heart", "two_hand_kiss")
TARGETS = ("object", "target_a", "target_b")
TYPES = ("say", "ask", "gesture", "walk", "point", "wait", "pause", "home", "goto", "battery", "dance", "explain")
MOTION = ("gesture", "walk", "point", "home", "goto", "dance")
MAX_SHOWS, MAX_STEPS, TEXT_MAX = 50, 40, 400
MAX_REPEAT, MAX_TIMES = 50, 6


# ---------------------------------------------------------------- storage
def _txt(v, n=TEXT_MAX) -> str:
    return " ".join(str(v or "").split())[:n]


def clean_step(s: dict) -> dict:
    t = s.get("type")
    if t not in TYPES:
        raise ValueError(f"Unknown step type '{t}'")
    out = {"type": t}
    if t in ("say", "ask"):
        k = "text" if t == "say" else "question"
        out[f"{k}_en"], out[f"{k}_de"] = _txt(s.get(f"{k}_en")), _txt(s.get(f"{k}_de"))
        if not out[f"{k}_en"] and not out[f"{k}_de"]:
            raise ValueError(f"'{t}' step needs a text")
    elif t == "gesture":
        if s.get("gesture") not in GESTURES:
            raise ValueError(f"Unknown gesture '{s.get('gesture')}'")
        out["gesture"] = s["gesture"]
    elif t == "dance":
        out["dance"] = _txt(s.get("dance"), 30)
        if not out["dance"]:
            raise ValueError("'dance' step needs a dance")
    elif t == "walk":
        out["destination"] = _txt(s.get("destination"), 60)
        if not out["destination"]:
            raise ValueError("'walk' step needs a destination")
    elif t == "explain":
        out["destination"] = _txt(s.get("destination"), 60)
        if not out["destination"]:
            raise ValueError("'explain' step needs a place")
        out["extra_en"], out["extra_de"] = _txt(s.get("extra_en")), _txt(s.get("extra_de"))
    elif t == "point":
        if s.get("target") not in TARGETS:
            raise ValueError(f"Unknown point target '{s.get('target')}'")
        out["target"] = s["target"]
    elif t == "wait":
        try:
            sec = float(s.get("seconds", 3))
        except (TypeError, ValueError):
            raise ValueError("'wait' needs seconds")
        if not 0.5 <= sec <= 300:
            raise ValueError("'wait' must be 0.5 - 300 s")
        out["seconds"] = round(sec, 1)
    elif t == "pause":
        out["text"] = _txt(s.get("text"), 120) or "Continue when ready"
    elif t == "goto":
        try:
            x, y = float(s.get("x")), float(s.get("y"))
        except (TypeError, ValueError):
            raise ValueError("'goto' needs x and y (map metres)")
        if not (math.isfinite(x) and math.isfinite(y)) or abs(x) > 500 or abs(y) > 500:
            raise ValueError("'goto' point is outside the map")
        out["x"], out["y"] = round(x, 2), round(y, 2)
        out["name"] = _txt(s.get("name"), 40)
    elif t == "battery":
        try:
            mn = int(float(s.get("min", 30)))
        except (TypeError, ValueError):
            raise ValueError("'battery' needs a minimum %")
        if not 5 <= mn <= 95:
            raise ValueError("'battery' minimum must be 5 - 95 %")
        out["min"] = mn
    return out


def clean_schedule(sc) -> dict:
    sc = sc if isinstance(sc, dict) else {}
    times = []
    for t in (sc.get("times") or [])[:MAX_TIMES]:
        m = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(t).strip())
        if not m:
            raise ValueError(f"schedule time '{t}' must be HH:MM")
        times.append(f"{int(m.group(1)):02d}:{m.group(2)}")
    days = sorted({int(d) for d in (sc.get("days") or []) if str(d).isdigit() and 0 <= int(d) <= 6})
    enabled = bool(sc.get("enabled")) and bool(times) and bool(days)
    return {"enabled": enabled, "times": sorted(set(times)), "days": days}


def clean_show(sh: dict) -> dict:
    title = _txt(sh.get("title"), 80)
    if not title:
        raise ValueError("The show needs a title")
    steps = sh.get("steps") or []
    if not isinstance(steps, list) or not steps:
        raise ValueError("The show needs at least one step")
    if len(steps) > MAX_STEPS:
        raise ValueError(f"Max {MAX_STEPS} steps per show")
    sid = re.sub(r"[^a-z0-9_-]", "", str(sh.get("id", "")).lower())[:40] or uuid.uuid4().hex[:10]
    try:
        repeat = int(sh.get("repeat", 1))
    except (TypeError, ValueError):
        raise ValueError("repeat must be a number")
    if not 0 <= repeat <= MAX_REPEAT:
        raise ValueError(f"repeat must be 0 (until Stop) - {MAX_REPEAT}")
    clean = [clean_step(s) for s in steps]
    schedule = clean_schedule(sh.get("schedule"))
    if repeat == 0 and schedule["enabled"]:
        raise ValueError("A scheduled mission needs a fixed number of rounds (not 'until Stop')")
    if repeat == 0 and any(s["type"] == "pause" for s in clean):
        pass                                            # fine: the operator is there anyway
    return {"id": sid, "title": title, "lang": sh.get("lang") if sh.get("lang") in ("en", "de") else "en",
            "description": _txt(sh.get("description"), 200), "steps": clean, "repeat": repeat,
            "schedule": schedule, "updated": time.strftime("%Y-%m-%dT%H:%M:%S")}


EXAMPLE = {
    "id": "welcome_demo", "title": "Welcome demo (example)", "lang": "en",
    "description": "Greeting, a short explanation and a wave - no walking. Good first test.",
    "steps": [
        {"type": "say", "text_en": "Hello everyone, I'm G1. Welcome to the robotics lab of Furtwangen University!",
         "text_de": "Hallo zusammen, ich bin G1. Willkommen im Robotik-Labor der Hochschule Furtwangen!"},
        {"type": "gesture", "gesture": "high_wave"},
        {"type": "ask", "question_en": "What can you do?", "question_de": "Was kannst du?"},
        {"type": "pause", "text": "Visitors may ask questions now"},
        {"type": "say", "text_en": "Thank you for visiting. Enjoy the rest of your day!",
         "text_de": "Danke für Ihren Besuch. Einen schönen Tag noch!"},
    ],
}

_file_lock = threading.Lock()


def load_shows() -> list[dict]:
    try:
        with open(SHOWS_FILE) as f:
            data = json.load(f)
        if isinstance(data, list):
            return data
    except (OSError, ValueError):
        pass
    return [dict(EXAMPLE, updated="")]


def _write(shows: list[dict]) -> None:
    os.makedirs(os.path.dirname(SHOWS_FILE), exist_ok=True)
    tmp = SHOWS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(shows, f, ensure_ascii=False, indent=1)
    os.replace(tmp, SHOWS_FILE)


def save_show(sh: dict) -> dict:
    show = clean_show(sh)
    with _file_lock:
        shows = [s for s in load_shows() if s.get("id") != show["id"]]
        if len(shows) >= MAX_SHOWS:
            raise ValueError(f"Max {MAX_SHOWS} shows")
        shows.append(show)
        _write(shows)
    return show


def delete_show(sid: str) -> None:
    with _file_lock:
        shows = load_shows()
        rest = [s for s in shows if s.get("id") != sid]
        if len(rest) == len(shows):
            raise KeyError(sid)
        _write(rest)


def get_show(sid: str) -> dict:
    for s in load_shows():
        if s.get("id") == sid:
            return s
    raise KeyError(sid)


def step_label(s: dict, lang: str = "en") -> str:
    t = s["type"]
    if t == "say":
        return "Say: " + (s.get(f"text_{lang}") or s.get("text_en") or s.get("text_de") or "")[:60]
    if t == "ask":
        return "Answer: " + (s.get(f"question_{lang}") or s.get("question_en") or s.get("question_de") or "")[:60]
    if t == "gesture":
        return "Gesture: " + s["gesture"].replace("_", " ")
    if t == "dance":
        return "Dance: " + s["dance"].replace("_", " ")
    if t == "walk":
        return "Walk to " + s["destination"].replace("_", " ")
    if t == "point":
        return "Point at " + s["target"].replace("_", " ")
    if t == "explain":
        return "Explain " + s["destination"].replace("_", " ")
    if t == "wait":
        return f"Wait {s['seconds']:g} s"
    if t == "home":
        return "Walk home"
    if t == "goto":
        return "Walk to " + (s.get("name") or f"point ({s['x']:.1f}, {s['y']:.1f})")
    if t == "battery":
        return f"Battery check (home below {s['min']} %)"
    return "Pause: " + s.get("text", "")


# ---------------------------------------------------------------- runner
class Stopped(Exception):
    pass


class EndMission(Exception):
    """A step ended the mission on purpose (battery low -> went home). Not a failure."""


class _Failed(Exception):
    def __init__(self, step: int, why: str):
        super().__init__(why)
        self.step, self.why = step, why


class ShowRunner:
    """hw: object with preflight() -> (ok, why), say(text, lang) -> seconds, ask(q, lang) -> (answer, seconds),
    gesture(name, should_stop) -> str, walk(dest, lang, should_stop) -> str, point(target, lang, should_stop) -> str,
    stop_motion(). Results: "done" or an error text."""

    def __init__(self, hw, on_change=None, runs_file: str | None = None, sleep=time.sleep, clock=time.monotonic):
        self.hw, self.on_change = hw, on_change or (lambda s: None)
        self.robot_hw = hw
        self.runs_file = runs_file or RUNS_FILE
        self.sleep, self.clock = sleep, clock
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._continue = threading.Event()
        self._thread: threading.Thread | None = None
        self.state = {"state": "idle", "show": None, "title": "", "step": -1, "steps": 0, "label": "",
                      "message": "", "mode": "auto", "lang": "en", "log": [], "labels": [],
                      "round": 1, "rounds": 1, "target": "robot", "trigger": "operator",
                      "place": "", "guest_continue": False}

    def snapshot(self) -> dict:
        with self._lock:
            return json.loads(json.dumps(self.state))

    def _set(self, **kw) -> None:
        with self._lock:
            self.state.update(kw)
        try:
            self.on_change(self.snapshot())
        except Exception:
            pass

    @property
    def busy(self) -> bool:
        return self.state["state"] in ("running", "waiting")

    def start(self, show: dict, mode: str = "auto", lang: str | None = None, start_at: int = 0,
              background: bool = True, hw=None, target: str = "robot", trigger: str = "operator") -> dict:
        if self.busy:
            raise RuntimeError("A show is already running - stop it first")
        self.hw = hw or self.robot_hw
        lang = lang if lang in ("en", "de") else show.get("lang", "en")
        steps = show["steps"]
        if not 0 <= start_at < len(steps):
            raise ValueError("start step out of range")
        self._stop.clear()
        self._continue.clear()
        self._set(state="running", show=show["id"], title=show["title"], step=start_at, steps=len(steps),
                  label="", message="", mode="step" if mode == "step" else "auto", lang=lang, log=[],
                  labels=[step_label(s, lang) for s in steps], started=time.strftime("%Y-%m-%dT%H:%M:%S"),
                  round=1, rounds=int(show.get("repeat", 1)), target="sim" if target == "sim" else "robot",
                  trigger=trigger, place="", guest_continue=False)
        if background:
            self._thread = threading.Thread(target=self._run, args=(show, lang, start_at), daemon=True)
            self._thread.start()
        else:
            self._run(show, lang, start_at)
        return self.snapshot()

    def stop(self) -> dict:
        if not self.busy:                     # never cancel motion that the show did not start
            return self.snapshot()
        self._stop.set()
        self._continue.set()
        try:
            self.hw.stop_motion()
        except Exception:
            pass
        self._set(message="Stopping…")
        return self.snapshot()

    def next(self) -> dict:
        if self.state["state"] != "waiting":
            raise RuntimeError("Nothing to continue")
        self._continue.set()
        return self.snapshot()

    def guest_next(self) -> dict:
        if self.state["state"] != "waiting" or not self.state.get("guest_continue"):
            raise RuntimeError("Nothing to continue for visitors")
        self._continue.set()
        return self.snapshot()

    def _should_stop(self) -> bool:
        return self._stop.is_set()

    def _wait(self, seconds: float) -> None:
        end = self.clock() + seconds
        while self.clock() < end:
            if self._stop.is_set():
                raise Stopped()
            self.sleep(min(0.2, max(0.0, end - self.clock())))

    def _wait_operator(self, message: str, guest: bool = False) -> None:
        """guest=True ("Wait for operator" block, e.g. questions at a place): the visitor app may
        press Continue too. Step-by-step waits stay with the operator (Studio, PIN)."""
        self._continue.clear()
        self._set(state="waiting", message=message, guest_continue=guest)
        try:
            while not self._continue.wait(0.2):
                pass
        finally:
            self._set(guest_continue=False)
        if self._stop.is_set():
            raise Stopped()
        self._set(state="running", message="")

    def _do(self, s: dict, lang: str) -> str:
        t = s["type"]
        if t in MOTION:
            ok, why = self.hw.preflight(t)
            if not ok:
                return f"not safe to move: {why}"
        if t == "say":
            text = s.get(f"text_{lang}") or s.get("text_en") or s.get("text_de")
            self._wait(self.hw.say(text, lang))
            return "done"
        if t == "explain":
            from app.services import destinations_service as dest
            try:
                d = dest.get(s["destination"])
            except KeyError:
                return f"unknown place '{s['destination']}'"
            extra = s.get(f"extra_{lang}") or s.get("extra_en") or s.get("extra_de") or ""
            text = dest.explain_text(d, lang, extra)
            self._set(message=text[:200])
            self._wait(self.hw.say(text, lang))
            return "done"
        if t == "ask":
            q = s.get(f"question_{lang}") or s.get("question_en") or s.get("question_de")
            answer, seconds = self.hw.ask(q, lang)
            self._set(message=answer[:200])
            self._wait(seconds)
            return "done"
        if t == "gesture":
            return self.hw.gesture(s["gesture"], self._should_stop)
        if t == "dance":
            return self.hw.dance(s["dance"], self._should_stop)
        if t == "walk":
            return self.hw.walk(s["destination"], lang, self._should_stop)
        if t == "point":
            return self.hw.point(s["target"], lang, self._should_stop)
        if t == "wait":
            self._wait(s["seconds"])
            return "done"
        if t == "pause":
            self._wait_operator(s.get("text") or "Continue when ready", guest=True)
            return "done"
        if t == "home":
            return self.hw.home(lang, self._should_stop)
        if t == "goto":
            return self.hw.goto_point(s["x"], s["y"], s.get("name") or "", lang, self._should_stop)
        if t == "battery":
            level = self.hw.battery()
            if level is None:
                self._set(message="Battery level unknown - check skipped")
                return "done"
            if level >= s["min"]:
                self._set(message=f"Battery {level:.0f} % - OK")
                return "done"
            ok, why = self.hw.preflight("walk")
            res = self.hw.home(lang, self._should_stop) if ok else f"not safe to move: {why}"
            if res == "stopped":
                raise Stopped()
            raise EndMission(f"Battery {level:.0f} % < {s['min']} % - " +
                             ("G1 walked home, mission ended." if res == "done" else f"could not walk home ({res})."))
        return f"unknown step {t}"

    def _run(self, show: dict, lang: str, start_at: int) -> None:
        t0, steps, result, failed = self.clock(), show["steps"], "done", None
        rounds = int(show.get("repeat", 1))          # 0 = until Stop
        i, rnd, first = start_at, 1, start_at
        try:
            while True:
                for i in range(first, len(steps)):
                    s = steps[i]
                    label = step_label(s, lang)
                    place = s.get("destination") if s["type"] in ("walk", "explain") else \
                        ("" if s["type"] in ("home", "goto") else self.state.get("place", ""))
                    self._set(step=i, label=label, message="", place=place)
                    ts = self.clock()
                    try:
                        res = self._do(s, lang)
                    except (Stopped, EndMission):
                        raise
                    except Exception as exc:
                        res = f"error: {exc}"
                    if self._stop.is_set():
                        raise Stopped()
                    entry = {"i": i, "type": s["type"], "label": label, "result": "done" if res == "done" else "failed",
                             "seconds": round(self.clock() - ts, 1), "message": "" if res == "done" else res,
                             "round": rnd}
                    self._set(log=self.state["log"] + [entry])
                    if res != "done":
                        raise _Failed(i, res)
                    last = i == len(steps) - 1 and (rounds != 0 and rnd >= rounds)
                    if self.state["mode"] == "step" and not last and s["type"] != "pause":
                        nxt = steps[i + 1] if i < len(steps) - 1 else steps[0]
                        self._wait_operator(f"Step {i + 1} done - continue with: {step_label(nxt, lang)}")
                if rounds != 0 and rnd >= rounds:
                    break
                rnd, first = rnd + 1, 0
                self._set(round=rnd, log=[], message=f"Round {rnd}" + (f" of {rounds}" if rounds else ""))
            self._set(state="done", label="", message="Show finished" if rounds == 1 else f"Finished {rnd} rounds")
        except _Failed as f:
            result, failed = "failed", f.step
            self._set(state="failed", message=f"Step {f.step + 1} failed: {f.why}")
            try:
                self.hw.stop_motion()
            except Exception:
                pass
        except EndMission as e:
            result = "ended"
            self._set(state="done", label="", message=str(e))
        except Stopped:
            result = "stopped"
            self._set(state="stopped", message=f"Stopped at step {i + 1}" + (f" (round {rnd})" if rnd > 1 else ""))
        except Exception as exc:                                    # never leave it "running"
            result, failed = "failed", i
            self._set(state="failed", message=str(exc))
        self._record(show, lang, result, failed, t0)

    def _record(self, show, lang, result, failed, t0) -> None:
        st = self.snapshot()
        rec = {"started": st.get("started"), "show": show["id"], "title": show["title"], "lang": lang,
               "mode": st["mode"], "result": result, "duration_s": round(self.clock() - t0, 1),
               "steps_total": len(show["steps"]), "steps_done": sum(1 for e in st["log"] if e["result"] == "done"),
               "failed_step": failed, "message": st["message"], "log": st["log"],
               "rounds_done": st.get("round", 1) if result in ("done", "ended") else max(0, st.get("round", 1) - 1),
               "target": st.get("target", "robot"), "trigger": st.get("trigger", "operator")}
        try:
            os.makedirs(os.path.dirname(self.runs_file), exist_ok=True)
            with open(self.runs_file, "a") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        except OSError:
            pass


def load_runs(path: str | None = None) -> list[dict]:
    out = []
    try:
        with open(path or RUNS_FILE, encoding="utf-8") as f:
            for line in f:
                try:
                    out.append(json.loads(line))
                except ValueError:
                    pass
    except OSError:
        pass
    return out


# ---------------------------------------------------------------- the real robot
class RobotHw:
    ACTIVE_GUIDE = ("starting", "planning", "recovering", "walking", "guiding", "blocked", "returning", "turning",
                    "aligning", "replanning", "waiting", "speaking", "arrived")
    END_GUIDE_OK = ("done",)
    END_GUIDE_BAD = ("aborted", "cancelled", "failed", "error")

    def __init__(self, loop=None):
        self.loop = loop

    def preflight(self, kind: str = "any"):
        from app.services import attract_service, brain_service
        b = brain_service.get()
        if b is not None:                      # one motion gate for everything (Studio -> Autonomy)
            return b.may_move("walk" if kind == "walk" else "any", by_show=True)
        return attract_service._idle()

    def _after_speech(self, text: str, ends_ms) -> float:
        from app.services import talk_gestures, voice_listener
        seconds = ends_ms / 1000.0 if isinstance(ends_ms, int) else 0.075 * len(text) + 1.0
        lst = voice_listener.get()
        if lst is not None:
            lst.remember_reply(text)
            lst.mute_for(seconds + 0.5)
        talk_gestures.gesture_for(text, ends_ms)
        return seconds + 0.4

    def say(self, text: str, lang: str) -> float:
        from app.services import content_service, interaction_control
        body = content_service.say_on_g1(text, lang)
        interaction_control.record("operator", "", text, lang, None, spoke=True, note="show")
        return self._after_speech(text, (body or {}).get("ends_in_ms"))

    def ask(self, question: str, lang: str):
        import asyncio
        from app.services.interaction_service import interaction_service
        fut = asyncio.run_coroutine_threadsafe(
            interaction_service.ask(question=question, speak=True, language=lang, source="studio"), self.loop)
        res = fut.result(timeout=120)
        ends = res.get("speech_ends_in_ms")
        answer = res.get("answer", "")
        seconds = ends / 1000.0 if isinstance(ends, int) else 0.075 * len(answer) + 1.0
        from app.services import voice_listener
        lst = voice_listener.get()
        if lst is not None:
            lst.remember_reply(answer)
            lst.mute_for(seconds + 0.5)
        return answer, seconds + 0.4

    def gesture(self, name: str, should_stop) -> str:
        from app.services import robot_hub
        code, body = robot_hub.post_json(f"{robot_hub.TELEOP}/api/teleop/voice/gesture", {"gesture": name}, timeout=4)
        if code >= 400:
            return f"gesture refused: {(body or {}).get('detail', code)}"
        end = time.monotonic() + 15
        time.sleep(1.0)
        while time.monotonic() < end:                     # wait until the gesture is over
            if should_stop():
                return "stopped"
            try:
                t = robot_hub.get_json(f"{robot_hub.TELEOP}/api/teleop/status", timeout=1.5) or {}
                if not t.get("gesture"):
                    return "done"
            except Exception:
                pass
            time.sleep(0.3)
        return "done"

    def dance(self, name: str, should_stop) -> str:
        from app.services import dance_service
        d = dance_service.get()
        try:
            d.start(name, by_show=True)
        except KeyError:
            return f"unknown dance '{name}'"
        except (PermissionError, RuntimeError) as exc:
            return f"dance refused: {exc}"
        while d.running():
            if should_stop():
                d.stop("show stopped")
                return "stopped"
            time.sleep(0.3)
        st = d.snapshot()
        return "done" if st["state"] == "done" else st.get("message") or st["state"]

    def walk(self, destination: str, lang: str, should_stop) -> str:
        from app.services import destinations_service as dest
        try:
            d = dest.get(destination)
        except KeyError:
            return f"unknown destination '{destination}'"
        payload = {k: d.get(k) for k in ("x", "y", "yaw", "name", "title_en", "title_de", "arrival_en", "arrival_de")}
        return self._guide(payload, lang, should_stop)

    def home(self, lang: str, should_stop) -> str:
        h = _home_pose()
        if not h:
            return "HOME is not set on the Lab Map"
        return self._guide({**h, "name": "home", "title_en": "my place", "title_de": "meinen Platz",
                            "arrival_en": "I'm back at my place.", "arrival_de": "Ich bin wieder an meinem Platz."},
                           lang, should_stop)

    def goto_point(self, x: float, y: float, name: str, lang: str, should_stop) -> str:
        label = name or "this point"
        return self._guide({"x": x, "y": y, "yaw": None, "name": "point", "title_en": label, "title_de": name or "diesen Punkt"},
                           lang, should_stop)

    def battery(self):
        try:
            from app.services.battery_watch import watch
            return float(watch.soc) if watch.soc is not None else None
        except Exception:
            return None

    def _guide(self, payload: dict, lang: str, should_stop) -> str:
        from app.services import robot_hub
        payload = dict(payload, lang=lang)
        code, body = robot_hub.guide_goto(payload)
        if code >= 400:
            return f"could not start walking: {(body or {}).get('detail', code)}"
        seen, t_end = False, time.monotonic() + 300
        while time.monotonic() < t_end:
            if should_stop():
                robot_hub.guide_cancel()
                return "stopped"
            try:
                g = robot_hub.guide_status() or {}
            except Exception:
                g = {}
            st = g.get("state")
            if st in self.ACTIVE_GUIDE and st != "arrived":
                seen = True
            elif seen and st in self.END_GUIDE_OK + ("arrived",):
                return "done"
            elif seen and st == "idle":
                return "done" if (g.get("progress") or 0) >= 0.99 else "walk ended early"
            elif seen and st in self.END_GUIDE_BAD:
                return f"walk {st}: {g.get('message', '')}"
            time.sleep(0.3)
        robot_hub.guide_cancel()
        return "walk timed out (5 min)"

    def point(self, target: str, lang: str, should_stop) -> str:
        from app.services import robot_hub
        code, body = robot_hub.pick_point(target, lang)
        if code >= 400:
            return f"point refused: {(body or {}).get('detail', code)}"
        seen, t_end = False, time.monotonic() + 120
        while time.monotonic() < t_end:
            if should_stop():
                robot_hub.pick_stop()
                return "stopped"
            try:
                p = robot_hub.pick_status() or {}
            except Exception:
                p = {}
            st = p.get("state")
            if st in ("looking", "moving", "approach", "hover", "pointing", "returning"):
                seen = True
            elif st == "done" and seen:
                return "done"
            elif st in ("failed", "refused", "stopped") and (seen or p.get("target") == target):
                return f"point {st}: {p.get('message', '')}"
            time.sleep(0.3)
        robot_hub.pick_stop()
        return "point timed out"

    def stop_motion(self) -> None:
        from app.services import robot_hub
        for fn in (robot_hub.guide_cancel, robot_hub.pick_stop):
            try:
                fn()
            except Exception:
                pass


def _home_pose():
    try:
        from app.services.lab_map_service import lab_map
        h = lab_map.alignment().get("home")
        return {"x": float(h["x"]), "y": float(h["y"]), "yaw": float(h.get("yaw") or 0)} if h else None
    except Exception:
        return None


class SimHw:
    """Runs a mission on the Simulated robot (Studio -> Robots): it drives on the Lab Map in straight lines,
    talks into its log, gestures/points take 2 s. Checks order, timing and destinations - not the path."""

    def __init__(self, adapter=None, home=_home_pose, sleep=time.sleep, clock=time.monotonic, timeout=240.0):
        self._adapter, self.home_pose, self.sleep, self.clock, self.timeout = adapter, home, sleep, clock, timeout

    @property
    def a(self):
        if self._adapter is None:
            from app.services import robots_service
            try:
                self._adapter = robots_service.get().adapter("sim")
            except Exception:
                raise RuntimeError("The Simulated robot is missing - add it again on the Robots page")
        return self._adapter

    def preflight(self, kind: str = "any"):
        st = self.a.status()
        return (True, "") if st.get("online") else (False, "simulated robot offline")

    def say(self, text: str, lang: str) -> float:
        self.a.speak(text, lang)
        return min(8.0, 0.06 * len(text) + 1.0)

    def ask(self, question: str, lang: str):
        answer = f"(simulation) G1 would answer: {question}"
        self.a.speak(answer, lang)
        return answer, 2.0

    def _pause(self, seconds: float, should_stop) -> str:
        end = self.clock() + seconds
        while self.clock() < end:
            if should_stop():
                return "stopped"
            self.sleep(0.1)
        return "done"

    def dance(self, name: str, should_stop) -> str:
        from app.services import dance_service
        try:
            d = dance_service.find(name)
        except KeyError:
            return f"unknown dance '{name}'"
        self.a.speak(f"(simulation) dancing {d['title_en']}", "en")
        return self._pause(min(10.0, 2.0 * len(d["moves"])), should_stop)

    def gesture(self, name: str, should_stop) -> str:
        self.a.speak(f"[gesture: {name.replace('_', ' ')}]")
        return self._pause(2.0, should_stop)

    def point(self, target: str, lang: str, should_stop) -> str:
        self.a.speak(f"[points at {target.replace('_', ' ')}]")
        return self._pause(2.0, should_stop)

    def _drive(self, x: float, y: float, name: str, should_stop) -> str:
        try:
            from app.services import nogo_service
            zones = nogo_service.load()["zones"]
            hit = next((z for z in zones if nogo_service.zone_hits(z, x, y)), None)
            if hit:
                return f"destination is inside the no-go zone '{hit['name']}'"
        except Exception:
            pass
        try:
            self.a.goto(x, y, None, name or "point")
        except Exception as exc:
            return f"could not start: {exc}"
        end = self.clock() + self.timeout
        self.sleep(0.2)
        while self.clock() < end:
            if should_stop():
                self.a.stop()
                return "stopped"
            st = self.a.status()
            p = st.get("pose") or {}
            if not st.get("busy") and p and math.hypot(p.get("x", 0) - x, p.get("y", 0) - y) < 0.3:
                return "done"
            if not st.get("busy") and st.get("mode") not in (None, "stand"):
                return f"simulated robot is in posture '{st.get('mode')}' - make it stand"
            self.sleep(0.2)
        self.a.stop()
        return "simulated walk timed out"

    def walk(self, destination: str, lang: str, should_stop) -> str:
        from app.services import destinations_service as dest
        try:
            d = dest.get(destination)
        except KeyError:
            return f"unknown destination '{destination}'"
        return self._drive(float(d["x"]), float(d["y"]), destination, should_stop)

    def home(self, lang: str, should_stop) -> str:
        h = self.home_pose()
        if not h:
            return "HOME is not set on the Lab Map"
        return self._drive(h["x"], h["y"], "home", should_stop)

    def goto_point(self, x: float, y: float, name: str, lang: str, should_stop) -> str:
        return self._drive(x, y, name or "point", should_stop)

    def battery(self):
        b = self.a.status().get("battery")
        return float(b) if b is not None else None

    def stop_motion(self) -> None:
        try:
            self.a.stop()
        except Exception:
            pass


# ---------------------------------------------------------------- schedule
class Scheduler:
    """Starts missions with an enabled schedule at their times (once per minute slot). A start is skipped -
    and written to the activity feed - when something else runs or the G1 brain does not allow motion."""

    def __init__(self, get_runner, load=load_shows, now=time.localtime, notify=None):
        self.get_runner, self.load, self.now = get_runner, load, now
        self.notify = notify or (lambda text, detail, level: None)
        self.fired: set[tuple] = set()

    def due(self, t=None) -> list[dict]:
        t = t or self.now()
        hhmm, day = f"{t.tm_hour:02d}:{t.tm_min:02d}", t.tm_wday
        out = []
        for sh in self.load():
            sc = sh.get("schedule") or {}
            if sc.get("enabled") and day in sc.get("days", []) and hhmm in sc.get("times", []):
                key = (sh["id"], t.tm_year, t.tm_yday, hhmm)
                if key not in self.fired:
                    self.fired.add(key)
                    out.append(sh)
        if len(self.fired) > 500:
            self.fired = set(list(self.fired)[-100:])
        return out

    def tick(self, t=None) -> list[str]:
        started = []
        for sh in self.due(t):
            r = self.get_runner()
            if r is None:
                continue
            if r.busy:
                self.notify(f"Scheduled mission skipped: {sh['title']}", "another show/mission is running", "warn")
                continue
            if any(s["type"] in MOTION for s in sh["steps"]):
                ok, why = r.robot_hw.preflight("walk")
                if not ok:
                    self.notify(f"Scheduled mission skipped: {sh['title']}", f"not safe to move: {why}", "warn")
                    continue
            try:
                r.start(sh, "auto", None, 0, trigger="schedule")
                started.append(sh["id"])
                self.notify(f"Scheduled mission started: {sh['title']}", "", "info")
            except Exception as exc:
                self.notify(f"Scheduled mission failed to start: {sh['title']}", str(exc), "warn")
        return started


def next_runs(shows: list[dict], t=None, limit: int = 5) -> list[dict]:
    """Upcoming scheduled starts in the next 7 days (for the Studio page)."""
    t = t or time.localtime()
    base = time.mktime(t)
    out = []
    for sh in shows:
        sc = sh.get("schedule") or {}
        if not sc.get("enabled"):
            continue
        for k in range(8):
            day = time.localtime(base + k * 86400)
            if day.tm_wday not in sc.get("days", []):
                continue
            for hhmm in sc.get("times", []):
                h, m = map(int, hhmm.split(":"))
                when = time.mktime((day.tm_year, day.tm_mon, day.tm_mday, h, m, 0, 0, 0, -1))
                if when > base:
                    out.append({"show": sh["id"], "title": sh["title"], "at": time.strftime("%a %d.%m. %H:%M", time.localtime(when)),
                                "ts": when})
    return sorted(out, key=lambda r: r["ts"])[:limit]


scheduler: Scheduler | None = None


async def run_scheduler() -> None:
    import asyncio
    global scheduler

    def notify(text, detail, level):
        try:
            from app.services import activity_service as act
            act.add_event("show", text, detail, level)
        except Exception:
            pass

    scheduler = Scheduler(lambda: runner, notify=notify)
    while True:
        try:
            await asyncio.to_thread(scheduler.tick)
        except Exception as exc:
            print(f"[missions] scheduler error: {exc}")
        await asyncio.sleep(15)


runner: ShowRunner | None = None


def get_runner(loop=None, broadcast=None) -> ShowRunner:
    global runner
    if runner is None:
        last = {"key": None}

        def changed(s: dict) -> None:
            if broadcast:
                broadcast({"type": "show", "data": s})
            key = (s.get("state"), s.get("step"), s.get("label"))
            if key == last["key"]:
                return
            last["key"] = key
            try:
                from app.services import activity_service as act
                if s["state"] == "running" and s.get("label"):
                    act.add_event("show", f"Show “{s['title']}” – step {s['step'] + 1}/{s['steps']}", s["label"])
                elif s["state"] == "waiting":
                    act.add_event("show", "Show waiting for the operator", s.get("message", ""))
                elif s["state"] in ("done", "failed", "stopped"):
                    act.add_event("show", f"Show {s['state']}: {s['title']}", s.get("message", ""),
                                  "ok" if s["state"] == "done" else "warn")
            except Exception:
                pass
        runner = ShowRunner(RobotHw(loop), on_change=changed)
    return runner
