"""G1 dance (Interaction -> Dance, app -> Entertainment, Shows -> "Dance" block).

A dance = music on G1's own speaker + leg moves + arm moves, in turn.
  leg moves: small side steps, wiggles, steps forward/back, turns - sent as walking speeds to
             G1's normal walking controller (it keeps the balance; max 0.2 m/s sideways,
             0.4 rad/s turning), like the joystick: Robo Studio is the operator for the dance
  arm moves: G1's built-in arm actions (wave, clap, heart, kiss)
Safety: Autonomy motion gate before starting (walking mode, no E-stop, nobody walking it),
the operator's Robot Show switch must be on, nobody closer than 1.5 m in front of G1's webcam;
while dancing: E-stop, someone coming closer than 1 m, a lost connection or STOP -> legs stop at
once (teleop dead-man 0.3 s), music stops, a running arm move finishes (2-4 s). Left/right moves
cancel out, so G1 ends roughly where it started. Needs ~1.5 m free around G1.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
CUSTOM_FILE = os.path.join(_DATA, "dances.json")
ARM_MOVES = ("high_wave", "face_wave", "clap", "heart", "two_hand_kiss")
# leg moves: list of (seconds, x, y, yaw) - each -1..1 of the teleop limits; 0,0,0 = stand (G1 keeps stepping briefly)
LEG_MOVES: dict[str, list[tuple[float, float, float, float]]] = {
    "side_steps": [(1.0, 0, 1, 0), (0.4, 0, 0, 0), (1.0, 0, -1, 0), (0.4, 0, 0, 0)] * 2,
    "wiggle": [(0.5, 0, 0, 1), (0.5, 0, 0, -1)] * 4 + [(0.4, 0, 0, 0)],
    "march": [(0.8, 0.3, 0, 0), (0.8, -0.6, 0, 0)] * 3 + [(0.4, 0, 0, 0)],
    "step_fwd_back": [(1.2, 0.6, 0, 0), (0.5, 0, 0, 0), (1.6, -1, 0, 0), (0.5, 0, 0, 0)],
    "turn_left": [(4.0, 0, 0, 1), (0.5, 0, 0, 0)],
    "turn_right": [(4.0, 0, 0, -1), (0.5, 0, 0, 0)],
    "spin": [(15.7, 0, 0, 1), (0.6, 0, 0, 0)],
}
MOVES = ARM_MOVES + tuple(LEG_MOVES)
MOVE_TEXT = {"high_wave": "👋 Wave", "face_wave": "🙋 Chest wave", "clap": "👏 Clap",
             "heart": "❤️ Heart", "two_hand_kiss": "😘 Kiss",
             "side_steps": "↔️ Side steps", "wiggle": "〰️ Wiggle", "march": "🦶 Step in place",
             "step_fwd_back": "↕️ Step forward & back", "turn_left": "↪️ Turn left",
             "turn_right": "↩️ Turn right", "spin": "🔄 Spin (full circle)"}
START_CLEAR_M = 1.5           # nobody closer than this in front of G1 when it starts
CLOSE_M = 1.0                 # someone comes closer while dancing -> stop
MAX_CUSTOM = 20

BUILTIN = [
    {"name": "party", "emoji": "🎉", "title_en": "Party Wave", "title_de": "Party-Welle",
     "music": "party_beat", "builtin": True,
     "moves": ["side_steps", "clap", "wiggle", "high_wave", "march", "heart", "turn_left", "turn_right",
               "two_hand_kiss"]},
    {"name": "groove", "emoji": "🤖", "title_en": "Robot Groove", "title_de": "Roboter-Groove",
     "music": "robot_groove", "builtin": True,
     "moves": ["wiggle", "face_wave", "side_steps", "clap", "step_fwd_back", "high_wave", "spin",
               "two_hand_kiss"]},
    {"name": "heart", "emoji": "❤️", "title_en": "Heart Song", "title_de": "Herz-Song",
     "music": "heart_song", "builtin": True,
     "moves": ["heart", "side_steps", "face_wave", "turn_left", "turn_right", "heart", "two_hand_kiss"]},
]


# ---------------------------------------------------------------- dances (built-in + own)
def clean_dance(d: dict) -> dict:
    name = str(d.get("name") or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9_-]{2,30}", name):
        raise ValueError("name: 2-30 letters / digits / - _")
    if name in {b["name"] for b in BUILTIN}:
        raise ValueError(f"'{name}' is a built-in dance")
    music = str(d.get("music") or "")
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,60}", music):
        raise ValueError("choose a music")
    moves = [m for m in (d.get("moves") or []) if m in MOVES]
    if not 1 <= len(moves) <= 30:
        raise ValueError("1-30 moves")
    t = lambda k: " ".join(str(d.get(k) or "").split())[:40]
    return {"name": name, "emoji": str(d.get("emoji") or "💃")[:4], "title_en": t("title_en") or name,
            "title_de": t("title_de") or t("title_en") or name, "music": music, "moves": moves, "builtin": False}


def load_custom(path: str | None = None) -> list[dict]:
    try:
        with open(path or CUSTOM_FILE, encoding="utf-8") as f:
            data = json.load(f)
        out = []
        for d in data if isinstance(data, list) else []:
            try:
                out.append(clean_dance(d))
            except ValueError:
                pass
        return out[:MAX_CUSTOM]
    except (OSError, ValueError):
        return []


def save_custom(dances: list[dict], path: str | None = None) -> list[dict]:
    if not isinstance(dances, list) or len(dances) > MAX_CUSTOM:
        raise ValueError(f"at most {MAX_CUSTOM} own dances")
    clean = [clean_dance(d) for d in dances]
    if len({d["name"] for d in clean}) != len(clean):
        raise ValueError("two dances have the same name")
    path = path or CUSTOM_FILE
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(clean, f, indent=2, ensure_ascii=False)
    os.replace(tmp, path)
    return clean


def all_dances() -> list[dict]:
    return [dict(d) for d in BUILTIN] + load_custom()


def find(name: str) -> dict:
    for d in all_dances():
        if d["name"] == name:
            return d
    raise KeyError(name)


# ---------------------------------------------------------------- the dancer
class Dancer:
    """io: may_move(by_show) -> (ok, why); show_allowed() -> bool (operator's Robot Show switch);
    person_close() -> m or None; open() / close() (walking-control session); play(music) -> seconds;
    stop_music(); move(x, y, yaw); arm(name, should_stop) -> str; danger() -> "" or why; mute(seconds)."""

    def __init__(self, io, clock=time.monotonic, sleep=time.sleep, spawn=None):
        self.io, self.clock, self.sleep = io, clock, sleep
        self.spawn = spawn or (lambda fn: threading.Thread(target=fn, daemon=True, name="dance").start())
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._closed = threading.Event()
        self.state = {"state": "idle", "dance": "", "title_en": "", "title_de": "", "move": "", "done_moves": 0,
                      "total_moves": 0, "seconds": 0.0, "message": ""}
        self.started_at = 0.0

    def snapshot(self) -> dict:
        with self.lock:
            s = dict(self.state)
        if s["state"] == "dancing":
            s["elapsed"] = round(self.clock() - self.started_at, 1)
        return s

    def running(self) -> bool:
        return self.snapshot()["state"] in ("starting", "dancing")

    def _set(self, **kw):
        with self.lock:
            self.state.update(kw)

    def check(self, by_show: bool = False) -> str:
        """'' when G1 may dance now, else the reason (for the app / Studio)."""
        if self.running():
            return "G1 is already dancing"
        ok, why = self.io.may_move(by_show)
        if not ok:
            return why
        if not self.io.show_allowed():
            return "the Robot Show (demo mode) is off – switch it on in the G1 Remote operator screen"
        close = self.io.person_close()
        if close is not None and close < START_CLEAR_M:
            return f"someone is too close ({close:.1f} m) – please keep 1.5 m free around G1"
        return ""

    def start(self, name: str, by_show: bool = False) -> dict:
        dance = find(name)
        why = self.check(by_show)
        if why:
            raise PermissionError(why)
        self._stop.clear()
        self._closed.clear()
        self._set(state="starting", dance=dance["name"], title_en=dance["title_en"], title_de=dance["title_de"],
                  move="", done_moves=0, total_moves=len(dance["moves"]), message="", seconds=0.0)
        try:
            self.io.open()
        except Exception as exc:
            self._set(state="failed", message=str(exc)[:120])
            raise PermissionError(str(exc))
        try:
            seconds = float(self.io.play(dance["music"]))
        except Exception as exc:
            self._shutdown()
            self._set(state="failed", message=f"music did not start: {str(exc)[:80]}")
            raise RuntimeError(f"music did not start: {exc}")
        self.io.mute(seconds + 1.0)
        self.started_at = self.clock()
        self._set(state="dancing", seconds=round(seconds, 1))
        self.spawn(lambda: self._run(dance, seconds))
        return self.snapshot()

    def _shutdown(self) -> None:
        if self._closed.is_set():
            return
        self._closed.set()
        for fn in (lambda: self.io.move(0, 0, 0), self.io.close):
            try:
                fn()
            except Exception:
                pass

    def stop(self, why: str = "stopped") -> dict:
        was = self.running()
        self._stop.set()
        if was:
            try:
                self.io.stop_music()
            except Exception:
                pass
            self._shutdown()
            self._set(state="stopped", move="", message=why)
        return self.snapshot()

    def _legs(self, profile, end: float) -> bool:
        """Play one leg move. False when the dance must stop."""
        for seconds, x, y, yaw in profile:
            self.io.move(x, y, yaw)
            t_end = min(self.clock() + seconds, end)
            while self.clock() < t_end:
                if self._stop.is_set():
                    return False
                why = self.io.danger()
                if why:
                    self.io.move(0, 0, 0)
                    self.stop(f"stopped: {why}")
                    return False
                self.sleep(0.1)
        self.io.move(0, 0, 0)
        return True

    def _run(self, dance: dict, seconds: float) -> None:
        end = self.started_at + seconds
        moves = list(dance["moves"])
        i = done = 0
        try:
            while not self._stop.is_set() and self.clock() < end - 4.0:
                why = self.io.danger()
                if why:
                    self.stop(f"stopped: {why}")
                    return
                move = moves[i % len(moves)]
                self._set(move=move)
                if move in LEG_MOVES:
                    if not self._legs(LEG_MOVES[move], end):
                        return
                else:
                    self.io.move(0, 0, 0)
                    self.sleep(0.8)                          # legs settle before the arm move
                    res = self.io.arm(move, self._stop.is_set)
                    if res.startswith("refused"):
                        self.sleep(0.5)
                i += 1
                done += 1
                self._set(done_moves=done)
            self.io.move(0, 0, 0)
            while not self._stop.is_set() and self.clock() < end:   # let the music finish
                self.sleep(0.2)
        except Exception as exc:
            self.stop(f"stopped: {str(exc)[:80]}")
            return
        finally:
            self._shutdown()
        if not self._stop.is_set():
            self._set(state="done", move="", message=f"{done} moves")


# ---------------------------------------------------------------- real robot
class RealIO:
    def __init__(self):
        self.session = None

    def may_move(self, by_show: bool = False):
        from app.services import attract_service, brain_service
        b = brain_service.get()
        if b is not None:
            return b.may_move("any", by_show=by_show)
        return attract_service._idle()

    def show_allowed(self) -> bool:
        from app.services import robot_hub
        try:
            d = robot_hub.get_json(f"{robot_hub.TELEOP}/api/teleop/demo", timeout=1.5) or {}
        except Exception:
            return False
        return bool(d.get("demo_enabled", False))

    def person_close(self):
        """Distance of the nearest person in front of G1's webcam (Greeter picture), or None."""
        try:
            from app.services import greeter_service
            g = greeter_service.get()
            p = g.snapshot().get("person")
            if p and time.monotonic() - g.frame_t < 3:
                return float(p["distance_m"])
        except Exception:
            pass
        return None

    def open(self) -> None:
        from app.services.teleop_session import TeleopSession
        self.session = TeleopSession()
        self.session.open()

    def close(self) -> None:
        if self.session is not None:
            self.session.close()
            self.session = None

    def move(self, x, y, yaw) -> None:
        if self.session is not None:
            self.session.move(x, y, yaw)

    def danger(self) -> str:
        s = self.session
        if s is None or not s.alive:
            return (s.error if s else "") or "connection to the walking control lost"
        if s.estop():
            return "E-stop"
        close = self.person_close()
        if close is not None and close < CLOSE_M:
            return f"someone came too close ({close:.1f} m)"
        return ""

    def arm(self, name: str, should_stop) -> str:
        s = self.session
        if s is None:
            return "refused: no session"
        try:
            s.gesture(name)
        except Exception as exc:
            return f"refused: {exc}"
        t0 = time.monotonic()
        time.sleep(0.6)
        while time.monotonic() - t0 < 15:                     # until the arm move is over
            if should_stop():
                return "stopped"
            if not s.gesture_running():
                return "done"
            time.sleep(0.2)
        return "done"

    def play(self, music: str) -> float:
        from app.services import robot_hub
        code, body = robot_hub.post_json(f"{robot_hub.VOICE}/play", {"name": music}, timeout=8)
        if code >= 400 or not isinstance(body, dict):
            raise RuntimeError((body or {}).get("error") if isinstance(body, dict) else f"HTTP {code}")
        return body.get("duration_ms", 0) / 1000.0

    def stop_music(self) -> None:
        from app.services import robot_hub
        robot_hub.post_json(f"{robot_hub.VOICE}/stop", {}, timeout=3)

    def mute(self, seconds: float) -> None:
        from app.services import voice_listener
        lis = voice_listener.get()
        if lis is not None:
            lis.mute_for(seconds)


def music_list() -> list[str]:
    from app.services import robot_hub
    try:
        body = robot_hub.get_json(f"{robot_hub.VOICE}/music", timeout=2) or {}
        if isinstance(body.get("music"), list):
            return body["music"]
    except Exception:
        pass
    d = music_dir()
    try:
        return sorted(f[:-4] for f in os.listdir(d) if f.endswith(".wav"))
    except OSError:
        return []


def music_dir() -> str:
    from app.services.update_service import ROBOT_ROOT
    return os.path.expanduser(os.getenv("G1_MUSIC_DIR", str(ROBOT_ROOT / "hfu_voice" / "music")))


def add_music(name: str, data: bytes, filename: str) -> str:
    """Own music: .wav or .mp3 (needs ffmpeg) -> 16 kHz mono WAV in hfu_voice/music/."""
    import subprocess
    import tempfile
    name = re.sub(r"[^a-z0-9_-]", "_", (name or os.path.splitext(filename)[0]).strip().lower())[:40].strip("_")
    if not name:
        raise ValueError("music name missing")
    if len(data) > 40 * 1024 * 1024:
        raise ValueError("file too big (max 40 MB)")
    ext = os.path.splitext(filename or "")[1].lower()
    if ext not in (".wav", ".mp3", ".m4a", ".ogg"):
        raise ValueError("use a .wav or .mp3 file")
    os.makedirs(music_dir(), exist_ok=True)
    out = os.path.join(music_dir(), name + ".wav")
    with tempfile.NamedTemporaryFile(suffix=ext) as tmp:
        tmp.write(data)
        tmp.flush()
        try:
            r = subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", tmp.name, "-t", "300",
                                "-ac", "1", "-ar", "16000", "-sample_fmt", "s16", out],
                               capture_output=True, text=True, timeout=120)
        except FileNotFoundError:
            raise ValueError("ffmpeg is not installed on the Thor (sudo apt install ffmpeg)")
        if r.returncode != 0:
            raise ValueError(f"could not convert: {r.stderr[:120]}")
    return name


_dancer: Dancer | None = None


def get() -> Dancer:
    global _dancer
    if _dancer is None:
        _dancer = Dancer(RealIO())
    return _dancer


def set_robot_show(pin: str, enabled: bool) -> bool:
    """Switch the visitor Robot Show (teleop demo mode) on/off - same as the switch in the G1 Remote
    operator screen: unlock with the PIN, set, lock again. Fails if someone holds the joystick."""
    from app.services import robot_hub
    code, body = robot_hub.post_json(f"{robot_hub.TELEOP}/api/teleop/unlock",
                                     {"pin": pin, "operator": "Robo Studio"}, timeout=5)
    if code >= 400 or not isinstance(body, dict) or not body.get("token"):
        raise PermissionError((body or {}).get("detail", f"unlock refused (HTTP {code})")
                              if isinstance(body, dict) else f"unlock refused (HTTP {code})")
    token = body["token"]
    try:
        code, body = robot_hub.post_json(f"{robot_hub.TELEOP}/api/teleop/demo/mode",
                                         {"token": token, "enabled": bool(enabled)}, timeout=5)
        if code >= 400:
            raise RuntimeError((body or {}).get("detail", f"HTTP {code}") if isinstance(body, dict) else f"HTTP {code}")
        return bool((body or {}).get("demo_enabled", enabled))
    finally:
        try:
            robot_hub.post_json(f"{robot_hub.TELEOP}/api/teleop/lock", {"token": token}, timeout=3)
        except Exception:
            pass
