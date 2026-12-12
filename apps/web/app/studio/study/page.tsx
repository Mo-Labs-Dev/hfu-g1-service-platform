"use client";

// G1 Studio - Study module: four levels of AI decision authority at four lab stations, sessions in DE or EN.
// Operator page (deck "Session flow", 9 Dec): participant + scenario R1-R4, welcome, then per station
// arrive · E1 + question window · decision sequence · Herr Bejan's reply · E2 · QR, then transition / farewell.
// Every text is spoken word for word; the LLM only answers in the question window (max. 1 min). Log -> CSV.

import { useCallback, useEffect, useState } from "react";
import { apiBase, getJson, postJson, sendJson } from "@/lib/g1api";
import { usePin } from "@/components/studio/usePin";
import FacePointingCard from "./FacePointingCard";
import LiveStage from "./LiveStage";
import MachinesCard from "./MachinesCard";

type Level = "A" | "B" | "C" | "D";
type Station = {
  title: string; decision: string; place: string; ll_side: "left" | "right" | "none"; operator: string;
  explain: string; intro: string; levels: Record<Level, string>; info: string; ll: Record<Level, string>;
  followup: string; values: Record<string, string>; questions?: string[]; survey_url?: string;
};
type Llm = { provider: "local" | "openai"; model: string; max_output_tokens: number };
type Lang = "de" | "en";
type TextKeys = "welcome" | "questions_close" | "qr_text" | "transition" | "farewell" | "ll_name";
type EnTexts = Partial<Record<TextKeys, string>> & { stations?: Record<string, Partial<Station>> };
type Config = {
  version: number; lang: string; ll_name: string; en?: EnTexts; visit_base_url?: string; point_seconds: number; question_seconds: number;
  welcome: string; questions_close: string; qr_text: string; transition: string; farewell: string; llm: Llm;
  station_order: string[]; orders: Record<string, Level[]>; stations: Record<string, Station>;
};
type Plan = { station: string; level: Level; title: string };
type State = {
  active: boolean; busy: boolean; session: string | null; participant: string; order: string; lang?: Lang; station_i: number;
  station: string | null; level: Level | null; phase: string; message: string; plan: Plan[]; next_action: string | null;
  questions_left: number | null; last_q?: string; last_a?: string; suggested?: string[]; say_now?: string; body?: string; ll_seen?: { angle: number; t: number } | null;
  survey_done?: boolean; screen?: "visitor" | "operator";
  script?: { intro: string; text: string; info: string; ll_line: string; level_name: string; decision: string; title: string; operator: string; seq: string };
};
type SessionRow = { session: string; participant: string; order: string; start: string; end: string; events: number; finished: boolean; notes: number };
type Dest = { name: string; title_en: string };

const LEVELS: Level[] = ["A", "B", "C", "D"];
const LEVEL_NAMES: Record<Level, string> = { A: "Assistive", B: "Collaborative", C: "Delegated", D: "Autonomous" };
const STEPS = [
  { action: "welcome", label: "0 · Welcome", hint: "W0 – once at the start" },
  { action: "arrive", label: "1 · Arrive", hint: "G1 walks to the station" },
  { action: "explain", label: "2 · Explain", hint: "E1, then question window (max. 1 min)" },
  { action: "decision", label: "3 · Decision", hint: "Closes questions, intro + level sequence" },
  { action: "reaction", label: "4 · Reply & start", hint: "Herr Bejan replied and the demo started (S4-D: info line)" },
  { action: "followup", label: "5 · Follow-up", hint: "E2 about the outcome" },
  { action: "qr", label: "6 · QR", hint: "QR prompt, G1 waits" },
  { action: "next", label: "Next", hint: "Transition – or farewell after S4" },
];
const PHASE_STEP: Record<string, number> = {
  start: 0, welcoming: 0, ready: 1, arriving: 1, arrived: 2, explaining: 2, questions: 3, deciding: 3,
  await_reaction: 4, informing: 4, reacted: 5, following_up: 5, followed: 6, qr_prompt: 6, at_qr: 7, leaving: 7, done: 8,
};
const PH = /\[(?!LL\])[^\]]+\]/g;
function placeholders(s: Station): string[] {
  const texts = [s.explain, s.intro, s.followup, s.info, ...Object.values(s.levels), ...Object.values(s.ll || {})];
  const out: string[] = [];
  texts.forEach((t) => (t || "").match(PH)?.forEach((m) => { if (!out.includes(m)) out.push(m); }));
  return out;
}
const SHARED: (keyof Station)[] = ["place", "ll_side", "operator", "survey_url"];   // same in both languages
const EMPTY_TEXT = { title: "", decision: "", explain: "", intro: "", info: "", followup: "",
  levels: { A: "", B: "", C: "", D: "" }, ll: { A: "", B: "", C: "", D: "" }, values: {}, questions: [] as string[] };
// station as seen in one language (English: own texts, shared place / side / start step)
const stationIn = (c: Config, sid: string, lang: Lang): Station =>
  lang === "de" ? c.stations[sid] : ({ ...c.stations[sid], ...EMPTY_TEXT, ...(c.en?.stations?.[sid] ?? {}),
    place: c.stations[sid].place, ll_side: c.stations[sid].ll_side, operator: c.stations[sid].operator,
    survey_url: c.stations[sid].survey_url } as Station);
const d_en = (c: Config | null): EnTexts => c?.en ?? {};
const openCount = (c: Config, lang: Lang = "de") => c.station_order.reduce((n, sid) => {
  const s = stationIn(c, sid, lang);
  return n + placeholders(s).filter((k) => !(s.values?.[k] || "").trim()).length;
}, 0);
const input = "w-full rounded border border-[#c6ccd1] px-2.5 py-1.5 text-[13px] text-[#292f33] outline-none focus:border-[#009b77]";
const card = "rounded-lg border border-[#d8dde1] bg-white p-5";
const h2 = "text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]";

export default function StudyPage() {
  const { ensurePin, forgetPin, pinDialog } = usePin();
  const [tab, setTab] = useState<"session" | "scripts" | "log">("session");
  const [cfg, setCfg] = useState<Config | null>(null);
  const [draft, setDraft] = useState<Config | null>(null);
  const [st, setSt] = useState<State | null>(null);
  const [dests, setDests] = useState<Dest[]>([]);
  const [sessions, setSessions] = useState<SessionRow[]>([]);
  const [pid, setPid] = useState("");
  const [order, setOrder] = useState("R1");
  const [lang, setLang] = useState<Lang>("de");          // language of the next session
  const [editLang, setEditLang] = useState<Lang>("de");  // which texts the settings show
  const [note, setNote] = useState("");
  const [msg, setMsg] = useState<{ text: string; error?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);

  const flash = (text: string, error = false) => { setMsg({ text, error }); setTimeout(() => setMsg(null), 7000); };

  const loadCfg = useCallback(async () => {
    const r = await getJson<{ config: Config }>("/api/study/config");
    setCfg(r.config);
    setDraft(JSON.parse(JSON.stringify(r.config)));
  }, []);
  const loadSessions = useCallback(() => {
    getJson<{ sessions: SessionRow[] }>("/api/study/sessions").then((r) => setSessions(r.sessions)).catch(() => undefined);
  }, []);

  useEffect(() => {
    void loadCfg().catch((e) => flash(String(e), true));
    getJson<Dest[]>("/api/map/destinations").then(setDests).catch(() => undefined);
    loadSessions();
  }, [loadCfg, loadSessions]);

  useEffect(() => {
    const t = setInterval(() => { getJson<State>("/api/study/state", 3000).then(setSt).catch(() => undefined); }, 700);
    return () => clearInterval(t);
  }, []);
  useEffect(() => { if (st && !st.active) loadSessions(); }, [st?.active, loadSessions]); // eslint-disable-line react-hooks/exhaustive-deps

  async function withPin(run: (pin: string) => Promise<void>) {
    const pin = await ensurePin();
    if (!pin) return;
    setBusy(true);
    try {
      await run(pin);
    } catch (e) {
      const text = e instanceof Error ? e.message : String(e);
      if (/PIN/i.test(text)) forgetPin();
      flash(text, true);
    } finally {
      setBusy(false);
    }
  }

  const start = () => withPin(async (pin) => { setSt(await postJson<State>("/api/study/start", { pin, participant: pid, order, lang })); });
  const act = (action: string) => withPin(async (pin) => { setSt(await postJson<State>("/api/study/action", { pin, action })); });
  const stop = async () => { try { setSt(await postJson<State>("/api/study/stop", {})); } catch (e) { flash(String(e), true); } };
  const [jump, setJump] = useState(0);
  const [visitUrl, setVisitUrl] = useState("");
  useEffect(() => {
    if (!st?.active) { setVisitUrl(""); return; }
    getJson<{ url: string }>("/api/study/visit/url").then((r) => setVisitUrl(r.url)).catch(() => setVisitUrl(""));
  }, [st?.active, st?.session]);
  const goto = () => withPin(async (pin) => { setSt(await postJson<State>("/api/study/goto", { pin, index: jump })); flash("Jumped – logged as a deviation."); });
  const addNote = async () => {
    if (!note.trim()) return;
    try { setSt(await postJson<State>("/api/study/note", { text: note })); setNote(""); flash("Note saved in the log."); } catch (e) { flash(String(e), true); }
  };
  // ---- stations and scenarios: add, remove, reorder (each scenario keeps one level per station)
  const nextId = (keys: string[], prefix: string) =>
    prefix + (Math.max(0, ...keys.map((k) => Number(k.replace(prefix, "")) || 0)) + 1);
  const addStation = () => setDraft((d) => {
    if (!d) return d;
    const sid = nextId(Object.keys(d.stations), "S");
    const st: Station = { title: "New station", decision: "", place: "", ll_side: "right", operator: "", explain: "",
      intro: "", levels: { A: "", B: "", C: "", D: "" }, info: "", ll: { A: "", B: "", C: "", D: "" }, followup: "",
      values: {}, questions: [], survey_url: "" };
    const orders = Object.fromEntries(Object.entries(d.orders).map(([r, o]) => [r, [...o, "A" as Level]]));
    return { ...d, stations: { ...d.stations, [sid]: st }, station_order: [...d.station_order, sid], orders };
  });
  const removeStation = (sid: string) => {
    if (!draft || draft.station_order.length <= 1) return;
    if (!window.confirm(`Remove ${sid} · ${draft.stations[sid].title}? (Save to keep the change)`)) return;
    setDraft((d) => {
      if (!d) return d;
      const i = d.station_order.indexOf(sid);
      const stations = { ...d.stations }; delete stations[sid];
      const enSt = { ...(d.en?.stations ?? {}) }; delete enSt[sid];
      const orders = Object.fromEntries(Object.entries(d.orders).map(([r, o]) => [r, o.filter((_, j) => j !== i)]));
      return { ...d, stations, station_order: d.station_order.filter((x) => x !== sid), orders,
        en: { ...(d.en ?? {}), stations: enSt } };
    });
  };
  const moveStation = (sid: string, dir: -1 | 1) => setDraft((d) => {
    if (!d) return d;
    const i = d.station_order.indexOf(sid), j = i + dir;
    if (j < 0 || j >= d.station_order.length) return d;
    const swap = <T,>(a: T[]) => { const b = [...a]; [b[i], b[j]] = [b[j], b[i]]; return b; };
    return { ...d, station_order: swap(d.station_order),
      orders: Object.fromEntries(Object.entries(d.orders).map(([r, o]) => [r, swap(o)])) };
  });
  const addScenario = () => setDraft((d) => {
    if (!d) return d;
    const r = nextId(Object.keys(d.orders), "R");
    return { ...d, orders: { ...d.orders, [r]: d.station_order.map((_, i) => LEVELS[i % 4]) } };
  });
  const removeScenario = (r: string) => setDraft((d) => {
    if (!d || Object.keys(d.orders).length <= 1) return d;
    const orders = { ...d.orders }; delete orders[r];
    return { ...d, orders };
  });

  const saveCfg = () => withPin(async (pin) => {
    const r = await sendJson<{ config: Config }>("PUT", "/api/study/config", { pin, config: draft });
    setCfg(r.config);
    setDraft(JSON.parse(JSON.stringify(r.config)));
    flash("Study settings saved.");
  });

  // edits go to the German texts or to the English ones; place, side and start step are shared
  const setStation = (sid: string, patch: Partial<Station>) =>
    setDraft((d) => {
      if (!d) return d;
      const shared: Partial<Station> = {};
      const texts: Partial<Station> = {};
      (Object.keys(patch) as (keyof Station)[]).forEach((k) => {
        (SHARED.includes(k) || editLang === "de" ? shared : texts as Record<string, unknown>)[k] = patch[k] as never;
      });
      const stations = { ...d.stations, [sid]: { ...d.stations[sid], ...shared } };
      if (editLang === "de" || Object.keys(texts).length === 0) return { ...d, stations };
      const en = d.en ?? {};
      return { ...d, stations, en: { ...en, stations: { ...(en.stations ?? {}), [sid]: { ...(en.stations?.[sid] ?? {}), ...texts } } } };
    });
  const gText = (k: TextKeys): string => (editLang === "en" ? d_en(draft)[k] ?? "" : (draft ? draft[k] : "")) as string;
  const sText = (k: TextKeys, v: string) =>
    setDraft((d) => (!d ? d : editLang === "en" ? { ...d, en: { ...(d.en ?? {}), [k]: v } } : { ...d, [k]: v }));
  const dirty = JSON.stringify(cfg) !== JSON.stringify(draft);
  const active = !!st?.active;
  const stepIdx = st ? PHASE_STEP[st.phase] ?? -1 : -1;

  return (
    <div className="min-h-[calc(100vh-88px)] bg-[#f7f8f7]">
      {pinDialog}
      <section className="border-b border-[#e0e3e1] bg-white">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-4 px-6 py-4 md:px-10">
          <div>
            <div className="h-[3px] w-10 bg-[#009b77]" />
            <h1 className="mt-2 text-[24px] font-bold tracking-[-0.03em] text-[#292f33]">Study</h1>
          </div>
          <p className="text-[13px] text-[#657078]">AI decision authority at four lab stations</p>
          <div className="ml-auto flex overflow-hidden rounded border border-[#c6ccd1] text-[12px] font-bold">
            {([["session", "Session"], ["scripts", "Scripts & settings"], ["log", "Log"]] as const).map(([k, l]) => (
              <button key={k} onClick={() => setTab(k)} className={`px-4 py-2 ${tab === k ? "bg-[#009b77] text-white" : "bg-white text-[#36414b]"}`}>{l}</button>
            ))}
          </div>
          {active && (
            <button onClick={() => void stop()} className="rounded bg-[#c62828] px-5 py-2 text-[14px] font-bold text-white shadow hover:bg-[#a51f1f]">■ STOP</button>
          )}
        </div>
      </section>

      {msg && (
        <div className="mx-auto max-w-[1500px] px-6 pt-4 md:px-10">
          <div className={`rounded border px-4 py-2 text-[13px] font-semibold ${msg.error ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`}>{msg.text}</div>
        </div>
      )}

      <div className="mx-auto max-w-[1500px] px-6 py-6 md:px-10">
        {/* ---------------------------------------------------------------- SESSION */}
        {tab === "session" && cfg && (
          !active ? (
            <section className={`${card} max-w-[760px]`}>
              <h2 className={h2}>New session</h2>
              {st?.phase === "done" && <div className="mt-2 text-[13px] font-semibold text-[#00866a]">Last session finished ({st.participant}, {st.order}).</div>}
              <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-3">
                <label className="text-[12px] font-semibold text-[#566373]">Participant ID
                  <input className={`${input} mt-1`} maxLength={30} placeholder="e.g. P01" value={pid} onChange={(e) => setPid(e.target.value)} />
                </label>
                <label className="text-[12px] font-semibold text-[#566373]">Scenario
                  <select className={`${input} mt-1`} value={order} onChange={(e) => setOrder(e.target.value)}>
                    {Object.keys(cfg.orders).map((r) => <option key={r} value={r}>{r}</option>)}
                  </select>
                </label>
                <label className="text-[12px] font-semibold text-[#566373]">Language
                  <select className={`${input} mt-1`} value={lang} onChange={(e) => setLang(e.target.value as Lang)}>
                    <option value="de">Deutsch</option>
                    <option value="en">English</option>
                  </select>
                </label>
              </div>
              <table className="mt-4 w-full text-[12px]">
                <tbody>
                  {cfg.station_order.map((sid, i) => {
                    const lv = cfg.orders[order]?.[i] as Level | undefined;
                    return (
                      <tr key={sid} className="border-t border-[#eef0ee]">
                        <td className="py-1.5 font-bold text-[#36414b]">{sid}</td>
                        <td className="py-1.5 text-[#36414b]">{cfg.stations[sid].title}</td>
                        <td className="py-1.5 font-semibold text-[#00866a]">{lv} · {lv && LEVEL_NAMES[lv]}</td>
                        <td className="py-1.5 text-[11px] text-[#9a5b00]">{cfg.stations[sid].place ? "" : "no place set"}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
              {openCount(cfg, lang) > 0 && (
                <div className="mt-3 rounded border border-[#f2d9a8] bg-[#fffaf0] px-3 py-2 text-[12px] font-semibold text-[#9a5b00]">
                  {openCount(cfg, lang)} placeholder(s) still open ([Programm 1], [Bauteil 2] …) – fill them in “Scripts &amp; settings” before the pilot.
                </div>
              )}
              <ul className="mt-4 list-disc pl-5 text-[12px] text-[#566373]">
                <li>Herr Bejan waits at the first station; G1 stands at S1 in walking mode, remote in the operator&apos;s hand.</li>
                <li>The LLM only answers in the question window after E1 (max. {cfg.question_seconds} s, {cfg.llm.provider === "openai" ? `OpenAI ${cfg.llm.model}` : "local model"}).</li>
              </ul>
              <button onClick={() => void start()} disabled={busy || !pid.trim()}
                className="mt-4 rounded bg-[#009b77] px-6 py-2.5 text-[14px] font-bold text-white disabled:opacity-40">▶ Start session</button>
            </section>
          ) : (
            <div className="space-y-6">
            <LiveStage phase={st?.phase ?? ""} sayNow={st?.say_now} body={st?.body} questionsLeft={st?.questions_left ?? null}
              questionSeconds={cfg.question_seconds} stationI={st?.station_i ?? 0}
              stations={(st?.plan ?? []).map((p) => ({ id: p.station, title: cfg.stations[p.station]?.title ?? p.station }))}
              lastQ={st?.last_q} lastA={st?.last_a} title={st?.script?.title ?? st?.station ?? ""} llSeen={st?.ll_seen} />
            <div className="grid grid-cols-1 gap-6 xl:grid-cols-[1fr_420px]">
              <section className={card}>
                <div className="flex flex-wrap items-baseline gap-3">
                  <span className="text-[20px] font-bold text-[#292f33]">{st?.script?.title ?? st?.station}</span>
                  <span className="rounded bg-[#eaf7f2] px-2 py-0.5 text-[12px] font-bold text-[#00866a]">Level {st?.level} · {st?.script?.level_name}</span>
                  <span className="text-[12px] text-[#657078]">{st?.participant} · {st?.order} · {(st?.lang ?? "de").toUpperCase()} · station {(st?.station_i ?? 0) + 1} of {st?.plan.length}</span>
                </div>
                <div className="mt-1 text-[13px] text-[#566373]">Decision: {st?.script?.decision}</div>

                <div className="mt-4 grid grid-cols-2 gap-2 md:grid-cols-8">
                  {STEPS.map((s, i) => (
                    <div key={s.action} className={`rounded border px-2 py-2 text-[11px] ${i < stepIdx ? "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]" : i === stepIdx ? "border-[#009b77] bg-white font-bold text-[#292f33]" : "border-[#e0e3e1] text-[#8a949c]"}`}>
                      <div className="font-bold">{s.label}</div><div>{s.hint}</div>
                    </div>
                  ))}
                </div>

                {st?.next_action ? (
                  <button onClick={() => void act(st.next_action!)} disabled={busy}
                    className="mt-5 w-full rounded-lg bg-[#009b77] py-4 text-[18px] font-bold text-white disabled:opacity-40">
                    ▶ {STEPS.find((s) => s.action === st.next_action)?.label} – {STEPS.find((s) => s.action === st.next_action)?.hint}
                  </button>
                ) : (
                  <div className="mt-5 rounded-lg bg-[#f4f5f4] py-4 text-center text-[15px] font-semibold text-[#566373]">G1 is busy … ({st?.phase})</div>
                )}
                {st?.phase === "questions" && st.questions_left !== null && (
                  <div className={`mt-3 rounded px-3 py-2 text-[14px] font-bold ${st.questions_left > 10 ? "bg-[#eaf7f2] text-[#00866a]" : "bg-[#fdf0f0] text-[#a33]"}`}>
                    Question window: {st.questions_left > 0 ? `${st.questions_left} s left` : "time is up – G1 answers no more questions; press Decision"}
                  </div>
                )}
                {st?.message && <div className="mt-3 text-[13px] font-semibold text-[#9a5b00]">{st.message}</div>}
                {st?.script?.operator && (
                  <div className="mt-3 rounded border border-[#d8dde1] bg-[#f7f8f7] px-3 py-2 text-[13px] text-[#36414b]">
                    <span className="text-[11px] font-bold text-[#8a949c]">START STEP AT THIS STATION</span><br />{st.script.operator}
                  </div>
                )}

                {st?.screen === "visitor" && (
                  <div className="mt-3 rounded border border-[#d8dde1] bg-[#f7f8f7] px-3 py-2 text-[12px] font-semibold text-[#566373]">
                    The tablet shows the visitor screen now ({st.phase === "questions" ? "questions" : "questionnaire"}).
                  </div>
                )}
                {st?.survey_done && (
                  <div className="mt-3 rounded border border-[#bfe3d6] bg-[#eaf7f2] px-3 py-2 text-[13px] font-semibold text-[#00866a]">
                    ✓ Participant finished the questionnaire on the tablet.
                  </div>
                )}
                {st?.last_q && (
                  <div className="mt-3 rounded border border-[#bfe3d6] bg-[#f3fbf8] px-3 py-2 text-[13px] text-[#36414b]">
                    <span className="text-[11px] font-bold text-[#00866a]">VISITOR ASKED ON THE TABLET</span><br />{st.last_q}
                    <br /><span className="text-[11px] font-bold text-[#00866a]">G1 ANSWERED</span><br />{st.last_a || "…"}
                  </div>
                )}
                <div className="mt-3 flex items-center gap-2 text-[12px] text-[#566373]">
                  <span className="font-semibold">Jump to station</span>
                  <select className={`${input} max-w-[260px]`} value={jump} onChange={(e) => setJump(Number(e.target.value))}>
                    {(st?.plan ?? []).map((p, i) => <option key={p.station} value={i}>{p.station} · {p.title} · {p.level}</option>)}
                  </select>
                  <button onClick={() => void goto()} disabled={busy || !!st?.busy}
                    className="rounded border border-[#c6ccd1] px-3 py-1.5 font-bold text-[#36414b] disabled:opacity-40">Jump</button>
                  <span className="text-[11px] text-[#8a949c]">after a problem only – logged as a deviation</span>
                </div>
                <div className="mt-5 flex gap-2">
                  <input className={input} maxLength={300} placeholder="Note a deviation for the log (e.g. participant interrupted)" value={note}
                    onChange={(e) => setNote(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void addNote(); }} />
                  <button onClick={() => void addNote()} className="rounded border border-[#c6ccd1] px-4 text-[12px] font-bold text-[#36414b]">Add note</button>
                </div>
              </section>

              <aside className="space-y-4">
                <section className={card}>
                  <h2 className={h2}>Script at this station</h2>
                  <div className="mt-2 space-y-2 text-[13px] text-[#292f33]">
                    <p><span className="text-[11px] font-bold text-[#8a949c]">G1 · INTRO</span><br />{st?.script?.intro}</p>
                    <p><span className="text-[11px] font-bold text-[#8a949c]">G1 · {st?.script?.seq}</span><br />{st?.script?.text}</p>
                    <p className="rounded bg-[#fffaf0] p-2"><span className="text-[11px] font-bold text-[#9a5b00]">HERR BEJAN REPLIES</span><br />{st?.script?.ll_line}</p>
                    {st?.script?.info && <p><span className="text-[11px] font-bold text-[#8a949c]">G1 · AFTER THE START (LEVEL D)</span><br />{st.script.info}</p>}
                  </div>
                </section>
                <section className={card}>
                  <h2 className={h2}>Audience page (visitors&apos; phones)</h2>
                  {/* eslint-disable-next-line @next/next/no-img-element */}
                  <img src={`${apiBase()}/api/study/visit/qr.png?s=${st?.session ?? ""}`} alt="QR code for the audience page"
                    className="mx-auto mt-2 h-[180px] w-[180px]" />
                  {visitUrl && <div className="mt-1 break-all text-center text-[11px] text-[#657078]">{visitUrl}</div>}
                  <div className="mt-1 text-center text-[11px] text-[#8a949c]">
                    {visitUrl.startsWith("https://") ? "Secure online link – works on mobile data, voice works." : "Online link is off – phones must be on the lab Wi-Fi (start g1-audience on the Thor)."}
                  </div>
                </section>
                <section className={card}>
                  <h2 className={h2}>Session plan</h2>
                  <div className="mt-2 space-y-1 text-[12px]">
                    {st?.plan.map((p, i) => (
                      <div key={p.station} className={`flex justify-between rounded px-2 py-1 ${i === st.station_i ? "bg-[#eaf7f2] font-bold" : ""}`}>
                        <span>{p.station} · {p.title}</span><span>{p.level} · {LEVEL_NAMES[p.level]}</span>
                      </div>
                    ))}
                  </div>
                </section>
              </aside>
            </div>
            </div>
          )
        )}

        {/* ---------------------------------------------------------------- SCRIPTS & SETTINGS */}
        {tab === "scripts" && draft && (
          <div className="space-y-6">
            <section className={card}>
              <div className="flex items-center justify-between">
                <h2 className={h2}>General</h2>
                <div className="ml-auto mr-3 flex items-center gap-2 text-[12px] font-semibold text-[#566373]">
                  Texts:
                  <div className="flex overflow-hidden rounded border border-[#c6ccd1] font-bold">
                    {(["de", "en"] as Lang[]).map((l) => (
                      <button key={l} onClick={() => setEditLang(l)}
                        className={`px-3 py-1.5 ${editLang === l ? "bg-[#009b77] text-white" : "bg-white text-[#36414b]"}`}>
                        {l === "de" ? "Deutsch" : "English"}
                      </button>
                    ))}
                  </div>
                </div>
                <button onClick={() => void saveCfg()} disabled={busy || !dirty || active}
                  className="rounded bg-[#009b77] px-5 py-2 text-[13px] font-bold text-white disabled:opacity-40">Save settings</button>
              </div>
              {active && <div className="mt-1 text-[12px] text-[#9a5b00]">A session is running – settings can be changed afterwards.</div>}
              <div className="mt-1 text-[12px] text-[#657078]">
                {editLang === "en" ? "Editing the English texts. Empty fields fall back to the German text. " : "Editing the German texts (study original). "}
                Place, lab manager side and start step are the same in both languages.
              </div>
              <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-4">
                <label className="text-[12px] font-semibold text-[#566373] md:col-span-2">Audience page address (empty = automatic)
                  <input className={`${input} mt-1`} placeholder="http://10.150.68.160:8000" value={draft.visit_base_url ?? ""}
                    onChange={(e) => setDraft({ ...draft, visit_base_url: e.target.value })} />
                </label>
                <label className="text-[12px] font-semibold text-[#566373]">Lab manager [LL]
                  <input className={`${input} mt-1`} value={gText("ll_name")} onChange={(e) => sText("ll_name", e.target.value)} />
                </label>
                <label className="text-[12px] font-semibold text-[#566373]">Pointing time (s)
                  <input type="number" min={0.5} max={6} step={0.5} className={`${input} mt-1`} value={draft.point_seconds}
                    onChange={(e) => setDraft({ ...draft, point_seconds: Number(e.target.value) })} />
                </label>
                <label className="text-[12px] font-semibold text-[#566373]">Question window (s)
                  <input type="number" min={15} max={300} step={5} className={`${input} mt-1`} value={draft.question_seconds}
                    onChange={(e) => setDraft({ ...draft, question_seconds: Number(e.target.value) })} />
                </label>
              </div>
              <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                {([["welcome", "W0 · Welcome"], ["questions_close", "Closing line of the question window"],
                  ["qr_text", "Sx-QR · QR prompt"], ["transition", "T1–T3 · Transition"], ["farewell", "F0 · Farewell"]] as const).map(([k, l]) => (
                  <label key={k} className="text-[12px] font-semibold text-[#566373]">{l}
                    <textarea rows={k === "welcome" ? 3 : 2} className={`${input} mt-1`} value={gText(k)} onChange={(e) => sText(k, e.target.value)} />
                  </label>
                ))}
              </div>
            </section>

            <MachinesCard withPin={withPin} flash={flash} busy={busy} sessionActive={!!active}
              stations={cfg.station_order.map((sid) => ({ id: sid, title: cfg.stations[sid]?.title ?? sid }))} />

            <FacePointingCard withPin={withPin} flash={flash} busy={busy} sessionActive={!!active} />

            <section className={card}>
              <h2 className={h2}>Question window – language model</h2>
              <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-3">
                <label className="text-[12px] font-semibold text-[#566373]">Model provider
                  <select className={`${input} mt-1`} value={draft.llm.provider} onChange={(e) => setDraft({ ...draft, llm: { ...draft.llm, provider: e.target.value as Llm["provider"] } })}>
                    <option value="local">Local model on the Thor (offline)</option>
                    <option value="openai">OpenAI (Nick&apos;s key, online)</option>
                  </select>
                </label>
                <label className="text-[12px] font-semibold text-[#566373]">OpenAI model ID
                  <input className={`${input} mt-1`} value={draft.llm.model} onChange={(e) => setDraft({ ...draft, llm: { ...draft.llm, model: e.target.value } })} />
                </label>
                <label className="text-[12px] font-semibold text-[#566373]">Max. answer tokens
                  <input type="number" min={40} max={1000} step={10} className={`${input} mt-1`} value={draft.llm.max_output_tokens}
                    onChange={(e) => setDraft({ ...draft, llm: { ...draft.llm, max_output_tokens: Number(e.target.value) } })} />
                </label>
              </div>
              <p className="mt-2 text-[12px] text-[#657078]">OpenAI uses Nick&apos;s system prompt with the station&apos;s E1 text as facts (never E2). The API key is only read from the environment variable OPENAI_API_KEY on the Thor – never entered here. Visitor speech goes to OpenAI: it must be in the consent form. If OpenAI fails, G1 says: “Das kann Ihnen das Team nach dem Rundgang genauer beantworten.”</p>
            </section>

            <section className={card}>
              <h2 className={h2}>Scenarios (level per station)</h2>
              <p className="mt-1 text-[12px] text-[#657078]">Williams design from Nick&apos;s deck: R1 = P01, P05 … · R2 = P02, P06 … · R3 = P03, P07 … · R4 = P04, P08 … With exactly 4 stations every scenario must use A–D once; with more stations levels may repeat.</p>
              <table className="mt-3 text-[13px]">
                <thead><tr><th />{draft.station_order.map((sid) => <th key={sid} className="px-3 text-left text-[12px] text-[#566373]">{sid} · {draft.stations[sid].title}</th>)}</tr></thead>
                <tbody>
                  {Object.keys(draft.orders).map((r) => (
                    <tr key={r}>
                      <td className="pr-3 font-bold text-[#36414b]">
                        {r}
                        {Object.keys(draft.orders).length > 1 && (
                          <button onClick={() => removeScenario(r)} title="Remove scenario" className="ml-2 text-[11px] text-[#a33]">✕</button>
                        )}
                      </td>
                      {draft.station_order.map((sid, i) => (
                        <td key={sid} className="px-3 py-1">
                          <select className={input} value={draft.orders[r][i]}
                            onChange={(e) => { const o = [...draft.orders[r]]; o[i] = e.target.value as Level; setDraft({ ...draft, orders: { ...draft.orders, [r]: o } }); }}>
                            {LEVELS.map((l) => <option key={l} value={l}>{l} · {LEVEL_NAMES[l]}</option>)}
                          </select>
                        </td>
                      ))}
                    </tr>
                  ))}
                </tbody>
              </table>
              <button onClick={addScenario} className="mt-3 rounded border border-[#c6ccd1] px-3 py-1.5 text-[12px] font-bold text-[#36414b]">+ Add scenario</button>
            </section>

            {draft.station_order.map((sid, si) => {
              const s = stationIn(draft, sid, editLang);
              return (
                <section key={sid} className={card}>
                  <div className="flex flex-wrap items-center gap-3">
                    <h2 className={h2}>{sid}</h2>
                    <input className={`${input} max-w-[220px]`} value={s.title} onChange={(e) => setStation(sid, { title: e.target.value })} />
                    <input className={`${input} max-w-[320px]`} value={s.decision} onChange={(e) => setStation(sid, { decision: e.target.value })} />
                    <div className="ml-auto flex gap-1 text-[12px] font-bold">
                      <button onClick={() => moveStation(sid, -1)} disabled={si === 0} title="Move up"
                        className="rounded border border-[#c6ccd1] px-2 py-1 disabled:opacity-30">↑</button>
                      <button onClick={() => moveStation(sid, 1)} disabled={si === draft.station_order.length - 1} title="Move down"
                        className="rounded border border-[#c6ccd1] px-2 py-1 disabled:opacity-30">↓</button>
                      <button onClick={() => removeStation(sid)} disabled={draft.station_order.length <= 1} title="Remove station"
                        className="rounded border border-[#f0c4c4] px-2 py-1 text-[#a33] disabled:opacity-30">✕ Remove</button>
                    </div>
                  </div>
                  <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-3">
                    <label className="text-[12px] font-semibold text-[#566373]">Place (where G1 stops)
                      <select className={`${input} mt-1`} value={s.place} onChange={(e) => setStation(sid, { place: e.target.value })}>
                        <option value="">– not set –</option>
                        {dests.map((d) => <option key={d.name} value={d.name}>{d.title_en}</option>)}
                      </select>
                    </label>
                    <label className="text-[12px] font-semibold text-[#566373]">Lab manager stands … of G1 (if the camera does not see him)
                      <select className={`${input} mt-1`} value={s.ll_side} onChange={(e) => setStation(sid, { ll_side: e.target.value as Station["ll_side"] })}>
                        <option value="right">right (G1 points right)</option>
                        <option value="left">left (G1 points left)</option>
                        <option value="none">no pointing</option>
                      </select>
                    </label>
                    <label className="text-[12px] font-semibold text-[#566373]">Start step (who starts what)
                      <input className={`${input} mt-1`} value={s.operator} onChange={(e) => setStation(sid, { operator: e.target.value })} />
                    </label>
                  </div>
                  <label className="mt-3 block text-[12px] font-semibold text-[#566373]">{sid}-E1 · Explanation part 1 (also the facts for the question window)
                    <textarea rows={6} className={`${input} mt-1`} value={s.explain} onChange={(e) => setStation(sid, { explain: e.target.value })} />
                  </label>
                  <label className="mt-3 block text-[12px] font-semibold text-[#566373]">Intro (same in all levels)
                    <input className={`${input} mt-1`} value={s.intro} onChange={(e) => setStation(sid, { intro: e.target.value })} />
                  </label>
                  <div className="mt-3 grid grid-cols-1 gap-3 md:grid-cols-2">
                    {LEVELS.map((lv) => (
                      <div key={lv} className="rounded border border-[#eef0ee] p-2">
                        <label className="text-[12px] font-semibold text-[#566373]">{sid}-{lv} · {LEVEL_NAMES[lv]} – G1 says
                          <textarea rows={2} className={`${input} mt-1`} value={s.levels[lv]}
                            onChange={(e) => setStation(sid, { levels: { ...s.levels, [lv]: e.target.value } })} />
                        </label>
                        <label className="mt-1 block text-[11px] font-semibold text-[#9a5b00]">Herr Bejan replies
                          <input className={`${input} mt-1`} value={s.ll?.[lv] ?? ""}
                            onChange={(e) => setStation(sid, { ll: { ...s.ll, [lv]: e.target.value } })} />
                        </label>
                      </div>
                    ))}
                  </div>
                  <label className="mt-3 block text-[12px] font-semibold text-[#566373]">Level D – info line after the start (S4 only; empty = none)
                    <input className={`${input} mt-1`} value={s.info} onChange={(e) => setStation(sid, { info: e.target.value })} />
                  </label>
                  <label className="mt-3 block text-[12px] font-semibold text-[#566373]">{sid}-E2 · Explanation part 2 (after the reply, same in all levels)
                    <textarea rows={4} className={`${input} mt-1`} value={s.followup} onChange={(e) => setStation(sid, { followup: e.target.value })} />
                  </label>
                  <label className="mt-3 block text-[12px] font-semibold text-[#566373]">Questionnaire link (behind the QR code – opens on the tablet; empty = participants scan the QR code)
                    <input className={`${input} mt-1`} placeholder="https://…" value={s.survey_url ?? ""} onChange={(e) => setStation(sid, { survey_url: e.target.value })} />
                  </label>
                  <label className="mt-3 block text-[12px] font-semibold text-[#566373]">Suggested visitor questions on the tablet (one per line, max. 6 – never about options or decisions)
                    <textarea rows={3} className={`${input} mt-1`} value={(s.questions ?? []).join("\n")}
                      onChange={(e) => setStation(sid, { questions: e.target.value.split("\n") })} />
                  </label>
                  {placeholders(s).length > 0 && (
                    <div className="mt-3 rounded border border-[#f2d9a8] bg-[#fffaf0] p-2">
                      <div className="text-[12px] font-semibold text-[#9a5b00]">Placeholders – what G1 says instead (open ones are spoken without brackets)</div>
                      <div className="mt-1 grid grid-cols-1 gap-2 md:grid-cols-3">
                        {placeholders(s).map((k) => (
                          <label key={k} className="text-[11px] text-[#657078]" data-no-translate>{k}
                            <input className={input} value={s.values?.[k] ?? ""} placeholder="not set yet"
                              onChange={(e) => setStation(sid, { values: { ...s.values, [k]: e.target.value } })} />
                          </label>
                        ))}
                      </div>
                    </div>
                  )}
                  <p className="mt-2 text-[11px] text-[#8a949c]">[LL] = lab manager: G1 says the name and points to him. Text is spoken word for word.</p>
                </section>
              );
            })}
            <button onClick={addStation}
              className="w-full rounded-lg border-2 border-dashed border-[#9fd9c8] bg-white py-4 text-[14px] font-bold text-[#00866a]">
              + Add station
            </button>

          </div>
        )}

        {/* ---------------------------------------------------------------- LOG */}
        {tab === "log" && (
          <section className={card}>
            <div className="flex items-center justify-between">
              <h2 className={h2}>Sessions</h2>
              <a href={`${apiBase()}/api/study/log.csv`} className="rounded bg-[#009b77] px-4 py-2 text-[12px] font-bold text-white">⬇ All sessions (CSV)</a>
            </div>
            <table className="mt-3 w-full text-[12px]">
              <thead className="text-left text-[#566373]"><tr><th>Participant</th><th>Scenario</th><th>Start</th><th>End</th><th>Status</th><th>Notes</th><th /></tr></thead>
              <tbody>
                {sessions.length === 0 && <tr><td colSpan={7} className="py-3 text-[#8a949c]">No sessions yet.</td></tr>}
                {sessions.map((s) => (
                  <tr key={s.session} className="border-t border-[#eef0ee]">
                    <td className="py-1.5 font-bold">{s.participant}</td><td>{s.order}</td><td>{s.start}</td><td>{s.end}</td>
                    <td className={s.finished ? "text-[#00866a]" : "text-[#9a5b00]"}>{s.finished ? "finished" : "stopped / open"}</td>
                    <td>{s.notes}</td>
                    <td><a className="font-bold text-[#00866a] underline" href={`${apiBase()}/api/study/log.csv?session=${s.session}`}>CSV</a></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        )}
      </div>
    </div>
  );
}
