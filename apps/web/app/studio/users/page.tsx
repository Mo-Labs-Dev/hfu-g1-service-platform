"use client";

// Administration -> Users: the admin creates accounts (email + password + role), changes roles,
// disables people or sets a new password. No mail server needed.

import { useCallback, useEffect, useState } from "react";
import { getJson, postJson, sendJson } from "@/lib/g1api";
import { useAuth } from "@/components/auth/AuthGate";
import { ROLE_TEXT, Role } from "@/lib/modules";
import type { User } from "@/lib/auth";

type U = User & { created?: string };
const field = "w-full rounded border border-[#c6ccd1] px-3 py-2 text-[13px] outline-none focus:border-[#009b77]";

export default function UsersPage() {
  const { user: me } = useAuth();
  const [users, setUsers] = useState<U[]>([]);
  const [msg, setMsg] = useState<{ text: string; error?: boolean } | null>(null);
  const [form, setForm] = useState({ name: "", email: "", password: "", role: "operator" as Role });
  const [busy, setBusy] = useState(false);

  const flash = useCallback((text: string, error = false) => {
    setMsg({ text, error });
    setTimeout(() => setMsg(null), 6000);
  }, []);

  const load = useCallback(async () => {
    try {
      setUsers((await getJson<{ users: U[] }>("/api/auth/users")).users);
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    }
  }, [flash]);

  useEffect(() => {
    void load();
  }, [load]);

  async function run(fn: () => Promise<unknown>, ok: string) {
    setBusy(true);
    try {
      await fn();
      flash(ok);
      await load();
    } catch (e) {
      flash(e instanceof Error ? e.message : String(e), true);
    } finally {
      setBusy(false);
    }
  }

  function makePassword() {
    const chars = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789";
    const a = new Uint32Array(12);
    crypto.getRandomValues(a);
    setForm({ ...form, password: Array.from(a, (n) => chars[n % chars.length]).join("") });
  }

  return (
    <div className="min-h-[calc(100vh-88px)] bg-[#f7f8f7]">
      <section className="border-b border-[#e0e3e1] bg-white">
        <div className="mx-auto flex max-w-[1300px] flex-wrap items-center gap-4 px-6 py-4 md:px-10">
          <div>
            <div className="h-[3px] w-10 bg-[#009b77]" />
            <h1 className="mt-2 text-[24px] font-bold tracking-[-0.03em] text-[#292f33]">Users</h1>
          </div>
          <p className="text-[13px] text-[#657078]">Who may log in to Robo Studio, and what they may do</p>
        </div>
      </section>

      {msg && (
        <div className="mx-auto max-w-[1300px] px-6 pt-4 md:px-10">
          <div className={`rounded border px-4 py-2 text-[13px] font-semibold ${msg.error ? "border-[#f0c4c4] bg-[#fdf0f0] text-[#a33]" : "border-[#bfe3d6] bg-[#eaf7f2] text-[#00866a]"}`}>
            {msg.text}
          </div>
        </div>
      )}

      <div className="mx-auto grid max-w-[1300px] grid-cols-1 gap-6 px-6 py-6 md:px-10 lg:grid-cols-[1fr_360px]">
        <section className="rounded-lg border border-[#d8dde1] bg-white">
          <table className="w-full text-[13px]">
            <thead>
              <tr className="border-b border-[#e0e3e1] text-left text-[11px] uppercase tracking-[0.08em] text-[#657078]">
                <th className="px-4 py-3">Name</th>
                <th className="px-4 py-3">Role</th>
                <th className="px-4 py-3">Last login</th>
                <th className="px-4 py-3" />
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id} className={`border-b border-[#f0f2f1] ${u.active ? "" : "opacity-50"}`}>
                  <td className="px-4 py-3">
                    <div className="font-bold text-[#292f33]">{u.name}{u.id === me?.id ? " (you)" : ""}</div>
                    <div className="text-[12px] text-[#657078]">{u.email}</div>
                  </td>
                  <td className="px-4 py-3">
                    <select value={u.role} disabled={busy || u.id === me?.id}
                      onChange={(e) => void run(() => sendJson("PUT", `/api/auth/users/${u.id}`, { role: e.target.value }), `Role of ${u.name}: ${e.target.value}`)}
                      className="rounded border border-[#c6ccd1] px-2 py-1 text-[13px]">
                      <option value="admin">admin</option>
                      <option value="operator">operator</option>
                      <option value="viewer">viewer</option>
                    </select>
                  </td>
                  <td className="px-4 py-3 text-[12px] text-[#657078]">{u.last_login || "never"}</td>
                  <td className="px-4 py-3 text-right">
                    {u.id !== me?.id && (
                      <div className="flex justify-end gap-1">
                        <button disabled={busy}
                          onClick={() => {
                            const pw = window.prompt(`New password for ${u.name} (min. 8 characters)`);
                            if (pw) void run(() => sendJson("PUT", `/api/auth/users/${u.id}`, { password: pw }), `New password set for ${u.name}`);
                          }}
                          className="rounded px-2 py-1 text-[12px] font-semibold text-[#36414b] hover:bg-[#f0f2f3]">Password</button>
                        <button disabled={busy}
                          onClick={() => void run(() => sendJson("PUT", `/api/auth/users/${u.id}`, { active: !u.active }), u.active ? `${u.name} disabled` : `${u.name} enabled`)}
                          className="rounded px-2 py-1 text-[12px] font-semibold text-[#36414b] hover:bg-[#f0f2f3]">{u.active ? "Disable" : "Enable"}</button>
                        <button disabled={busy}
                          onClick={() => {
                            if (confirm(`Delete the account of ${u.name}?`)) void run(() => postJson(`/api/auth/users/${u.id}/delete`, {}), `${u.name} deleted`);
                          }}
                          className="rounded px-2 py-1 text-[12px] font-semibold text-[#b42020] hover:bg-[#fdecec]">Delete</button>
                      </div>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="h-fit space-y-3 rounded-lg border border-[#d8dde1] bg-white p-5">
          <h2 className="text-[13px] font-bold uppercase tracking-[0.08em] text-[#36414b]">Add a person</h2>
          <input className={field} placeholder="Name" maxLength={60} value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} />
          <input className={field} type="email" placeholder="Email" value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          <div className="flex gap-2">
            <input className={field} placeholder="Start password (min. 8)" value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />
            <button type="button" onClick={makePassword} className="shrink-0 rounded border border-[#c6ccd1] px-3 text-[12px] font-bold text-[#36414b]">Generate</button>
          </div>
          <div className="space-y-1.5">
            {(["operator", "viewer", "admin"] as Role[]).map((r) => (
              <label key={r} className="flex items-start gap-2 text-[12px] text-[#36414b]">
                <input type="radio" name="role" checked={form.role === r} onChange={() => setForm({ ...form, role: r })} className="mt-0.5" />
                {ROLE_TEXT[r]}
              </label>
            ))}
          </div>
          <button disabled={busy || !form.email || form.password.length < 8}
            onClick={() => void run(async () => {
              await postJson("/api/auth/users", form);
              setForm({ name: "", email: "", password: "", role: "operator" });
            }, `Account created for ${form.email} – give them the start password, they can change it in the user menu.`)}
            className="w-full rounded bg-[#009b77] py-2.5 text-[13px] font-bold text-white disabled:opacity-40">
            Create account
          </button>
          <p className="text-[11px] leading-4 text-[#8a949c]">
            Robot actions still ask for the robot PIN – the login decides who may see and use Robo Studio.
          </p>
        </section>
      </div>
    </div>
  );
}
