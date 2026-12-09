#!/usr/bin/env python3
"""
HFU XR server (Thor) - our own minimal WebXR page for the VIVE Focus 3 (VIVE Browser).
Unitree's Vuer page opens but sends no tracking data in VIVE Browser, while plain WebXR works there.

  GET  /        the VR page (raw WebXR + WebGL, no libraries)
  WS   /ws      the page sends ~60 poses/s as JSON; the server answers with small status messages
  GET  /state   latest pose (JSON) - for checks and for the teleop adapter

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

from aiohttp import web, WSMsgType

PORT = int(os.environ.get("HFU_XR_PORT", "8020"))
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
                    await ws.send_str(json.dumps({"ok": True, "n": STATE.count, "follow": STATE.follow, "clamped": STATE.clamped}))
            elif msg.type == WSMsgType.ERROR:
                break
    finally:
        STATE.clients -= 1
        print("[xr] headset disconnected", flush=True)
    return ws


def make_app():
    app = web.Application()
    app.router.add_get("/", page)
    app.router.add_get("/state", state)
    app.router.add_get("/ws", ws_handler)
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
