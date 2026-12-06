"""Is G1 moving right now - also when someone walks it with the remote (no guide, no show)?
Watches G1's LiDAR position on the map: moved > 0.15 m or turned > 12 deg within 3 s = moving;
counts as moving until it has stood still for STILL_S. Used by the greeter (no "Welcome!" while
walking) and personal space (moving distance). Information only - never a safety function."""
from __future__ import annotations

import math
import threading
import time

WINDOW_S = 3.0
MOVE_M = 0.15
TURN_RAD = math.radians(12)
STILL_S = 5.0
POLL_S = 0.5


class MotionWatch:
    def __init__(self, pose, clock=time.monotonic):
        self.pose, self.clock = pose, clock          # pose() -> (x, y, yaw) or None
        self.lock = threading.Lock()
        self.hist: list[tuple[float, float, float, float]] = []
        self.last_poll = -1e9
        self.moved_at = -1e9

    def _poll(self, now: float) -> None:
        if now - self.last_poll < POLL_S:
            return
        self.last_poll = now
        try:
            p = self.pose()
        except Exception:
            p = None
        if p is None:
            return
        x, y, yaw = p
        self.hist = [h for h in self.hist if now - h[0] <= WINDOW_S] + [(now, x, y, yaw)]
        for t, hx, hy, hyaw in self.hist[:-1]:
            turn = abs((yaw - hyaw + math.pi) % (2 * math.pi) - math.pi)
            if math.hypot(x - hx, y - hy) > MOVE_M or turn > TURN_RAD:
                self.moved_at = now
                break

    def moving(self) -> bool:
        self._ensure_thread()
        now = self.clock()
        with self.lock:
            self._poll(now)
            return now - self.moved_at < STILL_S

    _thread: threading.Thread | None = None
    background = True

    def _ensure_thread(self) -> None:
        """Keep a position history all the time (not only when someone asks)."""
        if not self.background or (self._thread is not None and self._thread.is_alive()):
            return

        def loop():
            while True:
                with self.lock:
                    self._poll(self.clock())
                time.sleep(POLL_S)
        self._thread = threading.Thread(target=loop, daemon=True, name="g1-motion-watch")
        self._thread.start()


def _loc_pose():
    from app.services import robot_hub
    lp = robot_hub.loc_pose()
    if isinstance(lp, dict) and lp.get("map") and lp.get("quality") in ("good", "weak"):
        x, y, yaw = lp["map"][:3]
        return float(x), float(y), float(yaw)
    return None


watch = MotionWatch(_loc_pose)
