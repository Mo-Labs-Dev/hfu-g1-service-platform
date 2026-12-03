"use client";

// Translates every Robo Studio page into German when the admin chose "Deutsch"
// (Administration -> Settings). Works on the visible texts, so all pages are covered without
// changing each page: text nodes and placeholder / title / aria-label are looked up in the
// dictionary (lib/i18n-de.ts). Inputs, code and anything inside [data-no-translate] stay as they are.
// Switching back to English restores the original texts.

import { useEffect } from "react";
import { DE } from "@/lib/i18n-de";
import { StudioLang, getLang, onLangChange, syncLangFromServer } from "@/lib/i18n";

const SKIP = new Set(["SCRIPT", "STYLE", "TEXTAREA", "INPUT", "CODE", "PRE", "NOSCRIPT", "SELECT"]);
const ATTRS = ["placeholder", "title", "aria-label"];

type Seen = { orig: string; shown: string };
const textSeen = new WeakMap<Text, Seen>();
const attrSeen = new WeakMap<Element, Record<string, Seen>>();

function lookup(s: string): string | null {
  const key = s.trim();
  if (!key || !/[A-Za-z]/.test(key)) return null;
  const hit = DE[key];
  if (hit !== undefined) return s.replace(key, hit);
  // "Battery:" / "Loading..." / "Save ✓" -> try without the trailing sign
  const m = key.match(/^(.*?)([\s:.…!?✓→]+)$/);
  if (m && DE[m[1]] !== undefined) return s.replace(m[1], DE[m[1]]);
  // "🔇 Mute" / "▶ Test sentence" / "+ New" -> try without the leading sign
  const lead = key.match(/^([^A-Za-z(“"]+)(.+)$/);
  if (lead && DE[lead[2]] !== undefined) return s.replace(lead[2], DE[lead[2]]);
  return null;
}

function skipped(el: Element | null): boolean {
  for (let e = el; e; e = e.parentElement) {
    if (SKIP.has(e.tagName) || e.hasAttribute("data-no-translate") || (e as HTMLElement).isContentEditable) return true;
  }
  return false;
}

function doText(node: Text, lang: StudioLang) {
  let seen = textSeen.get(node);
  if (!seen || node.data !== seen.shown) {
    seen = { orig: node.data, shown: node.data };       // new node, or React changed the text
    textSeen.set(node, seen);
  }
  const want = lang === "de" ? lookup(seen.orig) ?? seen.orig : seen.orig;
  if (node.data !== want) {
    seen.shown = want;
    node.data = want;
  }
}

function doAttrs(el: Element, lang: StudioLang) {
  let rec = attrSeen.get(el);
  for (const a of ATTRS) {
    const cur = el.getAttribute(a);
    if (cur === null) continue;
    rec = rec ?? {};
    let seen = rec[a];
    if (!seen || cur !== seen.shown) seen = rec[a] = { orig: cur, shown: cur };
    const want = lang === "de" ? lookup(seen.orig) ?? seen.orig : seen.orig;
    if (cur !== want) {
      seen.shown = want;
      el.setAttribute(a, want);
    }
  }
  if (rec) attrSeen.set(el, rec);
}

function walk(root: Node, lang: StudioLang) {
  if (root.nodeType === Node.TEXT_NODE) {
    if (!skipped(root.parentElement)) doText(root as Text, lang);
    return;
  }
  if (root.nodeType !== Node.ELEMENT_NODE) return;
  const el = root as Element;
  if (skipped(el)) return;
  doAttrs(el, lang);
  const tw = document.createTreeWalker(el, NodeFilter.SHOW_TEXT | NodeFilter.SHOW_ELEMENT, {
    acceptNode: (n) =>
      n.nodeType === Node.ELEMENT_NODE && (SKIP.has((n as Element).tagName) || (n as Element).hasAttribute("data-no-translate"))
        ? NodeFilter.FILTER_REJECT
        : NodeFilter.FILTER_ACCEPT,
  });
  for (let n = tw.nextNode(); n; n = tw.nextNode()) {
    if (n.nodeType === Node.TEXT_NODE) doText(n as Text, lang);
    else doAttrs(n as Element, lang);
  }
}

export default function LanguageRuntime() {
  useEffect(() => {
    let lang: StudioLang = getLang();
    const apply = () => {
      document.documentElement.lang = lang;
      walk(document.body, lang);
    };
    const obs = new MutationObserver((muts) => {
      for (const m of muts) {
        if (m.type === "characterData") walk(m.target, lang);
        else if (m.type === "attributes" && m.target.nodeType === Node.ELEMENT_NODE) {
          if (!skipped(m.target as Element)) doAttrs(m.target as Element, lang);
        } else m.addedNodes.forEach((n) => walk(n, lang));
      }
    });
    apply();
    obs.observe(document.body, { subtree: true, childList: true, characterData: true, attributes: true, attributeFilter: ATTRS });
    const off = onLangChange((l) => {
      lang = l;
      apply();
    });
    void syncLangFromServer();
    const t = setInterval(() => void syncLangFromServer(), 60_000);   // admin changed it elsewhere
    return () => {
      obs.disconnect();
      off();
      clearInterval(t);
    };
  }, []);
  return null;
}
