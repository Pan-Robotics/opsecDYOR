"""DefiLlama client — the free foundation of the build.

No API key, no hard rate limit for normal traffic. Spread across four hosts:
  api.llama.fi          protocols / tvl / fees / revenue
  coins.llama.fi        prices keyed by chain:address (the identity-join host)
  stablecoins.llama.fi  stablecoin supply
  yields.llama.fi       pools / APYs

Each protocol object carries `gecko_id` and `cmcId` — the cross-source join keys.
"""

from __future__ import annotations

from typing import Any

from dyor.config import get_settings
from dyor.ingestion.base import BaseClient

PRO_BASE = "https://pro-api.llama.fi"


class DefiLlamaClient(BaseClient):
    name = "defillama"
    default_rate_per_min = 120.0

    def __init__(self, config: dict | None = None, **kwargs) -> None:
        super().__init__(config, **kwargs)
        self.urls = self.config["ingestion"]["sources"]["defillama"]["base_urls"]
        self._pro_key = get_settings().defillama_api_key

    @property
    def has_pro(self) -> bool:
        return bool(self._pro_key)

    # -- protocols / tvl -----------------------------------------------------
    def protocols(self) -> list[dict[str, Any]]:
        """All protocols with TVL + `gecko_id`/`cmcId` join keys."""
        return self.get_json(f"{self.urls['api']}/protocols")

    def protocol(self, slug: str) -> dict[str, Any]:
        """Full detail for one protocol (historical TVL by chain, token info)."""
        return self.get_json(f"{self.urls['api']}/protocol/{slug}")

    def parent_protocols(self) -> list[dict[str, Any]]:
        """Parent (umbrella) protocols — Uniswap over Uniswap V2/V3/V4 — with the
        `gecko_id` the version rows in `/protocols` usually lack. Only the
        `/lite/protocols2` payload carries them; `/summary/fees/{parent-slug}`
        and `/tvl/{parent-slug}` serve the aggregate across versions."""
        data = self.get_json(f"{self.urls['api']}/lite/protocols2", params={"b": "2"})
        return (data or {}).get("parentProtocols") or []

    # -- fees / revenue (the fundamentals layer) -----------------------------
    def fees_overview(self) -> dict[str, Any]:
        """All-protocol fees + revenue summary."""
        return self.get_json(
            f"{self.urls['api']}/overview/fees",
            params={"dataType": "dailyFees"},
        )

    def fees_summary(self, slug: str, data_type: str | None = None) -> dict[str, Any]:
        """Per-protocol fees/revenue summary (total24h/7d/30d/1y).

        `data_type` selects the series: None → dailyFees (default), or one of
        'dailyRevenue', 'dailyHoldersRevenue'. Use to annualize for P/F, P/S,
        and real yield.
        """
        params = {"dataType": data_type} if data_type else None
        return self.get_json(f"{self.urls['api']}/summary/fees/{slug}", params=params)

    def protocol_fees(self, slug: str) -> dict[str, Any]:
        """Default (dailyFees) summary — kept as a thin alias of fees_summary."""
        return self.fees_summary(slug)

    def tvl(self, slug: str) -> float:
        """Current TVL for a protocol (bare number). Used for MC/TVL."""
        return self.get_json(f"{self.urls['api']}/tvl/{slug}")

    # -- chain level (L1 tokens have no protocol slug; the CHAIN is the product) --
    def chains(self) -> list[dict[str, Any]]:
        """All chains with TVL and `gecko_id` — the join key to an L1 token."""
        return self.get_json(f"{self.urls['api']}/v2/chains")

    def chain_fees_summary(self, chain_name: str, data_type: str | None = None) -> dict[str, Any]:
        """Chain-wide fees (or `dailyRevenue`) with total24h/7d/30d/1y, like
        `fees_summary` but for a whole chain. `chain_name` is DefiLlama's own
        display name from `/v2/chains` (e.g. 'Ethereum', 'BSC', 'TON')."""
        from urllib.parse import quote

        params = {"excludeTotalDataChart": "true", "excludeTotalDataChartBreakdown": "true"}
        if data_type:
            params["dataType"] = data_type
        return self.get_json(f"{self.urls['api']}/overview/fees/{quote(chain_name)}", params=params)

    # -- prices keyed on chain:address (identity host) -----------------------
    def prices_current(self, chain_addresses: list[str]) -> dict[str, Any]:
        """Current prices for `chain:address` keys, e.g. 'ethereum:0xA0b8...'.

        Returns per-coin price + a confidence score (0–1) and optional redirect.
        """
        joined = ",".join(chain_addresses)
        return self.get_json(f"{self.urls['coins']}/prices/current/{joined}")

    def prices_for(self, keys: list[str], chunk: int = 60) -> dict[str, Any]:
        """`prices_current` over any number of keys, in URL-sized chunks."""
        out: dict[str, Any] = {}
        for i in range(0, len(keys), chunk):
            part = keys[i:i + chunk]
            if part:
                out.update((self.prices_current(part) or {}).get("coins") or {})
        return out

    # -- yield / liquidity pools (token level: works with no protocol page) ---
    def pools(self) -> list[dict[str, Any]]:
        """Every pool DefiLlama tracks (~19k, ~13 MB; cached) with `underlyingTokens`."""
        data = self.get_json(f"{self.urls['yields']}/pools")
        return (data or {}).get("data") or []

    # -- unlocks / emissions (PRO — 402 on the free tier) --------------------
    def emissions(self, protocol: str) -> dict[str, Any]:
        """Per-protocol unlock/vesting schedule. Requires a DefiLlama Pro key
        (DYOR_DEFILLAMA_API_KEY); the free endpoint returns 402.

        Guard calls with `client.has_pro` — the collector only invokes this when
        a key is configured, so the free path makes no wasted 402 request.
        """
        if not self._pro_key:
            raise RuntimeError(
                "DefiLlama emissions is a Pro endpoint; set DYOR_DEFILLAMA_API_KEY"
            )
        return self.get_json(f"{PRO_BASE}/{self._pro_key}/api/emissions/{protocol}")

    # -- stablecoins ---------------------------------------------------------
    def stablecoins(self) -> dict[str, Any]:
        return self.get_json(
            f"{self.urls['stablecoins']}/stablecoins",
            params={"includePrices": "true"},
        )


# ---- token level (pure) ---------------------------------------------------------
# A token with no protocol or chain page still has a DefiLlama token page: a price
# keyed on its contract and the pools that hold it. These map CoinGecko platform
# ids to the chain prefixes coins.llama.fi uses.
LLAMA_CHAINS: dict[str, str] = {
    "ethereum": "ethereum", "binance-smart-chain": "bsc", "polygon-pos": "polygon",
    "arbitrum-one": "arbitrum", "base": "base", "optimistic-ethereum": "optimism",
    "avalanche": "avax", "solana": "solana", "robinhood": "robinhood", "fantom": "fantom",
    "tron": "tron", "sui": "sui", "aptos": "aptos", "the-open-network": "ton",
    "hyperevm": "hyperliquid", "sonic": "sonic", "mantle": "mantle", "berachain": "berachain",
    "linea": "linea", "scroll": "scroll", "zksync": "era", "blast": "blast", "xdai": "xdai",
    "celo": "celo", "cronos": "cronos", "monad": "monad", "unichain": "unichain", "sei-v2": "sei",
}
PRICE_AGREEMENT = 0.25   # within 25% of CoinGecko (both may be served from a cache up to a day old)
MIN_CONFIDENCE = 0.8


def token_keys(gecko_id: str, platforms: dict[str, str] | None) -> list[str]:
    """coins.llama.fi keys for a coin: each contract on a known chain, then its CoinGecko id."""
    keys = [f"{LLAMA_CHAINS[c]}:{a}" for c, a in sorted((platforms or {}).items()) if c in LLAMA_CHAINS and a]
    return keys + [f"coingecko:{gecko_id}"]


def pool_index(pools: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """contract → {tvl_usd, pools, projects}: DEX pools (two or more assets) that
    hold the token. Single-asset lending deposits are not exit liquidity."""
    out: dict[str, dict[str, Any]] = {}
    for p in pools:
        if p.get("exposure") != "multi":
            continue
        tvl = p.get("tvlUsd")
        if not isinstance(tvl, (int, float)) or tvl <= 0:
            continue
        for raw in set(p.get("underlyingTokens") or []):
            if not isinstance(raw, str) or not raw or set(raw[2:]) == {"0"}:
                continue
            key = raw.lower() if raw[:2].lower() == "0x" else raw
            row = out.setdefault(key, {"tvl_usd": 0.0, "pools": 0, "projects": []})
            row["tvl_usd"] += float(tvl)
            row["pools"] += 1
            if p.get("project") and p["project"] not in row["projects"]:
                row["projects"].append(p["project"])
    return out


def token_detail(
    gecko_id: str, platforms: dict[str, str] | None, prices: dict[str, Any] | None,
    pools: dict[str, dict[str, Any]] | None, cg_price: float | None,
) -> dict[str, Any] | None:
    """DefiLlama's token-level view of a coin, or None when it knows nothing:
    {contract, price, confidence, confirmed, price_gap, pool_tvl_usd, pools, projects}.

    `confirmed` is the cross-source identity check: DefiLlama's price for the
    contract (confidence ≥ 0.8) within 25% of CoinGecko's price. False means the
    two sources disagree about what that contract is worth: shown, never hidden."""
    prices = prices or {}
    contract_key = next((k for k in token_keys(gecko_id, platforms)[:-1]
                         if (prices.get(k) or {}).get("price")), None)
    entry = prices.get(contract_key) if contract_key else prices.get(f"coingecko:{gecko_id}")
    contracts = {(a.lower() if a[:2].lower() == "0x" else a) for a in (platforms or {}).values() if a}
    liq = {"tvl_usd": 0.0, "pools": 0, "projects": []}
    for c in contracts:
        row = (pools or {}).get(c)
        if row:
            liq["tvl_usd"] += row["tvl_usd"]
            liq["pools"] += row["pools"]
            liq["projects"] += [x for x in row["projects"] if x not in liq["projects"]]
    if not entry and not liq["pools"]:
        return None
    price = (entry or {}).get("price")
    conf = (entry or {}).get("confidence")
    gap = (abs(price - cg_price) / cg_price) if (price and cg_price) else None
    confirmed = bool(contract_key and gap is not None and gap <= PRICE_AGREEMENT
                     and (conf is None or conf >= MIN_CONFIDENCE))
    return {
        "contract": contract_key, "price": price, "confidence": conf, "symbol": (entry or {}).get("symbol"),
        "confirmed": confirmed, "price_gap": round(gap, 4) if gap is not None else None,
        "pool_tvl_usd": liq["tvl_usd"] or None, "pools": liq["pools"], "projects": liq["projects"][:6],
    }
