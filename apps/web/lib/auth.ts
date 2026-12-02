// Robo Studio login (client side): token in localStorage, added to every request to the Studio backend.
// One fetch wrapper covers all pages, including older pages that call fetch() directly.

import { apiBase } from "@/lib/g1api";
import type { Role } from "@/lib/modules";

export type User = { id: string; email: string; name: string; role: Role; active: boolean; last_login?: string | null };

const TOKEN_KEY = "robo_token";
const USER_KEY = "robo_user";
export const AUTH_EXPIRED = "robo-auth-expired";

function store(): Storage | null {
  try {
    return typeof window !== "undefined" ? window.localStorage : null;
  } catch {
    return null;
  }
}

export function getToken(): string | null {
  return store()?.getItem(TOKEN_KEY) ?? null;
}

export function getStoredUser(): User | null {
  try {
    const raw = store()?.getItem(USER_KEY);
    return raw ? (JSON.parse(raw) as User) : null;
  } catch {
    return null;
  }
}

export function saveLogin(token: string, user: User): void {
  store()?.setItem(TOKEN_KEY, token);
  store()?.setItem(USER_KEY, JSON.stringify(user));
}

export function clearLogin(): void {
  store()?.removeItem(TOKEN_KEY);
  store()?.removeItem(USER_KEY);
}

let installed = false;

/** Adds "Authorization: Bearer <token>" to calls to the Studio backend; a 401 logs out. */
export function installFetchAuth(): void {
  if (installed || typeof window === "undefined") return;
  installed = true;
  const original = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = typeof input === "string" ? input : input instanceof URL ? input.toString() : input.url;
    const base = apiBase();
    const toBackend = url.startsWith(base) || url.startsWith("http://localhost:8000") || url.startsWith("/api/");
    const token = getToken();
    if (toBackend && token) {
      if (input instanceof Request) {
        if (!input.headers.has("Authorization")) {
          const headers = new Headers(input.headers);
          headers.set("Authorization", `Bearer ${token}`);
          input = new Request(input, { headers });
        }
      } else {
        const headers = new Headers(init?.headers);
        if (!headers.has("Authorization")) headers.set("Authorization", `Bearer ${token}`);
        init = { ...init, headers };
      }
    }
    const res = await original(input, init);
    if (toBackend && res.status === 401 && token && !url.includes("/api/auth/login")) {
      clearLogin();
      window.dispatchEvent(new Event(AUTH_EXPIRED));
    }
    return res;
  };
}

export async function authStatus(): Promise<{ available: boolean; setup_needed: boolean; user: User | null }> {
  installFetchAuth();
  try {
    const r = await fetch(`${apiBase()}/api/auth/status`, { cache: "no-store" });
    if (r.status === 404) return { available: false, setup_needed: false, user: null };   // old backend
    if (!r.ok) return { available: true, setup_needed: false, user: null };
    const d = await r.json();
    if (d.user) store()?.setItem(USER_KEY, JSON.stringify(d.user));
    return { available: true, setup_needed: !!d.setup_needed, user: d.user ?? null };
  } catch {
    return { available: false, setup_needed: false, user: null };
  }
}

async function post<T>(path: string, body: unknown): Promise<T> {
  installFetchAuth();
  const r = await fetch(`${apiBase()}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof d?.detail === "string" ? d.detail : `HTTP ${r.status}`);
  return d as T;
}

export async function login(email: string, password: string): Promise<User> {
  const d = await post<{ token: string; user: User }>("/api/auth/login", { email, password });
  saveLogin(d.token, d.user);
  return d.user;
}

export async function setupAdmin(pin: string, email: string, name: string, password: string): Promise<User> {
  const d = await post<{ token: string; user: User }>("/api/auth/setup", { pin, email, name, password });
  saveLogin(d.token, d.user);
  return d.user;
}

export async function logout(): Promise<void> {
  try {
    await post("/api/auth/logout", {});
  } catch {
    /* ignore */
  }
  clearLogin();
}

export async function changePassword(old: string, next: string): Promise<void> {
  await post("/api/auth/password", { old, new: next });
}
