"""Permanent visitor page ("Talk to G1") - public part (through the audience gateway) + operator part."""
from __future__ import annotations

import os
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field

from app.services import lab_visit_service as lv
from app.services.system_control import system_control

router = APIRouter(prefix="/api/lab/visit", tags=["Visitor page"])
page_router = APIRouter(tags=["Visitor page"])
CLOSED_TEXT = {"closed": "G1 is not taking questions right now.", "study": "G1 is guiding a study tour right now."}


def _pin(pin: str):
    try:
        system_control.check_pin(pin)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


def _ip(request: Request) -> str:
    ip = request.client.host if request.client else "?"
    if ip in ("127.0.0.1", "::1") and request.headers.get("X-Visitor-IP"):
        ip = request.headers["X-Visitor-IP"][:64]
    return ip


def _check(k: str, talk: bool = True):
    if not lv.code_ok(k):
        raise HTTPException(403, "This QR code is no longer valid - please scan the one in the lab.")
    if talk:
        why = lv.closed_reason()
        if why:
            raise HTTPException(409, CLOSED_TEXT.get(why, why))


@page_router.get("/lab", response_class=HTMLResponse)
async def lab_page():
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "lab.html")
    with open(path, encoding="utf-8") as f:
        return HTMLResponse(f.read(), headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- public (visitors' phones)
@router.get("/state")
async def state(k: str = "", lang: str = "en"):
    lang = "de" if lang == "de" else "en"
    valid = lv.code_ok(k)
    s = lv.load_settings()
    out = {"valid": valid, "open": valid and not lv.closed_reason(), "reason": lv.closed_reason() if valid else "code",
           "busy": lv.asking.locked(), "feedback": s["feedback"], "gestures": [], "show": False}
    if not valid:
        return out
    out["places"] = await run_in_threadpool(lv.places, lang)
    if s["gestures"] and out["open"]:
        try:
            from app.services import robot_hub
            d = await run_in_threadpool(lambda: robot_hub.get_json(f"{robot_hub.TELEOP}/api/teleop/demo", timeout=1.5))
            d = d or {}
            out["show"] = bool(d.get("demo_enabled")) and bool(d.get("available"))
            out["gestures"] = [g["key"] for g in d.get("gestures") or []] if d.get("demo_enabled") else []
        except Exception:
            pass
    return out


class AskBody(BaseModel):
    k: str = ""
    text: str = Field(default="", max_length=300)
    lang: str = "en"
    sid: str = ""


async def _ask(text: str, lang: str, sid: str) -> dict:
    from app.services.interaction_service import interaction_service
    text = " ".join(str(text or "").split())
    if len(text) < 3:
        raise HTTPException(400, "Please ask a whole question.")
    if not lv.asking.acquire(blocking=False):
        raise HTTPException(409, "G1 is answering another visitor - one moment please.")
    try:
        try:
            uuid.UUID(sid)
        except ValueError:
            sid = None
        res = await interaction_service.ask(question=text, speak=True, session_id=sid,
                                            language="de" if lang == "de" else "en", source="visitor")
        res = res if isinstance(res, dict) else res.__dict__
        return {"question": text, "answer": res.get("answer", ""), "sid": res.get("session_id")}
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, f"G1 could not answer: {str(exc)[:120]}")
    finally:
        lv.asking.release()


@router.post("/ask")
async def ask(body: AskBody, request: Request):
    _check(body.k)
    if lv.may_ask(_ip(request)):
        raise HTTPException(429, "One moment please - G1 is still answering.")
    return await _ask(body.text, body.lang, body.sid)


@router.post("/voice")
async def voice(request: Request, k: str = "", lang: str = "en", sid: str = ""):
    """A spoken question from a visitor's phone -> text on the Thor (Whisper) -> G1 answers aloud."""
    from app.api.study import VOICE_MAX_BYTES, VOICE_TYPES, _decode_audio, _phone_transcribe
    _check(k)
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype not in VOICE_TYPES:
        raise HTTPException(415, "unsupported recording format")
    data = await request.body()
    if not data or len(data) > VOICE_MAX_BYTES:
        raise HTTPException(413, "recording empty or too long")
    if lv.may_ask(_ip(request)):
        raise HTTPException(429, "One moment please - G1 is still answering.")
    lang = "de" if lang == "de" else "en"
    try:
        audio = await run_in_threadpool(_decode_audio, data)
    except FileNotFoundError:
        raise HTTPException(503, "ffmpeg is not installed on the Thor")
    except Exception as exc:
        raise HTTPException(400, f"could not read the recording: {str(exc)[:100]}")
    if len(audio) < 16000 * 0.6:
        raise HTTPException(422, "too short - please speak a little longer")
    try:
        text = await run_in_threadpool(_phone_transcribe, audio, lang)
    except Exception as exc:
        raise HTTPException(503, f"speech recognition not available: {str(exc)[:100]}")
    if len(text.split()) < 2:
        raise HTTPException(422, "Sorry, I did not understand that - please try again or type it.")
    return await _ask(text, lang, sid)


class GestureBody(BaseModel):
    k: str = ""
    gesture: str = ""


@router.post("/gesture")
async def gesture(body: GestureBody, request: Request):
    """Only the Robot Show's visitor gestures, only when the operator has the show on (teleop checks it)."""
    _check(body.k)
    if not lv.load_settings()["gestures"]:
        raise HTTPException(409, "Gestures are switched off.")
    if lv.may_ask(_ip(request)):
        raise HTTPException(429, "One moment please.")
    from app.services import robot_hub
    code, data = await run_in_threadpool(
        lambda: robot_hub.post_json(f"{robot_hub.TELEOP}/api/teleop/demo/gesture", {"gesture": body.gesture}, timeout=4))
    if code >= 400:
        raise HTTPException(409, (data or {}).get("detail", "not possible right now") if isinstance(data, dict)
                            else "not possible right now")
    return {"ok": True}


class FeedbackBody(BaseModel):
    k: str = ""
    stars: int = 0
    text: str = Field(default="", max_length=600)
    lang: str = "en"


@router.post("/feedback")
async def feedback(body: FeedbackBody, request: Request):
    _check(body.k, talk=False)
    if not lv.load_settings()["feedback"]:
        raise HTTPException(409, "Feedback is switched off.")
    if lv.may_ask("fb-" + _ip(request)):
        raise HTTPException(429, "Thank you - one moment please.")
    try:
        lv.add_feedback(body.stars, body.text, body.lang)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True}


@router.get("/where")
async def where(k: str = "", lang: str = "en"):
    """'Where are we?' - floor plan positions (0..1), places and the nearest place."""
    _check(k, talk=False)
    from app.services import where_service
    return await run_in_threadpool(where_service.where, "de" if lang == "de" else "en")


@router.get("/map.png")
async def floor_map(k: str = ""):
    _check(k, talk=False)
    from app.services import where_service
    try:
        png = await run_in_threadpool(where_service.floor_png)
    except Exception:
        raise HTTPException(503, "map not available")
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=600"})


@router.get("/photo/{name}.jpg")
async def photo(name: str, k: str = ""):
    _check(k, talk=False)
    from app.services import destinations_service
    if not name.replace("_", "").isalnum():
        raise HTTPException(404, "no photo")
    path = destinations_service.photo_path(name)
    if not os.path.isfile(path):
        raise HTTPException(404, "no photo")
    with open(path, "rb") as f:
        return Response(f.read(), media_type="image/jpeg", headers={"Cache-Control": "max-age=3600"})


# ---------------------------------------------------------------- operator (Studio)
class SettingsBody(BaseModel):
    pin: str = ""
    open: bool | None = None
    gestures: bool | None = None
    feedback: bool | None = None
    new_code: bool = False


@router.get("/admin")
async def admin():
    s = lv.load_settings()
    return {"open": s["open"], "gestures": s["gestures"], "feedback": s["feedback"], "url": lv.page_url(),
            "permanent": bool(lv.public_base()), "reason": lv.closed_reason(), "fb": lv.feedback(30)}


@router.post("/admin")
async def admin_set(body: SettingsBody):
    _pin(body.pin)
    lv.save_settings(body.model_dump(exclude={"pin"}))
    return await admin()


@router.get("/qr.png")
async def qr():
    from app.services import study_service
    url = lv.page_url()
    if not url:
        raise HTTPException(409, "no public link yet - run setup_tailscale_funnel.sh (or the online link)")
    png = await run_in_threadpool(study_service.qr_png, url, 12)
    if not png:
        raise HTTPException(503, "QR not available")
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})
