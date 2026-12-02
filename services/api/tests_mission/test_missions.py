"""Missions = shows with home / goto / battery blocks, repeat, schedule and the simulation target."""
import math, sys, time
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import robots_service as rs, show_service as ss


@pytest.fixture(autouse=True)
def iso(tmp_path, monkeypatch):
    monkeypatch.setattr(ss, "SHOWS_FILE", str(tmp_path / "shows.json"))
    monkeypatch.setattr(ss, "RUNS_FILE", str(tmp_path / "show_runs.jsonl"))
    return tmp_path


class Hw:
    def __init__(self, battery=80.0, safe=True, walk_fail=False):
        self.calls, self.level, self.safe, self.walk_fail, self.stopped = [], battery, safe, walk_fail, 0

    def preflight(self, kind=None):
        return (True, "") if self.safe else (False, "E-stop")

    def say(self, text, lang):
        self.calls.append(("say", text)); return 0.0

    def walk(self, d, lang, stop):
        self.calls.append(("walk", d)); return "blocked" if self.walk_fail else "done"

    def home(self, lang, stop):
        self.calls.append(("home",)); return "done"

    def goto_point(self, x, y, name, lang, stop):
        self.calls.append(("goto", x, y)); return "done"

    def battery(self):
        return self.level

    def stop_motion(self):
        self.stopped += 1


def mission(steps, **kw):
    return ss.clean_show({"title": "Patrol", "steps": steps, **kw})


def test_new_blocks_validate():
    m = mission([{"type": "goto", "x": "3.456", "y": -2, "name": "Window"}, {"type": "home"},
                 {"type": "battery", "min": 25}])
    assert m["steps"][0] == {"type": "goto", "x": 3.46, "y": -2.0, "name": "Window"}
    assert m["repeat"] == 1 and m["schedule"]["enabled"] is False
    for bad in ({"type": "goto", "x": 1}, {"type": "goto", "x": "nan", "y": 1}, {"type": "goto", "x": 1e6, "y": 0},
                {"type": "battery", "min": 2}, {"type": "battery", "min": 99}):
        with pytest.raises(ValueError):
            mission([bad])
    with pytest.raises(ValueError):
        mission([{"type": "home"}], repeat=51)
    assert ss.step_label(m["steps"][0]) == "Walk to Window"
    assert "25 %" in ss.step_label(m["steps"][2])


def test_schedule_validation():
    m = mission([{"type": "home"}], schedule={"enabled": True, "times": ["9:05", "17:30"], "days": [0, 4, 9, "x"]})
    assert m["schedule"] == {"enabled": True, "times": ["09:05", "17:30"], "days": [0, 4]}
    assert mission([{"type": "home"}], schedule={"enabled": True, "times": [], "days": [1]})["schedule"]["enabled"] is False
    with pytest.raises(ValueError):
        mission([{"type": "home"}], schedule={"enabled": True, "times": ["25:00"], "days": [1]})
    with pytest.raises(ValueError):            # scheduled + forever would never end
        mission([{"type": "home"}], repeat=0, schedule={"enabled": True, "times": ["10:00"], "days": [1]})


def test_repeat_runs_rounds_and_records():
    hw = Hw()
    r = ss.ShowRunner(hw, sleep=lambda s: None)
    r.start(mission([{"type": "goto", "x": 1, "y": 2}, {"type": "home"}], repeat=3), "auto", background=False)
    assert r.state["state"] == "done" and r.state["round"] == 3
    assert hw.calls == [("goto", 1.0, 2.0), ("home",)] * 3
    rec = ss.load_runs()[-1]
    assert rec["result"] == "done" and rec["rounds_done"] == 3


def test_repeat_until_stop():
    hw = Hw()
    r = ss.ShowRunner(hw)
    r.start(mission([{"type": "say", "text_en": "patrol"}, {"type": "wait", "seconds": 0.5}], repeat=0), "auto")
    for _ in range(200):
        if r.state["round"] >= 2:
            break
        time.sleep(0.02)
    assert r.busy and r.state["round"] >= 2
    r.stop()
    for _ in range(100):
        if not r.busy:
            break
        time.sleep(0.02)
    assert r.state["state"] == "stopped" and ss.load_runs()[-1]["result"] == "stopped"


def test_battery_low_goes_home_and_ends():
    hw = Hw(battery=18)
    r = ss.ShowRunner(hw, sleep=lambda s: None)
    r.start(mission([{"type": "battery", "min": 30}, {"type": "goto", "x": 5, "y": 5}], repeat=5), background=False)
    assert hw.calls == [("home",)]
    assert r.state["state"] == "done" and "18 % < 30 %" in r.state["message"]
    assert ss.load_runs()[-1]["result"] == "ended"


def test_battery_ok_or_unknown_continues():
    for level in (55.0, None):
        hw = Hw(battery=level)
        r = ss.ShowRunner(hw, sleep=lambda s: None)
        r.start(mission([{"type": "battery", "min": 30}, {"type": "home"}]), background=False)
        assert r.state["state"] == "done" and hw.calls == [("home",)]


def test_failure_in_round_two_stops_everything():
    hw = Hw()
    r = ss.ShowRunner(hw, sleep=lambda s: None)
    calls = {"n": 0}

    def flaky(x, y, name, lang, stop):
        calls["n"] += 1
        return "done" if calls["n"] == 1 else "no path"
    hw.goto_point = flaky
    r.start(mission([{"type": "goto", "x": 1, "y": 1}], repeat=3), background=False)
    assert r.state["state"] == "failed" and "no path" in r.state["message"] and hw.stopped == 1
    assert r.state["round"] == 2


def test_target_hw_is_used_only_for_that_run():
    robot, sim = Hw(), Hw()
    r = ss.ShowRunner(robot, sleep=lambda s: None)
    r.start(mission([{"type": "home"}]), background=False, hw=sim, target="sim")
    assert sim.calls == [("home",)] and robot.calls == [] and r.state["target"] == "sim"
    r.start(mission([{"type": "home"}]), background=False)
    assert robot.calls == [("home",)] and r.state["target"] == "robot"


# ---------------- simulation hardware
@pytest.fixture
def sim(monkeypatch, tmp_path):
    monkeypatch.setattr(rs.SimAdapter, "_home", staticmethod(lambda: (0.0, 0.0, 0.0)))
    clock = {"t": 0.0}
    a = rs.SimAdapter({"id": "sim", "name": "Sim", "type": "sim"}, clock=lambda: clock["t"], autostart=False)
    from app.services import nogo_service
    monkeypatch.setattr(nogo_service, "KEEPOUT_FILE", str(tmp_path / "keepout.json"))

    def sleep(dt):
        clock["t"] += 0.1
        a.step()
    return ss.SimHw(adapter=a, home=lambda: {"x": 0.0, "y": 0.0, "yaw": 0.0}, sleep=sleep, clock=lambda: clock["t"]), a


def test_sim_runs_a_mission_on_the_map(sim):
    hw, a = sim
    r = ss.ShowRunner(hw, sleep=hw.sleep, clock=hw.clock)
    r.start(mission([{"type": "say", "text_en": "Starting patrol"}, {"type": "goto", "x": 2.0, "y": 1.0},
                     {"type": "battery", "min": 10}, {"type": "home"}]), "auto", background=False)
    assert r.state["state"] == "done", r.state["message"]
    st = a.status()
    assert math.hypot(st["pose"]["x"], st["pose"]["y"]) < 0.3
    assert "Starting patrol" in a.said


def test_sim_refuses_points_in_no_go_zones(sim):
    from app.services import nogo_service
    nogo_service.save([{"name": "Iron door", "kind": "area", "points": [[1, 1], [3, 1], [3, 3], [1, 3]]}])
    hw, a = sim
    r = ss.ShowRunner(hw, sleep=hw.sleep, clock=hw.clock)
    r.start(mission([{"type": "goto", "x": 2.0, "y": 2.0}]), background=False)
    assert r.state["state"] == "failed" and "Iron door" in r.state["message"]


# ---------------- scheduler
def t(wday, hh, mm):
    return time.struct_time((2026, 12, 7 + wday, hh, mm, 0, wday, 341 + wday, 0))


def test_scheduler_starts_once_per_slot_and_skips_when_busy():
    ss.save_show({"id": "patrol", "title": "Patrol", "steps": [{"type": "home"}],
                  "schedule": {"enabled": True, "times": ["10:00"], "days": [0, 2]}})
    hw = Hw()
    r = ss.ShowRunner(hw, sleep=lambda s: None)
    started_bg = []
    orig = r.start
    r.start = lambda *a, **k: started_bg.append(k.get("trigger")) or orig(*a, **{**k, "background": False})
    notes = []
    sch = ss.Scheduler(lambda: r, notify=lambda *a: notes.append(a))
    assert sch.tick(t(0, 9, 59)) == []
    assert sch.tick(t(0, 10, 0)) == ["patrol"] and started_bg == ["schedule"]
    assert sch.tick(t(0, 10, 0)) == []                         # same slot: only once
    assert sch.tick(t(1, 10, 0)) == []                         # Tuesday not scheduled
    assert ss.load_runs()[-1]["trigger"] == "schedule"
    r.state["state"] = "running"                               # something else runs
    assert sch.tick(t(2, 10, 0)) == [] and "skipped" in notes[-1][0]


def test_scheduler_skips_when_not_safe():
    ss.save_show({"id": "p", "title": "P", "steps": [{"type": "home"}],
                  "schedule": {"enabled": True, "times": ["08:00"], "days": [3]}})
    r = ss.ShowRunner(Hw(safe=False), sleep=lambda s: None)
    notes = []
    assert ss.Scheduler(lambda: r, notify=lambda *a: notes.append(a)).tick(t(3, 8, 0)) == []
    assert "E-stop" in notes[-1][1]


def test_next_runs_lists_upcoming():
    shows = [ss.clean_show({"title": "P", "steps": [{"type": "home"}],
                            "schedule": {"enabled": True, "times": ["10:00", "15:00"], "days": [0]}})]
    out = ss.next_runs(shows, t(0, 12, 0))
    assert out[0]["at"].endswith("15:00") and len(out) == 3      # today 15:00, next Monday 10:00 + 15:00
