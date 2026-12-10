"""
HfuTeleVuer - drop-in replacement for Unitree's TeleVuer (xr_teleoperate/teleop/televuer), fed by our own
WebXR page (hfu_xr_page.html via hfu_xr_server.py) because Vuer's page sends no tracking in VIVE Browser.

TeleVuerWrapper (Unitree) reads these properties and does all coordinate conversions itself, so this class
only delivers raw data in the same form as TeleVuer: 4x4 matrices in the OpenXR basis (y up, z back), world frame.

Safety layer (ours, on top of Unitree's code):
  * DEADMAN: the poses only follow while the right controller trigger is held (controller mode). Released,
    stale data (> STALE_S) or headset gone -> poses freeze where they are.
  * CLUTCH: on every press, motion continues RELATIVE from the held pose - no jump to wherever your hand is.
    Deltas are expressed in the frame you faced when you pressed, so "forward" is always the robot's forward.
  * RATE LIMIT: output moves at most MAX_LIN m/s and MAX_ANG deg/s.
Information: this is a convenience layer, not a safety function. The remote's stop stays the safety function.
"""
import math
import os
import time

import numpy as np

STALE_S = 0.35
DEADMAN_ON = 0.6       # trigger value needed to follow
DEADMAN_OFF = 0.35     # below this = released (hysteresis)
MAX_LIN = 0.4          # m/s
MAX_ANG = math.radians(90)  # rad/s

Y = np.array([0.0, 1.0, 0.0])

# SAFE WORKSPACE for the wrist targets, metres relative to the (output) head, in the frame the head faces
# (OpenXR: x right, y up, z back). Unitree's start pose is x +-0.15, y -0.37, z -0.10.
WORKSPACE = {
    "left":  {"x": (-0.55, 0.12), "y": (-0.80, 0.05), "z": (-0.60, 0.05)},
    "right": {"x": (-0.12, 0.55), "y": (-0.80, 0.05), "z": (-0.60, 0.05)},
}


def mat(lst):
    """16 numbers, column-major (WebXR / Vuer) -> 4x4."""
    return np.array(lst, dtype=float).reshape(4, 4, order="F")


def pose(R, p):
    T = np.eye(4)
    T[:3, :3], T[:3, 3] = R, p
    return T


# Unitree's starting poses (OpenXR basis), same values as tv_wrapper.CONST_*
CONST_HEAD = pose(np.eye(3), [0.0, 1.5, -0.2])
CONST_LEFT = pose(np.eye(3), [-0.15, 1.13, -0.3])
CONST_RIGHT = pose(np.eye(3), [0.15, 1.13, -0.3])


def yaw_frame(R_head):
    """Rotation about world-up that matches where the head faces (OpenXR: forward = -z)."""
    z = R_head[:, 2].copy()
    z[1] = 0.0
    n = np.linalg.norm(z)
    if n < 1e-6:
        return np.eye(3)
    z /= n
    x = np.cross(Y, z)
    return np.column_stack([x, Y, z])


def clamp_workspace(T, head, side):
    """Keep the wrist position inside WORKSPACE[side] (relative to head, head-facing frame)."""
    Yh = yaw_frame(head[:3, :3])
    rel = Yh.T @ (T[:3, 3] - head[:3, 3])
    box = WORKSPACE[side]
    c = np.array([min(max(rel[0], box["x"][0]), box["x"][1]),
                  min(max(rel[1], box["y"][0]), box["y"][1]),
                  min(max(rel[2], box["z"][0]), box["z"][1])])
    out = T.copy()
    out[:3, 3] = head[:3, 3] + Yh @ c
    return out, not np.allclose(c, rel)


def rot_angle(R):
    return math.acos(max(-1.0, min(1.0, (np.trace(R) - 1.0) / 2.0)))


def rot_axis_angle(R):
    a = rot_angle(R)
    if a < 1e-9:
        return np.array([1.0, 0, 0]), 0.0
    axis = np.array([R[2, 1] - R[1, 2], R[0, 2] - R[2, 0], R[1, 0] - R[0, 1]])
    n = np.linalg.norm(axis)
    if n < 1e-9:                     # ~180 deg: take the largest diagonal column
        i = int(np.argmax(np.diag(R)))
        axis = (R[:, i] + np.eye(3)[:, i])
        n = np.linalg.norm(axis)
    return axis / n, a


def rodrigues(axis, a):
    K = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + math.sin(a) * K + (1 - math.cos(a)) * K @ K


def step_towards(cur, target, dt):
    """Move pose cur towards target, limited to MAX_LIN / MAX_ANG over dt seconds."""
    out = cur.copy()
    d = target[:3, 3] - cur[:3, 3]
    n = np.linalg.norm(d)
    lim = MAX_LIN * dt
    out[:3, 3] = target[:3, 3] if n <= lim else cur[:3, 3] + d * (lim / n)
    Rd = target[:3, :3] @ cur[:3, :3].T
    axis, a = rot_axis_angle(Rd)
    alim = MAX_ANG * dt
    out[:3, :3] = target[:3, :3] if a <= alim else rodrigues(axis, alim) @ cur[:3, :3]
    return out


class Clutch:
    """Relative following: out = held + (raw - raw_at_press), expressed in the facing frame at press."""

    def __init__(self, held):
        self.held = held.copy()
        self.raw0 = None
        self.Y0 = np.eye(3)

    def engage(self, raw, Y0):
        self.raw0, self.Y0 = raw.copy(), Y0

    def target(self, raw):
        if self.raw0 is None:
            return self.held
        dp = self.Y0.T @ (raw[:3, 3] - self.raw0[:3, 3])
        dR = self.Y0.T @ (raw[:3, :3] @ self.raw0[:3, :3].T) @ self.Y0
        return pose(dR @ self.held[:3, :3], self.held[:3, 3] + dp)

    def release(self, out):
        self.held, self.raw0 = out.copy(), None


class HfuTeleVuer:
    def __init__(self, use_hand_tracking, binocular=True, img_shape=None, display_fps=30.0,
                 display_mode="immersive", zmq=False, webrtc=False, webrtc_url=None,
                 cert_file=None, key_file=None, state=None, clock=time.time, require_deadman=None, stats=None):
        self.use_hand_tracking = use_hand_tracking
        self.clock = clock
        if require_deadman is None:   # only the dry run with hand tracking may run without deadman
            require_deadman = os.environ.get("HFU_XR_NO_DEADMAN") != "1"
        self.require_deadman = require_deadman
        if state is None:
            import hfu_xr_server
            state = hfu_xr_server.start_in_thread()
            print("[hfu] VR page: http://localhost:%d/" % hfu_xr_server.PORT, flush=True)
            if stats is None:                             # real use: log the run for the thesis
                import atexit
                import hfu_teleop_stats
                stats = hfu_teleop_stats.TeleopStats(os.environ.get("HFU_TELEOP_MODE", "dry"),
                                                     "hand" if use_hand_tracking else "controller")
                atexit.register(stats.close)
                print("[hfu] session log: %s" % hfu_teleop_stats.LOG_DIR, flush=True)
        self.state = state
        self.stats = stats
        try:
            self.state.stats = stats
        except Exception:
            pass
        self.parts = {"head": Clutch(CONST_HEAD), "left": Clutch(CONST_LEFT), "right": Clutch(CONST_RIGHT)}
        self.out = {"head": CONST_HEAD.copy(), "left": CONST_LEFT.copy(), "right": CONST_RIGHT.copy()}
        self.following = False
        self.ever = False
        self.clamped = False
        self.last_t = None
        self.data = {}
        self.cache_t = -1.0

    # ------------------------------------------------------------ core
    def _deadman(self, d):
        if not self.require_deadman:
            return True
        r = (d.get("right") or {})
        if r.get("kind") != "controller":
            return False
        v = float(r.get("trigger") or 0.0)
        return v >= (DEADMAN_OFF if self.following else DEADMAN_ON)

    def update(self):
        now = self.clock()
        if now == self.cache_t:
            return
        self.cache_t = now
        d, stamp = self.state.get()
        d = d or {}
        self.data = d
        connected = bool(d) and now - stamp <= STALE_S
        fresh = connected and bool(d.get("head") and d.get("left") and d.get("right"))
        want = fresh and self._deadman(d)
        dt = 0.0 if self.last_t is None else min(0.1, max(0.0, now - self.last_t))
        self.last_t = now
        if want:
            raw = {"head": mat(d["head"]), "left": mat(d["left"]["wrist"]), "right": mat(d["right"]["wrist"])}
            if not self.following:                     # press: clutch in, facing frame from the headset
                Y0 = yaw_frame(raw["head"][:3, :3])
                for k, c in self.parts.items():
                    c.engage(raw[k], Y0)
                self.following, self.ever = True, True
            self.clamped = False
            limited = False
            for k, c in self.parts.items():          # head first, then the arms (clamped to the workspace)
                tgt = c.target(raw[k])
                if k != "head":
                    tgt, hit = clamp_workspace(tgt, self.out["head"], k)
                    self.clamped = self.clamped or hit
                self.out[k] = step_towards(self.out[k], tgt, dt)
                if k != "head" and dt > 0 and not np.allclose(self.out[k], tgt, atol=1e-4):
                    limited = True
            self.rate_limited = limited
        elif self.following:                            # release / stale: freeze here
            for k, c in self.parts.items():
                c.release(self.out[k])
            self.following = False
            self.release_reason = "release" if fresh else "link"
        if self.stats is not None:
            self.stats.update(connected, self.following, self.clamped, getattr(self, "rate_limited", False),
                              getattr(self, "release_reason", "release"))
        try:
            self.state.follow = self.following
            self.state.clamped = self.following and self.clamped
        except Exception:
            pass

    # ------------------------------------------------------------ TeleVuer interface
    def render_to_xr(self, image):
        pass

    def close(self):
        pass

    @property
    def motion_data_ready(self):
        self.update()
        return self.ever

    @property
    def head_pose(self):
        self.update()
        return self.out["head"].copy()

    @property
    def left_arm_pose(self):
        self.update()
        return self.out["left"].copy()

    @property
    def right_arm_pose(self):
        self.update()
        return self.out["right"].copy()

    def _side(self, side):
        self.update()
        return self.data.get(side) or {}

    def _hand_pos(self, side):
        j = self._side(side).get("joints")
        return np.array(j, dtype=float).reshape(25, 3) if j and len(j) == 25 else np.zeros((25, 3))

    @property
    def left_hand_positions(self):
        return self._hand_pos("left")

    @property
    def right_hand_positions(self):
        return self._hand_pos("right")

    @property
    def left_hand_orientations(self):
        return np.tile(np.eye(3), (25, 1, 1))

    @property
    def right_hand_orientations(self):
        return np.tile(np.eye(3), (25, 1, 1))

    # Vuer's pinchValue is a distance (~0.15 open -> 0 pinched); our page sends 0..1 strength
    def _pinch_dist(self, side):
        p = self._side(side).get("pinch")
        return 0.15 if p is None else (1.0 - float(p)) * 0.15

    left_hand_pinchValue = property(lambda s: s._pinch_dist("left"))
    right_hand_pinchValue = property(lambda s: s._pinch_dist("right"))
    left_hand_pinch = property(lambda s: (s._side("left").get("pinch") or 0) > 0.8)
    right_hand_pinch = property(lambda s: (s._side("right").get("pinch") or 0) > 0.8)
    left_hand_squeezeValue = property(lambda s: float(s._side("left").get("squeeze") or 0))
    right_hand_squeezeValue = property(lambda s: float(s._side("right").get("squeeze") or 0))
    left_hand_squeeze = property(lambda s: (s._side("left").get("squeeze") or 0) > 0.7)
    right_hand_squeeze = property(lambda s: (s._side("right").get("squeeze") or 0) > 0.7)

    def _ctrl(self, side, key, default=0.0):
        v = self._side(side).get(key)
        return default if v is None else v

    left_ctrl_triggerValue = property(lambda s: float(s._ctrl("left", "trigger")))
    right_ctrl_triggerValue = property(lambda s: float(s._ctrl("right", "trigger")))
    left_ctrl_trigger = property(lambda s: float(s._ctrl("left", "trigger")) > 0.5)
    right_ctrl_trigger = property(lambda s: float(s._ctrl("right", "trigger")) > 0.5)
    left_ctrl_squeezeValue = property(lambda s: float(s._ctrl("left", "squeeze")))
    right_ctrl_squeezeValue = property(lambda s: float(s._ctrl("right", "squeeze")))
    left_ctrl_squeeze = property(lambda s: float(s._ctrl("left", "squeeze")) > 0.5)
    right_ctrl_squeeze = property(lambda s: float(s._ctrl("right", "squeeze")) > 0.5)
    left_ctrl_thumbstick = property(lambda s: bool(s._ctrl("left", "thumbstick_pressed", False)))
    right_ctrl_thumbstick = property(lambda s: bool(s._ctrl("right", "thumbstick_pressed", False)))
    left_ctrl_thumbstickValue = property(lambda s: np.array(s._ctrl("left", "thumbstick", [0.0, 0.0]), dtype=float))
    right_ctrl_thumbstickValue = property(lambda s: np.array(s._ctrl("right", "thumbstick", [0.0, 0.0]), dtype=float))
    left_ctrl_aButton = property(lambda s: bool(s._ctrl("left", "a", False)))
    right_ctrl_aButton = property(lambda s: bool(s._ctrl("right", "a", False)))
    left_ctrl_bButton = property(lambda s: bool(s._ctrl("left", "b", False)))
    right_ctrl_bButton = property(lambda s: bool(s._ctrl("right", "b", False)))
