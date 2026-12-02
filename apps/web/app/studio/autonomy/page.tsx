"use client";

// G1 Studio - Autonomy
// The G1 brain: what G1 is doing, what it may do by itself, and the health of every service.
//  - STOP ALL (no PIN) / Go home
//  - autonomy switch + policies (battery -> home, return home after N min, stop when position lost, voice commands)
//  - health watchdog: every service, self-healing for non-motion services, buttons for the rest

import { useCallback, useEffect, useState, type ReactNode } from "react";
import { getJson, postJson, sendJson } from "@/lib/g1api";
import { usePin } from "@/components/studio/usePin";

type Check = { id: string; label: string; state: "ok" | "warn" | "fail" | "off" | null; detail: string; restarts: number; auto: boolean; ever_ok: boolean };
type Settings = {
  enabled: boolean; auto_restart: boolean; go_home_on_critical_battery: boolean; return_home_after_min: number;
  stop_on_position_lost: boolean; voice_commands: boolean; home_radius_m: number; walk_engine: "classic" | "nav2";
  auto_walking_mode?: boolean;
};
type WalkMode = { state: "off" | "waiting" | "arming" | "starting" | "running" | "ready" | "failed"; message: string; tries: number };
const WALKMODE: Record<WalkMode["state"], [string, string, string]> = {
  off: ["⏸", "Automatic start is off", "bg-[#f4f5f4] text-[#566373]"],
  waiting: ["🕹️", "Waiting for G1", "bg-[#f4f5f4] text-[#36414b]"],
  arming: ["⏳", "Getting ready", "bg-[#fff4de] text-[#9a6200]"],
  starting: ["🔄", "Starting walking mode", "bg-[#fff4de] text-[#9a6200]"],
  running: ["🔄", "Checking position", "bg-[#fff4de] text-[#9a6200]"],
  ready: ["✅", "Walking mode ready", "bg-[#eaf7f2] text-[#00866a]"],
  failed: ["⚠️", "Needs you", "bg-[#fdf0f0] text-[#a33]"],
};
type Brain = { state: string; detail: string; for_s: number; away_for_s: number | null; last_action: string; settings: Settings };
type Health = { overall: string; checks: Check[]; robot: { fsm?: number; estop?: boolean; joystick?: boolean; battery?: number; guide_state?: string; localization?: string }; updated: string | null };
type Data = { brain: Brain | null; health: Health | null; settings: Settings; walkmode?: WalkMode; service_control: { running: string | null; last: { label?: string; ok?: boolean; finished?: string }; output: string[] } };

const STATE_TEXT: Record<string, [string, string]> = {
  starting: ["⏳", "Starting up"],
  offline: ["⚠️", "Walking control offline"],
  safety_stop: ["🛑", "E-stop active"],
  manual: ["🎮", "Manual control"],
  walking: ["🚶", "Walking"],
  going_home: ["🏠", "Going home"],
  pointing: ["👉", "Pointing"],
  show: ["🎬", "Running a show"],
  talking: ["💬", "Talking with a visitor"],
  idle_home: ["🤖", "Ready at HOME"],
  idle_away: ["📍", "Standing away from HOME"],
  lost: ["❓", "Position lost"],
};
const DOT: Record<string, string> = { ok: "bg-[#009b77]", warn: "bg-[#e0a100]", fail: "bg-[#c62828]", off: "bg-[#c6ccd1]" };
const COMMANDS: [string, string, string][] = [
  ["Stop", "“stop” · “bleib stehen”", "Stops walking, arm and show at once. Always works."],
  ["Go home", "“go home” · “geh nach Hause”", "Walks back to HOME (needs guide mode + good position)."],
  ["Battery", "“how is your battery?” · “Akku?”", "Says the battery level."],
  ["Status", "“status report” · “Statusbericht”", "Says which systems have a problem."],
  ["Follow me", "“follow me” · “folge mir”", "Coming in December – for now G1 explains and offers guiding."],
];

function fmt(s: number | null | undefined) {
  if (s == null) return "";
  return s < 60 ? `${s} s` : s < 3600 ? `${Math.floor(s / 60)} min` : `${Math.floor(s / 3600)} h ${Math.floor((s % 3600) / 60)} min`;
}

export default function AutonomyPage() {
  const { ensurePin, forgetPin, pinDialog } = usePin();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [tryText, setTryText] = useState("");
  const [tryResult, setTryResult] = useState<string | null>(null);
  const [homeOk, setHomeOk] = useState(false);

  const flash = useCallback((text: string, err = false) => {
    setMessage({ text, error: err });
    setTimeout(() => setMessage(null), 7000);
  }, []);

  const load = useCallback(async () => {
    try {
      setData(await getJson<Data>("/api/autonomy", 4000));
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void load();
    const t = setInterval(load, 2000);
    return () => clearInterval(t);
  }, [load]);

  async function withPin(run: (pin: string) => Promise<void>) {
    const pin = await ensurePin();
    if (!pin) return;
    setBusy(true);
    try {
      await run(pin);
      void load();
    } catch (e) {
      const text = e instanceof Error ? e.message : String(e);
      if (/PIN/i.test(text)) forgetPin();
      flash(text, true);
    } finally {
      setBusy(false);
    }
  }

  const save = (change: Partial<Settings>) =>
    withPin(async (pin) => {
      await sendJson("PUT", "/api/autonomy/settings", { pin, ...change });
    });

  async function stopAll() {
    try {
      await postJson("/api/autonomy/stop", {});
      flash("Stopped: walking, arm and show.");
      void load();
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }

  const goHome = () => withPin(async (pin) => {
    await postJson("/api/autonomy/home", { pin, lang: "en" });
    flash("G1 is walking home.");
  });

  const action = (id: string, needHome: boolean) => withPin(async (pin) => {
    if (needHome && !homeOk) throw new Error("Tick “G1 stands on the HOME tape” first.");
    await postJson(`/api/mission/actions/${id}`, { pin, home_confirmed: needHome && homeOk });
    setHomeOk(false);
    flash("Started – see the output below.");
  });

  async function tryCommand() {
    if (!tryText.trim()) return;
    try {
      const r = await postJson<{ command: string | null }>("/api/autonomy/command-test", { text: tryText });
      setTryResult(r.command ? `→ “${r.command}” command` : "→ no command – G1 answers normally (AI / guide / task)");
    } catch (e) {
      setTryResult(e instanceof Error ? e.message : String(e));
    }
  }

  const b = data?.brain;
  const s = data?.settings;
  const h = data?.health;
  const [icon, title] = STATE_TEXT[b?.state ?? "starting"] ?? ["🤖", b?.state ?? ""];
  const guideOff = h?.checks.find((c) => c.id === "guide")?.state === "off";
  const sc = data?.service_control;

  return (
    <div className="min-h-[calc(100vh-88px)] bg-[#f7f8f7]">
      {pinDialog}
      <section className="border-b border-[#e0e3e1] bg-white">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-4 px-6 py-4 md:px-10">
          <div>
            <div className="h-[3px] w-10 bg-[#009b77]" />
            <h1 className="mt-2 text-[24px] font-bold tracking-[-0.03em] text-[#292f33]">Autonomy</h1>
          </div>
          <p className="text-[13px] text-[#657078]">G1&apos;s brain – what it does by itself, and the health of every service</p>
          <button onClick={() => void stopAll()} className="ml-auto rounded bg-[#c62828] px-6 py-2.5 text-[15px] font-bold text-white shadow hover:bg-[#a51f1f]">
            ■ STOP ALL
          </button>
        </div>
      </section>

      {(message || error) && (
        <div className="mx-auto max-w-[1500px] px-6 pt-4 md:px-10">
          <div className={`rounded border px-4 py-2 text-[13px] font-semibold ${message?.error || (!message && error) ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`}>
            {message?.text ?? error}
          </div>
        </div>
      )}

      <div className="mx-auto grid max-w-[1500px] grid-cols-1 gap-6 px-6 py-6 md:px-10 xl:grid-cols-[1fr_1fr]">
        {/* ---------------- brain ---------------- */}
        <div className="flex flex-col gap-6">
          <section className="rounded-xl border border-[#d8dde1] bg-white p-5">
            <div className="flex items-center gap-4">
              <div className="text-[44px] leading-none">{icon}</div>
              <div className="min-w-0 flex-1">
                <div className="text-[11px] font-bold uppercase tracking-[0.12em] text-[#657078]">G1 brain</div>
                <div className="text-[26px] font-bold tracking-[-0.02em] text-[#292f33]">{title}</div>
                <div className="truncate text-[13px] text-[#566373]">
                  {b?.detail}{b ? ` · for ${fmt(b.for_s)}` : ""}{b?.away_for_s != null ? ` · away from HOME ${fmt(b.away_for_s)}` : ""}
                </div>
              </div>
              <button onClick={() => void goHome()} disabled={busy || !b || b.state === "idle_home"}
                className="rounded border border-[#009b77] px-4 py-2 text-[13px] font-bold text-[#00866a] disabled:opacity-40">🏠 Go home</button>
            </div>
            {b?.last_action && <div className="mt-3 rounded bg-[#f4f5f4] px-3 py-2 text-[12px] text-[#36414b]">Last decision: {b.last_action}</div>}
            <div className="mt-3 grid grid-cols-4 gap-2 text-center text-[12px]">
              <Fact label="Battery" value={h?.robot.battery != null ? `${Math.round(h.robot.battery)} %` : "–"} />
              <Fact label="Mode" value={h?.robot.fsm === 500 ? "walking" : h?.robot.fsm != null ? `FSM ${h.robot.fsm}` : "–"} warn={h?.robot.fsm != null && h.robot.fsm !== 500} />
              <Fact label="E-stop" value={h?.robot.estop ? "ACTIVE" : "off"} warn={!!h?.robot.estop} />
              <Fact label="Joystick" value={h?.robot.joystick ? "in use" : "free"} />
            </div>
          </section>

          {/* automatic walking mode: no terminal */}
          <section className="rounded-xl border border-[#d8dde1] bg-white p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">Walking mode</h2>
              <label className="flex items-center gap-2 text-[12px] text-[#566373]">
                start automatically
                <Toggle on={s?.auto_walking_mode !== false} disabled={!s || busy} onChange={(v) => void save({ auto_walking_mode: v })} />
              </label>
            </div>
            {data?.walkmode && (() => {
              const [ic, label, cls] = WALKMODE[data.walkmode.state] ?? WALKMODE.waiting;
              return (
                <div className={`mt-3 flex items-center gap-3 rounded-lg px-4 py-3 ${cls}`}>
                  <span className="text-[24px]">{ic}</span>
                  <div className="min-w-0 flex-1">
                    <div className="text-[15px] font-bold">{label}</div>
                    <div className="text-[12px]">{data.walkmode.message}</div>
                  </div>
                  {data.walkmode.state === "failed" && (
                    <button onClick={() => void postJson("/api/autonomy/walkmode/retry", {}).then(load)}
                      className="rounded border border-current px-3 py-1.5 text-[12px] font-bold">Try again</button>
                  )}
                </div>
              );
            })()}
            <p className="mt-2 text-[12px] leading-[18px] text-[#657078]">
              Put G1 into walking mode with the remote, on the HOME tape facing the marked direction, and let go. After 6 s of
              standing still Studio starts LiDAR, FAST-LIO, the map position and the guide by itself and checks G1 really is at
              HOME. Nothing moves.
            </p>
          </section>

          <section className="rounded-xl border border-[#d8dde1] bg-white p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">Autonomous behaviour</h2>
              <Toggle on={!!s?.enabled} disabled={!s || busy} onChange={(v) => void save({ enabled: v })} big />
            </div>
            <p className="mt-1 text-[12px] text-[#657078]">
              {s?.enabled ? "ON – G1 may walk home by itself (rules below). Keep the remote nearby." : "OFF – G1 only moves when someone asks. Safety stop and voice commands still work."}
            </p>
            <div className="mt-3 divide-y divide-[#eef0f1]">
              <Row label="Walking engine" hint={s?.walk_engine === "nav2" ? "Nav2: Dijkstra planner + live obstacle map, walks around people" : "Classic: own A* planner, stop-and-replan"}>
                <div className="flex overflow-hidden rounded border border-[#c6ccd1] text-[12px] font-bold">
                  {(["classic", "nav2"] as const).map((k) => (
                    <button key={k} disabled={!s || busy} onClick={() => void save({ walk_engine: k })}
                      className={`px-3 py-1.5 ${s?.walk_engine === k ? "bg-[#009b77] text-white" : "bg-white text-[#36414b]"}`}>
                      {k === "nav2" ? "Nav2" : "Classic"}
                    </button>
                  ))}
                </div>
              </Row>
              <Row label="Battery critical → walk back HOME" hint="says so first; only when standing away from HOME">
                <Toggle on={!!s?.go_home_on_critical_battery} disabled={!s || busy} onChange={(v) => void save({ go_home_on_critical_battery: v })} />
              </Row>
              <Row label="Return HOME when nobody needs me" hint="after standing away from HOME with no conversation">
                <select value={s?.return_home_after_min ?? 0} disabled={!s || busy}
                  onChange={(e) => void save({ return_home_after_min: Number(e.target.value) })}
                  className="rounded border border-[#c6ccd1] px-2 py-1 text-[13px]">
                  {[0, 2, 5, 10, 15].map((m) => <option key={m} value={m}>{m === 0 ? "off" : `after ${m} min`}</option>)}
                </select>
              </Row>
              <Row label="Stop when the position is lost" hint="safety – also when autonomy is OFF">
                <Toggle on={!!s?.stop_on_position_lost} disabled={!s || busy} onChange={(v) => void save({ stop_on_position_lost: v })} />
              </Row>
              <Row label="Voice / app commands" hint="go home, battery, status (stop always works)">
                <Toggle on={!!s?.voice_commands} disabled={!s || busy} onChange={(v) => void save({ voice_commands: v })} />
              </Row>
              <Row label="Self-healing services" hint="restart voice, camera, vision, telemetry when they crash">
                <Toggle on={!!s?.auto_restart} disabled={!s || busy} onChange={(v) => void save({ auto_restart: v })} />
              </Row>
            </div>
          </section>

          <section className="rounded-xl border border-[#d8dde1] bg-white p-5">
            <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">Commands G1 understands</h2>
            <p className="mt-1 text-[12px] text-[#657078]">Say “Hey G1, …” to the robot, or type it in the app’s Talk screen.</p>
            <div className="mt-3 flex flex-col gap-2">
              {COMMANDS.map(([name, say, what]) => (
                <div key={name} className="flex gap-3 text-[13px]">
                  <span className="w-20 shrink-0 font-bold text-[#292f33]">{name}</span>
                  <span className="w-56 shrink-0 text-[#00866a]">{say}</span>
                  <span className="text-[#566373]">{what}</span>
                </div>
              ))}
            </div>
            <div className="mt-4 flex gap-2">
              <input value={tryText} onChange={(e) => setTryText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter") void tryCommand(); }}
                placeholder="Try a sentence (nothing moves)…" className="flex-1 rounded border border-[#c6ccd1] px-3 py-1.5 text-[13px] outline-none focus:border-[#009b77]" />
              <button onClick={() => void tryCommand()} className="rounded border border-[#c6ccd1] px-3 text-[12px] font-bold text-[#36414b]">Test</button>
            </div>
            {tryResult && <div className="mt-2 text-[12px] text-[#36414b]">{tryResult}</div>}
          </section>
        </div>

        {/* ---------------- health ---------------- */}
        <div className="flex flex-col gap-6">
          <section className="rounded-xl border border-[#d8dde1] bg-white p-5">
            <div className="flex items-center justify-between">
              <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">System health</h2>
              <span className="text-[11px] text-[#8a949c]">{h?.updated ? `checked ${h.updated.slice(11)}` : "waiting for first check…"}</span>
            </div>
            <div className="mt-3 divide-y divide-[#eef0f1]">
              {h?.checks.map((c) => (
                <div key={c.id} className="flex items-center gap-3 py-2">
                  <span className={`h-2.5 w-2.5 shrink-0 rounded-full ${DOT[c.state ?? "off"]}`} />
                  <span className="w-48 shrink-0 text-[13px] font-semibold text-[#292f33]">{c.label}</span>
                  <span className={`flex-1 truncate text-[12px] ${c.state === "fail" ? "text-[#a33]" : "text-[#566373]"}`} title={c.detail}>
                    {c.state === "off" ? `off – ${c.detail}` : c.detail || c.state}
                  </span>
                  {c.auto && <span className="rounded bg-[#eaf7f2] px-1.5 text-[10px] font-bold uppercase text-[#00866a]" title="restarted automatically when it crashes">self-heals</span>}
                  {c.restarts > 0 && <span className="text-[11px] text-[#9a5b00]">{c.restarts}× restarted</span>}
                </div>
              ))}
            </div>
          </section>

          <section className="rounded-xl border border-[#d8dde1] bg-white p-5">
            <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">Start / restart (operator)</h2>
            <p className="mt-1 text-[12px] text-[#657078]">Services that can move G1 are never restarted automatically – you decide here.</p>
            <label className="mt-3 flex items-start gap-2 rounded border border-[#f2e2c4] bg-[#fffaf0] p-3 text-[12px] text-[#6b4a12]">
              <input type="checkbox" className="mt-0.5" checked={homeOk} onChange={(e) => setHomeOk(e.target.checked)} />
              <span>G1 stands on the <b>HOME tape</b>, facing the marked direction, in walking mode (needed to start FAST-LIO).</span>
            </label>
            <div className="mt-3 grid grid-cols-2 gap-2">
              <ActionBtn label={guideOff ? "Start walking mode" : "Restart walking mode"} hint="LiDAR + FAST-LIO + guide + localizer"
                disabled={busy || !!sc?.running || !homeOk} onClick={() => void action(guideOff ? "start_guide" : "restart_guide", true)} />
              <ActionBtn label="Stop walking mode" hint="G1 must stand still" disabled={busy || !!sc?.running || guideOff}
                onClick={() => void action("stop_guide", false)} />
              <ActionBtn label="Start Nav2 – dry run" hint="plans + steers, G1 stands (first test)" disabled={busy || !!sc?.running || guideOff}
                onClick={() => void action("start_nav2_dry", false)} />
              <ActionBtn label="Start Nav2 – walking" hint="Nav2 really walks G1 – remote in hand" disabled={busy || !!sc?.running || guideOff}
                onClick={() => void action("start_nav2", false)} />
              <ActionBtn label="Stop Nav2" hint="classic guide keeps running" disabled={busy || !!sc?.running}
                onClick={() => void action("stop_nav2", false)} />
              <ActionBtn label="Restart teleop" hint="after a G1 restart – unlock the app again" disabled={busy || !!sc?.running}
                onClick={() => void action("restart_teleop", false)} />
              <ActionBtn label="Start missing services" hint="voice, camera, vision, … (skips running ones)" disabled={busy || !!sc?.running}
                onClick={() => void action("start_all", false)} />
            </div>
            {sc && (sc.running || sc.output.length > 0) && (
              <pre className="mt-3 max-h-[220px] overflow-y-auto whitespace-pre-wrap rounded bg-[#292f33] p-3 text-[11px] leading-relaxed text-[#d9e1e5]">
                {sc.running ? `running: ${sc.running}\n` : ""}{sc.output.slice(-40).join("\n")}
              </pre>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}

function Fact({ label, value, warn }: { label: string; value: string; warn?: boolean }) {
  return (
    <div className={`rounded border px-2 py-1.5 ${warn ? "border-[#f0c4c4] bg-[#fdf6f6]" : "border-[#e0e3e1] bg-[#f7f8f7]"}`}>
      <div className="text-[10px] font-bold uppercase tracking-[0.08em] text-[#657078]">{label}</div>
      <div className={`text-[14px] font-bold ${warn ? "text-[#a33]" : "text-[#292f33]"}`}>{value}</div>
    </div>
  );
}

function Row({ label, hint, children }: { label: string; hint: string; children: ReactNode }) {
  return (
    <div className="flex items-center justify-between gap-3 py-2.5">
      <div>
        <div className="text-[13px] font-bold text-[#292f33]">{label}</div>
        <div className="text-[11px] text-[#657078]">{hint}</div>
      </div>
      {children}
    </div>
  );
}

function Toggle({ on, disabled, onChange, big }: { on: boolean; disabled?: boolean; onChange: (v: boolean) => void; big?: boolean }) {
  return (
    <button disabled={disabled} onClick={() => onChange(!on)} aria-pressed={on}
      className={`relative shrink-0 rounded-full transition disabled:opacity-40 ${big ? "h-7 w-14" : "h-6 w-11"} ${on ? "bg-[#009b77]" : "bg-[#c6ccd1]"}`}>
      <span className={`absolute top-0.5 rounded-full bg-white shadow transition-all ${big ? "h-6 w-6" : "h-5 w-5"} ${on ? (big ? "left-[30px]" : "left-[22px]") : "left-0.5"}`} />
    </button>
  );
}

function ActionBtn({ label, hint, disabled, onClick }: { label: string; hint: string; disabled?: boolean; onClick: () => void }) {
  return (
    <button disabled={disabled} onClick={onClick}
      className="rounded border border-[#c6ccd1] px-3 py-2 text-left hover:border-[#009b77] disabled:opacity-40">
      <div className="text-[13px] font-bold text-[#292f33]">{label}</div>
      <div className="text-[11px] text-[#657078]">{hint}</div>
    </button>
  );
}
