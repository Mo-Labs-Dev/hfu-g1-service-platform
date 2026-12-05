import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import dance_video_service as dvs   # noqa: E402

# real output of `g1dance run` + `render` on the Thor (5 Dec 2026)
REAL = """
  components    detector=mediapipe estimator=mediapipe hand_estimator=mediapipe retargeter=builtin controller=humanoid_gpt
  reference     coverage=1.000 ik_p95=0.157 collisions=245
  stage                        corr     sd
  source -> reference         0.751  0.000
  reference -> policy         0.718  0.102
  end to end                  0.507  0.188
  stability            surv@5s   dof_err  link_err    slip
  nominal                0.222     0.428     0.120   0.934
  randomised             0.333   180.037     0.116   0.989
render -> /home/ubuntu/g1-dance-sim/runs/v1/dance_full.mp4   from frame 0, 598 steps, no fall, anchored
"""


def test_metrics_from_real_output():
    m = dvs.parse_metrics(REAL)
    assert m == {"coverage": 1.0, "collisions": 245, "follow": 0.507, "stability": 0.222,
                 "render": "/home/ubuntu/g1-dance-sim/runs/v1/dance_full.mp4"}


@pytest.fixture
def sim(tmp_path, monkeypatch):
    sd = tmp_path / "g1-dance-sim"
    (sd / ".venv" / "bin").mkdir(parents=True)
    (sd / ".venv" / "bin" / "g1dance").write_text("")
    (sd / "pipelines").mkdir()
    (sd / "pipelines" / "zeroshot.yaml").write_text("")
    monkeypatch.setattr(dvs, "SIM_DIR", str(sd))
    monkeypatch.setattr(dvs, "LIB_FILE", str(tmp_path / "lib.json"))
    monkeypatch.setattr(dvs, "VID_DIR", str(tmp_path / "vids"))
    return sd


def test_job_makes_a_library_video(sim, monkeypatch):
    rendered = sim / "runs" / "dance_full.mp4"
    rendered.parent.mkdir()
    rendered.write_bytes(b"MP4")
    calls = []

    def fake_cmd(self, args, step):
        calls.append(args[1] if args[1] in ("run", "render") else "trim")
        return REAL.replace("/home/ubuntu/g1-dance-sim/runs/v1/dance_full.mp4", str(rendered))
    monkeypatch.setattr(dvs.Jobs, "_cmd", fake_cmd)
    monkeypatch.setattr(dvs.Jobs, "_to_h264", lambda self, a, b: False)
    jobs = []
    j = dvs.Jobs()
    st = j.start("Hip hop", 0, 99, data=b"video", filename="a.mp4", source="Mixkit 415", spawn=jobs.append)
    assert st["state"] == "queued"
    with pytest.raises(PermissionError):
        j.start("again", 0, 5, data=b"x", spawn=jobs.append)        # one job at a time
    jobs[0]()
    assert calls == ["trim", "run", "render"] and j.snapshot()["state"] == "done"
    lib = dvs.library()
    assert len(lib) == 1 and lib[0]["title"] == "Hip hop" and lib[0]["seconds"] == 20.0   # capped
    assert lib[0]["metrics"]["stability"] == 0.222 and lib[0]["anchored"] is True
    vid = lib[0]["id"]
    assert open(dvs.video_path(vid), "rb").read() == b"MP4"
    assert dvs.update(vid, {"in_app": True, "title": "  Hip   hop G1 "})["title"] == "Hip hop G1"
    dvs.delete(vid)
    assert dvs.library() == [] and not os.path.exists(dvs.video_path(vid))


def test_failures_are_reported(sim, monkeypatch):
    def boom(self, args, step):
        raise RuntimeError("finding the dancer failed: no person")
    monkeypatch.setattr(dvs.Jobs, "_cmd", boom)
    jobs = []
    j = dvs.Jobs()
    j.start("x", 0, 5, data=b"v", filename="a.mp4", spawn=jobs.append)
    jobs[0]()
    assert j.snapshot()["state"] == "failed" and "no person" in j.snapshot()["error"]
    assert dvs.library() == []


def test_input_checks(sim, tmp_path, monkeypatch):
    j = dvs.Jobs()
    with pytest.raises(ValueError):
        j.start("x", 0, 5, url="file:///etc/passwd", spawn=lambda f: None)
    with pytest.raises(ValueError):
        j.start("x", 0, 5, spawn=lambda f: None)
    with pytest.raises(ValueError):
        dvs.video_path("../../etc")
    monkeypatch.setattr(dvs, "SIM_DIR", str(tmp_path / "missing"))
    with pytest.raises(RuntimeError, match="not installed"):
        dvs.Jobs().start("x", 0, 5, data=b"v", spawn=lambda f: None)
