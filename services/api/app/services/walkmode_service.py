"""
Automatic walking mode: no terminal any more.

The operator only puts G1 into walking mode (remote) on the HOME tape. When G1 then stands still
(walking mode, nobody on the joystick, no E-stop) for STILL_S seconds, Studio starts LiDAR + FAST-LIO +
localizer + guide by itself (g1_start_guide.sh) and checks against the map that G1 really is at HOME:

  waiting   -> G1 not ready yet (not in walking mode / joystick in use / teleop down)
  arming    -> walking mode + still, counting STILL_S
  starting  -> walking mode is being started, waiting for "localizer good"
  ready     -> everything runs
  failed    -> HOME check failed or FAST-LIO broke: walking mode stopped, G1 says what to do.
               Next try only after the operator acted (joystick used, walking mode left, or "Try again")

Never moves the robot - it only starts / stops sensors and services. Max MAX_TRIES per TRY_WINDOW_S.
"""
from __future__ import annotations

import threading
import time

STILL_S = 6.0
START_TIMEOUT_S = 75.0
FAIL_CONFIRM_S = 20.0     # a broken position must last this long (manual starts, short glitches)
MAX_TRIES, TRY_WINDOW_S = 3, 600.0
ACTIVE_WALK = ("starting", "planning", "recovering", "walking", "guiding", "blocked", "returning", "turning",
               "aligning", "replanning", "waiting", "speaking")


class AutoWalkMode:
    """hw: health() -> (checks{id: (state, detail)}, robot{}), walking_now() -> bool, busy() -> bool,
    start_guide(), stop_guide(), say(text)."""

    def __init__(self, hw, enabled=lambda: True, emit=None, clock=time.monotonic):
        self.hw, self.enabled, self.clock = hw, enabled, clock
        self.emit = emit or (lambda text, detail="", level="info": None)
        self.state, self.message = "waiting", ""
        self.still_since: float | None = None
        self.started_at: float | None = None
        self.tries: list[float] = []
        self.need_operator = False
        self.bad_since: float | None = None
        self._lock = threading.Lock()

    def _set(self, state: str, message: str = "", level: str | None = None) -> None:
        if state != self.state or message != self.message:
            self.state, self.message = state, message
            if level:
                self.emit(f"Walking mode: {message or state}", "", level)

    def retry(self) -> None:
        with self._lock:
            self.need_operator, self.tries = False, []
            self.still_since = None
            self._set("waiting", "will start again when G1 stands still on HOME")

    def tick(self) -> None:
        with self._lock:
            self._tick()

    def _tick(self) -> None:
        now = self.clock()
        checks, robot = self.hw.health()
        st = lambda cid: (checks.get(cid) or ("unknown", ""))[0]
        if not self.enabled():
            self.still_since = None
            self._set("off", "automatic start is switched off")
            return
        teleop_ok = st("teleop") in ("ok", "warn")
        in_walk = robot.get("fsm") == 500 and not robot.get("estop")
        joystick = bool(robot.get("joystick"))
        guide_on = st("guide") != "off"
        all_good = st("guide") == "ok" and st("position") == "ok" and st("localizer") == "ok"

        # the operator did something -> a failed start may be tried again
        if joystick or not in_walk:
            self.need_operator = False

        # ---------------------------------------------------------------- starting
        if self.state == "starting":
            if all_good:
                self.started_at = None
                self.hw.say("Walking mode is ready.")
                self._set("ready", "walking mode is ready", "info")
            elif st("position") == "fail" or st("localizer") == "fail" or \
                    (self.started_at is not None and now - self.started_at > START_TIMEOUT_S
                     and not self.hw.busy()):
                self._fail("I am not on my HOME tape. Please put me on the tape, facing the marked direction.",
                           "HOME check failed (map does not match HOME)")
            return

        # ---------------------------------------------------------------- running
        if guide_on:
            bad = st("position") == "fail" or st("localizer") == "fail"
            self.bad_since = (self.bad_since or now) if bad else None
            if all_good:
                self._set("ready", "walking mode is ready")
            elif bad and now - self.bad_since >= FAIL_CONFIRM_S and not self.hw.walking_now() \
                    and not self.hw.busy():
                # broken FAST-LIO / lost on the map while standing: stop it, ask for HOME
                self.bad_since = None
                self._fail("I lost my position. Please bring me back to my HOME tape.",
                           "position lost - walking mode stopped")
            elif not all_good and self.state != "failed":
                self._set("running", "walking mode is starting up / checking position")
            return
        self.bad_since = None

        # ---------------------------------------------------------------- not started yet
        if self.hw.busy():
            self.still_since = None
            self._set("waiting", "another start/stop is running")
            return
        if not teleop_ok or not in_walk or joystick:
            self.still_since = None
            why = ("walking control (teleop) not running" if not teleop_ok else
                   "put G1 into walking mode on the HOME tape" if not in_walk else "joystick in use")
            self._set("waiting", why)
            return
        if self.need_operator:
            self._set("failed", self.message or "waiting for the operator")
            return
        self.tries = [t for t in self.tries if now - t < TRY_WINDOW_S]
        if len(self.tries) >= MAX_TRIES:
            self._set("failed", "3 failed starts - check G1 on the HOME tape, then press 'Try again'")
            return
        if self.still_since is None:
            self.still_since = now
        left = STILL_S - (now - self.still_since)
        if left > 0:
            self._set("arming", f"G1 stands still - starting walking mode in {left:.0f} s")
            return
        # go
        self.tries.append(now)
        self.started_at, self.still_since = now, None
        self._set("starting", "starting LiDAR, FAST-LIO, map localizer and guide", "info")
        try:
            self.hw.start_guide()
        except Exception as exc:
            self._fail("I could not start walking mode.", f"start failed: {exc}")

    def _fail(self, say: str, why: str) -> None:
        try:
            self.hw.stop_guide()
        except Exception:
            pass
        self.hw.say(say)
        self.need_operator = True
        self.started_at = None
        self._set("failed", why, "warn")

    def snapshot(self) -> dict:
        return {"state": self.state, "message": self.message, "tries": len(self.tries)}


# ---------------------------------------------------------------- the real robot
class RobotWalkHw:
    def health(self):
        from app.services import health_service
        w = health_service.get()
        if w is None:
            return {}, {}
        snap = w.snapshot()
        return {c["id"]: (c["state"], c["detail"]) for c in snap["checks"]}, snap["robot"] or {}

    def walking_now(self) -> bool:
        from app.services import activity_service
        walk = (activity_service.tracker.now or {}).get("walk") or {}
        return walk.get("state") in ACTIVE_WALK

    def busy(self) -> bool:
        from app.services.system_control import system_control
        return bool(system_control.running)

    def start_guide(self) -> None:
        from app.services.system_control import system_control
        system_control.start_internal("start_guide", "automatic (G1 stood still on HOME)")

    def stop_guide(self) -> None:
        from app.services.system_control import system_control
        system_control.start_internal("stop_guide", "automatic (position lost / HOME check failed)")

    def say(self, text: str) -> None:
        try:
            from app.services.brain_service import RobotHw
            RobotHw().say(text, "en")
        except Exception:
            pass


auto: AutoWalkMode | None = None


def get() -> AutoWalkMode:
    global auto
    if auto is None:
        from app.services import activity_service, brain_service

        def emit(text, detail="", level="info"):
            try:
                activity_service.add_event("brain", text, detail, level)
            except Exception:
                pass
        auto = AutoWalkMode(RobotWalkHw(), enabled=lambda: brain_service.load_settings().get("auto_walking_mode", True),
                            emit=emit)
    return auto
