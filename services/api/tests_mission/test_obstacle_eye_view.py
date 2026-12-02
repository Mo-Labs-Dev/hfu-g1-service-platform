import json, sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import obstacle_diag as od


def test_camera_verdict_is_merged_into_the_stop(tmp_path):
    f = tmp_path / "obstacles.jsonl"
    stop = {"t": "2026-12-02T15:50:00", "route": "goto:test", "points": [[0.8, 0.0, 0.9, 1]] * 20, "path": [],
            "params": {}, "n_hit": 20}
    eye = {"t": "2026-12-02T15:50:01", "route": "goto:test", "eye": {"kind": "object", "label": "chair",
                                                                     "photo": "20261202_155001_ab12.jpg"}}
    f.write_text("\n".join(json.dumps(r) for r in (stop, eye, stop)) + "\n")
    recs = od.load(path=str(f))
    assert len(recs) == 2 and recs[0]["eye"]["label"] == "chair" and "eye" not in recs[1]
    s = od.summary(path=str(f))
    assert s["stops"] == 2 and s["seen"] == {"object": 1, "no camera": 1}


def test_photo_names_are_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(od, "PHOTO_DIR", str(tmp_path))
    (tmp_path / "20261202_155001_ab12.jpg").write_bytes(b"x")
    assert od.photo_path("20261202_155001_ab12.jpg").endswith(".jpg")
    for bad in ("../users.json", "20261202_155001_ab12.jpg/../x", "x.jpg", "20261202_155001_zzzz.jpg"):
        with pytest.raises(KeyError):
            od.photo_path(bad)
