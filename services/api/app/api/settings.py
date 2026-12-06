"""Administration -> Settings. Read by everyone: the Studio language. Change: admins only
(everything under /api/system/ is admin-only in the login middleware)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.services import settings_service as ss

public = APIRouter(prefix="/api/settings", tags=["Settings"])
admin = APIRouter(prefix="/api/system/settings", tags=["Settings"])


@public.get("/public")
async def public_settings():
    s = ss.load()
    return {"studio_lang": s["studio_lang"]}


def _mic() -> dict:
    from app.services import voice_listener
    lis = voice_listener.get()
    if lis is None:
        return {"running": False, "enabled": False, "status": "listener switched off (G1_VOICE_LISTENER=0)"}
    return {"running": True, "enabled": bool(lis.state.get("enabled")), "status": lis.state.get("mic", "")}


@admin.get("")
async def get_all():
    s = ss.load()
    vol = await run_in_threadpool(ss.get_volume)
    return {"settings": s, "speaker": vol, "mic": _mic(), "camera_eye": ss.get_camera_eye()}


class CameraBody(BaseModel):
    source: str


@admin.put("/camera-eye")
async def camera_eye(body: CameraBody):
    try:
        return await run_in_threadpool(ss.set_camera_eye, body.source)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@admin.post("/camera-eye/check")
async def camera_eye_check(body: CameraBody):
    try:
        return await run_in_threadpool(ss.check_camera_eye, body.source)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(502, str(exc))


@admin.put("")
async def put(body: dict):
    try:
        s = await run_in_threadpool(ss.save, body)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"settings": s, "mic": _mic()}


class VolumeBody(BaseModel):
    volume: int


@admin.put("/volume")
async def volume(body: VolumeBody):
    try:
        return await run_in_threadpool(ss.set_volume, body.volume)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(502, f"Could not set the G1 volume: {exc}")


class TestBody(BaseModel):
    lang: str = "en"


@admin.post("/test-voice")
async def test_voice(body: TestBody):
    from app.services import content_service
    lang = body.lang if body.lang in ("en", "de") else "en"
    try:
        await run_in_threadpool(content_service.say_on_g1, ss.test_sentence(lang), lang)
    except Exception as exc:
        raise HTTPException(502, f"G1 could not speak: {exc}")
    return {"ok": True}


@public.get("/space")
async def space_status():
    """Personal space for the visitor app (full page while someone is too close)."""
    from app.services import space_service
    return space_service.get().snapshot()
