"use client";
import { track } from "@/lib/analytics";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useSearchParams } from "next/navigation";
import { api, type Analysis, type Candidate, type SearchResult } from "@/lib/api";
import CoinPicker from "@/components/CoinPicker";
import { Spinner, fmtUsd } from "@/components/ui";
import GatedTokenReport from "@/components/GatedTokenReport";
import Markdown from "@/components/Markdown";
import { useAppStateHydrated, useStickyState } from "@/components/AppState";

export default function AnalyzePage() {
  return (
    <div className="space-y-6">
      {/* server-rendered: the page's heading and purpose are in the HTML a crawler reads */}
      <div>
        <h1 className="text-2xl font-semibold text-white sm:text-3xl">Analyze a token</h1>
        <p className="mt-1 text-muted">
          Search by <b className="text-white">name</b> (Aave), <b className="text-white">symbol</b> (UNI),
          or <b className="text-white">contract address</b>; an address resolves the unified token across all its chains.
          You get a 0 to 100 score against same-class peers, the A to D tier, gate flags, and every raw figure and formula behind it.
        </p>
      </div>
      <Suspense fallback={<div className="card"><Spinner /></div>}>
        <AnalyzeInner />
      </Suspense>
    </div>
  );
}

const PEER_MODES: [string, string][] = [
  ["class", "Same asset class (fairest)"],
  ["stored", "Last saved run"],
  ["sample", "Sample set"],
  ["category", "Its category (slower)"],
];

function AnalyzeInner() {
  const [q, setQ] = useStickyState("analyze:q", "");
  const [peerMode, setPeerMode] = useStickyState("analyze:peerMode", "class");
  const [penalize, setPenalize] = useStickyState("analyze:penalize", true);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useStickyState<string | null>("analyze:error", null);
  const [result, setResult] = useStickyState<Analysis | null>("analyze:result", null);
  const [memo, setMemo] = useStickyState<string | null>("analyze:memo", null);
  const [lastQ, setLastQ] = useStickyState<string | null>("analyze:lastQ", null);
  const [memoLoading, setMemoLoading] = useState(false);
  const [choices, setChoices] = useState<SearchResult | null>(null);
  const [searching, setSearching] = useState(false);
  const hydrated = useAppStateHydrated();

  const runQuery = useCallback(async (query: string) => {
    if (!query.trim()) return;
    track("analyze_run", query.trim());
    setLoading(true);
    setError(null);
    setResult(null);
    setMemo(null);
    try {
      setResult(await api.analyze(query.trim(), peerMode, penalize));
      setLastQ(query.trim());
    } catch (err: any) {
      setError(err.message ?? "Analysis failed");
    } finally {
      setLoading(false);
    }
  }, [peerMode, penalize]);

  // A name or ticker that several coins share opens the picker; one match (or an
  // address, or a failed search) analyzes straight away.
  async function run(e?: React.FormEvent) {
    e?.preventDefault();
    const query = q.trim();
    if (!query) return;
    setChoices(null);
    setSearching(true);
    let found: SearchResult | null = null;
    try { found = await api.search(query); } catch { found = null; }
    setSearching(false);
    if (found?.ambiguous && found.candidates.length > 1) {
      track("analyze_pick_shown", query);
      setChoices(found);
      return;
    }
    runQuery(found?.candidates[0]?.id ?? query);
  }

  function pick(c: Candidate) {
    track("analyze_pick", c.id);
    setChoices(null);
    runQuery(c.id);
  }

  // Auto-run when arriving with ?q=<token> (from the screener or a peer link),
  // re-running whenever the param changes even if the page is already open.
  // Waits for the tab's stored state, and skips the run when the result on
  // screen already answers that query (coming back to the tab, or a reload).
  const params = useSearchParams();
  const urlQ = params.get("q");
  useEffect(() => {
    if (!hydrated) return;
    const wanted = (urlQ ?? "").trim();
    if (!wanted) return;
    setQ(wanted);
    const answered = result && lastQ && lastQ.toLowerCase() === wanted.toLowerCase();
    if (!answered) runQuery(wanted);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [urlQ, hydrated]);

  async function loadMemo() {
    if (!result?.resolved) return;
    track("analyze_memo", result.resolved.gecko_id);
    setMemoLoading(true);
    try {
      const d = await api.memo(result.resolved.gecko_id, peerMode);
      setMemo(d.memo);
    } catch (err: any) {
      setMemo("Could not generate memo: " + err.message);
    } finally {
      setMemoLoading(false);
    }
  }

  return (
    <div className="space-y-6">
      <form onSubmit={run} className="card space-y-3">
        <div className="relative">
          <input
            className="input"
            value={q}
            onChange={(e) => { setQ(e.target.value); setChoices(null); }}
            placeholder="e.g. AAVE, Lido DAO, or 0x514910771AF9Ca656af840dff83E8264EcF986CA"
            aria-expanded={!!choices}
            aria-haspopup="listbox"
          />
          {choices && (
            <CoinPicker query={choices.query} why={choices.why} candidates={choices.candidates}
              onPick={pick} onClose={() => setChoices(null)} />
          )}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-muted">Compare against:</span>
          {PEER_MODES.map(([val, label]) => (
            <button
              type="button"
              key={val}
              onClick={() => setPeerMode(val)}
              className={`pill border ${peerMode === val ? "border-brand bg-brand/15 text-white" : "border-edge text-muted hover:text-white"}`}
            >
              {label}
            </button>
          ))}
          <button type="submit" className="btn w-full sm:ml-auto sm:w-auto" disabled={loading || searching || !q.trim()}>
            {loading ? "Analyzing..." : searching ? "Searching..." : "Analyze"}
          </button>
        </div>
        <label className="flex cursor-pointer items-start gap-2 text-xs text-muted">
          <input type="checkbox" className="mt-0.5 shrink-0" checked={penalize} onChange={(e) => setPenalize(e.target.checked)} />
          <span>Penalize a missing <span className="text-white">core</span> domain{" "}
          <span className="text-muted/70">(a DeFi app with no fees or revenue is floored, not let off)</span></span>
        </label>
      </form>

      {loading && <div className="card"><Spinner label="Resolving + scoring live..." /></div>}
      {error && (
        <div className="card border-rose-500/30 bg-rose-500/10 text-rose-200">
          Could not analyze <b>{q}</b>: {error}
        </div>
      )}
      {result && result.resolved && (
        <>
          {!!result.resolved.alternatives?.length && (
            <div className="card text-sm text-muted">
              Showing <b className="text-white">{result.resolved.name}</b> ({result.resolved.symbol}, <code>{result.resolved.gecko_id}</code>)
              {result.resolved.why ? <>, the {result.resolved.why}</> : null}. Not the one you meant?{" "}
              {result.resolved.alternatives.map((c, i) => (
                <span key={c.id}>
                  {i > 0 ? ", " : ""}
                  <button type="button" onClick={() => pick(c)} className="text-brand hover:text-brand2">
                    {c.name} ({c.symbol}{c.market_cap ? `, ${fmtUsd(c.market_cap)} cap` : ""})
                  </button>
                </span>
              ))}
            </div>
          )}
          <GatedTokenReport a={result} />
          <div className="card">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h3 className="font-semibold text-white">Analyst memo</h3>
              {!memo && (
                <button onClick={loadMemo} disabled={memoLoading} className="btn">
                  {memoLoading ? "Writing..." : "Generate memo"}
                </button>
              )}
            </div>
            {memoLoading && <div className="mt-3"><Spinner label="Composing the write-up..." /></div>}
            {memo && <div className="mt-4"><Markdown text={memo} /></div>}
          </div>
        </>
      )}
    </div>
  );
}
