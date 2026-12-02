"""Robo Studio login: /api/auth/* (status, first admin setup, login/logout, me, users for admins)."""
from __future__ import annotations

import os
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from app.services import users_service as us
from app.services.system_control import system_control

router = APIRouter(prefix="/api/auth", tags=["Login"])

AUTH_OFF = os.getenv("ROBO_AUTH_OFF", "") == "1"      # emergency switch: no role checks at all


def token_of(request: Request) -> str | None:
    h = request.headers.get("authorization", "")
    return h[7:].strip() if h.lower().startswith("bearer ") else None


def current(request: Request) -> dict | None:
    return getattr(request.state, "user", None)


def need(request: Request, role: str | None = None) -> dict:
    u = current(request)
    if not u:
        raise HTTPException(401, "Please log in")
    if role and u["role"] != role:
        raise HTTPException(403, "Admins only")
    return u


async def middleware(request: Request, call_next):
    """Attach the logged-in user (if any) and apply the role rules (users_service.allowed)."""
    user = None
    tok = token_of(request)
    if tok:
        user = await run_in_threadpool(us.get().user_for, tok)
        if user is None and not request.url.path.startswith("/api/auth/"):
            return JSONResponse({"detail": "Session expired - please log in again"}, status_code=401)
    request.state.user = user
    path = request.url.path
    if not AUTH_OFF and path.startswith("/api/"):
        ok, why = us.allowed(user["role"] if user else None, request.method, path)
        if not ok:
            return JSONResponse({"detail": why}, status_code=403 if user else 401)
    return await call_next(request)


@router.get("/status")
async def status(request: Request):
    return {"setup_needed": us.get().setup_needed, "user": current(request), "roles": list(us.ROLES),
            "auth_off": AUTH_OFF}


class SetupBody(BaseModel):
    pin: str = ""
    email: str
    name: str = ""
    password: str


@router.post("/setup")
async def setup(body: SetupBody):
    try:
        system_control.check_pin(body.pin)          # only people who know the robot PIN can claim admin
    except PermissionError as exc:
        raise HTTPException(403, str(exc))
    try:
        await run_in_threadpool(us.get().setup, body.email, body.name, body.password)
        token, user = await run_in_threadpool(us.get().login, body.email, body.password)
    except (ValueError, us.AuthError) as exc:
        raise HTTPException(400, str(exc))
    return {"token": token, "user": user}


class LoginBody(BaseModel):
    email: str = Field(max_length=260)
    password: str = Field(max_length=200)


@router.post("/login")
async def login(body: LoginBody):
    try:
        token, user = await run_in_threadpool(us.get().login, body.email, body.password)
    except us.AuthError as exc:
        raise HTTPException(401, str(exc))
    _event(f"Login: {user['name']}", user["role"])
    return {"token": token, "user": user, "hours": us.SESSION_HOURS}


@router.post("/logout")
async def logout(request: Request):
    tok = token_of(request)
    if tok:
        await run_in_threadpool(us.get().logout, tok)
    return {"ok": True}


@router.get("/me")
async def me(request: Request):
    return need(request)


class PasswordBody(BaseModel):
    old: str
    new: str


@router.post("/password")
async def password(request: Request, body: PasswordBody):
    u = need(request)
    try:
        await run_in_threadpool(us.get().change_password, u["id"], body.old, body.new)
    except (ValueError, us.AuthError) as exc:
        raise HTTPException(400, str(exc))
    return {"ok": True}


# ---------------------------------------------------------------- users (admin)
@router.get("/users")
async def users(request: Request):
    need(request, "admin")
    return {"users": us.get().list(), "roles": list(us.ROLES)}


class NewUser(BaseModel):
    email: str
    name: str = ""
    password: str
    role: Literal["admin", "operator", "viewer"] = "operator"


@router.post("/users")
async def add_user(request: Request, body: NewUser):
    admin = need(request, "admin")
    try:
        u = await run_in_threadpool(us.get().create, body.email, body.name, body.password, body.role)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    _event(f"User added: {u['email']} ({u['role']})", f"by {admin['email']}")
    return u


class EditUser(BaseModel):
    name: str | None = None
    role: Literal["admin", "operator", "viewer"] | None = None
    active: bool | None = None
    password: str | None = None


@router.put("/users/{uid}")
async def edit_user(uid: str, request: Request, body: EditUser):
    admin = need(request, "admin")
    try:
        return await run_in_threadpool(us.get().update, uid, body.model_dump(exclude_none=True), admin)
    except KeyError:
        raise HTTPException(404, "Unknown user")
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/users/{uid}/delete")
async def delete_user(uid: str, request: Request):
    admin = need(request, "admin")
    try:
        await run_in_threadpool(us.get().delete, uid, admin)
    except KeyError:
        raise HTTPException(404, "Unknown user")
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    return {"deleted": uid}


def _event(text: str, detail: str = "") -> None:
    try:
        from app.services import activity_service
        activity_service.add_event("system", text, detail)
    except Exception:
        pass
