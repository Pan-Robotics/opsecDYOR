"use client";
import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Bell, ShieldAlert } from "lucide-react";
import { api, type TokenListing, type WatchRow } from "@/lib/api";
import { alertsUrl, fetchWatchlist, loginUrl, setWatched, useAccount, type Watchlist } from "@/lib/account";
import { Spinner, TierBadge, fmt, fmtUsd } from "@/components/ui";

export default function WatchlistPage() {
  const { user, loading } = useAccount();
  const [list, setList] = useState<Watchlist | null>(null);
  const [rows, setRows] = useState<WatchRow[] | null>(null);
  const [prevRun, setPrevRun] = useState<string | null>(null);
  const [board, setBoard] = useState<TokenListing[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [q, setQ] = useState("");
  const [busy, setBusy] = useState(false);

  async function load() {
    const w = await fetchWatchlist();
    if (!w) { setError("Could not load your watchlist; try again in a moment."); return; }
    setList(w);
    const ids = w.tokens.map((t) => t.token);
    if (!ids.length) { setRows([]); return; }
    try { const b = await api.watchlistBoard(ids); setRows(b.tokens); setPrevRun(b.previous_run); }
    catch (e: any) { setError(e.message); }
  }

  useEffect(() => { if (user) void load(); }, [user]);
  useEffect(() => { api.tokens().then((t) => setBoard(t.tokens)).catch(() => {}); }, []);

  const lookup = useMemo(() => {
    const m = new Map<string, string>();
    for (const t of board) { m.set(t.id, t.id); m.set(t.symbol.toLowerCase(), t.id); m.set(t.name.toLowerCase(), t.id); m.set(`${t.name} (${t.symbol})`.toLowerCase(), t.id); }
    return m;
  }, [board]);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    const raw = q.trim().toLowerCase();
    if (!raw) return;
    const id = lookup.get(raw) ?? raw;
    setBusy(true); setError(null);
    const r = await setWatched(id, true);
    setBusy(false);
    if ("error" in r) { setError(r.error === "not a token id" ? `No token matches "${q}". Use its CoinGecko id, or pick one from the list.` : r.error); return; }
    setQ(""); void load();
  }

  async function remove(id: string) {
    const r = await setWatched(id, false);
    if ("error" in r) { setError(r.error); return; }
    setRows((rs) => rs?.filter((x) => x.id !== id) ?? null);
    setList((l) => (l ? { ...l, tokens: r.tokens } : l));
  }

  if (loading) return <Spinner />;
  if (!user) {
    return (
      <div className="max-w-xl space-y-3">
        <h1 className="text-2xl font-semibold text-white sm:text-3xl">Watchlist</h1>
        <p className="text-muted">Keep the tokens you follow in one place: score, tier, the move since last week, gate flags and the unlocks coming up. On Pro, DYOR also sends you an alert on Telegram or a webhook when any of them changes.</p>
        <a href={loginUrl(typeof window === "undefined" ? "/watchlist" : window.location.href)} className="btn inline-flex">Sign in with your wallet</a>
      </div>
    );
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold text-white sm:text-3xl">Watchlist</h1>
          <p className="mt-1 text-muted">
            {list ? `${list.tokens.length} of ${list.limit} tokens.` : ""} Scores are from the weekly board{prevRun ? `; the change is against the run of ${prevRun}` : ""}.
          </p>
        </div>
        {list && (
          <a href={list.alerts ? alertsUrl : "/pricing"} className="inline-flex items-center gap-1.5 text-sm text-brand hover:text-brand2">
            <Bell className="h-4 w-4" aria-hidden /> {list.alerts ? "Alert channels" : "Alerts come with Pro"}
          </a>
        )}
      </div>

      <form onSubmit={add} className="flex flex-wrap gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} list="board-tokens" placeholder="Add a token: name, symbol or CoinGecko id"
          className="input max-w-sm flex-1" aria-label="Token to watch" />
        <datalist id="board-tokens">{board.map((t) => <option key={t.id} value={`${t.name} (${t.symbol})`} />)}</datalist>
        <button className="btn" disabled={busy}>{busy ? "Adding..." : "Watch"}</button>
      </form>
      {error && <p className="text-sm text-rose-300">{error}</p>}

      {!rows && !error && <Spinner />}
      {rows && rows.length === 0 && (
        <p className="text-muted">Nothing watched yet. Add a token above, or choose Watch on any token&apos;s page.</p>
      )}
      {rows && rows.length > 0 && (
        <div className="scroll-x"><table className="w-full text-sm">
          <thead className="text-left text-xs text-muted">
            <tr className="border-b border-edge">
              <th className="p-2">Token</th><th className="p-2">Score</th><th className="p-2">Change</th><th className="p-2">Tier</th>
              <th className="p-2">Next 30 days of unlocks</th><th className="p-2"><span className="sr-only">Remove</span></th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r) => (
              <tr key={r.id} className="border-b border-edge/60 align-top">
                <td className="p-2">
                  {r.on_board ? (
                    <Link href={`/token/${encodeURIComponent(r.id)}`} className="text-white hover:text-brand">
                      {r.name}{r.symbol ? <span className="text-muted"> {r.symbol}</span> : null}
                    </Link>
                  ) : (
                    <span className="text-white">{r.id} <Link href={`/analyze?q=${encodeURIComponent(r.id)}`} className="text-xs text-brand hover:text-brand2">not on the weekly board; analyze live</Link></span>
                  )}
                  {r.flags && r.flags.length > 0 && (
                    <div className="mt-1 flex items-center gap-1 text-xs text-rose-300"><ShieldAlert className="h-3.5 w-3.5" aria-hidden />{r.flags.join(", ")}</div>
                  )}
                </td>
                <td className="p-2 tabular text-white">{r.on_board ? fmt(r.final_score) : ""}</td>
                <td className={`p-2 tabular ${r.change == null ? "text-muted" : r.change > 0 ? "text-emerald-300" : r.change < 0 ? "text-rose-300" : "text-muted"}`}>
                  {r.change == null ? (r.on_board ? "new" : "") : `${r.change > 0 ? "+" : ""}${r.change.toFixed(1)}`}
                </td>
                <td className="p-2">
                  {r.tier && <TierBadge tier={r.tier} compact />}
                  {r.prev_tier && r.tier && r.prev_tier !== r.tier.charAt(0) && <div className="mt-1 text-xs text-muted">was {r.prev_tier}</div>}
                </td>
                <td className="p-2 tabular text-muted">
                  {r.unlock_30d_share == null ? (r.on_board ? "none scheduled" : "") : `${(r.unlock_30d_share * 100).toFixed(2)}% of supply${r.unlock_30d_usd ? `, ${fmtUsd(r.unlock_30d_usd)}` : ""}`}
                </td>
                <td className="p-2 text-right"><button onClick={() => remove(r.id)} className="text-xs text-muted hover:text-rose-300">Remove</button></td>
              </tr>
            ))}
          </tbody>
        </table></div>
      )}
      <p className="text-xs text-muted">The same list is on your account page and in the API and MCP server (<code>/api/me/watchlist</code>, <code>get_watchlist</code>). Research aid, not financial advice.</p>
    </div>
  );
}
