"""Dance from video (simulation only): a human dance clip -> G1 dancing in MuJoCo, as a video.

Uses the g1-dance project (github.com/supat-roong/g1-dance, MIT) installed in ~/g1-dance-sim:
  clip (upload or http(s) link) -> trim (start, length) -> g1dance run (zeroshot pipeline:
  MediaPipe pose -> built-in IK -> pretrained Humanoid-GPT tracker in MuJoCo) -> g1dance render
The real robot never moves. One job at a time, at low CPU priority (nice), so G1's own
services on the Thor keep priority. Results: data/dance_videos/<id>.mp4 + data/dance_videos.json.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request
import uuid

_DATA = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", "data"))
LIB_FILE = os.path.join(_DATA, "dance_videos.json")
VID_DIR = os.path.join(_DATA, "dance_videos")
SIM_DIR = os.path.expanduser(os.getenv("G1_DANCE_SIM_DIR", "~/g1-dance-sim"))
MAX_BYTES = 200 * 1024 * 1024
MAX_SECONDS = 20.0
JOB_TIMEOUT_S = 60 * 60

_TRIM = r'''
import sys, cv2
src, dst, start, length = sys.argv[1], sys.argv[2], float(sys.argv[3]), float(sys.argv[4])
cap = cv2.VideoCapture(src)
fps = cap.get(cv2.CAP_PROP_FPS) or 30.0
w, h = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
if w <= 0 or h <= 0:
    sys.exit("not a readable video")
cap.set(cv2.CAP_PROP_POS_MSEC, start * 1000.0)
out = cv2.VideoWriter(dst, cv2.VideoWriter_fourcc(*"mp4v"), fps, (w, h))
n = 0
while n < int(fps * length):
    ok, f = cap.read()
    if not ok:
        break
    out.write(f); n += 1
out.release()
if n < fps:
    sys.exit("less than 1 s of video at that start time")
print(f"{n} frames {fps:.0f} fps {w}x{h}")
'''


# ---------------------------------------------------------------- library
def _load() -> list[dict]:
    try:
        with open(LIB_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, list) else []
    except (OSError, ValueError):
        return []


def _save(items: list[dict]) -> None:
    os.makedirs(_DATA, exist_ok=True)
    tmp = LIB_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(items, f, indent=2, ensure_ascii=False)
    os.replace(tmp, LIB_FILE)


def library() -> list[dict]:
    return [d for d in _load() if os.path.exists(video_path(d["id"]))]


def video_path(vid: str) -> str:
    if not re.fullmatch(r"[a-f0-9]{10}", vid or ""):
        raise ValueError("bad id")
    return os.path.join(VID_DIR, f"{vid}.mp4")


def update(vid: str, change: dict) -> dict:
    items = _load()
    for d in items:
        if d["id"] == vid:
            if "title" in change:
                d["title"] = " ".join(str(change["title"]).split())[:60] or d["title"]
            if "in_app" in change:
                d["in_app"] = bool(change["in_app"])
            _save(items)
            return d
    raise KeyError(vid)


def delete(vid: str) -> None:
    items = [d for d in _load() if d["id"] != vid]
    _save(items)
    try:
        os.remove(video_path(vid))
    except OSError:
        pass


# ---------------------------------------------------------------- metrics from the g1dance output
def parse_metrics(text: str) -> dict:
    m: dict = {}
    r = re.search(r"coverage=([\d.]+)", text)
    if r:
        m["coverage"] = float(r.group(1))
    r = re.search(r"collisions=(\d+)", text)
    if r:
        m["collisions"] = int(r.group(1))
    r = re.search(r"end to end\s+([\d.]+)", text)
    if r:
        m["follow"] = float(r.group(1))                 # how much of the dance comes through
    r = re.search(r"nominal\s+([\d.]+)", text)
    if r:
        m["stability"] = float(r.group(1))              # survives 5 s in the physics test
    r = re.search(r"render -> (\S+\.mp4)", text)
    if r:
        m["render"] = r.group(1)
    return m


# ---------------------------------------------------------------- jobs
class Jobs:
    def __init__(self):
        self.lock = threading.Lock()
        self.job: dict | None = None
        self._proc: subprocess.Popen | None = None

    def installed(self) -> str:
        """'' when g1-dance is ready, else what is missing."""
        if not os.path.isfile(os.path.join(SIM_DIR, ".venv", "bin", "g1dance")):
            return f"g1-dance is not installed in {SIM_DIR}"
        if not os.path.isfile(os.path.join(SIM_DIR, "pipelines", "zeroshot.yaml")):
            return "g1-dance has no pipelines/zeroshot.yaml"
        return ""

    def snapshot(self) -> dict | None:
        with self.lock:
            return dict(self.job) if self.job else None

    def busy(self) -> bool:
        j = self.snapshot()
        return bool(j and j["state"] in ("queued", "downloading", "trimming", "processing", "rendering"))

    def _set(self, **kw) -> None:
        with self.lock:
            if self.job:
                self.job.update(kw)

    def start(self, title: str, start_s: float, length_s: float, *, url: str = "", data: bytes = b"",
              filename: str = "", source: str = "", spawn=None) -> dict:
        why = self.installed()
        if why:
            raise RuntimeError(why)
        if self.busy():
            raise PermissionError("another dance video is being made - wait until it is finished")
        if url and not re.match(r"^https?://", url):
            raise ValueError("the link must start with http:// or https://")
        if not url and not data:
            raise ValueError("upload a video or give a link")
        if len(data) > MAX_BYTES:
            raise ValueError("video too big (max 200 MB)")
        start_s = max(0.0, float(start_s))
        length_s = min(MAX_SECONDS, max(2.0, float(length_s)))
        vid = uuid.uuid4().hex[:10]
        with self.lock:
            self.job = {"id": vid, "title": " ".join(title.split())[:60] or "G1 dance", "state": "queued",
                        "step": "waiting", "started": time.strftime("%Y-%m-%d %H:%M"), "t0": time.time(),
                        "source": source or url or filename, "error": "", "log": ""}
        (spawn or (lambda fn: threading.Thread(target=fn, daemon=True, name="dance-video").start()))(
            lambda: self._run(vid, url, data, filename, start_s, length_s))
        return self.snapshot()

    def cancel(self) -> None:
        p = self._proc
        if p and p.poll() is None:
            p.terminate()
        self._set(state="failed", error="cancelled")

    def _cmd(self, args: list[str], step: str) -> str:
        self._set(step=step)
        env = dict(os.environ, MUJOCO_GL=os.environ.get("MUJOCO_GL", "egl"))
        self._proc = subprocess.Popen(["nice", "-n", "15"] + args, cwd=SIM_DIR, env=env,
                                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            out, _ = self._proc.communicate(timeout=JOB_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            self._proc.kill()
            raise RuntimeError(f"{step} took longer than 1 hour")
        self._set(log=(self.snapshot() or {}).get("log", "")[-3000:] + out[-3000:])
        if self._proc.returncode != 0:
            if (self.snapshot() or {}).get("error") == "cancelled":
                raise RuntimeError("cancelled")
            raise RuntimeError(f"{step} failed: " + " ".join(out.strip().splitlines()[-2:])[:300])
        return out

    def _ffmpeg(self) -> str:
        exe = shutil.which("ffmpeg")
        if exe:
            return exe
        py = os.path.join(SIM_DIR, ".venv", "bin", "python")
        try:
            out = subprocess.run([py, "-c", "import imageio_ffmpeg as m; print(m.get_ffmpeg_exe())"],
                                 capture_output=True, text=True, timeout=30)
            path = out.stdout.strip()
            return path if out.returncode == 0 and os.path.isfile(path) else ""
        except (OSError, subprocess.SubprocessError):
            return ""

    def _to_h264(self, src: str, dst: str) -> bool:
        """Browsers and Android play H.264 MP4 only - convert (False: no ffmpeg, keep the original)."""
        exe = self._ffmpeg()
        if not exe:
            return False
        try:
            r = subprocess.run(["nice", "-n", "15", exe, "-y", "-loglevel", "error", "-i", src, "-c:v", "libx264",
                                "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p", "-movflags", "+faststart",
                                "-an", dst], capture_output=True, text=True, timeout=600)
            return r.returncode == 0 and os.path.getsize(dst) > 0
        except (OSError, subprocess.SubprocessError):
            return False

    def _run(self, vid: str, url: str, data: bytes, filename: str, start_s: float, length_s: float) -> None:
        clips = os.path.join(SIM_DIR, "clips")
        os.makedirs(clips, exist_ok=True)
        raw = os.path.join(clips, f"studio_{vid}_src{os.path.splitext(filename)[1] or '.mp4'}")
        clip = os.path.join(clips, f"studio_{vid}.mp4")
        py = os.path.join(SIM_DIR, ".venv", "bin", "python")
        g1 = os.path.join(SIM_DIR, ".venv", "bin", "g1dance")
        try:
            if url:
                self._set(state="downloading", step="downloading the video")
                req = urllib.request.Request(url, headers={"User-Agent": "RoboStudio/1.0"})
                with urllib.request.urlopen(req, timeout=60) as r, open(raw, "wb") as f:
                    n = 0
                    while chunk := r.read(1 << 20):
                        n += len(chunk)
                        if n > MAX_BYTES:
                            raise RuntimeError("video too big (max 200 MB)")
                        f.write(chunk)
            else:
                with open(raw, "wb") as f:
                    f.write(data)
            self._set(state="trimming")
            self._cmd([py, "-c", _TRIM, raw, clip, str(start_s), str(length_s)], "cutting the clip")
            self._set(state="processing")
            run_out = self._cmd([g1, "run", clip, "--name", f"studio_{vid}", "--exp", "studio",
                                 "--spec", "pipelines/zeroshot.yaml"],
                                "finding the dancer and making G1 dance (takes a few minutes)")
            self._set(state="rendering")
            ren_out = self._cmd([g1, "render", "--name", f"studio_{vid}", "--exp", "studio", "--full"],
                                "rendering the G1 video")
            metrics = parse_metrics(run_out + "\n" + ren_out)
            rendered = metrics.pop("render", "")
            if not rendered or not os.path.isfile(rendered):
                raise RuntimeError("g1dance did not say where the video is")
            os.makedirs(VID_DIR, exist_ok=True)
            self._set(step="making the video playable in browsers and the app")
            if not self._to_h264(rendered, video_path(vid)):
                shutil.copyfile(rendered, video_path(vid))
            job = self.snapshot() or {}
            items = _load()
            items.insert(0, {"id": vid, "title": job.get("title", "G1 dance"), "created": job.get("started"),
                             "source": job.get("source", ""), "seconds": length_s, "metrics": metrics,
                             "in_app": False, "anchored": "anchored" in ren_out})
            _save(items[:100])
            self._set(state="done", step="finished", seconds=round(time.time() - job.get("t0", time.time())))
        except Exception as exc:
            self._set(state="failed", error=str(exc)[:300])
        finally:
            for p in (raw,):
                try:
                    os.remove(p)
                except OSError:
                    pass


_jobs: Jobs | None = None


def jobs() -> Jobs:
    global _jobs
    if _jobs is None:
        _jobs = Jobs()
    return _jobs
