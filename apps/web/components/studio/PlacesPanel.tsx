"use client";

// G1 Studio - Places (Shows & Missions)
// Every Lab Map destination is a place in the lab (Yaskawa work place, 3D printing, kitchen ...).
// Anyone in Studio can write what happens there, what to watch out for and who helps - G1 says it in the
// "Explain place" block. "Tour from places" builds a show: pick 4-5 places, add an instruction per place.

import { useEffect, useState } from "react";
import { apiBase, getJson } from "@/lib/g1api";

export type Place = {
  name: string; title: string; title_de?: string; info_updated?: string; photo?: string;
  about_en?: string; about_de?: string; safety_en?: string; safety_de?: string; contact?: string;
};
export type PlaceInfo = Pick<Place, "about_en" | "about_de" | "safety_en" | "safety_de" | "contact">;
export type TourStep = {
  type: "walk" | "explain" | "pause" | "home"; destination?: string; extra_en?: string; extra_de?: string; text?: string;
};

const input = "w-full rounded border border-[#c6ccd1] px-2.5 py-1.5 text-[13px] text-[#292f33] outline-none focus:border-[#009b77]";
const hasInfo = (p: Place) => !!(p.about_en || p.about_de);
export const photoUrl = (p: Place) =>
  `${apiBase()}/api/map/destinations/${encodeURIComponent(p.name)}/photo.jpg?v=${p.photo || ""}`;

export function PlacesCard({ places, disabled, onEdit, onTour, onRecord }: {
  places: Place[]; disabled: boolean; onEdit: (p: Place) => void; onTour: () => void; onRecord: () => void;
}) {
  return (
    <section className="h-fit rounded-lg border border-[#d8dde1] bg-white p-4">
      <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">Places</h2>
      <p className="mt-1 text-[11px] text-[#8a949c]">What happens at each place – G1 explains it on a tour.</p>
      <div className="mt-3 flex flex-col gap-1">
        {places.length === 0 && (
          <div className="text-[12px] text-[#9a5b00]">No places yet – save destinations on the Lab Map page.</div>
        )}
        {places.map((p) => (
          <button key={p.name} onClick={() => onEdit(p)}
            className="flex items-center gap-2 rounded bg-[#f4f5f4] px-3 py-1.5 text-left text-[12px] text-[#36414b] hover:bg-[#eaedeb]">
            {p.photo
              ? <img src={photoUrl(p)} alt="" className="h-7 w-10 shrink-0 rounded object-cover" />
              : <span className="flex h-7 w-10 shrink-0 items-center justify-center rounded bg-[#e4e8eb] text-[11px]">📷</span>}
            <span className="flex-1 truncate">{p.title}</span>
            {hasInfo(p)
              ? <span className="text-[10px] font-bold text-[#00866a]">✓ info</span>
              : <span className="text-[10px] font-bold text-[#9a5b00]">add info</span>}
          </button>
        ))}
      </div>
      <button onClick={onRecord} disabled={disabled}
        className="mt-3 w-full rounded border border-[#009b77] py-2 text-[13px] font-bold text-[#00866a] disabled:opacity-40">
        📍 Record place here
      </button>
      <button onClick={onTour} disabled={disabled || places.length === 0}
        className="mt-2 w-full rounded bg-[#009b77] py-2 text-[13px] font-bold text-white disabled:opacity-40">
        🗺 Tour from places
      </button>
    </section>
  );
}

export function PlaceInfoDialog({ place, busy, onClose, onSave, onPhoto }: {
  place: Place; busy: boolean; onClose: () => void; onSave: (info: PlaceInfo) => void;
  onPhoto: (file: File | null) => void;
}) {
  const [f, setF] = useState<PlaceInfo>({
    about_en: place.about_en || "", about_de: place.about_de || "", safety_en: place.safety_en || "",
    safety_de: place.safety_de || "", contact: place.contact || "",
  });
  const set = (k: keyof PlaceInfo) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const label = "mt-3 block text-[12px] font-semibold text-[#566373]";
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="max-h-[90vh] w-full max-w-[640px] overflow-y-auto rounded-lg bg-white p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="text-[18px] font-bold text-[#292f33]">{place.title}</h2>
        <p className="text-[12px] text-[#8a949c]">
          G1 says this when a show or tour explains this place.{place.info_updated ? ` Last edited ${place.info_updated}.` : ""}
        </p>
        <span className={label}>Photo (shown in Studio and in the visitor app)</span>
        <div className="flex items-center gap-3">
          {place.photo
            ? <img src={photoUrl(place)} alt={place.title} className="h-28 w-40 rounded border border-[#d8dde1] object-cover" />
            : <div className="flex h-28 w-40 items-center justify-center rounded border border-dashed border-[#c6ccd1] text-[12px] text-[#8a949c]">No photo yet</div>}
          <div className="flex flex-col gap-2">
            <label className={`cursor-pointer rounded border border-[#009b77] px-3 py-1.5 text-center text-[12px] font-bold text-[#00866a] ${busy ? "pointer-events-none opacity-40" : ""}`}>
              {place.photo ? "Change photo" : "Add photo"}
              <input type="file" accept="image/*" className="hidden"
                onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) onPhoto(f); }} />
            </label>
            {place.photo && (
              <button onClick={() => onPhoto(null)} disabled={busy}
                className="rounded border border-[#c6ccd1] px-3 py-1.5 text-[12px] font-bold text-[#36414b] disabled:opacity-40">Remove photo</button>
            )}
          </div>
        </div>
        <span className={label}>What happens here (G1 explains it)</span>
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
          <textarea rows={4} maxLength={800} className={input} placeholder="English – e.g. Here students print parts for their projects on our 3D printers."
            value={f.about_en} onChange={set("about_en")} />
          <textarea rows={4} maxLength={800} className={input} placeholder="Deutsch – z. B. Hier drucken Studierende Teile für ihre Projekte."
            value={f.about_de} onChange={set("about_de")} />
        </div>
        <span className={label}>Safety note (optional)</span>
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
          <input maxLength={800} className={input} placeholder="e.g. The nozzle is hot – please don't touch." value={f.safety_en} onChange={set("safety_en")} />
          <input maxLength={800} className={input} placeholder="z. B. Die Düse ist heiß – bitte nicht berühren." value={f.safety_de} onChange={set("safety_de")} />
        </div>
        <span className={label}>Who helps here (optional)</span>
        <input maxLength={80} className={input} placeholder="e.g. the lab staff / Mr. Müller" value={f.contact} onChange={set("contact")} />
        <div className="mt-5 flex justify-end gap-2">
          <button onClick={onClose} className="rounded border border-[#c6ccd1] px-4 py-2 text-[13px] font-bold text-[#36414b]">Cancel</button>
          <button onClick={() => onSave(f)} disabled={busy}
            className="rounded bg-[#009b77] px-5 py-2 text-[13px] font-bold text-white disabled:opacity-40">Save</button>
        </div>
      </div>
    </div>
  );
}

type Pick_ = { name: string; extra_en: string; extra_de: string };

export function TourBuilderDialog({ places, onClose, onCreate }: {
  places: Place[]; onClose: () => void; onCreate: (title: string, steps: TourStep[]) => void;
}) {
  const [picked, setPicked] = useState<Pick_[]>([]);
  const [questions, setQuestions] = useState(true);
  const [home, setHome] = useState(true);
  const [title, setTitle] = useState("");
  const byName = Object.fromEntries(places.map((p) => [p.name, p]));
  const toggle = (name: string) =>
    setPicked((ps) => (ps.some((p) => p.name === name) ? ps.filter((p) => p.name !== name) : [...ps, { name, extra_en: "", extra_de: "" }]));
  const move = (i: number, dir: -1 | 1) =>
    setPicked((ps) => {
      if (i + dir < 0 || i + dir >= ps.length) return ps;
      const n = [...ps];
      [n[i], n[i + dir]] = [n[i + dir], n[i]];
      return n;
    });
  const edit = (i: number, patch: Partial<Pick_>) => setPicked((ps) => ps.map((p, j) => (j === i ? { ...p, ...patch } : p)));

  function create() {
    const steps: TourStep[] = [];
    for (const p of picked) {
      const t = byName[p.name]?.title || p.name;
      steps.push({ type: "walk", destination: p.name });
      steps.push({ type: "explain", destination: p.name, extra_en: p.extra_en.trim(), extra_de: p.extra_de.trim() });
      if (questions) steps.push({ type: "pause", text: `Questions at ${t} – press Continue to go on` });
    }
    if (home) steps.push({ type: "home" });
    const auto = "Lab tour: " + picked.map((p) => byName[p.name]?.title || p.name).join(", ");
    onCreate((title.trim() || auto).slice(0, 80), steps);
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="max-h-[90vh] w-full max-w-[760px] overflow-y-auto rounded-lg bg-white p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="text-[18px] font-bold text-[#292f33]">Tour from places</h2>
        <p className="text-[12px] text-[#8a949c]">Pick the places in the order G1 should visit them (4–5 is a good tour).</p>
        <div className="mt-3 flex flex-wrap gap-1.5">
          {places.map((p) => {
            const i = picked.findIndex((x) => x.name === p.name);
            return (
              <button key={p.name} onClick={() => toggle(p.name)}
                className={`rounded-full border px-3 py-1 text-[12px] font-semibold ${i >= 0 ? "border-[#009b77] bg-[#009b77] text-white" : "border-[#c6ccd1] bg-white text-[#36414b] hover:border-[#009b77]"}`}>
                {i >= 0 ? `${i + 1}. ` : ""}{p.title}{hasInfo(p) ? "" : " ⚠"}
              </button>
            );
          })}
        </div>
        {picked.some((p) => byName[p.name] && !hasInfo(byName[p.name])) && (
          <div className="mt-2 text-[11px] text-[#9a5b00]">⚠ No information yet – G1 will only say the place name. Add it under Places.</div>
        )}
        <div className="mt-4 flex flex-col gap-3">
          {picked.map((p, i) => (
            <div key={p.name} className="rounded border border-[#e0e3e1] p-3">
              <div className="flex items-center gap-2">
                <span className="text-[13px] font-bold text-[#292f33]">{i + 1}. {byName[p.name]?.title || p.name}</span>
                <span className="ml-auto flex gap-1">
                  <button onClick={() => move(i, -1)} className="rounded border border-[#c6ccd1] px-2 text-[12px]">↑</button>
                  <button onClick={() => move(i, 1)} className="rounded border border-[#c6ccd1] px-2 text-[12px]">↓</button>
                  <button onClick={() => toggle(p.name)} className="rounded border border-[#c6ccd1] px-2 text-[12px]">✕</button>
                </span>
              </div>
              <div className="mt-2 grid grid-cols-1 gap-2 md:grid-cols-2">
                <input className={input} maxLength={400} placeholder="Extra instruction here (optional, English)"
                  value={p.extra_en} onChange={(e) => edit(i, { extra_en: e.target.value })} />
                <input className={input} maxLength={400} placeholder="Zusätzliche Anweisung (optional, Deutsch)"
                  value={p.extra_de} onChange={(e) => edit(i, { extra_de: e.target.value })} />
              </div>
            </div>
          ))}
        </div>
        <label className="mt-4 flex items-center gap-2 text-[13px] text-[#36414b]">
          <input type="checkbox" checked={questions} onChange={(e) => setQuestions(e.target.checked)} />
          Wait for questions at every place (Continue button)
        </label>
        <label className="mt-1 flex items-center gap-2 text-[13px] text-[#36414b]">
          <input type="checkbox" checked={home} onChange={(e) => setHome(e.target.checked)} />
          Walk back to HOME at the end
        </label>
        <input className={`${input} mt-3`} maxLength={80} placeholder="Tour name (optional)" value={title} onChange={(e) => setTitle(e.target.value)} />
        <div className="mt-5 flex justify-end gap-2">
          <button onClick={onClose} className="rounded border border-[#c6ccd1] px-4 py-2 text-[13px] font-bold text-[#36414b]">Cancel</button>
          <button onClick={create} disabled={picked.length === 0}
            className="rounded bg-[#009b77] px-5 py-2 text-[13px] font-bold text-white disabled:opacity-40">Build tour</button>
        </div>
      </div>
    </div>
  );
}

type LivePose = { x: number; y: number; yaw: number; source: string; quality?: string };
export type RecordedPlace = { title_en: string; title_de: string; x: number; y: number; yaw: number };

const slug = (t: string) => t.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);

// Walk G1 to the work place (where a visitor tour should stop, facing the machine) and save it there.
export function RecordPlaceDialog({ places, busy, onClose, onSave }: {
  places: Place[]; busy: boolean; onClose: () => void; onSave: (p: RecordedPlace) => void;
}) {
  const [pose, setPose] = useState<LivePose | null>(null);
  const [why, setWhy] = useState("Looking for G1 …");
  const [en, setEn] = useState("");
  const [de, setDe] = useState("");
  useEffect(() => {
    let alive = true;
    const poll = () =>
      getJson<{ pose: LivePose | null; detail?: string }>("/api/map/live", 3000)
        .then((r) => {
          if (!alive) return;
          setPose(r.pose);
          setWhy(r.pose ? "" : r.detail || "G1 is not on the map");
        })
        .catch(() => alive && setWhy("Studio API not answering"));
    poll();
    const t = setInterval(poll, 1000);
    return () => { alive = false; clearInterval(t); };
  }, []);
  const good = !!pose && pose.source === "lidar_localizer" && pose.quality === "good";
  const existing = places.find((p) => p.name === slug(en));
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4" onClick={onClose}>
      <div className="w-full max-w-[520px] rounded-lg bg-white p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="text-[18px] font-bold text-[#292f33]">📍 Record place here</h2>
        <p className="mt-1 text-[12px] text-[#657078]">
          Walk G1 to the place where a tour should stop – about 1–1.5 m in front, facing it (Yaskawa: outside the cell).
          G1 will stop here and face this way.
        </p>
        <div className={`mt-3 rounded border px-3 py-2 text-[13px] font-semibold ${good ? "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]" : "border-[#f2e2c4] bg-[#fffaf0] text-[#9a5b00]"}`}>
          {pose
            ? `G1 at x ${pose.x.toFixed(2)}, y ${pose.y.toFixed(2)}, facing ${Math.round((pose.yaw * 180) / Math.PI)}° – ` +
              (good ? "LiDAR localization good" : `localization ${pose.quality || pose.source} – wait until it is good`)
            : why}
        </div>
        <span className="mt-3 block text-[12px] font-semibold text-[#566373]">Name</span>
        <div className="grid grid-cols-1 gap-2 md:grid-cols-2">
          <input className={input} maxLength={60} placeholder="e.g. 3D printing" value={en} onChange={(e) => setEn(e.target.value)} />
          <input className={input} maxLength={60} placeholder="z. B. 3D-Druck" value={de} onChange={(e) => setDe(e.target.value)} />
        </div>
        {existing && <div className="mt-1 text-[11px] text-[#9a5b00]">“{existing.title}” exists – it moves here, its information stays.</div>}
        <div className="mt-5 flex justify-end gap-2">
          <button onClick={onClose} className="rounded border border-[#c6ccd1] px-4 py-2 text-[13px] font-bold text-[#36414b]">Close</button>
          <button disabled={busy || !good || !en.trim()}
            onClick={() => pose && onSave({ title_en: en.trim(), title_de: de.trim(), x: pose.x, y: pose.y, yaw: pose.yaw })}
            className="rounded bg-[#009b77] px-5 py-2 text-[13px] font-bold text-white disabled:opacity-40">Save place</button>
        </div>
      </div>
    </div>
  );
}
