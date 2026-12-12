"use client";

// Study → Scripts & settings: "Machines & body language".
// Per station: photos of its machine (photo 1 = main photo) and its parts, marked by dragging a box on the
// main photo. G1 finds the machine with its head camera and points at it / at a part while explaining.
// In the texts: [P] = point at the machine, [P:water tank] = at a part, [G:invite] / [G:open] = gesture.

import { useCallback, useEffect, useRef, useState } from "react";
import { apiBase, getJson, postJson } from "@/lib/g1api";

type Part = { name: string; box: [number, number, number, number] };
type Found = { found: boolean; reason?: string; yaw?: number; pitch?: number; inliers?: number; parts?: { name: string; yaw: number; pitch: number }[] };
type Machine = { station: string; name: string; refs: { w: number; h: number; features: number }[]; parts: Part[]; ready: boolean; last: Found | null };
type Settings = { point_machine: boolean; gestures_explain: boolean; gestures_questions: boolean; cam_pitch_deg: number; min_inliers: number; part_spread: number };
type Overview = { settings: Settings; stations: Record<string, Machine> };

const input = "w-full rounded border border-[#c6ccd1] px-2.5 py-1.5 text-[13px] text-[#292f33] outline-none focus:border-[#009b77]";
const card = "rounded-lg border border-[#d8dde1] bg-white p-5";
const h2 = "text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]";
const lbl = "text-[12px] font-semibold text-[#566373]";
const btn = "rounded border border-[#c6ccd1] bg-white px-3 py-1.5 text-[12px] font-semibold text-[#36414b] disabled:opacity-40";
const COLORS = ["#ff9f1c", "#2ec4b6", "#e71d36", "#5f6caf", "#8ac926", "#ff595e", "#1982c4", "#6a4c93"];

function PartEditor({ src, parts, onAdd, onRemove, disabled }: {
  src: string; parts: Part[]; onAdd: (box: Part["box"]) => void; onRemove: (i: number) => void; disabled: boolean;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [drag, setDrag] = useState<{ x0: number; y0: number; x1: number; y1: number } | null>(null);
  const rel = (e: React.PointerEvent) => {
    const r = ref.current!.getBoundingClientRect();
    return { x: Math.max(0, Math.min(1, (e.clientX - r.left) / r.width)), y: Math.max(0, Math.min(1, (e.clientY - r.top) / r.height)) };
  };
  const box = drag && [Math.min(drag.x0, drag.x1), Math.min(drag.y0, drag.y1), Math.abs(drag.x1 - drag.x0), Math.abs(drag.y1 - drag.y0)] as Part["box"];
  return (
    <div ref={ref} className="relative w-full max-w-[460px] cursor-crosshair select-none touch-none overflow-hidden rounded border border-[#d8dde1]"
      onPointerDown={(e) => { if (disabled) return; const p = rel(e); (e.target as Element).setPointerCapture?.(e.pointerId); setDrag({ x0: p.x, y0: p.y, x1: p.x, y1: p.y }); }}
      onPointerMove={(e) => { if (drag) { const p = rel(e); setDrag({ ...drag, x1: p.x, y1: p.y }); } }}
      onPointerUp={() => { if (box && box[2] > 0.02 && box[3] > 0.02) onAdd(box); setDrag(null); }}>
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={src} alt="main photo of the machine" className="pointer-events-none block w-full" draggable={false} />
      {parts.map((p, i) => (
        <div key={i} className="absolute border-2" style={{ left: `${p.box[0] * 100}%`, top: `${p.box[1] * 100}%`, width: `${p.box[2] * 100}%`, height: `${p.box[3] * 100}%`, borderColor: COLORS[i % COLORS.length] }}>
          <span className="absolute -top-5 left-0 whitespace-nowrap rounded px-1 text-[11px] font-bold text-white" style={{ background: COLORS[i % COLORS.length] }}>
            {p.name}
            <button className="ml-1" onPointerDown={(e) => e.stopPropagation()} onClick={() => onRemove(i)} aria-label={`remove ${p.name}`}>×</button>
          </span>
        </div>
      ))}
      {box && <div className="absolute border-2 border-dashed border-[#009b77] bg-[#009b77]/10"
        style={{ left: `${box[0] * 100}%`, top: `${box[1] * 100}%`, width: `${box[2] * 100}%`, height: `${box[3] * 100}%` }} />}
    </div>
  );
}

export default function MachinesCard(props: {
  withPin: (run: (pin: string) => Promise<void>) => Promise<void>;
  flash: (text: string, error?: boolean) => void;
  busy: boolean;
  sessionActive: boolean;
  stations: { id: string; title: string }[];
}) {
  const { withPin, flash, busy, sessionActive, stations } = props;
  const [ov, setOv] = useState<Overview | null>(null);
  const [sid, setSid] = useState(stations[0]?.id ?? "S1");
  const [pending, setPending] = useState<Part["box"] | null>(null);
  const [partName, setPartName] = useState("");
  const [test, setTest] = useState<(Found & { image: string }) | null>(null);
  const [pointPart, setPointPart] = useState("");
  const [stamp, setStamp] = useState(Date.now());

  const load = useCallback(() => { getJson<Overview>("/api/study/objects").then(setOv).catch(() => undefined); }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { setTest(null); setPending(null); setPointPart(""); }, [sid]);

  const m = ov?.stations[sid];
  const s = ov?.settings;
  const save = (url: string, body: object) => withPin(async (pin) => {
    await postJson(url, { pin, ...body });
    load();
    setStamp(Date.now());
  });
  const snap = () => withPin(async (pin) => {
    await postJson(`/api/study/objects/${sid}/snap`, { pin }, 20000);
    load();
    setStamp(Date.now());
    flash("Photo taken with G1's camera.");
  });
  const upload = (file: File | null) => withPin(async (pin) => {
    if (!file) return;
    const f = new FormData();
    f.append("pin", pin);
    f.append("file", file);
    const r = await fetch(`${apiBase()}/api/study/objects/${sid}/photo`, { method: "POST", body: f });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
    load();
    setStamp(Date.now());
    flash("Photo added.");
  });
  const setParts = (parts: Part[]) => save(`/api/study/objects/${sid}/info`, { parts });
  const addPart = () => {
    if (!pending || !m || !partName.trim()) return;
    void setParts([...m.parts, { name: partName.trim(), box: pending }]);
    setPending(null);
    setPartName("");
  };
  const runTest = () => withPin(async (pin) => { setTest(await postJson(`/api/study/objects/${sid}/test`, { pin }, 20000)); load(); });
  const pointTest = () => withPin(async (pin) => {
    const r = await postJson<{ yaw: number; pitch: number; what: string }>(`/api/study/objects/${sid}/point_test`, { pin, part: pointPart }, 20000);
    flash(`G1 points at the ${r.what}: ${r.yaw > 0 ? "+" : ""}${r.yaw.toFixed(0)}° / ${r.pitch > 0 ? "+" : ""}${r.pitch.toFixed(0)}°`);
  });
  const gestureTest = (name: string) => withPin(async (pin) => {
    await postJson("/api/study/body/gesture_test", { pin, name, seconds: name === "talk" ? 6 : 3 }, 10000);
    flash(`G1 plays the ${name} gesture.`);
  });
  const setting = (k: keyof Settings, v: boolean | number) => save("/api/study/objects/settings", { settings: { [k]: v } });

  if (!ov || !m || !s) return null;
  return (
    <section className={card}>
      <div className="flex flex-wrap items-center gap-3">
        <h2 className={h2}>Machines &amp; body language</h2>
        <span className="text-[12px] text-[#657078]">G1 finds the machine with its head camera and points at it and its parts while explaining.</span>
      </div>

      <div className="mt-3 flex flex-wrap gap-1.5">
        {stations.map((x) => {
          const mm = ov.stations[x.id];
          return (
            <button key={x.id} onClick={() => setSid(x.id)}
              className={`rounded-full px-3 py-1 text-[12px] font-bold ${sid === x.id ? "bg-[#009b77] text-white" : "border border-[#c6ccd1] bg-white text-[#36414b]"}`}>
              {x.id} {mm?.ready ? "●" : "○"} <span className="font-normal">{mm?.name || x.title}</span>
            </button>
          );
        })}
      </div>

      <div className="mt-4 grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div>
          <label className={lbl}>Machine name (for you)
            <input className={`${input} mt-1`} defaultValue={m.name} key={`${sid}-name`} placeholder="e.g. Coffee machine"
              onBlur={(e) => e.target.value !== m.name && void save(`/api/study/objects/${sid}/info`, { name: e.target.value })} />
          </label>
          <div className={`${lbl} mt-3`}>Photos ({m.refs.length}/3) – photo 1 is the main photo for the parts</div>
          <div className="mt-2 flex flex-wrap gap-2">
            {m.refs.map((_, i) => (
              <div key={`${i}-${stamp}`} className="relative">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`${apiBase()}/api/study/objects/${sid}/ref/${i}.jpg?t=${stamp}`} alt={`photo ${i + 1}`} className="h-16 w-20 rounded border border-[#d8dde1] object-cover" />
                <span className="absolute bottom-0.5 left-1 text-[10px] font-bold text-white drop-shadow">{i + 1}</span>
                <button onClick={() => void save(`/api/study/objects/${sid}/ref/${i}/remove`, {})} disabled={busy}
                  className="absolute -right-1.5 -top-1.5 h-5 w-5 rounded-full bg-[#36414b] text-[11px] font-bold text-white">×</button>
              </div>
            ))}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <button onClick={() => void snap()} disabled={busy || m.refs.length >= 3}
              className="rounded bg-[#009b77] px-3 py-1.5 text-[12px] font-bold text-white disabled:opacity-40">📷 Take photo with G1&apos;s camera</button>
            <label className={`${btn} cursor-pointer ${busy || m.refs.length >= 3 ? "pointer-events-none opacity-40" : ""}`}>
              📁 Upload photo
              <input type="file" accept="image/jpeg,image/png" className="hidden"
                onChange={(e) => { const f = e.target.files?.[0] ?? null; e.target.value = ""; void upload(f); }} />
            </label>
          </div>
          <div className="mt-1 text-[11px] text-[#8a949c]">Tip: take the photos from where G1 stands at this station, the whole front of the machine in the picture.</div>

          <div className="mt-4 rounded border border-[#e0e3e1] bg-[#f7f8f7] p-3 text-[12px] text-[#36414b]">
            <b>In the texts</b> (Scripts): <code>[P]</code> point at the machine · <code>[P:water tank]</code> point at a part ·
            <code> [G:invite]</code> inviting hands · <code>[G:open]</code> open hands. The markers are not spoken.
            Example: <i>“Hier oben ist der Wassertank [P:water tank].”</i>
          </div>
        </div>

        <div>
          {m.refs.length > 0 ? (
            <>
              <div className={lbl}>Parts – drag a box on the main photo, then name it</div>
              <div className="mt-2">
                <PartEditor src={`${apiBase()}/api/study/objects/${sid}/ref/0.jpg?t=${stamp}`} parts={m.parts} disabled={busy}
                  onAdd={(b) => setPending(b)} onRemove={(i) => void setParts(m.parts.filter((_, k) => k !== i))} />
              </div>
              {pending && (
                <div className="mt-2 flex gap-2">
                  <input autoFocus className={input} placeholder="Part name, e.g. water tank" value={partName}
                    onChange={(e) => setPartName(e.target.value)} onKeyDown={(e) => e.key === "Enter" && addPart()} />
                  <button onClick={addPart} disabled={!partName.trim()} className={btn}>Save part</button>
                  <button onClick={() => setPending(null)} className={btn}>Cancel</button>
                </div>
              )}
            </>
          ) : <div className="mt-6 text-[13px] text-[#8a949c]">Add a photo of the machine first.</div>}
        </div>
      </div>

      <div className="mt-5 flex flex-wrap items-center gap-2 border-t border-[#eef0f2] pt-4">
        <button onClick={() => void runTest()} disabled={busy || !m.ready} className={btn}>Test camera now</button>
        <select className="rounded border border-[#c6ccd1] px-2 py-1.5 text-[12px]" value={pointPart} onChange={(e) => setPointPart(e.target.value)}>
          <option value="">whole machine</option>
          {m.parts.map((p) => <option key={p.name} value={p.name}>{p.name}</option>)}
        </select>
        <button onClick={() => void pointTest()} disabled={busy || sessionActive || !m.ready}
          className="rounded bg-[#009b77] px-3 py-1.5 text-[12px] font-bold text-white disabled:opacity-40">Point now (gantry test)</button>
        {m.last && <span className="text-[12px] text-[#566373]">Last: {m.last.found ? `found (${m.last.inliers} matches)` : m.last.reason}</span>}
      </div>
      {test && (
        <div className="mt-3 flex flex-wrap items-start gap-4">
          {/* eslint-disable-next-line @next/next/no-img-element */}
          {test.image && <img src={`data:image/jpeg;base64,${test.image}`} alt="camera test" className="w-[380px] max-w-full rounded border border-[#d8dde1]" />}
          <div className="text-[13px] text-[#292f33]">
            <div className="font-semibold">{test.found ? `Machine found – ${test.inliers} matching points` : `Not found – ${test.reason}`}</div>
            {test.found && <div className="mt-1">Machine at {test.yaw! > 0 ? "+" : ""}{test.yaw?.toFixed(0)}° / {test.pitch! > 0 ? "+" : ""}{test.pitch?.toFixed(0)}°</div>}
            {test.parts?.map((p) => <div key={p.name} className="text-[12px] text-[#566373]">• {p.name}: {p.yaw > 0 ? "+" : ""}{p.yaw.toFixed(0)}° / {p.pitch > 0 ? "+" : ""}{p.pitch.toFixed(0)}°</div>)}
            <div className="mt-1 text-[11px] text-[#8a949c]">+ = G1&apos;s right / up. Fewer than ~15 matches: add another photo or go closer.</div>
          </div>
        </div>
      )}

      <div className="mt-5 grid grid-cols-1 gap-3 border-t border-[#eef0f2] pt-4 md:grid-cols-2">
        <div className="space-y-2">
          <div className={lbl}>Body language</div>
          {([["point_machine", "Point at the machine when G1 starts explaining"],
             ["gestures_explain", "Talking movements with the hands while explaining (E1, E2)"],
             ["gestures_questions", "Inviting gesture when the question window opens, talking hands while answering"]] as const).map(([k, t]) => (
            <label key={k} className="flex items-center gap-2 text-[13px] text-[#292f33]">
              <input type="checkbox" checked={s[k]} disabled={busy} onChange={(e) => void setting(k, e.target.checked)} /> {t}
            </label>
          ))}
          <div className="text-[11px] text-[#8a949c]">The decision texts (levels A–D) never get gestures, so all conditions look the same.</div>
        </div>
        <div className="space-y-2">
          <label className={lbl}>Head camera tilt (°, + = looks up)
            <input type="number" min={-30} max={30} step={1} className={`${input} mt-1 max-w-[140px]`} defaultValue={s.cam_pitch_deg}
              onBlur={(e) => Number(e.target.value) !== s.cam_pitch_deg && void setting("cam_pitch_deg", Number(e.target.value))} />
          </label>
          <label className={lbl}>Show parts bigger (×, 1 = exact)
            <input type="number" min={1} max={2.5} step={0.1} className={`${input} mt-1 max-w-[140px]`} defaultValue={s.part_spread}
              onBlur={(e) => Number(e.target.value) !== s.part_spread && void setting("part_spread", Number(e.target.value))} />
          </label>
          <div className="text-[11px] text-[#8a949c]">From a distance all parts lie close together – this makes the hand move visibly between them.
            Field of view, mirrored and left/right correction are shared with “Pointing at the lab manager”.</div>
          <div className="flex flex-wrap gap-2 pt-1">
            {(["talk", "invite", "open"] as const).map((g) => (
              <button key={g} onClick={() => void gestureTest(g)} disabled={busy || sessionActive} className={btn}>Try “{g}”</button>
            ))}
          </div>
        </div>
      </div>
    </section>
  );
}
