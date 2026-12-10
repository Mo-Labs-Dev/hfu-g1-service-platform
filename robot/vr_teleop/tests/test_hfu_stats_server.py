"""Session log numbers, televuer -> stats hooks, server press/status (aiohttp stubbed)."""
import json
import os
import sys
import types

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

if "aiohttp" not in sys.modules:
    try:
        import aiohttp  # noqa: F401
    except ImportError:                                   # the server logic below needs no real aiohttp
        stub = types.ModuleType("aiohttp")
        stub.web = types.SimpleNamespace()
        stub.WSMsgType = types.SimpleNamespace(TEXT=1, ERROR=2)
        stub.ClientTimeout = lambda **k: None
        sys.modules["aiohttp"] = stub

import hfu_teleop_stats as hts  # noqa: E402
import hfu_televuer as htv  # noqa: E402
import hfu_xr_server as srv  # noqa: E402


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_stats_counts_edges_and_times(tmp_path):
    c = Clock()
    st = hts.TeleopStats("dry", "controller", log_dir=str(tmp_path), clock=c)
    st.update(True, False)
    c.t += 1
    st.update(True, True)                       # engage
    c.t += 1
    st.update(True, True)
    c.t += 1
    st.update(True, True, clamped=True)         # clamp on (2 s following so far)
    c.t += 1
    st.update(True, True, clamped=False)        # 1 s clamped
    c.t += 1
    st.update(True, False)                      # release
    c.t += 1
    st.update(True, True)
    c.t += 0.5
    st.update(False, False, release_reason="link")
    s = st.summary()
    assert s["engages"] == 2 and s["releases"] == 1 and s["link_drops"] == 1 and s["clamp_events"] == 1
    assert abs(s["following_s"] - 4.5) < 1e-6 and abs(s["clamped_s"] - 1.0) < 1e-6
    assert s["headset_connects"] == 1 and s["duration_s"] == 6.5
    assert (tmp_path / "current.json").exists()
    events = [json.loads(x)["event"] for x in open(tmp_path / ("session_%s.jsonl" % st.id))]
    assert events == ["headset_connected", "engage", "clamp_on", "clamp_off", "release", "engage", "headset_gone",
                      "link_lost"]
    out = st.close()
    assert out["end"] and st.close() is None
    assert not (tmp_path / "current.json").exists()
    rows = hts.read_sessions(str(tmp_path))
    assert len(rows) == 1 and rows[0]["engages"] == 2


def test_stalled_loop_counts_at_most_one_second(tmp_path):
    c = Clock()
    st = hts.TeleopStats(log_dir=str(tmp_path), clock=c, autosave=False)
    st.update(True, True)
    c.t += 30
    st.update(True, True)
    assert st.summary()["following_s"] == 1.0


def test_televuer_feeds_stats(tmp_path):
    c = Clock()
    state = srv.XRState()
    st = hts.TeleopStats(log_dir=str(tmp_path), clock=c, autosave=False)
    tv = htv.HfuTeleVuer(False, state=state, clock=c, stats=st)
    eye = np.eye(4).flatten(order="F").tolist()
    head = np.eye(4); head[1, 3] = 1.5
    d = {"head": head.flatten(order="F").tolist(), "left": {"kind": "controller", "wrist": eye},
         "right": {"kind": "controller", "wrist": eye, "trigger": 0.9}}
    state.put(d)
    state.stamp = c.t
    tv.update()
    assert tv.following and st.s["engages"] == 1 and state.stats is st
    c.t += 1.0                                  # data goes stale -> link drop, not a normal release
    tv.update()
    assert not tv.following and st.s["link_drops"] == 1 and st.s["releases"] == 0


def test_press_and_status():
    st = srv.STATE
    st.on_press, st.run_mode, st.started = None, "dry", False
    assert srv.press("r") == (False, "teleop is not running (server only)")
    keys = []
    st.on_press = keys.append
    assert srv.press("x")[0] is False
    assert srv.press("r")[0] and srv.press("q")[0] and keys == ["r", "q"]
    st.run_mode = "real"
    ok, msg = srv.press("r")
    assert not ok and "terminal" in msg and keys == ["r", "q"]   # Studio never starts REAL following
    assert srv.press("q")[0]                                     # quitting is always allowed
    s = srv.status_dict()
    assert s["run_mode"] == "real" and s["teleop"] and s["following"] is False
    st.on_press, st.run_mode = None, ""
