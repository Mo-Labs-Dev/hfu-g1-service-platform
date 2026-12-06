import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import settings_service as ss          # noqa: E402
from app.services.users_service import allowed           # noqa: E402
from app.services.voice_listener import VoiceListener    # noqa: E402


def test_defaults_save_and_validation(tmp_path):
    f = str(tmp_path / "s.json")
    assert ss.load(f) == ss.DEFAULT
    s = ss.save({"studio_lang": "de", "robot_lang": "en", "mic_enabled": False}, f)
    assert ss.load(f) == s == {**ss.DEFAULT, "studio_lang": "de", "robot_lang": "en", "mic_enabled": False}
    for bad in ({"studio_lang": "fr"}, {"robot_lang": "it"}, {"mic_enabled": "yes"}):
        with pytest.raises(ValueError):
            ss.save(bad, f)
    assert ss.load(f)["studio_lang"] == "de"                 # bad change did not touch the file
    assert ss.clean({"unknown": 1}) == {}


def test_broken_file_gives_defaults(tmp_path):
    f = tmp_path / "s.json"
    f.write_text("{not json")
    assert ss.load(str(f)) == ss.DEFAULT


def test_volume_range():
    for v in (-1, 101, 50.5):
        with pytest.raises(ValueError):
            ss.set_volume(v)


def test_only_admins_change_settings_everyone_reads_language():
    assert allowed("operator", "PUT", "/api/system/settings")[0] is False
    assert allowed(None, "PUT", "/api/system/settings/volume")[0] is False
    assert allowed("admin", "PUT", "/api/system/settings")[0] is True
    assert allowed("viewer", "GET", "/api/settings/public")[0] is True
    assert allowed(None, "GET", "/api/settings/public")[0] is True


def test_forced_language_changes_the_answer_language():
    seen = []
    lst = VoiceListener(lambda a: ("hey g1 what is this lab", "de"),
                        lambda cmd, lang: (seen.append(lang), ("ok", 1.0))[1],
                        lambda t, l: None, clock=lambda: 0.0)
    lst.on_utterance(np.zeros(8000, np.int16))
    assert seen == ["de"]                                     # auto: the visitor's language
    lst.forced_lang = lambda: "en"
    lst.speaking, lst.talk_until = [], 0.0
    lst.clock = lambda: 100.0
    lst.on_utterance(np.zeros(8000, np.int16))
    assert seen[-1] == "en"


def test_camera_eye_file_and_judge(tmp_path):
    f = str(tmp_path / "nav2" / "camera_eye.json")
    assert ss.get_camera_eye(f)["source"] == "off"                 # robot folder missing -> off
    assert ss.set_camera_eye("webcam", f)["source"] == "webcam"
    assert ss.get_camera_eye(f)["source"] == "webcam"
    with pytest.raises(ValueError):
        ss.set_camera_eye("laser", f)
    img = {"width": 640}
    box = lambda x1, x2: {"x1": x1, "y1": 0, "x2": x2, "y2": 100}
    assert ss.judge({"image": img, "detections": [{"label": "person", "confidence": 0.8, "bbox": box(200, 400)}]})["kind"] == "person"
    assert ss.judge({"image": img, "detections": [{"label": "person", "confidence": 0.8, "bbox": box(0, 50)}]})["kind"] == "clear"
    assert ss.judge({"image": img, "detections": [{"label": "chair", "confidence": 0.7, "bbox": box(200, 400)}]})["label"] == "chair"
