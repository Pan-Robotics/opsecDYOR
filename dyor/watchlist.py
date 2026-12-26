"""A watchlist as rows: each token's board score and tier, the move since the
previous weekly run, gate flags, and the unlocks due in the next 30 days.

The list itself lives on the account (accounts service); this module only turns
token ids into board data, and talks to accounts for the API and MCP, where
the caller is an API key or a signed-in account rather than a browser cookie.
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

from dyor.config import get_settings

MAX_IDS = 250


def _prev_scores(current_run: str | None) -> tuple[dict[str, tuple[float | None, str]], str | None]:
    """{token: (score 0–100, tier)} of the run before `current_run`, and its date."""
    from dyor.deep import _RUN_LOCK, _run_scores
    from dyor.store import db

    con = db.connect(read_only=True)
    try:
        runs = con.execute(
            "SELECT run_id, min(collected_at), max(collected_at) FROM token_records GROUP BY run_id ORDER BY 2").fetchall()
    finally:
        con.close()
    ids = [r[0] for r in runs]
    if current_run not in ids or ids.index(current_run) == 0:
        return {}, None
    rid, first, last = runs[ids.index(current_run) - 1]
    with _RUN_LOCK:
        scores = _run_scores(rid, str(last))
    return scores, (first.date().isoformat() if hasattr(first, "date") else str(first)[:10])


def _num(v: Any) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if math.isnan(f) or math.isinf(f) else f


def rows(ids: list[str], board: dict[str, Any]) -> dict[str, Any]:
    """Board data for each id, in the order given. `board` is dyor.api.app._stored_board()."""
    from dyor.scoring.composite import display

    prev, prev_date = _prev_scores(board.get("run_id"))
    out = []
    for tok in ids[:MAX_IDS]:
        rec = board["by_token"].get(tok)
        res = board["result_by_token"].get(tok)
        if rec is None or res is None:
            out.append({"id": tok, "on_board": False})
            continue
        m = rec.get("_market") or {}
        score = display(res.final_score)
        p_score, p_tier = prev.get(tok, (None, None))
        u = (rec.get("_inputs") or {}).get("unlock") or {}
        max_supply = _num(u.get("max_supply"))
        nxt = _num(u.get("unlock_next_tokens"))
        out.append({
            "id": tok, "on_board": True,
            "name": m.get("name") or tok, "symbol": m.get("symbol"), "image": m.get("image"),
            "class": rec.get("_class"),
            "final_score": score, "tier": res.tier, "flags": list(res.flags),
            "prev_score": p_score, "prev_tier": (p_tier or "")[:1] or None,
            "change": None if score is None or p_score is None else round(score - p_score, 1),
            "price": _num(m.get("price")), "price_change_24h_pct": _num(m.get("price_change_24h_pct")),
            "unlock_30d_share": (nxt / max_supply) if nxt is not None and max_supply else None,
            "unlock_30d_usd": _num(u.get("next_unlock_usd")),
        })
    collected = board.get("collected_at")
    return {"run_id": board.get("run_id"),
            "collected_at": collected.isoformat() if hasattr(collected, "isoformat") else collected,
            "previous_run": prev_date, "scale": 100, "tokens": out}


# ---- the account's list (accounts, loopback) -------------------------------------------

class WatchlistError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _accounts(method: str, path: str, body: dict | None = None) -> dict[str, Any]:
    s = get_settings()
    if not s.internal_secret:
        raise WatchlistError(503, "the watchlist is not connected on this server")
    req = urllib.request.Request(f"{s.accounts_internal_url}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Internal-Secret": s.internal_secret})
    try:
        with urllib.request.urlopen(req, timeout=6) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as exc:
        try:
            msg = json.loads(exc.read()).get("error") or f"HTTP {exc.code}"
        except Exception:
            msg = f"HTTP {exc.code}"
        raise WatchlistError(exc.code, msg) from exc
    except (urllib.error.URLError, OSError) as exc:
        raise WatchlistError(503, f"the accounts service is unreachable ({type(exc).__name__})") from exc


def get_list(user_id: str) -> dict[str, Any]:
    return _accounts("GET", f"/internal/users/{urllib.parse.quote(user_id)}/watchlist")


def add(user_id: str, token: str) -> dict[str, Any]:
    return _accounts("POST", f"/internal/users/{urllib.parse.quote(user_id)}/watchlist", {"token": token})


def remove(user_id: str, token: str) -> dict[str, Any]:
    return _accounts("DELETE", f"/internal/users/{urllib.parse.quote(user_id)}/watchlist/{urllib.parse.quote(token)}")


def resolve_id(query: str, board: dict[str, Any]) -> str | None:
    """A CoinGecko id from an id, a symbol or a name on the board; else a live resolve."""
    from dyor.resolve import is_gecko_id

    q = query.strip()
    if q.lower() in board["by_token"]:
        return q.lower()
    ql = q.lower()
    for tok, rec in board["by_token"].items():
        m = rec.get("_market") or {}
        if ql in ((m.get("symbol") or "").lower(), (m.get("name") or "").lower()):
            return tok
    try:
        from dyor.resolve import resolve_query

        r = resolve_query(q)
    except Exception:
        # The lookup could not run (rate limit, outage): trust an id-shaped query.
        return q.lower() if is_gecko_id(q.lower()) else None
    return r.gecko_id if r is not None else None   # it ran and found nothing: not a token
