import json, os, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import nogo_service as ng

ROBOT_AUTONAV = ng.ROBOT_ROOT / "hfu_nav" / "autonav"     # the robot code on the same PC

DOOR = {"name": "Iron door", "kind": "area", "points": [[4.6, 6.4], [7, 6.4], [7, 7.6], [4.6, 7.6]]}


@pytest.fixture
def f(tmp_path, monkeypatch):
    p = str(tmp_path / "nav2" / "keepout.json")
    monkeypatch.setattr(ng, "KEEPOUT_FILE", p)
    return p


def test_empty_when_missing(f):
    assert ng.load()["zones"] == []


def test_save_load_roundtrip_and_backup(f):
    out = ng.save([DOOR, {"name": "tape", "kind": "line", "points": [[0, 0], [1, 0]], "width": 9}])
    assert [z["kind"] for z in out["zones"]] == ["area", "line"]
    assert out["zones"][1]["width"] == 2.0                    # clamped
    assert ng.load()["zones"][0]["name"] == "Iron door"
    ng.save([])
    assert ng.load()["zones"] == [] and os.path.isfile(f + ".bak")
    assert json.load(open(f + ".bak"))["zones"][0]["name"] == "Iron door"


@pytest.mark.parametrize("bad", [
    {"kind": "circle", "points": [[0, 0], [1, 1], [2, 2]]},
    {"kind": "area", "points": [[0, 0], [1, 1]]},
    {"kind": "line", "points": [[0, 0]]},
    {"kind": "line", "points": [[0, 0], ["nan", 1]]},
    {"kind": "line", "points": [[0, 0], [1e9, 1]]},
    {"kind": "area", "points": [[0, 0]] * 101},
])
def test_rejects_bad_zones(f, bad):
    with pytest.raises(ValueError):
        ng.save([bad])
    assert not os.path.exists(f)


def test_conflict_warnings():
    zones = [ng.clean_zone(DOOR), ng.clean_zone(dict(DOOR, name="off", enabled=False, points=[[0, 0], [1, 0], [1, 1]]))]
    w = ng.conflicts(zones, [{"title": "HOME", "x": 5.0, "y": 7.0}, {"title": "Cafe", "x": 0.5, "y": 0.3},
                             {"title": "Edge", "x": 4.45, "y": 7.0}, {"title": "Far", "x": 20, "y": 20}])
    assert len(w) == 2 and "HOME" in w[0] and "Edge" in w[1]         # margin 0.25 m counts


@pytest.mark.skipif(not (ROBOT_AUTONAV / "keepout.py").exists(), reason="robot code not next to the studio")
def test_same_geometry_as_the_robot_planner(f):
    """The Studio warning and the robot planner must agree on what is inside a zone."""
    import numpy as np
    sys.path.insert(0, str(ROBOT_AUTONAV))
    import keepout as rk
    L = {"name": "L", "kind": "area", "points": [[0, 0], [6, 0], [6, 2], [2, 2], [2, 6], [0, 6]]}
    W = {"name": "W", "kind": "line", "points": [[8, 0], [8, 6]], "width": 0.4}
    xs = np.arange(-1, 10, 0.37)
    X, Y = np.meshgrid(xs, xs)
    for z in (L, W):
        robot = rk.zone_mask(rk.clean_zone(z), X, Y, margin=ng.KEEPOUT_MARGIN)
        studio = np.vectorize(lambda x, y: ng.zone_hits(ng.clean_zone(z), x, y))(X, Y)
        assert (robot == studio).mean() > 0.995
