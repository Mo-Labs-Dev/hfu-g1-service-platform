"""
Update center - install the .tar.gz updates in Studio instead of the terminal.

  check(data)        what is inside, where it goes, which files are new / changed - nothing written
  install(data)      backup of every file that is replaced -> extract -> history entry
  undo(update_id)    put the backed-up files back, delete files the update added
  history()

Safety rules for an archive (anything else -> refused, nothing written):
  * only regular files and folders, no links / devices, no absolute paths, no ".."
  * only these places:   robot code   g1pilot-main/{hfu_nav,g1_daily,hfu_pick,hfu_telemetry,hfu_audio}/...
                         Studio       hfu-g1-studio/services/api/{app,tests_mission}/...
                                      hfu-g1-studio/apps/web/{app,components,lib}/...
  * never secrets / data: .env*, *.db, *.pcd, *.onnx, PIN / token files, interaction logs, maps
"""
from __future__ import annotations

import fnmatch
import io
import json
import os
import posixpath
import tarfile
import time
from pathlib import Path

ROBOT_ROOT = Path(os.path.expanduser(os.getenv("G1_PILOT_DIR", "~/Documents/Projekte/g1pilot-main")))
STUDIO_ROOT = Path(os.getenv("G1_STUDIO_DIR", str(Path(__file__).resolve().parents[4])))
BACKUP_DIR = Path(os.path.expanduser(os.getenv("G1_BACKUP_DIR", "~/g1_backups")))
MAX_BYTES = 80 * 1024 * 1024

ROBOT_PREFIXES = ("hfu_nav/", "g1_daily/", "hfu_pick/", "hfu_telemetry/", "hfu_audio/")
STUDIO_PREFIXES = ("services/api/app/", "services/api/tests_mission/", "apps/web/app/", "apps/web/components/",
                   "apps/web/lib/")
FORBIDDEN = ("*.env", ".env*", "*/.env*", "*.db", "*.pcd", "*.onnx", "*g1_teleop_pin*", "*g1_bridge_token*",
             "*interaction_log.jsonl", "*/maps/*", "*/__pycache__/*", "*.pyc")


class UpdateError(Exception):
    pass


def _target(name: str) -> tuple[str, Path]:
    if name.startswith(ROBOT_PREFIXES):
        return "robot", ROBOT_ROOT
    if name.startswith(STUDIO_PREFIXES):
        return "studio", STUDIO_ROOT
    raise UpdateError(f"'{name}' is not in an allowed folder")


def _members(data: bytes) -> list[tuple[tarfile.TarInfo, str]]:
    if len(data) > MAX_BYTES:
        raise UpdateError("file too big (max 80 MB)")
    try:
        tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
    except tarfile.TarError as exc:
        raise UpdateError(f"not a .tar.gz archive ({exc})")
    out = []
    for m in tf.getmembers():
        raw = m.name
        if raw.startswith("/") or "\\" in raw or ".." in raw.split("/"):
            raise UpdateError(f"unsafe path: {raw}")
        name = raw[2:] if raw.startswith("./") else raw
        name = posixpath.normpath(name) if name not in ("", ".") else ""
        if not name or name == ".":
            continue
        if name.startswith("..") or name.startswith("/"):
            raise UpdateError(f"unsafe path: {raw}")
        if m.isdir():
            continue
        if not m.isfile():
            raise UpdateError(f"links / special files are not allowed: {m.name}")
        if any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(posixpath.basename(name), p) for p in FORBIDDEN):
            raise UpdateError(f"secret / data file not allowed in an update: {name}")
        _target(name)
        out.append((m, name))
    if not out:
        raise UpdateError("the archive contains no files")
    tf.close()
    return out


def check(data: bytes) -> dict:
    members = _members(data)
    tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
    files = []
    for m, name in members:
        kind, root = _target(name)
        dest = root / name
        new = tf.extractfile(m).read()
        if not dest.exists():
            state = "new"
        else:
            state = "same" if dest.read_bytes() == new else "changed"
        files.append({"path": name, "target": kind, "state": state, "bytes": len(new)})
    return {"files": files, "restart": restart_hints([f["path"] for f in files if f["state"] != "same"]),
            "roots": {"robot": str(ROBOT_ROOT), "studio": str(STUDIO_ROOT)}}


def restart_hints(paths: list[str]) -> list[dict]:
    """What has to be restarted so the update is used (Studio shows buttons for these)."""
    hints = []

    def add(key, text):
        if key not in [h["key"] for h in hints]:
            hints.append({"key": key, "text": text})
    for p in paths:
        if p.startswith("services/api/app/"):
            add("backend", "Studio backend (restarts in 2 s, page reloads)")
        elif p.startswith("apps/web/"):
            add("web", "Website: reload the page (Ctrl+Shift+R)")
        elif p.startswith("hfu_nav/nav2/"):
            add("nav2", "Nav2: Stop Nav2 + Start Nav2")
        elif p.startswith(("hfu_nav/teach_repeat/", "hfu_nav/autonav/", "hfu_nav/localization/")):
            add("guide", "Walking mode: G1 on HOME → Restart walking mode")
        elif p.startswith("hfu_pick/"):
            add("pick", "Point demo service: Start missing services after stopping it")
        elif p.startswith(("hfu_telemetry/", "hfu_audio/")):
            add("services", "Robot services: Stop all + Start all")
    return hints


def install(data: bytes, filename: str = "update.tar.gz") -> dict:
    members = _members(data)
    tf = tarfile.open(fileobj=io.BytesIO(data), mode="r:*")
    uid = time.strftime("%Y%m%d_%H%M%S")
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    backup = BACKUP_DIR / f"update_{uid}.tar.gz"
    added, replaced = [], []
    with tarfile.open(backup, "w:gz") as bt:
        for _m, name in members:
            kind, root = _target(name)
            dest = root / name
            if dest.exists():
                bt.add(str(dest), arcname=f"{kind}/{name}")
                replaced.append(name)
            else:
                added.append(name)
    written = []
    try:
        for m, name in members:
            _kind, root = _target(name)
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            content = tf.extractfile(m).read()
            tmp = dest.with_name(dest.name + ".g1tmp")
            tmp.write_bytes(content)
            mode = 0o755 if (name.endswith(".sh") or m.mode & 0o111) else 0o644
            os.chmod(tmp, mode)
            os.replace(tmp, dest)
            written.append(name)
    except OSError as exc:
        _restore(backup, added=written and [n for n in written if n in added] or [])
        raise UpdateError(f"install failed and was rolled back: {exc}")
    rec = {"id": uid, "t": time.strftime("%Y-%m-%dT%H:%M:%S"), "file": filename[:120], "replaced": replaced,
           "added": added, "backup": str(backup), "undone": False}
    with open(BACKUP_DIR / "updates.jsonl", "a") as f:
        f.write(json.dumps(rec) + "\n")
    return {**rec, "restart": restart_hints(replaced + added)}


def _restore(backup: Path, added: list[str]) -> None:
    with tarfile.open(backup, "r:gz") as bt:
        for m in bt.getmembers():
            if not m.isfile():
                continue
            kind, _, name = m.name.partition("/")
            root = ROBOT_ROOT if kind == "robot" else STUDIO_ROOT
            dest = root / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(bt.extractfile(m).read())
            os.chmod(dest, m.mode & 0o777 or 0o644)
    for name in added:
        _kind, root = _target(name)
        try:
            (root / name).unlink()
        except FileNotFoundError:
            pass


def history(limit: int = 30) -> list[dict]:
    path = BACKUP_DIR / "updates.jsonl"
    try:
        lines = path.read_text().splitlines()
    except OSError:
        return []
    recs = {}
    for line in lines:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("undo_of"):
            if r["undo_of"] in recs:
                recs[r["undo_of"]]["undone"] = True
            continue
        recs[r["id"]] = r
    return list(reversed(list(recs.values())))[:limit]


def undo(uid: str) -> dict:
    rec = next((r for r in history(1000) if r["id"] == uid), None)
    if rec is None:
        raise UpdateError("unknown update")
    if rec.get("undone"):
        raise UpdateError("already undone")
    newer = [r for r in history(1000) if r["id"] > uid and not r.get("undone")
             and set(r["replaced"] + r["added"]) & set(rec["replaced"] + rec["added"])]
    if newer:
        raise UpdateError(f"undo the newer update {newer[-1]['id']} first (it changed the same files)")
    _restore(Path(rec["backup"]), rec["added"])
    with open(BACKUP_DIR / "updates.jsonl", "a") as f:
        f.write(json.dumps({"undo_of": uid, "t": time.strftime("%Y-%m-%dT%H:%M:%S")}) + "\n")
    return {"undone": uid, "restart": restart_hints(rec["replaced"] + rec["added"])}


# ---------------------------------------------------------------- logs
CONTAINER = os.getenv("G1_CONTAINER", "g1pilot-dev")
LOGS = {
    "guide": ("container", "/tmp/g1_guide.log", "Classic guide / walking"),
    "localizer": ("container", "/tmp/g1_localizer.log", "Map localizer"),
    "fastlio": ("container", "/tmp/g1_fastlio.log", "FAST-LIO"),
    "livox": ("container", "/tmp/g1_livox.log", "LiDAR driver"),
    "nav2": ("container", "/tmp/g1_nav2.log", "Nav2"),
    "nav2_bridge": ("container", "/tmp/g1_nav2_bridge.log", "Nav2 bridge"),
    "teleop": ("container", "/tmp/g1_teleop.log", "Teleop server"),
    "voice": ("container", "/tmp/g1_voice.log", "Voice bridge"),
    "camera": ("container", "/tmp/g1_camera.log", "Camera bridge"),
    "vision": ("container", "/tmp/g1_vision.log", "Vision"),
    "telemetry": ("container", "/tmp/g1_telemetry.log", "Telemetry"),
    "pick": ("container", "/tmp/g1_pick.log", "Point demo"),
    "backend": ("host", "~/g1_logs/backend.log", "Studio backend"),
    "web": ("host", "~/g1_logs/web.log", "Studio website"),
    "autostart": ("host", "~/g1_logs/autostart.log", "Autostart"),
}


def read_log(name: str, lines: int = 150) -> str:
    import subprocess
    if name not in LOGS:
        raise UpdateError("unknown log")
    where, path, _ = LOGS[name]
    lines = max(10, min(int(lines), 1000))
    if where == "host":
        try:
            with open(os.path.expanduser(path), errors="replace") as f:
                return "".join(f.readlines()[-lines:])
        except OSError:
            return "(no log file yet)"
    try:
        p = subprocess.run(["docker", "exec", CONTAINER, "tail", "-n", str(lines), path],
                           capture_output=True, text=True, timeout=8, errors="replace")
        return p.stdout or p.stderr or "(empty)"
    except Exception as exc:
        return f"(could not read: {exc})"
