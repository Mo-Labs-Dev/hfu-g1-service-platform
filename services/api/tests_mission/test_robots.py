import math, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import robots_service as rs


@pytest.fixture
def reg(tmp_path, monkeypatch):
    monkeypatch.setattr(rs.SimAdapter, "_home", staticmethod(lambda: (1.0, 2.0, 0.0)))
    return rs.Registry(str(tmp_path / "robots.json"))


def test_defaults_and_capabilities(reg):
    ids = [r["id"] for r in reg.list(with_status=False)]
    assert ids == ["g1", "sim"] and reg.active_id() == "g1"
    caps = {r["id"]: r["capabilities"] for r in reg.list(with_status=False)}
    assert caps["g1"]["arm"] and not caps["g1"]["strafe"]
    assert caps["sim"]["strafe"] and not caps["sim"]["arm"]
    assert set(caps["g1"]) == set(rs.CAP_KEYS)


def test_add_edit_remove_activate(reg, tmp_path):
    r = reg.add("HFU Dog A1", "a1", "192.168.123.161", "lab dog")
    assert r["id"] == "hfu_dog_a1"
    assert reg.add("HFU Dog A1", "a1")["id"] == "hfu_dog_a1_2"
    with pytest.raises(ValueError):
        reg.add("x", "spaceship")
    with pytest.raises(ValueError):
        reg.add("x", "a1", "1.2.3.4; rm -rf /")
    reg.update("hfu_dog_a1", {"host": "192.168.12.1"})
    assert rs.Registry(str(tmp_path / "robots.json")).adapter("hfu_dog_a1").p["host"] == "192.168.12.1"   # saved
    reg.activate("sim")
    assert reg.active_id() == "sim"
    with pytest.raises(ValueError):
        reg.remove("sim")                       # active
    reg.remove("hfu_dog_a1_2")
    with pytest.raises(KeyError):
        reg.remove("nope")


def test_sim_robot_walks_turns_and_goes_to_a_point():
    t = {"v": 0.0}
    sim = rs.SimAdapter({"id": "sim", "type": "sim"}, clock=lambda: t["v"], autostart=False)
    sim.x = sim.y = sim.yaw = 0.0
    sim.move(0.4, 0.0, 0.0)
    for _ in range(10):
        t["v"] += 0.1; sim.step()
    assert abs(sim.x - 0.4) < 0.05 and abs(sim.y) < 1e-6
    for _ in range(15):                         # no new command for > 1 s -> watchdog stops it
        t["v"] += 0.1; sim.step()
    assert sim.x < 0.85
    sim.goto(0.4, 2.0)
    for _ in range(300):
        t["v"] += 0.1; sim.step()
    assert math.hypot(sim.x - 0.4, sim.y - 2.0) < 0.15 and sim.goal is None
    sim.posture("sit")
    with pytest.raises(rs.NotSupported):
        sim.goto(0, 0)
    sim.speak("hello")
    st = sim.status()
    assert st["online"] and st["mode"] == "sit" and "hello" in st["message"] and st["battery"] < 100


def test_a1_without_bridge_is_honest(monkeypatch):
    monkeypatch.setattr(rs, "_ping", lambda host, timeout=1.0: (host == "192.168.123.161", "0.5 ms"))
    a1 = rs.A1Adapter({"id": "dog", "type": "a1", "host": "192.168.123.161"})
    monkeypatch.setattr(a1, "_bridge_status", lambda: None)
    steps = a1.test()
    assert steps[0]["ok"] and not steps[-1]["ok"] and "not installed" in steps[-1]["detail"]
    assert a1.status()["message"].startswith("reachable")
    with pytest.raises(rs.NotSupported):
        a1.move(0.2, 0, 0)


def test_stop_all_reaches_every_robot(reg, monkeypatch):
    hit = []
    for rid in ("g1", "sim"):
        monkeypatch.setattr(reg.adapter(rid), "stop", lambda rid=rid: hit.append(rid))
    assert reg.stop_all() == ["g1", "sim"] and hit == ["g1", "sim"]


def test_switching_active_robot_stops_the_old_one(reg, monkeypatch):
    hit = []
    monkeypatch.setattr(reg.adapter("g1"), "stop", lambda: hit.append("g1"))
    reg.activate("sim")
    assert hit == ["g1"]
