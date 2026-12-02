"use client";

// Robo Studio: every /studio page needs a login. First start -> /setup (create the admin with the robot PIN).
// If the backend has no login yet (old backend, e.g. right after an update before "Restart backend"),
// the pages stay usable and a yellow bar says so - so the System page can still restart the backend.

import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { usePathname, useRouter } from "next/navigation";
import { AUTH_EXPIRED, User, authStatus, getStoredUser, installFetchAuth, logout as doLogout } from "@/lib/auth";
import { moduleFor } from "@/lib/modules";

type Ctx = { user: User | null; available: boolean; logout: () => Promise<void> };
const AuthContext = createContext<Ctx>({ user: null, available: false, logout: async () => undefined });

export function useAuth(): Ctx {
  return useContext(AuthContext);
}

export default function AuthGate({ header, children }: { header: React.ReactNode; children: React.ReactNode }) {
  const router = useRouter();
  const pathname = usePathname() || "/studio";
  const [state, setState] = useState<"checking" | "ok" | "no-auth">("checking");
  const [user, setUser] = useState<User | null>(null);

  const check = useCallback(async () => {
    installFetchAuth();
    const st = await authStatus();
    if (!st.available) {
      setUser(getStoredUser());
      setState("no-auth");
      return;
    }
    if (st.setup_needed) {
      router.replace("/setup");
      return;
    }
    if (!st.user) {
      router.replace(`/login?next=${encodeURIComponent(pathname)}`);
      return;
    }
    setUser(st.user);
    setState("ok");
  }, [router, pathname]);

  useEffect(() => {
    void check();
  }, [check]);

  useEffect(() => {
    const onExpired = () => router.replace(`/login?next=${encodeURIComponent(pathname)}&expired=1`);
    window.addEventListener(AUTH_EXPIRED, onExpired);
    return () => window.removeEventListener(AUTH_EXPIRED, onExpired);
  }, [router, pathname]);

  const logout = useCallback(async () => {
    await doLogout();
    router.replace("/login");
  }, [router]);

  if (state === "checking") {
    return <div className="flex min-h-screen items-center justify-center text-[13px] text-[#657078]">Checking login…</div>;
  }

  const mod = moduleFor(pathname);
  const blocked = state === "ok" && mod.adminOnly && user?.role !== "admin";

  return (
    <AuthContext.Provider value={{ user, available: state === "ok", logout }}>
      {state === "no-auth" && (
        <div className="bg-[#fff4de] px-6 py-1.5 text-center text-[12px] font-semibold text-[#9a6200]">
          Login is not active on the backend yet – Administration → System → “⟳ Restart backend”.
        </div>
      )}
      {header}
      {blocked ? (
        <div className="mx-auto max-w-[700px] px-6 py-24 text-center">
          <div className="text-[40px]">🔒</div>
          <h1 className="mt-3 text-[22px] font-bold text-[#292f33]">Admins only</h1>
          <p className="mt-2 text-[14px] text-[#657078]">
            {mod.name} is for admins. You are logged in as {user?.name} ({user?.role}).
          </p>
        </div>
      ) : (
        <main>{children}</main>
      )}
    </AuthContext.Provider>
  );
}
