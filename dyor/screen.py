"""Programmatic screening — filter a scored universe by criteria.

Lets an agent (or the CLI/API) ask "DeFi, tier B+, real-yield > 4.5%, no unlock
overhang, verified contract" instead of eyeballing the screener. Pure on top of
the scored records, so it's testable offline.
"""

from __future__ import annotations

from typing import Any

from dyor.pipeline import score_universe
from dyor.scoring.composite import display

_TIER_RANK = {"A": 0, "B": 1, "C": 2, "D": 3}


def screen(
    records: list[dict],
    config: dict | None = None,
    *,
    asset_class: str | None = None,
    min_tier: str | None = None,      # e.g. "B" → A or B
    min_score: float | None = None,       # on the 0–100 display scale
    min_coverage: float | None = None,    # percent, 0–100
    no_flags: bool = False,
    feature_min: dict[str, float] | None = None,   # {"real_yield": 0.045}
    feature_max: dict[str, float] | None = None,   # {"fdv_mcap_ratio": 3}
    peer_groups: bool = False,
    limit: int | None = None,
    apply_gates: bool = True,
) -> list[dict[str, Any]]:
    """Score `records` and return those passing every criterion, ranked high→low.
    `min_score` / `min_coverage` are on the 0–100 scale the results use."""
    by_token = {r.get("token"): r for r in records}
    results = score_universe(records, config, peer_groups=peer_groups, apply_gates=apply_gates)
    max_tier_rank = _TIER_RANK.get((min_tier or "").strip()[:1], 99)

    out: list[dict[str, Any]] = []
    for r in results:
        rec = by_token.get(r.token, {})
        if asset_class and rec.get("_class") != asset_class:
            continue
        if min_tier and _TIER_RANK.get(r.tier.strip()[:1], 99) > max_tier_rank:
            continue
        if min_score is not None and (display(r.final_score) is None or display(r.final_score) < min_score):
            continue
        if min_coverage is not None and (display(r.coverage) is None or display(r.coverage) < min_coverage):
            continue
        if no_flags and r.flags:
            continue
        if feature_min and any(
            rec.get(f) is None or rec.get(f) < v for f, v in feature_min.items()):
            continue
        if feature_max and any(
            rec.get(f) is None or rec.get(f) > v for f, v in feature_max.items()):
            continue
        out.append({
            "token": r.token,
            "class": rec.get("_class"),
            "score": display(r.final_score),
            "tier": r.tier,
            "coverage": display(r.coverage, 0),
            "confidence": r.confidence,
            "flags": list(r.flags),
        })
    return out[:limit] if limit else out
