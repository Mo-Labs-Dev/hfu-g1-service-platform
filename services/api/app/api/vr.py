"""VR teleop API - Robo Studio -> Robots -> VR Teleop."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import Response
from pydantic import BaseModel

from app.services import vr_service as vs
from app.services.system_control import system_control

router = APIRouter(prefix="/api/vr", tags=["VR Teleop"])


class PinBody(BaseModel):
    pin: str = ""


@router.get("/status")
async def status():
    return await run_in_threadpool(vs.status)


@router.post("/start_dry")
async def start_dry(body: PinBody):
    try:
        system_control.check_pin(body.pin)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    try:
        return await run_in_threadpool(vs.start_dry)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@router.post("/stop")
async def stop():
    """No PIN on purpose: stopping must always be possible."""
    return await run_in_threadpool(vs.stop)


@router.get("/sessions")
async def sessions():
    return {"sessions": vs.sessions()}


@router.get("/sessions.csv")
async def sessions_csv():
    return Response(vs.sessions_csv(), media_type="text/csv",
                    headers={"Content-Disposition": 'attachment; filename="vr_teleop_sessions.csv"'})
