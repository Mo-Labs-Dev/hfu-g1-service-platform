"""Dance: G1 dances to music with its arm moves (Interaction -> Dance, app -> Entertainment).
Start / stop need no PIN (like the visitor Robot Show - the operator must have switched the
Robot Show on). Own dances and own music: robot PIN."""
from __future__ import annotations

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.services import dance_service as ds
from app.services.system_control import system_control

router = APIRouter(prefix="/api/dance", tags=["Dance"])


def _pin(pin: str) -> None:
    try:
        system_control.check_pin(pin)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


@router.get("")
async def status():
    d = ds.get()
    ready = await run_in_threadpool(d.check) if not d.running() else ""
    return {"dances": ds.all_dances(), "moves": [{"key": k, "label": ds.MOVE_TEXT[k]} for k in ds.MOVES],
            "music": await run_in_threadpool(ds.music_list), "state": d.snapshot(),
            "ready": ready == "", "why_not": ready}


class StartBody(BaseModel):
    name: str


@router.post("/start")
async def start(body: StartBody):
    try:
        return await run_in_threadpool(ds.get().start, body.name)
    except KeyError:
        raise HTTPException(404, f"no dance '{body.name}'")
    except PermissionError as exc:
        raise HTTPException(409, str(exc))
    except RuntimeError as exc:
        raise HTTPException(502, str(exc))


@router.post("/stop")
async def stop():
    """Always allowed, no PIN."""
    return await run_in_threadpool(ds.get().stop, "stopped by STOP")


class CustomBody(BaseModel):
    pin: str = ""
    dances: list[dict]


@router.put("/custom")
async def custom(body: CustomBody):
    _pin(body.pin)
    try:
        return {"dances": await run_in_threadpool(ds.save_custom, body.dances)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/music")
async def upload_music(pin: str = Form(""), name: str = Form(""), file: UploadFile = File(...)):
    _pin(pin)
    data = await file.read()
    try:
        saved = await run_in_threadpool(ds.add_music, name, data, file.filename or "")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"music": saved, "all": await run_in_threadpool(ds.music_list)}


class ShowBody(BaseModel):
    pin: str = ""
    enabled: bool = True


@router.post("/robot-show")
async def robot_show(body: ShowBody):
    """Switch the visitor Robot Show on/off (robot PIN, like the G1 Remote operator screen)."""
    _pin(body.pin)
    try:
        on = await run_in_threadpool(ds.set_robot_show, body.pin, body.enabled)
    except PermissionError as exc:
        raise HTTPException(409, f"G1 control is busy: {exc}")
    except Exception as exc:
        raise HTTPException(502, str(exc))
    return {"robot_show": on}
