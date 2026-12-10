#!/usr/bin/env python3
"""
HFU launcher for Unitree's xr_teleoperate with the VIVE Focus 3. Put this folder's files into
~/xr_teleoperate/teleop/ and run from there (conda env "tv").

  python hfu_teleop.py --dry            DRY RUN (default): nothing is sent to G1. IK runs, 3D view shows the arms.
  python hfu_teleop.py --real           REAL G1 arms (gantry!). Asks for the safety checklist first.
  options: --hands (hand tracking, dry only)  --no-viz (no 3D view)

What this changes in Unitree's teleop_hand_and_arm.py (their file is not edited, only patched at start):
  * VR input  = our page (hfu_xr_server / HfuTeleVuer) with deadman (right trigger), clutch and speed limit
  * camera    = none (Unitree's image server would take the head camera from G1's video service)
  * debug mode is BLOCKED (G1 must keep its balance) - always --motion
  * walking / damping from the VR controllers is BLOCKED (loco commands become no-ops)
  * arm only (3D-printed hands): no --ee
Keys in this terminal (Unitree): r = start following, q = quit (arms go home). Right controller A = quit too.
Information / convenience only - the remote's stop is the safety function. Nobody within 1 m.
"""
import os
import runpy
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)                        # ~/xr_teleoperate
for p in (HERE, ROOT):
    if p not in sys.path:
        sys.path.insert(0, p)

# Unitree's logging must be configured before any module asks for a logger; their script configures it
# again later, which is then a harmless no-op.
import logging_mp  # noqa: E402
logging_mp.basicConfig(level=logging_mp.INFO)
logging_mp.basicConfig = lambda *a, **k: None

def robot_interface():
    """Thor network interface on the robot network (192.168.123.x); G1_NET_IF overrides."""
    if os.environ.get("G1_NET_IF"):
        return os.environ["G1_NET_IF"]
    import subprocess
    try:
        out = subprocess.run(["ip", "-o", "-4", "addr"], stdout=subprocess.PIPE, text=True, timeout=3).stdout
        for line in out.splitlines():
            if " 192.168.123." in line:
                return line.split()[1]
    except Exception:
        pass
    return None


NET = robot_interface()


def fake_camera_config():
    head = {"binocular": False, "image_shape": [480, 640], "enable_zmq": False, "enable_webrtc": False,
            "webrtc_port": 60001, "fps": 30}
    return {"head_camera": head,
            "left_wrist_camera": {"enable_zmq": False, "enable_webrtc": False},
            "right_wrist_camera": {"enable_zmq": False, "enable_webrtc": False}}


class NoLoco:
    """Replaces Unitree's LocoClientWrapper: VR never makes G1 walk or damp."""
    def __init__(self, *a, **k):
        print("[hfu] walking / damping from VR is disabled", flush=True)

    def Move(self, *a, **k):
        pass

    def Damp(self, *a, **k):
        print("[hfu] Damp request from VR ignored", flush=True)

    def __getattr__(self, name):
        return lambda *a, **k: None


class NoDebugMode:
    """Replaces MotionSwitcher: entering debug mode would make G1 drop its balance."""
    def __init__(self, *a, **k):
        pass

    def Enter_Debug_Mode(self, *a, **k):
        raise RuntimeError("debug mode is blocked by hfu_teleop (always use --motion)")

    def __getattr__(self, name):
        def blocked(*a, **k):
            raise RuntimeError("MotionSwitcher.%s is blocked by hfu_teleop" % name)
        return blocked


class DryArm:
    """Replaces the G1 arm controller in --dry: keeps the IK result, sends nothing to the robot."""
    def __init__(self, *a, **k):
        import numpy as np
        self.np = np
        self.q = np.zeros(14)
        self.last_print = 0.0
        print("[hfu] DRY RUN - no commands go to G1", flush=True)

    def get_current_dual_arm_q(self):
        return self.q.copy()

    def get_current_dual_arm_dq(self):
        return self.np.zeros(14)

    def get_current_motor_q(self):
        return self.np.zeros(35)

    def ctrl_dual_arm(self, q, tauff):
        self.q = self.np.array(q, dtype=float)
        if time.time() - self.last_print > 1.0:
            self.last_print = time.time()
            deg = self.np.degrees(self.q).round(0).astype(int)
            print("[dry] L arm deg %s | R arm deg %s" % (deg[:7].tolist(), deg[7:].tolist()), flush=True)

    def ctrl_dual_arm_go_home(self):
        print("[dry] go home (nothing sent)", flush=True)


def checklist():
    print("\nREAL G1 ARMS. Confirm each point with y:")
    items = ["G1 hangs on the gantry (first arm tests)",
             "Remote in hand, you know the stop",
             "Nobody within 1 m of G1",
             "Our arm / pick service and any other arm program are stopped (one motion owner)",
             "G1 is in normal walking mode (R1+X), NOT debug mode"]
    for it in items:
        if input("  %s? [y/N] " % it).strip().lower() != "y":
            print("Stopped - nothing was sent.")
            sys.exit(1)


def main():
    argv = sys.argv[1:]
    real = "--real" in argv
    hands = "--hands" in argv
    viz = "--no-viz" not in argv and not real
    if real and hands:
        print("Hand mode has no deadman - real arms only with controllers. Stopped.")
        sys.exit(1)
    if real:
        checklist()
    if hands and not real:
        os.environ["HFU_XR_NO_DEADMAN"] = "1"   # dry run only: hands follow without trigger

    os.environ["HFU_TELEOP_MODE"] = "real" if real else "dry"
    import hfu_xr_server
    hfu_xr_server.STATE.run_mode = os.environ["HFU_TELEOP_MODE"]

    # ---- keys: Unitree listens with sshkeyboard (r = start following, q = quit). We keep that in a terminal and
    # also hand the same handler to our server, so Studio can press r (dry only) / q. Under Studio there is no
    # terminal, so the keyboard listener is skipped there.
    import sshkeyboard
    real_listen = sshkeyboard.listen_keyboard

    def listen(on_press=None, **kw):
        def handler(key):
            if key == "r":
                hfu_xr_server.STATE.started = True
                if hfu_xr_server.STATE.stats is not None:
                    hfu_xr_server.STATE.stats.mark_started()
            on_press(key)
        hfu_xr_server.STATE.on_press = handler
        if sys.stdin is not None and sys.stdin.isatty():
            return real_listen(on_press=handler, **kw)
        print("[hfu] no terminal - start/quit from Studio (VR Teleop page)", flush=True)
    sshkeyboard.listen_keyboard = listen

    # ---- patches (before Unitree's script imports these names)
    import teleimager.client as tic
    tic.TeleImageClient.scan = staticmethod(lambda *a, **k: (fake_camera_config(), True))

    import televuer.tv_wrapper as tvw
    import hfu_televuer
    tvw.TeleVuer = hfu_televuer.HfuTeleVuer

    import teleop.utils.motion_switcher as ms
    ms.LocoClientWrapper = NoLoco
    ms.MotionSwitcher = NoDebugMode

    if not real:
        import teleop.robot_control.robot_arm as ra
        ra.G1_29_ArmController = DryArm
    if viz:
        import teleop.robot_control.robot_arm_ik as rik
        base = rik.G1_29_ArmIK

        class VizIK(base):
            def __init__(self, *a, **k):
                try:
                    super().__init__(Unit_Test=False, Visualization=True)
                    print("[hfu] 3D view: http://127.0.0.1:7000/static/  (open in the Thor's browser)", flush=True)
                except TypeError:
                    super().__init__()
        rik.G1_29_ArmIK = VizIK

    sys.argv = [os.path.join(HERE, "teleop_hand_and_arm.py"),
                "--arm", "G1_29", "--motion",
                "--input-mode", "hand" if hands else "controller",
                "--display-mode", "immersive"]
    net = NET
    if not real and not os.environ.get("G1_NET_IF"):
        net = "lo"                                  # dry run never talks on the robot network
    if net:
        sys.argv += ["--network-interface", net]
    elif real:
        print("No interface on the robot network (192.168.123.x) - is G1 connected? Stopped.")
        sys.exit(1)
    print("[hfu] %s | input %s | arms only | Thor interface %s" % (
        "REAL G1" if real else "DRY RUN", "hands" if hands else "controllers (right trigger = deadman)", net), flush=True)
    runpy.run_path(sys.argv[0], run_name="__main__")


if __name__ == "__main__":
    main()
