"use client";
import { useEffect, useState } from "react";
import { Eye } from "lucide-react";
import { alertsUrl, fetchWatchlist, loginUrl, setWatched, useAccount, type Watchlist } from "@/lib/account";

/** Add a token to the account's watchlist. Alerts for it (Telegram, webhook) are set up on the account page. */
export default function WatchButton({ id, className = "" }: { id: string; className?: string }) {
  const { user, loading } = useAccount();
  const [list, setList] = useState<Watchlist | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);

  useEffect(() => {
    if (!user) return;
    let alive = true;
    fetchWatchlist().then((w) => { if (alive) setList(w); });
    return () => { alive = false; };
  }, [user]);

  if (loading) return null;
  const base = `inline-flex items-center gap-1.5 rounded-lg border border-edge px-2.5 py-1 text-xs hover:border-brand/60 ${className}`;
  if (!user) {
    return (
      <a href={loginUrl(typeof window === "undefined" ? "https://dyor.cryptoopsec.com" : window.location.href)} className={`${base} text-muted hover:text-white`}>
        <Eye className="h-3.5 w-3.5 text-brand" aria-hidden /> Watch
      </a>
    );
  }
  const watching = Boolean(list?.tokens.some((t) => t.token === id));

  async function toggle() {
    setBusy(true); setMsg(null);
    const r = await setWatched(id, !watching);
    setBusy(false);
    if ("error" in r) { setMsg(r.error); return; }
    setList((l) => (l ? { ...l, tokens: r.tokens } : l));
    if (!watching) setMsg(list?.alerts ? "Watching. Choose where alerts go on your account page." : "Watching. Alerts for watched tokens come with Pro.");
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <button type="button" onClick={toggle} disabled={busy || !list} aria-pressed={watching}
        className={`${base} ${watching ? "border-brand/50 text-white" : "text-muted hover:text-white"}`}>
        <Eye className="h-3.5 w-3.5 text-brand" aria-hidden />
        {watching ? "Watching" : "Watch"}
      </button>
      {msg && (
        <span className="text-xs text-muted">
          {msg}{" "}
          {msg.startsWith("Watching") && <><a href="/watchlist" className="text-brand hover:text-brand2">Your watchlist</a>{" · "}<a href={list?.alerts ? alertsUrl : "/pricing"} className="text-brand hover:text-brand2">{list?.alerts ? "Alert channels" : "See plans"}</a></>}
        </span>
      )}
    </span>
  );
}
