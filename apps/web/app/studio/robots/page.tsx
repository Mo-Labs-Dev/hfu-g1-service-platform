"use client";

// G1 Studio - Robots
// One Studio for several robots: add a robot, test the connection, choose the ACTIVE robot,
// and control it through the common Robot API (walk, stand / sit / lie, speak, go to a map point).
// Only the active robot can be moved. STOP ALL (no PIN) stops every robot.

import { useCallback, useEffect, useRef, useState } from "react";
import { getJson, postJson, sendJson } from "@/lib/g1api";
import { usePin } from "@/components/studio/usePin";
import MiniMap from "@/components/studio/MiniMap";

type Caps = Record<string, boolean>;
type Status = { online: boolean; battery?: number | null; mode?: string | null; pose?: { x: number; y: number; yaw?: number } | null; busy?: boolean; message?: string };
type Robot = { id: string; name: string; type: string; host: string; notes: string; type_label: string; capabilities: Caps; active: boolean; status?: Status };
type TypeInfo = { type: string; label: string; caps: string[]; default_host: string };
type Data = { robots: Robot[]; active: string; types: TypeInfo[]; capability_names: Record<string, string> };
type Step = { step: string; ok: boolean; detail: string; optional?: boolean };
type Dest = { name: string; title_en?: string; x: number; y: number; yaw?: number | null };

const TYPE_ICON: Record<string, string> = { g1: "🤖", a1: "🐕", sim: "🧪" };
const card = "rounded-xl border border-[#d8dde1] bg-white p-5";

export default function RobotsPage() {
  const { ensurePin, forgetPin, pinDialog } = usePin();
  const [data, setData] = useState<Data | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);
  const [tests, setTests] = useState<Record<string, Step[] | "running">>({});
  const [adding, setAdding] = useState(false);
  const [editing, setEditing] = useState<Robot | null>(null);

  const flash = useCallback((text: string, err = false) => {
    setMessage({ text, error: err });
    setTimeout(() => setMessage(null), 7000);
  }, []);

  const load = useCallback(async () => {
    try {
      setData(await getJson<Data>("/api/robots", 6000));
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
    try {
      await run(pin);
      void load();
    } catch (e) {
      const t = e instanceof Error ? e.message : String(e);
      if (/PIN/i.test(t)) forgetPin();
      flash(t, true);
    }
  }

  async function test(r: Robot) {
    setTests((t) => ({ ...t, [r.id]: "running" }));
    try {
      const res = await postJson<{ steps: Step[] }>(`/api/robots/${r.id}/test`, {}, 30000);
      setTests((t) => ({ ...t, [r.id]: res.steps }));
    } catch (e) {
      setTests((t) => ({ ...t, [r.id]: [{ step: "Test", ok: false, detail: e instanceof Error ? e.message : String(e) }] }));
    }
  }

  async function stopAll() {
    try {
      await postJson("/api/robots/stop-all", {});
      flash("All robots stopped.");
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }

  const active = data?.robots.find((r) => r.active);

  return (
    <div className="min-h-[calc(100vh-88px)] bg-[#f7f8f7]">
      {pinDialog}
      <section className="border-b border-[#e0e3e1] bg-white">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-4 px-6 py-4 md:px-10">
          <div>
            <div className="h-[3px] w-10 bg-[#009b77]" />
            <h1 className="mt-2 text-[24px] font-bold tracking-[-0.03em] text-[#292f33]">Robots</h1>
          </div>
          <p className="text-[13px] text-[#657078]">One Studio for several robots – add, test, choose the active one</p>
          <button onClick={() => setAdding(true)} className="ml-auto rounded bg-[#009b77] px-4 py-2 text-[13px] font-bold text-white">+ Add robot</button>
          <button onClick={() => void stopAll()} className="rounded bg-[#c62828] px-5 py-2 text-[13px] font-bold text-white">■ STOP ALL</button>
        </div>
      </section>

      {(message || error) && (
        <div className="mx-auto max-w-[1500px] px-6 pt-4 md:px-10">
          <div className={`rounded border px-4 py-2 text-[13px] font-semibold ${message?.error || (!message && error) ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`}>{message?.text ?? error}</div>
        </div>
      )}

      <div className="mx-auto grid max-w-[1500px] grid-cols-1 gap-6 px-6 py-6 md:px-10 xl:grid-cols-[1fr_1.1fr]">
        {/* ---------------- robot list ---------------- */}
        <div className="flex flex-col gap-4">
          {data?.robots.map((r) => {
            const st = r.status;
            const t = tests[r.id];
            return (
              <section key={r.id} className={`${card} ${r.active ? "border-[#009b77] ring-1 ring-[#009b77]" : ""}`}>
                <div className="flex items-start gap-3">
                  <div className="text-[34px] leading-none">{TYPE_ICON[r.type] ?? "🤖"}</div>
                  <div className="min-w-0 flex-1">
                    <div className="flex items-center gap-2">
                      <span className="text-[17px] font-bold text-[#292f33]">{r.name}</span>
                      {r.active && <span className="rounded bg-[#009b77] px-2 py-0.5 text-[10px] font-bold uppercase text-white">active</span>}
                    </div>
                    <div className="text-[12px] text-[#657078]">{r.type_label}{r.host ? ` · ${r.host}` : ""}{r.notes ? ` · ${r.notes}` : ""}</div>
                    <div className="mt-1.5 flex flex-wrap items-center gap-3 text-[12px]">
                      <span className="flex items-center gap-1.5 font-semibold">
                        <span className={`h-2.5 w-2.5 rounded-full ${st?.online ? "bg-[#009b77]" : "bg-[#c6ccd1]"}`} />
                        {st?.online ? "online" : "offline"}
                      </span>
                      {st?.battery != null && <span>🔋 {Math.round(st.battery)} %</span>}
                      {st?.mode && <span>{st.mode}</span>}
                      {st?.busy && <span className="font-bold text-[#9a5b00]">moving</span>}
                      {st?.message && <span className="truncate text-[#8a949c]" title={st.message}>{st.message}</span>}
                    </div>
                  </div>
                </div>
                <div className="mt-3 flex flex-wrap gap-1.5">
                  {Object.entries(r.capabilities).map(([k, on]) => (
                    <span key={k} className={`rounded px-2 py-0.5 text-[11px] font-semibold ${on ? "bg-[#eaf7f2] text-[#00866a]" : "bg-[#f4f5f4] text-[#b0b8be] line-through"}`}>
                      {data.capability_names[k] ?? k}
                    </span>
                  ))}
                </div>
                <div className="mt-3 flex flex-wrap gap-2">
                  {!r.active && (
                    <button onClick={() => void withPin(async (pin) => { await postJson(`/api/robots/${r.id}/activate`, { pin }); flash(`${r.name} is now the active robot.`); })}
                      className="rounded bg-[#009b77] px-3 py-1.5 text-[12px] font-bold text-white">Make active</button>
                  )}
                  <button onClick={() => void test(r)} disabled={t === "running"} className="rounded border border-[#c6ccd1] px-3 py-1.5 text-[12px] font-bold text-[#36414b] disabled:opacity-40">
                    {t === "running" ? "Testing…" : "Test connection"}
                  </button>
                  <button onClick={() => setEditing(r)} className="rounded border border-[#c6ccd1] px-3 py-1.5 text-[12px] font-bold text-[#36414b]">Edit</button>
                  {!r.active && (
                    <button onClick={() => { if (confirm(`Remove ${r.name}?`)) void withPin(async (pin) => { await postJson(`/api/robots/${r.id}/delete`, { pin }); }); }}
                      className="rounded border border-[#f0c4c4] px-3 py-1.5 text-[12px] font-bold text-[#a33]">Remove</button>
                  )}
                  <button onClick={() => void postJson(`/api/robots/${r.id}/stop`, {})} className="ml-auto rounded border border-[#c62828] px-3 py-1.5 text-[12px] font-bold text-[#c62828]">■ Stop</button>
                </div>
                {Array.isArray(t) && (
                  <div className="mt-3 rounded-lg bg-[#f7f8f7] p-3">
                    {t.map((s, i) => (
                      <div key={i} className="flex gap-2 py-0.5 text-[12px]">
                        <span className={s.ok ? "text-[#00866a]" : s.optional ? "text-[#8a949c]" : "text-[#c62828]"}>{s.ok ? "✔" : s.optional ? "–" : "✘"}</span>
                        <span className="w-56 shrink-0 font-semibold text-[#292f33]">{s.step}</span>
                        <span className="text-[#566373]">{s.detail}</span>
                      </div>
                    ))}
                  </div>
                )}
              </section>
            );
          })}
        </div>

        {/* ---------------- active robot control ---------------- */}
        {active && <Control robot={active} withPin={withPin} flash={flash} />}
      </div>

      {(adding || editing) && data && (
        <RobotDialog types={data.types} robot={editing} onClose={() => { setAdding(false); setEditing(null); }}
          onSave={(body) => withPin(async (pin) => {
            if (editing) await sendJson("PUT", `/api/robots/${editing.id}`, { pin, name: body.name, host: body.host, notes: body.notes });
            else await postJson("/api/robots", { pin, ...body });
            setAdding(false);
            setEditing(null);
            flash(editing ? "Saved." : `${body.name} added – press “Test connection”.`);
          })} />
      )}
    </div>
  );
}

// ---------------------------------------------------------------- control panel
function Control({ robot, withPin, flash }: { robot: Robot; withPin: (run: (pin: string) => Promise<void>) => Promise<void>; flash: (t: string, e?: boolean) => void }) {
  const caps = robot.capabilities;
  const [say, setSay] = useState("");
  const [dests, setDests] = useState<Dest[]>([]);
  const [dest, setDest] = useState("");
  const pinRef = useRef<string | null>(null);
  const timer = useRef<ReturnType<typeof setInterval> | null>(null);

  useEffect(() => {
    if (caps.map_nav) getJson<Dest[]>("/api/map/destinations").then((d) => setDests(Array.isArray(d) ? d : [])).catch(() => undefined);
  }, [caps.map_nav]);
  useEffect(() => () => { if (timer.current) clearInterval(timer.current); }, []);

  async function hold(vx: number, vy: number, wz: number) {
    if (!pinRef.current) {
      await withPin(async (pin) => { pinRef.current = pin; });
      if (!pinRef.current) return;
    }
    const send = () => postJson(`/api/robots/${robot.id}/move`, { pin: pinRef.current, vx, vy, wz }).catch((e) => {
      release();
      flash(e instanceof Error ? e.message : String(e), true);
    });
    void send();
    if (timer.current) clearInterval(timer.current);
    timer.current = setInterval(send, 300);
  }
  function release() {
    if (timer.current) clearInterval(timer.current);
    timer.current = null;
    if (pinRef.current) void postJson(`/api/robots/${robot.id}/move`, { pin: pinRef.current, vx: 0, vy: 0, wz: 0 }).catch(() => undefined);
  }

  const Pad = ({ label, v }: { label: string; v: [number, number, number] }) => (
    <button onPointerDown={() => void hold(...v)} onPointerUp={release} onPointerLeave={() => timer.current && release()}
      className="h-14 rounded-lg border border-[#c6ccd1] bg-white text-[18px] font-bold text-[#36414b] active:bg-[#eaf7f2] select-none">{label}</button>
  );

  return (
    <section className={`${card} h-fit xl:sticky xl:top-4`}>
      <div className="flex items-center gap-2">
        <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">Control: {robot.name}</h2>
        <span className="ml-auto text-[11px] text-[#8a949c]">{robot.type_label}</span>
      </div>

      {robot.status?.pose && (
        <div className="mt-3"><MiniMap pose={robot.status.pose} height={300} fit="path" /></div>
      )}

      {caps.move && robot.type !== "g1" ? (
        <div className="mt-4">
          <div className="text-[11px] font-bold uppercase tracking-[0.08em] text-[#657078]">Walk – hold a button</div>
          <div className="mt-2 grid grid-cols-3 gap-2">
            <Pad label="↺" v={[0, 0, 0.6]} /><Pad label="↑" v={[0.3, 0, 0]} /><Pad label="↻" v={[0, 0, -0.6]} />
            {caps.strafe ? <Pad label="←" v={[0, 0.2, 0]} /> : <div />}
            <Pad label="↓" v={[-0.15, 0, 0]} />
            {caps.strafe ? <Pad label="→" v={[0, -0.2, 0]} /> : <div />}
          </div>
          <p className="mt-1 text-[11px] text-[#8a949c]">Stops by itself 1 s after you let go.</p>
        </div>
      ) : caps.move ? (
        <p className="mt-4 rounded bg-[#f7f8f7] px-3 py-2 text-[12px] text-[#566373]">G1 walks with the <b>G1 Remote app joystick</b> (PIN, one operator) or by destinations below.</p>
      ) : null}

      {caps.posture && (
        <div className="mt-4 flex gap-2">
          {(["stand", "sit", "lie"] as const).map((p) => (
            <button key={p} onClick={() => void withPin(async (pin) => { await postJson(`/api/robots/${robot.id}/posture`, { pin, name: p }); })}
              className="flex-1 rounded border border-[#c6ccd1] py-2 text-[13px] font-bold capitalize text-[#36414b]">{p}</button>
          ))}
        </div>
      )}

      {caps.speak && (
        <div className="mt-4 flex gap-2">
          <input value={say} onChange={(e) => setSay(e.target.value)} maxLength={400} placeholder="Say something…"
            className="flex-1 rounded border border-[#c6ccd1] px-3 py-2 text-[13px] outline-none focus:border-[#009b77]" />
          <button disabled={!say.trim()} onClick={() => void withPin(async (pin) => { await postJson(`/api/robots/${robot.id}/speak`, { pin, text: say.trim(), lang: "en" }); setSay(""); })}
            className="rounded bg-[#009b77] px-4 text-[12px] font-bold text-white disabled:opacity-40">Say</button>
        </div>
      )}

      {caps.map_nav && (
        <div className="mt-4 flex gap-2">
          <select value={dest} onChange={(e) => setDest(e.target.value)} className="flex-1 rounded border border-[#c6ccd1] px-2 py-2 text-[13px]">
            <option value="">– walk to a destination –</option>
            {dests.map((d) => <option key={d.name} value={d.name}>{d.title_en || d.name}</option>)}
          </select>
          <button disabled={!dest} onClick={() => {
            const d = dests.find((x) => x.name === dest);
            if (d) void withPin(async (pin) => { await postJson(`/api/robots/${robot.id}/goto`, { pin, x: d.x, y: d.y, yaw: d.yaw ?? null, name: d.name }); flash(`Walking to ${d.title_en || d.name}`); });
          }} className="rounded bg-[#009b77] px-4 text-[12px] font-bold text-white disabled:opacity-40">Go</button>
        </div>
      )}

      {!caps.move && !caps.speak && !caps.map_nav && <p className="mt-4 text-[12px] text-[#8a949c]">This robot has no controls in Studio yet.</p>}
    </section>
  );
}

// ---------------------------------------------------------------- add / edit
function RobotDialog({ types, robot, onClose, onSave }: {
  types: TypeInfo[]; robot: Robot | null; onClose: () => void;
  onSave: (b: { name: string; type: string; host: string; notes: string }) => void;
}) {
  const [type, setType] = useState(robot?.type ?? "a1");
  const [name, setName] = useState(robot?.name ?? "");
  const [host, setHost] = useState(robot?.host ?? types.find((t) => t.type === "a1")?.default_host ?? "");
  const [notes, setNotes] = useState(robot?.notes ?? "");
  const field = "mt-1 w-full rounded border border-[#c6ccd1] px-3 py-2 text-[14px] outline-none focus:border-[#009b77]";
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/30 p-4" onClick={onClose}>
      <div className="w-full max-w-[560px] rounded-lg bg-white p-6 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h3 className="text-[16px] font-bold text-[#292f33]">{robot ? "Edit robot" : "Add a robot"}</h3>
        {!robot && (
          <div className="mt-3 grid grid-cols-3 gap-2">
            {types.map((t) => (
              <button key={t.type} onClick={() => { setType(t.type); setHost(t.default_host); }}
                className={`rounded-lg border p-3 text-left ${type === t.type ? "border-[#009b77] bg-[#f2fbf8]" : "border-[#e0e3e1]"}`}>
                <div className="text-[22px]">{TYPE_ICON[t.type] ?? "🤖"}</div>
                <div className="text-[12px] font-bold text-[#292f33]">{t.label}</div>
              </button>
            ))}
          </div>
        )}
        <label className="mt-3 block text-[12px] font-semibold text-[#566373]">Name
          <input className={field} value={name} maxLength={60} onChange={(e) => setName(e.target.value)} placeholder="e.g. HFU Dog A1" />
        </label>
        {type !== "sim" && (
          <label className="mt-3 block text-[12px] font-semibold text-[#566373]">Robot address (IP)
            <input className={field} value={host} onChange={(e) => setHost(e.target.value)} placeholder="192.168.123.161" />
          </label>
        )}
        <label className="mt-3 block text-[12px] font-semibold text-[#566373]">Notes
          <input className={field} value={notes} maxLength={200} onChange={(e) => setNotes(e.target.value)} />
        </label>
        <div className="mt-5 flex justify-end gap-2">
          <button onClick={onClose} className="rounded border border-[#c6ccd1] px-4 py-2 text-[13px] font-bold text-[#36414b]">Cancel</button>
          <button disabled={!name.trim()} onClick={() => onSave({ name: name.trim(), type, host: host.trim(), notes })}
            className="rounded bg-[#009b77] px-4 py-2 text-[13px] font-bold text-white disabled:opacity-40">{robot ? "Save" : "Add"}</button>
        </div>
      </div>
    </div>
  );
}
