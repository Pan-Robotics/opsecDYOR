"use client";
import { ACCOUNTS_URL } from "./account";

// X (Twitter) ad conversion tracking, loaded only after the visitor accepts it.
//
// The choice lives in one cookie on .cryptoopsec.com, so a single answer covers every
// CryptoOpsec site. Global Privacy Control or Do Not Track counts as a refusal and the
// question is never asked. Until the visitor says yes, nothing is loaded from X.
//
// Conversions are not fired from the pages where they happen (wallet sign-in and checkout
// live on the accounts service, which never loads third-party script). Instead the accounts
// service lists this account's recent sign-up, waitlist join and payments, this page fires
// the matching pixel event for each and marks it reported, so each is sent once.

export const X_PIXEL_ID = process.env.NEXT_PUBLIC_X_PIXEL_ID ?? "q2b8j";
// Event ids from X Ads Manager (Events manager) for pixel q2b8j.
const X_EVENTS = {
  signup: process.env.NEXT_PUBLIC_X_EVENT_SIGNUP ?? "tw-q2b8j-rohhf",   // "Sign up"
  lead: process.env.NEXT_PUBLIC_X_EVENT_LEAD ?? "tw-q2b8j-q2b8l",       // "Lead Generation Tracker": waitlist join
  purchase: process.env.NEXT_PUBLIC_X_EVENT_PURCHASE ?? "tw-q2b8j-q2b8k", // "Purchase Tracker"
} as const;

export type Consent = "granted" | "denied";
const COOKIE = "co_ads_consent";
const MAX_AGE = 60 * 60 * 24 * 180;   // ask again after six months
const CHANGE = "co-consent-change";

export function privacySignal(): boolean {
  if (typeof navigator === "undefined") return false;
  const n = navigator as Navigator & { globalPrivacyControl?: boolean; msDoNotTrack?: string };
  return n.globalPrivacyControl === true || n.doNotTrack === "1" || n.msDoNotTrack === "1";
}

function cookieDomain(): string {
  const h = window.location.hostname;
  return h === "cryptoopsec.com" || h.endsWith(".cryptoopsec.com") ? "; domain=.cryptoopsec.com" : "";
}

/** The stored choice, or null when the visitor has not answered. GPC/DNT always reads as denied. */
export function readConsent(): Consent | null {
  if (typeof document === "undefined") return null;
  if (privacySignal()) return "denied";
  const m = document.cookie.match(/(?:^|;\s*)co_ads_consent=(granted|denied)/);
  return m ? (m[1] as Consent) : null;
}

export function writeConsent(v: Consent) {
  const secure = window.location.protocol === "https:" ? "; secure" : "";
  document.cookie = `${COOKIE}=${v}; max-age=${MAX_AGE}; path=/; samesite=lax${cookieDomain()}${secure}`;
  if (v === "denied") clearXCookies();
  window.dispatchEvent(new CustomEvent(CHANGE, { detail: v }));
}

/** Reopen the question (the footer's "Privacy choices"). */
export function reopenConsent() {
  window.dispatchEvent(new CustomEvent(CHANGE, { detail: "ask" }));
}

export function onConsentChange(fn: (v: Consent | "ask") => void): () => void {
  const h = (e: Event) => fn((e as CustomEvent).detail);
  window.addEventListener(CHANGE, h);
  return () => window.removeEventListener(CHANGE, h);
}

// First-party cookies the X script sets on this site. Its own cookies on X's domains are
// X's to clear; withdrawing consent stops anything new being sent.
function clearXCookies() {
  for (const part of document.cookie.split(";")) {
    const name = part.split("=")[0]?.trim();
    if (!name || !/^(_twclid|_twpid|twclid|personalization_id|muc_ads)$/.test(name)) continue;
    for (const d of ["", cookieDomain()]) document.cookie = `${name}=; max-age=0; path=/${d}`;
  }
}

type Twq = ((...args: unknown[]) => void) & { exe?: (...a: unknown[]) => void; queue?: unknown[]; version?: string };
declare global { interface Window { twq?: Twq } }

let loaded = false;
export const pixelLoaded = () => loaded;
/** X's base code, as given by Ads Manager, run only after consent. */
export function loadXPixel() {
  if (loaded || typeof window === "undefined" || readConsent() !== "granted") return;
  loaded = true;
  if (!window.twq) {
    const s: Twq = function (...args: unknown[]) { s.exe ? s.exe(...args) : s.queue!.push(args); } as Twq;
    s.version = "1.1"; s.queue = [];
    window.twq = s;
    const el = document.createElement("script");
    el.async = true;
    el.src = "https://static.ads-twitter.com/uwt.js";
    document.head.appendChild(el);
  }
  window.twq("config", X_PIXEL_ID);
}

export type Conversion = { id: string; kind: keyof typeof X_EVENTS; conversion_id: string; value?: number; currency?: string };

/** Pass this account's unreported conversions to X, then mark them reported. */
export async function reportConversions(): Promise<number> {
  if (!loaded || !window.twq || readConsent() !== "granted") return 0;
  let list: Conversion[] = [];
  try {
    const r = await fetch(`${ACCOUNTS_URL}/me/conversions`, { credentials: "include" });
    if (!r.ok) return 0;
    list = ((await r.json()) as { conversions?: Conversion[] }).conversions ?? [];
  } catch { return 0; }
  const sent: string[] = [];
  for (const c of list) {
    const event = X_EVENTS[c.kind];
    if (!event) continue;
    const params: Record<string, unknown> = { conversion_id: c.conversion_id };
    if (c.kind === "purchase" && c.value != null && c.currency) { params.value = c.value; params.currency = c.currency; }
    window.twq("event", event, params);
    sent.push(c.id);
  }
  if (sent.length) {
    try {
      await fetch(`${ACCOUNTS_URL}/me/conversions/reported`, {
        method: "POST", credentials: "include", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids: sent }),
      });
    } catch { /* X de-duplicates on conversion_id if these are sent again next visit */ }
  }
  return sent.length;
}
