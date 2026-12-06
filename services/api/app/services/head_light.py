"""G1 head light - shows what G1 is doing (information only, never a safety function).
    listening green / thinking blue / attention orange (personal space); speaking white is set by
    the voice bridge itself. Sends POST {VOICE}/led {"state", "ttl"}; the bridge falls back to idle
    when Studio stops refreshing. Off: G1_HEAD_LIGHT=0."""
from __future__ import annotations

import os
import threading
import time

REFRESH_S = 5.0


class HeadLight:
    def __init__(self, post, clock=time.monotonic, run=None, enabled=None):
        self.post, self.clock = post, clock
        self.run = run or (lambda f: threading.Thread(target=f, daemon=True, name="g1-head-light").start())
        self.enabled = (os.getenv("G1_HEAD_LIGHT", "1") != "0") if enabled is None else enabled
        self.lock = threading.Lock()
        self.last: dict[str, tuple[str, float]] = {}

    def set(self, state: str, ttl: float = 15.0) -> bool:
        """Fire-and-forget; repeats of the same state are sent at most every REFRESH_S."""
        if not self.enabled:
            return False
        channel = "alert" if state == "attention" else "voice"
        now = self.clock()
        with self.lock:
            prev = self.last.get(channel)
            if prev and prev[0] == state and now - prev[1] < REFRESH_S:
                return False
            self.last[channel] = (state, now)
        payload = {"state": state, "ttl": ttl}

        def go():
            try:
                self.post(payload)
            except Exception:
                pass
        self.run(go)
        return True


def _post(payload):
    from app.services import robot_hub
    robot_hub.post_json(f"{robot_hub.VOICE}/led", payload, timeout=2)


light = HeadLight(_post)
