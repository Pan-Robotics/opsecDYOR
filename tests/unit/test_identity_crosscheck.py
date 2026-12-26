"""Cross-source identity: one coin, the same coin in every source (2026-12-26).

The ARROW case: CoinGecko has four coins with that ticker. DYOR used to pick by
market-cap rank alone and landed on Arrow Air (a $2.7M cap that trades $708 a
day, unknown to DefiLlama) instead of Arrow Finance (DefiLlama protocol on the
same Robinhood Chain contract), so DefiLlama showed "off".
"""
import pytest

from dyor.ingestion.santiment import resolve_slug_map
from dyor.resolve import rank_candidates, search_candidates, weight
from dyor.universe import _dl_address, defillama_index, match_defillama

ARROW_SEARCH = [
    {"id": "arrow-air", "symbol": "ARROW", "name": "Arrow Air", "market_cap_rank": 1830, "thumb": "a.png"},
    {"id": "arrow-2", "symbol": "ARROW", "name": "Arrow", "market_cap_rank": 2615, "thumb": "b.png"},
    {"id": "arrow-3", "symbol": "ARROW", "name": "Arrow", "market_cap_rank": 8102},
    {"id": "arrows", "symbol": "ARROWS", "name": "ARROWS", "market_cap_rank": 11665},
]
ARROW_MARKETS = {
    "arrow-air": {"id": "arrow-air", "market_cap": 2_746_954, "total_volume": 708},
    "arrow-2": {"id": "arrow-2", "market_cap": 1_036_045, "total_volume": 18_540},
    "arrow-3": {"id": "arrow-3", "market_cap": 22_400, "total_volume": 25},
}
ROBIN = "0xf2915d1e3c1b0c769d0c756ec43f1c1f6c99cd03"


def test_weight_needs_both_cap_and_trading():
    assert weight({"market_cap": 1e9, "total_volume": 0}, False) == 0
    assert weight({"market_cap": 100, "total_volume": 100}, True) == 200
    assert weight(None, True) == 0


def test_arrow_defaults_to_the_best_market_cap_rank():
    best, rest, why = rank_candidates(ARROW_SEARCH, "ARROW", ARROW_MARKETS, {"arrow-2"}.__contains__)
    assert best["id"] == "arrow-air"                              # rank 1830, as CoinGecko and DefiLlama show
    assert [c["id"] for c in rest] == ["arrow-2", "arrow-3"]      # ARROWS is not an exact match
    assert "market cap" in why


def test_rank_falls_back_to_market_cap_rank_without_market_data():
    assert rank_candidates(ARROW_SEARCH, "ARROW", {})[0]["id"] == "arrow-air"


def test_a_typed_coingecko_id_wins_outright():
    best, rest, why = rank_candidates(ARROW_SEARCH, "arrow-3", ARROW_MARKETS)
    assert best["id"] == "arrow-3"
    # an id that is also other coins' ticker is just one candidate among them
    coins = ARROW_SEARCH + [{"id": "arrow", "symbol": "ARW", "name": "Arrow Protocol", "market_cap_rank": 9999}]
    best, rest, why = rank_candidates(coins, "arrow", ARROW_MARKETS)
    assert best["id"] == "arrow-air"
    assert "CoinGecko id" in rank_candidates(
        [{"id": "arrow-2", "symbol": "ARROW", "name": "Arrow"}, {"id": "y", "symbol": "Z", "name": "arrow-2"}],
        "arrow-2", ARROW_MARKETS)[2]


class _CG:
    def __init__(self):
        self.market_calls = 0

    def search(self, q):
        return {"coins": ARROW_SEARCH}

    def markets(self, ids):
        self.market_calls += 1
        return [ARROW_MARKETS[i] for i in ids if i in ARROW_MARKETS]


def test_search_candidates_lists_every_exact_match_best_first(sample_config):
    cg = _CG()
    r = search_candidates("ARROW", sample_config, client=cg, corroborated={"arrow-2"}.__contains__)
    assert r["ambiguous"] is True and cg.market_calls == 1
    ids = [c["id"] for c in r["candidates"]]
    assert ids == ["arrow-air", "arrow-2", "arrow-3"]
    top, second = r["candidates"][0], r["candidates"][1]
    assert top["best"] and not top["corroborated"] and top["thumb"] == "a.png"
    assert not second["best"] and second["corroborated"] and second["volume_24h"] == 18_540


def test_search_candidates_skips_addresses(sample_config):
    r = search_candidates("0x7Fc66500c84A76Ad7e9c93437bFc5Ac33E2DDaE9", sample_config, client=_CG())
    assert r == {"query": "0x7Fc66500c84A76Ad7e9c93437bFc5Ac33E2DDaE9", "kind": "address",
                 "ambiguous": False, "why": "", "candidates": []}


# --- DefiLlama ---------------------------------------------------------------

def test_dl_address_forms():
    assert _dl_address("robinhood:0xF2915d1e3C1B0c769d0c756Ec43F1c1f6c99cD03") == ROBIN
    assert _dl_address("0xF2915d1e3C1B0c769d0c756Ec43F1c1f6c99cD03") == ROBIN
    assert _dl_address("solana:EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v") == "EPjFWdd5AufqSSqeM2qN1xzybapC8G4wEGGkZwyTDt1v"
    for junk in (None, "-", "", "coingecko:arrow", "0x123"):
        assert _dl_address(junk) is None


PROTOCOLS = [
    {"slug": "arrow-finance", "name": "Arrow Finance", "symbol": "ARROW", "gecko_id": "arrow-2",
     "category": "CDP", "tvl": 210_000, "address": f"robinhood:{ROBIN}"},
    {"slug": "receipt-vault", "name": "Receipt Vault", "symbol": "RCPT", "gecko_id": None,
     "category": "Yield", "tvl": 9e6, "address": "0x1111111111111111111111111111111111111111"},
    {"slug": "plain", "name": "Plain", "symbol": "PLN", "gecko_id": None,
     "category": "Dexs", "tvl": 1e6, "address": "base:0x2222222222222222222222222222222222222222"},
    {"slug": "clash-a", "name": "A", "symbol": "CLS", "gecko_id": None, "category": "Dexs", "tvl": 5,
     "address": "0x3333333333333333333333333333333333333333"},
    {"slug": "clash-b", "name": "B", "symbol": "CLS", "gecko_id": None, "category": "Yield", "tvl": 6,
     "address": "0x3333333333333333333333333333333333333333"},
]


def test_defillama_gecko_id_confirmed_by_contract():
    idx = defillama_index(PROTOCOLS)
    row, how = match_defillama("arrow-2", {"robinhood": ROBIN}, idx, "arrow")
    assert row["slug"] == "arrow-finance" and how == "gecko_id+contract"
    row, how = match_defillama("arrow-2", {"ethereum": "0x" + "9" * 40}, idx, "arrow")
    assert row["slug"] == "arrow-finance" and how == "gecko_id (contract differs)"


def test_defillama_contract_alone_needs_the_same_ticker():
    idx = defillama_index(PROTOCOLS)
    row, how = match_defillama("plain-token", {"base": "0x2222222222222222222222222222222222222222"}, idx, "pln")
    assert row["slug"] == "plain" and how == "contract"
    # a receipt token's protocol does not become the coin's protocol
    assert match_defillama("some-coin", {"ethereum": "0x1111111111111111111111111111111111111111"}, idx, "abc") == (None, None)
    assert match_defillama("plain-token", {"base": "0x2222222222222222222222222222222222222222"}, idx, None) == (None, None)


def test_defillama_contract_shared_by_unrelated_protocols_identifies_neither():
    idx = defillama_index(PROTOCOLS)
    assert "0x3333333333333333333333333333333333333333" not in idx["by_address"]


def test_defillama_contract_never_overrides_another_coins_gecko_id():
    rows = [{"slug": "x", "symbol": "XX", "gecko_id": "other-coin", "category": "Dexs", "tvl": 1,
             "address": "0x4444444444444444444444444444444444444444"}]
    idx = defillama_index(rows)
    assert match_defillama("my-coin", {"ethereum": "0x4444444444444444444444444444444444444444"}, idx, "xx") == (None, None)


# --- Santiment ----------------------------------------------------------------

def test_santiment_slug_equal_to_gecko_id_but_another_contract_is_refused():
    projects = [{"slug": "arrow", "ticker": "ARW", "name": "Arrow Protocol", "mainContractAddress": "0xabc"},
                {"slug": "arrow-finance", "ticker": "ARROW", "name": "Arrow", "mainContractAddress": ROBIN}]
    coins = {"arrow": {"name": "Arrow", "symbol": "arrow", "platforms": {"solana": "So1aNaMint"}},
             "arrow-2": {"name": "Arrow", "symbol": "arrow", "platforms": {"robinhood": ROBIN}}}
    m = resolve_slug_map(projects, coins, list(coins))
    assert m["arrow-2"] == "arrow-finance"          # contract
    assert m.get("arrow") != "arrow"                # same id, different ticker and contract: refused
    assert m.get("arrow") != "arrow-finance"        # name matches, contract contradicts: refused


# --- CryptoRank ---------------------------------------------------------------

@pytest.fixture
def cr(monkeypatch, sample_config):
    from dyor.ingestion.cryptorank import CryptoRankClient

    cl = CryptoRankClient(sample_config, use_cache=False)
    cl._rows = [{"id": 1, "slug": "arrow-2", "symbol": "ARW2", "name": "Arrow Two"},
                {"id": 2, "slug": "arrow-finance", "symbol": "ARROW", "name": "Arrow"},
                {"id": 3, "slug": "aave", "symbol": "AAVE", "name": "Aave"}]
    cl._id_map = {r["slug"]: r["id"] for r in cl._rows}
    yield cl
    cl.close()


def test_cryptorank_slug_must_carry_the_coins_ticker(cr):
    assert cr.pick_id("aave", "aave", "Aave") == 3
    assert cr.pick_id("arrow-2", "ARROW", "Arrow") == 2          # the slug is another coin; ticker+name finds it
    with pytest.raises(LookupError, match="not ARROW"):
        cr.pick_id("arrow-2", "ARROW", "Something Else")
    with pytest.raises(LookupError, match="not found"):
        cr.pick_id("nope", "NOPE", "Nope")


def test_a_dominant_coin_skips_the_picker(sample_config):
    class CG(_CG):
        def search(self, q):
            return {"coins": [{"id": "bitcoin", "symbol": "BTC", "name": "Bitcoin", "market_cap_rank": 1},
                              {"id": "hpos", "symbol": "BITCOIN", "name": "HPOS10I", "market_cap_rank": 900}]}

        def markets(self, ids):
            return [{"id": "bitcoin", "market_cap": 1.7e12, "total_volume": 3e10},
                    {"id": "hpos", "market_cap": 2e8, "total_volume": 4e6}]

    r = search_candidates("bitcoin", sample_config, client=CG())
    assert r["ambiguous"] is False and r["candidates"][0]["id"] == "bitcoin" and len(r["candidates"]) == 2


# --- DefiLlama token level (a token page with no protocol page) -----------------

from dyor.ingestion.defillama import pool_index, token_detail, token_keys  # noqa: E402

AIR = "0x736609d310b5f925531b5ad895925cb0586f6241"


def test_token_keys_map_platforms_to_llama_chains():
    assert token_keys("arrow-air", {"ethereum": AIR}) == [f"ethereum:{AIR}", "coingecko:arrow-air"]
    assert token_keys("x", {"avalanche": "0xab", "unknown-chain": "0xcd"}) == ["avax:0xab", "coingecko:x"]


POOLS = [
    {"project": "uniswap-v4", "exposure": "multi", "tvlUsd": 82_287, "underlyingTokens": [AIR.upper().replace("0X", "0x"), "0xA0b8"]},
    {"project": "rubicon", "exposure": "multi", "tvlUsd": 11_172, "underlyingTokens": [AIR, "0x0000000000000000000000000000000000000000"]},
    {"project": "aave-v3", "exposure": "single", "tvlUsd": 9e9, "underlyingTokens": [AIR]},     # a deposit, not exit liquidity
    {"project": "dead", "exposure": "multi", "tvlUsd": 0, "underlyingTokens": [AIR]},
]


def test_pool_index_counts_dex_pools_only():
    idx = pool_index(POOLS)
    assert idx[AIR]["pools"] == 2 and round(idx[AIR]["tvl_usd"]) == 93_459
    assert idx[AIR]["projects"] == ["uniswap-v4", "rubicon"]
    assert "0x0000000000000000000000000000000000000000" not in idx


def test_token_detail_confirms_the_contract_by_price():
    prices = {f"ethereum:{AIR}": {"price": 0.1096, "confidence": 0.99, "symbol": "ARROW"},
              "coingecko:arrow-air": {"price": 0.1096}}
    d = token_detail("arrow-air", {"ethereum": AIR}, prices, pool_index(POOLS), 0.11)
    assert d["confirmed"] and d["contract"] == f"ethereum:{AIR}" and d["pools"] == 2
    off = token_detail("arrow-air", {"ethereum": AIR}, prices, {}, 0.40)
    assert off["confirmed"] is False and off["price_gap"] > 0.7
    shaky = token_detail("arrow-air", {"ethereum": AIR}, {f"ethereum:{AIR}": {"price": 0.11, "confidence": 0.3}}, {}, 0.11)
    assert shaky["confirmed"] is False
    assert token_detail("nothing", {"ethereum": "0x" + "1" * 40}, {}, {}, 1.0) is None
    by_id = token_detail("native", {}, {"coingecko:native": {"price": 5.0}}, {}, 5.0)
    assert by_id["contract"] is None and by_id["confirmed"] is False and by_id["price"] == 5.0
