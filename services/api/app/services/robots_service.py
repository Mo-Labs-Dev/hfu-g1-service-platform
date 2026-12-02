"""
Robots module - one Studio for several robots.

Every robot is reached through the same small Robot API (an *adapter* per robot type):

    capabilities()            what this robot can do -> Studio / app only show matching features
    status()                  online, battery, mode, pose, message
    test()                    step-by-step connection test (nothing moves)
    stop()                    stop everything this robot does (always allowed)
    move(vx, vy, wz)          walk with a velocity (m/s, m/s, rad/s) - only the ACTIVE robot
    posture(name)             "stand" / "sit" / "lie"
    speak(text, lang)
    goto(x, y, yaw, name)     walk to a point on the lab map

Adapters today:
    g1    Unitree G1 humanoid - our existing services (teleop, guide / Nav2, voice, camera)
    sim   Simulated robot that walks on the lab map - Studio demos and tests without hardware
    a1    Unitree A1 quadruped (legacy unitree_legged_sdk, UDP) - connection test now,
          walking through an A1 bridge on its onboard computer (next step)

Profiles + the active robot: data/robots.json (Studio -> Robots, PIN).
"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import threading
import time

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
ROBOTS_FILE = os.path.expanduser(os.getenv("G1_ROBOTS_FILE", os.path.join(_DATA, "robots.json")))

CAP_KEYS = ("move", "strafe", "posture", "speak", "camera", "map_nav", "arm", "voice_in", "battery")
CAP_TEXT = {
    "move": "Walking (joystick)", "strafe": "Sideways walking", "posture": "Stand / sit / lie",
    "speak": "Speech", "camera": "Camera", "map_nav": "Walk to a map point", "arm": "Arm / pointing",
    "voice_in": "Listens (“Hey …”)", "battery": "Battery",
}


class NotSupported(Exception):
    pass


def _ping(host: str, timeout: float = 1.0) -> tuple[bool, str]:
    try:
        p = subprocess.run(["ping", "-c", "1", "-W", str(int(max(1, timeout))), host],
                           capture_output=True, text=True, timeout=timeout + 2)
        m = re.search(r"time=([\d.]+) ms", p.stdout)
        return p.returncode == 0, (f"{m.group(1)} ms" if m else "no answer")
    except Exception as exc:
        return False, str(exc)


# ---------------------------------------------------------------- adapters
class Adapter:
    type = "base"
    label = "Robot"
    CAPS: dict = {}

    def __init__(self, profile: dict):
        self.p = profile

    def capabilities(self) -> dict:
        return {k: bool(self.CAPS.get(k)) for k in CAP_KEYS}

    def status(self) -> dict:
        return {"online": False, "message": "not implemented"}

    def test(self) -> list[dict]:
        return []

    def stop(self) -> None:
        pass

    def move(self, vx: float, vy: float, wz: float) -> None:
        raise NotSupported(f"{self.label}: walking from Studio is not available")

    def posture(self, name: str) -> None:
        raise NotSupported(f"{self.label}: postures are not available")

    def speak(self, text: str, lang: str = "en") -> None:
        raise NotSupported(f"{self.label}: no speech")

    def goto(self, x: float, y: float, yaw: float | None = None, name: str = "point") -> None:
        raise NotSupported(f"{self.label}: no map navigation")


class G1Adapter(Adapter):
    type, label = "g1", "Unitree G1 (humanoid)"
    CAPS = {"move": True, "posture": False, "speak": True, "camera": True, "map_nav": True, "arm": True,
            "voice_in": True, "battery": True}

    def status(self) -> dict:
        from app.services import activity_service, health_service
        w = health_service.get()
        snap = w.snapshot() if w else {"checks": [], "robot": {}}
        robot = snap.get("robot") or {}
        checks = {c["id"]: c for c in snap.get("checks", [])}
        teleop = checks.get("teleop", {}).get("state")
        now = activity_service.tracker.now or {}
        walk = (now.get("walk") or {}).get("state")
        mode = "walking mode" if robot.get("fsm") == 500 else (f"FSM {robot['fsm']}" if robot.get("fsm") is not None else "unknown")
        return {"online": teleop in ("ok", "warn"), "battery": robot.get("battery"), "mode": mode,
                "pose": now.get("pose"), "busy": walk not in (None, "idle", "done", "aborted", "cancelled"),
                "message": checks.get("teleop", {}).get("detail", "")}

    def test(self) -> list[dict]:
        from app.services import health_service
        out = []
        ok, d = _ping(self.p.get("host") or "192.168.123.161")
        out.append({"step": "Robot network (motor computer)", "ok": ok, "detail": d})
        w = health_service.get()
        checks = {c["id"]: c for c in (w.snapshot()["checks"] if w else [])}
        for cid, name in (("teleop", "Walking control (teleop)"), ("telemetry", "Robot data (battery)"),
                          ("camera", "Camera"), ("voice", "Speech"), ("mic", "Microphone"),
                          ("guide", "Walking mode (map)"), ("localizer", "Position on the map")):
            c = checks.get(cid)
            if c is None:
                out.append({"step": name, "ok": False, "detail": "no health data yet"})
            else:
                out.append({"step": name, "ok": c["state"] == "ok", "detail": f"{c['state']}: {c['detail']}",
                            "optional": c["state"] == "off"})
        return out

    def stop(self) -> None:
        from app.services import brain_service
        b = brain_service.get()
        if b is not None:
            b.hw.stop_all()

    def move(self, vx, vy, wz):
        raise NotSupported("G1 walks with the G1 Remote app joystick (one operator at a time, PIN)")

    def speak(self, text, lang="en"):
        from app.services import content_service
        content_service.say_on_g1(text, lang)

    def goto(self, x, y, yaw=None, name="point"):
        from app.services import robot_hub
        code, data = robot_hub.guide_goto({"x": x, "y": y, "yaw": yaw, "name": name, "title_en": name.replace("_", " "),
                                           "title_de": name.replace("_", " "), "lang": "en"})
        if code >= 400:
            raise NotSupported(str((data or {}).get("detail", f"HTTP {code}")))


class SimAdapter(Adapter):
    """A robot that only exists in Studio: walks on the lab map, battery drains, talks into the log."""
    type, label = "sim", "Simulated robot"
    CAPS = {"move": True, "strafe": True, "posture": True, "speak": True, "map_nav": True, "battery": True}
    MAX_V, MAX_W = 0.5, 1.0

    def __init__(self, profile: dict, clock=time.monotonic, autostart: bool = True):
        super().__init__(profile)
        self.clock = clock
        self._lock = threading.Lock()
        self.x, self.y, self.yaw = 0.0, 0.0, 0.0
        self.cmd = (0.0, 0.0, 0.0)
        self.cmd_t = -1e9
        self.goal = None
        self.posture_ = "stand"
        self.battery = 100.0
        self.said: list[str] = []
        self.last_t = clock()
        home = self._home()
        if home:
            self.x, self.y, self.yaw = home
        if autostart:
            threading.Thread(target=self._loop, daemon=True).start()

    @staticmethod
    def _home():
        try:
            from app.services.lab_map_service import lab_map
            h = lab_map.alignment().get("home")
            return (float(h["x"]), float(h["y"]), float(h.get("yaw") or 0)) if h else None
        except Exception:
            return None

    def _loop(self):
        while True:
            self.step()
            time.sleep(0.1)

    def step(self) -> None:
        with self._lock:
            t = self.clock()
            dt = min(0.5, t - self.last_t)
            self.last_t = t
            vx, vy, wz = self.cmd if t - self.cmd_t < 1.0 else (0.0, 0.0, 0.0)     # joystick watchdog
            if self.goal is not None:
                gx, gy = self.goal
                d = math.hypot(gx - self.x, gy - self.y)
                if d < 0.1:
                    self.goal, vx, wz = None, 0.0, 0.0
                else:
                    err = (math.atan2(gy - self.y, gx - self.x) - self.yaw + math.pi) % (2 * math.pi) - math.pi
                    wz = max(-self.MAX_W, min(self.MAX_W, 2.0 * err))
                    vx = 0.0 if abs(err) > 0.6 else min(0.35, d)
                    vy = 0.0
            if self.posture_ != "stand":
                vx = vy = wz = 0.0
            c, s = math.cos(self.yaw), math.sin(self.yaw)
            self.x += (vx * c - vy * s) * dt
            self.y += (vx * s + vy * c) * dt
            self.yaw = (self.yaw + wz * dt + math.pi) % (2 * math.pi) - math.pi
            self.battery = max(0.0, self.battery - dt * (0.01 if (vx or vy or wz) else 0.002))
            self.vel = (vx, vy, wz)

    def status(self) -> dict:
        with self._lock:
            moving = any(abs(v) > 1e-3 for v in getattr(self, "vel", (0, 0, 0)))
            return {"online": True, "battery": round(self.battery, 1), "mode": self.posture_,
                    "pose": {"x": round(self.x, 3), "y": round(self.y, 3), "yaw": round(self.yaw, 3), "source": "sim"},
                    "busy": moving or self.goal is not None,
                    "message": f"said: {self.said[-1]}" if self.said else "ready"}

    def test(self) -> list[dict]:
        return [{"step": "Simulation running", "ok": True, "detail": "virtual robot on the lab map"}]

    def stop(self) -> None:
        with self._lock:
            self.goal, self.cmd = None, (0.0, 0.0, 0.0)

    def move(self, vx, vy, wz):
        clamp = lambda v, m: max(-m, min(m, float(v)))
        with self._lock:
            self.goal = None
            self.cmd = (clamp(vx, self.MAX_V), clamp(vy, self.MAX_V), clamp(wz, self.MAX_W))
            self.cmd_t = self.clock()

    def posture(self, name):
        if name not in ("stand", "sit", "lie"):
            raise NotSupported(f"unknown posture {name}")
        with self._lock:
            self.posture_, self.goal, self.cmd = name, None, (0.0, 0.0, 0.0)

    def speak(self, text, lang="en"):
        with self._lock:
            self.said = (self.said + [text])[-20:]

    def goto(self, x, y, yaw=None, name="point"):
        with self._lock:
            if self.posture_ != "stand":
                raise NotSupported("stand up first")
            self.goal = (float(x), float(y))


class A1Adapter(Adapter):
    """Unitree A1 (2020, legacy unitree_legged_sdk over UDP - not SDK2/DDS like G1/Go2).
    Network: robot computer 192.168.123.161 on the A1's Ethernet, A1 WiFi hotspot 192.168.12.1.
    Walking needs a small bridge on the A1's own computer (planned) - this adapter already tests
    the connection and reports what is missing."""
    type, label = "a1", "Unitree A1 (quadruped)"
    CAPS = {"move": True, "strafe": True, "posture": True, "battery": True}
    BRIDGE_PORT = 8011

    def _bridge(self) -> str:
        return f"http://{self.p.get('host') or '192.168.123.161'}:{self.BRIDGE_PORT}"

    def _bridge_status(self):
        from app.services import robot_hub
        try:
            return robot_hub.get_json(f"{self._bridge()}/api/a1/status", timeout=1.5)
        except Exception:
            return None

    def status(self) -> dict:
        b = self._bridge_status()
        if b:
            return {"online": True, "battery": b.get("battery"), "mode": b.get("mode"), "pose": None,
                    "busy": bool(b.get("moving")), "message": "A1 bridge connected"}
        ok, d = _ping(self.p.get("host") or "192.168.123.161")
        return {"online": False, "battery": None, "mode": None, "pose": None, "busy": False,
                "message": "reachable, A1 bridge not installed yet" if ok else "not reachable"}

    def test(self) -> list[dict]:
        host = self.p.get("host") or "192.168.123.161"
        out = []
        ok, d = _ping(host)
        out.append({"step": f"A1 computer ({host})", "ok": ok, "detail": d})
        if not ok:
            ok2, d2 = _ping("192.168.12.1")
            out.append({"step": "A1 WiFi hotspot (192.168.12.1)", "ok": ok2,
                        "detail": d2 if ok2 else "not connected to the A1 WiFi either"})
        b = self._bridge_status()
        out.append({"step": f"A1 bridge (port {self.BRIDGE_PORT})", "ok": bool(b),
                    "detail": "running" if b else "not installed yet - next step: install it on the A1"})
        return out

    def stop(self) -> None:
        from app.services import robot_hub
        try:
            robot_hub.post_json(f"{self._bridge()}/api/a1/stop", {}, timeout=1.5)
        except Exception:
            pass

    def _post(self, path, body):
        from app.services import robot_hub
        if not self._bridge_status():
            raise NotSupported("A1 bridge not installed yet")
        code, data = robot_hub.post_json(f"{self._bridge()}{path}", body, timeout=2)
        if code >= 400:
            raise NotSupported(str((data or {}).get("detail", f"HTTP {code}")))

    def move(self, vx, vy, wz):
        self._post("/api/a1/move", {"vx": vx, "vy": vy, "wz": wz})

    def posture(self, name):
        self._post("/api/a1/posture", {"name": name})


ADAPTERS = {"g1": G1Adapter, "sim": SimAdapter, "a1": A1Adapter}
TYPES = [{"type": k, "label": v.label, "caps": [c for c in CAP_KEYS if v.CAPS.get(c)],
          "default_host": {"g1": "192.168.123.161", "a1": "192.168.123.161", "sim": ""}[k]} for k, v in ADAPTERS.items()]
DEFAULT = {"active": "g1", "robots": [
    {"id": "g1", "name": "G1 (HFU humanoid)", "type": "g1", "host": "192.168.123.161", "notes": ""},
    {"id": "sim", "name": "Simulated robot", "type": "sim", "host": "", "notes": "for demos without hardware"},
]}


# ---------------------------------------------------------------- registry
class Registry:
    def __init__(self, path: str | None = None):
        self.path = path or ROBOTS_FILE
        self._lock = threading.Lock()
        self._adapters: dict[str, Adapter] = {}
        self.data = self._load()

    def _load(self) -> dict:
        try:
            with open(self.path) as f:
                d = json.load(f)
            if isinstance(d, dict) and isinstance(d.get("robots"), list):
                return d
        except (OSError, ValueError):
            pass
        return json.loads(json.dumps(DEFAULT))

    def _save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.data, f, indent=2)
        os.replace(tmp, self.path)

    def adapter(self, rid: str) -> Adapter:
        with self._lock:
            prof = next((r for r in self.data["robots"] if r["id"] == rid), None)
            if prof is None:
                raise KeyError(rid)
            a = self._adapters.get(rid)
            if a is None or a.p != prof:
                old = a
                a = ADAPTERS[prof["type"]](dict(prof))
                if old is not None and isinstance(old, SimAdapter) and isinstance(a, SimAdapter):
                    a = old
                    a.p = dict(prof)
                self._adapters[rid] = a
            return a

    def active_id(self) -> str:
        return self.data.get("active") or self.data["robots"][0]["id"]

    def active(self) -> Adapter:
        return self.adapter(self.active_id())

    def list(self, with_status: bool = True) -> list[dict]:
        out = []
        for r in self.data["robots"]:
            a = self.adapter(r["id"])
            item = {**r, "type_label": a.label, "capabilities": a.capabilities(), "active": r["id"] == self.active_id()}
            if with_status:
                try:
                    item["status"] = a.status()
                except Exception as exc:
                    item["status"] = {"online": False, "message": str(exc)}
            out.append(item)
        return out

    def add(self, name: str, rtype: str, host: str = "", notes: str = "") -> dict:
        if rtype not in ADAPTERS:
            raise ValueError("unknown robot type")
        name = " ".join(str(name).split())[:60]
        if not name:
            raise ValueError("name needed")
        if host and not re.fullmatch(r"[A-Za-z0-9.\-]{1,100}", host):
            raise ValueError("host: IP address or host name only")
        base = re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")[:30] or rtype
        rid, n = base, 2
        ids = {r["id"] for r in self.data["robots"]}
        while rid in ids:
            rid, n = f"{base}_{n}", n + 1
        r = {"id": rid, "name": name, "type": rtype, "host": host, "notes": str(notes)[:200]}
        with self._lock:
            self.data["robots"].append(r)
            self._save()
        return r

    def update(self, rid: str, change: dict) -> dict:
        with self._lock:
            r = next((x for x in self.data["robots"] if x["id"] == rid), None)
            if r is None:
                raise KeyError(rid)
            if change.get("name"):
                r["name"] = " ".join(str(change["name"]).split())[:60]
            if "host" in change and change["host"] is not None:
                if change["host"] and not re.fullmatch(r"[A-Za-z0-9.\-]{1,100}", change["host"]):
                    raise ValueError("host: IP address or host name only")
                r["host"] = change["host"]
            if "notes" in change and change["notes"] is not None:
                r["notes"] = str(change["notes"])[:200]
            self._save()
            return dict(r)

    def remove(self, rid: str) -> None:
        with self._lock:
            if rid == self.data.get("active"):
                raise ValueError("this is the active robot - activate another one first")
            if len(self.data["robots"]) <= 1:
                raise ValueError("the last robot cannot be removed")
            before = len(self.data["robots"])
            self.data["robots"] = [r for r in self.data["robots"] if r["id"] != rid]
            if len(self.data["robots"]) == before:
                raise KeyError(rid)
            self._adapters.pop(rid, None)
            self._save()

    def activate(self, rid: str) -> None:
        self.adapter(rid)                      # KeyError if unknown
        prev = self.active_id()
        if prev != rid:
            try:                               # switching robots: the old one stops first
                self.adapter(prev).stop()
            except Exception:
                pass
        with self._lock:
            self.data["active"] = rid
            self._save()

    def stop_all(self) -> list[str]:
        done = []
        for r in self.data["robots"]:
            try:
                self.adapter(r["id"]).stop()
                done.append(r["id"])
            except Exception:
                pass
        return done


registry: Registry | None = None


def get() -> Registry:
    global registry
    if registry is None:
        registry = Registry()
    return registry
