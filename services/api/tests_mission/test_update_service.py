import io, json, sys, tarfile
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.services import update_service as us


@pytest.fixture(autouse=True)
def roots(tmp_path, monkeypatch):
    robot, studio, backup = tmp_path / "g1pilot-main", tmp_path / "studio", tmp_path / "backups"
    robot.mkdir(); studio.mkdir()
    monkeypatch.setattr(us, "ROBOT_ROOT", robot)
    monkeypatch.setattr(us, "STUDIO_ROOT", studio)
    monkeypatch.setattr(us, "BACKUP_DIR", backup)
    (robot / "hfu_nav/nav2").mkdir(parents=True)
    (robot / "hfu_nav/nav2/bridge.py").write_text("old bridge")
    (studio / "services/api/app/services").mkdir(parents=True)
    (studio / "services/api/app/services/x.py").write_text("old x")
    return robot, studio


def tgz(files: dict, links=None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as t:
        for name, content in files.items():
            data = content.encode()
            ti = tarfile.TarInfo(name); ti.size = len(data); ti.mode = 0o755 if name.endswith(".sh") else 0o644
            t.addfile(ti, io.BytesIO(data))
        for name, target in (links or {}).items():
            ti = tarfile.TarInfo(name); ti.type = tarfile.SYMTYPE; ti.linkname = target
            t.addfile(ti)
    return buf.getvalue()


def test_check_lists_new_changed_same_and_restart_hints():
    r = us.check(tgz({"hfu_nav/nav2/bridge.py": "new bridge", "g1_daily/x.sh": "echo",
                      "services/api/app/services/x.py": "old x"}))
    st = {f["path"]: (f["target"], f["state"]) for f in r["files"]}
    assert st == {"hfu_nav/nav2/bridge.py": ("robot", "changed"), "g1_daily/x.sh": ("robot", "new"),
                  "services/api/app/services/x.py": ("studio", "same")}
    assert [h["key"] for h in r["restart"]] == ["nav2"]


@pytest.mark.parametrize("files,links,msg", [
    ({"etc/passwd": "x"}, None, "not in an allowed folder"),
    ({"../evil.py": "x"}, None, "unsafe"),
    ({"hfu_nav/../../evil.py": "x"}, None, "unsafe"),
    ({"/abs/hfu_nav/x.py": "x"}, None, "unsafe"),
    ({"services/api/app/.env": "SECRET=1"}, None, "secret"),
    ({"hfu_nav/maps/a.pcd": "x"}, None, "secret"),
    ({}, {"hfu_nav/link": "/etc/passwd"}, "links"),
])
def test_refused(files, links, msg):
    with pytest.raises(us.UpdateError) as e:
        us.check(tgz(files, links))
    assert msg in str(e.value)


def test_not_a_tar():
    with pytest.raises(us.UpdateError):
        us.check(b"hello")


def test_install_backup_and_undo(roots):
    robot, studio = roots
    r = us.install(tgz({"hfu_nav/nav2/bridge.py": "new bridge", "g1_daily/run.sh": "echo hi"}), "fix.tar.gz")
    assert (robot / "hfu_nav/nav2/bridge.py").read_text() == "new bridge"
    assert (robot / "g1_daily/run.sh").stat().st_mode & 0o111            # scripts executable
    assert r["replaced"] == ["hfu_nav/nav2/bridge.py"] and r["added"] == ["g1_daily/run.sh"]
    h = us.history()
    assert h[0]["id"] == r["id"] and not h[0]["undone"]
    us.undo(r["id"])
    assert (robot / "hfu_nav/nav2/bridge.py").read_text() == "old bridge"
    assert not (robot / "g1_daily/run.sh").exists()
    assert us.history()[0]["undone"]
    with pytest.raises(us.UpdateError):
        us.undo(r["id"])


def test_undo_order_protects_newer_updates(roots, monkeypatch):
    orig = us.time.strftime
    ids = iter(["20261201_100000", "20261201_100001"])
    monkeypatch.setattr(us.time, "strftime", lambda f, *a: next(ids) if f == "%Y%m%d_%H%M%S" else orig(f, *a))
    a = us.install(tgz({"hfu_nav/nav2/bridge.py": "v2"}))
    b = us.install(tgz({"hfu_nav/nav2/bridge.py": "v3"}))
    with pytest.raises(us.UpdateError) as e:
        us.undo(a["id"])
    assert b["id"] in str(e.value)
    us.undo(b["id"])
    us.undo(a["id"])
    assert (roots[0] / "hfu_nav/nav2/bridge.py").read_text() == "old bridge"


def test_real_update_files_are_accepted():
    """The archives sent in this project use these layouts."""
    us.check(tgz({"hfu_nav/autonav/planner.py": "x", "hfu_nav/nav2/config/g1_nav2_params.yaml": "x",
                  "apps/web/app/studio/system/page.tsx": "x", "apps/web/components/studio/MiniMap.tsx": "x",
                  "services/api/tests_mission/test_a.py": "x", "g1_daily/G1_RUNBOOK.md": "x"}))
