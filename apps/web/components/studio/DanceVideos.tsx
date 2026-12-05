"use client";

// Interaction -> Dance -> "Dance from video": a human dance clip -> G1 dancing in simulation (MuJoCo),
// made by g1-dance on the Thor. The real robot never moves. Finished videos can be shown in the app.

import { useCallback, useEffect, useState } from "react";
import { apiBase } from "@/lib/g1api";

type Metrics = { coverage?: number; follow?: number; stability?: number; collisions?: number };
type Video = { id: string; title: string; created: string; source: string; seconds: number; metrics: Metrics; in_app: boolean; anchored?: boolean };
type Job = { id: string; title: string; state: string; step: string; started: string; t0: number; error: string; seconds?: number };
type Resp = { installed: boolean; why_not: string; job: Job | null; library: Video[] };

const GREEN = "#009b77";
const RUNNING = ["queued", "downloading", "trimming", "processing", "rendering"];
const pct = (v?: number) => (typeof v === "number" ? `${Math.round(v * 100)} %` : "–");

async function req(path: string, init?: RequestInit) {
  const r = await fetch(`${apiBase()}${path}`, { cache: "no-store", ...init });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
  return j;
}

export default function DanceVideos() {
  const [data, setData] = useState<Resp | null>(null);
  const [msg, setMsg] = useState<{ text: string; error?: boolean } | null>(null);
  const [title, setTitle] = useState("");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [start, setStart] = useState(0);
  const [length, setLength] = useState(12);
  const [source, setSource] = useState("");
  const [busy, setBusy] = useState(false);
  const [now, setNow] = useState(Date.now());

  const flash = (text: string, error = false) => {
    setMsg({ text, error });
    setTimeout(() => setMsg(null), 6000);
  };

  const load = useCallback(async () => {
    try {
      setData(await req("/api/dance/videos"));
    } catch {
      /* backend offline */
    }
  }, []);

  const running = !!data?.job && RUNNING.includes(data.job.state);
  useEffect(() => {
    void load();
    const t = setInterval(() => { void load(); setNow(Date.now()); }, running ? 2000 : 10000);
    return () => clearInterval(t);
  }, [load, running]);

  async function make() {
    setBusy(true);
    try {
      const f = new FormData();
      f.append("title", title || "G1 dance");
      f.append("start", String(start));
      f.append("length", String(length));
      f.append("source", source || url || file?.name || "");
      if (file) f.append("file", file);
      else f.append("url", url);
      await req("/api/dance/videos", { method: "POST", body: f });
      flash("Started – G1 is learning the dance in simulation.");
      setFile(null);
      void load();
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    } finally {
      setBusy(false);
    }
  }

  async function change(id: string, body: Record<string, unknown>) {
    try {
      await req(`/api/dance/videos/${id}`, { method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
      void load();
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }

  async function remove(id: string) {
    if (!confirm("Delete this dance video?")) return;
    try {
      await req(`/api/dance/videos/${id}`, { method: "DELETE" });
      void load();
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }

  const job = data?.job;
  const elapsed = job ? Math.max(0, Math.round(now / 1000 - job.t0)) : 0;

  return (
    <section className="rounded-xl border border-[#e0e3e1] bg-white p-5">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-[17px] font-bold text-[#292f33]">🎬 Dance from video</h2>
        <span className="rounded-full bg-[#eef3ff] px-2.5 py-0.5 text-[11px] font-bold text-[#3056b8]">SIMULATION ONLY</span>
      </div>
      <p className="mt-1 text-[12px] text-[#657078]">
        A video of a dancer becomes a video of G1 dancing it in simulation. The real G1 does not move. Takes a few minutes per clip.
      </p>

      {msg && (
        <div className={`mt-3 rounded border px-3 py-2 text-[13px] font-semibold ${msg.error ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`} data-no-translate>
          {msg.text}
        </div>
      )}

      {data && !data.installed ? (
        <p className="mt-3 rounded-lg bg-[#fff6e5] px-4 py-3 text-[13px] text-[#8a5a00]" data-no-translate>{data.why_not}</p>
      ) : (
        <div className="mt-4 grid gap-3 md:grid-cols-6">
          <input className="rounded border border-[#c6ccd1] px-3 py-2 text-[13px] md:col-span-2" placeholder="Title (e.g. Hip hop)"
            value={title} onChange={(e) => setTitle(e.target.value)} />
          <input className="rounded border border-[#c6ccd1] px-3 py-2 text-[13px] md:col-span-4" placeholder="Link to an .mp4 (e.g. a free Mixkit or Pexels clip) – or upload below"
            value={url} onChange={(e) => { setUrl(e.target.value); if (e.target.value) setFile(null); }} />
          <input type="file" accept="video/*" className="text-[13px] md:col-span-2"
            onChange={(e) => { setFile(e.target.files?.[0] ?? null); if (e.target.files?.[0]) setUrl(""); }} />
          <label className="flex items-center gap-2 text-[12px] text-[#566373]">
            Start (s)
            <input type="number" min={0} step={1} value={start} onChange={(e) => setStart(Number(e.target.value))}
              className="w-16 rounded border border-[#c6ccd1] px-2 py-1.5 text-[13px]" />
          </label>
          <label className="flex items-center gap-2 text-[12px] text-[#566373]">
            Length (s)
            <input type="number" min={2} max={20} step={1} value={length} onChange={(e) => setLength(Number(e.target.value))}
              className="w-16 rounded border border-[#c6ccd1] px-2 py-1.5 text-[13px]" />
          </label>
          <input className="rounded border border-[#c6ccd1] px-3 py-2 text-[13px] md:col-span-2" placeholder="Source / license (e.g. Mixkit free license)"
            value={source} onChange={(e) => setSource(e.target.value)} />
          <div className="md:col-span-6 flex flex-wrap items-center gap-3">
            <button disabled={busy || running || (!url && !file)} onClick={() => void make()}
              className="rounded-lg px-5 py-2 text-[14px] font-bold text-white disabled:opacity-40" style={{ background: GREEN }}>
              ▶ Make G1 dance this
            </button>
            <span className="text-[12px] text-[#657078]">
              Best clips: one person, whole body incl. feet, fixed camera, slow to medium moves. Only videos you may use.
            </span>
          </div>
        </div>
      )}

      {job && (
        <div className={`mt-4 rounded-lg border px-4 py-3 ${job.state === "failed" ? "border-[#f0c4c4] bg-[#fdf0f0]" : job.state === "done" ? "border-[#bfe3d6] bg-[#eaf7f2]" : "border-[#c9d7f5] bg-[#f3f6fd]"}`}>
          <div className="flex flex-wrap items-center gap-3 text-[13px]">
            <b data-no-translate>{job.title}</b>
            <span className="text-[#566373]">
              {running ? `⏳ ${job.step}` : job.state === "done" ? "✓ finished" : "✗ failed"}
            </span>
            {running && <span className="text-[#657078]" data-no-translate>{Math.floor(elapsed / 60)}:{String(elapsed % 60).padStart(2, "0")}</span>}
            {running && (
              <button onClick={() => void req("/api/dance/videos/cancel", { method: "POST" }).then(load)}
                className="ml-auto rounded px-3 py-1 text-[12px] font-semibold text-[#b42020] hover:bg-white">Cancel</button>
            )}
          </div>
          {job.error && <div className="mt-1 text-[12px] text-[#a33]" data-no-translate>{job.error}</div>}
        </div>
      )}

      <div className="mt-5 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        {(data?.library ?? []).map((v) => (
          <div key={v.id} className="overflow-hidden rounded-xl border border-[#e0e3e1]">
            <video src={`${apiBase()}/api/dance/videos/${v.id}/video.mp4`} controls loop muted playsInline preload="metadata"
              className="aspect-video w-full bg-black" />
            <div className="p-4">
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1">
                  <div className="text-[15px] font-bold text-[#292f33]" data-no-translate>{v.title}</div>
                  <div className="truncate text-[11px] text-[#8a949c]" data-no-translate>{v.created} · {v.seconds} s · {v.source}</div>
                </div>
                <button onClick={() => void remove(v.id)} className="rounded px-2 py-1 text-[12px] text-[#b42020] hover:bg-[#fdecec]">Delete</button>
              </div>
              <div className="mt-3 grid grid-cols-3 gap-2 text-center">
                <div className="rounded bg-[#f7f8f7] px-2 py-1.5">
                  <div className="text-[15px] font-bold text-[#292f33]">{pct(v.metrics.coverage)}</div>
                  <div className="text-[10px] text-[#657078]">dancer found</div>
                </div>
                <div className="rounded bg-[#f7f8f7] px-2 py-1.5">
                  <div className="text-[15px] font-bold text-[#292f33]">{pct(v.metrics.follow)}</div>
                  <div className="text-[10px] text-[#657078]">follows the dance</div>
                </div>
                <div className="rounded bg-[#f7f8f7] px-2 py-1.5">
                  <div className="text-[15px] font-bold text-[#292f33]">{pct(v.metrics.stability)}</div>
                  <div className="text-[10px] text-[#657078]">stays standing (physics test)</div>
                </div>
              </div>
              {v.anchored && <p className="mt-2 text-[11px] text-[#8a949c]">Preview: G1 is held in place in this video.</p>}
              <label className="mt-3 flex cursor-pointer items-center gap-2 text-[13px] text-[#36414b]">
                <input type="checkbox" checked={v.in_app} onChange={(e) => void change(v.id, { in_app: e.target.checked })}
                  className="h-4 w-4 accent-[#009b77]" />
                Show in the G1 Remote app
              </label>
            </div>
          </div>
        ))}
      </div>
    </section>
  );
}
