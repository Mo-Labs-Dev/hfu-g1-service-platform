"""Permanent visitor page: code, open/closed, study pause, rate limit, feedback without contact data."""
import json

import pytest

from app.services import lab_visit_service as lv


@pytest.fixture
def data(tmp_path, monkeypatch):
    monkeypatch.setattr(lv, "SETTINGS_FILE", str(tmp_path / "lab_visit.json"))
    monkeypatch.setattr(lv, "FEEDBACK_FILE", str(tmp_path / "fb.jsonl"))
    monkeypatch.setattr(lv, "PUBLIC_URL_FILE", str(tmp_path / "public_url.txt"))
    monkeypatch.setattr(lv, "_DATA", str(tmp_path))
    lv._last_ask.clear()
    return tmp_path


def test_closed_by_default_and_code_rotates(data):
    s = lv.load_settings()
    assert s["open"] is False and lv.CODE_RE.match(s["code"])
    assert lv.closed_reason() == "closed"
    assert lv.code_ok(s["code"]) and not lv.code_ok("") and not lv.code_ok("zzzzzz")
    lv.save_settings({"open": True})
    assert lv.closed_reason() == ""
    old = s["code"]
    new = lv.save_settings({"new_code": True})["code"]
    assert new != old and not lv.code_ok(old) and lv.code_ok(new)


def test_paused_during_a_study_session(data, monkeypatch):
    lv.save_settings({"open": True})
    from app.services import study_service

    class R:
        state = {"active": True}
    monkeypatch.setattr(study_service, "runner", R())
    assert lv.closed_reason() == "study"


def test_rate_limit_per_phone(data):
    assert lv.may_ask("1.2.3.4", now=100.0) == ""
    assert lv.may_ask("1.2.3.4", now=103.0) == "wait"
    assert lv.may_ask("5.6.7.8", now=103.0) == ""
    assert lv.may_ask("1.2.3.4", now=107.0) == ""


def test_feedback_keeps_no_contact_data(data):
    rec = lv.add_feedback(5, "Super! Schreib mir: max@example.org oder +49 170 1234567", "de")
    assert "@" not in rec["text"] and "1234567" not in rec["text"]
    with pytest.raises(ValueError):
        lv.add_feedback(7, "", "en")
    lv.add_feedback(3, "ok", "en")
    fb = lv.feedback()
    assert fb["count"] == 2 and fb["average"] == 4.0 and fb["items"][0]["stars"] == 3


def test_public_url_only_tailscale(data):
    (data / "public_url.txt").write_text("https://g1-lab.tail1234.ts.net\n")
    assert lv.public_base() == "https://g1-lab.tail1234.ts.net"
    assert lv.page_url().startswith("https://g1-lab.tail1234.ts.net/lab?k=")
    (data / "public_url.txt").write_text("http://evil.example.com")
    assert lv.public_base() == ""


def test_gateway_publishes_only_the_visitor_paths():
    import importlib.util
    import os
    spec = importlib.util.spec_from_file_location(
        "gw", os.path.join(os.path.dirname(__file__), "..", "audience", "audience_gateway.py"))
    gw = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gw)
    assert gw.allowed("GET", "/lab") and gw.allowed("POST", "/api/lab/visit/ask")
    assert gw.allowed("GET", "/api/lab/visit/photo/kitchen.jpg?k=x")
    for m, p in [("GET", "/api/lab/visit/admin"), ("POST", "/api/lab/visit/admin"), ("GET", "/api/lab/visit/qr.png"),
                 ("GET", "/api/lab/visit/photo/../../x.jpg"), ("GET", "/api/robots"), ("POST", "/api/interaction/ask")]:
        assert not gw.allowed(m, p), (m, p)
