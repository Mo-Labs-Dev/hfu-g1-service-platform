"use client";

// G1 Studio - System
// Everything that used to need the terminal:
//   - Update center: drop an update (.tar.gz) -> check -> install (backup first) -> undo
//   - Start / stop / status / backup buttons with live output
//   - Logs of every service

import { useCallback, useEffect, useRef, useState } from "react";
import { apiBase, getJson, postJson } from "@/lib/g1api";
import { usePin } from "@/components/studio/usePin";

type FileRow = { path: string; target: "robot" | "studio"; state: "new" | "changed" | "same"; bytes: number };
type Hint = { key: string; text: string };
type Check = { files: FileRow[]; restart: Hint[]; roots: Record<string, string> };
type Update = { id: string; t: string; file: string; replaced: string[]; added: string[]; undone: boolean };
type Action = { id: string; label: string; description: string; confirm_home: boolean };
type ActionStatus = { running: string | null; last: { label?: string; ok?: boolean; finished?: string } | null; output: string[] };

const card = "rounded-xl border border-[#d8dde1] bg-white p-5";
const h2 = "text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]";
const STATE_STYLE: Record<string, string> = {
  new: "bg-[#eaf7f2] text-[#00866a]", changed: "bg-[#fff4e0] text-[#9a5b00]", same: "bg-[#f0f2f3] text-[#8a949c]",
};
const GROUPS: [string, string[]][] = [
  ["Everyday", ["status", "start_all", "backup", "desktop_icon"]],
  ["Walking", ["start_guide", "restart_guide", "stop_guide", "start_nav2_dry", "start_nav2", "stop_nav2"]],
  ["Repair", ["restart_teleop", "restart_camera"]],
];

export default function SystemPage() {
  const { ensurePin, forgetPin, pinDialog } = usePin();
  const [message, setMessage] = useState<{ text: string; error?: boolean } | null>(null);
  const flash = useCallback((text: string, error = false) => {
    setMessage({ text, error });
    setTimeout(() => setMessage(null), 8000);
  }, []);

  return (
    <div className="min-h-[calc(100vh-88px)] bg-[#f7f8f7]">
      {pinDialog}
      <section className="border-b border-[#e0e3e1] bg-white">
        <div className="mx-auto flex max-w-[1500px] flex-wrap items-center gap-4 px-6 py-4 md:px-10">
          <div>
            <div className="h-[3px] w-10 bg-[#009b77]" />
            <h1 className="mt-2 text-[24px] font-bold tracking-[-0.03em] text-[#292f33]">System</h1>
          </div>
          <p className="text-[13px] text-[#657078]">Updates, start / stop and logs – without the terminal</p>
          <button onClick={() => void (async () => {
              const pin = await ensurePin();
              if (!pin) return;
              try {
                await postJson("/api/system/restart-backend", { pin });
                flash("Backend restarts – the page reloads in 10 s.");
                setTimeout(() => window.location.reload(), 10000);
              } catch (e) {
                const t = e instanceof Error ? e.message : String(e);
                if (/PIN/i.test(t)) forgetPin();
                flash(t, true);
              }
            })()}
            className="ml-auto rounded border border-[#c6ccd1] px-4 py-2 text-[12px] font-bold text-[#36414b] hover:border-[#009b77]">
            ⟳ Restart backend
          </button>
        </div>
      </section>
      {message && (
        <div className="mx-auto max-w-[1500px] px-6 pt-4 md:px-10">
          <div className={`rounded border px-4 py-2 text-[13px] font-semibold ${message.error ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`}>{message.text}</div>
        </div>
      )}
      <div className="mx-auto grid max-w-[1500px] grid-cols-1 gap-6 px-6 py-6 md:px-10 xl:grid-cols-2">
        <div className="flex flex-col gap-6">
          <UpdateCenter ensurePin={ensurePin} forgetPin={forgetPin} flash={flash} />
        </div>
        <div className="flex flex-col gap-6">
          <Services ensurePin={ensurePin} forgetPin={forgetPin} flash={flash} />
          <Logs />
        </div>
      </div>
    </div>
  );
}

type Props = { ensurePin: () => Promise<string | null>; forgetPin: () => void; flash: (t: string, e?: boolean) => void };

// ---------------------------------------------------------------- updates
function UpdateCenter({ ensurePin, forgetPin, flash }: Props) {
  const [file, setFile] = useState<File | null>(null);
  const [check, setCheck] = useState<Check | null>(null);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [drag, setDrag] = useState(false);
  const [history, setHistory] = useState<Update[]>([]);
  const [hints, setHints] = useState<Hint[]>([]);
  const input = useRef<HTMLInputElement | null>(null);

  const loadHistory = useCallback(() => {
    getJson<{ updates: Update[] }>("/api/system/update/history").then((r) => setHistory(r.updates)).catch(() => undefined);
  }, []);
  useEffect(() => { loadHistory(); }, [loadHistory]);

  async function pick(f: File | null) {
    setFile(f);
    setCheck(null);
    setCheckError(null);
    setHints([]);
    if (!f) return;
    setBusy(true);
    try {
      const r = await fetch(`${apiBase()}/api/system/update/check`, { method: "POST", body: f });
      const data = await r.json();
      if (!r.ok) throw new Error(data.detail || `HTTP ${r.status}`);
      setCheck(data);
    } catch (e) {
      setCheckError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  async function install() {
    if (!file) return;
    const pin = await ensurePin();
    if (!pin) return;
    setBusy(true);
    try {
      const r = await fetch(`${apiBase()}/api/system/update/install?name=${encodeURIComponent(file.name)}`,
        { method: "POST", body: file, headers: { "X-G1-PIN": pin } });
      const data = await r.json();
      if (!r.ok) {
        if (r.status === 403) forgetPin();
        throw new Error(data.detail || `HTTP ${r.status}`);
      }
      flash(`Installed ${file.name}: ${data.replaced.length} replaced, ${data.added.length} new. Backup kept – Undo is possible.`);
      setHints(data.restart);
      setFile(null);
      setCheck(null);
      loadHistory();
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    } finally {
      setBusy(false);
    }
  }

  async function undo(u: Update) {
    if (!confirm(`Undo the update “${u.file}” from ${u.t.replace("T", " ")}?`)) return;
    const pin = await ensurePin();
    if (!pin) return;
    try {
      const r = await postJson<{ restart: Hint[] }>(`/api/system/update/undo/${u.id}`, { pin });
      flash(`Undone: ${u.file}`);
      setHints(r.restart);
      loadHistory();
    } catch (e) {
      const t = e instanceof Error ? e.message : String(e);
      if (/PIN/i.test(t)) forgetPin();
      flash(t, true);
    }
  }

  async function restartBackend() {
    const pin = await ensurePin();
    if (!pin) return;
    try {
      await postJson("/api/system/restart-backend", { pin });
      flash("Backend restarts – the page reloads in 8 s.");
      setTimeout(() => window.location.reload(), 8000);
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }

  const changed = check?.files.filter((f) => f.state !== "same").length ?? 0;

  return (
    <>
      <section className={card}>
        <h2 className={h2}>Install an update</h2>
        <p className="mt-1 text-[12px] text-[#657078]">Drop the .tar.gz file from the chat here. Studio checks it, backs up every file it replaces and installs it into the right folder.</p>
        <div
          onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => { e.preventDefault(); setDrag(false); void pick(e.dataTransfer.files?.[0] ?? null); }}
          onClick={() => input.current?.click()}
          className={`mt-3 flex cursor-pointer flex-col items-center justify-center rounded-lg border-2 border-dashed px-4 py-8 text-center ${drag ? "border-[#009b77] bg-[#f2fbf8]" : "border-[#c6ccd1] bg-[#f7f8f7]"}`}>
          <div className="text-[28px]">⬇</div>
          <div className="text-[14px] font-bold text-[#292f33]">{file ? file.name : "Drop update file here or click to choose"}</div>
          <div className="text-[12px] text-[#8a949c]">.tar.gz from the chat (robot code or Studio)</div>
          <input ref={input} type="file" accept=".gz,.tgz,application/gzip" className="hidden"
            onChange={(e) => void pick(e.target.files?.[0] ?? null)} />
        </div>
        {busy && <div className="mt-3 text-[12px] text-[#657078]">Working…</div>}
        {checkError && <div className="mt-3 rounded bg-[#fdf0f0] px-3 py-2 text-[12px] font-semibold text-[#a33]">Refused: {checkError}</div>}
        {check && (
          <div className="mt-4">
            <div className="text-[12px] font-semibold text-[#36414b]">{check.files.length} files · {changed} new or changed</div>
            <div className="mt-2 max-h-[260px] overflow-y-auto rounded border border-[#eef0f1]">
              {check.files.map((f) => (
                <div key={f.path} className="flex items-center gap-2 border-b border-[#f2f3f3] px-3 py-1.5 text-[12px] last:border-0">
                  <span className={`w-16 shrink-0 rounded px-1.5 text-center text-[10px] font-bold uppercase ${STATE_STYLE[f.state]}`}>{f.state}</span>
                  <span className="w-12 shrink-0 text-[10px] font-bold uppercase text-[#8a949c]">{f.target}</span>
                  <span className="truncate font-mono text-[#292f33]" title={f.path}>{f.path}</span>
                </div>
              ))}
            </div>
            {check.restart.length > 0 && (
              <div className="mt-3 text-[12px] text-[#566373]">Afterwards: {check.restart.map((h) => h.text).join(" · ")}</div>
            )}
            <div className="mt-3 flex gap-2">
              <button onClick={() => void install()} disabled={busy || changed === 0}
                className="flex-1 rounded bg-[#009b77] py-2.5 text-[14px] font-bold text-white disabled:opacity-40">
                {changed === 0 ? "Already installed" : "Install update"}
              </button>
              <button onClick={() => void pick(null)} className="rounded border border-[#c6ccd1] px-4 text-[12px] font-bold text-[#36414b]">Cancel</button>
            </div>
          </div>
        )}
        {hints.length > 0 && (
          <div className="mt-4 rounded-lg border border-[#f2e2c4] bg-[#fffaf0] p-3">
            <div className="text-[12px] font-bold text-[#9a5b00]">To use the update now:</div>
            {hints.map((h) => (
              <div key={h.key} className="mt-1.5 flex items-center gap-2 text-[12px] text-[#6b4a12]">
                <span className="flex-1">{h.text}</span>
                {h.key === "backend" && <button onClick={() => void restartBackend()} className="rounded bg-[#009b77] px-3 py-1 text-[11px] font-bold text-white">Restart backend</button>}
                {h.key === "web" && <button onClick={() => window.location.reload()} className="rounded bg-[#009b77] px-3 py-1 text-[11px] font-bold text-white">Reload</button>}
                {["nav2", "guide", "pick", "services"].includes(h.key) && <span className="text-[11px] font-semibold">→ buttons on the right</span>}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className={card}>
        <h2 className={h2}>Installed updates</h2>
        <div className="mt-3 flex flex-col gap-1.5">
          {history.length === 0 && <div className="text-[12px] text-[#8a949c]">No updates installed through Studio yet.</div>}
          {history.map((u) => (
            <div key={u.id} className={`flex items-center gap-2 rounded px-3 py-2 text-[12px] ${u.undone ? "bg-[#f7f8f7] text-[#8a949c]" : "bg-[#f4f5f4] text-[#36414b]"}`}>
              <span className="flex-1 truncate"><b>{u.file}</b> · {u.t.slice(5, 16).replace("T", " ")} · {u.replaced.length} replaced, {u.added.length} new</span>
              {u.undone ? <span className="text-[11px] font-bold uppercase">undone</span> :
                <button onClick={() => void undo(u)} className="rounded border border-[#c6ccd1] bg-white px-2.5 py-1 text-[11px] font-bold text-[#36414b]">Undo</button>}
            </div>
          ))}
        </div>
      </section>
    </>
  );
}

// ---------------------------------------------------------------- start / stop
function Services({ ensurePin, forgetPin, flash }: Props) {
  const [actions, setActions] = useState<Action[]>([]);
  const [st, setSt] = useState<ActionStatus | null>(null);
  const [homeOk, setHomeOk] = useState(false);
  const out = useRef<HTMLPreElement | null>(null);

  useEffect(() => {
    getJson<{ actions: Action[] } & ActionStatus>("/api/mission/actions").then((r) => { setActions(r.actions); setSt(r); }).catch(() => undefined);
    const t = setInterval(() => {
      getJson<ActionStatus>("/api/mission/actions/status", 3000).then(setSt).catch(() => undefined);
    }, 1500);
    return () => clearInterval(t);
  }, []);
  useEffect(() => { out.current?.scrollTo(0, out.current.scrollHeight); }, [st?.output.length]);

  async function run(a: Action) {
    if (a.confirm_home && !homeOk) {
      flash("Tick “G1 stands on the HOME tape” first.", true);
      return;
    }
    const pin = await ensurePin();
    if (!pin) return;
    try {
      await postJson(`/api/mission/actions/${a.id}`, { pin, home_confirmed: a.confirm_home && homeOk });
      setHomeOk(false);
    } catch (e) {
      const t = e instanceof Error ? e.message : String(e);
      if (/PIN/i.test(t)) forgetPin();
      flash(t, true);
    }
  }

  const byId = Object.fromEntries(actions.map((a) => [a.id, a]));
  const grouped = new Set(GROUPS.flatMap(([, ids]) => ids));
  const rest = actions.filter((a) => !grouped.has(a.id));

  return (
    <section className={card}>
      <h2 className={h2}>Start / stop</h2>
      <label className="mt-3 flex items-start gap-2 rounded border border-[#f2e2c4] bg-[#fffaf0] p-2.5 text-[12px] text-[#6b4a12]">
        <input type="checkbox" className="mt-0.5" checked={homeOk} onChange={(e) => setHomeOk(e.target.checked)} />
        <span>G1 stands on the <b>HOME tape</b> in walking mode (needed for walking mode).</span>
      </label>
      {[...GROUPS, ["Other", rest.map((a) => a.id)] as [string, string[]]].map(([title, ids]) => {
        const list = ids.map((id) => byId[id]).filter(Boolean) as Action[];
        if (!list.length) return null;
        return (
          <div key={title} className="mt-4">
            <div className="text-[11px] font-bold uppercase tracking-[0.08em] text-[#657078]">{title}</div>
            <div className="mt-1.5 grid grid-cols-2 gap-2 md:grid-cols-3">
              {list.map((a) => (
                <button key={a.id} disabled={!!st?.running} onClick={() => void run(a)} title={a.description}
                  className="rounded border border-[#c6ccd1] px-3 py-2 text-left hover:border-[#009b77] disabled:opacity-40">
                  <div className="text-[13px] font-bold text-[#292f33]">{a.label}</div>
                  <div className="line-clamp-2 text-[11px] text-[#657078]">{a.description}</div>
                </button>
              ))}
            </div>
          </div>
        );
      })}
      <div className="mt-4 flex items-center gap-2 text-[12px]">
        <span className="font-bold text-[#36414b]">{st?.running ? `Running: ${byId[st.running]?.label ?? st.running}…` : st?.last?.label ? `Last: ${st.last.label} – ${st.last.ok ? "done" : "FAILED"} ${st.last.finished ?? ""}` : "Output"}</span>
      </div>
      <pre ref={out} className="mt-1 h-[260px] overflow-y-auto whitespace-pre-wrap rounded bg-[#292f33] p-3 text-[11px] leading-relaxed text-[#d9e1e5]">
        {(st?.output ?? []).join("\n").replace(/\x1b\[[0-9;]*m/g, "") || "—"}
      </pre>
    </section>
  );
}

// ---------------------------------------------------------------- logs
function Logs() {
  const [list, setList] = useState<{ name: string; label: string }[]>([]);
  const [sel, setSel] = useState("guide");
  const [text, setText] = useState("");
  const [follow, setFollow] = useState(true);
  const box = useRef<HTMLPreElement | null>(null);

  useEffect(() => { getJson<{ logs: { name: string; label: string }[] }>("/api/system/logs").then((r) => setList(r.logs)).catch(() => undefined); }, []);
  const load = useCallback(() => {
    getJson<{ text: string }>(`/api/system/logs/${sel}?lines=200`, 8000).then((r) => setText(r.text)).catch((e) => setText(String(e)));
  }, [sel]);
  useEffect(() => {
    load();
    if (!follow) return;
    const t = setInterval(load, 3000);
    return () => clearInterval(t);
  }, [load, follow]);
  useEffect(() => { if (follow) box.current?.scrollTo(0, box.current.scrollHeight); }, [text, follow]);

  return (
    <section className={card}>
      <div className="flex flex-wrap items-center gap-2">
        <h2 className={`${h2} mr-auto`}>Logs</h2>
        <select value={sel} onChange={(e) => setSel(e.target.value)} className="rounded border border-[#c6ccd1] px-2 py-1 text-[12px]">
          {list.map((l) => <option key={l.name} value={l.name}>{l.label}</option>)}
        </select>
        <label className="flex items-center gap-1 text-[12px] text-[#566373]"><input type="checkbox" checked={follow} onChange={(e) => setFollow(e.target.checked)} /> live</label>
        <button onClick={() => navigator.clipboard?.writeText(text)} className="rounded border border-[#c6ccd1] px-2.5 py-1 text-[11px] font-bold text-[#36414b]">Copy</button>
      </div>
      <pre ref={box} className="mt-3 h-[360px] overflow-y-auto whitespace-pre-wrap rounded bg-[#292f33] p-3 text-[11px] leading-relaxed text-[#d9e1e5]">{text || "—"}</pre>
      <p className="mt-1 text-[11px] text-[#8a949c]">“Copy” and paste it into the chat when something fails.</p>
    </section>
  );
}
