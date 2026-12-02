"use client";

// Frame for the login / setup pages (HFU colours, same as the start page).

import Link from "next/link";
import { BRAND, BRAND_SUB } from "@/lib/modules";

export const authField =
  "w-full rounded border border-[#c6ccd1] bg-white px-3 py-2.5 text-[14px] text-[#292f33] outline-none focus:border-[#009b77]";

export default function AuthCard({ title, subtitle, children }: { title: string; subtitle?: string; children: React.ReactNode }) {
  return (
    <div className="flex min-h-screen flex-col bg-[#f7f8f7]">
      <header className="h-[78px] border-b border-[#c3c6c4] bg-[#d7d8d6]">
        <div className="mx-auto flex h-full max-w-[1700px] items-center px-8">
          <Link href="/" className="flex items-center">
            <img src="/hfu-logo.svg" alt="Hochschule Furtwangen University" className="h-[56px] w-auto" />
          </Link>
          <div className="mx-6 h-[50px] w-px bg-[#b5b9b7]" />
          <div>
            <div className="text-[25px] font-bold leading-none tracking-[-0.04em] text-[#292f33]">{BRAND}</div>
            <p className="mt-2 text-[10px] font-medium text-[#657078]">{BRAND_SUB}</p>
          </div>
        </div>
      </header>
      <main className="flex flex-1 items-center justify-center px-6 py-12">
        <div className="w-full max-w-[420px] rounded-lg border border-[#d8dde1] bg-white p-8 shadow-[0_20px_60px_rgba(45,51,55,0.06)]">
          <div className="h-[3px] w-10 bg-[#009b77]" />
          <h1 className="mt-4 text-[24px] font-bold tracking-[-0.03em] text-[#292f33]">{title}</h1>
          {subtitle && <p className="mt-2 text-[13px] leading-5 text-[#657078]">{subtitle}</p>}
          <div className="mt-6">{children}</div>
        </div>
      </main>
    </div>
  );
}
