"use client";

// First start of Robo Studio: create the admin account. Needs the robot PIN, so only lab people can do it.

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import AuthCard, { authField } from "@/components/auth/AuthCard";
import { authStatus, setupAdmin } from "@/lib/auth";

export default function SetupPage() {
  const router = useRouter();
  const [pin, setPin] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    authStatus().then((st) => {
      if (st.available && !st.setup_needed) router.replace(st.user ? "/" : "/login");
    });
  }, [router]);

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (password !== again) return setError("The passwords are not the same");
    setBusy(true);
    setError("");
    try {
      await setupAdmin(pin, email, name, password);
      router.replace("/studio/users");
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <AuthCard title="Create the admin account" subtitle="First start of Robo Studio. The robot PIN proves you belong to the lab. Afterwards you add the other people under Administration → Users.">
      <form onSubmit={submit} className="space-y-3">
        <input className={authField} type="password" inputMode="numeric" placeholder="Robot PIN" value={pin}
          onChange={(e) => setPin(e.target.value.replace(/\D/g, "").slice(0, 8))} autoFocus />
        <input className={authField} placeholder="Your name" value={name} onChange={(e) => setName(e.target.value)} maxLength={60} />
        <input className={authField} type="email" autoComplete="username" placeholder="Email" value={email} onChange={(e) => setEmail(e.target.value)} />
        <input className={authField} type="password" autoComplete="new-password" placeholder="Password (min. 8 characters)" value={password}
          onChange={(e) => setPassword(e.target.value)} />
        <input className={authField} type="password" autoComplete="new-password" placeholder="Password again" value={again}
          onChange={(e) => setAgain(e.target.value)} />
        {error && <p className="text-[13px] font-semibold text-[#b42020]">{error}</p>}
        <button type="submit" disabled={busy || pin.length < 4 || !email || password.length < 8}
          className="w-full bg-[#009b77] py-3 text-[12px] font-bold uppercase tracking-[0.16em] text-white transition hover:bg-[#007e62] disabled:opacity-40">
          {busy ? "…" : "Create admin →"}
        </button>
      </form>
    </AuthCard>
  );
}
