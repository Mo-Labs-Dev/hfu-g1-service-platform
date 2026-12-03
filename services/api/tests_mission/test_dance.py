import json
import socket
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import dance_service as ds    # noqa: E402
from app.services import show_service            # noqa: E402
from app.services.teleop_session import MiniWS   # noqa: E402


class IO:
    def __init__(self):
        self.ok, self.why, self.show, self.close_m, self.danger_why = True, "", True, None, ""
        self.played, self.arms, self.cmds, self.log = [], [], [], []
        self.opened = self.closed = self.stopped = 0
        self.muted = 0.0
        self.music_s = 60.0
        self.t = 0.0
        self.on_arm = None
        self.fail_open = None

    def may_move(self, by_show=False): return self.ok, self.why
    def show_allowed(self): return self.show
    def person_close(self): return self.close_m

    def open(self):
        if self.fail_open:
            raise PermissionError(self.fail_open)
        self.opened += 1

    def close(self): self.closed += 1
    def play(self, m): self.played.append(m); return self.music_s
    def stop_music(self): self.stopped += 1
    def mute(self, s): self.muted = s
    def danger(self): return self.danger_why

    def move(self, x, y, yaw):
        self.cmds.append((round(self.t, 1), x, y, yaw))

    def arm(self, name, should_stop):
        self.arms.append(name)
        self.log.append(name)
        self.t += 4.0
        if self.on_arm:
            self.on_arm(len(self.arms))
        return "done"


def make():
    io = IO()
    jobs = []
    d = ds.Dancer(io, clock=lambda: io.t, sleep=lambda s: setattr(io, "t", io.t + s), spawn=jobs.append)
    return d, io, jobs


def test_dance_mixes_legs_and_arms_and_cleans_up():
    d, io, jobs = make()
    d.start("party")
    assert io.played == ["party_beat"] and io.opened == 1 and io.muted >= 60
    jobs[0]()
    moving = [c for c in io.cmds if c[1:] != (0, 0, 0)]
    assert any(c[2] != 0 for c in moving)                 # side steps
    assert any(c[3] != 0 for c in moving)                 # wiggle / turns
    assert io.arms[:2] == ["clap", "high_wave"]
    assert io.cmds[-1][1:] == (0, 0, 0) and io.closed == 1   # legs stopped, walking control given back
    assert d.snapshot()["state"] == "done"


def test_left_right_moves_cancel_out():
    for name, prof in ds.LEG_MOVES.items():
        y = sum(t * v for t, _, v, _ in prof)
        assert abs(y) < 1e-6, name                        # side steps come back
    yaw = sum(t * w for t, _, _, w in ds.LEG_MOVES["turn_left"] + ds.LEG_MOVES["turn_right"])
    assert abs(yaw) < 1e-6


def test_safety_checks_before_start():
    d, io, _ = make()
    io.show = False
    with pytest.raises(PermissionError, match="Robot Show"):
        d.start("party")
    io.show, io.close_m = True, 1.2
    with pytest.raises(PermissionError, match="1.5 m"):
        d.start("party")
    io.close_m, io.ok, io.why = None, False, "the E-stop is active"
    with pytest.raises(PermissionError, match="E-stop"):
        d.start("party")
    io.ok, io.fail_open = True, "someone is using the joystick"
    with pytest.raises(PermissionError, match="joystick"):
        d.start("party")
    assert io.played == [] and d.snapshot()["state"] == "failed"


def test_danger_while_stepping_stops_legs_and_music():
    d, io, jobs = make()
    d.start("party")                                      # starts with side steps
    real_move = io.move

    def move(x, y, yaw):
        real_move(x, y, yaw)
        if y != 0 and len(io.cmds) > 2:
            io.danger_why = "someone came too close (0.8 m)"
    io.move = move
    jobs[0]()
    st = d.snapshot()
    assert st["state"] == "stopped" and "too close" in st["message"]
    assert io.stopped == 1 and io.closed == 1 and io.cmds[-1][1:] == (0, 0, 0)


def test_stop_button():
    d, io, jobs = make()
    d.start("heart")                                      # starts with an arm move
    io.on_arm = lambda n: d.stop() if n == 1 else None
    jobs[0]()
    assert io.arms == ["heart"] and io.stopped == 1 and io.closed == 1
    assert d.snapshot()["state"] == "stopped"


def test_own_dances_validated(tmp_path):
    f = str(tmp_path / "d.json")
    saved = ds.save_custom([{"name": "my-dance", "title_en": "Mine", "music": "party_beat",
                             "moves": ["clap", "laser", "spin", "heart"]}], f)
    assert saved[0]["moves"] == ["clap", "spin", "heart"] and ds.load_custom(f)[0]["name"] == "my-dance"
    for bad in ([{"name": "party", "music": "x", "moves": ["clap"]}],
                [{"name": "ok", "music": "../x", "moves": ["clap"]}],
                [{"name": "ok", "music": "x", "moves": []}]):
        with pytest.raises(ValueError):
            ds.save_custom(bad, f)


def test_dance_is_a_show_block():
    assert show_service.clean_step({"type": "dance", "dance": "party"}) == {"type": "dance", "dance": "party"}


# ---------------------------------------------------------------- built-in websocket client
def test_mini_websocket_against_a_raw_server():
    srv = socket.socket()
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    port = srv.getsockname()[1]
    got = {}

    def server():
        c, _ = srv.accept()
        req = b""
        while b"\r\n\r\n" not in req:
            req += c.recv(1024)
        got["req"] = req.decode()
        c.sendall(b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n")
        msg = json.dumps({"type": "status", "estop": False}).encode()
        c.sendall(bytes([0x81, len(msg)]) + msg)           # server -> client, not masked
        h = c.recv(2)
        n = h[1] & 0x7F
        mask = c.recv(4)
        data = bytes(b ^ mask[i % 4] for i, b in enumerate(c.recv(n)))
        got["cmd"] = json.loads(data)
        c.close()

    t = threading.Thread(target=server)
    t.start()
    ws = MiniWS(f"ws://127.0.0.1:{port}/api/teleop/ws?token=abc")
    assert json.loads(ws.recv())["type"] == "status"
    ws.send_json({"type": "cmd", "x": 0, "y": 1, "yaw": 0})
    t.join(3)
    assert "GET /api/teleop/ws?token=abc" in got["req"] and got["cmd"]["y"] == 1
    srv.close()
