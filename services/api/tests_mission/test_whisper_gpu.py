import numpy as np

from app.services import whisper_gpu


def make(lang_logits, no_speech, text="Hey G1, was ist das?"):
    w = whisper_gpu.HFWhisper.__new__(whisper_gpu.HFWhisper)
    w.name = "test"
    calls = {}

    def first_step(feats):
        return ("de" if lang_logits["de"] > lang_logits["en"] else "en"), no_speech
    w.first_step = first_step

    class Proc:
        def __call__(self, x, sampling_rate, return_tensors):
            class F:
                input_features = type("X", (), {"to": lambda self, *a: "feats"})()
            return F()

        def batch_decode(self, out, skip_special_tokens):
            return [" " + text + " "]

    class Model:
        def generate(self, feats, task, language, max_new_tokens):
            calls["language"] = language
            return [[1]]

    class Torch:
        float16 = "fp16"

        class inference_mode:
            def __enter__(self):
                return None

            def __exit__(self, *a):
                return False

    w.proc, w.model, w.torch = Proc(), Model(), Torch()
    return w, calls


def test_transcribe_picks_de_or_en_and_respects_hint():
    w, calls = make({"de": 5, "en": 1}, 0.01)
    assert w.transcribe(np.zeros(16000, np.float32)) == ("Hey G1, was ist das?", "de")
    assert calls["language"] == "de"
    w, calls = make({"de": 5, "en": 1}, 0.01, text="Hello")
    assert w.transcribe(np.zeros(16000, np.float32), language="en") == ("Hello", "en")
    assert calls["language"] == "en"


def test_no_speech_returns_empty_without_generating():
    w, calls = make({"de": 1, "en": 5}, 0.9)
    assert w.transcribe(np.zeros(16000, np.float32)) == ("", "en")
    assert "language" not in calls


def test_engine_off_when_forced_cpu(monkeypatch):
    monkeypatch.setenv("G1_WAKE_ENGINE", "cpu")
    assert whisper_gpu.available() is False
