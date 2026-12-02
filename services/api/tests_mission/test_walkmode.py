import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import walkmode_service as wm


class Hw:
    def __init__(self):
        self.checks = {"teleop": ("ok", ""), "guide": ("off", ""), "position": ("off", ""), "localizer": ("off", "")}
        self.robot = {"fsm": 500, "estop": False, "joystick": False}
        self.started = self.stopped = 0
        self.said = []
        self.walking = False
        self.is_busy = False

    def health(self):
        return dict(self.checks), dict(self.robot)

    def walking_now(self):
        return self.walking

    def busy(self):
        return self.is_busy

    def start_guide(self):
        self.started += 1

    def stop_guide(self):
        self.stopped += 1
        for k in ("guide", "position", "localizer"):
            self.checks[k] = ("off", "")

    def say(self, t):
        self.said.append(t)

    def running(self, pos="ok", loc="ok"):
        self.checks.update(guide=("ok", "idle"), position=(pos, ""), localizer=(loc, ""))


def make():
    t = {"now": 0.0}
    hw = Hw()
    a = wm.AutoWalkMode(hw, clock=lambda: t["now"])

    def step(sec=1.0, n=1):
        for _ in range(int(n)):
            t["now"] += sec
            a.tick()
    return a, hw, step


def test_starts_after_standing_still_and_reports_ready():
    a, hw, step = make()
    step(1, 5)
    assert a.state == "arming" and hw.started == 0
    step(1, 2)
    assert a.state == "starting" and hw.started == 1
    hw.running(pos="warn", loc="warn")
    step(1, 5)
    assert a.state == "starting"
    hw.running()
    step()
    assert a.state == "ready" and "ready" in hw.said[-1]
    step(1, 10)
    assert hw.started == 1                                   # never twice


def test_joystick_or_no_walking_mode_resets_the_timer():
    a, hw, step = make()
    step(1, 4)
    hw.robot["joystick"] = True
    step()
    assert a.state == "waiting" and "joystick" in a.message
    hw.robot["joystick"] = False
    step(1, 4)
    assert hw.started == 0
    hw.robot["fsm"] = 1
    step(1, 10)
    assert hw.started == 0 and "walking mode" in a.message


def test_home_check_failure_stops_and_waits_for_the_operator():
    a, hw, step = make()
    step(1, 7)
    hw.running(loc="fail")
    step()
    assert a.state == "failed" and hw.stopped == 1 and "HOME tape" in hw.said[-1]
    step(1, 30)
    assert hw.started == 1                                   # no retry without the operator
    hw.robot["joystick"] = True                              # operator walks G1 back to HOME
    step(1, 3)
    hw.robot["joystick"] = False
    step(1, 7)
    assert hw.started == 2


def test_start_timeout():
    a, hw, step = make()
    step(1, 7)
    hw.running(pos="warn", loc="warn")
    step(1, wm.START_TIMEOUT_S + 2)
    assert a.state == "failed" and hw.stopped == 1


def test_three_failures_then_try_again_button():
    a, hw, step = make()
    for _ in range(3):
        step(1, 7)
        hw.running(loc="fail")
        step()
        hw.robot["fsm"] = 1
        step()
        hw.robot["fsm"] = 500
    step(1, 10)
    assert hw.started == 3 and a.state == "failed" and "Try again" in a.message
    a.retry()
    step(1, 7)
    assert hw.started == 4


def test_broken_position_while_standing_is_stopped_after_grace():
    a, hw, step = make()
    hw.running()
    step()
    assert a.state == "ready" and hw.started == 0            # started by hand: just watch
    hw.running(pos="fail")
    step(1, 10)
    assert hw.stopped == 0                                   # short glitch / manual start: grace
    step(1, wm.FAIL_CONFIRM_S)
    assert hw.stopped == 1 and a.state == "failed" and "HOME" in hw.said[-1]


def test_never_stops_while_walking_or_when_switched_off():
    a, hw, step = make()
    hw.running(pos="fail")
    hw.walking = True
    step(1, 40)
    assert hw.stopped == 0                                   # the brain's safety stop handles walking
    b = wm.AutoWalkMode(Hw(), enabled=lambda: False)
    b.tick()
    assert b.state == "off" and b.hw.started == 0


def test_no_start_while_another_action_runs():
    a, hw, step = make()
    hw.is_busy = True
    step(1, 20)
    assert hw.started == 0
