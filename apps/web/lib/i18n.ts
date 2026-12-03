// Robo Studio language (Administration -> Settings -> Studio language).
// The admin's choice is stored in the backend; every browser follows it. The page texts are
// translated by components/common/LanguageRuntime (dictionary in lib/i18n-de.ts).

import { useEffect, useState } from "react";
import { apiBase } from "@/lib/g1api";

export type StudioLang = "en" | "de";
const KEY = "robo-studio-lang";
const EVENT = "robo-studio-lang";

export function getLang(): StudioLang {
  try {
    return localStorage.getItem(KEY) === "de" ? "de" : "en";
  } catch {
    return "en";
  }
}

export function setLang(lang: StudioLang): void {
  try {
    localStorage.setItem(KEY, lang);
  } catch {
    /* private mode */
  }
  window.dispatchEvent(new CustomEvent(EVENT, { detail: lang }));
}

export function onLangChange(fn: (l: StudioLang) => void): () => void {
  const h = (e: Event) => fn(((e as CustomEvent).detail as StudioLang) || getLang());
  window.addEventListener(EVENT, h);
  return () => window.removeEventListener(EVENT, h);
}

/** Ask the backend which language the admin chose (falls back to the last known one). */
export async function syncLangFromServer(): Promise<StudioLang> {
  try {
    const r = await fetch(`${apiBase()}/api/settings/public`, { cache: "no-store" });
    if (r.ok) {
      const j = await r.json();
      const lang: StudioLang = j.studio_lang === "de" ? "de" : "en";
      if (lang !== getLang()) setLang(lang);
      return lang;
    }
  } catch {
    /* backend offline: keep the last language */
  }
  return getLang();
}

export function useStudioLang(): StudioLang {
  const [lang, set] = useState<StudioLang>("en");
  useEffect(() => {
    set(getLang());
    return onLangChange(set);
  }, []);
  return lang;
}
