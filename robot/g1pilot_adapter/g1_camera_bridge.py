#!/usr/bin/env python3
"""
G1 Studio - Physical G1 Camera Bridge, v2 (8 Dec 2026). Runs in g1pilot-dev on the Thor, port 8770.

Sources, best first (chosen by itself, every second):
  1. videohub  - G1's head camera in colour, through Unitree's own video service (DDS RPC). Runs in a
                 separate WORKER PROCESS: a hung SDK call can no longer freeze the bridge - the watchdog
                 kills and restarts the worker.
  2. ir        - the head camera's infrared picture from the HFU headcam service on PC2 (port 8772).
                 That service reads only the free IR node, never the colour node videohub owns.
  The webcam (PC2 port 8771) is also reachable here:  /snapshot?source=webcam

Unitree's master_service / videohub are never stopped from here. When colour has been gone for a while
the bridge ASKS PC2 for a repair; the camera guard there restarts only videohub (rate-limited).

Endpoints (same as v1, plus ?source=videohub|ir|webcam):
  GET /status  /health  /snapshot  /stream
Read-only: no robot motion commands are used.
"""
from __future__ import annotations

import hashlib
import json
import os
import struct
import subprocess
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable, Optional

HOST = os.getenv("G1_CAMERA_HOST", "0.0.0.0")
PORT = int(os.getenv("G1_CAMERA_PORT", "8770"))
INTERFACE = os.getenv("G1_CAMERA_INTERFACE", "enP2p1s0")
PC2 = os.getenv("G1_PC2_HOST", "192.168.123.164")
IR_URL = os.getenv("G1_HEADCAM_URL", "http://%s:8772" % PC2)
WEBCAM_URL = os.getenv("G1_WEBCAM_URL", "http://%s:8771" % PC2)
USE_IR = os.getenv("G1_CAMERA_IR_FALLBACK", "1") != "0"

CAMERA_INTERVAL = 0.12
STREAM_INTERVAL = 0.12
FRAME_TIMEOUT = 5.0       # older than this = not live
FROZEN_S = 5.0            # the same picture this long = videohub is stuck
RECONNECT_AFTER = 10      # failed requests in a row -> new VideoClient inside the worker
WORKER_SILENT_S = 12.0    # worker said nothing this long -> it hangs -> kill + new worker
FALLBACK_AFTER = 4.0      # colour not live this long -> use IR
REPAIR_AFTER = 45.0       # colour not live this long (and worker restarted) -> ask PC2 for a repair
REPAIR_GAP = 300.0        # at most one repair request every 5 minutes
IR_INTERVAL = 0.2

# ------------------------------------------------------------------ worker process (videohub)

def _emit(kind: bytes, payload: bytes) -> None:
    out = sys.stdout.buffer
    out.write(kind + struct.pack(">I", len(payload)) + payload)
    out.flush()


def worker_main() -> None:
    """Child process: talks to videohub, writes F<len><jpeg> / E<len><text> / H<len> to stdout."""
    parent = os.getppid()
    try:  # die together with the bridge (Linux), so no orphan worker keeps the name "running"
        import ctypes, signal
        ctypes.CDLL("libc.so.6").prctl(1, signal.SIGKILL)  # PR_SET_PDEATHSIG
    except Exception:
        pass
    try:
        from unitree_sdk2py.core.channel import ChannelFactoryInitialize
        from unitree_sdk2py.go2.video.video_client import VideoClient
        ChannelFactoryInitialize(0, INTERFACE)

        def new_client():
            c = VideoClient()
            c.SetTimeout(3.0)
            c.Init()
            return c

        client = new_client()
    except Exception as exc:  # setup failed -> tell the parent, exit (parent restarts us)
        _emit(b"E", ("setup failed: %s" % exc).encode())
        return
    _emit(b"H", b"")
    fails = 0
    while os.getppid() == parent:
        try:
            code, data = client.GetImageSample()
        except Exception as exc:
            _emit(b"E", ("request failed: %s" % exc).encode())
            time.sleep(1.0)
            continue
        if code != 0 or not data:
            fails += 1
            _emit(b"E", ("SDK response %s" % code).encode())
            if fails >= RECONNECT_AFTER:
                try:
                    client = new_client()
                except Exception as exc:
                    _emit(b"E", ("reconnect failed: %s" % exc).encode())
                fails = 0
            time.sleep(0.5)
            continue
        fails = 0
        _emit(b"F", bytes(data))
        time.sleep(CAMERA_INTERVAL)


def read_messages(stream, on_msg: Callable[[bytes, bytes], None]) -> None:
    """Parent side: read worker messages until the pipe closes."""
    while True:
        head = stream.read(5)
        if not head or len(head) < 5:
            return
        kind, n = head[:1], struct.unpack(">I", head[1:])[0]
        body = stream.read(n) if n else b""
        if n and len(body) < n:
            return
        on_msg(kind, body)

# ------------------------------------------------------------------ frame slots


class Slot:
    """Latest picture of one source + frozen detection."""

    def __init__(self, name: str, clock: Callable[[], float] = time.monotonic):
        self.name, self.clock = name, clock
        self.lock = threading.Lock()
        self.jpeg: Optional[bytes] = None
        self.stamp = 0.0
        self.frames = 0
        self.error: Optional[str] = None
        self.last_hash: Optional[str] = None
        self.frozen_since: Optional[float] = None
        self.live_since: Optional[float] = None
        self.dead_since: Optional[float] = clock()

    def put(self, jpeg: bytes) -> None:
        if not jpeg.startswith(b"\xff\xd8"):
            self.fail("invalid JPEG data")
            return
        h = hashlib.md5(jpeg).hexdigest()
        now = self.clock()
        with self.lock:
            if h == self.last_hash:
                if self.frozen_since is None:
                    self.frozen_since = now
            else:
                self.frozen_since = None
            self.last_hash = h
            self.jpeg, self.stamp = jpeg, now
            self.frames += 1
            self.error = None
        self._update()

    def fail(self, msg: str) -> None:
        with self.lock:
            self.error = msg
        self._update()

    def frozen(self) -> bool:
        return self.frozen_since is not None and self.clock() - self.frozen_since > FROZEN_S

    def live(self) -> bool:
        with self.lock:
            return (self.jpeg is not None and self.clock() - self.stamp < FRAME_TIMEOUT
                    and not self.frozen())

    def _update(self) -> None:
        now = self.clock()
        if self.live():
            self.dead_since = None
            if self.live_since is None:
                self.live_since = now
        else:
            self.live_since = None
            if self.dead_since is None:
                self.dead_since = now

    def dead_for(self) -> float:
        self._update()
        return 0.0 if self.dead_since is None else self.clock() - self.dead_since

    def frame(self) -> Optional[bytes]:
        with self.lock:
            if self.jpeg is None or self.clock() - self.stamp >= FRAME_TIMEOUT:
                return None
            return self.jpeg

    def info(self) -> dict:
        self._update()
        with self.lock:
            age = self.clock() - self.stamp if self.stamp else None
            frozen = self.frozen()
            err = self.error
        if frozen:
            err = "picture frozen for %.0f s" % (self.clock() - self.frozen_since)
        elif err is None and self.jpeg is None:
            err = "no picture yet"
        return {"live": self.live(), "frames": self.frames, "frozen": frozen,
                "frame_age_seconds": round(age, 2) if age is not None else None, "error": err}


def choose_source(colour: Slot, ir: Slot, use_ir: bool = True) -> str:
    """videohub when live; IR when colour has been gone FALLBACK_AFTER s and IR is live; else 'none'."""
    if colour.live():
        return "videohub"
    if use_ir and colour.dead_for() >= FALLBACK_AFTER and ir.live():
        return "ir"
    if colour.frame() is not None:     # short gap: keep showing the last colour picture
        return "videohub"
    return "none"

# ------------------------------------------------------------------ bridge


class Bridge:
    def __init__(self):
        self.colour = Slot("videohub")
        self.ir = Slot("ir")
        self.stop = threading.Event()
        self.proc: Optional[subprocess.Popen] = None
        self.last_msg = time.monotonic()
        self.worker_restarts = 0
        self.repair_requests = 0
        self.last_repair = 0.0
        self.repair_note: Optional[str] = None
        self.ir_wanted_until = 0.0

    # --- videohub worker with watchdog
    def _on_msg(self, kind: bytes, body: bytes) -> None:
        self.last_msg = time.monotonic()
        if kind == b"F":
            self.colour.put(body)
        elif kind == b"E":
            self.colour.fail(body.decode("utf-8", "replace"))

    def _spawn(self) -> None:
        self.proc = subprocess.Popen([sys.executable, "-u", os.path.abspath(__file__), "--worker"],
                                     stdout=subprocess.PIPE, stdin=subprocess.DEVNULL)
        self.last_msg = time.monotonic()
        threading.Thread(target=read_messages, args=(self.proc.stdout, self._on_msg), daemon=True).start()
        print("[camera] videohub worker started (pid %d)" % self.proc.pid, flush=True)

    def _kill(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(timeout=3)
            except Exception:
                pass

    def videohub_loop(self) -> None:
        backoff = 2.0
        self._spawn()
        while not self.stop.is_set():
            time.sleep(1.0)
            dead = self.proc.poll() is not None
            silent = time.monotonic() - self.last_msg > WORKER_SILENT_S
            if dead or silent:
                why = "exited" if dead else "hung (no answer %.0f s)" % WORKER_SILENT_S
                self.colour.fail("videohub worker %s - restarting" % why)
                print("[camera] worker %s - restart in %.0f s" % (why, backoff), flush=True)
                self._kill()
                if self.stop.wait(backoff):
                    break
                backoff = min(backoff * 2, 30.0)
                self.worker_restarts += 1
                self._spawn()
            elif self.colour.live():
                backoff = 2.0
            self._maybe_repair()
        self._kill()

    # --- ask PC2 to restart videohub (guard does it, rate-limited) - never master_service
    def _maybe_repair(self) -> None:
        now = time.monotonic()
        if self.colour.dead_for() < REPAIR_AFTER or now - self.last_repair < REPAIR_GAP:
            return
        self.last_repair = now
        try:
            req = urllib.request.Request(IR_URL + "/repair-request", data=b"{}", method="POST",
                                         headers={"Content-Type": "application/json"})
            with urllib.request.urlopen(req, timeout=3) as r:
                self.repair_note = "asked PC2 to restart videohub (%s)" % r.status
            self.repair_requests += 1
        except Exception as exc:
            self.repair_note = "repair request failed: %s" % exc
        print("[camera] " + self.repair_note, flush=True)

    # --- IR from PC2: only polled while colour is gone or someone asks for it
    def ir_loop(self) -> None:
        while not self.stop.is_set():
            need = USE_IR and (self.colour.dead_for() >= FALLBACK_AFTER / 2
                               or time.monotonic() < self.ir_wanted_until)
            if not need:
                time.sleep(0.5)
                continue
            try:
                with urllib.request.urlopen(IR_URL + "/snapshot", timeout=3) as r:
                    self.ir.put(r.read())
            except Exception as exc:
                self.ir.fail("PC2 headcam service: %s" % exc)
                time.sleep(2.0)
            time.sleep(IR_INTERVAL)

    # --- public
    def source(self) -> str:
        return choose_source(self.colour, self.ir, USE_IR)

    def frame(self, which: Optional[str] = None) -> Optional[bytes]:
        if which == "webcam":
            try:
                with urllib.request.urlopen(WEBCAM_URL + "/snapshot", timeout=3) as r:
                    return r.read()
            except Exception:
                return None
        if which == "ir":
            self.ir_wanted_until = time.monotonic() + 30
            return self.ir.frame()
        if which == "videohub":
            return self.colour.frame()
        src = self.source()
        return self.ir.frame() if src == "ir" else self.colour.frame() if src == "videohub" else None

    def status(self) -> dict:
        src = self.source()
        c, i = self.colour.info(), self.ir.info()
        connected = src != "none" and (self.colour.live() if src == "videohub" else self.ir.live())
        active = c if src != "ir" else i
        if connected:
            err = None if src == "videohub" else "colour camera unavailable (%s) - showing infrared" % c["error"]
        else:
            err = c["error"] or "no picture"
            if USE_IR:
                err += "; infrared: %s" % i["error"]
        return {
            "service": "g1-camera-bridge", "version": 2,
            "camera_connected": connected, "stream_available": connected,
            "source": src,
            "frames_received": self.colour.frames + self.ir.frames,
            "frame_age_seconds": active["frame_age_seconds"],
            "error": err, "frozen": c["frozen"],
            "reconnects": self.worker_restarts,
            "worker_restarts": self.worker_restarts,
            "repair_requests": self.repair_requests, "repair_note": self.repair_note,
            "sources": {"videohub": c, "ir": i if USE_IR else {"live": False, "error": "disabled"}},
        }


B: Optional[Bridge] = None


class CameraHandler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        pass

    def send_json(self, payload: dict, status: int = 200):
        body = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path, _, query = self.path.partition("?")
        params = dict(p.split("=", 1) for p in query.split("&") if "=" in p)
        which = params.get("source")
        if which not in (None, "videohub", "ir", "webcam"):
            which = None
        if path in ("/status", "/health"):
            return self.send_json(B.status())
        if path == "/snapshot":
            frame = B.frame(which)
            if frame is None:
                return self.send_json({"error": "Camera frame unavailable", "status": B.status()}, 503)
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Content-Length", str(len(frame)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Camera-Source", which or B.source())
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            self.wfile.write(frame)
            return
        if path == "/stream":
            self.send_response(200)
            self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Access-Control-Allow-Origin", "*")
            self.end_headers()
            prev = None
            try:
                while not B.stop.is_set():
                    frame = B.frame(which)
                    if frame is None or frame is prev:
                        time.sleep(STREAM_INTERVAL)
                        continue
                    prev = frame
                    self.wfile.write(b"--frame\r\nContent-Type: image/jpeg\r\n")
                    self.wfile.write(("Content-Length: %d\r\n\r\n" % len(frame)).encode("ascii"))
                    self.wfile.write(frame + b"\r\n")
                    self.wfile.flush()
                    time.sleep(STREAM_INTERVAL if which != "webcam" else 0.25)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        self.send_json({"error": "Not found"}, 404)


def main() -> None:
    global B
    B = Bridge()
    threading.Thread(target=B.videohub_loop, daemon=True).start()
    threading.Thread(target=B.ir_loop, daemon=True).start()
    server = ThreadingHTTPServer((HOST, PORT), CameraHandler)
    server.daemon_threads = True
    print("[camera] bridge v2 on %s:%d (videohub via %s, infrared %s)"
          % (HOST, PORT, INTERFACE, IR_URL if USE_IR else "off"), flush=True)
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        pass
    finally:
        B.stop.set()
        B._kill()
        server.server_close()


if __name__ == "__main__":
    if "--worker" in sys.argv:
        worker_main()
    else:
        main()
