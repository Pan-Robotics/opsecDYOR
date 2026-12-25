"""Features computed from the store's own history rather than from a feed.

`watchlist_growth`: the change in CoinGecko watchlist users against the stored
record from about four weeks earlier. CoinGecko serves only the current count,
but the weekly runs have been keeping it since the store began, so the trend
costs no API calls. A baseline must be 21 to 42 days old (the one nearest 28
days wins): younger is noise, older is a different question. No baseline means
no value, never zero.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

TARGET_DAYS = 28.0
MIN_DAYS = 21
MAX_DAYS = 42


def watchlist_baselines(con: Any, tokens: list[str], now: datetime | None = None) -> dict[str, dict[str, Any]]:
    """{token: {"baseline": watchlist_users, "days": age_in_days}} from the
    stored runs, the row nearest TARGET_DAYS within [MIN_DAYS, MAX_DAYS]."""
    toks = sorted({t for t in tokens if t})
    if not toks:
        return {}
    now = now or datetime.now(timezone.utc)
    marks = ",".join("?" for _ in toks)
    rows = con.execute(
        "SELECT token, CAST(json_extract(record, '$.watchlist_users') AS DOUBLE) AS w, "
        "date_diff('minute', collected_at, CAST(? AS TIMESTAMP)) / 1440.0 AS age "
        f"FROM token_records WHERE token IN ({marks}) AND collected_at BETWEEN ? AND ?",
        [now, *toks, now - timedelta(days=MAX_DAYS), now - timedelta(days=MIN_DAYS)],
    ).fetchall()
    best: dict[str, dict[str, Any]] = {}
    for token, w, age in rows:
        if w is None or w <= 0:
            continue
        cur = best.get(token)
        if cur is None or abs(age - TARGET_DAYS) < abs(cur["days"] - TARGET_DAYS):
            best[token] = {"baseline": w, "days": round(float(age), 1)}
    return best


def apply_watchlist_growth(records: list[dict[str, Any]], baselines: dict[str, dict[str, Any]]) -> int:
    """Set `watchlist_growth` (current ÷ baseline − 1) and its ledger entry on
    each record with a baseline, in place. Returns how many were set."""
    n = 0
    for rec in records:
        base = baselines.get(rec.get("token"))
        cur = rec.get("watchlist_users")
        if not base or cur is None:
            continue
        rec["watchlist_growth"] = cur / base["baseline"] - 1.0
        rec.setdefault("_inputs", {})["watchlist_trend"] = {
            "current": cur, "baseline": base["baseline"], "days": base["days"],
        }
        n += 1
    return n


def add_watchlist_growth(con: Any, records: list[dict[str, Any]], now: datetime | None = None) -> int:
    """Look up baselines for `records` and apply them. Never raises: a trend is
    a nice-to-have and must not block a persist or an analysis."""
    try:
        return apply_watchlist_growth(records, watchlist_baselines(con, [r.get("token") for r in records], now))
    except Exception:
        return 0
