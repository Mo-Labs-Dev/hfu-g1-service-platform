"use client";

// Interaction -> Greeter: G1 greets visitors it sees with the extra webcam (Logitech C310 on PC2).
// Watch first (only shows whom G1 WOULD greet), then switch to Greet.

import { useCallback, useEffect, useState } from "react";
import { apiBase, getJson, postJson, sendJson } from "@/lib/g1api";

type Settings = {
  mode: "off" | "watch" | "greet";
  webcam_url: string;
  distance_m: number;
  dwell_s: number;
  cooldown_s: number;
  lang: "en" | "de";
  gesture: "none" | "high_wave" | "face_wave" | "shake_hand" | "high_five";
  quiet_from: string;
  quiet_to: string;
  greetings_en: string[];
  greetings_de: string[];
};
type Person = { distance_m: number; confidence: number; box: [number, number, number, number]; near: boolean };
type State = {
  mode: string;
  camera: "ok" | "offline" | "off" | "unknown";
  person: Person | null;
  status: string;
  would_greet: boolean;
  greetings_today: number;
  last_text: string;
  last_gesture?: string;
  detect_ms?: number;
  device?: string;
};
type Rec = { t: string; text: string; distance_m: number; photo?: string; gesture?: string; gesture_result?: string };
const GESTURE_ICON: Record<string, string> = { high_wave: "👋", face_wave: "👋", shake_hand: "🤝", high_five: "🙌" };
type Data = { settings: Settings; state: State; recent: Rec[] };

const field = "w-full rounded border border-[#c6ccd1] px-3 py-2 text-[13px] outline-none focus:border-[#009b77]";

export default function GreeterPanel({
  ensurePin,
  forgetPin,
  flash,
}: {
  ensurePin: () => Promise<string | null>;
  forgetPin: () => void;
  flash: (text: string, error?: boolean) => void;
}) {
  const [data, setData] = useState<Data | null>(null);
  const [draft, setDraft] = useState<Settings | null>(null);
  const [tick, setTick] = useState(0);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const d = await getJson<Data>("/api/greeter", 4000);
      setData(d);
      setDraft((cur) => cur ?? d.settings);
      setError("");
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void load();
    const t = setInterval(() => {
      void load();
      setTick((n) => n + 1);
    }, 1000);
    return () => clearInterval(t);
  }, [load]);

  async function save(change: Partial<Settings>, ok: string) {
    const pin = await ensurePin();
    if (!pin) return;
    try {
      const s = await sendJson<Settings>("PUT", "/api/greeter/settings", { pin, settings: change });
      setDraft(s);
      flash(ok);
      void load();
    } catch (e) {
      const msg = e instanceof Error ? e.message : String(e);
      if (msg.toLowerCase().includes("pin")) forgetPin();
      flash(msg, true);
    }
  }

  async function switchOff() {
    try {
      await postJson("/api/greeter/off", {});
      flash("Greeter switched off");
      setDraft((d) => (d ? { ...d, mode: "off" } : d));
      void load();
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }

  const st = data?.state;
  const s = draft;
  const p = st?.person;

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-[1fr_400px]">
      <section className="rounded-lg border border-[#d8dde1] bg-white p-5">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">What G1 sees</h2>
          <span className={`rounded-full px-3 py-1 text-[11px] font-bold ${st?.camera === "ok" ? "bg-[#eaf7f2] text-[#00866a]" : st?.camera === "off" ? "bg-[#f0f2f3] text-[#566373]" : "bg-[#fdf0f0] text-[#a33]"}`}>
            webcam {st?.camera ?? "…"}
          </span>
          {st?.detect_ms !== undefined && st.camera === "ok" && (
            <span className="text-[11px] text-[#8a949c]">check {st.detect_ms} ms · {st.device?.startsWith("cuda") ? "GPU" : "CPU"}</span>
          )}
          <span className="ml-auto text-[12px] text-[#657078]">Greeted today: <b>{st?.greetings_today ?? 0}</b></span>
        </div>

        <div className="relative mt-4 aspect-[4/3] w-full overflow-hidden rounded bg-[#1b2226]">
          {st?.camera === "ok" ? (
            <img src={`${apiBase()}/api/greeter/frame.jpg?t=${tick}`} alt="Greeter webcam" className="h-full w-full object-contain" />
          ) : (
            <div className="flex h-full items-center justify-center px-6 text-center text-[13px] text-[#c6ccd1]">
              {st?.camera === "off" ? "Greeter is off" : st?.status || error || "Connecting to the webcam…"}
            </div>
          )}
          {p && st?.camera === "ok" && (
            <div
              className={`absolute border-[3px] ${p.near ? (st.would_greet ? "border-[#3ddc97]" : "border-[#f5b942]") : "border-white/60"}`}
              style={{ left: `${p.box[0] * 100}%`, top: `${p.box[1] * 100}%`, width: `${(p.box[2] - p.box[0]) * 100}%`, height: `${(p.box[3] - p.box[1]) * 100}%` }}
            >
              <span className="absolute -top-6 left-0 rounded bg-black/70 px-2 py-0.5 text-[11px] font-bold text-white">
                person · ≈ {p.distance_m.toFixed(1)} m
              </span>
            </div>
          )}
        </div>
        <div className={`mt-3 rounded px-3 py-2 text-[13px] font-semibold ${st?.would_greet ? "bg-[#eaf7f2] text-[#00866a]" : "bg-[#f4f5f4] text-[#36414b]"}`}>
          {st?.status || "…"}
        </div>
        {st?.last_text && <p className="mt-2 text-[12px] text-[#657078]">Last greeting: “{st.last_text}”</p>}
        {st?.last_gesture && <p className="mt-1 text-[12px] text-[#657078]">Gesture: {st.last_gesture.replace("_", " ")}</p>}

        <h3 className="mt-6 text-[11px] font-bold uppercase tracking-[0.08em] text-[#657078]">Recent greetings</h3>
        <div className="mt-2 grid grid-cols-2 gap-3 md:grid-cols-4">
          {(data?.recent ?? []).length === 0 && <p className="col-span-full text-[12px] text-[#8a949c]">No greetings yet.</p>}
          {(data?.recent ?? []).slice(0, 8).map((r) => (
            <div key={r.t} className="overflow-hidden rounded border border-[#e0e3e1] bg-[#fafbfa]">
              {r.photo && <img src={`${apiBase()}/api/greeter/photo/${r.photo}`} alt="" className="aspect-[4/3] w-full object-cover" />}
              <div className="p-2 text-[11px] text-[#566373]">
                {r.t.slice(11, 16)} · {r.distance_m.toFixed(1)} m
                {r.gesture && r.gesture !== "none" ? ` · ${GESTURE_ICON[r.gesture] ?? ""}${r.gesture_result?.startsWith("started") ? "" : " ✗"}` : ""}
              </div>
            </div>
          ))}
        </div>
      </section>

      <section className="h-fit space-y-4 rounded-lg border border-[#d8dde1] bg-white p-5">
        <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">Greeter</h2>
        <p className="text-[12px] leading-[18px] text-[#657078]">
          When a person stays close in front of G1, G1 greets them – only while it stands (not walking, no show) and
          only once per visitor. Start with <b>Watch</b>: Studio shows whom G1 <i>would</i> greet, without speaking.
        </p>
        {s && (
          <>
            <div className="flex overflow-hidden rounded border border-[#c6ccd1] text-[13px] font-bold">
              {(["off", "watch", "greet"] as const).map((m) => (
                <button key={m}
                  onClick={() => (m === "off" ? void switchOff() : void save({ mode: m }, m === "greet" ? "G1 greets visitors now" : "Watch mode: G1 only shows whom it would greet"))}
                  className={`flex-1 py-2 capitalize ${(st?.mode ?? s.mode) === m ? (m === "greet" ? "bg-[#009b77] text-white" : m === "watch" ? "bg-[#2f6fdb] text-white" : "bg-[#566373] text-white") : "bg-white text-[#36414b]"}`}>
                  {m === "off" ? "Off" : m === "watch" ? "Watch" : "Greet"}
                </button>
              ))}
            </div>

            <label className="block text-[12px] font-semibold text-[#566373]">
              Greet people closer than <b>{s.distance_m.toFixed(1)} m</b>
              <input type="range" min={0.8} max={4} step={0.1} value={s.distance_m} className="mt-1 w-full"
                onChange={(e) => setDraft({ ...s, distance_m: Number(e.target.value) })} />
            </label>
            <div className="grid grid-cols-2 gap-3 text-[12px] font-semibold text-[#566373]">
              <label>Stay before greeting (s)
                <input type="number" min={0.5} max={10} step={0.5} className={`${field} mt-1`} value={s.dwell_s}
                  onChange={(e) => setDraft({ ...s, dwell_s: Number(e.target.value) })} />
              </label>
              <label>Pause between greetings (s)
                <input type="number" min={10} max={3600} step={10} className={`${field} mt-1`} value={s.cooldown_s}
                  onChange={(e) => setDraft({ ...s, cooldown_s: Number(e.target.value) })} />
              </label>
              <label>Language
                <select className={`${field} mt-1`} value={s.lang} onChange={(e) => setDraft({ ...s, lang: e.target.value as "en" | "de" })}>
                  <option value="en">English</option>
                  <option value="de">Deutsch</option>
                </select>
              </label>
              <label>Quiet hours
                <div className="mt-1 flex gap-1">
                  <input className={field} placeholder="12:00" value={s.quiet_from} onChange={(e) => setDraft({ ...s, quiet_from: e.target.value })} />
                  <input className={field} placeholder="13:00" value={s.quiet_to} onChange={(e) => setDraft({ ...s, quiet_to: e.target.value })} />
                </div>
              </label>
            </div>
            <label className="block text-[12px] font-semibold text-[#566373]">
              Gesture with the greeting
              <select className={`${field} mt-1`} value={s.gesture ?? "none"}
                onChange={(e) => setDraft({ ...s, gesture: e.target.value as Settings["gesture"] })}>
                <option value="none">None – only speak</option>
                <option value="shake_hand">🤝 Handshake – “Let&apos;s shake hands!”, holds the hand out ~3 s</option>
                <option value="high_wave">👋 Wave</option>
                <option value="face_wave">👋 Small wave (chest)</option>
                <option value="high_five">🙌 High five</option>
              </select>
              <span className="mt-1 block font-normal text-[#8a949c]">
                Moves the arm – only when G1 stands still at its place. Handshake / high five invite people to step close: keep an eye on it.
              </span>
            </label>
            <label className="block text-[12px] font-semibold text-[#566373]">
              Greetings ({s.lang === "de" ? "Deutsch" : "English"}) – one per line, G1 picks one
              <textarea rows={5} className={`${field} mt-1`}
                value={(s.lang === "de" ? s.greetings_de : s.greetings_en).join("\n")}
                onChange={(e) => {
                  const lines = e.target.value.split("\n");
                  setDraft(s.lang === "de" ? { ...s, greetings_de: lines } : { ...s, greetings_en: lines });
                }} />
            </label>
            <label className="block text-[12px] font-semibold text-[#566373]">
              Webcam address
              <input className={`${field} mt-1`} value={s.webcam_url} onChange={(e) => setDraft({ ...s, webcam_url: e.target.value })} />
            </label>
            <button
              onClick={() => {
                const { mode: _mode, ...rest } = s;
                void save({ ...rest, greetings_en: s.greetings_en.filter((x) => x.trim()), greetings_de: s.greetings_de.filter((x) => x.trim()) }, "Greeter settings saved");
              }}
              className="w-full rounded bg-[#009b77] py-2.5 text-[13px] font-bold text-white">
              Save settings
            </button>
          </>
        )}
      </section>
    </div>
  );
}
