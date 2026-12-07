import os
import types

import pytest

from app.services import map_choice_service as mc


@pytest.fixture
def iso(tmp_path, monkeypatch):
    maps = tmp_path / "maps"
    (maps / "nav2d_session_06_glim_inside").mkdir(parents=True)
    (maps / "nav2d_session_06_glim_inside" / "map.pgm").write_text("P5")
    (maps / "active").symlink_to("nav2d_session_06_glim_inside")
    monkeypatch.setattr(mc, "MAPS_DIR", str(maps))
    monkeypatch.setattr(mc, "NOTES_FILE", str(tmp_path / "notes.json"))
    monkeypatch.setattr(mc, "PREVIEW_DIR", str(tmp_path / "prev"))
    return tmp_path


def fake_docker(out):
    def run(args, timeout=8.0):
        return types.SimpleNamespace(stdout=out, returncode=0)
    return run


def test_overview_lists_robot_maps_with_notes(iso):
    run = fake_docker("nav2d_session03\nnav2d_session_06_glim_inside\nnav2d_session_07_x\nbad name\n")
    o = mc.overview(run)
    assert o["active"] == "nav2d_session_06_glim_inside"
    names = [m["name"] for m in o["maps"]]
    assert names[0] == "nav2d_session_06_glim_inside" and set(names) == {
        "nav2d_session03", "nav2d_session_06_glim_inside", "nav2d_session_07_x"}
    first = o["maps"][0]
    assert first["active"] and first["recommended"] and "Recommended" in first["note"]


def test_notes_edit_and_only_one_recommended(iso):
    mc.save_note("nav2d_session_07_x", {"title": "Session 07", "note": "new test map", "recommended": True})
    assert mc.note_for("nav2d_session_07_x")["recommended"]
    assert not mc.note_for("nav2d_session_06_glim_inside")["recommended"]   # default recommendation moved
    with pytest.raises(ValueError):
        mc.save_note("../etc", {"note": "x"})


def test_switch_checks_and_runs_detached_script(iso, tmp_path):
    started = []
    log = tmp_path / "switch.log"
    sw = mc.Switcher(log_path=str(log), spawn=lambda n: started.append(n) or 999999)
    with pytest.raises(ValueError):
        sw.start("nav2d_session_06_glim_inside")                 # already in use
    with pytest.raises(RuntimeError):
        sw.start("nav2d_session03", busy_reason=lambda: "A show / mission is running - stop it first.")
    assert started == []
    sw.start("nav2d_session03", busy_reason=lambda: None)
    assert started == ["nav2d_session03"]
    log.write_text("=== 1/4 ...\n  \x1b[0;32m✔\x1b[0m copied\nMAP SWITCH DONE: nav2d_session03\n")
    st = sw.status()
    assert st["state"] == "done" and st["log"][1] == "  ✔ copied"
    log.write_text("  ✘ no map\n")
    assert sw.status()["state"] == "failed"
