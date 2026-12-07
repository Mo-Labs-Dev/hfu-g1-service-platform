"""Speak-while-thinking in the chat: Ollama streams, the voice bridge gets one sentence at a time."""
import asyncio
import json
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

try:
    import httpx  # noqa: F401
except ImportError:                                  # dev machine without httpx: a stub is enough
    stub = types.ModuleType("httpx")

    class HTTPError(Exception):
        pass

    stub.HTTPError = HTTPError
    stub.AsyncClient = object
    stub.Timeout = lambda *a, **k: None
    sys.modules["httpx"] = stub

from app.services import interaction_service as isv  # noqa: E402


class FakeResp:
    def __init__(self, data=None, lines=None):
        self._data, self._lines = data, lines or []

    def raise_for_status(self):
        pass

    def json(self):
        return self._data

    async def aiter_lines(self):
        for line in self._lines:
            await asyncio.sleep(0.05)
            yield line

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False


class FakeClient:
    spoken: list = []
    whole_calls = 0
    stream_lines: list = []

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def aclose(self):
        pass

    def stream(self, method, url, json=None):
        assert json["stream"] is True and "format" not in json
        assert "Return only the words you say" in json["messages"][0]["content"]
        return FakeResp(lines=FakeClient.stream_lines)

    async def post(self, url, json=None):
        if url.endswith("/speak"):
            FakeClient.spoken.append(json["text"])
            FakeClient.queued = FakeClient.__dict__.get("queued", []) + [json.get("queue", False)]
            return FakeResp({"accepted": True, "ends_in_ms": 1200})
        FakeClient.whole_calls += 1
        return FakeResp({"message": {"content": '{"answer": "Hello from the old way."}'}})


def lines(*pieces):
    out = [json.dumps({"message": {"content": p}, "done": False}) for p in pieces]
    return out + [json.dumps({"message": {"content": ""}, "done": True})]


def setup(monkeypatch, tmp_path):
    monkeypatch.setattr(isv.httpx, "AsyncClient", FakeClient, raising=False)
    monkeypatch.setattr(isv.httpx, "Timeout", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(isv, "STREAM_SPEECH", True)
    monkeypatch.setattr(isv, "format_knowledge", lambda k: "")
    monkeypatch.setattr(isv, "retrieve_knowledge", lambda q: [])
    from app.services import interaction_control, talk_cards_service, talk_gestures
    monkeypatch.setattr(interaction_control, "SETTINGS_FILE", str(tmp_path / "s.json"))
    monkeypatch.setattr(interaction_control, "LOG_FILE", str(tmp_path / "log.jsonl"))
    monkeypatch.setattr(interaction_control, "broadcaster", lambda e: None, raising=False)
    monkeypatch.setattr(talk_cards_service, "fixed_answer", lambda q, l: None)
    monkeypatch.setattr(talk_gestures, "gesture_for", lambda *a, **k: None)
    FakeClient.spoken, FakeClient.whole_calls = [], 0


def test_spoken_answer_streams_sentence_by_sentence(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    FakeClient.stream_lines = lines("Welcome to the HFU lab. ", "I am G1. ", "Ask me about ", "the robots here!")
    res = asyncio.run(isv.InteractionService().ask("hello", speak=True, language="en", source="mic"))
    assert FakeClient.spoken[0] == "Welcome to the HFU lab."
    assert len(FakeClient.spoken) >= 2 and FakeClient.whole_calls == 0
    assert res["answer"].startswith("Welcome") and res["speech_accepted"] and res["speech_ends_in_ms"] == 1200


def test_text_only_answers_keep_the_checked_json_way(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    res = asyncio.run(isv.InteractionService().ask("hello", speak=False, language="en", source="studio"))
    assert res["answer"] == "Hello from the old way." and FakeClient.spoken == [] and FakeClient.whole_calls == 1


def test_reasoning_only_stream_falls_back_to_the_old_way(monkeypatch, tmp_path):
    setup(monkeypatch, tmp_path)
    FakeClient.stream_lines = lines("Let me think about what the user asked. ")
    res = asyncio.run(isv.InteractionService().ask("hello", speak=True, language="en", source="mic"))
    assert FakeClient.whole_calls == 1 and res["answer"] == "Hello from the old way."
    assert FakeClient.spoken == ["Hello from the old way."]


def test_thinking_out_loud_is_retried_then_replaced():
    import asyncio
    from app.services import interaction_service as m
    svc = m.InteractionService()
    calls = []

    async def whole_leaks(messages, num_predict, max_chars):
        calls.append(messages)
        raise RuntimeError("The AI returned reasoning instead of a spoken answer")
    svc._ask_whole = whole_leaks
    msgs = [{"role": "system", "content": "x"}, {"role": "user", "content": "hi"}]
    assert asyncio.run(svc._ask_clean(msgs, 80, 450, "de")) == m.FALLBACK_REPLY["de"]
    assert len(calls) == 2 and calls[1][-2]["content"] == m.DIRECT_RULE and calls[1][-1]["content"] == "hi"

    answers = iter([RuntimeError("The AI returned reasoning instead of a spoken answer"), "Hello! How can I help?"])

    async def second_ok(messages, num_predict, max_chars):
        a = next(answers)
        if isinstance(a, Exception):
            raise a
        return a
    svc._ask_whole = second_ok
    assert asyncio.run(svc._ask_clean(msgs, 80, 450, "en")) == "Hello! How can I help?"


def test_new_chat_after_studio_restart_is_not_an_error():
    import asyncio
    from app.services import interaction_service as m
    svc = m.InteractionService()
    assert asyncio.run(svc.reset("11111111-2222-3333-4444-555555555555")) is True
