"""Deeper data for one token: the unlock calendar ahead, and how its score and
key figures moved across the stored runs. A paid-plan panel (free callers get
`locked` and no data; see dyor.access.full_access).

  * unlocks   the next 12 months of vesting unlocks from the token's DefiLlama
              schedule, by month and by allocation (team, investors ...)
  * history   score and tier at each stored run (re-scored with today's logic,
              like dyor.history)
  * series    the figures behind the developer, social and valuation domains
              at each run (dev activity, CoinGecko watchlists, sentiment ...)
"""

from __future__ import annotations

import functools
import json
import math
import threading
from datetime import datetime, timezone
from typing import Any

from dyor.ingestion.llama_unlocks import NOT_VESTING, _unlocked_at

SERIES_FIELDS = ("dev_activity", "watchlist_users", "social_sentiment", "address_growth",
                 "mc_tvl", "price_to_fees", "unlock_overhang", "top10_concentration")
_MONTH = 30.4375 * 86400


def unlock_calendar(schedule: dict[str, Any] | None, *, now: float | None = None, months: int = 12) -> dict[str, Any] | None:
    """Monthly vesting unlocks for the next `months`, and the year's total by allocation."""
    if not schedule:
        return None
    sm = schedule.get("supplyMetrics") or {}
    try:
        max_supply = float(sm.get("maxSupply") or sm.get("adjustedSupply") or 0) or None
    except (TypeError, ValueError):
        max_supply = None
    now = now if now is not None else datetime.now(timezone.utc).timestamp()
    cats = schedule.get("categories") or {}
    excluded = {label for cat, labels in cats.items() if cat in NOT_VESTING for label in (labels or [])}
    bounds = [now + i * _MONTH for i in range(months + 1)]
    monthly = [0.0] * months
    by_section: dict[str, float] = {}
    for sec in (schedule.get("documentedData") or {}).get("data") or []:
        label = sec.get("label") or "Other"
        if label in excluded:
            continue
        series = sorted((p for p in sec.get("data") or [] if isinstance(p, dict)), key=lambda p: p.get("timestamp") or 0)
        if not series:
            continue
        marks = [_unlocked_at(series, b) for b in bounds]
        for i in range(months):
            monthly[i] += max(0.0, marks[i + 1] - marks[i])
        year = max(0.0, marks[-1] - marks[0])
        if year > 0:
            by_section[label] = by_section.get(label, 0.0) + year
    share = (lambda x: round(x / max_supply, 6)) if max_supply else (lambda x: None)
    return {
        "max_supply": max_supply,
        "months": [{"start": datetime.fromtimestamp(bounds[i], timezone.utc).date().isoformat(),
                    "tokens": round(monthly[i], 2), "share": share(monthly[i])} for i in range(months)],
        "by_section": [{"label": k, "tokens": round(v, 2), "share": share(v)}
                       for k, v in sorted(by_section.items(), key=lambda kv: -kv[1])],
        "total_12m": round(sum(monthly), 2), "total_12m_share": share(sum(monthly)),
    }


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else round(f, 6)


# Scores per run: an old run never changes, so its scores are computed once per process.
_RUN_LOCK = threading.Lock()


@functools.lru_cache(maxsize=256)
def _run_scores(run_id: str, version: str) -> dict[str, tuple[float | None, str]]:
    from dyor.pipeline import score_universe
    from dyor.store import db

    con = db.connect(read_only=True)
    try:
        records = db.records_for_run(con, run_id)
    finally:
        con.close()
    out = {}
    for r in score_universe(records) if records else []:
        fs = None if r.final_score is None or math.isnan(r.final_score) else round(r.final_score * 100, 1)
        out[r.token] = (fs, r.tier)
    return out


def token_history(token: str) -> dict[str, Any]:
    """Score, tier and key figures for `token` at every stored run, oldest first."""
    from dyor.store import db

    con = db.connect(read_only=True)
    try:
        runs = con.execute(
            "SELECT run_id, min(collected_at), max(collected_at) FROM token_records GROUP BY run_id ORDER BY 2").fetchall()
        rows = con.execute(
            "SELECT run_id, collected_at, record FROM token_records WHERE token = ? ORDER BY collected_at", [token]).fetchall()
    finally:
        con.close()
    version = {rid: str(last) for rid, _, last in runs}
    history, series = [], []
    for run_id, at, raw in rows:
        rec = json.loads(raw)
        with _RUN_LOCK:
            scores = _run_scores(run_id, version.get(run_id, ""))
        score, tier = scores.get(token, (None, "?"))
        day = at.date().isoformat() if hasattr(at, "date") else str(at)[:10]
        history.append({"date": day, "score": score, "tier": (tier or "?")[:1]})
        m = rec.get("_market") or {}
        point = {"date": day, "price": _num(m.get("price")), "market_cap": _num(m.get("market_cap"))}
        point.update({f: _num(rec.get(f)) for f in SERIES_FIELDS})
        series.append(point)
    present = [f for f in SERIES_FIELDS if any(p.get(f) is not None for p in series)]
    return {"history": history, "series": series, "series_fields": present}


def deep_data(token: str) -> dict[str, Any]:
    from dyor.config import load_config
    from dyor.ingestion.llama_unlocks import LlamaUnlocksClient

    calendar = None
    try:
        with LlamaUnlocksClient(load_config()) as lu:
            key = lu.find(token)
            calendar = unlock_calendar(lu.schedule(key)) if key else None
    except Exception:
        calendar = None
    return {"token": token, "locked": False, "unlocks": calendar, **token_history(token)}
