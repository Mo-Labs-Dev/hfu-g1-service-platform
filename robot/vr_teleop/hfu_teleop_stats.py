"""
Teleop session log for the thesis - what happened in one VR teleop run, in numbers.

One run = from starting hfu_teleop.py until it ends. Written to logs/ next to this file:
  hfu_teleop_sessions.jsonl   one summary line per finished run
  current.json                the running run (updated every ~2 s, read by Studio)
  session_<id>.jsonl          the events of one run (engage, release, link_lost, clamp_on, ...)

Nothing personal is stored: no video, no poses - only times and counts.
"""
import json
import os
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
LOG_DIR = os.environ.get("HFU_XR_LOG_DIR", os.path.join(HERE, "logs"))
MAX_EVENTS = 20000


class TeleopStats:
    def __init__(self, mode="dry", input_mode="controller", log_dir=None, clock=time.time, autosave=True):
        self.clock = clock
        self.log_dir = log_dir or LOG_DIR
        self.lock = threading.Lock()
        t = clock()
        self.id = time.strftime("%Y%m%d_%H%M%S", time.localtime(t))
        self.s = {
            "id": self.id, "mode": mode, "input": input_mode,
            "start": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)), "end": None,
            "duration_s": 0.0, "connected_s": 0.0, "following_s": 0.0, "clamped_s": 0.0, "rate_limited_s": 0.0,
            "engages": 0, "releases": 0, "link_drops": 0, "clamp_events": 0, "headset_connects": 0,
            "started": False,
        }
        self.t0 = t
        self.last = t
        self.flags = {"connected": False, "following": False, "clamped": False, "rate_limited": False}
        self.events = 0
        self.last_save = 0.0
        self.autosave = autosave
        self.closed = False

    # ---------------------------------------------------------------- feeding
    def _advance(self, now):
        dt = max(0.0, min(1.0, now - self.last))        # a stalled loop never counts more than 1 s
        self.last = now
        s = self.s
        s["duration_s"] = now - self.t0
        if self.flags["connected"]:
            s["connected_s"] += dt
        if self.flags["following"]:
            s["following_s"] += dt
            if self.flags["clamped"]:
                s["clamped_s"] += dt
            if self.flags["rate_limited"]:
                s["rate_limited_s"] += dt

    def event(self, name, **extra):
        with self.lock:
            self._event(name, self.clock(), **extra)

    def _event(self, name, now, **extra):
        if self.events >= MAX_EVENTS:
            return
        self.events += 1
        rec = {"t": round(now - self.t0, 3), "event": name, **extra}
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            with open(os.path.join(self.log_dir, "session_%s.jsonl" % self.id), "a") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass

    def update(self, connected, following, clamped=False, rate_limited=False, release_reason="release"):
        """Call every control step with the current flags; edges become events."""
        with self.lock:
            now = self.clock()
            self._advance(now)
            f, s = self.flags, self.s
            if connected and not f["connected"]:
                s["headset_connects"] += 1
                self._event("headset_connected", now)
            elif not connected and f["connected"]:
                self._event("headset_gone", now)
            if following and not f["following"]:
                s["engages"] += 1
                self._event("engage", now)
            elif not following and f["following"]:
                if release_reason == "link":
                    s["link_drops"] += 1
                    self._event("link_lost", now)
                else:
                    s["releases"] += 1
                    self._event("release", now)
            clamped = bool(clamped and following)
            if clamped and not f["clamped"]:
                s["clamp_events"] += 1
                self._event("clamp_on", now)
            elif not clamped and f["clamped"]:
                self._event("clamp_off", now)
            self.flags = {"connected": bool(connected), "following": bool(following), "clamped": clamped,
                          "rate_limited": bool(rate_limited and following)}
            if self.autosave and now - self.last_save >= 2.0:
                self.last_save = now
                self._save_current()

    def mark_started(self):
        with self.lock:
            if not self.s["started"]:
                self.s["started"] = True
                self._event("start_following_enabled", self.clock())

    # ---------------------------------------------------------------- output
    def summary(self):
        with self.lock:
            self._advance(self.clock())
            out = dict(self.s)
        for k in ("duration_s", "connected_s", "following_s", "clamped_s", "rate_limited_s"):
            out[k] = round(out[k], 1)
        out["following_pct"] = round(100.0 * out["following_s"] / out["duration_s"], 1) if out["duration_s"] > 0 else 0.0
        out["clamped_pct_of_following"] = (round(100.0 * out["clamped_s"] / out["following_s"], 1)
                                           if out["following_s"] > 0 else 0.0)
        return out

    def _save_current(self):
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            s = dict(self.s)
            s["live"] = True
            tmp = os.path.join(self.log_dir, "current.json.tmp")
            with open(tmp, "w") as f:
                json.dump(s, f)
            os.replace(tmp, os.path.join(self.log_dir, "current.json"))
        except OSError:
            pass

    def close(self):
        """End of the run: summary line appended, current.json removed. Safe to call twice."""
        if self.closed:
            return None
        self.closed = True
        if self.flags["following"]:
            self.update(self.flags["connected"], False)
        out = self.summary()
        out["end"] = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(self.clock()))
        try:
            os.makedirs(self.log_dir, exist_ok=True)
            with open(os.path.join(self.log_dir, "hfu_teleop_sessions.jsonl"), "a") as f:
                f.write(json.dumps(out) + "\n")
            os.remove(os.path.join(self.log_dir, "current.json"))
        except OSError:
            pass
        return out


def read_sessions(log_dir=None, n=50):
    """Newest first: finished runs, with the running one (if any) on top."""
    d = log_dir or LOG_DIR
    out = []
    try:
        with open(os.path.join(d, "current.json")) as f:
            cur = json.load(f)
            cur["live"] = True
            out.append(cur)
    except (OSError, ValueError):
        pass
    try:
        with open(os.path.join(d, "hfu_teleop_sessions.jsonl")) as f:
            lines = f.readlines()[-n:]
        for line in reversed(lines):
            try:
                out.append(json.loads(line))
            except ValueError:
                pass
    except OSError:
        pass
    return out
