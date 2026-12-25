"""DexScreener: on-chain (DEX) liquidity behind a token, keyless.

`api.dexscreener.com/tokens/v1/{chain}/{address}` lists the token's DEX pools
(up to 30) with each pool's liquidity in USD (checked 2026-12-25; 300
requests/min). DYOR sums the pools into `dex_liquidity`, the USD a holder
could exit into on-chain, and scores it relative to market cap for memecoins
and DeFi tokens, where DEX pools are where the token actually trades.
"""

from __future__ import annotations

from typing import Any

from dyor.ingestion.base import BaseClient

BASE_URL = "https://api.dexscreener.com"

# CoinGecko platform id → DexScreener chain id.
DEX_CHAINS: dict[str, str] = {
    "ethereum": "ethereum", "solana": "solana", "binance-smart-chain": "bsc",
    "base": "base", "arbitrum-one": "arbitrum", "polygon-pos": "polygon",
    "avalanche": "avalanche", "optimistic-ethereum": "optimism", "tron": "tron",
    "sui": "sui", "aptos": "aptos", "the-open-network": "ton", "hyperevm": "hyperevm",
    "sonic": "sonic", "mantle": "mantle", "berachain": "berachain",
}


class DexScreenerClient(BaseClient):
    name = "dexscreener"
    default_rate_per_min = 120.0

    def pairs(self, chain: str, address: str) -> list[dict[str, Any]]:
        data = self.get_json(f"{BASE_URL}/tokens/v1/{chain}/{address}")
        return [p for p in (data or []) if isinstance(p, dict)] if isinstance(data, list) else []


def liquidity_detail(pairs: list[dict[str, Any]], address: str) -> dict[str, Any] | None:
    """{liquidity_usd, pools}: summed USD liquidity of the pools that hold the
    token (as base or quote). None when no pool reports liquidity."""
    addr = (address or "").lower()
    total = 0.0
    pools = 0
    for p in pairs:
        sides = {str((p.get("baseToken") or {}).get("address") or "").lower(),
                 str((p.get("quoteToken") or {}).get("address") or "").lower()}
        if addr not in sides:
            continue
        usd = (p.get("liquidity") or {}).get("usd")
        if isinstance(usd, (int, float)) and usd > 0:
            total += float(usd)
            pools += 1
    if not pools:
        return None
    return {"liquidity_usd": total, "pools": pools}
