"""On-demand single-token analysis.

Resolve a user query (name / symbol / contract address) to a token, auto-resolve
its data-source ids, collect it live, and score it **against a peer baseline**
(the last persisted run, or the sample set) — because a token scored in
isolation has no percentiles to rank against.
"""

from __future__ import annotations

import os
import threading
from dataclasses import dataclass, field
from typing import Any

from dyor.collect import Collector, Target
from dyor.config import load_config
from dyor.resolve import ResolvedToken, resolve_query
from dyor.sample_data import SAMPLE_UNIVERSE
from dyor.scoring.composite import ScoreResult
from dyor.pipeline import score_universe


class AnalysisBusy(RuntimeError):
    """Too many live analyses in flight; the caller should retry (HTTP 503)."""


# Every live analysis is ~10 upstream calls on shared per-IP rate limits and a
# monthly Santiment quota, and each one parks a uvicorn worker thread for
# 30–90 s. Bound the concurrency so a burst degrades to "try again" instead of
# exhausting the quota (which silently drops features and moves scores) or
# stalling the whole API.
_LIVE_SLOTS = threading.BoundedSemaphore(max(1, int(os.environ.get("DYOR_MAX_LIVE_ANALYSES", "4"))))
_LIVE_WAIT_S = float(os.environ.get("DYOR_LIVE_WAIT_SECONDS", "20"))


@dataclass
class AnalyzeResult:
    query: str
    resolved: ResolvedToken | None
    record: dict | None = None
    result: ScoreResult | None = None
    peer_count: int = 0
    errors: list[dict] = field(default_factory=list)
    all_results: list[ScoreResult] = field(default_factory=list)  # target + peers, ranked
    rank: int | None = None                                       # target's 1-based rank
    on_board: bool = False                                        # has a stored row → /token/<id> exists

    @property
    def ok(self) -> bool:
        return self.result is not None


_DL_INDEX: dict[str, Any] = {"at": 0.0, "value": None}
_DL_INDEX_TTL_S = 900.0
_DL_INDEX_LOCK = threading.Lock()


def _defillama_index(cfg: dict, use_cache: bool) -> dict[str, dict[str, dict[str, Any]]]:
    """The DefiLlama index, kept 15 minutes in memory (folding and indexing ~10k
    protocols on every search and analysis is wasted work; the list moves daily)."""
    import time

    if not use_cache:
        return _build_defillama_index(cfg, use_cache)
    with _DL_INDEX_LOCK:
        if _DL_INDEX["value"] is not None and time.monotonic() - _DL_INDEX["at"] < _DL_INDEX_TTL_S:
            return _DL_INDEX["value"]
    value = _build_defillama_index(cfg, use_cache)
    if value["by_gecko"]:                       # never pin an empty index from an outage
        with _DL_INDEX_LOCK:
            _DL_INDEX.update(at=time.monotonic(), value=value)
    return value


def _build_defillama_index(cfg: dict, use_cache: bool) -> dict[str, dict[str, dict[str, Any]]]:
    """{"by_gecko", "by_address"} over DefiLlama's protocols, parent protocols
    folded in so a multi-version protocol resolves to its aggregate (see
    universe.fold_parent_protocols / defillama_index). Chain/CEX/Bridge rows are
    kept by gecko_id — the classifier handles them. Empty when DefiLlama is down."""
    from dyor.ingestion.defillama import DefiLlamaClient
    from dyor.universe import _parents_or_empty, defillama_index, fold_parent_protocols

    try:
        with DefiLlamaClient(cfg, use_cache=use_cache) as dl:
            protocols = fold_parent_protocols(dl.protocols(), _parents_or_empty(dl))
    except Exception:
        return {"by_gecko": {}, "by_address": {}}
    return defillama_index(protocols)


def _chain_index(cfg: dict, use_cache: bool) -> dict[str, dict[str, Any]]:
    from dyor.ingestion.defillama import DefiLlamaClient
    from dyor.universe import chain_index

    try:
        with DefiLlamaClient(cfg, use_cache=use_cache) as dl:
            return chain_index(dl.chains())
    except Exception:
        return {}


def target_from_resolved(
    resolved: ResolvedToken,
    dl_index: dict[str, dict[str, Any]],
    chains: dict[str, dict[str, Any]] | None = None,
) -> Target:
    """Build a fully-enriched Target from a resolved token (same enrichment as
    the universe builder and the reference baskets — see universe.make_target).
    `dl_index` is `defillama_index(...)`; a bare gecko_id → row map still works."""
    from dyor.universe import make_target, match_defillama, norm_address

    platforms = {k: norm_address(v) for k, v in resolved.platforms.items() if v and v.strip()}
    index = dl_index if "by_gecko" in dl_index else {"by_gecko": dl_index, "by_address": {}}
    row, how = match_defillama(resolved.gecko_id, platforms, index, resolved.symbol)
    return make_target(
        resolved.gecko_id,
        dl_info=row,
        platforms=platforms,
        chain=(chains or {}).get(resolved.gecko_id),
        dl_match=how,
    )


def analyze_token(
    query: str,
    config: dict | None = None,
    *,
    peers: list[dict] | None = None,
    peer_mode: str = "stored",   # "stored" | "class" | "sample" | "category"
    penalize_missing_core: bool | None = None,
    apply_gates: bool = True,
    use_cache: bool = True,
    persist: bool = False,
) -> AnalyzeResult:
    """Resolve → collect → score one token against a peer baseline.

    `peer_mode` picks the comparison set:
      * "class"    — the token's own asset class (L1↔L1, DeFi↔DeFi) from the cached
                     reference baskets (`dyor reference`). Fairest; falls back to
                     same-class records in the stored run, then "stored".
      * "stored"   — the last persisted run (mixed classes).
      * "sample"   — the built-in sample universe.
      * "category" — a live top-6 of the token's DefiLlama category (slower).

    `persist=True` writes the freshly collected record back into the latest stored
    run (live self-heal), so the screener reflects the same fresh data on next view.
    """
    cfg = config if config is not None else load_config()

    if not _LIVE_SLOTS.acquire(timeout=_LIVE_WAIT_S):
        raise AnalysisBusy("too many live analyses in flight — try again shortly")
    try:
        return _analyze_locked(query, cfg, peers=peers, peer_mode=peer_mode,
                               penalize_missing_core=penalize_missing_core, apply_gates=apply_gates,
                               use_cache=use_cache, persist=persist)
    finally:
        _LIVE_SLOTS.release()


def _analyze_locked(query, cfg, *, peers, peer_mode, penalize_missing_core, use_cache, persist,
                    apply_gates=True):
    with Collector(cfg, use_cache=use_cache) as collector:
        # Share the Collector's CoinGecko client so resolution + collection pace
        # against ONE rate limiter (avoids self-inflicted 429s on the free tier).
        dl_index = _defillama_index(cfg, use_cache)
        listed = set(dl_index["by_gecko"])
        try:
            resolved = resolve_query(query, cfg, use_cache=use_cache, client=collector.cg,
                                     corroborated=listed.__contains__)
        except Exception as exc:  # surface, don't crash the UI
            return AnalyzeResult(query=query, resolved=None,
                                 errors=[{"token": query, "source": "resolve",
                                          "error": f"{type(exc).__name__}: {exc}"}])
        if resolved is None:
            return AnalyzeResult(query=query, resolved=None)

        target = target_from_resolved(resolved, dl_index, _chain_index(cfg, use_cache))

        peer_targets: list[Target] = []
        if peer_mode == "category" and target.category:
            from dyor.universe import fetch_universe
            peer_targets = [t for t in fetch_universe(cfg, top_n=6, category=target.category,
                                                      use_cache=use_cache)
                            if t.gecko_id != target.gecko_id]

        records = collector.collect([target, *peer_targets])
        errors = list(collector.errors)

    record = next((r for r in records if r.get("token") == target.gecko_id), None)
    if record is None:
        return AnalyzeResult(query=query, resolved=resolved, errors=errors)
    # A feed that failed on THIS collect must not change the token's score: carry
    # the last stored values for that feed (marked `stale`, dated in the report)
    # rather than score without the domains it feeds (see dyor/feeds.py).
    stored = _stored_record(record["token"])
    if stored and any(v == "error" for v in (record.get("_feeds") or {}).values()):
        from dyor.feeds import carry_forward

        carry_forward(record, stored[0], str(stored[1]) if stored[1] else None)
    _add_trend(record)
    if persist:
        _persist_live(record)
    live_peers = [r for r in records if r.get("token") != target.gecko_id]

    # Choose the peer baseline.
    if peers is not None:
        baseline = peers
    elif peer_mode == "category" and live_peers:
        baseline = live_peers
    elif peer_mode == "sample":
        baseline = SAMPLE_UNIVERSE
    elif peer_mode == "class":
        baseline = _class_peers(record.get("_class")) or _stored_peers() or SAMPLE_UNIVERSE
    else:
        baseline = _stored_peers() or SAMPLE_UNIVERSE
    baseline = [p for p in baseline if p.get("token") != record.get("token")]

    ranked = score_universe([record, *baseline], cfg, penalize_missing_core=penalize_missing_core,
                            apply_gates=apply_gates)
    by_token = {r.token: r for r in ranked}
    rank = next((i + 1 for i, r in enumerate(ranked) if r.token == record["token"]), None)
    return AnalyzeResult(
        query=query, resolved=resolved, record=record,
        result=by_token.get(record["token"]), peer_count=len(baseline),
        errors=errors, all_results=ranked, rank=rank, on_board=stored is not None,
    )


def _persist_live(record: dict) -> bool:
    """Refresh a freshly collected record IN PLACE in the latest stored run so
    the screener self-heals to the same data. Only tokens already on the board
    are touched — the API is public, and an unconditional upsert let any visitor
    insert any CoinGecko token into the public screener. Never breaks the
    analysis; returns whether a row was refreshed."""
    import time

    from dyor.store import db

    # The write open fails while another thread holds a read-only connection
    # (DuckDB: one configuration per file per process); those reads last
    # milliseconds, so retry a few times before giving the refresh up.
    for attempt in range(4):
        try:
            con = db.connect()
            try:
                return db.refresh_in_latest_run(con, record)
            finally:
                con.close()
        except Exception:
            time.sleep(0.05 * (3 ** attempt))
    return False


def _add_trend(record: dict) -> None:
    """History features (the watchlist trend) from the store, read-only."""
    try:
        from dyor.history_features import add_watchlist_growth
        from dyor.store import db

        con = db.connect(read_only=True)
        try:
            add_watchlist_growth(con, [record])
        finally:
            con.close()
    except Exception:
        pass


def _stored_record(token: str):
    """(record, collected_at) for a token on the board, or None (read-only, brief)."""
    try:
        from dyor.store import db

        con = db.connect(read_only=True)
        try:
            return db.latest_record_for(con, token)
        finally:
            con.close()
    except Exception:
        return None


def _stored_peers() -> list[dict]:
    """The last persisted run as peers (empty if the store doesn't exist yet)."""
    try:
        from dyor.store import db

        con = db.connect(read_only=True)
        try:
            return db.latest_records(con)
        finally:
            con.close()
    except Exception:
        return []


def _class_peers(asset_class: str | None) -> list[dict]:
    """Same-class peers: the cached reference basket merged with same-class records
    from the stored run. The freshly-stored record WINS on a token collision, so a
    token that's been live-analyzed shows its current data in others' peer tables
    too (consistent with live-wins self-heal). Empty → caller falls back to stored."""
    try:
        from dyor.reference import reference_peers

        merged: dict[str | None, dict] = {p.get("token"): p for p in reference_peers(asset_class)}
        for p in _stored_peers():
            if p.get("_class") == asset_class:
                merged[p.get("token")] = p  # stored (fresher) overrides basket cache
        return list(merged.values())
    except Exception:
        return []
