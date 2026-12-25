import pytest

from dyor.scoring import gate


@pytest.fixture
def cfg(sample_config):
    return sample_config


def test_clean_token_passes(cfg):
    rec = {
        "contract_verified": True, "team_anonymous": False, "audited": True,
        "fdv_mcap_ratio": 1.3, "days_since_last_commit": 3,
        "drawdown_from_ath_pct": 20.0, "daily_volume_usd": 5.0e8,
    }
    result = gate.evaluate(rec, cfg)
    assert result.flags == []
    assert result.cap is None
    assert result.apply(0.9) == 0.9


def test_unverified_contract_zeroes(cfg):
    result = gate.evaluate({"contract_verified": False}, cfg)
    assert "unverified_contract" in result.flags
    assert result.zeroed
    assert result.apply(0.95) == 0.0


def test_extreme_fdv_mcap_caps(cfg):
    result = gate.evaluate({"fdv_mcap_ratio": 14.0}, cfg)
    assert "extreme_fdv_mcap" in result.flags
    assert result.apply(0.9) == pytest.approx(0.40)


def test_dead_token_any_one_criterion(cfg):
    # stale repo alone trips it
    assert "dead_token" in gate.evaluate({"days_since_last_commit": 400}, cfg).flags
    # near-zero volume alone trips it
    assert "dead_token" in gate.evaluate({"daily_volume_usd": 50.0}, cfg).flags
    # price drawdown alone must NOT trip it (price action, not project death)
    assert "dead_token" not in gate.evaluate({"drawdown_from_ath_pct": 99.7}, cfg).flags


def test_dead_token_stale_github_org_overruled_by_santiment_dev_activity(cfg):
    # GitHub: no push in 400 days on the org we found; Santiment: commits this
    # month on the project's curated repos → the org is stale (solana-labs →
    # anza-xyz), the project is not dead.
    alive = {"days_since_last_commit": 400, "dev_activity_events": 6758.0}
    assert "dead_token" not in gate.evaluate(alive, cfg).flags
    # zero events, or no Santiment data at all: the GitHub signal stands
    assert "dead_token" in gate.evaluate({"days_since_last_commit": 400, "dev_activity_events": 0.0}, cfg).flags
    assert "dead_token" in gate.evaluate({"days_since_last_commit": 400, "dev_activity_events": None}, cfg).flags
    # corroboration never rescues the no-volume criterion
    assert "dead_token" in gate.evaluate({**alive, "daily_volume_usd": 10.0}, cfg).flags


def test_strictest_cap_wins(cfg):
    # anonymous (cap 0.40) + unverified (zero) → strictest (0.0) wins
    rec = {"team_anonymous": True, "contract_verified": False}
    result = gate.evaluate(rec, cfg)
    assert result.apply(1.0) == 0.0


def test_missing_data_does_not_trip(cfg):
    # absent fields should not raise or flag
    result = gate.evaluate({}, cfg)
    assert result.flags == []
    assert result.cap is None


def test_rule_activity_flags_open_data_reality(cfg):
    act = gate.rule_activity(cfg)
    assert set(act) == set(cfg["gating"]["rules"])
    assert {n for n, r in act.items() if r["active_on_open_data"]} == {"extreme_fdv_mcap", "dead_token", "no_audit",
                                                                   "unverified_contract", "honeypot", "supply_control"}


def test_scoring_with_gates_switched_off_keeps_flags_but_not_the_cap(sample_config):
    from dyor.api.serialize import score_to_dict
    from dyor.pipeline import score_universe

    recs = [{"token": "a", "_class": "defi", "fdv_mcap_ratio": 50.0, "float_ratio": 0.9, "mc_tvl": 2.0,
             "price_to_fees": 10.0, "watchlist_users": 1000},
            {"token": "b", "_class": "defi", "fdv_mcap_ratio": 1.2, "float_ratio": 0.5, "mc_tvl": 9.0,
             "price_to_fees": 90.0, "watchlist_users": 10}]
    on = {r.token: r for r in score_universe(recs, sample_config, reference_anchored=False)}
    off = {r.token: r for r in score_universe(recs, sample_config, reference_anchored=False, apply_gates=False)}
    assert "extreme_fdv_mcap" in on["a"].flags and on["a"].gate_cap is not None and on["a"].gates_applied
    assert off["a"].flags == on["a"].flags                 # still reported, as evidence
    assert off["a"].gate_cap is None and not off["a"].gates_applied
    assert off["a"].final_score == off["a"].raw_score == on["a"].raw_score
    d = score_to_dict(on["a"])
    assert d["gates_applied"] is True and d["raw_tier"] and d["raw_score"] >= d["final_score"]
