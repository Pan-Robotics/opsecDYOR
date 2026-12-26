"""DYOR REST API (FastAPI).

    uvicorn dyor.api.app:app --reload --port 8077     # 8000 is taken locally

Exposes the scoring engine so any frontend (the Next.js app, scripts, external
tools) can consume it. In production nginx serves it same-origin under
/api/ (with per-IP rate limits — see deploy/); CORS is open only so the local
Next dev server on :3000 can call it.
"""

from __future__ import annotations

import hmac
import time
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from starlette.concurrency import run_in_threadpool

from dyor.api import jobs
from dyor.api.auth import classify
from fastapi import Request
from dyor.config import get_settings
from dyor.resolve import is_gecko_id
from dyor.scoring.gate import rule_activity

from dyor.api.serialize import (
    analyze_to_dict, chart_summary, class_to_dict, record_to_dict, score_to_dict,
    stored_analysis_to_dict,
)
from dyor.app.copy import BREAK_THESIS, DOMAIN_META, FEATURE_META, tier_color
from dyor.classes import LABELS
from dyor.config import load_config
from dyor.pipeline import score_universe
from dyor.reference import ReferenceUnavailable
from dyor.sample_data import SAMPLE_UNIVERSE

app = FastAPI(title="DYOR API", version="0.1.0",
              description="Crypto token qualification: asset-class-aware scoring.")

@app.middleware("http")
async def _count_calls(request: Request, call_next):
    """Per-endpoint call counts for the admin panel (dyor.telemetry; off without a token)."""
    from dyor import telemetry

    if not telemetry.enabled() or not request.url.path.startswith("/api/"):
        return await call_next(request)
    started = time.perf_counter()
    ok = False
    try:
        response = await call_next(request)
        ok = response.status_code < 500
        return response
    finally:
        route = request.scope.get("route")
        name = f"{request.method} {getattr(route, 'path', None) or 'unmatched'}"
        kind = telemetry.classify_request(request.headers, request.client.host if request.client else None)
        telemetry.record(kind, name, ok, (time.perf_counter() - started) * 1000)


# --- plan limits (dyor.access): API keys, per-account quotas, anonymous per-IP allowance ---
from dyor.access import install_log_redaction as _install_log_redaction

_install_log_redaction()
_UNMETERED = {"/api/health", "/api/me"}


def _live_cost(request: Request) -> int:
    path = request.url.path
    if path in ("/api/analyze", "/api/memo"):
        return 1
    if path == "/api/portfolio":
        return min(10, len([t for t in request.query_params.get("tokens", "").split(",") if t.strip()]))
    return 0


@app.middleware("http")
async def _meter(request: Request, call_next):
    """Count each call against the caller's plan; refuse with 429 past a limit.
    Registered after _count_calls, so it wraps it: a refused call never reaches the endpoint."""
    from fastapi.responses import JSONResponse

    from dyor import access

    path = request.url.path
    if not access.enabled() or not path.startswith("/api/") or path in _UNMETERED or request.method == "OPTIONS":
        return await call_next(request)
    has_key = access.key_from(request.headers, request.query_params) is not None
    surface = "web" if request.headers.get("sec-fetch-site") == "same-origin" and not has_key else "api"
    try:
        caller = await run_in_threadpool(access.resolve, request.headers, request.query_params, request.cookies,
                                         request.client.host if request.client else None, surface=surface)
    except access.KeyRejected as exc:
        return JSONResponse(status_code=401, content={"error": str(exc)})
    except Exception as exc:  # accounts unreachable: say so rather than guess the plan
        return JSONResponse(status_code=503, headers={"Retry-After": "10"},
                            content={"error": f"could not verify the API key right now ({type(exc).__name__}); retry shortly"})
    request.state.caller = caller
    live = _live_cost(request)
    refusal = await run_in_threadpool(access.charge, caller, live=live)
    if refusal:
        return JSONResponse(status_code=429, content=refusal, headers={"Retry-After": "3600"})
    response = await call_next(request)
    if live and response.status_code >= 400:
        await run_in_threadpool(access.refund_live, caller, live)
    return response


app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],          # dev: any origin; tighten for production
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


def _full(request: Request) -> bool:
    """May this caller use the paid tools and deeper data? (dyor.access.full_access)"""
    from dyor import access

    return access.full_access(getattr(request.state, "caller", None))


def _records(source: str) -> list[dict[str, Any]]:
    """Records for the sample set or the last persisted run (read-only open)."""
    if source == "stored":
        from dyor.store import db
        con = db.connect(read_only=True)
        try:
            return db.latest_records(con)
        finally:
            con.close()
    return SAMPLE_UNIVERSE


@app.exception_handler(ReferenceUnavailable)
async def _reference_unavailable(_request, exc: ReferenceUnavailable):
    """The scoring anchor could not be read (DB contention). A 503 the client
    can retry is the honest answer; a silently unanchored score is not."""
    from fastapi.responses import JSONResponse

    return JSONResponse(status_code=503, headers={"Retry-After": "5"},
                        content={"detail": f"scoring anchor temporarily unreadable, retry: {exc}"})


@app.get("/api/me")
def me(request: Request):
    """The signed-in CryptoOpsec account behind this request, or why there is none.

    Reads the `__Secure-cos_at` cookie set by accounts.cryptoopsec.com (or a
    bearer token) and verifies it offline. 200 with the principal, 401 with a
    reason (missing | expired | invalid) and the login URL otherwise.
    """
    user, reason = classify(request)
    if user is None:
        raise HTTPException(status_code=401, detail={"error": "not signed in", "reason": reason,
                                                     "login": f"{get_settings().accounts_issuer}/login"})
    return {"user": user.to_dict()}


@app.get("/internal/usage", include_in_schema=False)
def internal_usage(request: Request, bs: str = Query(...), keys: str = "") -> dict[str, Any]:
    """Usage counts for the accounts service (loopback, shared secret; nginx never routes /internal)."""
    from dyor import access, usage

    secret = get_settings().internal_secret
    got = request.headers.get("x-internal-secret", "")
    if (request.headers.get("x-forwarded-for") or not secret
            or not hmac.compare_digest(got.encode(), secret.encode())):
        raise HTTPException(404, "not found")
    out: dict[str, Any] = usage.snapshot(bs)
    out["shared"] = bs.startswith("t:")
    out["keys"] = {k: usage.snapshot(f"k:{k}") for k in keys.split(",")[:50] if k.strip()}
    out["metering"] = access.enabled()
    return out


def _internal_ok(request: Request) -> bool:
    secret = get_settings().internal_secret
    got = request.headers.get("x-internal-secret", "")
    return bool(secret) and not request.headers.get("x-forwarded-for") and hmac.compare_digest(got.encode(), secret.encode())


@app.get("/internal/resolve", include_in_schema=False)
def internal_resolve(request: Request, q: str = Query(..., max_length=100)) -> dict[str, Any]:
    """A CoinGecko id for a name, symbol or id (the Telegram bot's /watch and /score)."""
    from dyor.watchlist import resolve_id

    if not _internal_ok(request):
        raise HTTPException(404, "not found")
    return {"q": q, "id": resolve_id(q, _stored_board())}


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "dyor"}


# --- the stored board as pages: /api/tokens and /api/token ----------------------------
# The web app server-renders /tokens and /token/<id> (and their Open Graph
# images and the sitemap) from these, so a crawler gets a full, current token
# report without a live collect. Scored once per board version (run_id + last
# in-place refresh) and cached in-process.

import threading as _threading
import time as _time

_BOARD_LOCK = _threading.Lock()
_BOARDS: dict[tuple, dict[str, Any]] = {}   # (board version, scoring options) → scored board
_IDENTITY: dict[str, Any] = {"at": 0.0, "map": {}}


def _identity_map() -> dict[str, dict[str, str]]:
    """gecko_id → {name, symbol} for records that predate identity on `_market`
    (CoinGecko's coin list, cached on disk; rebuilt in-process once a day)."""
    if _time.time() - _IDENTITY["at"] < 86400 and _IDENTITY["map"]:
        return _IDENTITY["map"]
    try:
        from dyor.ingestion.coingecko import CoinGeckoClient

        with CoinGeckoClient(load_config()) as cg:
            coins = cg.coins_list()
        _IDENTITY["map"] = {c["id"]: {"name": c.get("name"), "symbol": (c.get("symbol") or "").upper()}
                            for c in coins if c.get("id")}
        _IDENTITY["at"] = _time.time()
    except Exception:
        pass
    return _IDENTITY["map"]


def _stored_board(source: str = "stored", *, peer_groups: bool = False,
                  penalize_missing_core: bool | None = None, apply_gates: bool = True) -> dict[str, Any]:
    """{run_id, collected_at, records, results, by_token} for the board, cached
    by (run_id, last collected_at, scoring options) so an in-place refresh
    invalidates it and the screener's toggles get their own entry."""
    from dyor.store import db

    if source != "stored":
        records = SAMPLE_UNIVERSE
        version = ("sample", len(records))
        run_id, collected_at = None, None
    else:
        con = db.connect(read_only=True)
        try:
            meta = db.latest_run_meta(con)
            records = db.latest_records(con) if meta else []
        finally:
            con.close()
        run_id, _, collected_at = meta if meta else (None, None, None)
        version = (run_id, str(collected_at))
    key = (version, bool(peer_groups), penalize_missing_core, bool(apply_gates))
    with _BOARD_LOCK:
        hit = _BOARDS.get(key)
        if hit is not None:
            return hit
    results = (score_universe(records, peer_groups=peer_groups, penalize_missing_core=penalize_missing_core,
                              apply_gates=apply_gates)
               if records else [])
    value = {"run_id": run_id, "collected_at": collected_at, "records": records, "results": results,
             "by_token": {r.get("token"): r for r in records},
             "result_by_token": {r.token: r for r in results}}
    with _BOARD_LOCK:
        # drop entries from older board versions; keep this version's option variants
        for k in [k for k in _BOARDS if k[0] != version]:
            _BOARDS.pop(k, None)
        _BOARDS[key] = value
    return value


def _token_identity(rec: dict[str, Any], ident_map: dict[str, dict[str, str]]) -> dict[str, Any]:
    m = rec.get("_market") or {}
    fallback = ident_map.get(rec.get("token"), {})
    return {"name": m.get("name") or fallback.get("name") or rec.get("token"),
            "symbol": m.get("symbol") or fallback.get("symbol") or "", "image": m.get("image")}


@app.get("/api/tokens")
def tokens(source: str = Query("stored", pattern="^(stored|sample)$"),
           detail: bool = Query(False, description="add domain scores, feature values, percentiles, market"),
           peer_groups: bool = False,
           penalize_missing_core: bool | None = None,
           apply_gates: bool = Query(True, description="apply the hard disqualifiers (false = score on the numbers alone)")) -> dict[str, Any]:
    """Every token on the board with identity, class, score and tier: the index
    behind /tokens, the sitemap and the per-token pages. With `detail=true` each
    row also carries its domain scores, raw feature values, per-feature
    percentiles and a market snapshot, so the screener can rank and filter by
    any of them client-side. Scores and percentiles are 0-100 (`scale`)."""
    from dyor.classes import FEATURE_DIRECTION
    from dyor.scoring.composite import display

    board = _stored_board(source, peer_groups=peer_groups, penalize_missing_core=penalize_missing_core,
                          apply_gates=apply_gates)
    ident = _identity_map() if source == "stored" else {}
    rows = []
    for r in board["results"]:
        rec = board["by_token"].get(r.token, {})
        who = _token_identity(rec, ident)
        d = score_to_dict(r)
        row = {"id": r.token, "name": who["name"], "symbol": who["symbol"], "image": who["image"],
               "class": rec.get("_class"), "class_label": class_to_dict(rec.get("_class"))["label"],
               "final_score": d["final_score"], "tier": d["tier"], "flags": d["flags"],
               "raw_score": d["raw_score"], "raw_tier": d["raw_tier"], "gates_applied": d["gates_applied"],
               "coverage": d["coverage"], "confidence": d["confidence"]}
        if detail:
            m = rec.get("_market") or {}
            inp = rec.get("_inputs") or {}
            row.update({
                "domain_scores": d["domain_scores"],
                "features": {f: rec.get(f) for f in FEATURE_DIRECTION if rec.get(f) is not None},
                "percentiles": {f: display(v) for f, v in r.feature_scores.items()},
                "market": {"price": m.get("price"), "market_cap": m.get("market_cap"), "fdv": m.get("fdv"),
                           "volume_24h": m.get("volume_24h"), "tvl": inp.get("tvl")},
                "advisories": d["advisories"],
                "audited": rec.get("audited"),
                "days_since_last_commit": rec.get("days_since_last_commit"),
            })
        rows.append(row)
    ca = board["collected_at"]
    return {"scale": 100, "run_id": board["run_id"], "gates_applied": apply_gates,
            "collected_at": ca.isoformat() if hasattr(ca, "isoformat") else ca,
            "count": len(rows), "tokens": rows}


@app.get("/api/compare")
def compare(ids: str = Query(..., description="comma-separated CoinGecko ids, up to 6"),
            source: str = Query("stored", pattern="^(stored|sample)$"),
            apply_gates: bool = Query(True, description="apply the hard disqualifiers (false = score on the numbers alone)")) -> dict[str, Any]:
    """Side-by-side material for several tokens on the board: each one's full
    stored analysis (score, record, ledger, summary) so a page can align them
    line for line. Ids not on the board are listed under `missing` (a live
    analysis is the way to see those)."""
    wanted = [i.strip() for i in ids.split(",") if i.strip()][:6]
    if not wanted or not all(is_gecko_id(i) for i in wanted):
        raise HTTPException(422, "ids must be 1-6 CoinGecko ids")
    board = _stored_board(source, apply_gates=apply_gates)
    ident = _identity_map() if source == "stored" else {}
    out, missing = [], []
    for i in wanted:
        rec = board["by_token"].get(i)
        result = board["result_by_token"].get(i)
        if rec is None or result is None:
            missing.append(i)
            continue
        same_class = [r for r in board["results"]
                      if (board["by_token"].get(r.token) or {}).get("_class") == rec.get("_class")]
        d = stored_analysis_to_dict(rec, result, same_class, run_id=board["run_id"],
                                    collected_at=board["collected_at"],
                                    identity=_token_identity(rec, ident), peer_limit=0)
        out.append(d)
    ca = board["collected_at"]
    return {"scale": 100, "run_id": board["run_id"],
            "collected_at": ca.isoformat() if hasattr(ca, "isoformat") else ca,
            "tokens": out, "missing": missing}


@app.get("/api/token")
def token(id: str = Query(..., description="CoinGecko id, e.g. aave"),
          source: str = Query("stored", pattern="^(stored|sample)$"),
          apply_gates: bool = Query(True, description="apply the hard disqualifiers (false = score on the numbers alone)")) -> dict[str, Any]:
    """The full analysis (score, record, ledger, summary) for one token on the
    board, with no live collection. 404 when the token is not on the board."""
    if not is_gecko_id(id):
        raise HTTPException(422, "not a CoinGecko id")
    board = _stored_board(source, apply_gates=apply_gates)
    rec = board["by_token"].get(id)
    result = board["result_by_token"].get(id)
    if rec is None or result is None:
        raise HTTPException(404, f"token '{id}' is not on the board")
    same_class = [r for r in board["results"] if (board["by_token"].get(r.token) or {}).get("_class") == rec.get("_class")]
    ident = _token_identity(rec, _identity_map() if source == "stored" else {})
    return stored_analysis_to_dict(rec, result, same_class, run_id=board["run_id"],
                                   collected_at=board["collected_at"], identity=ident)


@app.get("/api/search")
def search(q: str = Query(..., min_length=1, max_length=100, description="token name or symbol")) -> dict[str, Any]:
    """The coins a name or ticker could mean, best first, without analyzing any:
    the web's "which one?" picker. Ranked by market cap × volume, doubled when
    DefiLlama lists the coin; a CoinGecko id in the query picks that coin."""
    from dyor.analyze import _defillama_index
    from dyor.resolve import search_candidates

    cfg = load_config()
    listed = set(_defillama_index(cfg, True)["by_gecko"])
    try:
        return search_candidates(q, cfg, corroborated=listed.__contains__)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"search is unavailable right now ({type(exc).__name__})") from exc


@app.get("/api/analyze")
def analyze(
    q: str = Query(..., description="token name, symbol, or contract address"),
    peer_mode: str = Query("class", pattern="^(class|stored|sample|category)$"),
    penalize_missing_core: bool | None = Query(
        None, description="floor a missing core domain (None = config default)"),
    apply_gates: bool = Query(True, description="apply the hard disqualifiers (false = score on the numbers alone)"),
) -> dict[str, Any]:
    """Resolve + score one token against a peer baseline.

    `persist=True` refreshes the token IN PLACE in the saved universe when it is
    already on the board (live self-heal); it never adds tokens to the public
    screener."""
    from dyor.analyze import AnalysisBusy, analyze_token

    try:
        res = analyze_token(q, peer_mode=peer_mode,
                            penalize_missing_core=penalize_missing_core, apply_gates=apply_gates,
                            persist=True)
    except AnalysisBusy as exc:
        raise HTTPException(status_code=503, detail=str(exc),
                            headers={"Retry-After": "20"}) from exc
    if res.resolved is None:
        raise HTTPException(status_code=404, detail=f"could not resolve '{q}'")
    return analyze_to_dict(res)


@app.get("/api/screener")
def screener(
    source: str = Query("sample", pattern="^(sample|stored)$"),
    peer_groups: bool = False,
    penalize_missing_core: bool | None = None,
    apply_gates: bool = Query(True, description="apply the hard disqualifiers (false = score on the numbers alone)"),
) -> dict[str, Any]:
    """Ranked universe from the sample set or the last persisted run."""
    records = _records(source)

    results = score_universe(records, peer_groups=peer_groups,
                             penalize_missing_core=penalize_missing_core, apply_gates=apply_gates)
    by_token = {r.get("token"): r for r in records}
    rows = []
    for r in results:
        d = score_to_dict(r)
        d["class"] = class_to_dict(by_token.get(r.token, {}).get("_class"))
        d["market"] = (by_token.get(r.token, {}) or {}).get("_market")
        rows.append(d)
    return {"source": source, "count": len(rows), "results": rows}


@app.post("/api/screener/build")
def screener_build(
    top_n: int = 60,
    category: str | None = None,
    x_admin_token: str | None = Header(None),
) -> dict[str, Any]:
    """Start a background universe collection (top-N by TVL ∪ reference baskets
    → persist). Admin-only: requires the X-Admin-Token header to match
    DYOR_ADMIN_TOKEN; with no token configured the endpoint is disabled. The
    weekly `dyor refresh` cron is the normal path — this is for operators.
    Poll the returned job_id; when done, re-fetch /api/screener?source=stored."""
    expected = get_settings().admin_token
    if not expected:
        raise HTTPException(403, "screener rebuilds are disabled (set DYOR_ADMIN_TOKEN)")
    if not x_admin_token or not hmac.compare_digest(x_admin_token, expected):
        raise HTTPException(403, "invalid admin token")
    return {"job_id": jobs.start_build(top_n, category)}


@app.get("/api/screener/build/{job_id}")
def screener_build_status(job_id: str) -> dict[str, Any]:
    return jobs.job_status(job_id)


@app.get("/api/token-record")
def token_record(source: str = "stored", token: str = Query(...)) -> dict[str, Any]:
    """The full record for one token in the screener set (for drill-down)."""
    records = _records(source if source == "stored" else "sample")
    rec = next((r for r in records if r.get("token") == token), None)
    if rec is None:
        raise HTTPException(404, f"token '{token}' not in {source}")
    return record_to_dict(rec)


@app.get("/api/memo")
def memo(q: str = Query(...), peer_mode: str = Query("class", pattern="^(class|stored|sample|category)$")) -> dict[str, Any]:
    """Reasoned analyst memo for a token (markdown)."""
    from dyor.memo import analyst_memo
    return {"query": q, "memo": analyst_memo(q, peer_mode=peer_mode)}


@app.get("/api/screen")
def screen_endpoint(
    source: str = Query("stored", pattern="^(stored|sample)$"),
    asset_class: str | None = None,
    min_tier: str | None = None,
    min_score: float | None = None,
    no_flags: bool = False,
    min_real_yield: float | None = None,
    max_fdv_mcap: float | None = None,
    limit: int = 50,
    apply_gates: bool = Query(True, description="apply the hard disqualifiers (false = score on the numbers alone)"),
) -> dict[str, Any]:
    """Filter the saved/sample universe by criteria."""
    from dyor.screen import screen
    records = _records(source)
    fmin = {"real_yield": min_real_yield} if min_real_yield is not None else None
    fmax = {"fdv_mcap_ratio": max_fdv_mcap} if max_fdv_mcap is not None else None
    rows = screen(records, asset_class=asset_class or None, min_tier=min_tier or None,
                  min_score=min_score, no_flags=no_flags, feature_min=fmin,
                  feature_max=fmax, limit=limit, apply_gates=apply_gates)
    return {"matched": len(rows), "universe": len(records), "gates_applied": apply_gates, "results": rows}


@app.get("/api/portfolio")
def portfolio_endpoint(request: Request, tokens: str = Query(..., description="comma-separated holdings"),
                       peer_mode: str = "class") -> dict[str, Any]:
    """Score a portfolio of holdings (comma-separated names/symbols/addresses).
    Capped at 10 (3 on the free plan): every holding is a live collection against shared quotas."""
    from dyor.access import FREE_PORTFOLIO_HOLDINGS, UPGRADE_URL
    from dyor.portfolio import score_portfolio
    qs = [t.strip() for t in tokens.split(",") if t.strip()]
    if not qs:
        raise HTTPException(400, "no tokens provided")
    if len(qs) > 10:
        raise HTTPException(422, f"at most 10 holdings per request (got {len(qs)})")
    if len(qs) > FREE_PORTFOLIO_HOLDINGS and not _full(request):
        raise HTTPException(403, f"The free plan scores up to {FREE_PORTFOLIO_HOLDINGS} holdings at a time; "
                                 f"Pro scores up to 10. Plans: {UPGRADE_URL}")
    return score_portfolio(qs, peer_mode=peer_mode)


@app.get("/api/barbell")
def barbell_endpoint(request: Request, n: int = 5) -> dict[str, Any]:
    """BTC anchor + top-N ungated A/B satellites from the saved universe (2 on the free plan)."""
    from dyor.access import FREE_BARBELL_SATELLITES, UPGRADE_URL
    from dyor.portfolio import barbell
    n = max(1, min(n, 10))
    if _full(request) or n <= FREE_BARBELL_SATELLITES:
        return barbell(n_satellites=n)
    out = barbell(n_satellites=FREE_BARBELL_SATELLITES)
    out["limited"] = {"satellites": FREE_BARBELL_SATELLITES, "asked": n, "upgrade": UPGRADE_URL}
    return out


@app.get("/api/backtest")
def backtest_endpoint(request: Request) -> dict[str, Any]:
    """Per-tier forward return from persisted runs. The free plan gets the summary
    (how many samples) without the per-tier returns."""
    from dyor.access import UPGRADE_URL
    from dyor.backtest import backtest
    out = backtest()
    if _full(request):
        return out
    return {"samples": out.get("samples", 0), "tokens": out.get("tokens"), "note": out.get("note", ""),
            "tiers": sorted((out.get("by_tier") or {}).keys()), "locked": True, "upgrade": UPGRADE_URL}


# ---- watchlists ----------------------------------------------------------------------
# The list lives on the account (accounts service). /api/watchlist/board turns ids into
# board rows for anyone; /api/me/watchlist reads and changes the caller's own list, for
# an API key or a signed-in account (the site itself talks to accounts directly).

def _user_id(request: Request) -> str:
    caller = getattr(request.state, "caller", None)
    uid = getattr(caller, "user_id", None)
    if not uid:
        raise HTTPException(401, "a watchlist belongs to an account: send an API key (Authorization: Bearer cos_...) "
                                 "or sign in at https://accounts.cryptoopsec.com")
    return uid


def _watch_call(fn, *args):
    from dyor.watchlist import WatchlistError
    try:
        return fn(*args)
    except WatchlistError as exc:
        raise HTTPException(exc.status if exc.status in (400, 404, 503) else 502, str(exc)) from exc


@app.get("/api/watchlist/board")
def watchlist_board(ids: str = Query(..., description="comma-separated CoinGecko ids")) -> dict[str, Any]:
    """Board rows for a list of tokens: score, tier, flags, the move since the previous
    weekly run, and unlocks due in the next 30 days. Tokens not on the board say so."""
    from dyor.watchlist import MAX_IDS, rows
    wanted = [t.strip().lower() for t in ids.split(",") if t.strip()]
    if not wanted or len(wanted) > MAX_IDS or not all(is_gecko_id(t) for t in wanted):
        raise HTTPException(422, f"send 1 to {MAX_IDS} CoinGecko ids")
    return rows(wanted, _stored_board())


@app.get("/api/me/watchlist")
def my_watchlist(request: Request) -> dict[str, Any]:
    """The caller's watchlist with board data for each token."""
    from dyor import watchlist as wl
    uid = _user_id(request)
    lst = _watch_call(wl.get_list, uid)
    ids = [t["token"] for t in lst.get("tokens", [])]
    board = wl.rows(ids, _stored_board()) if ids else {"tokens": []}
    return {"limit": lst.get("limit"), "alerts": lst.get("alerts"), **board}


@app.post("/api/me/watchlist")
def my_watchlist_add(request: Request, token: str = Query(..., description="CoinGecko id, symbol or name")) -> dict[str, Any]:
    """Add a token to the caller's watchlist (an id, a symbol or a name)."""
    from dyor import watchlist as wl
    uid = _user_id(request)
    tid = wl.resolve_id(token, _stored_board())
    if not tid:
        raise HTTPException(404, f"could not find a token for '{token}'")
    out = _watch_call(wl.add, uid, tid)
    return {"added": tid, **out}


@app.delete("/api/me/watchlist/{token}")
def my_watchlist_remove(request: Request, token: str) -> dict[str, Any]:
    """Remove a token (its CoinGecko id) from the caller's watchlist."""
    from dyor import watchlist as wl
    uid = _user_id(request)
    return {"removed": token, **_watch_call(wl.remove, uid, token.strip().lower())}


@app.get("/api/token/deep")
def token_deep(request: Request, id: str = Query(..., description="CoinGecko id, e.g. aave")) -> dict[str, Any]:
    """Deeper data for one token: the 12-month unlock calendar, and score, tier and key
    figures at every stored run. Paid plans; free callers get `locked: true` and no data."""
    from dyor.access import UPGRADE_URL
    if not is_gecko_id(id):
        raise HTTPException(422, "not a CoinGecko id")
    if not _full(request):
        return {"token": id, "locked": True, "upgrade": UPGRADE_URL}
    from dyor.deep import deep_data
    return deep_data(id)


@app.get("/api/chart")
def chart(id: str = Query(..., description="CoinGecko coin id"), days: int = 30) -> dict[str, Any]:
    """Historical price chart for a token (downsampled, with period change)."""
    from dyor.ingestion.coingecko import CoinGeckoClient
    if not is_gecko_id(id):
        raise HTTPException(422, "id must be a CoinGecko coin id (lowercase letters, digits, hyphens)")
    days = max(1, min(days, 365))
    with CoinGeckoClient(load_config()) as cg:
        data = cg.market_chart(id, days=days)
    summary = chart_summary(data.get("prices") or [])
    return {"id": id, "days": days, **summary}


@app.get("/api/narratives")
def narratives(by: str = "market_cap_change_24h", top: int = 30) -> dict[str, Any]:
    """Narrative rotation — CoinGecko categories ranked by momentum."""
    from dyor.narratives import fetch_narratives
    return {"by": by, "rows": fetch_narratives(by=by, top=top)}


@app.get("/api/classes")
def classes() -> dict[str, Any]:
    return {"classes": [class_to_dict(name) for name in LABELS if name != "general"]}


@app.get("/api/methodology")
def methodology() -> dict[str, Any]:
    from dyor.scoring.composite import SCORE_SCALE, display

    cfg = load_config()
    return {
        "scale": SCORE_SCALE,  # every score, tier threshold and gate cap below is 0–100
        "weights": cfg["scoring"]["weights"],
        "weights_note": "`weights` is the DeFi / general profile; every class has its own, see class_weights",
        "class_weights": {name: class_to_dict(name)["weights"] for name in LABELS},
        "tiers": [{"label": t["label"], "min": display(t["min"], 0), "color": tier_color(t["label"])}
                  for t in cfg["scoring"]["tiers"]],
        # each rule carries `active_on_open_data` — three of the five can't fire
        # without a keyed source, and a "transparent" methodology should say so
        "gating": {name: {**rule, **({"cap": display(rule["cap"], 0)} if rule.get("cap") is not None else {})}
                   for name, rule in rule_activity(cfg).items()},
        "reference": cfg["reference"],
        "domains": {k: {"label": v[0], "description": v[1]} for k, v in DOMAIN_META.items()},
        "glossary": [{"key": k, "label": v[0], "meaning": v[1], "direction": v[2]}
                     for k, v in FEATURE_META.items()],
        "break_thesis": BREAK_THESIS,
        "classes": [class_to_dict(name) for name in LABELS if name != "general"],
        "class_labels": {name: {"label": lab, "description": desc}
                         for name, (lab, desc) in LABELS.items()},
    }


@app.get("/api/benchmark")
def benchmark() -> dict[str, Any]:
    from dyor.benchmark import DEFAULT_CASES, run_benchmark
    report = run_benchmark(DEFAULT_CASES)
    return {
        "passed": report.passed, "total": report.total, "accuracy": report.accuracy,
        "results": [{"name": r.name, "passed": r.passed, "tier": r.tier,
                     "final_score": (lambda x: None if x != x else round(x * 100, 1))(r.final_score),
                     "reasons": r.reasons} for r in report.results],
    }
