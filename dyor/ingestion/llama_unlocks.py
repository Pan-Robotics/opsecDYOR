"""DefiLlama token unlock schedules from the public datasets bucket (keyless).

`api.llama.fi/emissions` is Pro-only (HTTP 402), but DefiLlama publishes the
same per-protocol schedules at defillama-datasets.llama.fi (checked
2026-12-25: 370 protocols). Each file carries cumulative `unlocked` series per
allocation section (Team, Investors, Airdrop, Treasury, Emissions ...), the
`categories` those sections belong to (insiders, privateSale, publicSale,
airdrop, noncirculating, farming, staking, burned ...) and `supplyMetrics`.

Files are keyed by a DefiLlama name, not a CoinGecko id, so the client builds
an index (gecko_id → file, contract address → file) by reading every file once
and keeps it for a week. A refresh builds it (~370 small requests at the
polite rate, ~3 minutes); a live analysis only reads it, and with no index it
tries the token's own id as a file name instead of scanning.

Matching is by gecko_id or contract address, never by name: the file DefiLlama
calls "layerzero" is Stargate's STG schedule (its token address and sections
say so), and the address match gets that right where a name match would not.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from dyor.config import PROJECT_ROOT
from dyor.ingestion.base import BaseClient, FileCache

BASE_URL = "https://defillama-datasets.llama.fi"
_INDEX_TTL = 7 * 86400

# Allocation categories that are ongoing issuance, not a vesting lock: farming
# and staking rewards are inflation (scored as `inflation_rate` where a supply
# history exists), burns remove supply, liquidity is market-making inventory.
NOT_VESTING = frozenset({"farming", "staking", "burned", "liquidity"})


class LlamaUnlocksClient(BaseClient):
    name = "llama_unlocks"
    default_rate_per_min = 120.0

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._index_cache = FileCache(PROJECT_ROOT / self.config["ingestion"]["cache_dir"] / "llama_unlocks_index",
                                      _INDEX_TTL)
        self._index: dict[str, dict[str, str]] | None = None

    def protocol_list(self) -> list[str]:
        return [n for n in (self.get_json(f"{BASE_URL}/emissionsProtocolsList") or []) if isinstance(n, str)]

    def schedule(self, key: str) -> dict[str, Any] | None:
        data = self.get_json(f"{BASE_URL}/emissions/{key}")
        return data if isinstance(data, dict) and data.get("documentedData") else None

    # -- index -----------------------------------------------------------------
    def index(self, *, build: bool = False) -> dict[str, dict[str, str]]:
        """{"gid": {gecko_id: key}, "addr": {lowercased address: key}}.

        Read from the week-long cache; `build=True` (re)builds it when absent."""
        if self._index is not None:
            return self._index
        cached = self._index_cache.get("index", None) if self.use_cache else None
        if cached:
            self._index = cached
            return cached
        if not build:
            return {"gid": {}, "addr": {}}
        idx: dict[str, dict[str, str]] = {"gid": {}, "addr": {}}
        for key in self.protocol_list():
            try:
                d = self.schedule(key)
            except Exception:
                continue  # one bad file must not cost the whole index
            if not d:
                continue
            if d.get("gecko_id"):
                idx["gid"].setdefault(d["gecko_id"], key)
            tok = str((d.get("metadata") or {}).get("token") or "")
            if ":" in tok and not tok.startswith("coingecko:"):
                idx["addr"].setdefault(tok.split(":", 1)[1].strip().lower(), key)
        if idx["gid"] or idx["addr"]:
            self._index_cache.set("index", None, idx)
        self._index = idx
        return idx

    def find(self, gecko_id: str, addresses: list[str] | None = None) -> str | None:
        """The schedule file for a token, by gecko_id then any contract address."""
        idx = self.index()
        key = idx["gid"].get(gecko_id)
        if not key:
            for a in addresses or []:
                key = idx["addr"].get((a or "").lower())
                if key:
                    break
        if key:
            return key
        if not idx["gid"]:  # no index yet (live analysis before the first refresh)
            try:
                d = self.schedule(gecko_id)
            except Exception:
                return None
            if d and d.get("gecko_id") in (None, gecko_id):
                return gecko_id
        return None


def _unlocked_at(series: list[dict[str, Any]], ts: float) -> float:
    """Cumulative unlocked amount at time `ts` (last point at or before it)."""
    best = 0.0
    for p in series:
        t = p.get("timestamp")
        if t is None or t > ts:
            break
        best = float(p.get("unlocked") or 0.0)
    return best


def _vesting_sections(schedule: dict[str, Any]) -> list[list[dict[str, Any]]]:
    """The cumulative series of every allocation section that is a vesting
    lock (insiders, sales, airdrops, treasury ...), excluding ongoing issuance."""
    cats = schedule.get("categories") or {}
    excluded = {label for cat, labels in cats.items() if cat in NOT_VESTING for label in (labels or [])}
    out = []
    for sec in (schedule.get("documentedData") or {}).get("data") or []:
        if sec.get("label") in excluded:
            continue
        series = sorted((p for p in sec.get("data") or [] if isinstance(p, dict)),
                        key=lambda p: p.get("timestamp") or 0)
        if series:
            out.append(series)
    return out


def unlock_summary(schedule: dict[str, Any] | None, *, now: float | None = None,
                   horizon_days: int = 30) -> dict[str, Any] | None:
    """{max_supply, locked, unlock_next_tokens, horizon_days} from one schedule.

    `locked`: vesting supply not yet unlocked (what the sections reach at their
    end, minus what is unlocked now). `unlock_next_tokens`: vesting supply that
    unlocks within the next `horizon_days`, cliffs and linear streams alike.
    None when the file has no usable max supply; zeros when it has no vesting
    sections (all issuance is farming / staking emissions)."""
    if not schedule:
        return None
    now = now if now is not None else datetime.now(timezone.utc).timestamp()
    sm = schedule.get("supplyMetrics") or {}
    max_supply = sm.get("maxSupply") or sm.get("adjustedSupply")
    try:
        max_supply = float(max_supply) if max_supply else None
    except (TypeError, ValueError):
        max_supply = None
    if not max_supply or max_supply <= 0:
        return None
    # A schedule with no vesting sections (pure emissions) has nothing locked.
    sections = _vesting_sections(schedule)
    horizon = now + horizon_days * 86400
    locked = nxt = 0.0
    for series in sections:
        final = float(series[-1].get("unlocked") or 0.0)
        cur = _unlocked_at(series, now)
        locked += max(0.0, final - cur)
        nxt += max(0.0, _unlocked_at(series, horizon) - cur)
    return {"max_supply": max_supply, "locked": locked,
            "unlock_next_tokens": nxt, "horizon_days": horizon_days}


def overhang_from_summary(summary: dict[str, Any] | None) -> float | None:
    """Locked vesting supply as a share of max supply, clamped to [0, 1]."""
    if not summary or not summary.get("max_supply"):
        return None
    return max(0.0, min(summary["locked"] / summary["max_supply"], 1.0))

