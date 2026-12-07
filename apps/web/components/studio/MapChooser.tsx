"use client";

// G1 Studio - Navigation: choose the lab map G1 walks on.
// Every map on the robot with a preview and a short note ("Recommended - use Session 06"), editable by
// anyone with the PIN. "Use this map" runs the same safe switch as g1_map_use.sh: each map keeps its own
// HOME, destinations and no-go zones; localizer + guide restart on the new map; Studio restarts itself.

import { useCallback, useEffect, useState } from "react";
import { apiBase, getJson, postJson, sendJson } from "@/lib/g1api";
import { usePin } from "@/components/studio/usePin";

type MapItem = { name: string; title: string; note: string; recommended: boolean; active: boolean; in_studio: boolean };
type Switch = { state: "idle" | "running" | "done" | "failed" | "unknown"; target: string | null; log: string[] };
type Overview = { active: string; maps: MapItem[]; switch: Switch };

const input = "w-full rounded border border-[#c6ccd1] px-2.5 py-1.5 text-[13px] text-[#292f33] outline-none focus:border-[#009b77]";

export default function MapChooser({ compact = false, onSwitched }: { compact?: boolean; onSwitched?: () => void }) {
  const { ensurePin, forgetPin, pinDialog } = usePin();
  const [data, setData] = useState<Overview | null>(null);
  const [offline, setOffline] = useState(false);
  const [msg, setMsg] = useState<{ text: string; error?: boolean } | null>(null);
  const [edit, setEdit] = useState<MapItem | null>(null);
  const [confirm, setConfirm] = useState<MapItem | null>(null);
  const [waitingFor, setWaitingFor] = useState<string | null>(null);
  const [log, setLog] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [open, setOpen] = useState(!compact);

  const load = useCallback(async () => {
    try {
      const o = await getJson<Overview>("/api/map/maps", 15000);
      setData(o);
      setOffline(false);
      if (o.switch?.log?.length) setLog(o.switch.log);
      return o;
    } catch {
      setOffline(true);                       // Studio restarts during a switch
      return null;
    }
  }, []);

  useEffect(() => { void load(); }, [load]);

  // while switching: poll until Studio is back and reports the new map
  useEffect(() => {
    if (!waitingFor) return;
    const t = setInterval(async () => {
      try {
        const s = await getJson<Switch>("/api/map/maps/switch", 3000);
        if (s.log?.length) setLog(s.log);
        if (s.state === "failed") {
          setMsg({ text: "The map switch stopped - see the log below. Nothing else was changed.", error: true });
          setWaitingFor(null);
        }
      } catch { /* Studio restarting */ }
      const o = await load();
      if (o && o.active === waitingFor && o.switch.state !== "running") {
        setMsg({ text: `Now using “${o.maps.find((m) => m.active)?.title ?? waitingFor}”. If this is the first time: ` +
          "place HOME on the Lab Map, then check the G1 localization card." });
        setWaitingFor(null);
        onSwitched?.();
      }
    }, 2500);
    return () => clearInterval(t);
  }, [waitingFor, load, onSwitched]);

  async function withPin(run: (pin: string) => Promise<void>) {
    const pin = await ensurePin();
    if (!pin) return;
    setBusy(true);
    try {
      await run(pin);
    } catch (e) {
      const text = e instanceof Error ? e.message : String(e);
      if (/PIN/i.test(text)) forgetPin();
      setMsg({ text, error: true });
    } finally {
      setBusy(false);
    }
  }

  const useMap = (m: MapItem) => withPin(async (pin) => {
    setConfirm(null);
    setLog([]);
    await postJson("/api/map/maps/use", { pin, name: m.name }, 20000);
    setMsg({ text: `Switching to “${m.title}” … the localizer and guide restart, Studio restarts too (about 30–60 s).` });
    setWaitingFor(m.name);
  });

  const saveNote = (m: MapItem) => withPin(async (pin) => {
    await sendJson("PUT", `/api/map/maps/${encodeURIComponent(m.name)}/note`,
      { pin, title: m.title, note: m.note, recommended: m.recommended });
    setEdit(null);
    await load();
    setMsg({ text: "Note saved." });
  });

  const switching = !!waitingFor || data?.switch?.state === "running";
  const current = data?.maps.find((m) => m.active);

  return (
    <section className={compact ? "rounded-lg border border-[#d8dde1] bg-white px-4 py-3" : "mb-6 border border-[#dfe3e1] bg-white p-5"}>
      {pinDialog}
      {compact ? (
        <div className="flex flex-wrap items-center gap-3">
          <span className="text-[12px] font-bold uppercase tracking-[0.08em] text-[#36414b]">Map in use</span>
          <span className="text-[14px] font-bold text-[#292f33]">{current?.title ?? data?.active ?? "…"}</span>
          {current?.recommended && (
            <span className="rounded bg-[#eaf7f2] px-1.5 py-0.5 text-[10px] font-bold uppercase text-[#00866a]">✓ Recommended</span>
          )}
          {current?.note && <span className="hidden text-[12px] text-[#657078] lg:inline">{current.note}</span>}
          {switching && <span className="text-[12px] font-semibold text-[#9a5b00]">Switching map …</span>}
          <button onClick={() => setOpen(!open)}
            className="ml-auto rounded border border-[#009b77] px-3 py-1.5 text-[12px] font-bold text-[#00866a]">
            {open ? "Close" : `Change map${data ? ` (${data.maps.length})` : ""}`}
          </button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-[17px] font-bold text-[#292f33]">Lab maps</h2>
            <p className="mt-1 text-[12px] text-[#657078]">
              Choose the map G1 walks on. Each map keeps its own HOME, destinations and no-go zones.
            </p>
          </div>
          <button onClick={() => void load()} className="text-[12px] font-bold text-[#00866a] underline">Refresh</button>
        </div>
      )}

      {msg && (
        <div className={`mt-3 rounded border px-3 py-2 text-[12px] font-semibold ${msg.error ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`}>
          {msg.text}
        </div>
      )}
      {offline && !switching && <div className="mt-3 text-[12px] text-[#9a5b00]">Studio API not reachable.</div>}

      {open && <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-4">
        {data?.maps.map((m) => (
          <div key={m.name} className={`rounded-lg border p-3 ${m.active ? "border-[#009b77] ring-1 ring-[#009b77]" : "border-[#dfe3e1]"}`}>
            <div className="flex h-36 items-center justify-center overflow-hidden rounded bg-[#f4f5f4]">
              {/* eslint-disable-next-line @next/next/no-img-element */}
              <img src={`${apiBase()}/api/map/maps/${encodeURIComponent(m.name)}/preview.png`} alt={m.title}
                className="max-h-full max-w-full object-contain"
                onError={(e) => { (e.target as HTMLImageElement).style.display = "none"; }} />
            </div>
            <div className="mt-2 flex flex-wrap items-center gap-2">
              <span className="text-[14px] font-bold text-[#292f33]">{m.title}</span>
              {m.active && <span className="rounded bg-[#009b77] px-1.5 py-0.5 text-[10px] font-bold uppercase text-white">In use</span>}
              {m.recommended && <span className="rounded bg-[#eaf7f2] px-1.5 py-0.5 text-[10px] font-bold uppercase text-[#00866a]">✓ Recommended</span>}
            </div>
            <div className="text-[11px] text-[#8a949c]" data-no-translate>{m.name}</div>
            {m.note && <p className="mt-1 text-[12px] text-[#566373]">{m.note}</p>}
            <div className="mt-3 flex gap-2">
              {!m.active && (
                <button onClick={() => setConfirm(m)} disabled={busy || switching}
                  className="rounded bg-[#009b77] px-3 py-1.5 text-[12px] font-bold text-white disabled:opacity-40">
                  Use this map
                </button>
              )}
              <button onClick={() => setEdit({ ...m })} disabled={busy}
                className="rounded border border-[#c6ccd1] px-3 py-1.5 text-[12px] font-bold text-[#36414b] disabled:opacity-40">
                Edit note
              </button>
            </div>
          </div>
        ))}
        {data && data.maps.length === 0 && <div className="text-[12px] text-[#8a949c]">No maps found on the robot.</div>}
      </div>}

      {(switching || log.length > 0) && (
        <div className="mt-4">
          <div className="text-[12px] font-semibold text-[#566373]">{switching ? "Switching map …" : "Last map switch"}</div>
          <pre className="mt-1 max-h-48 overflow-auto rounded bg-[#292f33] p-3 text-[11px] leading-4 text-[#e7ece9]" data-no-translate>
            {log.join("\n") || "starting …"}
          </pre>
        </div>
      )}

      {confirm && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={() => setConfirm(null)}>
          <div className="w-full max-w-[460px] rounded-lg bg-white p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-[17px] font-bold text-[#292f33]">Use “{confirm.title}”?</h3>
            <ul className="mt-2 list-disc pl-5 text-[13px] text-[#36414b]">
              <li>G1 must stand still – no tour, walk or show running.</li>
              <li>The localizer and guide restart on the new map; Studio restarts too (about 30–60 s).</li>
              <li>HOME, destinations and no-go zones of the current map are kept with it.</li>
              <li>First time on this map: place HOME on the Lab Map afterwards.</li>
            </ul>
            <div className="mt-4 flex justify-end gap-2">
              <button onClick={() => setConfirm(null)} className="rounded border border-[#c6ccd1] px-4 py-2 text-[13px] font-bold text-[#36414b]">Cancel</button>
              <button onClick={() => void useMap(confirm)} disabled={busy}
                className="rounded bg-[#009b77] px-5 py-2 text-[13px] font-bold text-white disabled:opacity-40">Switch map</button>
            </div>
          </div>
        </div>
      )}

      {edit && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={() => setEdit(null)}>
          <div className="w-full max-w-[520px] rounded-lg bg-white p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
            <h3 className="text-[17px] font-bold text-[#292f33]">Map note</h3>
            <div className="text-[11px] text-[#8a949c]" data-no-translate>{edit.name}</div>
            <span className="mt-3 block text-[12px] font-semibold text-[#566373]">Name shown in Studio</span>
            <input className={input} maxLength={80} value={edit.title} onChange={(e) => setEdit({ ...edit, title: e.target.value })} />
            <span className="mt-3 block text-[12px] font-semibold text-[#566373]">Note (e.g. “Use this one for tours”)</span>
            <textarea rows={3} maxLength={300} className={input} value={edit.note} onChange={(e) => setEdit({ ...edit, note: e.target.value })} />
            <label className="mt-3 flex items-center gap-2 text-[13px] text-[#36414b]">
              <input type="checkbox" checked={edit.recommended} onChange={(e) => setEdit({ ...edit, recommended: e.target.checked })} />
              Recommended map (only one map can be recommended)
            </label>
            <div className="mt-4 flex justify-end gap-2">
              <button onClick={() => setEdit(null)} className="rounded border border-[#c6ccd1] px-4 py-2 text-[13px] font-bold text-[#36414b]">Cancel</button>
              <button onClick={() => void saveNote(edit)} disabled={busy}
                className="rounded bg-[#009b77] px-5 py-2 text-[13px] font-bold text-white disabled:opacity-40">Save</button>
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
