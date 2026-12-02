"""Studio -> Robots: robot profiles, connection test, active robot, common Robot API."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.services import robots_service as rs
from app.services.system_control import system_control

router = APIRouter(prefix="/api/robots", tags=["Robots"])


def _pin(pin: str) -> None:
    try:
        system_control.check_pin(pin)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


def _adapter(rid: str):
    try:
        return rs.get().adapter(rid)
    except KeyError:
        raise HTTPException(404, "Unknown robot")


def _event(text: str, detail: str = "", level: str = "info") -> None:
    try:
        from app.services import activity_service
        activity_service.add_event("robot", text, detail, level)
    except Exception:
        pass


@router.get("")
async def robots():
    reg = rs.get()
    return {"robots": await run_in_threadpool(reg.list), "active": reg.active_id(), "types": rs.TYPES,
            "capability_names": rs.CAP_TEXT}


@router.get("/active")
async def active():
    reg = rs.get()
    a = reg.active()
    st = await run_in_threadpool(a.status)
    prof = next(r for r in reg.data["robots"] if r["id"] == reg.active_id())
    return {**prof, "type_label": a.label, "capabilities": a.capabilities(), "status": st}


class AddBody(BaseModel):
    pin: str = ""
    name: str = Field(min_length=1, max_length=60)
    type: Literal["g1", "sim", "a1"]
    host: str = ""
    notes: str = ""


@router.post("")
async def add(body: AddBody):
    _pin(body.pin)
    try:
        r = rs.get().add(body.name, body.type, body.host.strip(), body.notes)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    _event(f"Robot added: {r['name']}", r["type"])
    return r


class EditBody(BaseModel):
    pin: str = ""
    name: str | None = None
    host: str | None = None
    notes: str | None = None


@router.put("/{rid}")
async def edit(rid: str, body: EditBody):
    _pin(body.pin)
    try:
        return rs.get().update(rid, body.model_dump(exclude={"pin"}))
    except KeyError:
        raise HTTPException(404, "Unknown robot")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


class PinBody(BaseModel):
    pin: str = ""


@router.post("/{rid}/delete")
async def delete(rid: str, body: PinBody):
    _pin(body.pin)
    try:
        rs.get().remove(rid)
    except KeyError:
        raise HTTPException(404, "Unknown robot")
    except ValueError as exc:
        raise HTTPException(409, str(exc))
    return {"deleted": rid}


@router.post("/{rid}/test")
async def test(rid: str):
    a = _adapter(rid)
    steps = await run_in_threadpool(a.test)
    return {"robot": rid, "steps": steps, "ok": all(s["ok"] or s.get("optional") for s in steps)}


@router.post("/{rid}/activate")
async def activate(rid: str, body: PinBody):
    _pin(body.pin)
    try:
        await run_in_threadpool(rs.get().activate, rid)
    except KeyError:
        raise HTTPException(404, "Unknown robot")
    _event(f"Active robot: {rid}")
    return {"active": rid}


@router.post("/stop-all")
async def stop_all():
    """No PIN on purpose: stopping must always be possible."""
    done = await run_in_threadpool(rs.get().stop_all)
    _event("STOP ALL robots", ", ".join(done), "warn")
    return {"stopped": done}


@router.post("/{rid}/stop")
async def stop(rid: str):
    await run_in_threadpool(_adapter(rid).stop)
    return {"stopped": rid}


def _only_active(rid: str):
    if rid != rs.get().active_id():
        raise HTTPException(409, "Only the ACTIVE robot can be moved - activate it first")
    return _adapter(rid)


async def _call(fn, *args):
    try:
        return await run_in_threadpool(fn, *args)
    except rs.NotSupported as exc:
        raise HTTPException(409, str(exc))


class MoveBody(BaseModel):
    pin: str = ""
    vx: float = Field(0.0, ge=-1.0, le=1.0)
    vy: float = Field(0.0, ge=-1.0, le=1.0)
    wz: float = Field(0.0, ge=-2.0, le=2.0)


@router.post("/{rid}/move")
async def move(rid: str, body: MoveBody):
    _pin(body.pin)
    a = _only_active(rid)
    await _call(a.move, body.vx, body.vy, body.wz)
    return {"ok": True}


class PostureBody(BaseModel):
    pin: str = ""
    name: Literal["stand", "sit", "lie"]


@router.post("/{rid}/posture")
async def posture(rid: str, body: PostureBody):
    _pin(body.pin)
    a = _only_active(rid)
    await _call(a.posture, body.name)
    return {"ok": True}


class SpeakBody(BaseModel):
    pin: str = ""
    text: str = Field(min_length=1, max_length=400)
    lang: Literal["en", "de"] = "en"


@router.post("/{rid}/speak")
async def speak(rid: str, body: SpeakBody):
    _pin(body.pin)
    await _call(_adapter(rid).speak, body.text, body.lang)
    return {"ok": True}


class GotoBody(BaseModel):
    pin: str = ""
    x: float
    y: float
    yaw: float | None = None
    name: str = "point"


@router.post("/{rid}/goto")
async def goto(rid: str, body: GotoBody):
    _pin(body.pin)
    a = _only_active(rid)
    await _call(a.goto, body.x, body.y, body.yaw, body.name)
    return {"ok": True}
