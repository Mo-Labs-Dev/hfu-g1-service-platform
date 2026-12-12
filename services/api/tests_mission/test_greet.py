"""'Hallo G1' -> greeting with the hands (open hand to the person / wave); handshake only when allowed."""
import numpy as np
import pytest

from app.services import greet_service as gs
from app.services import interaction_control as ic
from app.services import robot_hub
from app.services.voice_listener import VoiceListener


def test_is_greeting_only_pure_greetings():
    for t in ("Hallo", "hallo g1", "Hi!", "Guten Morgen", "good morning everyone", "Servus", "moin moin", "Hello there"):
        assert gs.is_greeting(t), t
    for t in ("hallo wie spät ist es", "hi can you show me the printer", "what is this", "", "danke"):
        assert not gs.is_greeting(t), t


class Fake:
    def __init__(self, texts):
        self.texts, self.said, self.cmds, self.t = list(texts), [], [], 0.0

    def transcribe(self, audio):
        return self.texts.pop(0), "de"

    def dispatch(self, cmd, lang):
        self.cmds.append(cmd)
        return "Hallo! Schön, dass Sie da sind.", 2.0

    def say(self, text, lang):
        self.said.append(text)


def test_hallo_g1_greets_but_hey_g1_stays_ja():
    f = Fake(["Hallo G1!", "Hey G1.", "Hallo G1!"])
    lst = VoiceListener(f.transcribe, f.dispatch, f.say, clock=lambda: f.t)
    lst.on_utterance(np.zeros(8000, np.int16))
    assert f.cmds == ["hallo"] and f.said == []
    f.t = 10.0
    lst.on_utterance(np.zeros(8000, np.int16))
    assert f.said == ["Ja?"] and f.cmds == ["hallo"]             # "Hey G1" alone: the short question
    f.t = 20.0
    lst.on_utterance(np.zeros(8000, np.int16))
    assert f.cmds == ["hallo"]                                   # at most one greeting per 45 s


def test_greet_points_open_hand_at_a_person_else_waves(tmp_path, monkeypatch):
    monkeypatch.setattr(ic, "SETTINGS_FILE", str(tmp_path / "ic.json"))
    sent = []

    def fake_post(url, payload=None, timeout=3.0):
        sent.append((url.rsplit("/", 1)[-1], payload))
        return 200, {"ends_in_ms": 2500}
    monkeypatch.setattr(robot_hub, "post_json", fake_post)
    monkeypatch.setattr(ic, "record", lambda *a, **k: None)
    monkeypatch.setattr(gs, "find_person", lambda: {"yaw": -12.0, "pitch": 30.0, "distance_m": 1.8})
    reply, secs = gs.greet("de")
    assert sent[0][0] == "point_side" and sent[0][1]["arm"] == "left" and sent[0][1]["pitch"] == 15.0
    assert sent[1][0] == "speak" and sent[1][1]["gestures"] is False and reply.startswith("Hallo")
    sent.clear()
    monkeypatch.setattr(gs, "find_person", lambda: None)
    gs.greet("en")
    assert sent[0] == ("gesture", {"name": "wave", "seconds": 5})
    sent.clear()
    ic.save_settings({"greet_hands": False})
    gs.greet("en")
    assert [s[0] for s in sent] == ["speak"]                      # switched off: only words


def test_handshake_off_by_default(tmp_path, monkeypatch):
    monkeypatch.setattr(ic, "SETTINGS_FILE", str(tmp_path / "ic.json"))
    assert not gs.handshake_allowed()
    ic.save_settings({"handshake": True})
    assert gs.handshake_allowed()
