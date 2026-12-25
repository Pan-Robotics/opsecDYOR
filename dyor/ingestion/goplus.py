"""GoPlus Security: holder distribution and contract risk, keyless, multi-chain.

Added 2026-12-25 for the tokens Ethplorer cannot see (Ethplorer is Ethereum
mainnet only): Solana SPL tokens, the other EVM chains (BSC, Base, Arbitrum,
Polygon, Avalanche, Optimism) and Tron. One call per token returns:

  * the top holders with each one's share of supply (a 0 to 1 fraction), so
    `top10_concentration` is measured the same way as with Ethplorer
  * the holder count (informational)
  * contract risk:
      EVM    is_open_source (source verified), is_honeypot, cannot_sell_all,
             buy/sell tax, is_mintable + owner, hidden_owner,
             can_take_back_ownership
      Solana mint authority and freeze authority still live (status "1"),
             metadata mutable, transfer fee / hook

Free tier needs no key; it is rate limited per IP (paced at 12/min here). The
endpoint answers 200 with `result: {}` for a token it does not index, and ALSO
200 when it throttles, with `code: 4029` and an empty result. The first dry run
cached those as "not indexed" for 24 hours and lost every Solana memecoin's
holders (2026-12-25), so a throttled answer is retried with backoff and, if it
persists, raised: never cached, and the feed reports `error` (carried forward).
"""

from __future__ import annotations

import time
from typing import Any

from dyor.ingestion.base import BaseClient

THROTTLED = 4029  # GoPlus "too many requests", delivered as HTTP 200

BASE_URL = "https://api.gopluslabs.io/api/v1"

# CoinGecko platform id → GoPlus chain id ("solana" has its own endpoint).
GOPLUS_CHAINS: dict[str, str] = {
    "ethereum": "1",
    "binance-smart-chain": "56",
    "base": "8453",
    "arbitrum-one": "42161",
    "polygon-pos": "137",
    "avalanche": "43114",
    "optimistic-ethereum": "10",
    "tron": "tron",
    "solana": "solana",
}

_ZERO_ADDRESSES = {"", "0x0000000000000000000000000000000000000000",
                   "0x000000000000000000000000000000000000dead"}


class GoPlusClient(BaseClient):
    name = "goplus"
    default_rate_per_min = 12.0

    def _request_with_retry(self, url: str, params: dict | None) -> Any:
        attempts = self.retry_cfg["max_attempts"]
        base = self.retry_cfg["backoff_base_seconds"]
        for attempt in range(attempts):
            data = super()._request_with_retry(url, params)
            if not (isinstance(data, dict) and data.get("code") == THROTTLED):
                return data
            time.sleep(min(base * 4 * (2 ** attempt), 60.0))
        raise RuntimeError(f"goplus: throttled (code {THROTTLED}) after {attempts} attempts")

    def token_security(self, chain: str, address: str) -> dict[str, Any] | None:
        """The raw GoPlus entry for one token, or None when it is not indexed."""
        if chain == "solana":
            url = f"{BASE_URL}/solana/token_security"
            key = address  # base58: case-sensitive
        else:
            url = f"{BASE_URL}/token_security/{chain}"
            key = address.lower()
        data = self.get_json(url, params={"contract_addresses": key})
        result = (data or {}).get("result") or {}
        if not isinstance(result, dict) or not result:
            return None
        # EVM results are keyed lowercase; Solana keeps the mint's own case.
        entry = result.get(key) or result.get(address) or next(iter(result.values()), None)
        return entry or None


def _flag(v: Any) -> bool | None:
    """GoPlus booleans are "1"/"0" strings (sometimes ints); "" or None = unknown."""
    if v is None or v == "":
        return None
    try:
        return int(str(v)) == 1
    except ValueError:
        return None


def _status(obj: Any) -> bool | None:
    """Solana authority objects look like {"status": "1", "authority": [...]}."""
    if isinstance(obj, dict):
        return _flag(obj.get("status"))
    return None


def _float(v: Any) -> float | None:
    try:
        return None if v in (None, "") else float(v)
    except (TypeError, ValueError):
        return None


def top_holder_shares(entry: dict[str, Any] | None, n: int = 10) -> list[float] | None:
    """The top-N holders' shares in PERCENT (largest first), the same unit
    Ethplorer's `share` uses, so the ledger and `top10_concentration` read the
    same way whichever source answered. GoPlus `percent` is a 0 to 1 fraction."""
    holders = (entry or {}).get("holders") or []
    pcts = [p * 100.0 for p in (_float(h.get("percent")) for h in holders) if p is not None]
    if not pcts:
        return None
    return sorted(pcts, reverse=True)[:n]


def security_summary(entry: dict[str, Any] | None, chain: str) -> dict[str, Any] | None:
    """Normalise one GoPlus entry into the record's security facts.

    Every field is True / False / None (unknown); nothing is inferred from a
    missing field. `owner_can_mint` is EVM's `is_mintable` with a live owner
    (a renounced or zero owner cannot mint); Solana's equivalent is a live mint
    authority."""
    if not entry:
        return None
    if chain == "solana":
        return {
            "chain": "solana",
            "holder_count": _float(entry.get("holder_count")),
            "mint_authority": _status(entry.get("mintable")),
            "freeze_authority": _status(entry.get("freezable")),
            "metadata_mutable": _status(entry.get("metadata_mutable")),
            "transfer_fee": bool((entry.get("transfer_fee") or {})) or None,
            "trusted_token": _flag(entry.get("trusted_token")),
        }
    owner = str(entry.get("owner_address") or "").lower()
    mintable = _flag(entry.get("is_mintable"))
    owner_live = owner not in _ZERO_ADDRESSES
    return {
        "chain": chain,
        "holder_count": _float(entry.get("holder_count")),
        "open_source": _flag(entry.get("is_open_source")),
        "proxy": _flag(entry.get("is_proxy")),
        "honeypot": _flag(entry.get("is_honeypot")),
        "cannot_sell_all": _flag(entry.get("cannot_sell_all")),
        "buy_tax": _float(entry.get("buy_tax")),
        "sell_tax": _float(entry.get("sell_tax")),
        "owner_can_mint": (mintable and owner_live) if mintable is not None else None,
        "hidden_owner": _flag(entry.get("hidden_owner")),
        "can_take_back_ownership": _flag(entry.get("can_take_back_ownership")),
        "trusted_token": _flag(entry.get("trust_list")),
    }


def is_honeypot(sec: dict[str, Any] | None) -> bool | None:
    """True when the token cannot be sold freely: flagged honeypot, cannot sell
    the full balance, or a sell tax above 50%. None when GoPlus said nothing."""
    if not sec:
        return None
    signals = [sec.get("honeypot"), sec.get("cannot_sell_all")]
    tax = sec.get("sell_tax")
    if tax is not None:
        signals.append(tax > 0.5)
    known = [s for s in signals if s is not None]
    if not known:
        return None
    return any(known)


def supply_control(sec: dict[str, Any] | None) -> bool | None:
    """True when someone can still create or freeze supply at will: a live
    Solana mint or freeze authority, or an EVM owner who can mint, hides
    ownership, or can take ownership back. Normal for many governance and
    stable tokens; the gate only applies it to memecoins (see scoring/gate.py)."""
    if not sec:
        return None
    if sec.get("chain") == "solana":
        keys = ("mint_authority", "freeze_authority")
    else:
        keys = ("owner_can_mint", "hidden_owner", "can_take_back_ownership")
    known = [sec.get(k) for k in keys if sec.get(k) is not None]
    if not known:
        return None
    return any(known)
