"""Watchlist alerts, the unlock calendar, and the free/paid split on tools and deeper data."""
from __future__ import annotations

import sys
import types
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

if sys.platform == "win32":  # dyor.api.jobs takes a POSIX file lock; only its import matters here
    sys.modules.setdefault("fcntl", types.ModuleType("fcntl"))

from fastapi.testclient import TestClient

from dyor import access, watch
from dyor.deep import unlock_calendar

NOW = datetime(2027, 1, 6, 12, 0, tzinfo=timezone.utc)
DAY = 86400.0


# ---- compare -------------------------------------------------------------------------

def test_compare_tier_flag_and_score_moves():
    prev = watch.state_of(62.0, "B (qualified)", [])
    curr = watch.state_of(48.5, "C (watchlist)", ["dead_token"])
    found = {a["kind"]: a for a in watch.compare("aave", prev, curr, name="Aave", day="2027-01-06")}
    assert set(found) == {"new_flag", "tier_change", "score_drop"}
    assert found["new_flag"]["severity"] == "critical"
    assert found["tier_change"]["severity"] == "warn"       # B to C is worse
    assert found["tier_change"]["message"] == "Tier moved from B to C (score 48.5)."
    assert found["score_drop"]["message"] == "Score fell 13.5 points, from 62.0 to 48.5."
    assert found["tier_change"]["key"] == "tier_change:aave:BC:2027-01-06"
    assert found["tier_change"]["url"] == "https://dyor.cryptoopsec.com/token/aave"


def test_compare_needs_a_baseline_and_ignores_small_moves():
    curr = watch.state_of(70.0, "B", [])
    assert watch.compare("x", None, curr) == []
    assert watch.compare("x", watch.state_of(65.0, "B", []), curr) == []
    rise = watch.compare("x", watch.state_of(50.0, "B", []), watch.state_of(66.0, "B", []))
    assert [a["kind"] for a in rise] == ["score_rise"]


def test_board_alerts_use_the_alerted_state_first_and_update_it():
    R = lambda tok, s, tier, flags=(): SimpleNamespace(token=tok, final_score=s, tier=tier, flags=list(flags))
    prev = [R("aave", 0.62, "B"), R("uni", 0.50, "C")]
    curr = [R("aave", 0.48, "C"), R("uni", 0.70, "B"), R("doge", 0.2, "D")]
    # The daily check already sent aave's B -> C: the state says C, so the weekly run stays quiet on it.
    state = {"aave": watch.state_of(49.0, "C", [])}
    found = watch.board_alerts(prev, curr, {"uni": "Uniswap"}, {"aave", "uni"}, state)
    assert {(a["token"], a["kind"]) for a in found} == {("uni", "tier_change"), ("uni", "score_rise")}
    assert state["uni"]["tier"] == "B" and "doge" not in state


# ---- unlocks -------------------------------------------------------------------------

def test_unlock_alert_thresholds():
    big = {"max_supply": 1_000_000_000, "unlock_next_tokens": 25_000_000, "horizon_days": 7}
    a = watch.unlock_alert("arb", big, name="Arbitrum", price=0.5, volume_24h=40_000_000, now=NOW)
    assert a["kind"] == "unlock_soon" and a["key"] == "unlock_soon:arb:2027-W01"
    assert "2.5% of max supply" in a["message"] and "$12.5M" in a["message"] and "31% of a day's volume" in a["message"]
    small = {"max_supply": 1_000_000_000, "unlock_next_tokens": 1_000_000, "horizon_days": 7}
    assert watch.unlock_alert("arb", small, price=0.5, volume_24h=40_000_000, now=NOW) is None
    # Small against supply, but large against a thin market.
    assert watch.unlock_alert("arb", small, price=0.5, volume_24h=1_000_000, now=NOW)["kind"] == "unlock_soon"
    assert watch.unlock_alert("arb", None) is None


def _schedule(now: float) -> dict:
    # Team: a 10M cliff in 45 days. Farming (issuance, not vesting) is excluded.
    return {
        "supplyMetrics": {"maxSupply": 100_000_000},
        "categories": {"insiders": ["Team"], "farming": ["Rewards"]},
        "documentedData": {"data": [
            {"label": "Team", "data": [{"timestamp": now - 10 * DAY, "unlocked": 0}, {"timestamp": now + 45 * DAY, "unlocked": 10_000_000}]},
            {"label": "Rewards", "data": [{"timestamp": now, "unlocked": 0}, {"timestamp": now + 60 * DAY, "unlocked": 5_000_000}]},
        ]},
    }


def test_unlock_calendar_months_and_sections():
    now = NOW.timestamp()
    cal = unlock_calendar(_schedule(now), now=now)
    assert len(cal["months"]) == 12
    assert [m["tokens"] for m in cal["months"][:3]] == [0.0, 10_000_000.0, 0.0]
    assert cal["months"][1]["share"] == 0.1
    assert cal["by_section"] == [{"label": "Team", "tokens": 10_000_000.0, "share": 0.1}]
    assert cal["total_12m_share"] == 0.1
    assert unlock_calendar(None) is None


# ---- free vs paid ----------------------------------------------------------------------

def test_full_access_by_plan():
    assert access.full_access(None)
    assert access.full_access(access.Caller("ssr", "ssr"))
    assert access.full_access(access.Caller("user", "u:1", plan="pro"))
    assert access.full_access(access.Caller("user", "u:1", plan="free", exempt=True))
    assert not access.full_access(access.Caller("user", "u:1", plan="free"))
    assert not access.full_access(access.Caller("anon", "ip:x"))


@pytest.fixture
def anon_api(monkeypatch):
    """The API as an anonymous visitor through nginx (metering on, free allowance)."""
    from dyor import usage
    from dyor.api.app import app

    monkeypatch.setenv("DYOR_METERING", "1")
    monkeypatch.setattr(usage, "charge", lambda *a, **k: None, raising=False)
    monkeypatch.setattr(access, "charge", lambda caller, live=0: None)
    return TestClient(app, headers={"x-forwarded-for": "9.9.9.9"})


def test_free_tools_are_a_sample(anon_api, monkeypatch):
    import dyor.backtest as bt
    import dyor.portfolio as pf

    monkeypatch.setattr(pf, "score_portfolio", lambda qs, peer_mode="class": {"holdings": [{"query": q} for q in qs]})
    monkeypatch.setattr(pf, "barbell", lambda n_satellites=5: {"anchor": {}, "satellites": list(range(n_satellites)), "rationale": ""})
    monkeypatch.setattr(bt, "backtest", lambda: {"samples": 40, "tokens": 12, "note": "n", "by_tier": {"A": {"n": 3, "avg_return": 0.1, "win_rate": 0.6}}})

    assert anon_api.get("/api/portfolio", params={"tokens": "a,b,c"}).status_code == 200
    r = anon_api.get("/api/portfolio", params={"tokens": "a,b,c,d"})
    assert r.status_code == 403 and "up to 3 holdings" in r.json()["detail"]
    b = anon_api.get("/api/barbell", params={"n": 5}).json()
    assert len(b["satellites"]) == 2 and b["limited"]["asked"] == 5
    t = anon_api.get("/api/backtest").json()
    assert t["locked"] and "by_tier" not in t and t["samples"] == 40 and t["tiers"] == ["A"]
    d = anon_api.get("/api/token/deep", params={"id": "aave"}).json()
    assert d == {"token": "aave", "locked": True, "upgrade": access.UPGRADE_URL}


def test_paid_caller_gets_everything(anon_api, monkeypatch):
    import dyor.backtest as bt
    import dyor.deep as deep

    monkeypatch.setattr(access, "resolve", lambda *a, **k: access.Caller("user", "u:1", plan="pro"))
    monkeypatch.setattr(bt, "backtest", lambda: {"samples": 1, "by_tier": {"A": {}}, "note": ""})
    monkeypatch.setattr(deep, "deep_data", lambda tok: {"token": tok, "locked": False, "history": []})
    assert "by_tier" in anon_api.get("/api/backtest").json()
    assert anon_api.get("/api/token/deep", params={"id": "aave"}).json()["locked"] is False


def test_mcp_free_portfolio_is_capped(monkeypatch):
    from dyor import mcp_server

    monkeypatch.setenv("DYOR_METERING", "1")
    monkeypatch.setattr(mcp_server, "_http_request",
                        lambda: SimpleNamespace(headers={"x-forwarded-for": "7.7.7.8"}, query_params={}, cookies={},
                                                client=SimpleNamespace(host="127.0.0.1")))
    monkeypatch.setattr(access, "charge", lambda caller, live=0: None)
    out = mcp_server.score_portfolio(["a", "b", "c", "d"])
    assert "up to 3 holdings" in out["error"]


# ---- watchlist rows, API and MCP -----------------------------------------------------------

def _board():
    R = lambda tok, s, tier, flags=(): SimpleNamespace(token=tok, final_score=s, tier=tier, flags=list(flags))
    recs = {
        "aave": {"token": "aave", "_class": "defi", "_market": {"name": "Aave", "symbol": "AAVE", "price": 300.0},
                 "_inputs": {"unlock": {"max_supply": 16e6, "unlock_next_tokens": 160_000, "next_unlock_usd": 4.8e7}}},
        "uniswap": {"token": "uniswap", "_market": {"name": "Uniswap", "symbol": "UNI"}},
    }
    return {"run_id": "r2", "collected_at": None, "by_token": recs,
            "result_by_token": {"aave": R("aave", 0.573, "C (watchlist)"), "uniswap": R("uniswap", 0.7, "B", ["x"])}}


def test_rows_score_change_and_unlocks(monkeypatch):
    from dyor import watchlist as wl

    monkeypatch.setattr(wl, "_prev_scores", lambda run: ({"aave": (64.0, "B (qualified)")}, "2026-12-21"))
    out = wl.rows(["aave", "uniswap", "nope"], _board())
    a, u, n = out["tokens"]
    assert (a["final_score"], a["prev_score"], a["prev_tier"], a["change"]) == (57.3, 64.0, "B", -6.7)
    assert a["unlock_30d_share"] == 0.01 and a["unlock_30d_usd"] == 4.8e7
    assert u["change"] is None and u["flags"] == ["x"]
    assert n == {"id": "nope", "on_board": False}
    assert out["previous_run"] == "2026-12-21"


def test_resolve_id_by_id_symbol_or_name(monkeypatch):
    from dyor import watchlist as wl
    import dyor.resolve as rs

    monkeypatch.setattr(rs, "resolve_query", lambda q: None)
    b = _board()
    assert wl.resolve_id("aave", b) == "aave"
    assert wl.resolve_id("UNI", b) == "uniswap"
    assert wl.resolve_id("Uniswap", b) == "uniswap"
    assert wl.resolve_id("Not A Token!", b) is None
    assert wl.resolve_id("notarealtoken123", b) is None          # the lookup ran and found nothing

    def down(q):
        raise RuntimeError("429")
    monkeypatch.setattr(rs, "resolve_query", down)
    assert wl.resolve_id("some-coin", b) == "some-coin"           # lookup down: trust an id


def test_api_watchlist_needs_an_account_then_works(anon_api, monkeypatch):
    from dyor import watchlist as wl
    import dyor.api.app as appmod

    assert anon_api.get("/api/me/watchlist").status_code == 401
    monkeypatch.setattr(access, "resolve", lambda *a, **k: access.Caller("key", "u:1", user_id="u-1", plan="pro"))
    monkeypatch.setattr(appmod, "_stored_board", lambda *a, **k: _board())
    monkeypatch.setattr(wl, "_prev_scores", lambda run: ({}, None))
    store = {"u-1": ["aave"]}
    view = lambda uid: {"limit": 50, "alerts": True, "tokens": [{"token": t} for t in store[uid]]}
    monkeypatch.setattr(wl, "get_list", view)
    monkeypatch.setattr(wl, "add", lambda uid, t: (store[uid].append(t), view(uid))[1])
    monkeypatch.setattr(wl, "remove", lambda uid, t: (store[uid].remove(t), view(uid))[1])
    got = anon_api.get("/api/me/watchlist").json()
    assert got["alerts"] and [t["id"] for t in got["tokens"]] == ["aave"]
    assert anon_api.post("/api/me/watchlist", params={"token": "UNI"}).json()["added"] == "uniswap"
    assert store["u-1"] == ["aave", "uniswap"]
    assert anon_api.delete("/api/me/watchlist/aave").status_code == 200 and store["u-1"] == ["uniswap"]


def test_mcp_watchlist_needs_a_key(monkeypatch):
    from dyor import mcp_server

    monkeypatch.setattr(mcp_server, "_http_request", lambda: None)   # stdio: no account
    assert "API key" in mcp_server.get_watchlist()["error"]
    assert "API key" in mcp_server.watch_token("aave")["error"]


def test_internal_resolve_needs_the_secret_and_loopback(monkeypatch):
    from dyor.api.app import app
    import dyor.api.app as appmod
    from dyor.config import get_settings

    monkeypatch.setattr(appmod, "_stored_board", lambda *a, **k: _board())
    monkeypatch.setattr(get_settings(), "internal_secret", "s3cret")
    c = TestClient(app)
    assert c.get("/internal/resolve", params={"q": "UNI"}).status_code == 404
    assert c.get("/internal/resolve", params={"q": "UNI"}, headers={"x-internal-secret": "s3cret", "x-forwarded-for": "1.2.3.4"}).status_code == 404
    assert c.get("/internal/resolve", params={"q": "UNI"}, headers={"x-internal-secret": "s3cret"}).json()["id"] == "uniswap"
