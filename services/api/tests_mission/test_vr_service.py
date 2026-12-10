"""Studio side of VR teleop: status without a running server, dry start rules, session log / CSV."""
import json

import pytest

from app.services import vr_service as vs


@pytest.fixture
def vr(tmp_path, monkeypatch):
    monkeypatch.setattr(vs, "LOG_DIR", str(tmp_path))
    monkeypatch.setattr(vs, "XR_URL", "http://127.0.0.1:9")          # nothing listens there
    calls = []
    state = {"svc": "inactive"}

    def fake_systemctl(*args, timeout=15.0):
        calls.append(args)
        if args[0] == "show":
            return (0, "loaded\n" + state["svc"]) if state["svc"] != "missing" else (0, "not-found\ninactive")
        if args[0] == "start":
            state["svc"] = "active"
        if args[0] == "stop":
            state["svc"] = "inactive"
        return 0, ""
    monkeypatch.setattr(vs, "_systemctl", fake_systemctl)
    monkeypatch.setattr(vs.threading, "Thread", lambda target, daemon: type("T", (), {"start": lambda self: None})())
    return calls, state


def test_status_when_nothing_runs(vr):
    st = vs.status()
    assert st["running"] is False and st["owner"] is None and st["service"] == "inactive"


def test_start_dry_starts_the_service_once(vr):
    calls, state = vr
    st = vs.start_dry()
    assert ("start", vs.UNIT) in calls and st["owner"] == "starting"
    with pytest.raises(RuntimeError, match="already running"):
        vs.start_dry()


def test_start_refused_when_terminal_run_or_missing(vr, monkeypatch):
    calls, state = vr
    monkeypatch.setattr(vs, "_get", lambda path, timeout=1.0: {"teleop": True, "run_mode": "real"})
    with pytest.raises(RuntimeError, match="in a terminal"):
        vs.start_dry()
    assert not any(c[0] == "start" for c in calls)
    state["svc"] = "missing"
    monkeypatch.setattr(vs, "_get", lambda path, timeout=1.0: None)
    with pytest.raises(RuntimeError, match="not installed"):
        vs.start_dry()


def test_stop_always_answers(vr):
    st = vs.stop()
    assert "nothing to stop" in st["note"]


def test_sessions_and_csv(vr, tmp_path):
    rows = [{"id": "a", "mode": "dry", "input": "controller", "start": "2026-12-10T14:40:00", "duration_s": 60,
             "following_s": 20, "engages": 3, "clamp_events": 1},
            {"id": "b", "mode": "real", "input": "controller", "start": "2026-12-11T10:00:00", "duration_s": 120,
             "following_s": 50, "engages": 5, "clamp_events": 0}]
    with open(tmp_path / "hfu_teleop_sessions.jsonl", "w") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    (tmp_path / "current.json").write_text(json.dumps({"id": "c", "mode": "dry", "start": "x", "duration_s": 5}))
    s = vs.sessions()
    assert [r["id"] for r in s] == ["c", "b", "a"] and s[0]["live"]
    csv = vs.sessions_csv().splitlines()
    assert csv[0].startswith("id,mode,input") and len(csv) == 3 and csv[1].startswith("b,real")
