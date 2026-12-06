import sys, time
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import greeter_service as gs


def yolo(dist=0.0, cx=0.5, label="person", conf=0.8, W=640, H=480):
    """A realistic person box for someone standing `dist` metres in front of the webcam."""
    if dist <= 0:
        return {"image": {"width": W, "height": H}, "detections": []}
    h = gs.PERSON_H * gs.FOCAL_PX / dist
    w = gs.PERSON_W * gs.FOCAL_PX / dist
    x1, x2 = cx * W - w / 2, cx * W + w / 2
    y1, y2 = max(0.0, H / 2 - h / 2), min(float(H), H / 2 + h / 2)       # cut off by the picture edges
    return {"image": {"width": W, "height": H}, "detections": [
        {"label": label, "confidence": conf, "bbox": {"x1": x1, "y1": y1, "x2": x2, "y2": y2}}]}


class IO:
    def __init__(self):
        self.result = yolo()
        self.said, self.gestures, self.events, self.saved = [], [], [], []
        self.gesture_error = None
        self.state = "idle_home"
        self.cam_ok = True

    def snapshot(self, url):
        if not self.cam_ok:
            raise OSError("timed out")
        return b"jpeg"

    def detect(self, j):
        return self.result

    def brain_state(self):
        return self.state

    def say(self, t, lang):
        self.said.append((t, lang))

    def gesture(self, name):
        if self.gesture_error:
            raise RuntimeError(self.gesture_error)
        self.gestures.append(name)
        return "started"

    def event(self, t, d):
        self.events.append(t)

    def save(self, j, rec):
        self.saved.append(rec)
        return "20261203_120000.jpg"


def make(**over):
    t = {"now": 0.0}
    io = IO()
    s = {**gs.DEFAULT, "mode": "greet", **over}
    g = gs.Greeter(io, settings=lambda: s, clock=lambda: t["now"], rand=lambda xs: xs[0])

    def step(sec=0.7, n=1):
        for _ in range(n):
            t["now"] += sec
            g.tick()
    return g, io, step, s


CLOSE = 1.5             # metres
FAR = 4.0


def test_distance_estimate_and_middle_only():
    p = gs.nearest_person(yolo(CLOSE), 2.0)
    assert abs(p["distance_m"] - 1.5) < 0.1 and p["near"]           # cut off at 1.5 m: width decides
    p3 = gs.nearest_person(yolo(3.0), 2.0)
    assert abs(p3["distance_m"] - 3.0) < 0.1 and not p3["near"]     # full body: height decides
    assert gs.nearest_person(yolo(FAR), 2.0)["near"] is False
    assert gs.nearest_person(yolo(CLOSE, cx=0.03), 2.0) is None          # at the picture edge
    assert gs.nearest_person(yolo(CLOSE, label="chair"), 2.0) is None
    assert gs.nearest_person(yolo(CLOSE, conf=0.3), 2.0) is None


def test_greets_after_dwell_once_per_visitor():
    g, io, step, s = make()
    io.result = yolo(CLOSE)
    step(0.4, 2)
    assert io.said == []                                     # seen for 0.4 s < dwell 0.8
    step(0.4, 1)
    assert len(io.said) == 1 and io.said[0][0] == s["greetings_en"][0]
    assert io.events and io.saved and io.saved[0]["distance_m"] == pytest.approx(1.5, abs=0.1)
    step(0.7, 200)                                           # same visitor stays 2+ minutes
    assert len(io.said) == 1


def test_next_visitor_after_leaving_and_cooldown():
    g, io, step, s = make(cooldown_s=20)
    io.result = yolo(CLOSE)
    step(0.7, 4)
    io.result = yolo()                                       # leaves
    step(0.7, 10)
    io.result = yolo(CLOSE)                                  # comes back after 7 s -> still in cooldown
    step(0.7, 5)
    assert len(io.said) == 1 and "pause" in g.snapshot()["status"]
    step(0.7, 20)
    assert len(io.said) == 2


def test_passers_by_and_far_people_are_ignored():
    g, io, step, s = make()
    io.result = yolo(FAR)
    step(0.7, 20)
    io.result = yolo(CLOSE)
    step(0.7, 1)                                             # just walks past
    io.result = yolo()
    step(0.7, 20)
    assert io.said == []


def test_watch_mode_never_speaks():
    g, io, step, s = make(mode="watch")
    io.result = yolo(CLOSE)
    step(0.7, 10)
    assert io.said == [] and g.snapshot()["would_greet"] is True and "would greet" in g.snapshot()["status"]


@pytest.mark.parametrize("busy", ["walking", "going_home", "show", "pointing", "talking"])
def test_not_while_busy(busy):
    g, io, step, s = make()
    io.state = busy
    io.result = yolo(CLOSE)
    step(0.7, 10)
    assert io.said == [] and busy in g.snapshot()["status"]


def test_handshake_greeting():
    g, io, step, s = make(gesture="shake_hand")
    io.result = yolo(CLOSE)
    step(0.7, 4)
    assert io.gestures == ["shake_hand"]
    assert io.said[0][0].endswith("Let's shake hands!")
    assert io.saved[0]["gesture"] == "shake_hand" and io.saved[0]["gesture_result"] == "started"
    assert "shake hand" in io.events[0]


def test_handshake_in_german_and_wave_without_extra_line():
    g, io, step, s = make(gesture="shake_hand", lang="de")
    io.result = yolo(CLOSE)
    step(0.7, 4)
    assert io.said[0][0].endswith("Lass uns die Hände schütteln!") and io.said[0][1] == "de"
    g2, io2, step2, s2 = make(gesture="high_wave")
    io2.result = yolo(CLOSE)
    step2(0.7, 4)
    assert io2.gestures == ["high_wave"] and io2.said[0][0] == s2["greetings_en"][0]


def test_no_gesture_by_default_and_not_while_away_from_its_place():
    g, io, step, s = make()
    io.result = yolo(CLOSE)
    step(0.7, 4)
    assert io.said and io.gestures == []
    g2, io2, step2, _ = make(gesture="shake_hand")
    io2.state = "manual"                                     # someone has the joystick
    io2.result = yolo(CLOSE)
    step2(0.7, 4)
    assert io2.said and io2.gestures == [] and "skipped" in io2.saved[0]["gesture_result"]


def test_refused_gesture_still_greets():
    g, io, step, s = make(gesture="shake_hand")
    io.gesture_error = "The robot show is not active right now."
    io.result = yolo(CLOSE)
    step(0.7, 4)
    assert io.said and "refused" in io.saved[0]["gesture_result"]
    assert "refused" in g.snapshot()["last_gesture"]


def test_old_wave_setting_is_migrated(tmp_path, monkeypatch):
    monkeypatch.setattr(gs, "SETTINGS_FILE", str(tmp_path / "g.json"))
    monkeypatch.setattr(gs, "_DATA", str(tmp_path))
    assert gs.save_settings({"wave": True})["gesture"] == "high_wave"
    assert "wave" not in gs.load_settings()
    with pytest.raises(ValueError):
        gs.save_settings({"gesture": "hug"})                 # hug is never allowed


def test_camera_offline_is_reported_not_fatal():
    g, io, step, s = make()
    io.cam_ok = False
    step()
    assert g.snapshot()["camera"] == "offline" and io.said == []


def test_off_does_nothing():
    g, io, step, s = make(mode="off")
    io.result = yolo(CLOSE)
    step(0.7, 10)
    assert io.said == [] and g.snapshot()["camera"] == "off"


def test_quiet_hours():
    s = dict(gs.DEFAULT, quiet_from="22:00", quiet_to="07:00")
    assert gs.in_quiet(s, time.struct_time((2026, 12, 3, 23, 0, 0, 3, 337, 0)))
    assert gs.in_quiet(s, time.struct_time((2026, 12, 3, 6, 59, 0, 3, 337, 0)))
    assert not gs.in_quiet(s, time.struct_time((2026, 12, 3, 12, 0, 0, 3, 337, 0)))
    s2 = dict(gs.DEFAULT, quiet_from="12:00", quiet_to="13:00")
    assert gs.in_quiet(s2, time.struct_time((2026, 12, 3, 12, 30, 0, 3, 337, 0)))


def test_settings_validation(tmp_path, monkeypatch):
    monkeypatch.setattr(gs, "SETTINGS_FILE", str(tmp_path / "g.json"))
    monkeypatch.setattr(gs, "_DATA", str(tmp_path))
    s = gs.save_settings({"mode": "greet", "distance_m": 1.5, "greetings_en": ["Hi!", "  "], "quiet_from": "8:05"})
    assert s["mode"] == "greet" and s["greetings_en"] == ["Hi!"] and s["quiet_from"] == "08:05"
    assert gs.load_settings()["distance_m"] == 1.5
    for bad in ({"mode": "party"}, {"distance_m": 9}, {"greetings_de": []}, {"webcam_url": "file:///etc"},
                {"quiet_to": "25:00"}):
        with pytest.raises(ValueError):
            gs.save_settings(bad)


def test_photo_names_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(gs, "PHOTO_DIR", str(tmp_path))
    (tmp_path / "20261203_120000.jpg").write_bytes(b"x")
    assert gs.photo_path("20261203_120000.jpg")
    for bad in ("../greeter.json", "x.jpg", "20261203_120000.jpg/.."):
        with pytest.raises(KeyError):
            gs.photo_path(bad)


def test_cut_off_person_uses_body_width():
    # very close: head and feet outside the picture -> box spans the full height, width decides
    d = gs.estimate_distance(170, 0, 470, 480, 640, 480)
    assert 0.8 < d < 1.0
    # full body visible far away -> height decides
    d2 = gs.estimate_distance(300, 100, 360, 330, 640, 480)
    assert 3.5 < d2 < 4.5


# ---------------------------------------------------------------- visit (app welcome page)
def test_visit_starts_with_greeting_and_ends_when_visitor_left():
    g, io, step, s = make()
    io.result = yolo(CLOSE)
    step(0.5, 4)
    v = g.snapshot()["visit"]
    assert v["active"] and v["id"] == 1
    io.result = yolo()                                   # visitor walks away
    step(1.0, 4)
    assert g.snapshot()["visit"]["active"]               # not before 10 s, not before 'left' (6 s)
    step(1.0, 8)
    v = g.snapshot()["visit"]
    assert not v["active"] and v["ended"] == "visitor left"


def test_visit_stays_while_talking_with_g1():
    g, io, step, s = make()
    talk = {"talking": True, "heard": "where is the kitchen", "reply": "Down the hall.", "heard_at": 99.0}
    io.talk_state = lambda: talk
    io.result = yolo(CLOSE)
    step(0.5, 4)
    io.result = yolo()
    step(1.0, 20)                                        # gone from the camera, but still talking
    v = g.snapshot()["visit"]
    assert v["active"] and v["talking"] and v["reply"] == "Down the hall."
    talk["talking"] = False
    step(1.0, 1)
    assert g.snapshot()["visit"]["ended"] == "visitor left"


def test_visit_ends_when_g1_starts_walking_and_when_off():
    g, io, step, s = make()
    io.result = yolo(CLOSE)
    step(0.5, 4)
    io.state = "walking"
    step(0.5, 1)
    assert g.snapshot()["visit"]["ended"] == "busy"
    io.state = "idle_home"
    io.result = yolo()
    step(1.0, 70)
    io.result = yolo(CLOSE)
    step(0.5, 4)
    assert g.snapshot()["visit"]["id"] == 2 and g.snapshot()["visit"]["active"]
    s["mode"] = "off"
    step(0.5, 1)
    assert g.snapshot()["visit"]["ended"] == "greeter off"


def test_live_frame_reuses_fresh_greeter_picture(monkeypatch):
    g, io, step, s = make()
    monkeypatch.setattr(gs, "_greeter", g, raising=False)
    monkeypatch.setattr(gs, "get", lambda: g)
    g.frame, g.frame_t = b"fresh", gs.time.monotonic()
    assert gs.live_frame() == b"fresh"
    g.frame_t -= 5                                        # old picture -> asks the webcam itself
    monkeypatch.setattr(gs, "load_settings", lambda: {"webcam_url": "http://cam:8771"})

    class R:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"new"
    seen = []
    monkeypatch.setattr(gs.urllib.request, "urlopen", lambda url, timeout: (seen.append(url), R())[1])
    assert gs.live_frame() == b"new" and seen == ["http://cam:8771/snapshot"]


def test_no_greeting_while_walked_with_the_remote():
    g, io, step, s = make()
    io.walking = True
    io.moving = lambda: io.walking
    io.result = yolo(CLOSE)
    step(0.4, 10)
    assert io.said == [] and "walking" in g.snapshot()["status"]
    io.walking = False                                       # stopped: the person still there gets greeted
    step(0.4, 2)
    assert len(io.said) == 1
