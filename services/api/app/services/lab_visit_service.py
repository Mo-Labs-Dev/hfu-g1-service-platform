"""Permanent visitor page ("Talk to G1"): a fixed QR code in the lab -> visitors' own phones.

What visitors can do: talk to G1 (voice / text - G1 answers aloud and on the phone), read about the
lab's places (map destinations with their texts and photos), ask for a gesture (only when the operator
has the Robot Show on) and leave feedback. The G1 Remote app stays the operator's tool.

Protection - the QR code is public, so:
  * nothing reaches G1 unless the operator switched "Visitors can talk" on in Studio
  * the QR carries a code (?k=...); the operator can make a new one at any time -> old QR stops working
  * closed during a study session (the study has its own page), one question at a time, rate limits
  * feedback: stars + a short comment only, no names; stored in data/ (never committed)
"""
from __future__ import annotations

import json
import os
import re
import secrets
import threading
import time

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
SETTINGS_FILE = os.path.join(_DATA, "lab_visit.json")
FEEDBACK_FILE = os.path.join(_DATA, "lab_feedback.jsonl")
PUBLIC_URL_FILE = os.path.join(_DATA, "public_url.txt")     # written by setup_tailscale_funnel.sh
PUBLIC_URL_RE = re.compile(r"^https://[a-z0-9-]+(\.[a-z0-9-]+)*\.ts\.net$")
CODE_RE = re.compile(r"^[a-z0-9]{6}$")
ASK_GAP_S = 6.0
MAX_FEEDBACK_TEXT = 300

_lock = threading.Lock()
asking = threading.Lock()                       # one visitor question at a time
_last_ask: dict[str, float] = {}


def _new_code() -> str:
    alphabet = "abcdefghjkmnpqrstuvwxyz23456789"
    return "".join(secrets.choice(alphabet) for _ in range(6))


def load_settings() -> dict:
    try:
        with open(SETTINGS_FILE) as f:
            s = json.load(f)
    except (OSError, ValueError):
        s = {}
    out = {"open": bool(s.get("open", False)), "code": str(s.get("code") or ""),
           "gestures": bool(s.get("gestures", True)), "feedback": bool(s.get("feedback", True))}
    if not CODE_RE.match(out["code"]):
        out["code"] = _new_code()
        _write(out)
    return out


def _write(s: dict):
    os.makedirs(_DATA, exist_ok=True)
    tmp = SETTINGS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(s, f, indent=2)
    os.replace(tmp, SETTINGS_FILE)


def save_settings(change: dict) -> dict:
    with _lock:
        s = load_settings()
        for k in ("open", "gestures", "feedback"):
            if k in change and change[k] is not None:
                s[k] = bool(change[k])
        if change.get("new_code"):
            s["code"] = _new_code()
        _write(s)
        return s


def code_ok(k: str) -> bool:
    return bool(k) and secrets.compare_digest(str(k), load_settings()["code"])


def public_base() -> str:
    """The fixed https address (Tailscale Funnel) if set up, else ''."""
    try:
        with open(PUBLIC_URL_FILE) as f:
            url = f.read().strip().rstrip("/")
        return url if PUBLIC_URL_RE.match(url) else ""
    except OSError:
        return ""


def page_url() -> str:
    from app.services import study_service
    base = public_base() or study_service.online_base()
    return f"{base}/lab?k={load_settings()['code']}" if base else ""


def closed_reason() -> str:
    """'' = visitors may talk to G1 now."""
    if not load_settings()["open"]:
        return "closed"
    try:
        from app.services import study_service
        if study_service.runner is not None and study_service.runner.state.get("active"):
            return "study"
    except Exception:
        pass
    return ""


def may_ask(ip: str, now: float | None = None) -> str:
    """'' or the reason this phone has to wait."""
    now = time.time() if now is None else now
    if now - _last_ask.get(ip, 0.0) < ASK_GAP_S:
        return "wait"
    if len(_last_ask) > 2000:
        for k in [k for k, t in _last_ask.items() if now - t > 600]:
            _last_ask.pop(k, None)
    _last_ask[ip] = now
    return ""


def places(lang: str) -> list[dict]:
    """The lab's places for visitors: title, short text, safety note, photo flag (no coordinates)."""
    from app.services import destinations_service
    de = lang == "de"
    out = []
    for d in destinations_service.list_all():
        title = (d.get("title_de") if de else d.get("title_en")) or d.get("title_en") or d["name"].replace("_", " ")
        about = (d.get("about_de") if de else d.get("about_en")) or ""
        safety = (d.get("safety_de") if de else d.get("safety_en")) or ""
        out.append({"name": d["name"], "title": title, "about": about, "safety": safety,
                    "photo": bool(d.get("photo")), "v": d.get("photo") or ""})
    out.sort(key=lambda p: (not p["about"], not p["photo"], p["title"].lower()))
    return out


def add_feedback(stars: int, text: str, lang: str) -> dict:
    stars = int(stars)
    if not 1 <= stars <= 5:
        raise ValueError("stars must be 1-5")
    text = " ".join(str(text or "").split())[:MAX_FEEDBACK_TEXT]
    text = re.sub(r"\S+@\S+", "[email]", text)                    # no contact data stored
    text = re.sub(r"\+?\d[\d /-]{7,}\d", "[number]", text)
    rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "stars": stars, "text": text,
           "lang": "de" if lang == "de" else "en"}
    os.makedirs(_DATA, exist_ok=True)
    with _lock, open(FEEDBACK_FILE, "a") as f:
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    return rec


def feedback(n: int = 100) -> dict:
    try:
        with open(FEEDBACK_FILE) as f:
            rows = [json.loads(x) for x in f.readlines() if x.strip()]
    except (OSError, ValueError):
        rows = []
    avg = round(sum(r["stars"] for r in rows) / len(rows), 2) if rows else None
    return {"count": len(rows), "average": avg, "items": list(reversed(rows[-n:]))}
