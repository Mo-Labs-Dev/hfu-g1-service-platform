"use client";

// Administration -> Settings: G1 speaker volume, "Hey G1" microphone, G1's language, Studio language.

import { useCallback, useEffect, useRef, useState } from "react";
import { apiBase } from "@/lib/g1api";
import { StudioLang, setLang } from "@/lib/i18n";

type Settings = {
  studio_lang: StudioLang; robot_lang: "auto" | "en" | "de"; mic_enabled: boolean;
  space_enabled?: boolean; space_standing_m?: number; space_moving_m?: number;
};
type Speaker = { volume: number | null; error: string };
type Mic = { running: boolean; enabled: boolean; status: string };
type CamSource = "off" | "head" | "webcam";
type CamCheck = { kind: string; label: string; ms: number; seen: string[] };

const GREEN = "#009b77";

async function call(path: string, method = "GET", body?: unknown) {
  const r = await fetch(`${apiBase()}${path}`, {
    method,
    cache: "no-store",
    headers: body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
  return j;
}

function Card({ icon, title, sub, children }: { icon: string; title: string; sub: string; children: React.ReactNode }) {
  return (
    <section className="rounded-xl border border-[#e0e3e1] bg-white p-6 shadow-[0_1px_2px_rgba(0,0,0,0.04)]">
      <div className="mb-5 flex items-start gap-4">
        <div className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-[#eaf7f2] text-[24px]">{icon}</div>
        <div>
          <h2 className="text-[18px] font-bold tracking-[-0.02em] text-[#292f33]">{title}</h2>
          <p className="mt-0.5 text-[13px] text-[#657078]">{sub}</p>
        </div>
      </div>
      {children}
    </section>
  );
}

function Choice<T extends string>({ value, options, onChange, disabled }: {
  value: T;
  options: { id: T; label: string; hint?: string }[];
  onChange: (v: T) => void;
  disabled?: boolean;
}) {
  return (
    <div className={`grid gap-3 ${options.length === 3 ? "sm:grid-cols-3" : "sm:grid-cols-2"}`}>
      {options.map((o) => {
        const on = o.id === value;
        return (
          <button
            key={o.id}
            type="button"
            disabled={disabled}
            onClick={() => onChange(o.id)}
            className={`rounded-lg border-2 px-4 py-3 text-left transition-colors disabled:opacity-50 ${
              on ? "border-[#009b77] bg-[#eaf7f2]" : "border-[#e0e3e1] bg-white hover:border-[#9fd8c6]"
            }`}
          >
            <span className={`block text-[15px] font-bold ${on ? "text-[#00866a]" : "text-[#292f33]"}`}>{o.label}</span>
            {o.hint && <span className="mt-0.5 block text-[12px] text-[#657078]">{o.hint}</span>}
          </button>
        );
      })}
    </div>
  );
}

export default function SettingsPage() {
  const [s, setS] = useState<Settings | null>(null);
  const [speaker, setSpeaker] = useState<Speaker | null>(null);
  const [mic, setMic] = useState<Mic | null>(null);
  const [vol, setVol] = useState(50);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ text: string; error?: boolean } | null>(null);
  const lastVol = useRef<number>(50);
  const [cam, setCam] = useState<CamSource | null>(null);
  const [camCheck, setCamCheck] = useState<CamCheck | null>(null);
  const [checking, setChecking] = useState(false);

  const flash = useCallback((text: string, error = false) => {
    setMsg({ text, error });
    setTimeout(() => setMsg(null), 4000);
  }, []);

  const load = useCallback(async () => {
    try {
      const j = await call("/api/system/settings");
      setS(j.settings);
      setSpeaker(j.speaker);
      setMic(j.mic);
      setCam(j.camera_eye?.source ?? "off");
      if (typeof j.speaker?.volume === "number") {
        setVol(j.speaker.volume);
        if (j.speaker.volume > 0) lastVol.current = j.speaker.volume;
      }
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }, [flash]);

  useEffect(() => {
    void load();
  }, [load]);

  async function save(change: Partial<Settings>) {
    setBusy(true);
    try {
      const j = await call("/api/system/settings", "PUT", change);
      setS(j.settings);
      setMic(j.mic);
      if (change.studio_lang) setLang(change.studio_lang);
      flash("Saved.");
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    } finally {
      setBusy(false);
    }
  }

  async function saveVolume(v: number) {
    setBusy(true);
    try {
      const j = await call("/api/system/settings/volume", "PUT", { volume: v });
      setVol(j.volume);
      setSpeaker({ volume: j.volume, error: "" });
      if (j.volume > 0) lastVol.current = j.volume;
      flash("Volume saved on G1.");
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    } finally {
      setBusy(false);
    }
  }

  async function testVoice() {
    try {
      await call("/api/system/settings/test-voice", "POST", { lang: s?.robot_lang === "de" ? "de" : s?.studio_lang ?? "en" });
      flash("G1 speaks the test sentence.");
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }

  async function saveCam(source: CamSource) {
    setBusy(true);
    setCamCheck(null);
    try {
      const j = await call("/api/system/settings/camera-eye", "PUT", { source });
      setCam(j.source);
      flash("Saved.");
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    } finally {
      setBusy(false);
    }
  }

  async function checkCam() {
    if (!cam || cam === "off") return;
    setChecking(true);
    setCamCheck(null);
    try {
      setCamCheck(await call("/api/system/settings/camera-eye/check", "POST", { source: cam }));
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    } finally {
      setChecking(false);
    }
  }

  const CAM_RESULT: Record<string, { icon: string; text: string }> = {
    person: { icon: "🧍", text: "Person in front – G1 would ask to pass and wait" },
    object: { icon: "📦", text: "Object in front – G1 would walk around it at once" },
    clear: { icon: "✅", text: "Nothing in front – G1 would plan around after 2 s" },
    unknown: { icon: "❔", text: "Something unclear – G1 would wait, then walk around" },
  };

  const speakerOk = speaker && typeof speaker.volume === "number";
  const level = vol === 0 ? "🔇" : vol < 35 ? "🔈" : vol < 70 ? "🔉" : "🔊";

  return (
    <div className="min-h-[calc(100vh-88px)] bg-[#f7f8f7]">
      <section className="border-b border-[#e0e3e1] bg-white">
        <div className="mx-auto flex max-w-[1200px] flex-wrap items-center gap-4 px-6 py-4 md:px-10">
          <div>
            <div className="h-[3px] w-10 bg-[#009b77]" />
            <h1 className="mt-2 text-[24px] font-bold tracking-[-0.03em] text-[#292f33]">Settings</h1>
          </div>
          <p className="text-[13px] text-[#657078]">Speaker, microphone and languages for G1 and Robo Studio</p>
        </div>
      </section>

      {msg && (
        <div className="mx-auto max-w-[1200px] px-6 pt-4 md:px-10">
          <div className={`rounded border px-4 py-2 text-[13px] font-semibold ${msg.error ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`}>
            {msg.text}
          </div>
        </div>
      )}

      <div className="mx-auto grid max-w-[1200px] gap-6 px-6 py-6 md:px-10 lg:grid-cols-2">
        {/* speaker */}
        <Card icon="🔊" title="G1 speaker" sub="How loud G1 speaks (its own speaker)">
          {!speaker ? (
            <p className="text-[13px] text-[#657078]">Loading…</p>
          ) : !speakerOk ? (
            <p className="rounded-lg bg-[#fff6e5] px-4 py-3 text-[13px] text-[#8a5a00]">{speaker.error}</p>
          ) : (
            <div className="space-y-5">
              <div className="flex items-center gap-4">
                <span className="w-9 text-[28px]">{level}</span>
                <input
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  value={vol}
                  disabled={busy}
                  onChange={(e) => setVol(Number(e.target.value))}
                  onMouseUp={() => void saveVolume(vol)}
                  onTouchEnd={() => void saveVolume(vol)}
                  onKeyUp={() => void saveVolume(vol)}
                  className="h-2 flex-1 cursor-pointer accent-[#009b77]"
                  aria-label="Volume"
                />
                <span className="w-14 text-right text-[22px] font-bold tabular-nums text-[#292f33]">{vol}%</span>
              </div>
              <div className="flex flex-wrap gap-3">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void saveVolume(Math.max(0, vol - 10))}
                  className="rounded-lg border border-[#d8dde1] bg-white px-4 py-2 text-[15px] font-bold text-[#292f33] hover:border-[#009b77] disabled:opacity-50"
                >
                  −10
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void saveVolume(Math.min(100, vol + 10))}
                  className="rounded-lg border border-[#d8dde1] bg-white px-4 py-2 text-[15px] font-bold text-[#292f33] hover:border-[#009b77] disabled:opacity-50"
                >
                  +10
                </button>
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void saveVolume(vol === 0 ? lastVol.current || 50 : 0)}
                  className="rounded-lg border border-[#d8dde1] bg-white px-4 py-2 text-[14px] font-bold text-[#292f33] hover:border-[#009b77] disabled:opacity-50"
                >
                  {vol === 0 ? "🔊 On" : "🔇 Mute"}
                </button>
                <button
                  type="button"
                  disabled={busy || vol === 0}
                  onClick={() => void testVoice()}
                  className="ml-auto rounded-lg px-5 py-2 text-[14px] font-bold text-white disabled:opacity-40"
                  style={{ background: GREEN }}
                  title="G1 says a short sentence with the new volume"
                >
                  ▶ Test sentence
                </button>
              </div>
              <p className="text-[12px] text-[#657078]">Saved on G1</p>
            </div>
          )}
        </Card>

        {/* microphone */}
        <Card icon="🎙️" title="“Hey G1” microphone" sub="G1 listens for “Hey G1” and answers questions">
          {!s || !mic ? (
            <p className="text-[13px] text-[#657078]">Loading…</p>
          ) : (
            <div className="space-y-4">
              <button
                type="button"
                disabled={busy || !mic.running}
                onClick={() => void save({ mic_enabled: !s.mic_enabled })}
                className="flex w-full items-center gap-4 rounded-lg border-2 border-[#e0e3e1] bg-white px-4 py-3 text-left hover:border-[#9fd8c6] disabled:opacity-50"
              >
                <span className={`relative inline-block h-8 w-14 shrink-0 rounded-full transition-colors ${s.mic_enabled ? "bg-[#009b77]" : "bg-[#c6ccd1]"}`}>
                  <span className={`absolute top-1 h-6 w-6 rounded-full bg-white shadow transition-all ${s.mic_enabled ? "left-7" : "left-1"}`} />
                </span>
                <span className="text-[15px] font-bold text-[#292f33]">
                  {s.mic_enabled ? "Microphone on – G1 listens for “Hey G1”" : "Microphone off – G1 does not listen"}
                </span>
              </button>
              {mic.running && mic.status && mic.status !== "ok" && s.mic_enabled && (
                <p className="rounded-lg bg-[#fff6e5] px-4 py-2 text-[12px] text-[#8a5a00]" data-no-translate>{mic.status}</p>
              )}
              {!mic.running && <p className="text-[12px] text-[#a33]" data-no-translate>{mic.status}</p>}
              <p className="text-[12px] text-[#657078]">Stays like this after a restart. Greeting and app still work.</p>
            </div>
          )}
        </Card>

        {/* G1 language */}
        <Card icon="✋" title="Personal space" sub="G1 kindly asks people who come too close to keep their distance">
          {s && (
            <div className="space-y-4">
              <button
                onClick={() => void save({ space_enabled: !(s.space_enabled ?? true) })}
                className="flex w-full items-center gap-4 rounded-lg border border-[#e0e3e1] bg-[#f6f8f7] p-4 text-left"
              >
                <span className={`relative inline-block h-8 w-14 shrink-0 rounded-full transition-colors ${(s.space_enabled ?? true) ? "bg-[#009b77]" : "bg-[#c6ccd1]"}`}>
                  <span className={`absolute top-1 h-6 w-6 rounded-full bg-white shadow transition-all ${(s.space_enabled ?? true) ? "left-7" : "left-1"}`} />
                </span>
                <span className="text-[15px] font-semibold text-[#1f2a24]">
                  {(s.space_enabled ?? true) ? "On – G1 says it and the visitor app shows a full page" : "Off – no distance reminders"}
                </span>
              </button>
              <div className="grid gap-4 sm:grid-cols-2">
                {([["space_standing_m", "While G1 stands and talks"], ["space_moving_m", "While G1 walks, moves its arms or dances"]] as const).map(([key, label]) => (
                  <label key={key} className="block">
                    <span className="mb-1 block text-[13px] font-semibold text-[#4b5a52]">{label}</span>
                    <select
                      value={String(s[key] ?? (key === "space_moving_m" ? 2 : 1))}
                      onChange={(e) => void save({ [key]: Number(e.target.value) } as Partial<Settings>)}
                      className="w-full rounded-lg border border-[#d5dad7] bg-white px-3 py-2.5 text-[15px]"
                    >
                      {[0.5, 1, 1.5, 2, 2.5, 3, 4].map((m) => (
                        <option key={m} value={String(m)}>{`keep ${m} m away`}</option>
                      ))}
                    </select>
                  </label>
                ))}
              </div>
              <p className="text-[13px] leading-relaxed text-[#5f6b65]">
                Distance comes from the Greeter webcam (Greeter must be on). It is a friendly reminder, never a safety function –
                G1&apos;s own stop rules and the remote stay in charge. While standing, keep it small so visitors can still talk to G1.
              </p>
            </div>
          )}
        </Card>

        <Card icon="🗣️" title="G1 language" sub="The language G1 answers and greets in">
          {!s ? (
            <p className="text-[13px] text-[#657078]">Loading…</p>
          ) : (
            <Choice
              value={s.robot_lang}
              disabled={busy}
              onChange={(v) => void save({ robot_lang: v })}
              options={[
                { id: "auto", label: "Automatic", hint: "Same language as the visitor" },
                { id: "en", label: "English", hint: "Always English" },
                { id: "de", label: "Deutsch", hint: "Always German" },
              ]}
            />
          )}
        </Card>

        {/* camera help while walking */}
        <Card icon="📷" title="Camera help while walking" sub="When the LiDAR stops G1, a camera says WHAT is in the way">
          {!cam ? (
            <p className="text-[13px] text-[#657078]">Loading…</p>
          ) : (
            <div className="space-y-4">
              <Choice
                value={cam}
                disabled={busy}
                onChange={(v) => void saveCam(v)}
                options={[
                  { id: "off", label: "Off", hint: "LiDAR only (as before)" },
                  { id: "head", label: "Head camera", hint: "G1’s own camera" },
                  { id: "webcam", label: "Webcam", hint: "Logitech C310 on G1" },
                ]}
              />
              <ul className="space-y-1 text-[12px] text-[#657078]">
                <li>🧍 Person → “Excuse me, may I pass?” and wait</li>
                <li>📦 Object (chair, box …) → walk around at once, no talking</li>
                <li>✅ Nothing seen (door frame) → plan around after 2 s</li>
                <li>The LiDAR always decides whether G1 stops. Works from the next stop – no restart.</li>
              </ul>
              {cam !== "off" && (
                <div className="flex flex-wrap items-center gap-3">
                  <button
                    type="button"
                    disabled={checking}
                    onClick={() => void checkCam()}
                    className="rounded-lg border border-[#d8dde1] bg-white px-4 py-2 text-[14px] font-bold text-[#292f33] hover:border-[#009b77] disabled:opacity-50"
                  >
                    {checking ? "Checking…" : "👁 Check now"}
                  </button>
                  {camCheck && (
                    <div className="flex-1 rounded-lg bg-[#eaf7f2] px-4 py-2 text-[13px] text-[#00866a]">
                      <span className="font-bold">
                        {CAM_RESULT[camCheck.kind]?.icon} {CAM_RESULT[camCheck.kind]?.text ?? camCheck.kind}
                      </span>
                      <span className="ml-2 text-[#657078]" data-no-translate>
                        {camCheck.label && camCheck.kind === "object" ? `(${camCheck.label}) ` : ""}
                        {camCheck.seen.length ? `· ${camCheck.seen.join(", ")} ` : ""}· {camCheck.ms} ms
                      </span>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </Card>

        {/* Studio language */}
        <Card icon="🌐" title="Studio language" sub="Language of Robo Studio for everyone">
          {!s ? (
            <p className="text-[13px] text-[#657078]">Loading…</p>
          ) : (
            <Choice
              value={s.studio_lang}
              disabled={busy}
              onChange={(v) => void save({ studio_lang: v })}
              options={[
                { id: "en", label: "English", hint: "🇬🇧" },
                { id: "de", label: "Deutsch", hint: "🇩🇪" },
              ]}
            />
          )}
        </Card>
      </div>
    </div>
  );
}
