"""growthepie: activity on Ethereum L2s (keyless, one file for every chain).

`api.growthepie.com/v1/fundamentals.json` holds ~90 days of daily metrics for
~25 L2s (checked 2026-12-25). DYOR reads `daa` (daily active addresses) to give
L2 tokens (ARB, OP, MNT, STRK, ZK, POL ...) an `address_growth` when Santiment
has none, reduced the same way (90-day window, early vs late third).
"""

from __future__ import annotations

from typing import Any

from dyor.ingestion.base import BaseClient

BASE_URL = "https://api.growthepie.com/v1"

# gecko_id → growthepie origin_key. Only chains whose token IS the chain token
# (Fraxtal is left out: FXS governs Frax, it is not Fraxtal's gas or stake).
GTP_CHAINS: dict[str, str] = {
    "arbitrum": "arbitrum", "optimism": "optimism", "mantle": "mantle",
    "starknet": "starknet", "zksync": "zksync_era", "polygon-ecosystem-token": "polygon_pos",
    "metis-token": "metis", "taiko": "taiko", "celo": "celo", "linea": "linea",
    "manta-network": "manta", "mode": "mode", "ronin": "ronin", "worldcoin-wld": "worldchain",
    "plume": "plume",
}


class GrowthepieClient(BaseClient):
    name = "growthepie"
    default_rate_per_min = 20.0

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._daa: dict[str, list[tuple[str, float]]] | None = None

    def daa_series(self, origin_key: str) -> list[float]:
        """Daily active addresses for one chain, oldest first (one cached file
        serves every chain in the run)."""
        if self._daa is None:
            rows = self.get_json(f"{BASE_URL}/fundamentals.json") or []
            by_chain: dict[str, list[tuple[str, float]]] = {}
            for r in rows:
                if isinstance(r, dict) and r.get("metric_key") == "daa" and r.get("value") is not None:
                    by_chain.setdefault(r.get("origin_key"), []).append((r.get("date") or "", float(r["value"])))
            self._daa = {k: sorted(v) for k, v in by_chain.items()}
        return [v for _, v in self._daa.get(origin_key, [])]
