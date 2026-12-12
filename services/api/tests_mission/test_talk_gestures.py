"""Every G1 sentence -> talking hands, but never during the study's own texts, never twice at once."""
import pytest

from app.services import robot_hub
from app.services import study_service as ss
from app.services import talk_gestures as tg


@pytest.fixture
def calls(tmp_path, monkeypatch):
    monkeypatch.setattr(tg, "FILE", str(tmp_path / "tg.json"))
    tg.set_enabled(True)
    tg._last.update(t=0.0, until=0.0, result="")
    sent = []

    def fake_post(url, payload=None, timeout=3.0):
        if url.endswith("/speak"):
            return 200, {"accepted": True, "ends_in_ms": 4000}
        sent.append((url, payload))
        return 200, {}
    monkeypatch.setattr(robot_hub, "_post_json", fake_post)

    class T:                                     # run the "thread" at once
        def __init__(self, target, daemon=True):
            self.t = target

        def start(self):
            self.t()
    monkeypatch.setattr(tg.threading, "Thread", T)
    monkeypatch.setattr(ss, "runner", None)
    return sent


def test_every_speech_gets_talking_hands_once(calls):
    robot_hub.post_json(f"{robot_hub.VOICE}/speak", {"text": "Willkommen im Service-Labor der Hochschule!"})
    assert len(calls) == 1 and calls[0][0].endswith("/api/arm/gesture") and calls[0][1]["name"] == "talk"
    tg.gesture_for("Willkommen im Service-Labor der Hochschule!", 4000)   # same sentence, second speak path
    assert len(calls) == 1
    robot_hub.post_json(f"{robot_hub.VOICE}/speak", {"text": "Ja?"})     # too short
    robot_hub.post_json(f"{robot_hub.VOICE}/speak", {"text": "x" * 80, "gestures": False})
    assert len(calls) == 1


def test_off_switch_and_study_session(calls, monkeypatch):
    tg.set_enabled(False)
    tg.gesture_for("Das ist ein langer Satz, den G1 jetzt sagt.", 5000)
    assert calls == []
    tg.set_enabled(True)

    class R:
        state = {"active": True, "phase": "deciding"}
    monkeypatch.setattr(ss, "runner", R())
    tg.gesture_for("Entscheiden wird Herr Bejan – das ist ein langer Satz.", 5000)
    assert calls == []                             # decision texts: never gestures
    R.state = {"active": True, "phase": "questions"}
    monkeypatch.setattr(ss, "llm_provider", lambda: "local")
    tg.gesture_for("Die Maschine schafft etwa zwanzig Tassen pro Stunde.", 5000)
    assert len(calls) == 1                         # free answer in the question window
