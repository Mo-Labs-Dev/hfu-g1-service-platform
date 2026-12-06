"""Studio extras: visitor insights + knowledge editor, Show mode, live activity / replay, evaluation summary."""
from __future__ import annotations

from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from app.services import activity_service, evaluation_service, insights_service, show_service
from app.services.system_control import system_control

router = APIRouter(tags=["Studio extras"])


def _pin(pin: str) -> None:
    try:
        system_control.check_pin(pin)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


class PinBody(BaseModel):
    pin: str = ""


# ---------------------------------------------------------------- insights + knowledge
@router.get("/api/insights/questions")
async def insights_questions(days: int = 30):
    return await run_in_threadpool(insights_service.questions, max(1, min(days, 365)))


@router.get("/api/knowledge")
async def knowledge_list():
    return {"entries": insights_service.load_knowledge()}


class KnowledgeBody(BaseModel):
    pin: str = ""
    entries: list[dict]


@router.put("/api/knowledge")
async def knowledge_save(body: KnowledgeBody):
    _pin(body.pin)
    try:
        return {"entries": insights_service.save_knowledge(body.entries)}
    except ValueError as exc:
        raise HTTPException(400, str(exc))


class MatchBody(BaseModel):
    question: str = Field(min_length=1, max_length=500)


@router.post("/api/knowledge/match")
async def knowledge_match(body: MatchBody):
    return {"matches": insights_service.match(body.question)}


# ---------------------------------------------------------------- show mode
def _runner():
    if show_service.runner is None:
        raise HTTPException(503, "Show runner not started (backend starting up?)")
    return show_service.runner


@router.get("/api/shows")
async def shows_list():
    from app.services import destinations_service
    try:
        dests = [{"name": d["name"], "title": d.get("title_en") or d["name"], "title_de": d.get("title_de", ""),
                  "info_updated": d.get("info_updated", ""), "photo": d.get("photo", ""),
                  **{k: d.get(k, "") for k in destinations_service.INFO_FIELDS}}
                 for d in destinations_service.list_all()]
    except Exception:
        dests = []
    shows = show_service.load_shows()
    from app.services import dance_service
    dances = [{"name": d["name"], "title": f'{d["emoji"]} {d["title_en"]}'} for d in dance_service.all_dances()]
    return {"shows": shows, "dances": dances, "state": show_service.runner.snapshot() if show_service.runner else None,
            "destinations": dests, "gestures": list(show_service.GESTURES), "targets": list(show_service.TARGETS),
            "max_steps": show_service.MAX_STEPS, "max_repeat": show_service.MAX_REPEAT,
            "upcoming": show_service.next_runs(shows), "home": show_service._home_pose()}


class ShowBody(BaseModel):
    pin: str = ""
    show: dict


@router.put("/api/shows")
async def shows_save(body: ShowBody):
    _pin(body.pin)
    try:
        return show_service.save_show(body.show)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/api/shows/{show_id}/delete")
async def shows_delete(show_id: str, body: PinBody):
    _pin(body.pin)
    try:
        show_service.delete_show(show_id)
    except KeyError:
        raise HTTPException(404, "Unknown show")
    return {"deleted": show_id}


class StartBody(BaseModel):
    pin: str = ""
    mode: Literal["auto", "step"] = "step"
    lang: Literal["en", "de"] | None = None
    start_at: int = 0
    target: Literal["robot", "sim"] = "robot"


@router.post("/api/shows/{show_id}/start")
async def shows_start(show_id: str, body: StartBody):
    _pin(body.pin)
    try:
        show = show_service.get_show(show_id)
    except KeyError:
        raise HTTPException(404, "Unknown show")
    try:
        hw = show_service.SimHw() if body.target == "sim" else None
        return _runner().start(show, body.mode, body.lang, body.start_at, hw=hw, target=body.target)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(409, str(exc))


@router.get("/api/shows/sim")
async def shows_sim():
    """Simulated robot pose + last words, for the mission preview map."""
    from app.services import robots_service
    try:
        st = await run_in_threadpool(lambda: robots_service.get().adapter("sim").status())
    except Exception as exc:
        raise HTTPException(404, f"Simulated robot not available: {exc}")
    return st


@router.post("/api/shows/stop")
async def shows_stop():
    """No PIN on purpose: stopping must always be possible."""
    return await run_in_threadpool(_runner().stop)


@router.post("/api/shows/next")
async def shows_next(body: PinBody):
    _pin(body.pin)
    try:
        return _runner().next()
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@router.post("/api/shows/continue")
async def shows_continue():
    """Visitor app: Continue at a "Wait for operator" block (questions at a place). No PIN - it only
    works while the show waits there; G1's own safety checks run before every motion step."""
    try:
        return _runner().guest_next()
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@router.get("/api/shows/state")
async def shows_state():
    return _runner().snapshot()


@router.get("/api/shows/runs")
async def shows_runs(limit: int = 50):
    return {"runs": list(reversed(show_service.load_runs()))[:max(1, min(limit, 500))]}


# ---------------------------------------------------------------- live activity + replay
@router.get("/api/activity")
async def activity(limit: int = 80):
    return {"events": activity_service.recent(max(1, min(limit, 200))), **activity_service.tracker.snapshot()}


@router.get("/api/activity/paths")
async def activity_paths():
    return {"paths": await run_in_threadpool(activity_service.list_trajectories)}


@router.get("/api/activity/paths/{path_id}")
async def activity_path(path_id: str):
    try:
        return await run_in_threadpool(activity_service.get_trajectory, path_id)
    except (KeyError, OSError, ValueError):
        raise HTTPException(404, "Unknown recording")


# ---------------------------------------------------------------- evaluation summary
@router.get("/api/evaluation/summary")
async def evaluation_summary(days: int = 0):
    return await run_in_threadpool(evaluation_service.summary, max(0, min(days, 365)))


@router.get("/api/evaluation/export/{kind}.csv")
async def evaluation_export(kind: str):
    try:
        text = await run_in_threadpool(evaluation_service.export, kind)
    except KeyError:
        raise HTTPException(404, "kind must be conversations, points, shows or paths")
    return Response(content=text, media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="g1_{kind}.csv"'})


# ---------------------------------------------------------------- obstacle diagnosis (why did G1 stop?)
@router.get("/api/activity/obstacles")
async def obstacles(limit: int = 200):
    from app.services import obstacle_diag
    return await run_in_threadpool(obstacle_diag.summary, max(1, min(limit, 1000)))


@router.get("/api/activity/obstacles/photo/{name}")
async def obstacle_photo(name: str):
    from fastapi.responses import FileResponse
    from app.services import obstacle_diag
    try:
        return FileResponse(obstacle_diag.photo_path(name), media_type="image/jpeg")
    except KeyError:
        raise HTTPException(404, "No such photo")


@router.get("/api/activity/obstacles/{item}")
async def obstacle(item: int):
    from app.services import obstacle_diag
    try:
        return await run_in_threadpool(obstacle_diag.get, item)
    except KeyError:
        raise HTTPException(404, "Unknown stop")
