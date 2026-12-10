#!/usr/bin/env python3
"""
HFU XR server (Thor) - our own minimal WebXR page for the VIVE Focus 3 (VIVE Browser).
Unitree's Vuer page opens but sends no tracking data in VIVE Browser, while plain WebXR works there.

  GET  /        the VR page (raw WebXR + WebGL, no libraries)
  WS   /ws      the page sends ~60 poses/s as JSON; the server answers with small status messages
  GET  /state   latest pose (JSON) - for checks and for the teleop adapter
  GET  /cam.jpg G1 camera picture for the screen in VR (proxied from the camera bridge, ?src=auto|videohub|webcam|ir)
  GET  /status  short status for Studio (link, following, clamped, mode, session numbers)
  POST /control {"key": "r"|"q"} - same as pressing r / q in the teleop terminal (Studio, 127.0.0.1 only)

Plain http: open it as http://localhost:PORT in the headset (USB: adb reverse + ssh tunnel), which
browsers treat as a secure context, so no certificate is needed.
Read-only: this file never moves the robot.
"""
import asyncio
import json
import os
import sys
import threading
import time

from aiohttp import ClientTimeout, web, WSMsgType

PORT = int(os.environ.get("HFU_XR_PORT", "8020"))
CAMERA_URL = os.environ.get("HFU_XR_CAMERA_URL", "http://127.0.0.1:8770").rstrip("/")
CAM_SOURCES = ("auto", "videohub", "webcam", "ir")
CAM_MIN_GAP = 0.06          # at most ~16 pictures/s from the bridge, shared by all viewers
HERE = os.path.dirname(os.path.abspath(__file__))


class XRState:
    """Latest data from the headset (thread-safe)."""

    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.stamp = 0.0
        self.count = 0
        self.clients = 0
        self.follow = False      # set by the teleop adapter: robot arms follow right now
        self.clamped = False     # a hand is at the edge of the safe workspace
        self.run_mode = os.environ.get("HFU_TELEOP_MODE", "")   # "dry" / "real" (set by hfu_teleop.py)
        self.started = False     # 'r' was given (Unitree's script follows only after that)
        self.on_press = None     # Unitree's key handler, captured by hfu_teleop.py
        self.stats = None        # hfu_teleop_stats.TeleopStats of this run
        self.cam = {}            # source -> (time, jpeg, real source)
        self.cam_err = ""

    def put(self, d):
        with self.lock:
            self.data, self.stamp = d, time.time()
            self.count += 1

    def get(self):
        with self.lock:
            return self.data, self.stamp

    def summary(self):
        d, t = self.get()
        out = {"clients": self.clients, "messages": self.count,
               "age_s": round(time.time() - t, 2) if t else None}
        if d:
            out["mode"] = d.get("mode")
            out["head"] = d.get("head", [None] * 16)[12:15] if d.get("head") else None
            for side in ("left", "right"):
                s = d.get(side) or {}
                out[side] = {"wrist": (s.get("wrist") or [None] * 16)[12:15] if s.get("wrist") else None,
                             "joints": len(s.get("joints") or []), "pinch": s.get("pinch"),
                             "trigger": s.get("trigger"), "squeeze": s.get("squeeze")}
        return out


STATE = XRState()


def press(key):
    """Same as a key in the teleop terminal. Returns (ok, message)."""
    if key not in ("r", "q"):
        return False, "only r (start) and q (quit)"
    if STATE.on_press is None:
        return False, "teleop is not running (server only)"
    if key == "r" and STATE.run_mode == "real":
        return False, "REAL mode: start following only with r in the teleop terminal"
    STATE.on_press(key)
    return True, "start following enabled" if key == "r" else "quitting"


def status_dict():
    d, t = STATE.get()
    age = round(time.time() - t, 2) if t else None
    right = (d or {}).get("right") or {}
    out = {"server": True, "run_mode": STATE.run_mode or None, "started": STATE.started,
           "headset": STATE.clients > 0, "tracking": age is not None and age < 0.5, "age_s": age,
           "input": (d or {}).get("mode"), "following": STATE.follow, "clamped": STATE.clamped,
           "trigger": right.get("trigger"), "camera_error": STATE.cam_err or None,
           "teleop": STATE.on_press is not None}
    if STATE.stats is not None:
        out["session"] = STATE.stats.summary()
    return out


async def page(request):
    with open(os.path.join(HERE, "hfu_xr_page.html"), "rb") as f:
        return web.Response(body=f.read(), content_type="text/html", headers={"Cache-Control": "no-store"})


async def state(request):
    d, t = STATE.get()
    return web.json_response({"stamp": t, "data": d, "summary": STATE.summary()})


async def ws_handler(request):
    ws = web.WebSocketResponse(heartbeat=10)
    await ws.prepare(request)
    STATE.clients += 1
    print("[xr] headset connected", flush=True)
    try:
        async for msg in ws:
            if msg.type == WSMsgType.TEXT:
                try:
                    STATE.put(json.loads(msg.data))
                except ValueError:
                    continue
                if STATE.count % 6 == 0:
                    msg_out = {"ok": True, "n": STATE.count, "follow": STATE.follow, "clamped": STATE.clamped,
                               "run": STATE.run_mode, "started": STATE.started, "teleop": STATE.on_press is not None}
                    if STATE.stats is not None and STATE.count % 60 == 0:
                        sm = STATE.stats.summary()
                        msg_out["stats"] = {k: sm[k] for k in ("duration_s", "following_s", "clamp_events",
                                                               "engages", "link_drops")}
                    await ws.send_str(json.dumps(msg_out))
            elif msg.type == WSMsgType.ERROR:
                break
    finally:
        STATE.clients -= 1
        print("[xr] headset disconnected", flush=True)
    return ws


async def status(request):
    return web.json_response(status_dict(), headers={"Cache-Control": "no-store"})


async def control(request):
    # only from the Thor itself (Studio backend) - the headset reaches us through a tunnel on 127.0.0.1 too,
    # so the page itself never calls this; it is not linked anywhere in the VR page.
    if request.remote not in ("127.0.0.1", "::1"):
        return web.json_response({"ok": False, "detail": "local only"}, status=403)
    try:
        body = await request.json()
    except ValueError:
        body = {}
    ok, msg = press(str(body.get("key", "")))
    return web.json_response({"ok": ok, "detail": msg}, status=200 if ok else 409)


async def cam(request):
    src = request.query.get("src", "auto")
    if src not in CAM_SOURCES:
        src = "auto"
    now = time.time()
    hit = STATE.cam.get(src)
    if not hit or now - hit[0] >= CAM_MIN_GAP:
        url = CAMERA_URL + "/snapshot" + ("" if src == "auto" else "?source=" + src)
        try:
            session = request.app["http"]
            async with session.get(url, timeout=ClientTimeout(total=1.5)) as r:
                body = await r.read()
                if r.status != 200 or body[:2] != b"\xff\xd8":
                    raise RuntimeError("camera bridge answered %d" % r.status)
                hit = (time.time(), body, r.headers.get("X-Camera-Source", src))
                STATE.cam[src] = hit
                STATE.cam_err = ""
        except Exception as exc:
            STATE.cam_err = str(exc) or exc.__class__.__name__
            if not hit or now - hit[0] > 2.0:
                return web.json_response({"error": STATE.cam_err}, status=503)
    return web.Response(body=hit[1], content_type="image/jpeg",
                        headers={"Cache-Control": "no-store", "X-Camera-Source": hit[2]})


async def _http_start(app):
    from aiohttp import ClientSession
    app["http"] = ClientSession()


async def _http_stop(app):
    await app["http"].close()


def make_app():
    app = web.Application()
    app.router.add_get("/", page)
    app.router.add_get("/state", state)
    app.router.add_get("/status", status)
    app.router.add_post("/control", control)
    app.router.add_get("/cam.jpg", cam)
    app.router.add_get("/ws", ws_handler)
    app.on_startup.append(_http_start)
    app.on_cleanup.append(_http_stop)
    return app


def start_in_thread(port=PORT):
    """For the teleop adapter: run the server in a background thread, return STATE."""
    def run():
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        runner = web.AppRunner(make_app())
        loop.run_until_complete(runner.setup())
        loop.run_until_complete(web.TCPSite(runner, "0.0.0.0", port).start())
        loop.run_forever()
    threading.Thread(target=run, daemon=True).start()
    return STATE


if __name__ == "__main__":
    print("HFU XR server on port %d - headset: http://localhost:%d" % (PORT, PORT), flush=True)
    start_in_thread(PORT)
    try:
        while True:
            time.sleep(0.5)
            s = STATE.summary()
            if s["messages"]:
                r3 = lambda v: [round(x, 2) for x in v] if v else v
                print("mode %-10s head %s | L %s j%d pinch %s trig %s | R %s j%d pinch %s trig %s | %d msg" % (
                    s.get("mode"), r3(s.get("head")),
                    r3(s["left"]["wrist"]), s["left"]["joints"], s["left"]["pinch"], s["left"]["trigger"],
                    r3(s["right"]["wrist"]), s["right"]["joints"], s["right"]["pinch"], s["right"]["trigger"],
                    s["messages"]), flush=True)
    except KeyboardInterrupt:
        sys.exit(0)
