"""Face pointing (Herr Bejan) - consent gate, enrolment, bearing, fallback. Fake nets, no models."""
import os

import cv2
import numpy as np
import pytest

from app.services import face_service as fs
from app.services import study_service as ss

W, H = 640, 480
BEJAN, VISITOR = (255, 0, 0), (0, 255, 0)          # BGR colour of the fake "face" squares


class FakeDet:
    def __init__(self):
        self.faces = []

    def setInputSize(self, size):
        self.size = size

    def detect(self, img):
        if not self.faces:
            return 1, None
        sx = img.shape[1] / W                         # faces are given in 640-wide coordinates
        rows = [[x * sx, y * sx, w * sx, h * sx] + [0] * 10 + [0.99] for x, y, w, h in self.faces]
        return 1, np.array(rows, np.float32)


class FakeRec:
    def alignCrop(self, img, face):
        x, y, w, h = (int(v) for v in face[:4])
        return cv2.resize(img[y:y + h, x:x + w], (112, 112))

    def feature(self, crop):
        b, g, r = crop.reshape(-1, 3).mean(0)
        v = np.zeros(128, np.float32)
        v[0], v[1], v[2] = b, g, r + 1
        return v[None, :]


def picture(det, faces):
    """faces: [(x, colour)] -> jpeg with one 80x80 square per face, det told where they are."""
    img = np.full((H, W, 3), 128, np.uint8)
    det.faces = []
    for x, col in faces:
        cv2.rectangle(img, (x, 150), (x + 80, 230), col, -1)
        det.faces.append((x, 150, 80, 80))
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 98])[1].tobytes()


@pytest.fixture
def face(tmp_path, monkeypatch):
    monkeypatch.setattr(fs, "FACE_DIR", str(tmp_path / "face"))
    monkeypatch.setattr(fs, "SETTINGS_FILE", str(tmp_path / "face" / "face.json"))
    monkeypatch.setattr(fs, "REFS_FILE", str(tmp_path / "face" / "refs.npy"))
    monkeypatch.setattr(fs, "models_present", lambda: True)
    det, rec = FakeDet(), FakeRec()
    monkeypatch.setattr(fs, "_get_nets", lambda: (det, rec))
    fs._last.update(t=0.0, result=None)
    return det


def test_off_until_consent_and_switched_on(face):
    assert fs.status()["why"] == "waiting for consent"
    s = fs.save_settings({"enabled": True})                     # cannot switch on without consent
    assert not s["enabled"]
    fs.enrol(picture(face, [(280, BEJAN)]))
    assert not fs.active()
    assert fs.locate(frame_source=lambda: picture(face, [(280, BEJAN)]))["reason"] == "face recognition is off"
    s = fs.save_settings({"consent_confirmed": True, "consent_by": "N. Tugarin"})
    assert s["consent_at"] and s["consent_by"] == "N. Tugarin" and not s["enabled"]
    fs.save_settings({"enabled": True})
    assert fs.active() and fs.status()["why"] == "on"
    s = fs.save_settings({"consent_confirmed": False})          # withdrawing consent switches it off
    assert not s["enabled"] and not s["consent_by"] and not fs.active()


def test_enrol_needs_exactly_one_face_and_files_are_private(face):
    with pytest.raises(ValueError, match="no face"):
        fs.enrol(picture(face, []))
    with pytest.raises(ValueError, match="2 faces"):
        fs.enrol(picture(face, [(100, BEJAN), (400, VISITOR)]))
    st = fs.enrol(picture(face, [(280, BEJAN)]))
    assert st["refs"] == 1 and os.path.exists(fs.crop_path(0))
    assert oct(os.stat(fs.REFS_FILE).st_mode & 0o777) == "0o600"
    assert oct(os.stat(fs.crop_path(0)).st_mode & 0o777) == "0o600"
    fs.enrol(picture(face, [(100, BEJAN)]))
    assert fs.remove_ref(0)["refs"] == 1 and os.path.exists(fs.crop_path(0)) and not os.path.exists(fs.crop_path(1))
    fs.clear_all()
    assert fs.status()["refs"] == 0 and not os.path.exists(fs.crop_path(0))


def ready(face):
    fs.enrol(picture(face, [(280, BEJAN)]))
    fs.save_settings({"consent_confirmed": True, "consent_by": "test"})
    fs.save_settings({"enabled": True})


def test_locate_finds_him_among_visitors_and_gives_the_bearing(face):
    ready(face)
    res = fs.locate(frame_source=lambda: picture(face, [(40, VISITOR), (520, BEJAN)]))
    assert res["found"] and res["faces"] == 2 and res["score"] > 0.9
    # centre x = 560 of 640 -> +0.375 * 50 deg = +18.75 deg (to G1's right)
    assert res["angle"] == pytest.approx(18.8, abs=0.1)
    res = fs.locate(frame_source=lambda: picture(face, [(40, BEJAN)]))
    assert res["angle"] == pytest.approx(-18.8, abs=0.1)
    fs.save_settings({"mirrored": True, "offset_deg": 2})
    assert fs.locate(frame_source=lambda: picture(face, [(40, BEJAN)]))["angle"] == pytest.approx(20.8, abs=0.1)


def test_locate_not_found_and_camera_errors(face):
    ready(face)
    res = fs.locate(tries=2, gap_s=0, frame_source=lambda: picture(face, [(200, VISITOR)]))
    assert not res["found"] and res["faces"] == 1 and "angle" not in res

    def broken():
        raise OSError("timed out")
    res = fs.locate(tries=1, frame_source=broken)
    assert not res["found"] and "camera" in res["reason"]


def test_test_picture_draws_but_saves_nothing(face):
    ready(face)
    before = sorted(os.listdir(fs.FACE_DIR))
    res, jpg = fs.test_picture(frame_source=lambda: picture(face, [(520, BEJAN), (40, VISITOR)]))
    assert res["found"] and res["faces"] == 2 and jpg[:2] == b"\xff\xd8"
    assert sorted(os.listdir(fs.FACE_DIR)) == before


# ---------------------------------------------------------------- study runner
class Hw:
    def __init__(self, refuse_angle=False):
        self.points, self.refuse_angle = [], refuse_angle

    def say(self, text, lang):
        return 0.0

    def point(self, side, seconds, angle=None):
        self.points.append((side, angle))
        return "refused: cannot reach" if (angle is not None and self.refuse_angle) else None


def runner(tmp_path, hw):
    cfg = ss.load_config(str(tmp_path / "none.json"))
    r = ss.StudyRunner(hw, log_file=str(tmp_path / "log.jsonl"), config=lambda: cfg, sleep=lambda s: None,
                       background=False)
    r.cfg, r.state["station"] = cfg, "S1"
    return r


def last_point_log(tmp_path):
    import json
    recs = [json.loads(x) for x in open(tmp_path / "log.jsonl")]
    return [x for x in recs if x["event"] == "point_ll"][-1]


def test_runner_points_where_the_camera_sees_him(face, tmp_path, monkeypatch):
    ready(face)
    monkeypatch.setattr(fs, "_frame", lambda: picture(face, [(520, BEJAN)]))
    hw = Hw()
    r = runner(tmp_path, hw)
    r._speak("Entscheiden wird [LL].", "decision")
    assert hw.points == [("right", pytest.approx(18.8, abs=0.1))]
    rec = last_point_log(tmp_path)
    assert rec["result"] == "ok" and rec["how"].startswith("camera +19 deg")


def test_runner_falls_back_to_the_side(face, tmp_path, monkeypatch):
    hw = Hw()
    r = runner(tmp_path, hw)
    r._speak("Entscheiden wird [LL].", "decision")          # recognition off -> side, camera not asked
    assert hw.points == [("right", None)] and last_point_log(tmp_path)["how"] == "side"
    ready(face)
    monkeypatch.setattr(fs, "_frame", lambda: picture(face, [(100, VISITOR)]))
    r._speak("Entscheiden wird [LL].", "decision")          # not found -> side
    assert hw.points[-1] == ("right", None) and "not in view" in last_point_log(tmp_path)["how"]
    monkeypatch.setattr(fs, "_frame", lambda: picture(face, [(520, BEJAN)]))
    hw.refuse_angle = True
    r._speak("Entscheiden wird [LL].", "decision")          # angle refused by the robot -> side
    assert hw.points[-2:] == [("right", pytest.approx(18.8, abs=0.1)), ("right", None)]
    assert "side instead" in last_point_log(tmp_path)["how"]


def test_runner_uses_where_it_saw_him_a_moment_ago(face, tmp_path, monkeypatch):
    ready(face)
    hw = Hw()
    r = runner(tmp_path, hw)
    r.state.update(phase="explaining", station_i=0)
    r._saw_ll(-22.0, 0.8)                                   # the tracker saw him on the left
    monkeypatch.setattr(fs, "_frame", lambda: picture(face, [(300, VISITOR)]))   # now he is out of the picture
    r._speak("Entscheiden wird [LL].", "decision")
    assert hw.points[-1] == ("right", -22.0)
    assert "seen" in last_point_log(tmp_path)["how"]
    r.state.update(station_i=1)                             # next station: G1 has turned - old sighting not used
    r._speak("Entscheiden wird [LL].", "decision")
    assert hw.points[-1] == ("right", None)


class TurnHw(Hw):
    def __init__(self, find_after=None):
        super().__init__()
        self.turns, self.pointed_at, self.find_after = [], [], find_after

    def turn_search(self, direction, max_deg, look, should_stop, invert=False):
        self.turns.append(("search", direction, max_deg))
        return (4.0, 60.0) if self.find_after else (None, max_deg)

    def turn_by(self, direction, deg, should_stop, invert=False):
        self.turns.append(("back", direction, round(deg)))

    def point_at(self, yaw, pitch, seconds, arm=None):
        self.pointed_at.append((yaw, arm))
        return None


def test_turn_to_find_points_then_turns_back(face, tmp_path, monkeypatch):
    ready(face)
    fs.save_settings({"turn_to_find": True, "turn_max_deg": 120})
    monkeypatch.setattr(fs, "_frame", lambda: picture(face, [(300, VISITOR)]))     # not in the picture
    hw = TurnHw(find_after=True)
    r = runner(tmp_path, hw)
    r.state.update(phase="deciding", station_i=0)
    r._speak("Entscheiden wird [LL].", "decision")
    assert hw.turns == [("search", "right", 120.0), ("back", "left", 60)]
    assert hw.pointed_at == [(4.0, "right")] and hw.points == []
    assert "turned 60 deg" in last_point_log(tmp_path)["how"]


def test_turn_to_find_not_found_turns_back_before_side_pointing(face, tmp_path, monkeypatch):
    ready(face)
    fs.save_settings({"turn_to_find": True, "turn_max_deg": 90})
    monkeypatch.setattr(fs, "_frame", lambda: picture(face, [(300, VISITOR)]))
    hw = TurnHw(find_after=False)
    r = runner(tmp_path, hw)
    r.state.update(phase="deciding", station_i=0)
    r._speak("Entscheiden wird [LL].", "decision")
    assert hw.turns == [("search", "right", 90.0), ("back", "left", 90)]
    assert hw.points == [("right", None)]                    # side pointing after facing forward again
    assert r._turned is None
