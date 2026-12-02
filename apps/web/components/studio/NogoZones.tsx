"use client";

// No-go zones on the Lab Map: areas and virtual walls G1 never walks into (classic + Nav2).
// Draw: "+ Area" / "+ Wall", click points on the map, "Finish", name it, "Save zones" (PIN).

import { useCallback, useEffect, useState } from "react";
import { getJson, sendJson } from "@/lib/g1api";
import type { NogoZone } from "@/components/studio/LabMapCanvas";

type Draft = { kind: "area" | "line"; points: [number, number][] };

export function useNogoZones(withPin: (run: (pin: string) => Promise<void>) => Promise<void>, flash: (t: string, e?: boolean) => void) {
  const [zones, setZones] = useState<NogoZone[]>([]);
  const [saved, setSaved] = useState<string>("[]");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [selected, setSelected] = useState<string | null>(null);
  const [warnings, setWarnings] = useState<string[]>([]);
  const [name, setName] = useState("");
  const [width, setWidth] = useState(0.3);
  const [loadError, setLoadError] = useState("");

  const load = useCallback(async () => {
    try {
      const d = await getJson<{ zones: NogoZone[]; warnings: string[] }>("/api/map/nogo");
      setZones(d.zones);
      setSaved(JSON.stringify(d.zones));
      setWarnings(d.warnings || []);
      setLoadError("");
    } catch (e) {
      setLoadError(e instanceof Error ? e.message : String(e));
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const dirty = JSON.stringify(zones) !== saved;

  const onMapClick = useCallback(
    (p: { x: number; y: number }) => {
      if (!draft) return false;
      setDraft({ ...draft, points: [...draft.points, [Math.round(p.x * 100) / 100, Math.round(p.y * 100) / 100]] });
      return true;
    },
    [draft],
  );

  function finish() {
    if (!draft) return;
    const need = draft.kind === "area" ? 3 : 2;
    if (draft.points.length < need) {
      flash(`An ${draft.kind === "area" ? "area needs 3" : "wall needs 2"} or more points.`, true);
      return;
    }
    const z: NogoZone = {
      id: Math.random().toString(36).slice(2, 10),
      name: name.trim() || (draft.kind === "area" ? "No-go area" : "Virtual wall"),
      kind: draft.kind,
      points: draft.points,
      enabled: true,
      ...(draft.kind === "line" ? { width } : {}),
    };
    setZones([...zones, z]);
    setSelected(z.id);
    setDraft(null);
    setName("");
  }

  async function save() {
    await withPin(async (pin) => {
      const d = await sendJson<{ zones: NogoZone[]; warnings: string[] }>("PUT", "/api/map/nogo", { pin, zones });
      setZones(d.zones);
      setSaved(JSON.stringify(d.zones));
      setWarnings(d.warnings || []);
      const on = d.zones.filter((z) => z.enabled).length;
      flash(`${on} no-go zone${on === 1 ? "" : "s"} active. Classic walking uses them now; Nav2 after its next start.`);
    });
  }

  const panel = (
    <section className="rounded-lg border border-[#d8dde1] bg-white p-5">
      <div className="flex items-center justify-between">
        <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">No-go zones</h2>
        {dirty && <span className="rounded bg-[#fff4de] px-2 py-0.5 text-[11px] font-bold text-[#9a6200]">not saved</span>}
      </div>
      <p className="mt-2 text-[12px] leading-[18px] text-[#657078]">
        Places G1 must never walk into – the iron door, stairs, a fragile machine. Both walking engines respect them; G1
        keeps its body 25 cm away.
      </p>
      {loadError && <p className="mt-2 text-[12px] font-semibold text-[#b42020]">{loadError}</p>}

      <ul className="mt-3 space-y-2">
        {zones.length === 0 && !draft && <li className="text-[12px] text-[#657078]">No zones yet.</li>}
        {zones.map((z) => (
          <li
            key={z.id}
            className={`flex items-center gap-2 rounded border px-2 py-1.5 text-[13px] ${selected === z.id ? "border-[#c62828] bg-[#fdf3f3]" : "border-[#eceff1]"}`}
          >
            <input
              type="checkbox"
              checked={z.enabled}
              title="Active"
              onChange={(e) => setZones(zones.map((x) => (x.id === z.id ? { ...x, enabled: e.target.checked } : x)))}
            />
            <button onClick={() => setSelected(selected === z.id ? null : z.id)} className="min-w-0 flex-1 truncate text-left">
              <span className={`font-semibold ${z.enabled ? "text-[#36414b]" : "text-[#9aa3aa] line-through"}`}>{z.name}</span>
              <span className="ml-2 text-[11px] text-[#8a949c]">{z.kind === "area" ? "area" : `wall ${(z.width ?? 0.2).toFixed(2)} m`}</span>
            </button>
            <button
              onClick={() => {
                const n = window.prompt("Name of the zone", z.name);
                if (n && n.trim()) setZones(zones.map((x) => (x.id === z.id ? { ...x, name: n.trim().slice(0, 60) } : x)));
              }}
              className="rounded px-1.5 py-0.5 text-[12px] font-semibold text-[#566373] hover:bg-[#f0f2f3]"
              title="Rename"
            >
              ✎
            </button>
            <button
              onClick={() => setZones(zones.filter((x) => x.id !== z.id))}
              className="rounded px-1.5 py-0.5 text-[12px] font-semibold text-[#b42020] hover:bg-[#fdecec]"
              title="Delete"
            >
              ×
            </button>
          </li>
        ))}
      </ul>

      {draft ? (
        <div className="mt-3 space-y-2 rounded border border-[#f3c6c6] bg-[#fdf6f6] p-3">
          <p className="text-[12px] font-semibold text-[#8a1f1f]">
            {draft.kind === "area" ? "Click the corners of the area on the map" : "Click along the wall on the map"} ·{" "}
            {draft.points.length} point{draft.points.length === 1 ? "" : "s"}
          </p>
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={60}
            placeholder={draft.kind === "area" ? "Name, e.g. Iron door" : "Name, e.g. Stairs edge"}
            className="w-full rounded border border-[#c6ccd1] px-3 py-2 text-[13px]"
          />
          {draft.kind === "line" && (
            <label className="flex items-center gap-2 text-[12px] text-[#36414b]">
              Width
              <input
                type="range"
                min={0.1}
                max={1}
                step={0.05}
                value={width}
                onChange={(e) => setWidth(Number(e.target.value))}
              />
              {width.toFixed(2)} m
            </label>
          )}
          <div className="flex flex-wrap gap-2">
            <button onClick={finish} className="rounded bg-[#c62828] px-3 py-1.5 text-[12px] font-bold text-white">
              Finish
            </button>
            <button
              onClick={() => setDraft({ ...draft, points: draft.points.slice(0, -1) })}
              disabled={!draft.points.length}
              className="rounded border border-[#c6ccd1] px-3 py-1.5 text-[12px] font-semibold text-[#36414b] disabled:opacity-40"
            >
              Undo point
            </button>
            <button onClick={() => setDraft(null)} className="rounded px-3 py-1.5 text-[12px] font-semibold text-[#566373] hover:bg-[#f0f2f3]">
              Cancel
            </button>
          </div>
        </div>
      ) : (
        <div className="mt-3 flex flex-wrap gap-2">
          <button
            onClick={() => setDraft({ kind: "area", points: [] })}
            className="rounded border border-[#c6ccd1] px-3 py-2 text-[13px] font-bold text-[#36414b] hover:border-[#c62828]"
          >
            + Area
          </button>
          <button
            onClick={() => setDraft({ kind: "line", points: [] })}
            className="rounded border border-[#c6ccd1] px-3 py-2 text-[13px] font-bold text-[#36414b] hover:border-[#c62828]"
          >
            + Wall
          </button>
          <button
            onClick={() => void save()}
            disabled={!dirty}
            className="ml-auto rounded bg-[#009b77] px-4 py-2 text-[13px] font-bold text-white disabled:opacity-40"
          >
            Save zones
          </button>
          {dirty && (
            <button onClick={() => void load()} className="rounded px-2 py-2 text-[12px] font-semibold text-[#566373] hover:bg-[#f0f2f3]">
              Discard
            </button>
          )}
        </div>
      )}

      {warnings.length > 0 && (
        <ul className="mt-3 space-y-1 rounded bg-[#fff4de] px-3 py-2 text-[12px] font-semibold text-[#9a6200]">
          {warnings.map((w) => (
            <li key={w}>⚠ {w}</li>
          ))}
        </ul>
      )}
    </section>
  );

  return { zones, draft, selected, onMapClick, panel, drawing: draft !== null };
}
