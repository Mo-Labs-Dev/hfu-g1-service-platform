"use client";

// Studio → Interaction → "Visitor page (QR)": the permanent "Talk to G1" page on visitors' own phones.
// The operator opens/closes it, prints the QR code, makes a new code if needed and reads the feedback.

import { useCallback, useEffect, useState } from "react";
import { apiBase, getJson, postJson } from "@/lib/g1api";

type Fb = { t: string; stars: number; text: string; lang: string };
type Admin = {
  open: boolean; gestures: boolean; feedback: boolean; url: string; permanent: boolean; reason: string;
  fb: { count: number; average: number | null; items: Fb[] };
};

const card = "rounded-lg border border-[#d8dde1] bg-white p-5";
const h2 = "text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]";
const btn = "rounded border border-[#c6ccd1] bg-white px-3 py-1.5 text-[12px] font-semibold text-[#36414b] disabled:opacity-40";

export default function LabVisitPanel(props: {
  ensurePin: () => Promise<string | null>;
  forgetPin: () => void;
  flash: (text: string, error?: boolean) => void;
}) {
  const { ensurePin, forgetPin, flash } = props;
  const [a, setA] = useState<Admin | null>(null);
  const [busy, setBusy] = useState(false);
  const [stamp, setStamp] = useState(Date.now());

  const load = useCallback(() => { getJson<Admin>("/api/lab/visit/admin").then(setA).catch(() => undefined); }, []);
  useEffect(() => { load(); const t = setInterval(load, 8000); return () => clearInterval(t); }, [load]);

  async function set(change: Partial<Admin> & { new_code?: boolean }, done?: string) {
    const pin = await ensurePin();
    if (!pin) return;
    setBusy(true);
    try {
      setA(await postJson<Admin>("/api/lab/visit/admin", { pin, ...change }));
      setStamp(Date.now());
      if (done) flash(done);
    } catch (e) {
      const t = e instanceof Error ? e.message : String(e);
      if (/PIN/i.test(t)) forgetPin();
      flash(t, true);
    } finally {
      setBusy(false);
    }
  }

  if (!a) return null;
  const sw = (k: "open" | "gestures" | "feedback", label: string, hint: string) => (
    <label className="flex items-start gap-3 py-2">
      <input type="checkbox" className="mt-1 h-4 w-4" checked={a[k]} disabled={busy} onChange={(e) => void set({ [k]: e.target.checked })} />
      <span><span className="block text-[14px] font-semibold text-[#292f33]">{label}</span><span className="text-[12px] text-[#657078]">{hint}</span></span>
    </label>
  );

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,1fr)_380px]">
      <section className={card}>
        <div className="flex flex-wrap items-center gap-3">
          <h2 className={h2}>Visitor page – “Talk to G1”</h2>
          <span className={`rounded-full px-3 py-1 text-[12px] font-bold ${a.open && !a.reason ? "bg-[#e3f5ef] text-[#00745a]" : "bg-[#f1f3f5] text-[#566373]"}`}>
            {a.reason === "study" ? "Paused – study session" : a.open ? "Open" : "Closed"}
          </span>
        </div>
        <p className="mt-2 text-[13px] text-[#566373]">
          Visitors scan the QR code with their own phone: talk to G1 (voice or text – G1 answers aloud), read about the lab&apos;s places,
          ask for a gesture and leave feedback. The G1 Remote app stays your operator tool.
        </p>
        <div className="mt-3 divide-y divide-[#eef0f1]">
          {sw("open", "Visitors can talk to G1", "Off = the page only shows the lab information. Always paused during a study session.")}
          {sw("gestures", "Gestures from the phone", "Wave, clap, heart – only while the Robot Show is on (G1 Remote app).")}
          {sw("feedback", "Feedback", "Stars + a short comment, no names.")}
        </div>
        <div className="mt-4 rounded border border-[#e0e3e1] bg-[#f7f8f7] p-3 text-[12px] text-[#566373]">
          <b>Address:</b> {a.url ? <a className="break-all text-[#009b77]" href={a.url} target="_blank" rel="noreferrer">{a.url}</a> : "no public link yet"}
          <div className="mt-1">{a.permanent ? "✓ Fixed address (Tailscale) – the printed QR code keeps working."
            : "⚠ Temporary online link – changes after a restart. Run audience/setup_tailscale_funnel.sh for a fixed address."}</div>
        </div>
      </section>

      <section className={card}>
        <h2 className={h2}>QR code to print</h2>
        {a.url ? (
          <>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={`${apiBase()}/api/lab/visit/qr.png?t=${stamp}`} alt="QR code of the visitor page" className="mx-auto mt-3 w-[260px] rounded border border-[#d8dde1]" />
            <div className="mt-2 text-center text-[12px] text-[#657078]">“Sprechen Sie mit G1 · Talk to G1”</div>
            <div className="mt-3 flex flex-wrap justify-center gap-2">
              <a href={`${apiBase()}/api/lab/visit/qr.png?t=${stamp}`} download="talk-to-g1-qr.png" className={btn}>Download</a>
              <button disabled={busy} className={btn}
                onClick={() => { if (window.confirm("Make a new QR code? Printed codes stop working.")) void set({ new_code: true }, "New QR code – print it again."); }}>
                New code
              </button>
            </div>
          </>
        ) : <div className="mt-3 text-[13px] text-[#8a949c]">The QR code appears once the online link runs.</div>}
      </section>

      <section className={`${card} lg:col-span-2`}>
        <div className="flex flex-wrap items-baseline gap-3">
          <h2 className={h2}>Visitor feedback</h2>
          <span className="text-[13px] text-[#566373]">{a.fb.count} ratings{a.fb.average != null ? ` · ⌀ ${a.fb.average.toFixed(1)} ★` : ""}</span>
        </div>
        <div className="mt-3 divide-y divide-[#eef0f1]">
          {a.fb.items.map((f, i) => (
            <div key={i} className="flex gap-3 py-2 text-[13px]">
              <span className="w-[86px] flex-none text-[#f5b301]">{"★".repeat(f.stars)}<span className="text-[#d8dde1]">{"★".repeat(5 - f.stars)}</span></span>
              <span className="flex-1 text-[#292f33]">{f.text || <i className="text-[#8a949c]">no comment</i>}</span>
              <span className="flex-none text-[11px] text-[#8a949c]">{f.t.replace("T", " ").slice(0, 16)}</span>
            </div>
          ))}
          {!a.fb.items.length && <div className="py-2 text-[13px] text-[#8a949c]">No feedback yet.</div>}
        </div>
      </section>
    </div>
  );
}
