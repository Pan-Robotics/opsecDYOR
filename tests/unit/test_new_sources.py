"""The keyless secondary feeds added 2026-12-25 (GoPlus, DefiLlama unlock
datasets, Coin Metrics, growthepie, DexScreener) and the watchlist trend.
Parsers are pure, so these run offline on hand-built payloads."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from dyor import feeds
from dyor.collect import growth_from_values, pick_platform
from dyor.explain import feature_working
from dyor.history_features import add_watchlist_growth, apply_watchlist_growth, watchlist_baselines
from dyor.ingestion import coinmetrics as cm
from dyor.ingestion import dexscreener as dx
from dyor.ingestion import goplus as gp
from dyor.ingestion import llama_unlocks as lu
from dyor.ingestion.goplus import GOPLUS_CHAINS
from dyor.scoring.gate import evaluate
from dyor.store import db


# --- GoPlus ----------------------------------------------------------------------

def test_goplus_holder_shares_are_percent_largest_first():
    entry = {"holders": [{"percent": "0.05"}, {"percent": "0.30"}, {"percent": ""}, {"percent": 0.1}]}
    assert gp.top_holder_shares(entry) == pytest.approx([30.0, 10.0, 5.0])
    assert gp.top_holder_shares({"holders": []}) is None and gp.top_holder_shares(None) is None


def test_goplus_evm_summary_and_flags():
    entry = {"is_open_source": "1", "is_proxy": "0", "is_honeypot": "0", "cannot_sell_all": "0",
             "sell_tax": "0.02", "buy_tax": "0", "is_mintable": "1",
             "owner_address": "0x000000000000000000000000000000000000dead", "hidden_owner": "0",
             "can_take_back_ownership": "0", "holder_count": "1200"}
    sec = gp.security_summary(entry, "1")
    assert sec["open_source"] is True and sec["owner_can_mint"] is False   # dead owner cannot mint
    assert gp.is_honeypot(sec) is False and gp.supply_control(sec) is False
    live = gp.security_summary({**entry, "owner_address": "0xabc", "sell_tax": "0.9"}, "1")
    assert live["owner_can_mint"] is True and gp.supply_control(live) is True
    assert gp.is_honeypot(live) is True                                     # 90% sell tax
    assert gp.is_honeypot(gp.security_summary({"is_open_source": ""}, "1")) is None   # nothing known


def test_goplus_solana_authorities():
    sec = gp.security_summary({"mintable": {"status": "0"}, "freezable": {"status": "1"},
                               "holder_count": "50000"}, "solana")
    assert sec["mint_authority"] is False and sec["freeze_authority"] is True
    assert gp.supply_control(sec) is True and gp.is_honeypot(sec) is None
    assert GOPLUS_CHAINS["solana"] == "solana" and GOPLUS_CHAINS["ethereum"] == "1"


# --- platform choice -------------------------------------------------------------

def test_pick_platform_prefers_the_native_chain():
    plats = {"ethereum": "0xwrapped", "solana": "So1Mint"}
    assert pick_platform(plats, "solana", GOPLUS_CHAINS) == ("solana", "So1Mint")
    assert pick_platform(plats, None, GOPLUS_CHAINS)[0] == "ethereum"
    assert pick_platform({"sui": "0x2::x"}, "sui", GOPLUS_CHAINS) is None
    assert pick_platform({}, None, GOPLUS_CHAINS) is None


# --- DefiLlama unlocks -----------------------------------------------------------

NOW = 1_800_000_000.0
DAY = 86400.0


def _schedule():
    return {
        "supplyMetrics": {"maxSupply": 1000.0},
        "categories": {"insiders": ["Team"], "farming": ["Rewards"]},
        "documentedData": {"data": [
            {"label": "Team", "data": [{"timestamp": NOW - 100 * DAY, "unlocked": 0.0},
                                       {"timestamp": NOW - DAY, "unlocked": 100.0},
                                       {"timestamp": NOW + 10 * DAY, "unlocked": 150.0},
                                       {"timestamp": NOW + 400 * DAY, "unlocked": 400.0}]},
            {"label": "Rewards", "data": [{"timestamp": NOW, "unlocked": 0.0},
                                          {"timestamp": NOW + 900 * DAY, "unlocked": 500.0}]},
        ]},
    }


def test_unlock_summary_counts_vesting_not_emissions():
    s = lu.unlock_summary(_schedule(), now=NOW)
    assert s["max_supply"] == 1000.0
    assert s["locked"] == pytest.approx(300.0)               # Team 400 final − 100 now; Rewards ignored
    assert s["unlock_next_tokens"] == pytest.approx(50.0)    # the +10-day cliff
    assert lu.overhang_from_summary(s) == pytest.approx(0.30)


def test_unlock_summary_edge_cases():
    assert lu.unlock_summary(None) is None
    assert lu.unlock_summary({"supplyMetrics": {}}, now=NOW) is None             # no max supply
    only_emissions = {**_schedule(), "categories": {"farming": ["Team", "Rewards"]}}
    s = lu.unlock_summary(only_emissions, now=NOW)
    assert s["locked"] == 0.0 and lu.overhang_from_summary(s) == 0.0


# --- Coin Metrics ----------------------------------------------------------------

def _cm_rows(days: int, start_supply: float, daily: float):
    t0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
    return [{"time": (t0 + timedelta(days=i)).strftime("%Y-%m-%dT00:00:00.000000000Z"),
             "SplyCur": str(start_supply + i * daily), "AdrActCnt": str(1000 + i)} for i in range(days)]


def test_inflation_detail_annual_and_annualised():
    d = cm.inflation_detail(_cm_rows(400, 1000.0, 0.1))
    assert d["days"] == 365 and d["rate"] == pytest.approx(36.5 / (1000.0 + 34 * 0.1), rel=1e-3)
    short = cm.inflation_detail(_cm_rows(200, 1000.0, 0.1))
    assert short["days"] == 199 and short["rate"] > 0
    assert cm.inflation_detail(_cm_rows(100, 1000.0, 0.1)) is None        # under 180 days


def test_activity_feeds_the_same_growth_reduction():
    vals = cm.activity_values(_cm_rows(120, 1.0, 0.0), 90)
    g = growth_from_values(vals, 90, "coinmetrics")
    assert g["source"] == "coinmetrics" and g["n"] == 90 and g["growth"] > 0
    assert growth_from_values([0, 0, 0], 90, "growthepie") is None         # zero baseline


# --- DexScreener -----------------------------------------------------------------

def test_liquidity_counts_pools_holding_the_token():
    pairs = [{"baseToken": {"address": "0xTOK"}, "quoteToken": {"address": "0xweth"}, "liquidity": {"usd": 1000}},
             {"baseToken": {"address": "0xusdc"}, "quoteToken": {"address": "0xtok"}, "liquidity": {"usd": 500.5}},
             {"baseToken": {"address": "0xother"}, "quoteToken": {"address": "0xweth"}, "liquidity": {"usd": 9e9}},
             {"baseToken": {"address": "0xtok"}, "quoteToken": {"address": "0xdai"}, "liquidity": {}}]
    assert dx.liquidity_detail(pairs, "0xtok") == {"liquidity_usd": 1500.5, "pools": 2}
    assert dx.liquidity_detail([], "0xtok") is None


# --- gates -----------------------------------------------------------------------

def test_honeypot_zeroes_and_supply_control_caps_memes_only(sample_config):
    assert evaluate({"honeypot": True}, sample_config).zeroed
    assert evaluate({"honeypot": None}, sample_config).cap is None
    meme = evaluate({"supply_control": True, "_class": "meme"}, sample_config)
    assert "supply_control" in meme.flags and meme.cap == pytest.approx(0.40)
    assert evaluate({"supply_control": True, "_class": "defi"}, sample_config).flags == []


# --- feeds / explain -------------------------------------------------------------

def test_feature_source_keeps_the_primary_feed_and_records_override_it():
    assert feeds.FEATURE_SOURCE["top10_concentration"] == "ethplorer"
    assert feeds.FEATURE_SOURCE["address_growth"] == "santiment"
    assert feeds.FEATURE_SOURCE["unlock_overhang"] == "unlocks"
    assert feeds.FEATURE_SOURCE["inflation_rate"] == "coinmetrics"
    rec = {"_inputs": {"feature_sources": {"top10_concentration": "goplus"}}}
    assert feeds.feature_feed(rec, "top10_concentration") == "goplus"
    assert feeds.feature_feed(rec, "address_growth") == "santiment"


def test_carry_forward_covers_a_secondary_feed():
    stored = {"top10_concentration": 0.4, "_feeds": {"goplus": "ok"}, "_inputs": {"security": {"chain": "solana"}}}
    live = {"top10_concentration": None, "_feeds": {"goplus": "error"}, "_inputs": {}}
    assert feeds.carry_forward(live, stored, "2026-12-20") == ["goplus"]
    assert live["top10_concentration"] == 0.4 and live["_inputs"]["security"] == {"chain": "solana"}


def test_explain_workings_for_new_features():
    ins, f = feature_working("inflation_rate", {"inflation": {"supply_now": 110, "supply_then": 100, "days": 365}})
    assert f.startswith("({supply_now}") and ins[0]["source"] == "coinmetrics"
    ins, f = feature_working("dex_liquidity", {"market_cap": 1e6, "dex_liquidity": {"liquidity_usd": 5e4, "pools": 3}})
    assert f == "{dex_liq} ÷ {market_cap}"
    ins, f = feature_working("unlock_overhang", {"unlock": {"source": "defillama_unlocks", "locked": 3, "max_supply": 10}})
    assert f == "{locked} ÷ {max_supply}" and ins[0]["source"] == "unlocks"
    ins, f = feature_working("address_growth", {"feature_sources": {"address_growth": "growthepie"},
                                                "activity": {"k": 30, "early_mean": 1.0, "late_mean": 2.0,
                                                             "window_days": 90}})
    assert ins[0]["source"] == "growthepie"
    ins, f = feature_working("watchlist_growth", {"watchlist_trend": {"current": 110, "baseline": 100, "days": 28}})
    assert f == "{watch_now} ÷ {watch_then} − 1"


# --- watchlist trend -------------------------------------------------------------

def _insert(con, token, at, watch):
    con.execute("INSERT INTO token_records VALUES (?, ?, ?, ?)",
                ["r" + at.isoformat(), at, token, json.dumps({"token": token, "watchlist_users": watch})])


def test_watchlist_baseline_picks_the_row_nearest_four_weeks():
    con = db.connect(":memory:")
    now = datetime.now(timezone.utc)
    _insert(con, "a", now - timedelta(days=7), 900)     # too recent
    _insert(con, "a", now - timedelta(days=35), 800)
    _insert(con, "a", now - timedelta(days=27), 1000)   # nearest 28
    _insert(con, "b", now - timedelta(days=60), 500)    # too old
    base = watchlist_baselines(con, ["a", "b"], now)
    assert set(base) == {"a"} and base["a"]["baseline"] == 1000.0 and base["a"]["days"] == pytest.approx(27.0)
    recs = [{"token": "a", "watchlist_users": 1100}, {"token": "b", "watchlist_users": 600}]
    assert apply_watchlist_growth(recs, base) == 1
    assert recs[0]["watchlist_growth"] == pytest.approx(0.10)
    assert recs[0]["_inputs"]["watchlist_trend"] == {"current": 1100, "baseline": 1000.0, "days": 27.0}
    assert "watchlist_growth" not in recs[1]


def test_persist_applies_the_watchlist_trend():
    con = db.connect(":memory:")
    _insert(con, "a", datetime.now(timezone.utc) - timedelta(days=28), 1000)
    rec = {"token": "a", "watchlist_users": 1200}
    db.persist_records(con, [rec])
    assert db.latest_records(con)[0]["watchlist_growth"] == pytest.approx(0.20)
    assert add_watchlist_growth(object(), [rec]) == 0               # a broken store never raises


def test_platform_addresses_keep_case_off_evm():
    from dyor.universe import norm_address, platforms_from_coins_list

    assert norm_address(" 0xAbC ") == "0xabc"
    assert norm_address("DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263") == "DezXAZ8z7PnrnRJjz3wXBoRgixCa6xjnB7YaB1pPB263"
    p = platforms_from_coins_list([{"id": "bonk", "platforms": {"solana": "DezX", "ethereum": "0xABC", "x": ""}}])
    assert p == {"bonk": {"solana": "DezX", "ethereum": "0xabc"}}


def test_goplus_throttle_is_retried_and_never_cached(sample_config, monkeypatch):
    from dyor.ingestion.base import BaseClient

    answers = [{"code": 4029, "result": {}}, {"code": 1, "result": {"abc": {"holders": []}}}]
    monkeypatch.setattr(BaseClient, "_request_with_retry", lambda self, u, p: answers.pop(0))
    monkeypatch.setattr(gp.time, "sleep", lambda s: None)
    c = gp.GoPlusClient(sample_config, use_cache=False)
    assert c.token_security("solana", "abc") == {"holders": []}
    monkeypatch.setattr(BaseClient, "_request_with_retry", lambda self, u, p: {"code": 4029, "result": {}})
    with pytest.raises(RuntimeError, match="throttled"):
        c.token_security("solana", "abc")
