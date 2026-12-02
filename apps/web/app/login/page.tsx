"use client";

import { Suspense, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import AuthCard, { authField } from "@/components/auth/AuthCard";
import { authStatus, login } from "@/lib/auth";
import { BRAND } from "@/lib/modules";

function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const next = params.get("next") || "/";
  const safeNext = next.startsWith("/") && !next.startsWith("//") ? next : "/";
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState(params.get("expired") ? "Your session has ended - please log in again." : "");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    authStatus().then((st) => {
      if (st.setup_needed) router.replace("/setup");
      else if (st.user) router.replace(safeNext);
    });
  }, [router, safeNext]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      await login(email, password);
      router.replace(safeNext);
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
      setPassword("");
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard title={`Log in to ${BRAND}`} subtitle="Use the account your lab admin created for you.">
      <form onSubmit={submit} className="space-y-3">
        <input className={authField} type="email" autoComplete="username" placeholder="Email" value={email}
          onChange={(e) => setEmail(e.target.value)} autoFocus />
        <input className={authField} type="password" autoComplete="current-password" placeholder="Password" value={password}
          onChange={(e) => setPassword(e.target.value)} />
        {error && <p className="text-[13px] font-semibold text-[#b42020]">{error}</p>}
        <button type="submit" disabled={busy || !email || !password}
          className="w-full bg-[#009b77] py-3 text-[12px] font-bold uppercase tracking-[0.16em] text-white transition hover:bg-[#007e62] disabled:opacity-40">
          {busy ? "…" : "Log in →"}
        </button>
        <p className="pt-2 text-[12px] text-[#8a949c]">No account? Ask an admin of the robotics lab.</p>
      </form>
    </AuthCard>
  );
}

export default function LoginPage() {
  return (
    <Suspense fallback={null}>
      <LoginForm />
    </Suspense>
  );
}
