"use client";

// Study → "Pointing at the lab manager": reference photos of Herr Bejan, consent, on/off, live test.
// Recognition stays OFF until consent is confirmed. Visitors' faces are only compared live, never stored.

import { useCallback, useEffect, useState } from "react";
import { apiBase, getJson, postJson } from "@/lib/g1api";

type FaceStatus = {
  enabled: boolean; consent_confirmed: boolean; consent_by: string; consent_at: string;
  hfov_deg: number; mirrored: boolean; offset_deg: number; threshold: number;
  refs: number; models: boolean; active: boolean; why: string;
  turn_to_find: boolean; turn_max_deg: number; turn_invert: boolean;
  last: { found: boolean; angle?: number; score?: number; reason?: string; faces?: number } | null; last_t: number;
};
type TestResult = { found: boolean; faces: number; angle?: number; score?: number; would_use: boolean; image: string };

const input = "w-full rounded border border-[#c6ccd1] px-2.5 py-1.5 text-[13px] text-[#292f33] outline-none focus:border-[#009b77]";
const card = "rounded-lg border border-[#d8dde1] bg-white p-5";
const h2 = "text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]";
const lbl = "text-[12px] font-semibold text-[#566373]";
const btn = "rounded border border-[#c6ccd1] bg-white px-3 py-1.5 text-[12px] font-semibold text-[#36414b] disabled:opacity-40";

export default function FacePointingCard(props: {
  withPin: (run: (pin: string) => Promise<void>) => Promise<void>;
  flash: (text: string, error?: boolean) => void;
  busy: boolean;
  sessionActive: boolean;
}) {
  const { withPin, flash, busy, sessionActive } = props;
  const [fs, setFs] = useState<FaceStatus | null>(null);
  const [consentBy, setConsentBy] = useState("");
  const [test, setTest] = useState<TestResult | null>(null);
  const [stamp, setStamp] = useState(0);         // reloads the face crops after a change

  const load = useCallback(() => {
    getJson<FaceStatus>("/api/study/face").then(setFs).catch(() => undefined);
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 4000); return () => clearInterval(t); }, [load]);

  const settings = (s: Partial<FaceStatus> & { consent_by?: string }) => withPin(async (pin) => {
    setFs(await postJson<FaceStatus>("/api/study/face/settings", { pin, settings: s }));
  });

  const upload = (file: File | null) => withPin(async (pin) => {
    if (!file) return;
    const f = new FormData();
    f.append("pin", pin);
    f.append("file", file);
    const r = await fetch(`${apiBase()}/api/study/face/photo`, { method: "POST", body: f });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
    setFs(j as FaceStatus);
    setStamp(Date.now());
    flash("Photo added – only the face pattern and a small face crop are kept.");
  });

  const remove = (i: number) => withPin(async (pin) => {
    setFs(await postJson<FaceStatus>(`/api/study/face/ref/${i}/remove`, { pin }));
    setStamp(Date.now());
  });
  const clearAll = () => {
    if (!window.confirm("Delete all photos of the lab manager and switch recognition off?")) return;
    void withPin(async (pin) => {
      setFs(await postJson<FaceStatus>("/api/study/face/clear", { pin }));
      setTest(null);
      setStamp(Date.now());
      flash("All reference photos deleted.");
    });
  };
  const runTest = () => withPin(async (pin) => { setTest(await postJson<TestResult>("/api/study/face/test", { pin }, 20000)); });
  const pointTest = () => withPin(async (pin) => {
    const r = await postJson<{ angle: number | null; how: string }>("/api/study/face/point_test",
      { pin, side: "right", use_camera: true }, 20000);
    flash(r.angle != null ? `G1 points at ${r.angle > 0 ? "+" : ""}${r.angle.toFixed(0)}° (${r.how}).` : `G1 points to the side – ${r.how}.`);
  });

  const turnTest = (direction: "left" | "right") => withPin(async (pin) => {
    await postJson("/api/study/face/turn_test", { pin, direction, deg: 30 }, 30000);
    flash(`G1 turned 30° ${direction}. If it went the other way, tick "turning is reversed".`);
  });

  if (!fs) return null;
  const why: Record<string, string> = {
    on: "ON – G1 looks for the lab manager before each [LL] and points where he stands.",
    "switched off": "Off – G1 points to the side set for each station.",
    "waiting for consent": "Off – waiting for consent (Nick clarifies). G1 points to the side set for each station.",
    "no reference photo": "Off – add at least one photo of the lab manager.",
    "face models are not installed": "Off – face models are not installed on the Thor (scripts/install_face_models.sh).",
  };
  const indices = Array.from({ length: fs.refs }, (_, i) => i);

  return (
    <section className={card}>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className={h2}>Pointing at the lab manager – head camera</h2>
        <span className={`rounded-full px-3 py-1 text-[12px] font-bold ${fs.active ? "bg-[#e3f5ef] text-[#00745a]" : "bg-[#f1f3f5] text-[#566373]"}`}>
          {fs.active ? "Camera pointing ON" : "Side pointing"}
        </span>
      </div>
      <div className="mt-1 text-[12px] text-[#566373]">{why[fs.why] ?? fs.why}</div>

      <div className="mt-4 grid grid-cols-1 gap-5 md:grid-cols-2">
        <div>
          <div className={lbl}>1 · Reference photos of the lab manager ({fs.refs}/8)</div>
          <div className="mt-2 flex flex-wrap gap-2">
            {indices.map((i) => (
              <div key={`${i}-${stamp}`} className="relative">
                {/* eslint-disable-next-line @next/next/no-img-element */}
                <img src={`${apiBase()}/api/study/face/ref/${i}.jpg?t=${stamp}`} alt={`reference ${i + 1}`}
                  className="h-20 w-20 rounded border border-[#d8dde1] object-cover" />
                <button onClick={() => void remove(i)} disabled={busy}
                  className="absolute -right-1.5 -top-1.5 h-5 w-5 rounded-full bg-[#36414b] text-[11px] font-bold text-white">×</button>
              </div>
            ))}
            {!fs.refs && <div className="text-[12px] text-[#8a949c]">No photo yet. Use 2–4 clear photos, only him in the picture.</div>}
          </div>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <label className={`${btn} cursor-pointer ${busy || fs.refs >= 8 ? "pointer-events-none opacity-40" : ""}`}>
              📁 Upload photo of him
              <input type="file" accept="image/jpeg,image/png" className="hidden"
                onChange={(e) => { const f = e.target.files?.[0] ?? null; e.target.value = ""; void upload(f); }} />
            </label>
            {fs.refs > 0 && <button onClick={clearAll} disabled={busy} className={btn}>Delete all</button>}
          </div>
        </div>

        <div>
          <div className={lbl}>2 · Consent</div>
          {fs.consent_confirmed ? (
            <div className="mt-2 text-[13px] text-[#292f33]">
              ✓ Confirmed{fs.consent_by ? ` by ${fs.consent_by}` : ""}{fs.consent_at ? `, ${fs.consent_at}` : ""}.
              <button onClick={() => void settings({ consent_confirmed: false })} disabled={busy} className={`${btn} ml-2`}>Withdraw</button>
            </div>
          ) : (
            <div className="mt-2 space-y-2">
              <div className="text-[12px] text-[#566373]">
                Tick only when the lab manager has agreed to face recognition (and Nick has cleared it for the study).
                Visitors are only compared live – no visitor face is saved.
              </div>
              <input className={input} placeholder="Confirmed by (name)" value={consentBy} onChange={(e) => setConsentBy(e.target.value)} />
              <button onClick={() => void settings({ consent_confirmed: true, consent_by: consentBy })}
                disabled={busy || consentBy.trim().length < 2} className={btn}>Consent confirmed</button>
            </div>
          )}

          <div className={`${lbl} mt-4`}>3 · Switch on</div>
          <label className="mt-2 flex items-center gap-2 text-[13px] text-[#292f33]">
            <input type="checkbox" checked={fs.enabled} disabled={busy || !fs.consent_confirmed || !fs.refs || !fs.models}
              onChange={(e) => void settings({ enabled: e.target.checked })} />
            Use the head camera to point at him (falls back to the station side if he is not seen)
          </label>
        </div>
      </div>

      <div className="mt-4 rounded border border-[#e0e3e1] bg-[#f7f8f7] p-3">
        <label className="flex items-center gap-2 text-[13px] font-semibold text-[#292f33]">
          <input type="checkbox" checked={fs.turn_to_find} disabled={busy} onChange={(e) => void settings({ turn_to_find: e.target.checked })} />
          Turn to find him – if he is not in the picture, G1 turns slowly on the spot towards his side, points at him, then turns back
        </label>
        <div className="mt-2 flex flex-wrap items-center gap-3 text-[12px] text-[#566373]">
          <label className="flex items-center gap-2">at most
            <input type="number" min={20} max={180} step={10} className="w-20 rounded border border-[#c6ccd1] px-2 py-1" defaultValue={fs.turn_max_deg}
              onBlur={(e) => Number(e.target.value) !== fs.turn_max_deg && void settings({ turn_max_deg: Number(e.target.value) })} /> °
          </label>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={fs.turn_invert} disabled={busy} onChange={(e) => void settings({ turn_invert: e.target.checked })} /> turning is reversed
          </label>
          <button onClick={() => void turnTest("left")} disabled={busy || sessionActive} className={btn}>↺ Test: turn 30° left</button>
          <button onClick={() => void turnTest("right")} disabled={busy || sessionActive} className={btn}>↻ back 30° right</button>
        </div>
        <div className="mt-1 text-[11px] text-[#8a949c]">Slow (about 11°/s), walking mode, stops with STOP / E-stop. The joystick app must not hold the walking control.</div>
      </div>

      <details className="mt-4">
        <summary className="cursor-pointer text-[12px] font-semibold text-[#566373]">Camera settings</summary>
        <div className="mt-2 grid grid-cols-1 gap-3 md:grid-cols-4">
          <label className={lbl}>Field of view (°)
            <input type="number" min={20} max={120} step={1} className={`${input} mt-1`} defaultValue={fs.hfov_deg}
              onBlur={(e) => Number(e.target.value) !== fs.hfov_deg && void settings({ hfov_deg: Number(e.target.value) })} />
          </label>
          <label className={lbl}>Correction (°, + = more right)
            <input type="number" min={-20} max={20} step={1} className={`${input} mt-1`} defaultValue={fs.offset_deg}
              onBlur={(e) => Number(e.target.value) !== fs.offset_deg && void settings({ offset_deg: Number(e.target.value) })} />
          </label>
          <label className={lbl}>Match threshold
            <input type="number" min={0.25} max={0.7} step={0.01} className={`${input} mt-1`} defaultValue={fs.threshold}
              onBlur={(e) => Number(e.target.value) !== fs.threshold && void settings({ threshold: Number(e.target.value) })} />
          </label>
          <label className="mt-6 flex items-center gap-2 text-[13px] text-[#292f33]">
            <input type="checkbox" checked={fs.mirrored} disabled={busy} onChange={(e) => void settings({ mirrored: e.target.checked })} />
            Picture is mirrored
          </label>
        </div>
      </details>

      <div className="mt-4 flex flex-wrap items-center gap-2">
        <button onClick={() => void runTest()} disabled={busy || !fs.models} className={btn}>Test camera now</button>
        <button onClick={() => void pointTest()} disabled={busy || sessionActive}
          className="rounded bg-[#009b77] px-3 py-1.5 text-[12px] font-bold text-white disabled:opacity-40">Point now (gantry test)</button>
        {fs.last && (
          <span className="text-[12px] text-[#566373]">
            Last: {fs.last.found ? `found at ${fs.last.angle! > 0 ? "+" : ""}${fs.last.angle!.toFixed(0)}° (score ${fs.last.score?.toFixed(2)})` : `not found – ${fs.last.reason}`}
          </span>
        )}
      </div>
      {test && (
        <div className="mt-3 flex flex-wrap items-start gap-4">
          {test.image && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={`data:image/jpeg;base64,${test.image}`} alt="webcam test" className="w-[360px] max-w-full rounded border border-[#d8dde1]" />
          )}
          <div className="text-[13px] text-[#292f33]">
            <div>{test.faces} face{test.faces === 1 ? "" : "s"} in the picture.</div>
            <div className="mt-1 font-semibold">{test.found ? `Lab manager found at ${test.angle! > 0 ? "+" : ""}${test.angle!.toFixed(0)}° (score ${test.score?.toFixed(2)})` : "Lab manager not found."}</div>
            <div className="mt-1 text-[12px] text-[#566373]">+ = G1&apos;s right. Green box = him. This picture is not saved.</div>
            {!test.would_use && <div className="mt-1 text-[12px] text-[#9a5b00]">Recognition is off – the study still points to the station side.</div>}
          </div>
        </div>
      )}
    </section>
  );
}
