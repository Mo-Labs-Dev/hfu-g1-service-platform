"""Robo Studio as a short-time "operator" of G1's walking control (teleop), e.g. for the dance.

Same way as the G1 Remote joystick: unlock with the robot PIN -> lease token -> WebSocket
/api/teleop/ws with {"type": "cmd", "x", "y", "yaw"} (each -1..1, scaled by the teleop limits:
0.30 m/s forward, 0.15 back, 0.20 sideways, 0.40 rad/s turning) at 10 Hz. Teleop's own safety stays:
dead-man (no message for 0.3 s -> G1 stops), E-stop, walking mode only, one operator at a time.
Arm moves: POST /api/teleop/gesture with the token. close() always stops and gives the lease back.

A tiny WebSocket client is built in (no extra Python package needed on the Thor).
"""
from __future__ import annotations

import base64
import json
import os
import socket
import struct
import threading
import time
import urllib.parse


class TeleopBusy(PermissionError):
    pass


# ---------------------------------------------------------------- minimal websocket client
class MiniWS:
    def __init__(self, url: str, timeout: float = 4.0):
        u = urllib.parse.urlparse(url)
        self.sock = socket.create_connection((u.hostname, u.port or 80), timeout=timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        path = u.path + (f"?{u.query}" if u.query else "")
        req = (f"GET {path} HTTP/1.1\r\nHost: {u.hostname}:{u.port or 80}\r\nUpgrade: websocket\r\n"
               f"Connection: Upgrade\r\nSec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n")
        self.sock.sendall(req.encode())
        head = b""
        while b"\r\n\r\n" not in head:
            chunk = self.sock.recv(1024)
            if not chunk:
                raise ConnectionError("teleop closed the connection")
            head += chunk
        status = head.split(b"\r\n", 1)[0]
        if b" 101 " not in status + b" ":
            raise ConnectionError(f"teleop refused the connection: {status.decode(errors='replace')}")
        self.buf = head.split(b"\r\n\r\n", 1)[1]
        self.lock = threading.Lock()
        self.sock.settimeout(None)

    def _send(self, opcode: int, payload: bytes) -> None:
        mask = os.urandom(4)
        n = len(payload)
        head = bytes([0x80 | opcode])
        if n < 126:
            head += bytes([0x80 | n])
        elif n < 65536:
            head += bytes([0x80 | 126]) + struct.pack("!H", n)
        else:
            head += bytes([0x80 | 127]) + struct.pack("!Q", n)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self.lock:
            self.sock.sendall(head + mask + body)

    def send_json(self, obj) -> None:
        self._send(0x1, json.dumps(obj).encode())

    def _read(self, n: int) -> bytes:
        while len(self.buf) < n:
            chunk = self.sock.recv(4096)
            if not chunk:
                raise ConnectionError("connection closed")
            self.buf += chunk
        out, self.buf = self.buf[:n], self.buf[n:]
        return out

    def recv(self):
        """Next text message (str), or None when the server closed."""
        while True:
            b1, b2 = self._read(2)
            op, n = b1 & 0x0F, b2 & 0x7F
            if n == 126:
                n = struct.unpack("!H", self._read(2))[0]
            elif n == 127:
                n = struct.unpack("!Q", self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else None
            data = self._read(n)
            if mask:
                data = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
            if op == 0x8:
                return None
            if op == 0x9:
                self._send(0xA, data)
                continue
            if op in (0x1, 0x0):
                return data.decode(errors="replace")

    def close(self) -> None:
        try:
            self._send(0x8, b"")
        except Exception:
            pass
        try:
            self.sock.close()
        except Exception:
            pass


# ---------------------------------------------------------------- session
class TeleopSession:
    def __init__(self, base: str | None = None, operator: str = "Robo Studio dance", pin: str | None = None):
        if base is None:
            from app.services import robot_hub
            base = robot_hub.TELEOP
        self.base = base.rstrip("/")
        self.operator = operator
        self._pin = pin
        self.token: str | None = None
        self.ws: MiniWS | None = None
        self.cmd = (0.0, 0.0, 0.0)
        self.status: dict = {}
        self.error = ""
        self._alive = False

    def _post(self, path: str, body: dict, timeout: float = 5.0):
        from app.services import robot_hub
        return robot_hub.post_json(f"{self.base}{path}", body, timeout=timeout)

    def open(self) -> None:
        pin = self._pin
        if pin is None:
            from app.services.system_control import PIN_FILE
            try:
                with open(PIN_FILE) as f:
                    pin = f.read().strip()
            except OSError:
                raise TeleopBusy("robot PIN file missing (~/.g1_teleop_pin)")
        code, body = self._post("/api/teleop/unlock", {"pin": pin, "operator": self.operator})
        if code >= 400 or not isinstance(body, dict) or not body.get("token"):
            detail = body.get("detail") if isinstance(body, dict) else None
            raise TeleopBusy(detail or f"walking control refused (HTTP {code}) – is someone using the joystick?")
        self.token = body["token"]
        ws_url = self.base.replace("http://", "ws://").replace("https://", "wss://")
        try:
            self.ws = MiniWS(f"{ws_url}/api/teleop/ws?token={urllib.parse.quote(self.token)}")
        except Exception:
            self._lock_lease()
            raise
        self._alive = True
        threading.Thread(target=self._sender, daemon=True, name="teleop-send").start()
        threading.Thread(target=self._reader, daemon=True, name="teleop-read").start()

    def _sender(self) -> None:
        while self._alive:
            x, y, yaw = self.cmd
            try:
                self.ws.send_json({"type": "cmd", "x": x, "y": y, "yaw": yaw})
            except Exception as exc:
                self.error = f"connection lost: {exc}"
                self._alive = False
                return
            time.sleep(0.1)                                   # 10 Hz (teleop dead-man: 0.3 s)

    def _reader(self) -> None:
        while self._alive:
            try:
                msg = self.ws.recv()
            except Exception as exc:
                if self._alive:
                    self.error = f"connection lost: {exc}"
                self._alive = False
                return
            if msg is None:
                self.error = self.error or "teleop closed the connection"
                self._alive = False
                return
            try:
                m = json.loads(msg)
            except ValueError:
                continue
            if m.get("type") == "status":
                self.status = m
            elif m.get("type") == "error":
                self.error = str(m.get("message", ""))[:120]

    @property
    def alive(self) -> bool:
        return self._alive

    def move(self, x: float, y: float, yaw: float) -> None:
        clamp = lambda v: max(-1.0, min(1.0, float(v)))
        self.cmd = (clamp(x), clamp(y), clamp(yaw))

    def halt(self) -> None:
        self.cmd = (0.0, 0.0, 0.0)

    def gesture(self, name: str) -> None:
        code, body = self._post("/api/teleop/gesture", {"token": self.token, "gesture": name})
        if code >= 400:
            raise RuntimeError((body or {}).get("detail", f"HTTP {code}") if isinstance(body, dict) else f"HTTP {code}")

    def gesture_running(self) -> bool:
        return bool(self.status.get("gesture"))

    def estop(self) -> bool:
        return bool(self.status.get("estop"))

    def _lock_lease(self) -> None:
        if self.token:
            try:
                self._post("/api/teleop/lock", {"token": self.token}, timeout=3)
            except Exception:
                pass

    def close(self) -> None:
        self.halt()
        was = self._alive
        self._alive = False
        if self.ws is not None:
            try:
                if was:
                    self.ws.send_json({"type": "stop"})
            except Exception:
                pass
            self.ws.close()
            self.ws = None
        try:
            self._post("/api/teleop/stop", {}, timeout=3)
        except Exception:
            pass
        self._lock_lease()
        self.token = None
