"""Resolve a free-text query to a canonical token identity.

A user can search by:
  * name           — "Aave", "Lido DAO"
  * symbol         — "AAVE", "uni"
  * contract address — EVM `0x…` or Solana base58; resolves the unified token
                       across ALL its chains (CoinGecko's coin id aggregates
                       every chain deployment).

`resolve_query` returns a `ResolvedToken` (or None). The classification of the
query (address vs name/symbol) is pure and unit-tested; the lookups hit
CoinGecko search / contract endpoints.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from typing import Any, Callable

from dyor.config import load_config

_EVM_RE = re.compile(r"^0x[0-9a-fA-F]{40}$")
_SOLANA_RE = re.compile(r"^[1-9A-HJ-NP-Za-km-z]{32,44}$")
# A CoinGecko coin id. Anything else must never be built into a URL path — a
# query like "../simple/price?ids=…" would otherwise reach an arbitrary
# CoinGecko endpoint through the server (and spend a configured key on it).
GECKO_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,99}$")


def is_gecko_id(value: str) -> bool:
    return bool(GECKO_ID_RE.match(value or ""))

# EVM chains tried (in order) when resolving a bare 0x address with no chain hint.
_EVM_PLATFORMS = [
    "ethereum", "binance-smart-chain", "polygon-pos", "arbitrum-one",
    "base", "optimistic-ethereum", "avalanche",
]


# Block-explorer "token page" templates for building per-chain links.
CHAIN_EXPLORERS: dict[str, str] = {
    "ethereum": "https://etherscan.io/token/{addr}",
    "binance-smart-chain": "https://bscscan.com/token/{addr}",
    "polygon-pos": "https://polygonscan.com/token/{addr}",
    "arbitrum-one": "https://arbiscan.io/token/{addr}",
    "base": "https://basescan.org/token/{addr}",
    "optimistic-ethereum": "https://optimistic.etherscan.io/token/{addr}",
    "avalanche": "https://snowtrace.io/token/{addr}",
    "solana": "https://solscan.io/token/{addr}",
}


@dataclass(frozen=True)
class ResolvedToken:
    gecko_id: str
    symbol: str
    name: str
    platforms: dict[str, str] = field(default_factory=dict)  # chain -> address
    market_cap_rank: int | None = None
    matched_by: str = "name"  # "name" | "symbol" | "address" | "id"
    query: str = ""
    links: dict[str, Any] = field(default_factory=dict)  # homepage/twitter/github/explorers
    # Other coins the query matched exactly (same ticker or name), best first:
    # {id, symbol, name, market_cap, volume_24h, corroborated}. A ticker is not an
    # identity: "ARROW" is four unrelated coins, so the runner-up picks are shown.
    alternatives: tuple[dict[str, Any], ...] = ()
    why: str = ""  # one line: how this coin was chosen over the alternatives

    @property
    def chains(self) -> list[str]:
        return [c for c, a in self.platforms.items() if a]

    @property
    def coingecko_url(self) -> str:
        return f"https://www.coingecko.com/en/coins/{self.gecko_id}"

    def explorer_links(self) -> dict[str, str]:
        """chain -> block-explorer token page, for the chains we know explorers for."""
        out = {}
        for chain, addr in self.platforms.items():
            tmpl = CHAIN_EXPLORERS.get(chain)
            if tmpl and addr:
                out[chain] = tmpl.format(addr=addr)
        return out


def classify_query(query: str) -> str:
    """'address' (EVM/Solana) or 'text' (name/symbol). Pure."""
    q = query.strip()
    if _EVM_RE.match(q):
        return "address"
    if not q.startswith("0x") and _SOLANA_RE.match(q):
        return "address"
    return "text"


def _extract_links(detail: dict[str, Any]) -> dict[str, Any]:
    """Pull the full set of web + social links from a CoinGecko coin detail."""
    raw = detail.get("links") or {}

    def first(seq):
        return next((u for u in (seq or []) if u), None)

    chats = [u for u in (raw.get("chat_url") or []) if u]
    discord = next((u for u in chats if "discord" in u.lower()), None)
    tg_id = raw.get("telegram_channel_identifier")
    telegram = (f"https://t.me/{tg_id}" if tg_id
                else next((u for u in chats if "t.me" in u.lower() or "telegram" in u.lower()), None))
    return {
        "homepage": first(raw.get("homepage")),
        "github": first((raw.get("repos_url") or {}).get("github")),
        "twitter": (f"https://x.com/{raw['twitter_screen_name']}"
                    if raw.get("twitter_screen_name") else None),
        "reddit": raw.get("subreddit_url") or None,
        "telegram": telegram,
        "discord": discord,
        "whitepaper": raw.get("whitepaper") or None,
        "explorers": [u for u in (raw.get("blockchain_site") or []) if u][:4],
    }


def _from_coin_detail(detail: dict[str, Any], *, matched_by: str, query: str) -> ResolvedToken:
    platforms = {c: a for c, a in (detail.get("platforms") or {}).items() if c and a}
    return ResolvedToken(
        gecko_id=detail["id"], symbol=(detail.get("symbol") or "").upper(),
        name=detail.get("name") or detail["id"], platforms=platforms,
        market_cap_rank=detail.get("market_cap_rank"), matched_by=matched_by, query=query,
        links=_extract_links(detail),
    )


def _exact_matches(coins: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    q = query.strip().lower()
    return [c for c in coins
            if q in {(c.get("symbol") or "").lower(), (c.get("name") or "").lower(), (c.get("id") or "").lower()}]


def _best_search_hit(coins: list[dict[str, Any]], query: str) -> dict[str, Any] | None:
    """Best search result by market-cap rank alone (no market data available).

    Among coins whose symbol, name, OR id exactly matches the query, the best
    (lowest) rank — so "bitcoin" resolves to Bitcoin (name, rank 1), NOT a
    memecoin whose *symbol* is "BITCOIN" (rank ~3000). Falls back to the
    highest-cap search result when nothing matches exactly.
    """
    if not coins:
        return None

    def rank(c):  # missing rank sorts last
        return c.get("market_cap_rank") or 10**9

    exact = _exact_matches(coins, query)
    return min(exact, key=rank) if exact else min(coins, key=rank)


def weight(market: dict[str, Any] | None, corroborated: bool) -> float:
    """How much a candidate looks like the coin people mean: the geometric mean of
    market cap and 24 h volume (a large cap that never trades is a dead listing;
    volume alone is easy to wash), doubled when a second source (DefiLlama) lists
    the same coin. Pure."""
    m = market or {}
    cap = max(float(m.get("market_cap") or 0), 0.0)
    vol = max(float(m.get("total_volume") or 0), 0.0)
    return math.sqrt(cap * vol) * (2.0 if corroborated else 1.0)


def rank_candidates(
    coins: list[dict[str, Any]],
    query: str,
    markets: dict[str, dict[str, Any]] | None = None,
    corroborated: Callable[[str], bool] | None = None,
) -> tuple[dict[str, Any] | None, list[dict[str, Any]], str]:
    """(best, the other exact matches best-first, why) for a text query. Pure.

    * A query that IS a candidate's CoinGecko id picks that coin outright
      ("arrow-2" means arrow-2, whatever else is called Arrow) — unless it is
      also another candidate's ticker ("aero": a coin's id, Aerodrome's ticker).
    * Otherwise, among exact symbol/name matches, the best market-cap rank wins
      (a coin with no rank falls back to its market cap, then last). Decided
      2026-12-26: "ARROW" is Arrow Air (rank 1830), as on CoinGecko and on
      DefiLlama's token page, even though Arrow Finance (rank 2615) trades more.
      The web asks which one whenever several are real candidates, so the
      default only decides links and agents that cannot ask.
    """
    q = query.strip().lower()
    exact = _exact_matches(coins, query)
    if not exact:
        best = _best_search_hit(coins, query)
        return best, [], "closest search result" if best else ""
    # An id wins outright only when it is not also another coin's ticker: "arrow-2"
    # is an id, but "aero" is both a small coin's id and Aerodrome's ticker.
    by_id = next((c for c in exact if (c.get("id") or "").lower() == q), None)
    if by_id and any((c.get("symbol") or "").lower() == q for c in exact if c is not by_id):
        by_id = None
    mk = markets or {}
    ordered = sorted(exact, key=lambda c: (c.get("market_cap_rank") or 10**9,
                                           -float((mk.get(c["id"]) or {}).get("market_cap") or 0)))
    best = by_id or ordered[0]
    rest = [c for c in ordered if c is not best]
    if len(exact) == 1:
        why = "only exact match"
    elif by_id:
        why = "coin whose CoinGecko id you typed"
    else:
        why = "largest by market cap of the coins with this name or ticker"
    return best, rest, why


def _alternative(c: dict[str, Any], markets: dict[str, dict[str, Any]], corro: Callable[[str], bool]) -> dict[str, Any]:
    m = markets.get(c["id"]) or {}
    return {"id": c["id"], "symbol": (c.get("symbol") or "").upper(), "name": c.get("name") or c["id"],
            "market_cap_rank": c.get("market_cap_rank"), "market_cap": m.get("market_cap"),
            "volume_24h": m.get("total_volume"), "corroborated": bool(corro(c["id"]))}


AMBIGUOUS_SHARE = 0.01


def search_candidates(
    query: str, config: dict | None = None, *, use_cache: bool = True, client=None,
    corroborated: Callable[[str], bool] | None = None, limit: int = 8,
) -> dict[str, Any]:
    """Every coin a text query names exactly, best first, for a "which one did you
    mean?" picker: {query, kind, ambiguous, why, candidates: [{id, symbol, name,
    thumb, market_cap_rank, market_cap, volume_24h, corroborated, best}]}.
    An address (one coin per contract) or a query with no exact match returns
    `ambiguous: false` and the caller analyzes the query as typed."""
    q = query.strip()
    if classify_query(q) == "address":
        return {"query": q, "kind": "address", "ambiguous": False, "why": "", "candidates": []}
    cfg = config if config is not None else load_config()
    own_client = client is None
    if own_client:
        from dyor.ingestion.coingecko import CoinGeckoClient
        client = CoinGeckoClient(cfg, use_cache=use_cache)
    try:
        coins = client.search(q).get("coins", [])
        exact = sorted(_exact_matches(coins, q), key=lambda c: c.get("market_cap_rank") or 10**9)[:limit]
        markets: dict[str, dict[str, Any]] = {}
        if len(exact) > 1:
            try:
                markets = {m["id"]: m for m in (client.markets([c["id"] for c in exact]) or []) if m.get("id")}
            except Exception:
                markets = {}
        best, rest, why = rank_candidates(exact, q, markets, corroborated)
        corro = corroborated or (lambda _id: False)
        ordered = ([best] if best else []) + rest
        out = []
        for c in ordered:
            d = _alternative(c, markets, corro)
            d["thumb"] = c.get("thumb") or c.get("large")
            d["best"] = c is best
            out.append(d)
        # A real choice only when a runner-up is at least 1% of the best's size
        # (market cap × volume): "bitcoin" has copycat memecoins, but nobody
        # searching it means them.
        ambiguous = len(out) > 1
        if ambiguous and markets and best is not None:
            top = weight(markets.get(best["id"]), False)
            second = max(weight(markets.get(c["id"]), False) for c in rest)
            ambiguous = top <= 0 or second >= top * AMBIGUOUS_SHARE
        return {"query": q, "kind": "text", "ambiguous": ambiguous, "why": why if len(out) > 1 else "",
                "candidates": out}
    finally:
        if own_client:
            client.close()


def resolve_query(
    query: str, config: dict | None = None, *, use_cache: bool = True, client=None,
    corroborated: Callable[[str], bool] | None = None,
) -> ResolvedToken | None:
    """Resolve a name/symbol/address to a `ResolvedToken`, or None if not found.

    `corroborated(gecko_id)` says whether a second source lists that coin (the
    analyzer passes DefiLlama's index); it breaks ties between same-ticker coins."""
    cfg = config if config is not None else load_config()
    own_client = client is None
    if own_client:
        from dyor.ingestion.coingecko import CoinGeckoClient
        client = CoinGeckoClient(cfg, use_cache=use_cache)

    try:
        q = query.strip()
        if classify_query(q) == "address":
            platforms = ["solana"] if not q.startswith("0x") else _EVM_PLATFORMS
            for platform in platforms:
                try:
                    detail = client.coin_by_contract(platform, q)
                except Exception:
                    continue
                if detail and detail.get("id"):
                    return _from_coin_detail(detail, matched_by="address", query=query)
            return None

        # name / symbol
        coins = client.search(q).get("coins", [])
        exact = _exact_matches(coins, q)
        markets: dict[str, dict[str, Any]] = {}
        if len(exact) > 1 and hasattr(client, "markets"):
            try:   # one call; candidates beyond the top 8 by rank are never the one people mean
                ids = [c["id"] for c in sorted(exact, key=lambda c: c.get("market_cap_rank") or 10**9)[:8]]
                markets = {m["id"]: m for m in (client.markets(ids) or []) if m.get("id")}
            except Exception:
                markets = {}
        hit, rest, why = rank_candidates(coins, q, markets, corroborated)
        if not hit:
            # the query may itself be a CoinGecko id (e.g. "usd-coin") — but only
            # a well-formed one is allowed anywhere near a URL path
            qid = q.lower()
            if is_gecko_id(qid):
                try:
                    detail = client.coin_detail(qid)
                    if detail.get("id"):
                        return _from_coin_detail(detail, matched_by="id", query=query)
                except Exception:
                    pass
            return None
        detail = client.coin_detail(hit["id"])
        ql = q.lower()
        matched = ("symbol" if (hit.get("symbol") or "").lower() == ql
                   else "name" if (hit.get("name") or "").lower() == ql
                   else "id" if (hit.get("id") or "").lower() == ql else "name")
        tok = _from_coin_detail(detail, matched_by=matched, query=query)
        corro = corroborated or (lambda _id: False)
        from dataclasses import replace
        return replace(tok, alternatives=tuple(_alternative(c, markets, corro) for c in rest[:5]), why=why)
    finally:
        if own_client:
            client.close()
