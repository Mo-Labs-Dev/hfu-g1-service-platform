import math

from app.services.motion_watch import MotionWatch


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def run(w, clk, poses, dt=0.5):
    out = []
    for p in poses:
        clk.t += dt
        w.pose = lambda p=p: p
        out.append(w.moving())
    return out


def test_still_walk_turn_and_settle():
    clk = Clock()
    w = MotionWatch(lambda: (0, 0, 0), clock=clk)
    w.background = False
    assert run(w, clk, [(0, 0, 0)] * 6) == [False] * 6
    assert run(w, clk, [(0.1 * i, 0, 0) for i in range(1, 5)])[-1]          # walking forward
    assert run(w, clk, [(0.4, 0, 0)] * 6)[-1]                                # still < 5 s -> moving
    assert not run(w, clk, [(0.4, 0, 0)] * 12)[-1]                           # still long enough -> not moving
    assert run(w, clk, [(0.4, 0, math.radians(20))])[-1]                     # turning on the spot
    assert run(w, clk, [(0.42, 0.01, math.radians(20))] * 2) == [True, True]
    clk.t += 10
    w.pose = lambda: None                                                    # localizer gone
    assert not w.moving()
