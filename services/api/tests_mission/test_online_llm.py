"""Online answers for normal conversations: OpenAI when switched on + key present, else / on error local."""
import asyncio

import pytest

from app.services import interaction_control as ic  # noqa: E402


def test_online_needs_switch_and_key(tmp_path, monkeypatch):
    monkeypatch.setattr(ic, "SETTINGS_FILE", str(tmp_path / "s.json"))
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert ic.load_settings()["online"] is False and ic.load_settings()["online_model"] == "gpt-6-luna"
    ic.save_settings({"online": True})
    assert not ic.online_ready()                       # no key -> local model
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    assert ic.online_ready()
    with pytest.raises(ValueError):
        ic.save_settings({"online_model": "something-else"})


class FakeResp:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


class FakeClient:
    sent = None

    def __init__(self, *a, **k):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def post(self, url, headers=None, json=None):
        FakeClient.sent = (url, headers, json)
        return FakeResp({"output": [{"content": [{"type": "output_text", "text": "Hallo! Ich bin G1."}]}]})


def test_ask_online_sends_the_conversation(monkeypatch):
    pytest.importorskip("httpx")
    from app.services import interaction_service as isvc
    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.setattr(isvc.httpx, "AsyncClient", FakeClient)
    msgs = [{"role": "system", "content": "You are G1. " + isvc.JSON_RULE},
            {"role": "user", "content": "Hi"}, {"role": "assistant", "content": "Hello"},
            {"role": "user", "content": "/no_think\nWer bist du?"}]
    out = asyncio.run(isvc.interaction_service._ask_online(msgs, "gpt-6-luna", 120, 450))
    assert out == "Hallo! Ich bin G1."
    url, headers, body = FakeClient.sent
    assert url.endswith("/v1/responses") and headers["Authorization"] == "Bearer test-key"
    assert body["model"] == "gpt-6-luna" and isvc.JSON_RULE not in body["instructions"]
    assert body["input"][-1] == {"role": "user", "content": "Wer bist du?"} and len(body["input"]) == 3
