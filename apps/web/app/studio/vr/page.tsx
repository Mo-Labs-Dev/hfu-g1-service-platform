"use client";

// G1 Studio - VR Teleop (HTC Vive Focus 3): start/stop the DRY RUN, live status, 3D view, session log.
// REAL G1 arms are started only in a terminal (python hfu_teleop.py --real, with its checklist).
// Studio can always QUIT a run. Information only - the remote's stop is the safety function.

import { useCallback, useEffect, useState } from "react";
import { apiBase, getJson, postJson } from "@/lib/g1api";
import { usePin } from "@/components/studio/usePin";

type Session = {
  id: string; mode: string; input: string; start: string; end?: string | null; live?: boolean;
  duration_s: number; connected_s: number; following_s: number; following_pct?: number;
  clamped_s: number; clamped_pct_of_following?: number; rate_limited_s: number;
  engages: number; releases: number; link_drops: number; clamp_events: number; headset_connects: number; started?: boolean;
};
type Xr = {
  server?: boolean; run_mode?: "dry" | "real" | null; started?: boolean; headset?: boolean; tracking?: boolean;
  age_s?: number | null; input?: string | null; following?: boolean; clamped?: boolean; trigger?: number | null;
  camera_error?: string | null; teleop?: boolean; session?: Session;
};
type Status = { running: boolean; owner: "studio" | "terminal" | "starting" | null; service: string; xr: Xr; note: string };

const card = "rounded-lg border border-[#d8dde1] bg-white p-5";
const h2 = "text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]";
const fmt = (s?: number) => (s == null ? "–" : s < 90 ? `${Math.round(s)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`);

function Dot({ on, warn, label }: { on: boolean; warn?: boolean; label: string }) {
  const c = !on ? "bg-[#c6ccd1]" : warn ? "bg-[#f08c00]" : "bg-[#009b77]";
  return (
    <div className="flex items-center gap-2 text-[13px] text-[#292f33]">
      <span className={`inline-block h-3 w-3 rounded-full ${c}`} />{label}
    </div>
  );
}

export default function VrPage() {
  const { ensurePin, forgetPin, pinDialog } = usePin();
  const [st, setSt] = useState<Status | null>(null);
  const [sessions, setSessions] = useState<Session[]>([]);
  const [msg, setMsg] = useState<{ text: string; error?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const [show3d, setShow3d] = useState(false);

  const flash = (text: string, error = false) => { setMsg({ text, error }); setTimeout(() => setMsg(null), 7000); };
  const loadSessions = useCallback(() => {
    getJson<{ sessions: Session[] }>("/api/vr/sessions").then((r) => setSessions(r.sessions)).catch(() => undefined);
  }, []);

  useEffect(() => {
    const tick = () => getJson<Status>("/api/vr/status", 4000).then(setSt).catch(() => undefined);
    tick();
    const t = setInterval(tick, 800);
    loadSessions();
    const s = setInterval(loadSessions, 5000);
    return () => { clearInterval(t); clearInterval(s); };
  }, [loadSessions]);

  async function startDry() {
    const pin = await ensurePin();
    if (!pin) return;
    setBusy(true);
    try {
      setSt(await postJson<Status>("/api/vr/start_dry", { pin }, 30000));
      flash("Dry run is starting – nothing is sent to G1.");
    } catch (e) {
      const t = e instanceof Error ? e.message : String(e);
      if (/PIN/i.test(t)) forgetPin();
      flash(t, true);
    } finally {
      setBusy(false);
    }
  }
  async function stop() {
    setBusy(true);
    try { setSt(await postJson<Status>("/api/vr/stop", {})); } catch (e) { flash(String(e), true); } finally { setBusy(false); }
  }

  const xr = st?.xr ?? {};
  const real = xr.run_mode === "real";
  const running = !!st?.running || st?.owner === "starting";
  let badge = { text: "Not running", cls: "bg-[#f1f3f5] text-[#566373]" };
  if (st?.owner === "starting" || (st?.running && !xr.teleop)) badge = { text: "Starting …", cls: "bg-[#fff4e0] text-[#9a5b00]" };
  else if (st?.running && real) badge = { text: "REAL G1 (terminal)", cls: "bg-[#fdecec] text-[#b42318]" };
  else if (st?.running) badge = { text: `DRY RUN${st.owner === "terminal" ? " (terminal)" : ""}`, cls: "bg-[#e3f5ef] text-[#00745a]" };

  let arms = "–";
  if (st?.running && xr.teleop) {
    if (!xr.tracking) arms = "No tracking – arms hold";
    else if (!xr.started) arms = "Waiting for start (r)";
    else if (xr.following && xr.clamped) arms = "FOLLOWING – at the edge of the safe area";
    else if (xr.following) arms = "FOLLOWING (right trigger held)";
    else arms = "Holding still";
  }
  const live = xr.session;

  return (
    <div className="min-h-[calc(100vh-88px)] bg-[#f7f8f7]">
      {pinDialog}
      <section className="border-b border-[#e0e3e1] bg-white">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-4 px-6 py-4 md:px-10">
          <div>
            <div className="h-[3px] w-10 bg-[#009b77]" />
            <h1 className="mt-2 text-[24px] font-bold tracking-[-0.03em] text-[#292f33]">VR Teleop</h1>
          </div>
          <p className="text-[13px] text-[#657078]">HTC Vive Focus 3 – G1 arms follow your controllers</p>
          <span className={`ml-auto rounded-full px-4 py-1.5 text-[13px] font-bold ${badge.cls}`}>{badge.text}</span>
          {running && (
            <button onClick={() => void stop()} disabled={busy}
              className="rounded bg-[#c62828] px-5 py-2 text-[14px] font-bold text-white shadow hover:bg-[#a51f1f]">■ QUIT</button>
          )}
        </div>
      </section>

      {msg && (
        <div className="mx-auto max-w-[1500px] px-6 pt-4 md:px-10">
          <div className={`rounded border px-4 py-2 text-[13px] font-semibold ${msg.error ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`}>{msg.text}</div>
        </div>
      )}

      <div className="mx-auto grid max-w-[1500px] grid-cols-1 gap-5 px-6 py-5 md:px-10 lg:grid-cols-3">
        <section className={`${card} lg:col-span-2`}>
          <h2 className={h2}>Live</h2>
          <div className="mt-3 text-[22px] font-bold text-[#292f33]">{arms}</div>
          {st?.note && <div className="mt-1 text-[13px] text-[#566373]">{st.note}</div>}
          <div className="mt-4 grid grid-cols-2 gap-3 md:grid-cols-4">
            <Dot on={!!xr.teleop} label="Teleop program" />
            <Dot on={!!xr.headset} label="Headset page open" />
            <Dot on={!!xr.tracking} label={`Tracking${xr.input ? ` (${xr.input})` : ""}`} />
            <Dot on={!!xr.following} warn={!!xr.clamped} label={xr.clamped ? "At the edge" : "Following"} />
          </div>
          <div className="mt-3 text-[12px] text-[#657078]">
            Right trigger {xr.trigger != null ? `${Math.round(xr.trigger * 100)} %` : "–"} (deadman: follow from 60 %, stop below 35 %)
            {xr.camera_error ? ` · camera in VR: ${xr.camera_error}` : ""}
          </div>
          {live && (
            <div className="mt-4 grid grid-cols-2 gap-3 border-t border-[#eef0f2] pt-4 md:grid-cols-6">
              {([["Running", fmt(live.duration_s)], ["Following", `${fmt(live.following_s)}`], ["Trigger presses", live.engages],
                 ["Released", live.releases], ["Link lost", live.link_drops], ["At the edge", `${live.clamp_events}×`]] as const).map(([k, v]) => (
                <div key={k}><div className="text-[11px] font-semibold uppercase tracking-wide text-[#8a949c]">{k}</div>
                  <div className="text-[18px] font-bold text-[#292f33]">{v}</div></div>
              ))}
            </div>
          )}
          <div className="mt-5 flex flex-wrap items-center gap-3">
            <button onClick={() => void startDry()} disabled={busy || running || st?.service === "missing"}
              className="rounded bg-[#009b77] px-5 py-2 text-[13px] font-bold text-white disabled:opacity-40">▶ Start dry run</button>
            <span className="text-[12px] text-[#657078]">
              {st?.service === "missing" ? "Dry-run service not installed – run install_vr_studio.sh on the Thor."
                : "Dry run: IK and the 3D view run, nothing is sent to G1."}
            </span>
          </div>
          <div className="mt-3 rounded border border-[#f0d9b5] bg-[#fff8ec] px-3 py-2 text-[12px] text-[#7a4b00]">
            REAL G1 arms only from a terminal on the Thor, with the checklist (gantry, remote in hand, nobody within 1 m):
            <code className="ml-1">cd ~/xr_teleoperate/teleop &amp;&amp; conda activate tv &amp;&amp; python hfu_teleop.py --real</code>.
            Studio shows it here and QUIT always works.
          </div>
        </section>

        <section className={card}>
          <h2 className={h2}>Connect the headset</h2>
          <ol className="mt-3 list-decimal space-y-2 pl-5 text-[13px] text-[#292f33]">
            <li>Mac, terminal 1 (keep open):<br /><code className="text-[12px]">ssh -N -L 8020:localhost:8020 -L 7000:localhost:7000 ubuntu@10.150.68.160</code></li>
            <li>Headset on USB, Mac terminal 2:<br /><code className="text-[12px]">adb devices</code> → <code className="text-[12px]">adb reverse tcp:8020 tcp:8020</code></li>
            <li>VIVE Browser: <code className="text-[12px]">http://localhost:8020/</code> → Enter VR</li>
            <li>In VR: hold the <b>right trigger</b> to move. <b>Left stick click</b> = screen in front of you, <b>left X</b> = next camera, <b>right A</b> = quit.</li>
          </ol>
        </section>

        <section className={`${card} lg:col-span-3`}>
          <div className="flex flex-wrap items-center gap-3">
            <h2 className={h2}>3D view (arms in the simulator)</h2>
            <button onClick={() => setShow3d(!show3d)} className="rounded border border-[#c6ccd1] px-3 py-1 text-[12px] font-semibold">{show3d ? "Hide" : "Show"}</button>
            <a href="http://localhost:7000/static/" target="_blank" rel="noreferrer" className="text-[12px] font-semibold text-[#009b77]">open in new tab</a>
            <span className="text-[12px] text-[#657078]">Needs the SSH tunnel from step 1 on this computer (port 7000).</span>
          </div>
          {show3d && <iframe title="3D view" src="http://localhost:7000/static/" className="mt-3 h-[520px] w-full rounded border border-[#d8dde1]" />}
        </section>

        <section className={`${card} lg:col-span-3`}>
          <div className="flex flex-wrap items-center gap-3">
            <h2 className={h2}>Teleop sessions (for the thesis)</h2>
            <a href={`${apiBase()}/api/vr/sessions.csv`} className="ml-auto rounded border border-[#c6ccd1] px-3 py-1 text-[12px] font-semibold">Download CSV</a>
          </div>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full text-left text-[12px]">
              <thead className="text-[#8a949c]">
                <tr>{["Start", "Mode", "Input", "Duration", "Following", "Trigger presses", "Released", "Link lost", "At the edge", "Edge time"].map((h) => <th key={h} className="py-1.5 pr-4 font-semibold">{h}</th>)}</tr>
              </thead>
              <tbody>
                {sessions.map((s) => (
                  <tr key={s.id + (s.live ? "-live" : "")} className="border-t border-[#eef0f2] text-[#292f33]">
                    <td className="py-1.5 pr-4">{s.start.replace("T", " ")}{s.live && <span className="ml-2 rounded bg-[#e3f5ef] px-1.5 text-[11px] font-bold text-[#00745a]">live</span>}</td>
                    <td className={`pr-4 font-semibold ${s.mode === "real" ? "text-[#b42318]" : ""}`}>{s.mode.toUpperCase()}</td>
                    <td className="pr-4">{s.input}</td>
                    <td className="pr-4">{fmt(s.duration_s)}</td>
                    <td className="pr-4">{fmt(s.following_s)}{s.following_pct != null ? ` (${s.following_pct} %)` : ""}</td>
                    <td className="pr-4">{s.engages}</td>
                    <td className="pr-4">{s.releases}</td>
                    <td className="pr-4">{s.link_drops}</td>
                    <td className="pr-4">{s.clamp_events}×</td>
                    <td className="pr-4">{fmt(s.clamped_s)}</td>
                  </tr>
                ))}
                {!sessions.length && <tr><td colSpan={10} className="py-3 text-[#8a949c]">No sessions yet – they appear after the first run with this update.</td></tr>}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}
