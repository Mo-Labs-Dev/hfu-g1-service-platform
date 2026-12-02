"use client";

// Robo Studio header: brand, module switcher (▾), the pages of the current module, user menu.

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { useAuth } from "@/components/auth/AuthGate";
import { BRAND, MODULES, isActivePage, moduleFor, visibleModules } from "@/lib/modules";
import { changePassword } from "@/lib/auth";

function initials(name?: string): string {
  if (!name) return "?";
  const parts = name.trim().split(/\s+/);
  return ((parts[0]?.[0] ?? "") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase() || "?";
}

function useOutside(ref: React.RefObject<HTMLElement | null>, close: () => void) {
  useEffect(() => {
    const h = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) close();
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, [ref, close]);
}

export default function StudioHeader() {
  const pathname = usePathname() || "/studio";
  const { user, logout } = useAuth();
  const current = moduleFor(pathname);
  const [modOpen, setModOpen] = useState(false);
  const [userOpen, setUserOpen] = useState(false);
  const [pwOpen, setPwOpen] = useState(false);
  const modRef = useRef<HTMLDivElement | null>(null);
  const userRef = useRef<HTMLDivElement | null>(null);
  useOutside(modRef, () => setModOpen(false));
  useOutside(userRef, () => setUserOpen(false));

  useEffect(() => {
    setModOpen(false);
    setUserOpen(false);
  }, [pathname]);

  const mods = user ? visibleModules(user.role) : MODULES.filter((m) => !m.adminOnly);

  return (
    <header className="sticky top-0 z-50 h-[88px] w-full border-b border-[#c3c7c5] bg-[#d7d8d6]">
      <div className="mx-auto flex h-full w-full max-w-[1750px] items-stretch px-8">
        {/* brand */}
        <div className="flex shrink-0 items-center">
          <Link href="/" className="flex shrink-0 items-center">
            <img src="/hfu-logo.svg" alt="Hochschule Furtwangen University" className="h-[58px] w-auto" />
          </Link>
          <div className="mx-6 h-[52px] w-px bg-[#b6bab8]" />
          <div className="flex flex-col justify-center">
            <Link href="/" className="text-[25px] font-bold leading-none tracking-[-0.04em] text-[#292f33]">
              {BRAND}
            </Link>
            <p className="mt-2 text-[10px] font-medium text-[#657078]">Robot Engineering Platform</p>
          </div>
        </div>

        {/* pages of the current module */}
        <nav aria-label={`${current.name} pages`} className="ml-auto flex h-full min-w-0 items-stretch overflow-x-auto overflow-y-hidden">
          {current.pages.map((item) => {
            const active = isActivePage(pathname, item.href);
            return (
              <Link
                key={item.href}
                href={item.href}
                aria-current={active ? "page" : undefined}
                className={`group relative flex h-full shrink-0 items-center whitespace-nowrap px-[18px] text-[15px] font-bold tracking-[-0.02em] transition-colors duration-200 ${
                  active ? "text-[#00866a]" : "text-[#292f33] hover:text-[#009b77]"
                }`}
              >
                {item.label}
                <span
                  className={`absolute bottom-0 left-[18px] right-[18px] h-[3px] bg-[#009b77] transition-opacity duration-200 ${
                    active ? "opacity-100" : "opacity-0 group-hover:opacity-50"
                  }`}
                />
              </Link>
            );
          })}
        </nav>

        {/* module switcher */}
        <div ref={modRef} className="relative ml-4 flex shrink-0 items-center">
          <button
            type="button"
            onClick={() => setModOpen((o) => !o)}
            className="flex items-center gap-2 rounded-md border border-[#b6bab8] bg-white/60 px-4 py-2 text-[15px] font-bold text-[#292f33] hover:border-[#009b77]"
            aria-haspopup="menu"
            aria-expanded={modOpen}
          >
            <span>{current.icon}</span>
            {current.name}
            <span className="text-[10px] text-[#50595e]">{modOpen ? "▲" : "▼"}</span>
          </button>
          {modOpen && (
            <div role="menu" className="absolute right-0 top-[72px] w-[380px] rounded-lg border border-[#d8dde1] bg-white p-2 shadow-xl">
              {mods.map((m) => (
                <Link
                  key={m.id}
                  href={m.pages[0].href}
                  role="menuitem"
                  className={`flex items-start gap-3 rounded-md px-3 py-2.5 hover:bg-[#f2f7f5] ${m.id === current.id ? "bg-[#eaf7f2]" : ""}`}
                >
                  <span className="text-[20px] leading-6">{m.icon}</span>
                  <span>
                    <span className="block text-[14px] font-bold text-[#292f33]">{m.name}</span>
                    <span className="block text-[11px] leading-4 text-[#657078]">{m.description}</span>
                  </span>
                </Link>
              ))}
              <Link href="/" className="mt-1 block rounded-md px-3 py-2 text-[12px] font-semibold text-[#00866a] hover:bg-[#f2f7f5]">
                ← All modules (start page)
              </Link>
            </div>
          )}
        </div>

        {/* user */}
        <div ref={userRef} className="relative ml-4 flex shrink-0 items-center border-l border-[#bcc0be] pl-6">
          <button type="button" onClick={() => setUserOpen((o) => !o)} className="group flex items-center gap-3">
            <div className="flex h-11 w-11 items-center justify-center rounded-full bg-[#009b77] text-[12px] font-bold text-white transition-transform duration-200 group-hover:scale-105">
              {initials(user?.name)}
            </div>
            <span className="text-[10px] text-[#50595e]">▼</span>
          </button>
          {userOpen && (
            <div className="absolute right-0 top-[72px] w-[260px] rounded-lg border border-[#d8dde1] bg-white p-2 shadow-xl">
              {user ? (
                <>
                  <div className="px-3 py-2">
                    <div className="text-[14px] font-bold text-[#292f33]">{user.name}</div>
                    <div className="text-[12px] text-[#657078]">{user.email}</div>
                    <div className="mt-1 inline-block rounded bg-[#eaf7f2] px-2 py-0.5 text-[10px] font-bold uppercase text-[#00866a]">{user.role}</div>
                  </div>
                  {user.role === "admin" && (
                    <Link href="/studio/users" className="block rounded-md px-3 py-2 text-[13px] font-semibold text-[#36414b] hover:bg-[#f2f7f5]">
                      Users
                    </Link>
                  )}
                  <button onClick={() => { setPwOpen(true); setUserOpen(false); }}
                    className="block w-full rounded-md px-3 py-2 text-left text-[13px] font-semibold text-[#36414b] hover:bg-[#f2f7f5]">
                    Change password
                  </button>
                  <button onClick={() => void logout()}
                    className="block w-full rounded-md px-3 py-2 text-left text-[13px] font-semibold text-[#b42020] hover:bg-[#fdecec]">
                    Log out
                  </button>
                </>
              ) : (
                <div className="px-3 py-2 text-[12px] text-[#657078]">Login not active on the backend yet.</div>
              )}
            </div>
          )}
        </div>
      </div>
      {pwOpen && <PasswordDialog onClose={() => setPwOpen(false)} />}
    </header>
  );
}

function PasswordDialog({ onClose }: { onClose: () => void }) {
  const [old, setOld] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [msg, setMsg] = useState<{ text: string; error?: boolean } | null>(null);
  const [busy, setBusy] = useState(false);
  const field = "w-full rounded border border-[#c6ccd1] px-3 py-2 text-[13px] outline-none focus:border-[#009b77]";

  async function save() {
    if (next !== again) return setMsg({ text: "The new passwords are not the same", error: true });
    setBusy(true);
    try {
      await changePassword(old, next);
      setMsg({ text: "Password changed." });
      setTimeout(onClose, 1200);
    } catch (e) {
      setMsg({ text: e instanceof Error ? e.message : String(e), error: true });
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="fixed inset-0 z-[60] flex items-center justify-center bg-black/40" onClick={onClose}>
      <div className="w-[360px] space-y-3 rounded-lg bg-white p-5 shadow-xl" onClick={(e) => e.stopPropagation()}>
        <h2 className="text-[16px] font-bold text-[#292f33]">Change password</h2>
        <input type="password" className={field} placeholder="Current password" value={old} onChange={(e) => setOld(e.target.value)} />
        <input type="password" className={field} placeholder="New password (min. 8)" value={next} onChange={(e) => setNext(e.target.value)} />
        <input type="password" className={field} placeholder="New password again" value={again} onChange={(e) => setAgain(e.target.value)} />
        {msg && <p className={`text-[12px] font-semibold ${msg.error ? "text-[#b42020]" : "text-[#00866a]"}`}>{msg.text}</p>}
        <div className="flex justify-end gap-2">
          <button onClick={onClose} className="rounded px-4 py-2 text-[13px] font-semibold text-[#566373] hover:bg-[#f0f2f3]">Cancel</button>
          <button onClick={() => void save()} disabled={busy || !old || next.length < 8}
            className="rounded bg-[#009b77] px-4 py-2 text-[13px] font-bold text-white disabled:opacity-40">Save</button>
        </div>
      </div>
    </div>
  );
}
