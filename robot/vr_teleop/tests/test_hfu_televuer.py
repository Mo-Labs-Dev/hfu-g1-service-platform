import math, os, sys
import numpy as np
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE)); sys.path.insert(0, os.path.join(HERE, "pkg"))
import hfu_televuer as H


class Clock:
    def __init__(self): self.t = 100.0
    def __call__(self): return self.t


class State:
    def __init__(self, clock): self.d, self.stamp, self.clock, self.follow = None, 0.0, clock, False
    def send(self, d): self.d, self.stamp = d, self.clock()
    def get(self): return self.d, self.stamp


def T(p, yaw_deg=0.0):
    a = math.radians(yaw_deg)
    R = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])
    return H.pose(R, p)


def flat(M):
    return M.reshape(-1, order="F").tolist()


def msg(head, left, right, trig=0.0):
    return {"mode": "controller", "head": flat(head),
            "left": {"kind": "controller", "wrist": flat(left), "trigger": 0.0},
            "right": {"kind": "controller", "wrist": flat(right), "trigger": trig}}


def make(**kw):
    c = Clock(); s = State(c)
    return H.HfuTeleVuer(use_hand_tracking=False, state=s, clock=c, **kw), s, c


def tick(tv, s, c, m, dt=0.02, n=1):
    for _ in range(n):
        c.t += dt; s.send(m); tv.update()


def test_no_data_gives_unitree_start_pose():
    tv, s, c = make()
    assert np.allclose(tv.left_arm_pose, H.CONST_LEFT) and np.allclose(tv.head_pose, H.CONST_HEAD)
    assert tv.motion_data_ready is False


def test_without_trigger_arms_hold_still():
    tv, s, c = make()
    tick(tv, s, c, msg(T([3, 1.7, 2]), T([3, 1.2, 1.5]), T([3.4, 1.2, 1.5]), trig=0.0), n=20)
    assert not tv.following and np.allclose(tv.right_arm_pose, H.CONST_RIGHT)


def test_press_does_not_jump():
    tv, s, c = make()
    tick(tv, s, c, msg(T([3, 1.7, 2]), T([3, 1.2, 1.5]), T([3.4, 1.2, 1.5]), trig=1.0), n=30)
    assert tv.following and tv.motion_data_ready
    assert np.allclose(tv.right_arm_pose, H.CONST_RIGHT, atol=1e-9)   # hand far away, arm stays


def test_forward_move_in_facing_frame():
    # user faces world +x (yaw -90 deg: forward -z rotated to +x); moving hand +x world = forward
    tv, s, c = make()
    head = T([0, 1.7, 0], yaw_deg=-90)
    r0 = T([0.3, 1.2, 0.2], yaw_deg=-90)
    tick(tv, s, c, msg(head, T([0.3, 1.2, -0.2], -90), r0, trig=1.0))
    r1 = T([0.5, 1.2, 0.2], yaw_deg=-90)          # +0.2 m along world x = forward for this user
    tick(tv, s, c, msg(head, T([0.3, 1.2, -0.2], -90), r1, trig=1.0), n=100)
    d = tv.right_arm_pose[:3, 3] - H.CONST_RIGHT[:3, 3]
    assert np.allclose(d, [0, 0, -0.2], atol=1e-6)  # robot-facing OpenXR forward = -z
    assert np.allclose(tv.head_pose[:3, 3], H.CONST_HEAD[:3, 3], atol=1e-6)


def test_speed_limit():
    tv, s, c = make()
    tick(tv, s, c, msg(T([0, 1.7, 0]), T([-0.2, 1.2, -0.3]), T([0.2, 1.2, -0.3]), trig=1.0))
    tick(tv, s, c, msg(T([0, 1.7, 0]), T([-0.2, 1.2, -0.3]), T([1.2, 1.2, -0.3]), trig=1.0), dt=0.1)
    moved = np.linalg.norm(tv.right_arm_pose[:3, 3] - H.CONST_RIGHT[:3, 3])
    assert abs(moved - H.MAX_LIN * 0.1) < 1e-9


def test_rotation_limit():
    tv, s, c = make()
    tick(tv, s, c, msg(T([0, 1.7, 0]), T([-0.2, 1.2, -0.3]), T([0.2, 1.2, -0.3]), trig=1.0))
    tick(tv, s, c, msg(T([0, 1.7, 0]), T([-0.2, 1.2, -0.3]), T([0.2, 1.2, -0.3], yaw_deg=170), trig=1.0), dt=0.1)
    a = H.rot_angle(tv.right_arm_pose[:3, :3])
    assert abs(a - H.MAX_ANG * 0.1) < 1e-6


def test_release_freezes_and_repress_no_jump():
    tv, s, c = make()
    head = T([0, 1.7, 0])
    tick(tv, s, c, msg(head, T([-0.2, 1.2, -0.3]), T([0.2, 1.2, -0.3]), trig=1.0))
    tick(tv, s, c, msg(head, T([-0.2, 1.2, -0.3]), T([0.3, 1.2, -0.3]), trig=1.0), n=50)
    held = tv.right_arm_pose.copy()
    tick(tv, s, c, msg(head, T([-0.2, 1.2, -0.3]), T([0.9, 1.5, -0.3]), trig=0.0), n=20)   # released, hand moves
    assert not tv.following and np.allclose(tv.right_arm_pose, held)
    tick(tv, s, c, msg(head, T([-0.2, 1.2, -0.3]), T([0.9, 1.5, -0.3]), trig=1.0), n=20)   # press again
    assert np.allclose(tv.right_arm_pose, held, atol=1e-9)


def test_trigger_hysteresis():
    tv, s, c = make()
    m = lambda v: msg(T([0, 1.7, 0]), T([-0.2, 1.2, -0.3]), T([0.2, 1.2, -0.3]), trig=v)
    tick(tv, s, c, m(0.5)); assert not tv.following
    tick(tv, s, c, m(0.7)); assert tv.following
    tick(tv, s, c, m(0.45)); assert tv.following      # still held (above OFF)
    tick(tv, s, c, m(0.2)); assert not tv.following


def test_stale_data_releases():
    tv, s, c = make()
    tick(tv, s, c, msg(T([0, 1.7, 0]), T([-0.2, 1.2, -0.3]), T([0.2, 1.2, -0.3]), trig=1.0))
    assert tv.following
    c.t += 1.0; tv.update()                            # headset silent for 1 s
    assert not tv.following and s.follow is False


def test_hand_mode_without_deadman_env(monkeypatch=None):
    os.environ["HFU_XR_NO_DEADMAN"] = "1"
    try:
        c = Clock(); s = State(c)
        tv = H.HfuTeleVuer(use_hand_tracking=True, state=s, clock=c)
        d = msg(T([0, 1.7, 0]), T([-0.2, 1.2, -0.3]), T([0.2, 1.2, -0.3]))
        d["left"] = {"kind": "hand", "wrist": d["left"]["wrist"], "joints": [[0, 0, 0]] * 25, "pinch": 1.0}
        d["right"] = {"kind": "hand", "wrist": d["right"]["wrist"], "joints": [[0, 0, 0]] * 25, "pinch": 0.0}
        tick(tv, s, c, d)
        assert tv.following and tv.left_hand_positions.shape == (25, 3)
        assert tv.left_hand_pinchValue == 0.0 and abs(tv.right_hand_pinchValue - 0.15) < 1e-9
    finally:
        del os.environ["HFU_XR_NO_DEADMAN"]


def test_through_unitree_wrapper():
    import televuer.tv_wrapper as tvw
    c = Clock(); s = State(c)
    tvw.TeleVuer = lambda **kw: H.HfuTeleVuer(state=s, clock=c, **kw)
    w = tvw.TeleVuerWrapper(use_hand_tracking=False, binocular=False, img_shape=(480, 640),
                            display_mode="immersive", zmq=False, webrtc=False)
    d0 = w.get_tele_data()                              # no data: Unitree's normal start pose
    head = T([2, 1.7, 1], yaw_deg=40)
    tick(w.tvuer, s, c, msg(head, T([1.8, 1.2, 0.7], 40), T([2.2, 1.2, 0.7], 40), trig=1.0))
    d1 = w.get_tele_data()
    assert np.allclose(d1.left_wrist_pose, d0.left_wrist_pose, atol=1e-9)   # press: no jump
    # move right hand 0.1 m forward (user frame) -> robot wrist +0.1 m in robot x (front)
    Rh = T([0, 0, 0], 40)[:3, :3]
    fwd = Rh @ np.array([0, 0, -0.1])
    r1 = T(list(np.array([2.2, 1.2, 0.7]) + fwd), 40)
    tick(w.tvuer, s, c, msg(head, T([1.8, 1.2, 0.7], 40), r1, trig=1.0), n=60)
    d2 = w.get_tele_data()
    dd = d2.right_wrist_pose[:3, 3] - d0.right_wrist_pose[:3, 3]
    assert np.allclose(dd, [0.1, 0, 0], atol=1e-6), dd
    assert d2.motion_data_ready and d2.right_ctrl_triggerValue == 0.0   # Unitree: 0 = fully pressed


def test_workspace_stops_hand_above_head():
    tv, s, c = make()
    head = T([0, 1.7, 0])
    tick(tv, s, c, msg(head, T([-0.2, 1.2, -0.3]), T([0.2, 1.2, -0.3]), trig=1.0))
    tick(tv, s, c, msg(head, T([-0.2, 1.2, -0.3]), T([0.2, 2.4, -0.3]), trig=1.0), n=300)  # hand 1.2 m up
    rel = tv.right_arm_pose[:3, 3] - tv.head_pose[:3, 3]
    assert rel[1] <= 0.05 + 1e-9 and tv.clamped


def test_workspace_keeps_left_hand_on_left_side():
    tv, s, c = make()
    head = T([0, 1.7, 0])
    tick(tv, s, c, msg(head, T([-0.2, 1.2, -0.3]), T([0.2, 1.2, -0.3]), trig=1.0))
    tick(tv, s, c, msg(head, T([0.8, 1.2, -0.3]), T([0.2, 1.2, -0.3]), trig=1.0), n=300)   # left hand far right
    rel = tv.left_arm_pose[:3, 3] - tv.head_pose[:3, 3]
    assert rel[0] <= 0.12 + 1e-9


def test_normal_motion_not_clamped():
    tv, s, c = make()
    head = T([0, 1.7, 0])
    tick(tv, s, c, msg(head, T([-0.2, 1.2, -0.3]), T([0.2, 1.2, -0.3]), trig=1.0))
    tick(tv, s, c, msg(head, T([-0.2, 1.2, -0.3]), T([0.25, 1.3, -0.45]), trig=1.0), n=100)
    assert not tv.clamped
