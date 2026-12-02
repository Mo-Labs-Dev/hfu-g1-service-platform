"use client";

// Start page header: brand, module launcher (top right), login / user menu.

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { BRAND, BRAND_SUB, visibleModules } from "@/lib/modules";
import { User, authStatus, logout } from "@/lib/auth";

type HeaderProps = {
  title?: string;
  description?: string;
};

export function useLoginState() {
  const [user, setUser] = useState<User | null>(null);
  const [checked, setChecked] = useState(false);
  useEffect(() => {
    authStatus().then((st) => {
      setUser(st.user);
      setChecked(true);
    });
  }, []);
  return { user, checked, setUser };
}

export default function Header({ title, description }: HeaderProps) {
  const router = useRouter();
  const { user, checked, setUser } = useLoginState();
  const [open, setOpen] = useState(false);
  const [userOpen, setUserOpen] = useState(false);
  const ref = useRef<HTMLDivElement | null>(null);
  const userRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const h = (e: MouseEvent) => {
      if (ref.current && !ref.current.contains(e.target as Node)) setOpen(false);
      if (userRef.current && !userRef.current.contains(e.target as Node)) setUserOpen(false);
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);

  const mods = visibleModules(user?.role);

  return (
    <>
      <header className="relative z-50 h-[78px] w-full border-b border-[#c3c6c4] bg-[#d7d8d6]">
        <div className="mx-auto flex h-full w-full max-w-[1700px] items-center px-8">
          <Link href="/" className="flex shrink-0 items-center">
            <img src="/hfu-logo.svg" alt="Hochschule Furtwangen University" className="h-[56px] w-auto" />
          </Link>
          <div className="mx-6 h-[50px] w-px bg-[#b5b9b7]" />
          <div className="flex flex-col justify-center">
            <Link href="/" className="text-[25px] font-bold leading-none tracking-[-0.04em] text-[#292f33]">
              {BRAND}
            </Link>
            <p className="mt-2 text-[10px] font-medium text-[#657078]">{BRAND_SUB}</p>
          </div>

          {/* module launcher - top right */}
          <div ref={ref} className="relative ml-auto mr-6 flex h-full items-center">
            <button
              type="button"
              onClick={() => setOpen((o) => !o)}
              aria-haspopup="menu"
              aria-expanded={open}
              className="flex items-center gap-2 rounded-md border border-[#b5b9b7] bg-white/60 px-3 py-2 text-[14px] font-bold text-[#292f33] hover:border-[#009b77]"
            >
              <span className="text-[16px] leading-none">☰</span>
              Modules
              <span className={`text-[11px] transition-transform ${open ? "rotate-90" : ""}`}>▶</span>
            </button>
            {open && (
              <div role="menu" className="absolute right-0 top-[70px] w-[400px] rounded-lg border border-[#d8dde1] bg-white p-2 shadow-xl">
                {mods.map((m) => (
                  <Link
                    key={m.id}
                    role="menuitem"
                    href={m.pages[0].href}
                    className="flex items-start gap-3 rounded-md px-3 py-2.5 hover:bg-[#f2f7f5]"
                  >
                    <span className="text-[20px] leading-6">{m.icon}</span>
                    <span className="min-w-0">
                      <span className="block text-[14px] font-bold text-[#292f33]">{m.name}</span>
                      <span className="block text-[11px] leading-4 text-[#657078]">{m.pages.map((p) => p.label).join(" · ")}</span>
                    </span>
                  </Link>
                ))}
              </div>
            )}
          </div>

          {/* user */}
          <div ref={userRef} className="relative flex h-full items-center border-l border-[#b9bdbb] pl-7">
            {checked && !user ? (
              <Link href="/login" className="bg-[#009b77] px-5 py-2.5 text-[11px] font-bold uppercase tracking-[0.14em] text-white hover:bg-[#007e62]">
                Log in
              </Link>
            ) : (
              <button type="button" onClick={() => setUserOpen((o) => !o)} className="group flex items-center gap-4">
                <div className="flex h-11 w-11 items-center justify-center rounded-full bg-[#009b77] text-[12px] font-bold text-white transition-transform duration-200 group-hover:scale-105">
                  {user ? (user.name.split(/\s+/).map((p) => p[0]).join("").slice(0, 2).toUpperCase() || "?") : "…"}
                </div>
                <span className="text-[10px] text-[#4e575c]">▼</span>
              </button>
            )}
            {userOpen && user && (
              <div className="absolute right-0 top-[70px] w-[240px] rounded-lg border border-[#d8dde1] bg-white p-2 shadow-xl">
                <div className="px-3 py-2">
                  <div className="text-[14px] font-bold text-[#292f33]">{user.name}</div>
                  <div className="text-[12px] text-[#657078]">{user.email} · {user.role}</div>
                </div>
                <button
                  onClick={async () => {
                    await logout();
                    setUser(null);
                    setUserOpen(false);
                    router.refresh();
                  }}
                  className="block w-full rounded-md px-3 py-2 text-left text-[13px] font-semibold text-[#b42020] hover:bg-[#fdecec]"
                >
                  Log out
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      {(title || description) && (
        <div className="border-b border-slate-800 bg-slate-950 px-8 py-7">
          <div className="mx-auto max-w-[1600px]">
            {title && <h1 className="text-3xl font-bold text-white">{title}</h1>}
            {description && <p className="mt-2 text-sm text-slate-400">{description}</p>}
          </div>
        </div>
      )}
    </>
  );
}
