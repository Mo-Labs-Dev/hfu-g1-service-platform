"use client";

// Modal: pick a point on the Lab Map (Shows & Missions -> "Go to point").
// Shows HOME, saved destinations and the no-go zones, so a point inside a zone is easy to avoid.

import { useEffect, useState } from "react";
import LabMapCanvas, { MapInfo, NogoZone, Pose } from "@/components/studio/LabMapCanvas";
import { apiBase, getJson } from "@/lib/g1api";

type Dest = { name: string; title_en: string; x: number; y: number };

function inZone(z: NogoZone, x: number, y: number): boolean {
  if (!z.enabled) return false;
  const margin = 0.25 + (z.kind === "line" ? (z.width ?? 0.2) / 2 : 0);
  const pts = z.points;
  const segs: [[number, number], [number, number]][] = pts.slice(1).map((p, i) => [pts[i], p]);
  if (z.kind === "area") segs.push([pts[pts.length - 1], pts[0]]);
  for (const [a, b] of segs) {
    const dx = b[0] - a[0];
    const dy = b[1] - a[1];
    const L2 = dx * dx + dy * dy;
    const t = L2 < 1e-12 ? 0 : Math.max(0, Math.min(1, ((x - a[0]) * dx + (y - a[1]) * dy) / L2));
    if (Math.hypot(x - (a[0] + t * dx), y - (a[1] + t * dy)) <= margin) return true;
  }
  if (z.kind !== "area") return false;
  let inside = false;
  for (let i = 0, j = pts.length - 1; i < pts.length; j = i++) {
    const [xi, yi] = pts[i];
    const [xj, yj] = pts[j];
    if (yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi) inside = !inside;
  }
  return inside;
}

export default function MapPointPicker({
  initial,
  onPick,
  onCancel,
}: {
  initial: { x: number; y: number } | null;
  onPick: (p: { x: number; y: number }) => void;
  onCancel: () => void;
}) {
  const [info, setInfo] = useState<(MapInfo & { alignment?: { home: Pose | null } }) | null>(null);
  const [zones, setZones] = useState<NogoZone[]>([]);
  const [dests, setDests] = useState<Dest[]>([]);
  const [point, setPoint] = useState<{ x: number; y: number } | null>(initial);
  const [error, setError] = useState("");

  useEffect(() => {
    getJson<MapInfo & { alignment?: { home: Pose | null } }>("/api/map/info")
      .then(setInfo)
      .catch((e) => setError(e instanceof Error ? e.message : String(e)));
    getJson<{ zones: NogoZone[] }>("/api/map/nogo").then((d) => setZones(d.zones)).catch(() => undefined);
    getJson<Dest[]>("/api/map/destinations").then(setDests).catch(() => undefined);
  }, []);

  const blocked = point ? zones.find((z) => inZone(z, point.x, point.y)) : undefined;

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-6" onClick={onCancel}>
      <div className="flex h-[80vh] w-full max-w-[1100px] flex-col rounded-lg bg-white p-4 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-[15px] font-bold text-[#292f33]">Pick the point on the map</h2>
          <span className="text-[12px] text-[#657078]">Click = choose · drag = move · wheel = zoom</span>
          <div className="ml-auto flex items-center gap-2">
            {point && (
              <span className={`text-[12px] font-semibold ${blocked ? "text-[#b42020]" : "text-[#36414b]"}`}>
                {blocked ? `⛔ inside “${blocked.name}”` : `x ${point.x.toFixed(2)} m, y ${point.y.toFixed(2)} m`}
              </span>
            )}
            <button onClick={onCancel} className="rounded px-3 py-1.5 text-[13px] font-semibold text-[#566373] hover:bg-[#f0f2f3]">
              Cancel
            </button>
            <button
              onClick={() => point && onPick(point)}
              disabled={!point || !!blocked}
              className="rounded bg-[#009b77] px-4 py-1.5 text-[13px] font-bold text-white disabled:opacity-40"
            >
              Use this point
            </button>
          </div>
        </div>
        <div className="mt-3 min-h-0 flex-1 rounded border border-[#d8dde1]">
          {error ? (
            <div className="flex h-full items-center justify-center text-[13px] text-[#b42020]">{error}</div>
          ) : info ? (
            <LabMapCanvas
              info={info}
              imageUrl={`${apiBase()}/api/map/image.png`}
              routes={[]}
              visible={{}}
              home={info.alignment?.home ?? null}
              live={null}
              showLabels
              placingHome={false}
              draftHome={null}
              onDraftHome={() => undefined}
              zones={zones}
              overlayCircles={[
                ...dests.map((d) => ({ x: d.x, y: d.y, r: 0.2, color: "#d79616", label: d.title_en })),
                ...(point ? [{ x: point.x, y: point.y, r: 0.25, color: blocked ? "#b42020" : "#2f6fdb", label: "here" }] : []),
              ]}
              onMapClick={(p) => setPoint(p)}
            />
          ) : (
            <div className="flex h-full items-center justify-center text-[13px] text-[#657078]">Loading map…</div>
          )}
        </div>
      </div>
    </div>
  );
}
