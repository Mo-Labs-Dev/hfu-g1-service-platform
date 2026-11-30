import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import robot_hub as rh


def setup(monkeypatch, engine, guide, nav2):
    calls = []
    monkeypatch.setattr(rh, "walk_engine", lambda: engine)
    monkeypatch.setattr(rh, "post_json", lambda url, body=None, timeout=3: calls.append(url) or (200, {}))
    def get(url, timeout=1.0):
        if "nav2" in url:
            if nav2 is None:
                raise OSError("down")
            return nav2
        return guide
    monkeypatch.setattr(rh, "get_json", get)
    return calls


def test_goto_goes_to_selected_engine(monkeypatch):
    calls = setup(monkeypatch, "nav2", {"state": "idle"}, {"state": "idle"})
    rh.guide_goto({"x": 1, "y": 2})
    assert calls[-1].endswith("/api/nav2/goto")
    calls = setup(monkeypatch, "classic", {"state": "idle"}, {"state": "idle"})
    rh.guide_goto({"x": 1, "y": 2})
    assert calls[-1].endswith("/api/guide/goto")


def test_cancel_stops_both(monkeypatch):
    calls = setup(monkeypatch, "classic", {}, {})
    rh.guide_cancel()
    assert any(c.endswith("/api/nav2/cancel") for c in calls) and calls[-1].endswith("/api/guide/cancel")


def test_status_shows_the_walking_engine(monkeypatch):
    setup(monkeypatch, "classic", {"state": "idle"}, {"state": "walking", "engine": "nav2"})
    assert rh.guide_status()["engine"] == "nav2"                       # nav2 walks -> shown
    setup(monkeypatch, "nav2", {"state": "guiding"}, {"state": "done", "engine": "nav2"})
    assert rh.guide_status()["state"] == "guiding"                      # classic tour walks -> shown
    setup(monkeypatch, "nav2", {"state": "idle"}, None)
    assert rh.guide_status()["state"] == "idle"                         # bridge down -> classic
