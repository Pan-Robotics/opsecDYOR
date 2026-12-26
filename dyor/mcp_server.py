"""DYOR MCP server — token qualification as agent-callable tools.

Exposes DYOR's scorer over the Model Context Protocol so an AI agent (Claude
Desktop/Code, Cursor, Manus, …) doing token research can get an opinionated,
asset-class-aware, *gated* assessment instead of scraping raw data.

Run:
    dyor-mcp                      # stdio (Claude Desktop / Claude Code)
    dyor-mcp --transport sse --port 8848        # remote agents over HTTP/SSE
    dyor-mcp --transport streamable-http --port 8848

Register (Claude Code):
    claude mcp add dyor -- dyor-mcp
"""

from __future__ import annotations

import sys
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from dyor.api.serialize import (
    analyze_to_dict,
    class_to_dict,
    resolved_to_dict,
    score_to_dict,
)

# DNS-rebinding protection stays ON, but allow the hosted deployment's public
# host/origin in addition to loopback — so the server can sit behind nginx at
# https://dyor.cryptoopsec.com/mcp without the reverse proxy having to spoof a
# loopback Host header. Override DYOR_MCP_HOST to point at a different domain.
import os

_PUBLIC_HOST = os.environ.get("DYOR_MCP_HOST", "dyor.cryptoopsec.com")
_TRANSPORT_SECURITY = TransportSecuritySettings(
    enable_dns_rebinding_protection=True,
    allowed_hosts=[_PUBLIC_HOST, "127.0.0.1:*", "localhost:*", "[::1]:*"],
    allowed_origins=[
        f"https://{_PUBLIC_HOST}",
        "http://127.0.0.1:*",
        "http://localhost:*",
        "http://[::1]:*",
    ],
)

INSTRUCTIONS = (
    "DYOR scores crypto tokens on the dimensions that matter for their asset class "
    "(DeFi protocols on fees/revenue/TVL, monetary assets on scarcity/adoption, "
    "memecoins on distribution/social, etc.), normalizes across peers, then applies "
    "hard disqualifier gates. Use `analyze_token` to vet a specific token by name, "
    "symbol, or contract address (it resolves cross-chain). EVERY score, domain "
    "score, percentile, coverage and tier-stability figure is ALREADY on a 0 to 100 "
    "scale (`scale: 100`); never multiply by 100 again; 62.6 means 62.6/100. "
    "Domain weights differ by asset class: use `record.class.weights` (or "
    "`explain.domains`) for the token at hand, not the DeFi defaults in "
    "`methodology.weights`. Quote `summary` for prose. A feed marked `stale` "
    "carried the last stored values because the source failed this run; `error` "
    "means the score is provisional. Scores are a research aid, NOT financial "
    "advice; always present the tier/flags as analysis, not a buy/sell call."
)

mcp = FastMCP("dyor", instructions=INSTRUCTIONS, transport_security=_TRANSPORT_SECURITY)


# Live analyses each tool runs (the rest read the stored board). Callables get the tool's kwargs.
_LIVE_COST = {
    "analyze_token": lambda kw: 1,
    "analyst_memo": lambda kw: 1,
    "compare_tokens": lambda kw: min(10, len(kw.get("queries") or [])),
    "score_portfolio": lambda kw: min(10, len(kw.get("tokens") or [])),
}


import contextvars

# The plan check's caller for the tool call in progress (None: no check applies).
_CALLER: contextvars.ContextVar = contextvars.ContextVar("dyor_caller", default=None)


def _full() -> bool:
    from dyor import access

    return access.full_access(_CALLER.get())


def _http_request():
    """The HTTP request behind the current tool call (streamable HTTP), or None (stdio, tests)."""
    try:
        return mcp.get_context().request_context.request
    except Exception:
        return None


def _meter(name: str, kwargs: dict[str, Any]):
    """(caller, live, refusal): the plan check for one tool call (dyor.access)."""
    from dyor import access

    req = _http_request()
    if req is None or not access.enabled():
        return None, 0, None
    try:
        caller = access.resolve(req.headers, req.query_params, req.cookies,
                                req.client.host if req.client else None, surface="mcp")
    except access.KeyRejected as exc:
        return None, 0, {"error": str(exc)}
    except Exception as exc:
        return None, 0, {"error": f"could not verify the API key right now ({type(exc).__name__}); retry shortly"}
    live = _LIVE_COST.get(name, lambda kw: 0)(kwargs)
    return caller, live, access.charge(caller, live=live)


def _counted(fn):
    """Plan limits, then per-tool call counts for the admin panel (dyor.telemetry; off without a token)."""
    import functools
    import time as _time

    from dyor import access, telemetry

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        caller, live, refusal = _meter(fn.__name__, kwargs)
        _CALLER.set(caller)
        if refusal:
            telemetry.record("mcp", fn.__name__, False, 0.0)
            return refusal
        started = _time.perf_counter()
        ok = False
        try:
            out = fn(*args, **kwargs)
            ok = True
            return out
        finally:
            if caller is not None and live and not ok:
                access.refund_live(caller, live)
            telemetry.record("mcp", fn.__name__, ok, (_time.perf_counter() - started) * 1000)

    return wrapper


def _trim_analysis(d: dict[str, Any], peer_limit: int = 8) -> dict[str, Any]:
    """Keep the agent's context lean: cap the peer list."""
    if d.get("peers"):
        d["peers"] = d["peers"][:peer_limit]
    return d


@mcp.tool()
@_counted
def analyze_token(query: str, peer_mode: str = "class",
                  penalize_missing_core: bool | None = None,
                  apply_gates: bool = True) -> dict[str, Any]:
    """Vet ONE crypto token. Resolve it by name ("Aave"), symbol ("UNI"), or
    contract address (any chain; it resolves the unified token cross-chain), then
    score it.

    Returns: `summary` (one quotable paragraph: class, score/100, tier, each
    domain with ITS weight, coverage, caveats), the resolved identity (+ all
    chains), asset class WITH its domain weights, a 0 to 100 score and tier (A
    high-conviction to D avoid), gate flags (e.g. dead_token, extreme FDV/MCAP),
    advisories, per-domain scores (0 to 100, already scaled; never multiply by 100),
    the full working (`explain`: raw figures, formula, value, percentile,
    weight, points), a market snapshot, data coverage, feed status (ok / empty
    / error / off / stale), and the ranked peer set the score is relative to.

    peer_mode: "class" (default; the token's own asset class, fairest),
    "stored" (last saved universe), "sample" (built-in set), or "category"
    (live top-6 of the token's own category, slower).
    penalize_missing_core: floor a DeFi token's score if it has no
    fees/revenue/TVL data (default = config).
    apply_gates: false scores on the numbers alone, without the hard
    disqualifiers; the rules that would have tripped are still listed under
    `flags` and `score.gates_applied` is false. Say so when quoting such a
    score. This is a research aid, not advice.
    """
    from dyor.analyze import analyze_token as _analyze

    res = _analyze(query, peer_mode=peer_mode, penalize_missing_core=penalize_missing_core,
                   apply_gates=apply_gates)
    if res.resolved is None:
        return {"error": f"could not resolve '{query}' to a token",
                "hint": "try a different name, ticker symbol, or contract address",
                "details": res.errors}
    return _trim_analysis(analyze_to_dict(res))


@mcp.tool()
@_counted
def resolve_token(query: str) -> dict[str, Any]:
    """Resolve a name/symbol/contract-address to a token's canonical identity
    WITHOUT scoring it (fast). Returns gecko_id, symbol, every chain it's deployed
    on with addresses, block-explorer links, and project links. Useful to confirm
    you've got the right token (e.g. avoiding a memecoin with a hijacked ticker)
    before a deeper look. `alternatives` lists the other coins that share the
    name or ticker (best first, with market cap and 24 h volume); when it is not
    empty, confirm which one the user means, then pass its gecko_id."""
    from dyor.analyze import _defillama_index
    from dyor.config import load_config
    from dyor.resolve import resolve_query

    listed = set(_defillama_index(load_config(), True)["by_gecko"])
    r = resolve_query(query, corroborated=listed.__contains__)
    if r is None:
        return {"error": f"could not resolve '{query}'"}
    return resolved_to_dict(r)


@mcp.tool()
@_counted
def compare_tokens(queries: list[str], peer_mode: str = "class", apply_gates: bool = True) -> dict[str, Any]:
    """Analyze and compare several tokens at once. Pass a list of names/symbols/
    addresses. Returns a compact ranked summary (token, class, score, tier,
    coverage, flags) for a quick like-for-like read. Use `analyze_token` for the
    full report on any one of them. apply_gates=false ranks without the hard
    disqualifiers (flags then list what would have tripped)."""
    from dyor.analyze import analyze_token as _analyze

    rows = []
    for q in queries[:10]:
        res = _analyze(q, peer_mode=peer_mode, apply_gates=apply_gates)
        if res.resolved is None:
            rows.append({"query": q, "error": "unresolved"})
            continue
        s = res.result
        rows.append({
            "query": q, "name": res.resolved.name, "symbol": res.resolved.symbol,
            "class": res.record.get("_class") if res.record else None,
            "score": None if s is None else score_to_dict(s)["final_score"],
            "tier": None if s is None else s.tier,
            "coverage": None if s is None else score_to_dict(s)["coverage"],
            "flags": [] if s is None else list(s.flags),
        })
    rows.sort(key=lambda r: (r.get("score") is None, -(r.get("score") or 0)))
    return {"compared": len(rows), "gates_applied": apply_gates, "ranked": rows}


@mcp.tool()
@_counted
def analyst_memo(query: str, peer_mode: str = "class") -> dict[str, Any]:
    """Generate a reasoned analyst memo for a token: verdict, what drove the
    score, risks, the framework's "break your thesis" questions answered WITH the
    data, and a confidence caveat. Use this when you want a defensible write-up,
    not just a tier. Returns markdown text. (Research aid, not financial advice.)"""
    from dyor.memo import analyst_memo as _memo

    return {"query": query, "memo": _memo(query, peer_mode=peer_mode)}


@mcp.tool()
@_counted
def screen_tokens(
    asset_class: str | None = None, min_tier: str | None = None,
    min_score: float | None = None, no_flags: bool = False,
    min_real_yield: float | None = None, max_fdv_mcap: float | None = None,
    limit: int = 25, apply_gates: bool = True,
) -> dict[str, Any]:
    """Screen the saved universe by criteria, e.g. asset_class="defi", min_tier="B",
    min_score=60 (scores are 0 to 100), min_real_yield=0.045 (4.5%), no_flags=true.
    Returns matching tokens ranked high to low. The universe is rebuilt weekly by
    the scheduled `dyor refresh`. apply_gates=false screens on scores without
    the hard disqualifiers."""
    from dyor.screen import screen
    from dyor.store import db

    con = db.connect(read_only=True)   # a read; never take the write lock from a request
    try:
        records = db.latest_records(con)
    finally:
        con.close()
    fmin = {"real_yield": min_real_yield} if min_real_yield is not None else None
    fmax = {"fdv_mcap_ratio": max_fdv_mcap} if max_fdv_mcap is not None else None
    rows = screen(records, asset_class=asset_class, min_tier=min_tier, min_score=min_score,
                  no_flags=no_flags, feature_min=fmin, feature_max=fmax, limit=limit,
                  apply_gates=apply_gates)
    return {"matched": len(rows), "results": rows, "universe_size": len(records),
            "gates_applied": apply_gates}


@mcp.tool()
@_counted
def score_portfolio(tokens: list[str], peer_mode: str = "class") -> dict[str, Any]:
    """Score a portfolio of holdings (names/symbols/addresses). Returns tier
    distribution, asset-class exposure, average score, gate-flagged holdings, and
    barbell-heuristic notes (is there a monetary anchor? over-diversified?)."""
    from dyor.access import FREE_PORTFOLIO_HOLDINGS, UPGRADE_URL
    from dyor.portfolio import score_portfolio as _sp

    if len(tokens) > FREE_PORTFOLIO_HOLDINGS and not _full():
        return {"error": f"The free plan scores up to {FREE_PORTFOLIO_HOLDINGS} holdings at a time; "
                         f"Pro scores up to 10. Plans: {UPGRADE_URL}"}
    return _sp(tokens[:10], peer_mode=peer_mode)  # each holding is a live analysis


@mcp.tool()
@_counted
def build_barbell(n_satellites: int = 5) -> dict[str, Any]:
    """Build the thesis' Barbell: a BTC monetary anchor + the top-N ungated,
    A/B-tier satellites from the saved universe. Concentrate, don't over-diversify."""
    from dyor.access import FREE_BARBELL_SATELLITES, UPGRADE_URL
    from dyor.portfolio import barbell

    n_satellites = max(1, min(n_satellites, 10))
    if _full() or n_satellites <= FREE_BARBELL_SATELLITES:
        return barbell(n_satellites=n_satellites)
    out = barbell(n_satellites=FREE_BARBELL_SATELLITES)
    out["limited"] = {"satellites": FREE_BARBELL_SATELLITES, "asked": n_satellites, "upgrade": UPGRADE_URL}
    return out


@mcp.tool()
@_counted
def backtest() -> dict[str, Any]:
    """Does the tier predict forward returns? Computes per-tier average forward
    return + win-rate from persisted runs (entry price at collection to now). Small
    sample early; compounds as `dyor refresh` runs accumulate."""
    from dyor.access import UPGRADE_URL
    from dyor.backtest import backtest as _bt

    out = _bt()
    if _full():
        return out
    return {"samples": out.get("samples", 0), "tokens": out.get("tokens"), "note": out.get("note", ""),
            "locked": True, "upgrade": UPGRADE_URL,
            "detail": "Per-tier returns and win rates come with the Pro plan."}


@mcp.tool()
@_counted
def narratives(by: str = "market_cap_change_24h", top: int = 20) -> dict[str, Any]:
    """Which crypto sectors/narratives are heating up. Ranks CoinGecko's 700+
    categories by `by` = "market_cap_change_24h" (momentum), "market_cap", or
    "volume_24h". Returns each sector's name, 24h change, market cap, volume, and
    top coins, for spotting capital rotation early."""
    from dyor.narratives import fetch_narratives

    return {"by": by, "rows": fetch_narratives(by=by, top=top)}


@mcp.tool()
@_counted
def asset_classes() -> dict[str, Any]:
    """List DYOR's asset classes and what each is judged on, so you can explain
    WHY a token scored the way it did (e.g. Bitcoin has no 'fundamental' domain:
    it's not penalized for lacking protocol revenue)."""
    from dyor.classes import LABELS

    return {"classes": [class_to_dict(name) for name in LABELS if name != "general"]}


@mcp.tool()
@_counted
def methodology() -> dict[str, Any]:
    """How DYOR scores: domain weights, tier thresholds, the hard disqualifier
    gates, the treasury hurdle, and the metric glossary. Use this to cite or
    explain the scoring transparently."""
    from dyor.app.copy import DOMAIN_META, FEATURE_META
    from dyor.config import load_config
    from dyor.scoring.gate import rule_activity

    from dyor.classes import LABELS
    from dyor.scoring.composite import SCORE_SCALE, display

    cfg = load_config()
    return {
        "scale": SCORE_SCALE,
        "weights": cfg["scoring"]["weights"],
        "weights_note": "`weights` is the DeFi / general profile; every class has its own, see class_weights",
        "class_weights": {name: class_to_dict(name)["weights"] for name in LABELS},
        "tiers": [{**t, "min": display(t["min"], 0)} for t in cfg["scoring"]["tiers"]],
        "gates": rule_activity(cfg),  # each with active_on_open_data
        "reference": cfg["reference"],
        "domains": {k: {"label": v[0], "description": v[1]} for k, v in DOMAIN_META.items()},
        "glossary": [{"key": k, "label": v[0], "meaning": v[1], "direction": v[2]}
                     for k, v in FEATURE_META.items()],
        "disclaimer": "Research aid, not financial advice.",
    }


# ---- watchlist (needs an API key: ?key=cos_... on the MCP URL, or a bearer key) ----------

def _watch_user() -> str | None:
    c = _CALLER.get()
    return getattr(c, "user_id", None)


_NEED_KEY = {"error": "a watchlist belongs to an account: connect this MCP server with your API key "
                      "(https://dyor.cryptoopsec.com/mcp?key=cos_...; create one at https://accounts.cryptoopsec.com/account#keys)"}


def _board():
    from dyor.api.app import _stored_board
    return _stored_board()


@mcp.tool()
@_counted
def get_watchlist() -> dict[str, Any]:
    """The account's watchlist: each token's score and tier (0 to 100), gate flags, the move
    since the previous weekly run, and unlocks due in the next 30 days. `alerts` says whether
    the account's plan sends Telegram / webhook alerts for these tokens."""
    from dyor import watchlist as wl

    uid = _watch_user()
    if not uid:
        return _NEED_KEY
    try:
        lst = wl.get_list(uid)
        ids = [t["token"] for t in lst.get("tokens", [])]
        return {"limit": lst.get("limit"), "alerts": lst.get("alerts"), **(wl.rows(ids, _board()) if ids else {"tokens": []})}
    except wl.WatchlistError as exc:
        return {"error": str(exc)}


@mcp.tool()
@_counted
def watch_token(query: str) -> dict[str, Any]:
    """Add a token to the account's watchlist by CoinGecko id, symbol or name. On Pro and
    above the account gets alerts for it: tier changes, new gate flags, sharp score moves,
    and unlocks in the next 7 days."""
    from dyor import watchlist as wl

    uid = _watch_user()
    if not uid:
        return _NEED_KEY
    tid = wl.resolve_id(query, _board())
    if not tid:
        return {"error": f"could not find a token for '{query}'"}
    try:
        return {"added": tid, **wl.add(uid, tid)}
    except wl.WatchlistError as exc:
        return {"error": str(exc)}


@mcp.tool()
@_counted
def unwatch_token(token: str) -> dict[str, Any]:
    """Remove a token (its CoinGecko id, as get_watchlist lists it) from the account's watchlist."""
    from dyor import watchlist as wl

    uid = _watch_user()
    if not uid:
        return _NEED_KEY
    try:
        return {"removed": token, **wl.remove(uid, token.strip().lower())}
    except wl.WatchlistError as exc:
        return {"error": str(exc)}


def main() -> None:
    """Console entry point. Default stdio; --transport sse|streamable-http for HTTP."""
    argv = sys.argv[1:]
    transport = "stdio"
    if "--transport" in argv:
        transport = argv[argv.index("--transport") + 1]
    if "--port" in argv:
        mcp.settings.port = int(argv[argv.index("--port") + 1])
    from dyor.access import install_log_redaction
    install_log_redaction()
    mcp.run(transport=transport)


if __name__ == "__main__":
    main()
