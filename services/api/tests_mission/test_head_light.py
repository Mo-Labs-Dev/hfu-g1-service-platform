import numpy as np

from app.services.head_light import HeadLight
from app.services.voice_listener import VoiceListener


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def test_head_light_dedupes_and_refreshes():
    clk, sent = Clock(), []
    hl = HeadLight(sent.append, clock=clk, run=lambda f: f(), enabled=True)
    assert hl.set("listening")
    assert not hl.set("listening")
    assert hl.set("thinking")
    assert hl.set("attention")
    assert not hl.set("attention")
    clk.t += 5.1
    assert hl.set("thinking")
    assert [p["state"] for p in sent] == ["listening", "thinking", "attention", "thinking"]


def test_head_light_off_and_errors_are_quiet():
    assert not HeadLight(lambda p: None, enabled=False).set("listening")

    def boom(p):
        raise OSError("bridge down")
    assert HeadLight(boom, run=lambda f: f(), enabled=True).set("listening")


def test_listener_light_states():
    clk, seen = Clock(), []

    def dispatch(cmd, lang):
        seen.append(("during", vl.light_state()))
        return "Hello there", 1.0
    vl = VoiceListener(lambda a: ("hey g1 how are you today", "en"), dispatch, lambda t, l: None, clock=clk)
    vl.light = seen.append
    assert vl.light_state() == "idle"
    vl.on_utterance(np.zeros(16000, np.int16), clk.t)
    assert ("during", "thinking") in seen
    assert seen[-1] == "listening" and vl.light_state() == "listening"
    clk.t = vl.talk_until + 0.1
    assert vl.light_state() == "idle"


def test_listener_light_back_after_dispatch_error():
    clk = Clock()

    def dispatch(cmd, lang):
        raise RuntimeError("x")
    vl = VoiceListener(lambda a: ("hey g1 what is this lab", "en"), dispatch, lambda t, l: None, clock=clk)
    vl.on_utterance(np.zeros(16000, np.int16), clk.t)
    assert not vl.thinking and vl.light_state() == "listening"
