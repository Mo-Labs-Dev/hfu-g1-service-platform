import sys, time
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import brain_service as bs, health_service as hs


# ---------------- health watchdog
class Probe:
    def __init__(self):
        self.r = {"voice": ("ok", ""), "teleop": ("ok", "FSM 500"), "guide": ("off", ""), "vision": ("ok", "")}
        self.robot = {"fsm": 500}

    def __call__(self):
        return dict(self.r), dict(self.robot)


def make_wd(auto=True):
    clock = {"t": 0.0}
    events, restarts = [], []
    probe = Probe()
    wd = hs.Watchdog(probe_fn=probe, restart_fn=lambda n, p: restarts.append(n) or True,
                     emit=lambda k, t, d="", l="info": events.append(t), clock=lambda: clock["t"],
                     auto_restart=lambda: auto)
    return wd, probe, clock, events, restarts


def wait_threads():
    time.sleep(0.05)


def test_watchdog_restarts_voice_after_3_fails_with_backoff():
    wd, probe, clock, events, restarts = make_wd()
    wd.tick()
    probe.r["voice"] = ("fail", "not reachable")
    for _ in range(2):
        clock["t"] += 5; wd.tick()
    wait_threads()
    assert restarts == [] and "Voice (speech output): problem" in events
    clock["t"] += 5; wd.tick(); wait_threads()
    assert restarts == ["voice"]
    for _ in range(3):                       # still failing, but < 120 s since last restart
        clock["t"] += 5; wd.tick()
    wait_threads()
    assert restarts == ["voice"]
    clock["t"] += 130; wd.tick(); wait_threads()
    assert restarts == ["voice", "voice"]
    probe.r["voice"] = ("ok", "")
    clock["t"] += 5; wd.tick()
    assert "Voice (speech output): OK again" in events
    assert wd.snapshot()["overall"] == "ok"


def test_watchdog_max_3_restarts_per_30_min():
    wd, probe, clock, events, restarts = make_wd()
    probe.r["voice"] = ("fail", "x")
    for _ in range(100):
        clock["t"] += 5; wd.tick()
    wait_threads()
    assert len(restarts) == 3


def test_watchdog_never_restarts_motion_services_or_when_off():
    wd, probe, clock, events, restarts = make_wd()
    probe.r["teleop"] = ("fail", "x")
    for _ in range(10):
        clock["t"] += 5; wd.tick()
    wait_threads()
    assert restarts == [] and wd.snapshot()["overall"] == "fail"
    wd2, p2, c2, e2, r2 = make_wd(auto=False)
    p2.r["voice"] = ("fail", "x")
    for _ in range(10):
        c2["t"] += 5; wd2.tick()
    wait_threads()
    assert r2 == []


def test_vision_needs_long_failure_before_restart():
    wd, probe, clock, events, restarts = make_wd()
    probe.r["vision"] = ("fail", "x")
    for _ in range(10):
        clock["t"] += 5; wd.tick()
    wait_threads()
    assert restarts == []


# ---------------- brain: command classification
@pytest.mark.parametrize("text,kind", [
    ("stop", "stop"), ("Stopp!", "stop"), ("G1 stop", "stop"), ("please stop walking now", "stop"),
    ("bleib stehen", "stop"), ("where is the bus stop", None), ("what does stop mean", None),
    ("go home", "home"), ("Geh nach Hause", "home"), ("wie komme ich nach Hause", None),
    ("please go back to your place", "home"), ("follow me", "follow"), ("Folge mir bitte", "follow"),
    ("how much battery do you have", "battery"), ("Wie ist dein Akku", "battery"),
    ("status report", "status"), ("tell me a joke", None), ("take me to the coffee machine", None),
])
def test_classify(text, kind):
    assert bs.classify(text) == kind


# ---------------- brain: gate, commands, policies
class Hw:
    def __init__(self):
        self.checks = {"teleop": ("ok", ""), "guide": ("ok", "idle"), "localizer": ("ok", "good"),
                       "position": ("ok", ""), "voice": ("ok", "")}
        self.robot = {"fsm": 500, "estop": False, "joystick": False, "battery": 80}
        self.nowv = {"walk": {"state": "idle"}, "arm": None, "show": None, "pose": {"x": 5.0, "y": 0.0}}
        self.calls, self.level, self.talk_age = [], "ok", None

    def health(self): return dict(self.checks), dict(self.robot)
    def now(self): return self.nowv
    def stop_all(self): self.calls.append("stop")
    def go_home(self, lang): self.calls.append("home"); return True, ""
    def say(self, text, lang): self.calls.append(("say", text))
    def home(self): return {"x": 0.0, "y": 0.0, "yaw": 0.0}
    def battery_level(self): return self.level
    def last_talk_age(self): return self.talk_age


def brain(settings=None):
    s = dict(bs.DEFAULT, **(settings or {}))
    clock = {"t": 0.0}
    hw = Hw()
    b = bs.Brain(hw, settings=lambda: s, clock=lambda: clock["t"])
    return b, hw, clock


def test_may_move_gate():
    b, hw, _ = brain()
    assert b.may_move("walk") == (True, "")
    hw.robot["estop"] = True
    assert b.may_move("walk")[1] == "the E-stop is active"
    hw.robot["estop"] = False
    hw.checks["position"] = ("fail", "broken")
    assert "FAST-LIO" in b.may_move("walk")[1] and b.may_move("any")[0]
    hw.checks["position"] = ("ok", "")
    hw.nowv["walk"] = {"state": "walking"}
    assert b.may_move("any") == (False, "I am already walking")
    hw.nowv["walk"] = {"state": "idle"}
    hw.nowv["show"] = {"state": "running"}
    assert not b.may_move("any")[0] and b.may_move("any", by_show=True)[0]
    hw.nowv["show"] = None
    hw.level = "critical"
    assert not b.may_move("walk")[0] and b.may_move("home")[0]


def test_commands():
    b, hw, _ = brain()
    assert b.command("stop") == "Okay, I'm stopping." and hw.calls == ["stop"]
    assert b.command("go home", "de").startswith("Okay, ich gehe") and "home" in hw.calls
    assert b.command("battery?") == "My battery is at 80 percent."
    hw.checks["voice"] = ("fail", "x")
    assert b.command("status report") == "I have a problem with: voice."
    assert "December" in b.command("follow me")
    assert b.command("tell me a joke") is None
    hw.robot["estop"] = True
    assert "E-stop" in b.command("go home")


def test_voice_commands_off_except_stop():
    b, hw, _ = brain({"voice_commands": False})
    assert b.command("go home") is None
    assert b.command("stop") == "Okay, I'm stopping."


def test_states():
    b, hw, clock = brain()
    b.tick(); assert b.state == "idle_away"
    hw.nowv["pose"] = {"x": 0.3, "y": 0.1}
    b.tick(); assert b.state == "idle_home"
    hw.talk_age = 5
    b.tick(); assert b.state == "talking"
    hw.nowv["walk"] = {"state": "walking", "route": "home"}
    b.tick(); assert b.state == "going_home"
    hw.nowv["walk"] = {"state": "walking", "route": "printer"}
    b.tick(); assert b.state == "walking"
    hw.robot["estop"] = True
    b.tick(); assert b.state == "safety_stop"


def test_position_lost_stops_after_two_ticks_even_when_autonomy_off():
    b, hw, _ = brain({"enabled": False})
    hw.nowv["walk"] = {"state": "walking", "route": "printer"}
    hw.checks["position"] = ("fail", "broken")
    b.tick(); assert "stop" not in hw.calls
    b.tick(); assert "stop" in hw.calls and b.state == "lost"


def test_return_home_after_idle_only_when_enabled():
    b, hw, clock = brain({"enabled": False, "return_home_after_min": 2})
    for _ in range(5):
        clock["t"] += 60; b.tick()
    assert "home" not in hw.calls
    b, hw, clock = brain({"enabled": True, "return_home_after_min": 2})
    b.tick()
    clock["t"] += 60; b.tick(); assert "home" not in hw.calls
    clock["t"] += 61; b.tick(); assert hw.calls.count("home") == 1
    clock["t"] += 200; b.tick(); assert hw.calls.count("home") == 1        # once per away period


def test_battery_critical_goes_home_once():
    b, hw, clock = brain({"enabled": True})
    hw.level = "critical"
    b.tick(); b.tick()
    assert hw.calls.count("home") == 1 and any(c[0] == "say" for c in hw.calls if isinstance(c, tuple))


def test_settings_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setattr(bs, "SETTINGS_FILE", str(tmp_path / "a.json"))
    assert bs.load_settings()["enabled"] is False
    s = bs.save_settings({"enabled": True, "return_home_after_min": 5})
    assert s["enabled"] and s["return_home_after_min"] == 5 and bs.load_settings() == s
    with pytest.raises(ValueError):
        bs.save_settings({"return_home_after_min": 99})


def test_emit_that_reads_snapshot_does_not_deadlock():
    """25 Nov: emit() -> broadcast(snapshot()) inside tick's lock froze the whole backend."""
    import threading
    probe = Probe()
    holder = {}
    seen = []
    def emit(kind, text, detail="", level="info"):
        seen.append(holder["wd"].snapshot()["overall"])
    wd = hs.Watchdog(probe_fn=probe, restart_fn=lambda n, p: True, emit=emit, auto_restart=lambda: False)
    holder["wd"] = wd
    wd.tick()
    probe.r["camera"] = ("ok", "")
    wd.tick()
    probe.r["camera"] = ("fail", "not reachable")
    t = threading.Thread(target=wd.tick, daemon=True)
    t.start(); t.join(2)
    assert not t.is_alive(), "tick deadlocked"
    assert seen and seen[-1] == "fail"


def test_go_home_when_already_near_home_even_while_talking():
    """25 Nov: 'Hey G1, go home' 0.45 m from HOME -> state was 'talking' -> G1 tried to walk -> aborted."""
    b, hw, _ = brain()
    hw.nowv["pose"] = {"x": 0.34, "y": 0.29}            # 0.45 m from HOME
    hw.talk_age = 2
    b.tick()
    assert b.state == "talking"
    assert b.command("go home") == "I'm already at my place." and "home" not in hw.calls
