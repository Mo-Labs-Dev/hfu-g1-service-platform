"use client";

// Study → Session: the live "stage" for the operator – G1's camera with the machine outline / parts,
// what G1 says right now, what its arms do, the question window as a countdown ring and the station progress.

import { useEffect, useRef, useState } from "react";
import { apiBase } from "@/lib/g1api";

type Props = {
  phase: string;
  sayNow?: string;
  body?: string;
  questionsLeft: number | null;
  questionSeconds: number;
  stationI: number;
  stations: { id: string; title: string }[];
  lastQ?: string;
  lastA?: string;
  title?: string;
  llSeen?: { angle: number; t: number } | null;
};

const PHASE_TEXT: Record<string, string> = {
  start: "Ready to welcome", welcoming: "Welcoming", ready: "Ready to walk", arriving: "Walking to the station",
  arrived: "At the station", explaining: "Explaining", questions: "Question window", deciding: "Decision",
  await_reaction: "Waiting for the lab manager", informing: "Information", reacted: "Demo running",
  following_up: "Follow-up", followed: "Ready for the QR code", qr_prompt: "QR code", at_qr: "Questionnaire",
  leaving: "Moving on", done: "Finished",
};

function Ring({ left, total }: { left: number; total: number }) {
  const r = 34, c = 2 * Math.PI * r, f = Math.max(0, Math.min(1, left / Math.max(1, total)));
  const col = left > 10 ? "#2fd3a6" : "#ff6b6b";
  return (
    <svg width="84" height="84" viewBox="0 0 84 84" aria-label={`${left} seconds left`}>
      <circle cx="42" cy="42" r={r} stroke="#2a3138" strokeWidth="7" fill="none" />
      <circle cx="42" cy="42" r={r} stroke={col} strokeWidth="7" fill="none" strokeLinecap="round"
        strokeDasharray={`${c * f} ${c}`} transform="rotate(-90 42 42)" style={{ transition: "stroke-dasharray 0.9s linear" }} />
      <text x="42" y="47" textAnchor="middle" fontSize="20" fontWeight="700" fill="#f1f3f5">{left}</text>
    </svg>
  );
}

function Bars({ on }: { on: boolean }) {
  return (
    <div className="flex h-6 items-end gap-[3px]" aria-hidden>
      {[0, 1, 2, 3, 4].map((i) => (
        <span key={i} className="w-[4px] rounded-sm bg-[#2fd3a6]"
          style={{ height: on ? undefined : 4, animation: on ? `g1bar 0.9s ${i * 0.12}s ease-in-out infinite` : "none" }} />
      ))}
      <style>{"@keyframes g1bar{0%,100%{height:4px}50%{height:22px}}"}</style>
    </div>
  );
}

export default function LiveStage(p: Props) {
  const [img, setImg] = useState<string>("");
  const [machine, setMachine] = useState<string>("");
  const [camErr, setCamErr] = useState("");
  const urlRef = useRef<string>("");

  useEffect(() => {
    let stop = false;
    async function loop() {
      while (!stop) {
        const t0 = Date.now();
        try {
          const r = await fetch(`${apiBase()}/api/study/live.jpg?t=${t0}`, { cache: "no-store" });
          if (!r.ok) throw new Error(`camera ${r.status}`);
          setMachine(r.headers.get("X-Machine") || "");
          const u = URL.createObjectURL(await r.blob());
          if (urlRef.current) URL.revokeObjectURL(urlRef.current);
          urlRef.current = u;
          setImg(u);
          setCamErr("");
        } catch (e) {
          setCamErr(e instanceof Error ? e.message : "camera");
          await new Promise((res) => setTimeout(res, 1500));
        }
        const wait = 650 - (Date.now() - t0);
        if (wait > 0) await new Promise((res) => setTimeout(res, wait));
      }
    }
    void loop();
    return () => { stop = true; if (urlRef.current) URL.revokeObjectURL(urlRef.current); };
  }, []);

  const speaking = !!p.sayNow;
  const q = p.phase === "questions" && p.questionsLeft !== null;
  const mBadge = machine === "found" ? ["Machine found", "bg-[#0f5c48] text-[#bff3e2]"]
    : machine && machine !== "none" ? [machine, "bg-[#3a2f12] text-[#ffd98a]"] : null;

  return (
    <section className="overflow-hidden rounded-xl bg-[#14181c] text-[#e9ecef] shadow-lg">
      <div className="grid grid-cols-1 lg:grid-cols-[minmax(0,1.15fr)_minmax(0,1fr)]">
        <div className="relative bg-black">
          {img ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={img} alt="G1 head camera" className="aspect-[4/3] w-full object-cover" />
          ) : (
            <div className="flex aspect-[4/3] w-full items-center justify-center text-[13px] text-[#8a949c]">{camErr || "connecting to the camera …"}</div>
          )}
          <div className="absolute left-3 top-3 flex items-center gap-2 rounded-full bg-black/60 px-3 py-1 text-[11px] font-bold tracking-wide">
            <span className="inline-block h-2 w-2 animate-pulse rounded-full bg-[#ff4d4f]" /> G1 CAMERA
          </div>
          {mBadge && <div className={`absolute right-3 top-3 rounded-full px-3 py-1 text-[11px] font-bold ${mBadge[1]}`}>{mBadge[0]}</div>}
          {p.body && (
            <div className={`absolute bottom-3 left-3 max-w-[85%] rounded-full px-3 py-1 text-[12px] font-bold ${p.body.startsWith("⚠") ? "bg-[#ff6b6b] text-white" : "bg-[#2fd3a6] text-[#0b2b22]"}`}>
              {p.body.startsWith("⚠") ? p.body : `✋ ${p.body}`}
            </div>
          )}
          {p.llSeen && Date.now() / 1000 - p.llSeen.t < 120 && (
            <div className="absolute bottom-3 right-3 rounded-full bg-black/60 px-3 py-1 text-[11px] font-bold text-[#bff3e2]">
              🧑 lab manager {p.llSeen.angle > 0 ? "+" : ""}{p.llSeen.angle.toFixed(0)}° · {Math.round(Date.now() / 1000 - p.llSeen.t)} s ago
            </div>
          )}
        </div>

        <div className="flex flex-col gap-4 p-5">
          <div className="flex items-start justify-between gap-3">
            <div>
              <div className="text-[11px] font-bold uppercase tracking-[0.14em] text-[#2fd3a6]">{PHASE_TEXT[p.phase] ?? p.phase}</div>
              <div className="mt-1 text-[20px] font-bold leading-tight">{p.title}</div>
            </div>
            {q && <Ring left={p.questionsLeft ?? 0} total={p.questionSeconds} />}
          </div>

          <div className="min-h-[110px] rounded-lg bg-[#1d2329] p-4">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-bold uppercase tracking-[0.12em] text-[#8a949c]">G1 says</span>
              <Bars on={speaking} />
            </div>
            <div className={`mt-2 text-[17px] leading-snug ${speaking ? "text-white" : "text-[#6c757d]"}`}>
              {speaking ? `“${p.sayNow}”` : "…"}
            </div>
          </div>

          {(p.lastQ || p.lastA) && (
            <div className="space-y-2 text-[13px]">
              {p.lastQ && <div className="ml-auto max-w-[90%] rounded-2xl rounded-br-sm bg-[#2b3440] px-3 py-2">🙋 {p.lastQ}</div>}
              {p.lastA && <div className="max-w-[90%] rounded-2xl rounded-bl-sm bg-[#0f5c48] px-3 py-2">🤖 {p.lastA}</div>}
            </div>
          )}

          <div className="mt-auto">
            <div className="mb-2 text-[11px] font-bold uppercase tracking-[0.12em] text-[#8a949c]">Tour</div>
            <div className="flex items-center gap-1.5 overflow-x-auto pb-1">
              {p.stations.map((s, i) => (
                <div key={s.id} className="flex items-center gap-1.5">
                  <div title={s.title}
                    className={`flex h-8 min-w-8 items-center justify-center rounded-full px-2 text-[12px] font-bold ${i < p.stationI ? "bg-[#0f5c48] text-[#bff3e2]" : i === p.stationI ? "bg-[#2fd3a6] text-[#0b2b22] ring-4 ring-[#2fd3a6]/25" : "bg-[#2a3138] text-[#8a949c]"}`}>
                    {i < p.stationI ? "✓" : s.id}
                  </div>
                  {i < p.stations.length - 1 && <div className={`h-[3px] w-6 rounded ${i < p.stationI ? "bg-[#0f5c48]" : "bg-[#2a3138]"}`} />}
                </div>
              ))}
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}
