"""Machine finder (SIFT + homography) and the study's body language (markers, pointing, gestures)."""
import json

import cv2
import numpy as np
import pytest

from app.services import object_service as obj
from app.services import study_service as ss

RW, RH = 400, 300


def machine_photo(seed=1):
    """A textured fake 'coffee machine' front: blocks, circles, text."""
    rng = np.random.default_rng(seed)
    img = np.full((RH, RW, 3), 235, np.uint8)
    for _ in range(70):
        x, y = int(rng.integers(0, RW - 30)), int(rng.integers(0, RH - 30))
        c = tuple(int(v) for v in rng.integers(0, 255, 3))
        if rng.random() < 0.5:
            cv2.rectangle(img, (x, y), (x + int(rng.integers(8, 40)), y + int(rng.integers(8, 40))), c, -1)
        else:
            cv2.circle(img, (x + 10, y + 10), int(rng.integers(4, 16)), c, -1)
    cv2.putText(img, "BARISTA" if seed == 1 else "PRINTER %d" % seed, (60, 160), cv2.FONT_HERSHEY_SIMPLEX, 1.2, (20, 20, 20), 3)
    return img


def scene(photo, x0, y0, scale=0.8, tilt=0.06, seed=7):
    """Machine placed in a noisy 640x480 picture with a bit of perspective."""
    rng = np.random.default_rng(seed)
    bg = cv2.GaussianBlur(rng.integers(60, 140, (480, 640, 3)).astype(np.uint8), (0, 0), 3)
    w, h = RW * scale, RH * scale
    dst = np.float32([[x0, y0 + h * tilt], [x0 + w, y0], [x0 + w, y0 + h], [x0, y0 + h * (1 - tilt)]])
    H = cv2.getPerspectiveTransform(np.float32([[0, 0], [RW, 0], [RW, RH], [0, RH]]), dst)
    warped = cv2.warpPerspective(photo, H, (640, 480))
    mask = cv2.warpPerspective(np.full((RH, RW), 255, np.uint8), H, (640, 480))
    bg[mask > 0] = warped[mask > 0]
    return bg, H


def jpg(img):
    return cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 95])[1].tobytes()


GEO = {"hfov_deg": 50.0, "mirrored": False, "offset_deg": 0.0, "cam_pitch_deg": 0.0}


@pytest.fixture
def objs(tmp_path, monkeypatch):
    monkeypatch.setattr(obj, "OBJ_DIR", str(tmp_path / "objects"))
    monkeypatch.setattr(obj, "SETTINGS_FILE", str(tmp_path / "objects" / "settings.json"))
    monkeypatch.setattr(obj, "camera_geometry", lambda: dict(GEO))
    obj._cache.clear()
    obj._last.clear()
    return tmp_path


def test_enrol_parts_and_find_the_machine(objs):
    photo = machine_photo()
    with pytest.raises(ValueError, match="too few details"):
        obj.add_ref("S1", jpg(np.full((300, 400, 3), 128, np.uint8)))
    d = obj.add_ref("S1", jpg(photo))
    assert d["ready"] and len(d["refs"]) == 1
    # a part in the top-left quarter of the photo and a nonsense one that gets dropped
    d = obj.set_info("S1", name="Coffee machine", parts=[{"name": "water tank", "box": [0.1, 0.1, 0.2, 0.2]},
                                                       {"name": "", "box": [0, 0, 1, 1]}])
    assert d["name"] == "Coffee machine" and [p["name"] for p in d["parts"]] == ["water tank"]

    img, H = scene(photo, 330, 120)                    # machine on the right half
    res = obj.match("S1", img, GEO)
    assert res["found"] and res["inliers"] >= 14
    true_c = cv2.perspectiveTransform(np.float32([[[RW / 2, RH / 2]]]), H)[0][0]
    assert abs(res["center"][0] - true_c[0]) < 8 and abs(res["center"][1] - true_c[1]) < 8
    assert res["yaw"] > 5                               # right of the middle -> + (G1's right)
    tank = obj.find_part(res, "Tank")                   # prefix / case-insensitive
    true_t = cv2.perspectiveTransform(np.float32([[[0.2 * RW, 0.2 * RH]]]), H)[0][0]
    assert tank and abs(tank["xy"][0] - true_t[0]) < 8 and abs(tank["xy"][1] - true_t[1]) < 8
    assert tank["pitch"] > res["pitch"]                 # the tank is higher up than the centre


def test_other_machine_and_empty_scene_are_not_found(objs):
    obj.add_ref("S1", jpg(machine_photo(1)))
    img, _ = scene(machine_photo(99), 200, 100)        # a different machine
    assert not obj.match("S1", img, GEO)["found"]
    assert obj.match("S2", img, GEO)["reason"] == "no photo of this machine"


def test_bearing_geometry():
    assert obj.bearing(320, 240, 640, 480, GEO) == (0.0, 0.0)
    yaw, _ = obj.bearing(640, 240, 640, 480, GEO)
    assert yaw == pytest.approx(25.0, abs=0.1)          # image edge = half the field of view
    yaw_m, _ = obj.bearing(640, 240, 640, 480, {**GEO, "mirrored": True})
    assert yaw_m == pytest.approx(-25.0, abs=0.1)
    _, pitch = obj.bearing(320, 0, 640, 480, {**GEO, "cam_pitch_deg": -5})
    assert 13 < pitch < 15                              # 4:3 picture -> ~38.5 deg vertical, minus tilt


def test_remove_main_photo_drops_parts(objs):
    obj.add_ref("S1", jpg(machine_photo(1)))
    obj.add_ref("S1", jpg(machine_photo(2)))
    obj.set_info("S1", parts=[{"name": "cup", "box": [0.4, 0.6, 0.2, 0.2]}])
    d = obj.remove_ref("S1", 0)
    assert len(d["refs"]) == 1 and d["parts"] == []
    assert obj.clear("S1")["ready"] is False


# ---------------------------------------------------------------- study body language
def test_markers_are_never_spoken_or_shown():
    assert ss.strip_marks("Das ist der [P:Wassertank] Tank. [G:invite] Fragen?") == "Das ist der Tank. Fragen?"
    cfg = ss.load_config("/nonexistent.json")
    out = ss.fill("Hier [P] ist [Maschine].", cfg, "S1", keep_ll=False)
    assert "[P" not in out and "[" not in out
    assert "[P:cup]" in ss.fill("Hier [P:cup] ist es.", cfg, "S1", keep_ll=True)     # kept for the runner


class Hw:
    def __init__(self):
        self.calls = []

    def say(self, text, lang):
        self.calls.append(("say", text))
        return 2.0

    def point_at(self, yaw, pitch, seconds, arm=None):
        self.calls.append(("point_at", round(yaw), round(pitch), arm))
        return None

    def gesture(self, name, seconds):
        self.calls.append(("gesture", name))
        return None

    def point(self, side, seconds, angle=None):
        self.calls.append(("point", side))
        return None


def runner(tmp_path, cfg):
    r = ss.StudyRunner(Hw(), log_file=str(tmp_path / "log.jsonl"), config=lambda: cfg, sleep=lambda s: None,
                       background=False)
    r.cfg, r.state["station"], r.lang = cfg, "S1", "de"
    return r


def test_explain_points_at_machine_and_parts_and_talks(objs, monkeypatch):
    photo = machine_photo()
    obj.add_ref("S1", jpg(photo))
    obj.set_info("S1", parts=[{"name": "water tank", "box": [0.1, 0.1, 0.2, 0.2]}])
    img, _ = scene(photo, 330, 120)
    monkeypatch.setattr(obj, "_frame", lambda: jpg(img))
    cfg = ss.load_config(str(objs / "none.json"))
    r = runner(objs, cfg)
    r.machine = obj.locate("S1")
    r.machine.update(station="S1", at=r.clock())
    r._speak("Das ist unsere Maschine. Hier ist der [P:Wassertank] Tank. Sie macht Kaffee.", "say", "S1-E1",
             talk=True, point_first=True)
    kinds = [c[0] for c in r.hw.calls]
    assert kinds == ["point_at", "say", "point_at", "say", "say", "gesture"]
    assert r.hw.calls[0][1] > 5 and r.hw.calls[0][3] == "right"   # the machine is on G1's right -> right arm
    assert r.hw.calls[2][3] == "right"                 # the same arm for the whole machine
    said = [c[1] for c in r.hw.calls if c[0] == "say"]
    assert said[1] == "Hier ist der Tank." and not any("[" in x for x in said)
    logs = [json.loads(x) for x in open(objs / "log.jsonl")]
    pm = [x for x in logs if x["event"] == "point_machine"]
    assert pm[0]["text"] == "machine"
    assert pm[1]["text"] == "Wassertank" and pm[1]["result"] == "part not found"   # != "water tank" -> machine
    assert pm[2]["text"] == "machine" and pm[2]["result"] == "ok"


def test_no_machine_no_pointing_decision_texts_without_gestures(objs, monkeypatch):
    cfg = ss.load_config(str(objs / "none.json"))
    r = runner(objs, cfg)
    r._speak("Eins. [P] Zwei.", "say", "S1-A")         # no photo -> no pointing, no talk gestures
    assert [c[0] for c in r.hw.calls] == ["say", "say"]
    r.hw.calls.clear()
    r._speak("Eins. [G:invite] Zwei.", "say", "S1-A")   # an explicit gesture marker still works
    assert [c[0] for c in r.hw.calls] == ["say", "say", "gesture"] and r.hw.calls[2][1] == "invite"


def test_aim_spreads_parts_from_the_machine_middle(objs):
    res = {"found": True, "yaw": -2.0, "pitch": 0.0,
           "parts": [{"name": "Maschine", "yaw": -1.0, "pitch": 0.0, "xy": [0, 0]},
                     {"name": "Mühle", "yaw": 9.0, "pitch": 2.0, "xy": [0, 0]}]}
    m = obj.aim(res)
    assert m == {"yaw": -1.0, "pitch": 0.0, "arm": "left"}             # the "Maschine" part wins over the middle
    g = obj.aim(res, obj.find_part(res, "mühle"))
    assert g["arm"] == "left" and g["yaw"] == -1.0 + 10.0 * 1.5 and g["pitch"] == 3.0
