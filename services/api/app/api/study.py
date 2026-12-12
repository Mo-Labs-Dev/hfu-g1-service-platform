"""Study module API - Robo Studio -> Study page."""
from __future__ import annotations

import os
import time

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel

from app.services import study_service as ss
from app.services.system_control import system_control

router = APIRouter(prefix="/api/study", tags=["Study"])
page_router = APIRouter(tags=["Study"])          # /visit - the audience page for visitors' phones


def _pin(pin: str):
    try:
        system_control.check_pin(pin)
    except PermissionError as exc:
        raise HTTPException(403, str(exc))


class ConfigBody(BaseModel):
    pin: str = ""
    config: dict


class StartBody(BaseModel):
    pin: str = ""
    participant: str
    order: str
    lang: str = "de"


class ActionBody(BaseModel):
    pin: str = ""
    action: str


class NoteBody(BaseModel):
    text: str


@router.get("/config")
async def get_config():
    return {"config": ss.load_config(), "levels": ss.LEVEL_NAMES, "stations": list(ss.STATIONS)}


@router.put("/config")
async def put_config(body: ConfigBody):
    _pin(body.pin)
    if ss.get_runner().state["active"]:
        raise HTTPException(409, "A session is running - change the settings after it.")
    try:
        return {"config": ss.save_config(body.config)}
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(400, str(exc))


@router.get("/state")
async def state():
    return ss.get_runner().snapshot()


@router.post("/start")
async def start(body: StartBody):
    _pin(body.pin)
    try:
        return await run_in_threadpool(ss.get_runner().start, body.participant, body.order, body.lang)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@router.post("/action")
async def action(body: ActionBody):
    _pin(body.pin)
    try:
        return await run_in_threadpool(ss.get_runner().action, body.action)
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


class GotoBody(BaseModel):
    pin: str = ""
    index: int


class AskBody(BaseModel):
    text: str


@router.post("/goto")
async def goto(body: GotoBody):
    _pin(body.pin)
    try:
        return await run_in_threadpool(ss.get_runner().goto, body.index)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


async def _visitor_ask(text: str, source: str):
    import asyncio
    from app.services import interaction_service as isvc
    loop = asyncio.get_running_loop()

    def ask_g1(question: str, lang: str) -> str:
        fut = asyncio.run_coroutine_threadsafe(
            isvc.interaction_service.ask(question=question, speak=True, language=lang, source=source), loop)
        res = fut.result(timeout=60)
        res = res if isinstance(res, dict) else res.__dict__
        return str(res.get("answer", ""))
    try:
        return await run_in_threadpool(ss.get_runner().tablet_question, text, ask_g1, source)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@router.post("/ask")
async def ask(body: AskBody):
    """Visitor question from the tablet (no PIN): only while the question window is open. G1 answers aloud."""
    return await _visitor_ask(body.text, "tablet")


# ---------------------------------------------------------------- audience page (visitors' own phones)
class VisitBody(BaseModel):
    s: str = ""
    text: str = ""


_last_phone_ask: dict[str, float] = {}


def _check_session(s: str):
    r = ss.get_runner()
    if not r.state["active"] or not s or s != r.state["session"]:
        raise HTTPException(409, "This tour is over. Please scan the new QR code.")


@router.get("/visit/state")
async def visit_state(s: str = ""):
    v = ss.get_runner().visitor_view()
    v["mine"] = bool(s) and s == v["session"]
    v.pop("session", None)                       # never hand the session code to a phone that did not scan it
    return v


@router.post("/visit/ask")
async def visit_ask(body: VisitBody, request: Request):
    _check_session(body.s)
    ip = request.client.host if request.client else "?"
    if ip in ("127.0.0.1", "::1") and request.headers.get("X-Visitor-IP"):
        ip = request.headers["X-Visitor-IP"][:64]          # behind the audience gateway: the phone's address
    if time.time() - _last_phone_ask.get(ip, 0) < 4:
        raise HTTPException(429, "One moment please - G1 is still answering.")
    _last_phone_ask[ip] = time.time()
    await _visitor_ask(body.text, "phone")
    return {"ok": True}


VOICE_MAX_BYTES = 2_000_000
VOICE_TYPES = ("audio/webm", "audio/mp4", "audio/ogg", "audio/aac", "audio/mpeg", "audio/wav", "audio/x-m4a")
_stt_lock = __import__("threading").Lock()
_stt_fallback: dict = {}


def _decode_audio(data: bytes):
    """Any phone recording (webm/opus, mp4/aac ...) -> 16 kHz mono float32 via ffmpeg."""
    import subprocess
    import tempfile

    import numpy as np
    with tempfile.NamedTemporaryFile(prefix="g1_visit_", suffix=".audio") as f:    # a file: mp4 needs seeking
        f.write(data)
        f.flush()
        p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", f.name, "-t", "20", "-ac", "1",
                            "-ar", "16000", "-f", "f32le", "pipe:1"], stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, timeout=20)
    if p.returncode != 0 or not p.stdout:
        raise ValueError("could not read the recording")
    return np.frombuffer(p.stdout, np.float32).copy()


def _phone_transcribe(audio, lang: str) -> str:
    """The voice listener's Whisper (Thor GPU when available), else faster-whisper on the CPU."""
    from app.services import voice_listener
    with _stt_lock:
        lst = voice_listener.get()
        if lst is not None:
            text, _ = lst.transcribe(audio)
            return (text or "").strip()
        if "m" not in _stt_fallback:
            from faster_whisper import WhisperModel
            _stt_fallback["m"] = WhisperModel("base", device="cpu", compute_type="int8")
        segs, _ = _stt_fallback["m"].transcribe(audio, language=lang, beam_size=1, condition_on_previous_text=False)
        return " ".join(sg.text.strip() for sg in segs).strip()


@router.post("/visit/voice")
async def visit_voice(request: Request, s: str = ""):
    """A visitor speaks the question on their own phone (works in every browser that can record, unlike the
    browser's own speech recognition). The recording is turned into text on the Thor and then thrown away."""
    _check_session(s)
    ctype = (request.headers.get("content-type") or "").split(";")[0].strip().lower()
    if ctype not in VOICE_TYPES:
        raise HTTPException(415, "unsupported recording format")
    data = await request.body()
    if not data:
        raise HTTPException(400, "empty recording")
    if len(data) > VOICE_MAX_BYTES:
        raise HTTPException(413, "recording too long")
    ip = request.client.host if request.client else "?"
    if ip in ("127.0.0.1", "::1") and request.headers.get("X-Visitor-IP"):
        ip = request.headers["X-Visitor-IP"][:64]
    if time.time() - _last_phone_ask.get(ip, 0) < 4:
        raise HTTPException(429, "One moment please - G1 is still answering.")
    if ss.get_runner().llm_mode() != "questions":
        raise HTTPException(409, "Questions are possible only while the question window is open.")
    lang = ss.get_runner().lang
    try:
        audio = await run_in_threadpool(_decode_audio, data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except FileNotFoundError:
        raise HTTPException(503, "ffmpeg is not installed on the Thor (sudo apt install ffmpeg)")
    except Exception as exc:
        raise HTTPException(503, f"could not read the recording: {str(exc)[:120]}")
    if len(audio) < 16000 * 0.6:
        raise HTTPException(422, "too short - please hold the button a little longer")
    try:
        text = await run_in_threadpool(_phone_transcribe, audio, lang)
    except Exception as exc:
        raise HTTPException(503, f"speech recognition not available: {str(exc)[:120]}")
    if len(text.split()) < 2:
        raise HTTPException(422, "Sorry, I did not understand that - please try again or type it.")
    _last_phone_ask[ip] = time.time()
    try:
        await _visitor_ask(text, "phone")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(503, f"G1 could not answer: {str(exc)[:120]}")
    return {"ok": True, "text": text}


@router.get("/visit/where")
async def visit_where(s: str = "", lang: str = "de"):
    """'Where are we?' on the study audience page; the station G1 walks to next is highlighted."""
    _check_session(s)
    from app.services import where_service
    r = ss.get_runner()
    nxt = None
    if r.state.get("phase") in ("ready", "arriving") and r.cfg and r.state.get("station"):
        nxt = (r.cfg["stations"].get(r.state["station"]) or {}).get("place") or None
    return await run_in_threadpool(where_service.where, "de" if lang == "de" else "en", nxt)


@router.get("/visit/map.png")
async def visit_map(s: str = ""):
    _check_session(s)
    from app.services import where_service
    try:
        png = await run_in_threadpool(where_service.floor_png)
    except Exception:
        raise HTTPException(503, "map not available")
    return Response(png, media_type="image/png", headers={"Cache-Control": "max-age=600"})


@router.post("/visit/survey_done")
async def visit_survey_done(body: VisitBody):
    _check_session(body.s)
    try:
        ss.get_runner().survey_done()
    except RuntimeError:
        pass
    return {"ok": True}


@router.get("/visit/url")
async def visit_url(request: Request):
    r = ss.get_runner()
    cfg = r.cfg or ss.load_config()
    sess = r.state["session"] if r.state["active"] else None
    return {"url": ss.visit_url(cfg, sess, request.headers.get("host", "")), "active": bool(sess),
            "online": bool(ss.online_base()) and not cfg.get("visit_base_url")}


@router.get("/visit/qr.png")
async def visit_qr(request: Request):
    r = ss.get_runner()
    if not r.state["active"]:
        raise HTTPException(404, "no session running")
    url = ss.visit_url(r.cfg or ss.load_config(), r.state["session"], request.headers.get("host", ""))
    png = ss.qr_png(url)
    if png is None:
        raise HTTPException(501, "QR code needs OpenCV 4.5.3 or newer")
    return Response(png, media_type="image/png", headers={"Cache-Control": "no-store"})


@page_router.get("/visit", response_class=HTMLResponse)
async def visit_page():
    path = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "visit.html")
    with open(path, encoding="utf-8") as f:
        return HTMLResponse(f.read(), headers={"Cache-Control": "no-store"})


@router.post("/survey_done")
async def survey_done():
    """Visitor tapped 'Done' after the questionnaire on the tablet (no PIN)."""
    try:
        return ss.get_runner().survey_done()
    except RuntimeError as exc:
        raise HTTPException(409, str(exc))


@router.post("/note")
async def note(body: NoteBody):
    return ss.get_runner().note(body.text)


@router.post("/stop")
async def stop():
    """No PIN on purpose: stopping must always be possible."""
    return await run_in_threadpool(ss.get_runner().stop)


@router.get("/sessions")
async def sessions():
    return {"sessions": ss.sessions()[:200]}


@router.get("/log.csv")
async def log_csv(session: str | None = None):
    name = f"study_{session or 'all'}.csv"
    return Response(ss.to_csv(session), media_type="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# ---------------------------------------------------------------- pointing at Herr Bejan (head camera)
class FaceSettingsBody(BaseModel):
    pin: str = ""
    settings: dict


class PinBody(BaseModel):
    pin: str = ""


def _fs():
    from app.services import face_service
    return face_service


@router.get("/face")
async def face_status():
    return _fs().status()


@router.post("/face/photo")
async def face_photo(pin: str = Form(""), file: UploadFile = File(...)):
    """Add a reference photo of the lab manager (exactly one face). Only the face embedding and a
    small face crop are kept."""
    _pin(pin)
    data = await file.read(8 * 1024 * 1024 + 1)
    if len(data) > 8 * 1024 * 1024:
        raise HTTPException(413, "photo too big (max 8 MB)")
    try:
        return await run_in_threadpool(_fs().enrol, data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))


@router.get("/face/ref/{i}.jpg")
async def face_ref(i: int):
    path = _fs().crop_path(i)
    if not (0 <= i < 8) or not os.path.isfile(path):
        raise HTTPException(404, "no such photo")
    with open(path, "rb") as f:
        return Response(f.read(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/face/ref/{i}/remove")
async def face_ref_remove(i: int, body: PinBody):
    _pin(body.pin)
    try:
        return _fs().remove_ref(i)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.post("/face/clear")
async def face_clear(body: PinBody):
    """Delete every reference photo/embedding and switch recognition off."""
    _pin(body.pin)
    _fs().clear_all()
    return _fs().status()


@router.post("/face/settings")
async def face_settings(body: FaceSettingsBody):
    _pin(body.pin)
    try:
        _fs().save_settings(body.settings)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"bad setting: {exc}")
    return _fs().status()


@router.post("/face/test")
async def face_test(body: PinBody):
    """Look now: result + the current webcam picture with boxes (sent to Studio only, not saved)."""
    _pin(body.pin)
    import base64
    try:
        res, jpg = await run_in_threadpool(_fs().test_picture)
    except RuntimeError as exc:
        raise HTTPException(503, str(exc))
    except Exception as exc:
        raise HTTPException(502, f"webcam: {exc}")
    return {**res, "image": base64.b64encode(jpg).decode() if jpg else ""}


class PointTestBody(BaseModel):
    pin: str = ""
    side: str = "right"
    angle: float | None = None
    use_camera: bool = True


class TurnTestBody(BaseModel):
    pin: str = ""
    direction: str = "left"
    deg: float = 30.0


@router.post("/face/turn_test")
async def face_turn_test(body: TurnTestBody):
    """Check the turning direction: G1 turns slowly on the spot (default 30 deg left). Not during a session."""
    _pin(body.pin)
    if ss.get_runner().state.get("active"):
        raise HTTPException(409, "a study session is running")
    if body.direction not in ("left", "right"):
        raise HTTPException(400, "direction must be left or right")
    hw = ss.get_runner().hw
    if not hasattr(hw, "turn_by"):
        raise HTTPException(409, "turning not available")
    inv = _fs().load_settings()["turn_invert"]
    try:
        await run_in_threadpool(lambda: hw.turn_by(body.direction, max(5.0, min(90.0, body.deg)), lambda: False,
                                                   invert=inv))
    except Exception as exc:
        raise HTTPException(409, str(exc))
    return {"ok": True}


@router.post("/face/point_test")
async def face_point_test(body: PointTestBody):
    """Gantry test: point once (camera angle, a typed angle, or the side). Not during a session."""
    _pin(body.pin)
    if ss.get_runner().state.get("active"):
        raise HTTPException(409, "a study session is running")
    if body.side not in ("left", "right"):
        raise HTTPException(400, "side must be left or right")
    angle, how = body.angle, "typed angle" if body.angle is not None else "side"
    if angle is None and body.use_camera:
        res = await run_in_threadpool(_fs().locate)
        if res.get("found"):
            angle, how = res["angle"], f"camera (score {res['score']:.2f})"
        else:
            how = f"side (camera: {res.get('reason')})"
    hw = ss.get_runner().hw
    why = await run_in_threadpool(lambda: hw.point(body.side, 2.5, angle=angle))
    if why:
        raise HTTPException(409, why)
    return {"ok": True, "angle": angle, "how": how}


# ---------------------------------------------------------------- machines (find + point at parts) & body language
def _obj():
    from app.services import object_service
    return object_service


def _sid(sid: str) -> str:
    cfg = ss.load_config()
    if sid not in cfg["station_order"]:
        raise HTTPException(404, "no such station")
    return sid


class ObjInfoBody(BaseModel):
    pin: str = ""
    name: str | None = None
    parts: list | None = None


class ObjPointBody(BaseModel):
    pin: str = ""
    part: str = ""


class GestureTestBody(BaseModel):
    pin: str = ""
    name: str = "talk"
    seconds: float = 4.0


@router.get("/objects")
async def objects():
    return _obj().overview(ss.load_config()["station_order"])


@router.post("/objects/settings")
async def objects_settings(body: FaceSettingsBody):
    _pin(body.pin)
    try:
        _obj().save_settings(body.settings)
    except (TypeError, ValueError) as exc:
        raise HTTPException(400, f"bad setting: {exc}")
    return _obj().overview(ss.load_config()["station_order"])


@router.post("/objects/{sid}/photo")
async def objects_photo(sid: str, pin: str = Form(""), file: UploadFile = File(...)):
    _pin(pin)
    _sid(sid)
    data = await file.read(10 * 1024 * 1024 + 1)
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(413, "photo too big (max 10 MB)")
    try:
        return await run_in_threadpool(_obj().add_ref, sid, data)
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@router.post("/objects/{sid}/snap")
async def objects_snap(sid: str, body: PinBody):
    """Take the machine photo with G1's own head camera (G1 stands where it explains)."""
    _pin(body.pin)
    _sid(sid)
    o = _obj()
    try:
        return await run_in_threadpool(lambda: o.add_ref(sid, o._frame()))
    except ValueError as exc:
        raise HTTPException(400, str(exc))
    except Exception as exc:
        raise HTTPException(502, f"webcam: {exc}")


@router.get("/objects/{sid}/ref/{i}.jpg")
async def objects_ref(sid: str, i: int):
    _sid(sid)
    path = _obj().ref_path(sid, i)
    if not (0 <= i < 3) or not os.path.isfile(path):
        raise HTTPException(404, "no such photo")
    with open(path, "rb") as f:
        return Response(f.read(), media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.post("/objects/{sid}/ref/{i}/remove")
async def objects_ref_remove(sid: str, i: int, body: PinBody):
    _pin(body.pin)
    _sid(sid)
    try:
        return _obj().remove_ref(sid, i)
    except ValueError as exc:
        raise HTTPException(404, str(exc))


@router.post("/objects/{sid}/info")
async def objects_info(sid: str, body: ObjInfoBody):
    _pin(body.pin)
    _sid(sid)
    return _obj().set_info(sid, body.name, body.parts)


@router.post("/objects/{sid}/clear")
async def objects_clear(sid: str, body: PinBody):
    _pin(body.pin)
    _sid(sid)
    return _obj().clear(sid)


@router.post("/objects/{sid}/test")
async def objects_test(sid: str, body: PinBody):
    """Look now: result + picture with the outline and parts (Studio only, not saved)."""
    _pin(body.pin)
    _sid(sid)
    import base64

    import cv2
    o = _obj()

    def run():
        img = o._decode(o._frame())
        res = o.match(sid, img)
        o._last[sid] = {**res, "t": time.time()}
        o.draw(img, res)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return res, (buf.tobytes() if ok else b"")
    try:
        res, jpg = await run_in_threadpool(run)
    except Exception as exc:
        raise HTTPException(502, f"webcam: {exc}")
    return {**res, "image": base64.b64encode(jpg).decode() if jpg else ""}


@router.post("/objects/{sid}/point_test")
async def objects_point_test(sid: str, body: ObjPointBody):
    """Gantry test: find the machine and point at it (or a part). Not during a session."""
    _pin(body.pin)
    _sid(sid)
    if ss.get_runner().state.get("active"):
        raise HTTPException(409, "a study session is running")
    o = _obj()
    res = await run_in_threadpool(o.locate, sid)
    if not res.get("found"):
        raise HTTPException(409, f"machine not found: {res.get('reason')}")
    part = o.find_part(res, body.part) if body.part else None
    if body.part and part is None:
        raise HTTPException(404, f"part '{body.part}' not found")
    target = o.aim(res, part)
    hw = ss.get_runner().hw
    why = await run_in_threadpool(lambda: hw.point_at(target["yaw"], target["pitch"], 2.5, arm=target["arm"]))
    if why:
        raise HTTPException(409, why)
    return {"ok": True, "yaw": target["yaw"], "pitch": target["pitch"], "what": body.part or "machine"}


@router.post("/body/gesture_test")
async def body_gesture_test(body: GestureTestBody):
    _pin(body.pin)
    if ss.get_runner().state.get("active"):
        raise HTTPException(409, "a study session is running")
    if body.name not in ("talk", "invite", "open", "wave"):
        raise HTTPException(400, "unknown gesture")
    hw = ss.get_runner().hw
    why = await run_in_threadpool(lambda: hw.gesture(body.name, max(1.0, min(15.0, body.seconds))))
    if why:
        raise HTTPException(409, why)
    return {"ok": True}


_live = {"t": 0.0, "res": None, "sid": None, "ft": 0.0, "faces": None}


@router.get("/live.jpg")
async def live_jpg():
    """Operator screen: webcam picture with the machine outline/parts (and face boxes when face pointing
    is on). Matching runs at most once a second; nothing is saved."""
    import cv2
    o = _obj()
    run = ss.get_runner()
    sid = run.state.get("station") or (ss.load_config()["station_order"] or [None])[0]

    def work():
        img = o._decode(o._frame())
        now = time.time()
        if sid and o.load_meta(sid)["refs"] and (now - _live["t"] > 1.0 or _live["sid"] != sid):
            _live.update(t=now, sid=sid, res=o.match(sid, img))
        elif not (sid and o.load_meta(sid)["refs"]):
            _live.update(res=None, sid=sid)
        faces = None
        try:
            from app.services import face_service as fsv
            if fsv.active():
                if now - _live["ft"] > 1.0:
                    _live.update(ft=now, faces=fsv.match_faces(img, fsv.load_refs(), fsv.load_settings()["threshold"]))
                faces = _live["faces"]
        except Exception:
            faces = None
        o.draw(img, _live["res"] if _live["sid"] == sid else None, faces)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 75])
        return buf.tobytes() if ok else b""
    try:
        data = await run_in_threadpool(work)
    except Exception as exc:
        raise HTTPException(502, f"webcam: {exc}")
    res = _live["res"] or {}
    return Response(data, media_type="image/jpeg", headers={
        "Cache-Control": "no-store", "X-Machine": "found" if res.get("found") else (res.get("reason") or "none")})
