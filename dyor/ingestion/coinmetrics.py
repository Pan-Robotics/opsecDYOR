"""Coin Metrics Community API: on-chain activity and supply for L1 and monetary coins.

Keyless (community-api.coinmetrics.io). Checked 2026-12-25: daily active
addresses (`AdrActCnt`), transaction count and current supply (`SplyCur`) are
served free for the assets in `CM_ASSETS`; others (SOL, DOT, BNB, XTZ, NEO ...)
answer "not available with supplied credentials" or empty.

It fills two gaps Santiment leaves on native coins:
  * `address_growth` when Santiment has no slug or no data (L1 7/17 and
    monetary 3/12 on the 2026-12-20 run), with the same 90-day early/late
    third reduction, so the figure means the same thing whichever source ran
  * `inflation_rate`: supply growth over the last 365 days (no other free
    source has a supply history; the feature left the specs in 2026-09 for
    that reason)

One request per asset per run (400 days of daily rows), paced at 30/min (the
community limit is 10 requests per 6 seconds per IP).
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from dyor.ingestion.base import BaseClient

BASE_URL = "https://community-api.coinmetrics.io/v4"

# gecko_id → Coin Metrics asset, only those the community tier serves (verified
# live 2026-12-25). EOS is left out: its AdrActCnt (~200/day) is not a usable
# activity measure for a chain doing ~470k transactions a day.
CM_ASSETS: dict[str, str] = {
    "bitcoin": "btc", "ethereum": "eth", "cardano": "ada", "litecoin": "ltc",
    "dogecoin": "doge", "ripple": "xrp", "tron": "trx", "bitcoin-cash": "bch",
    "stellar": "xlm", "algorand": "algo", "internet-computer": "icp",
    "avalanche-2": "avaxc", "ethereum-classic": "etc", "zcash": "zec", "dash": "dash",
    "flow": "flow_native",
}


class CoinMetricsClient(BaseClient):
    name = "coinmetrics"
    default_rate_per_min = 30.0

    def daily_series(self, asset: str, days: int = 400) -> list[dict[str, Any]]:
        """Daily rows [{time, AdrActCnt, SplyCur}] for the last `days`, oldest
        first. The window starts at a UTC midnight so the cache key (and the
        figures) are stable within a day."""
        start = (datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
                 - timedelta(days=days)).strftime("%Y-%m-%d")
        data = self.get_json(f"{BASE_URL}/timeseries/asset-metrics", params={
            "assets": asset, "metrics": "AdrActCnt,SplyCur", "frequency": "1d",
            "start_time": start, "page_size": 10000,
        })
        return [r for r in (data or {}).get("data") or [] if isinstance(r, dict)]


def _num(v: Any) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def activity_values(rows: list[dict[str, Any]], window_days: int = 90) -> list[float | None]:
    """The last `window_days` of daily active addresses (oldest first)."""
    return [_num(r.get("AdrActCnt")) for r in rows[-window_days:]]


def inflation_detail(rows: list[dict[str, Any]], days: int = 365) -> dict[str, Any] | None:
    """{supply_now, supply_then, days, rate}: supply growth over the last
    `days`, annualised when fewer days of history exist (at least 180)."""
    pts = [(r.get("time"), _num(r.get("SplyCur"))) for r in rows]
    pts = [(t, s) for t, s in pts if t and s]
    if len(pts) < 2:
        return None
    t_now, s_now = pts[-1]
    end = datetime.fromisoformat(t_now.replace("Z", "+00:00")[:19] + "+00:00")
    target = end - timedelta(days=days)
    then = None
    for t, s in pts:
        dt = datetime.fromisoformat(t.replace("Z", "+00:00")[:19] + "+00:00")
        if dt <= target:
            then = (dt, s)
        else:
            break
    if then is None:  # less than `days` of history: use the oldest point if it spans 180+ days
        dt0 = datetime.fromisoformat(pts[0][0].replace("Z", "+00:00")[:19] + "+00:00")
        if (end - dt0).days < 180:
            return None
        then = (dt0, pts[0][1])
    span = (end - then[0]).days
    if span <= 0 or then[1] <= 0:
        return None
    rate = (s_now / then[1]) ** (365.0 / span) - 1.0
    return {"supply_now": s_now, "supply_then": then[1], "days": span, "rate": rate}
