"""Studio -> Autonomy: G1 brain state + settings, health watchdog, stop / go home."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from app.services import brain_service, health_service
from app.services.system_control import system_control

router = APIRouter(prefix="/api/autonomy", tags=["Autonomy"])


def _pin(pin: str) -> None:
    try:
        system_control.check_pin(pin)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


def _autonomy_snapshot():
    from app.services import walkmode_service
    b, w = brain_service.get(), health_service.get()
    return {"brain": b.snapshot() if b else None, "health": w.snapshot() if w else None,
            "walkmode": walkmode_service.get().snapshot(),
            "settings": brain_service.load_settings(), "service_control": system_control.status()}


@router.get("")
async def autonomy():
    # in a worker thread: a slow lock can never freeze the whole backend again
    return await run_in_threadpool(_autonomy_snapshot)


class SettingsBody(BaseModel):
    pin: str = ""
    enabled: bool | None = None
    auto_restart: bool | None = None
    go_home_on_critical_battery: bool | None = None
    return_home_after_min: int | None = None
    stop_on_position_lost: bool | None = None
    voice_commands: bool | None = None
    walk_engine: Literal["classic", "nav2"] | None = None
    auto_walking_mode: bool | None = None


@router.put("/settings")
async def put_settings(body: SettingsBody):
    _pin(body.pin)
    try:
        s = brain_service.save_settings(body.model_dump(exclude={"pin"}))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    from app.services import activity_service
    activity_service.add_event("brain", "Autonomy settings changed",
                               "autonomy ON" if s["enabled"] else "autonomy OFF")
    return s


@router.post("/stop")
async def stop_all():
    """Stops walking, arm and show at once. No PIN on purpose."""
    b = brain_service.get()
    if b is None:
        raise HTTPException(503, "brain not running")
    await run_in_threadpool(b.hw.stop_all)
    try:                                             # every other connected robot too (Robots module)
        from app.services import robots_service
        await run_in_threadpool(robots_service.get().stop_all)
    except Exception:
        pass
    b._act("Stopped from Studio")
    return b.snapshot()


class HomeBody(BaseModel):
    pin: str = ""
    lang: Literal["en", "de"] = "en"


@router.post("/home")
async def go_home(body: HomeBody):
    _pin(body.pin)
    b = brain_service.get()
    if b is None:
        raise HTTPException(503, "brain not running")
    ok, why = await run_in_threadpool(b.may_move, "home")
    if not ok:
        raise HTTPException(409, f"Can't walk: {why}")
    ok, why = await run_in_threadpool(b.hw.go_home, body.lang)
    if not ok:
        raise HTTPException(409, why)
    b._act("Going home (Studio)")
    return b.snapshot()


class TryBody(BaseModel):
    text: str


@router.post("/command-test")
async def command_test(body: TryBody):
    """Which brain command would this sentence trigger? (no action)"""
    return {"command": brain_service.classify(body.text)}


@router.get("/may-move")
async def may_move(kind: Literal["any", "walk", "home"] = "walk"):
    b = brain_service.get()
    if b is None:
        return {"ok": False, "why": "brain not running"}
    ok, why = await run_in_threadpool(b.may_move, kind)
    return {"ok": ok, "why": why}


class DryBody(BaseModel):
    pin: str = ""
    on: bool = True


@router.post("/nav2/dry-run")
async def nav2_dry_run(body: DryBody):
    _pin(body.pin)
    from app.services import robot_hub
    code, data = await run_in_threadpool(robot_hub.post_json, f"{robot_hub.NAV2}/api/nav2/dry_run", {"on": body.on}, 3)
    if code >= 400:
        raise HTTPException(code, (data or {}).get("detail", "Nav2 bridge refused"))
    return data


@router.post("/walkmode/retry")
async def walkmode_retry():
    """After a failed automatic start: try again (G1 was put back on HOME). Starts no motion."""
    from app.services import walkmode_service
    walkmode_service.get().retry()
    return walkmode_service.get().snapshot()
