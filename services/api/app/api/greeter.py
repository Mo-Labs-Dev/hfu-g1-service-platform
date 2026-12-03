"""Greeter (Interaction -> Greeter): G1 greets visitors it sees with the extra webcam."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

from app.services import greeter_service as gs
from app.services.system_control import system_control

router = APIRouter(prefix="/api/greeter", tags=["Greeter"])


@router.get("")
async def status():
    return {"settings": gs.load_settings(), "state": gs.get().snapshot(), "recent": gs.recent(15)}


class SettingsBody(BaseModel):
    pin: str = ""
    settings: dict


@router.put("/settings")
async def settings(body: SettingsBody):
    try:
        system_control.check_pin(body.pin)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    try:
        return await run_in_threadpool(gs.save_settings, body.settings)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


class ModeBody(BaseModel):
    mode: str


@router.post("/off")
async def off():
    """Switching the Greeter OFF never needs the PIN (like STOP)."""
    return await run_in_threadpool(gs.save_settings, {"mode": "off"})


@router.get("/frame.jpg")
async def frame():
    f = gs.get().frame
    if not f:
        raise HTTPException(404, "no picture yet")
    return Response(f, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/live.jpg")
async def live():
    """Live webcam picture (G1 Remote app: camera view while G1 walks). Read only."""
    try:
        jpeg = await run_in_threadpool(gs.live_frame)
    except Exception as exc:
        raise HTTPException(503, f"webcam not reachable: {str(exc)[:80]}")
    return Response(jpeg, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/photo/{name}")
async def photo(name: str):
    try:
        return FileResponse(gs.photo_path(name), media_type="image/jpeg")
    except KeyError:
        raise HTTPException(404, "No such photo")
