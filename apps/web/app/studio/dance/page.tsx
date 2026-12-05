"use client";

// Interaction -> Dance: G1 dances to music with its built-in arm moves (stands in place, legs stay
// in walking mode). Start / STOP like the visitor Robot Show; own dances and own music need the PIN.

import { useCallback, useEffect, useState } from "react";
import { apiBase, getJson, postJson } from "@/lib/g1api";
import { usePin } from "@/components/studio/usePin";
import DanceVideos from "@/components/studio/DanceVideos";

type Dance = { name: string; emoji: string; title_en: string; title_de: string; music: string; moves: string[]; builtin: boolean };
type State = {
  state: "idle" | "starting" | "dancing" | "done" | "stopped" | "failed";
  dance: string; title_en: string; move: string; done_moves: number; total_moves: number;
  seconds: number; elapsed?: number; message: string;
};
type DanceResp = { dances: Dance[]; moves: { key: string; label: string }[]; music: string[]; state: State; ready: boolean; why_not: string };

const GREEN = "#009b77";
const EMPTY: Dance = { name: "", emoji: "💃", title_en: "", title_de: "", music: "", moves: [], builtin: false };

async function put(path: string, body: unknown) {
  const r = await fetch(`${apiBase()}${path}`, {
    method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
  return j;
}

export default function DancePage() {
  const { ensurePin, forgetPin, pinDialog } = usePin();
  const [data, setData] = useState<DanceResp | null>(null);
  const [msg, setMsg] = useState<{ text: string; error?: boolean } | null>(null);
  const [draft, setDraft] = useState<Dance | null>(null);
  const [busy, setBusy] = useState(false);
  const [upName, setUpName] = useState("");
  const [upFile, setUpFile] = useState<File | null>(null);

  const flash = useCallback((text: string, error = false) => {
    setMsg({ text, error });
    setTimeout(() => setMsg(null), 5000);
  }, []);

  const load = useCallback(async () => {
    try {
      setData(await getJson<DanceResp>("/api/dance", 4000));
    } catch {
      /* backend offline - keep the last state */
    }
  }, []);

  useEffect(() => {
    void load();
    const t = setInterval(() => void load(), 1500);
    return () => clearInterval(t);
  }, [load]);

  const moveLabel = (k: string) => data?.moves.find((m) => m.key === k)?.label ?? k;
  const st = data?.state;
  const dancing = st?.state === "dancing" || st?.state === "starting";

  async function start(name: string) {
    try {
      await postJson("/api/dance/start", { name });
      void load();
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }

  async function stop() {
    try {
      await postJson("/api/dance/stop", {});
      void load();
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }

  async function saveCustom(list: Dance[]) {
    const pin = await ensurePin();
    if (!pin) return false;
    setBusy(true);
    try {
      await put("/api/dance/custom", { pin, dances: list });
      flash("Saved.");
      void load();
      return true;
    } catch (e) {
      const m = e instanceof Error ? e.message : String(e);
      if (m.toLowerCase().includes("pin")) forgetPin();
      flash(m, true);
      return false;
    } finally {
      setBusy(false);
    }
  }

  const own = (data?.dances ?? []).filter((d) => !d.builtin);

  async function saveDraft() {
    if (!draft) return;
    const rest = own.filter((d) => d.name !== draft.name);
    if (await saveCustom([...rest, draft])) setDraft(null);
  }

  async function upload() {
    if (!upFile) return;
    const pin = await ensurePin();
    if (!pin) return;
    setBusy(true);
    try {
      const f = new FormData();
      f.append("pin", pin);
      f.append("name", upName);
      f.append("file", upFile);
      const r = await fetch(`${apiBase()}/api/dance/music`, { method: "POST", body: f });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || `HTTP ${r.status}`);
      flash(`Music “${j.music}” added.`);
      setUpFile(null);
      setUpName("");
      void load();
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    } finally {
      setBusy(false);
    }
  }

  async function robotShowOn() {
    const pin = await ensurePin();
    if (!pin) return;
    setBusy(true);
    try {
      await postJson("/api/dance/robot-show", { pin, enabled: true });
      flash("Robot Show is on.");
      void load();
    } catch (e) {
      const m = e instanceof Error ? e.message : String(e);
      if (m.toLowerCase().includes("pin")) forgetPin();
      flash(m, true);
    } finally {
      setBusy(false);
    }
  }

  const progress = st && st.seconds ? Math.min(1, (st.elapsed ?? 0) / st.seconds) : 0;

  return (
    <div className="min-h-[calc(100vh-88px)] bg-[#f7f8f7]">
      <section className="border-b border-[#e0e3e1] bg-white">
        <div className="mx-auto flex max-w-[1400px] flex-wrap items-center gap-4 px-6 py-4 md:px-10">
          <div>
            <div className="h-[3px] w-10 bg-[#009b77]" />
            <h1 className="mt-2 text-[24px] font-bold tracking-[-0.03em] text-[#292f33]">Dance</h1>
          </div>
          <p className="text-[13px] text-[#657078]">G1 dances to music with leg and arm moves – small steps and turns on its spot, its walking controller keeps the balance</p>
        </div>
      </section>

      {msg && (
        <div className="mx-auto max-w-[1400px] px-6 pt-4 md:px-10">
          <div className={`rounded border px-4 py-2 text-[13px] font-semibold ${msg.error ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`}>
            {msg.text}
          </div>
        </div>
      )}

      <div className="mx-auto max-w-[1400px] space-y-6 px-6 py-6 md:px-10">
        {/* now */}
        <section className={`rounded-xl border p-5 ${dancing ? "border-[#009b77] bg-[#eaf7f2]" : "border-[#e0e3e1] bg-white"}`}>
          {dancing && st ? (
            <div className="flex flex-wrap items-center gap-6">
              <div className="text-[44px]">💃</div>
              <div className="min-w-[260px] flex-1">
                <div className="text-[20px] font-bold text-[#292f33]">Dancing: {st.title_en}</div>
                <div className="mt-1 text-[14px] text-[#00866a]">
                  {st.move ? `Now: ${moveLabel(st.move)}` : "Music is starting…"} · {st.done_moves} moves
                </div>
                <div className="mt-3 h-2 w-full overflow-hidden rounded-full bg-white">
                  <div className="h-full rounded-full transition-all" style={{ width: `${progress * 100}%`, background: GREEN }} />
                </div>
              </div>
              <button onClick={() => void stop()} className="rounded-xl bg-[#b42020] px-10 py-4 text-[20px] font-bold text-white hover:bg-[#9a1b1b]">
                ■ STOP
              </button>
            </div>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <span className={`h-3 w-3 rounded-full ${data?.ready ? "bg-[#009b77]" : "bg-[#c99a2e]"}`} />
              <span className="text-[15px] font-bold text-[#292f33]">
                {data?.ready ? "G1 is ready to dance" : "G1 cannot dance right now"}
              </span>
              {!data?.ready && data?.why_not && <span className="text-[13px] text-[#8a5a00]" data-no-translate>– {data.why_not}</span>}
              {!data?.ready && data?.why_not?.includes("demo mode") && (
                <button disabled={busy} onClick={() => void robotShowOn()}
                  className="rounded-lg px-4 py-2 text-[13px] font-bold text-white disabled:opacity-40" style={{ background: GREEN }}>
                  🎭 Switch Robot Show on
                </button>
              )}
              {st && ["done", "stopped", "failed"].includes(st.state) && st.title_en && (
                <span className="ml-auto text-[12px] text-[#657078]" data-no-translate>
                  Last: {st.title_en} – {st.state}{st.message ? ` (${st.message})` : ""}
                </span>
              )}
            </div>
          )}
        </section>

        {/* dances */}
        <section>
          <div className="mb-3 flex items-center gap-3">
            <h2 className="text-[17px] font-bold text-[#292f33]">Dances</h2>
            <button onClick={() => setDraft({ ...EMPTY, music: data?.music[0] ?? "" })}
              className="ml-auto rounded-lg border border-[#d8dde1] bg-white px-4 py-2 text-[13px] font-bold text-[#292f33] hover:border-[#009b77]">
              + New dance
            </button>
          </div>
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {(data?.dances ?? []).map((d) => (
              <div key={d.name} className="flex flex-col rounded-xl border border-[#e0e3e1] bg-white p-5">
                <div className="flex items-start gap-3">
                  <div className="text-[36px] leading-none">{d.emoji}</div>
                  <div className="min-w-0 flex-1">
                    <div className="text-[17px] font-bold text-[#292f33]" data-no-translate>{d.title_en}</div>
                    <div className="text-[12px] text-[#657078]" data-no-translate>{d.title_de} · ♪ {d.music}</div>
                  </div>
                  {!d.builtin && (
                    <div className="flex gap-1">
                      <button onClick={() => setDraft({ ...d })} className="rounded px-2 py-1 text-[12px] text-[#36414b] hover:bg-[#f0f2f3]">Edit</button>
                      <button onClick={() => void saveCustom(own.filter((o) => o.name !== d.name))}
                        className="rounded px-2 py-1 text-[12px] text-[#b42020] hover:bg-[#fdecec]">Delete</button>
                    </div>
                  )}
                </div>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {d.moves.map((m, i) => (
                    <span key={i} className="rounded-full bg-[#f2f5f4] px-2.5 py-1 text-[12px] text-[#36414b]">{moveLabel(m)}</span>
                  ))}
                </div>
                <button
                  disabled={!data?.ready || dancing}
                  onClick={() => void start(d.name)}
                  className="mt-4 rounded-lg px-4 py-2.5 text-[15px] font-bold text-white disabled:opacity-40"
                  style={{ background: GREEN }}
                >
                  ▶ Dance
                </button>
              </div>
            ))}
          </div>
        </section>

        {/* editor */}
        {draft && (
          <section className="rounded-xl border border-[#009b77] bg-white p-5">
            <h2 className="mb-4 text-[17px] font-bold text-[#292f33]">{draft.name && own.some((o) => o.name === draft.name) ? "Edit dance" : "New dance"}</h2>
            <div className="grid gap-3 md:grid-cols-4">
              <input className="rounded border border-[#c6ccd1] px-3 py-2 text-[13px]" placeholder="name (e.g. open-day)"
                value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value.toLowerCase() })} />
              <input className="rounded border border-[#c6ccd1] px-3 py-2 text-[13px]" placeholder="Title (English)"
                value={draft.title_en} onChange={(e) => setDraft({ ...draft, title_en: e.target.value })} />
              <input className="rounded border border-[#c6ccd1] px-3 py-2 text-[13px]" placeholder="Titel (Deutsch)"
                value={draft.title_de} onChange={(e) => setDraft({ ...draft, title_de: e.target.value })} />
              <div className="flex gap-2">
                <input className="w-16 rounded border border-[#c6ccd1] px-2 py-2 text-center text-[16px]" maxLength={4}
                  value={draft.emoji} onChange={(e) => setDraft({ ...draft, emoji: e.target.value })} />
                <select className="flex-1 rounded border border-[#c6ccd1] px-2 py-2 text-[13px]" value={draft.music}
                  onChange={(e) => setDraft({ ...draft, music: e.target.value })}>
                  <option value="">– music –</option>
                  {(data?.music ?? []).map((m) => <option key={m} value={m}>♪ {m}</option>)}
                </select>
              </div>
            </div>
            <div className="mt-4 text-[12px] font-bold uppercase tracking-wide text-[#657078]">Add moves (click)</div>
            <div className="mt-2 flex flex-wrap gap-2">
              {(data?.moves ?? []).map((m) => (
                <button key={m.key} onClick={() => setDraft({ ...draft, moves: [...draft.moves, m.key].slice(0, 30) })}
                  className="rounded-full border border-[#d8dde1] bg-white px-3 py-1.5 text-[13px] hover:border-[#009b77]">
                  + {m.label}
                </button>
              ))}
            </div>
            <div className="mt-4 text-[12px] font-bold uppercase tracking-wide text-[#657078]">Order (click a move to remove it)</div>
            <div className="mt-2 flex min-h-[40px] flex-wrap gap-1.5 rounded-lg bg-[#f7f8f7] p-2">
              {draft.moves.length === 0 && <span className="text-[12px] text-[#8a949c]">No moves yet.</span>}
              {draft.moves.map((m, i) => (
                <button key={i} onClick={() => setDraft({ ...draft, moves: draft.moves.filter((_, k) => k !== i) })}
                  className="rounded-full bg-[#eaf7f2] px-2.5 py-1 text-[12px] text-[#00866a] hover:bg-[#fdecec] hover:text-[#b42020]">
                  {i + 1}. {moveLabel(m)} ✕
                </button>
              ))}
            </div>
            <p className="mt-2 text-[12px] text-[#657078]">Leg moves take 3–8 s (spin: 16 s), arm moves about 4 s. When the list is done before the music ends, it starts again. Put a turn left after a turn right so G1 ends where it started.</p>
            <div className="mt-4 flex justify-end gap-2">
              <button onClick={() => setDraft(null)} className="rounded px-4 py-2 text-[13px] font-semibold text-[#566373] hover:bg-[#f0f2f3]">Cancel</button>
              <button disabled={busy || !draft.name || !draft.music || !draft.moves.length} onClick={() => void saveDraft()}
                className="rounded px-5 py-2 text-[13px] font-bold text-white disabled:opacity-40" style={{ background: GREEN }}>
                Save dance
              </button>
            </div>
          </section>
        )}

        {/* dance from video (simulation) */}
        <DanceVideos />

        {/* music */}
        <section className="rounded-xl border border-[#e0e3e1] bg-white p-5">
          <h2 className="text-[17px] font-bold text-[#292f33]">Music</h2>
          <p className="mt-1 text-[12px] text-[#657078]">
            Built-in beats were made for G1 (free to use). Your own music: .wav or .mp3, only music you are allowed to play.
          </p>
          <div className="mt-3 flex flex-wrap gap-2">
            {(data?.music ?? []).map((m) => (
              <span key={m} className="rounded-full bg-[#f2f5f4] px-3 py-1 text-[12px] text-[#36414b]" data-no-translate>♪ {m}</span>
            ))}
          </div>
          <div className="mt-4 flex flex-wrap items-center gap-3">
            <input type="file" accept=".wav,.mp3,.m4a,.ogg" onChange={(e) => setUpFile(e.target.files?.[0] ?? null)}
              className="text-[13px]" />
            <input className="rounded border border-[#c6ccd1] px-3 py-2 text-[13px]" placeholder="name (optional)"
              value={upName} onChange={(e) => setUpName(e.target.value)} />
            <button disabled={!upFile || busy} onClick={() => void upload()}
              className="rounded-lg border border-[#d8dde1] bg-white px-4 py-2 text-[13px] font-bold text-[#292f33] hover:border-[#009b77] disabled:opacity-40">
              ⬆ Add music
            </button>
          </div>
        </section>

        <p className="text-[12px] text-[#657078]">
          Before dancing: G1 stands in walking mode at its place with about 1.5 m free all around, the Robot Show is on (button above, or the switch in the
          G1 Remote operator screen), and nobody holds the joystick. STOP or someone coming closer than 1 m stops the legs at once; a running arm move finishes in 2–4 s.
        </p>
      </div>
      {pinDialog}
    </div>
  );
}
