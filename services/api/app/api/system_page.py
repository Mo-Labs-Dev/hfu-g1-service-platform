"""Studio -> System: update center (install .tar.gz updates with backup + undo), logs, backend restart."""
from __future__ import annotations

import subprocess
import threading
import time

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.services import update_service as us
from app.services.system_control import system_control

router = APIRouter(prefix="/api/system", tags=["System"])


def _pin(pin: str | None) -> None:
    try:
        system_control.check_pin(pin or "")
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


async def _body(request: Request) -> bytes:
    data = await request.body()
    if not data:
        raise HTTPException(400, "empty file")
    if len(data) > us.MAX_BYTES:
        raise HTTPException(413, "file too big (max 80 MB)")
    return data


@router.post("/update/check")
async def update_check(request: Request):
    data = await _body(request)
    try:
        return await run_in_threadpool(us.check, data)
    except us.UpdateError as exc:
        raise HTTPException(400, str(exc))


@router.post("/update/install")
async def update_install(request: Request, name: str = "update.tar.gz", x_g1_pin: str | None = Header(default=None)):
    _pin(x_g1_pin)
    data = await _body(request)
    try:
        return await run_in_threadpool(us.install, data, name)
    except us.UpdateError as exc:
        raise HTTPException(400, str(exc))


@router.get("/update/history")
async def update_history():
    return {"updates": us.history()}


class PinBody(BaseModel):
    pin: str = ""


@router.post("/update/undo/{uid}")
async def update_undo(uid: str, body: PinBody):
    _pin(body.pin)
    try:
        return await run_in_threadpool(us.undo, uid)
    except us.UpdateError as exc:
        raise HTTPException(409, str(exc))


@router.post("/restart-backend")
async def restart_backend(body: PinBody):
    """Restarts this backend (systemd user service) 2 s after answering."""
    _pin(body.pin)

    def later():
        time.sleep(2)
        subprocess.Popen(["systemctl", "--user", "restart", "g1-studio-backend"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    threading.Thread(target=later, daemon=True).start()
    return {"restarting": True}


@router.get("/logs")
async def logs_list():
    return {"logs": [{"name": k, "label": v[2]} for k, v in us.LOGS.items()]}


@router.get("/logs/{name}")
async def log_read(name: str, lines: int = 150):
    try:
        return {"name": name, "text": await run_in_threadpool(us.read_log, name, lines)}
    except us.UpdateError as exc:
        raise HTTPException(404, str(exc))
