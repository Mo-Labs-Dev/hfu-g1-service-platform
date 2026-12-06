import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import space_service as sp  # noqa: E402


class IO:
    def __init__(self):
        self.dist, self.mov, self.said, self.events = None, False, [], []
        self.s = {"space_enabled": True, "space_standing_m": 1.0, "space_moving_m": 2.0}
        self.lang_ = "en"

    def settings(self):
        return self.s

    def person(self):
        return self.dist, "ok"

    def moving(self):
        return self.mov

    def lang(self):
        return self.lang_

    def say(self, text, lang):
        self.said.append((text, lang))

    def emit(self, ev):
        self.events.append(ev)


class Clock:
    t = 0.0

    def __call__(self):
        return self.t


def run(space, clock, seconds):
    for _ in range(int(seconds / 0.5)):
        clock.t += 0.5
        space.tick()


def test_close_person_gets_a_kind_warning_once_then_again_later():
    io, clock = IO(), Clock()
    s = sp.Space(io, clock)
    io.dist = 0.7
    run(s, clock, 0.5)
    assert not s.snapshot()["active"]                 # must stay close for a moment first
    run(s, clock, 1.0)
    snap = s.snapshot()
    assert snap["active"] and snap["keep_m"] == 1.0 and len(io.said) == 1
    assert "one metre" in io.said[0][0] and "safety" in io.said[0][0]
    run(s, clock, 10)
    assert len(io.said) == 1                          # no nagging
    run(s, clock, 25)
    assert len(io.said) == 2                          # still standing too close after 30 s
    io.dist = 1.5                                     # stepped back far enough
    run(s, clock, 2.5)
    assert not s.snapshot()["active"]
    assert io.events[0]["data"]["active"] is True and io.events[-1]["data"]["active"] is False


def test_bigger_distance_while_moving_and_german():
    io, clock = IO(), Clock()
    io.mov, io.dist, io.lang_ = True, 1.6, "de"
    s = sp.Space(io, clock)
    run(s, clock, 1.5)
    assert s.snapshot()["active"] and s.snapshot()["keep_m"] == 2.0
    assert io.said[0][1] == "de" and "zwei Meter" in io.said[0][0]
    io.mov = False                                    # standing again: 1.6 m is fine now
    run(s, clock, 2.5)
    assert not s.snapshot()["active"]


def test_just_inside_the_margin_stays_on_and_off_switch_works():
    io, clock = IO(), Clock()
    s = sp.Space(io, clock)
    io.dist = 0.8
    run(s, clock, 1.5)
    io.dist = 1.1                                     # within limit + 0.3 m margin: no flicker
    run(s, clock, 3)
    assert s.snapshot()["active"]
    io.s["space_enabled"] = False
    run(s, clock, 0.5)
    assert not s.snapshot()["active"] and not s.snapshot()["enabled"]


def test_settings_validation(tmp_path):
    from app.services import settings_service as ss
    p = str(tmp_path / "s.json")
    out = ss.clean({"space_standing_m": "1.5", "space_moving_m": 3})
    assert out == {"space_standing_m": 1.5, "space_moving_m": 3.0}
    import pytest
    with pytest.raises(ValueError):
        ss.clean({"space_moving_m": 9})
    assert ss.load(p)["space_enabled"] is True


def test_handshake_invitation_pauses_the_reminder_only_while_standing():
    io, clock = IO(), Clock()
    io.contact_now = False
    io.contact = lambda: io.contact_now
    s = sp.Space(io, clock)
    io.dist = 0.4
    run(s, clock, 1.5)
    assert s.snapshot()["active"] and len(io.said) == 1
    io.contact_now = True                             # G1 offers its hand
    run(s, clock, 0.5)
    assert not s.snapshot()["active"] and s.snapshot()["contact"]
    io.contact_now = False
    run(s, clock, 15)                                 # handshake time: no reminder
    assert not s.snapshot()["active"] and len(io.said) == 1
    run(s, clock, 7)                                  # 20 s later, still standing that close
    assert s.snapshot()["active"]
    io.contact_now, io.mov, io.dist = True, True, 1.0   # moving: the distance always counts
    run(s, clock, 1.5)
    assert s.snapshot()["active"] and not s.snapshot()["contact"]


def test_new_visitor_is_greeted_first():
    io, clock = IO(), Clock()
    io.pending = True
    io.greeting_first = lambda: io.pending
    s = sp.Space(io, clock)
    io.dist = 0.6                                     # walks straight up to G1
    run(s, clock, 3)
    assert not s.snapshot()["active"] and io.said == []    # hello first, no reminder yet
    io.pending = False                                # greeting said
    run(s, clock, 1.5)
    assert s.snapshot()["active"] and len(io.said) == 1


def test_reminder_comes_anyway_when_the_greeting_does_not_come():
    io, clock = IO(), Clock()
    io.greeting_first = lambda: True                  # greeter says "about to greet" forever
    s = sp.Space(io, clock)
    io.dist = 0.6
    run(s, clock, 5)
    assert not s.snapshot()["active"]
    run(s, clock, 6)                                  # waited > 8 s: remind anyway
    assert s.snapshot()["active"] and len(io.said) == 1


def test_orange_head_light_only_while_too_close():
    io, clock = IO(), Clock()
    io.lights = []
    io.light = io.lights.append
    s = sp.Space(io, clock)
    io.dist = 2.0
    run(s, clock, 3)
    assert io.lights == []
    io.dist = 0.6
    run(s, clock, 3)
    assert io.lights and set(io.lights) == {"attention"}
    n = len(io.lights)
    io.dist = 2.5
    run(s, clock, 5)
    assert len(io.lights) == n                        # bridge falls back by itself (ttl)
