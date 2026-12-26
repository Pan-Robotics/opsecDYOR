"""JSON serializers — turn dataclasses/records into plain dicts for the API."""

from __future__ import annotations

import math
from typing import Any

from dyor.classes import FEATURE_DIRECTION, class_profile
from dyor.explain import explain
from dyor.scoring.composite import SCORE_SCALE, ScoreResult, display, to_tier


def _num(x: Any) -> float | None:
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return None
    return round(x, 4) if isinstance(x, float) else x


def chart_summary(prices: list[list[float]], max_points: int = 150) -> dict[str, Any]:
    """Downsample a [[ms, price], ...] series and compute the period change.

    Always keeps the last point so the latest price is exact.
    """
    pts = [[p[0], p[1]] for p in (prices or []) if p and len(p) >= 2]
    if len(pts) > max_points:
        step = max(1, len(pts) // max_points)
        sampled = pts[::step]
        if sampled[-1] is not pts[-1]:
            sampled.append(pts[-1])
        pts = sampled
    first = pts[0][1] if pts else None
    last = pts[-1][1] if pts else None
    change = ((last - first) / first * 100) if (first not in (None, 0)) else None
    return {
        "prices": pts,
        "first": first,
        "last": last,
        "change_pct": round(change, 2) if change is not None else None,
    }


def score_to_dict(sr: ScoreResult) -> dict[str, Any]:
    """Scores on the 0–100 display scale (`scale` says so); `coverage` and
    `tier_stability` are percentages. The engine's [0, 1] values never leave
    the process."""
    return {
        "token": sr.token,
        "raw_score": display(sr.raw_score),
        "final_score": display(sr.final_score),
        "scale": SCORE_SCALE,
        "tier": sr.tier,
        # The hard disqualifiers: `gates_applied` says whether they capped this
        # score; `raw_score` / `raw_tier` are the score with no gate at all, so
        # a client can switch views without asking for a re-score.
        "gates_applied": sr.gates_applied,
        "raw_tier": to_tier(sr.raw_score),
        "coverage": display(sr.coverage, 0),
        "features_present": sr.features_present,
        "features_total": sr.features_total,
        "tier_stability": display(sr.tier_stability, 0),
        "confidence": sr.confidence,
        "flags": list(sr.flags),
        "advisories": list(sr.advisories),
        "domain_scores": {k: display(v) for k, v in sr.domain_scores.items()},
    }


def class_to_dict(name: str | None) -> dict[str, Any]:
    p = class_profile(name)
    return {"name": p.name, "label": p.label, "description": p.description,
            "domains": list(p.feature_spec.keys()),
            # THIS class's domain weights (the methodology's `weights` are the
            # DeFi/general default — an L1 puts 18% on fundamentals, not 30%)
            "weights": {d: round(w, 4) for d, w in p.weights.items()},
            "required_domains": sorted(p.required_domains)}


def analysis_summary(res, score: dict[str, Any], record: dict[str, Any],
                     explain_d: dict[str, Any] | None) -> str:
    """One paragraph a reader (or an agent writing prose) can quote verbatim:
    class, score/100, tier, every domain with ITS weight, coverage, flags and
    data caveats — with the scale spelled out. Written after an agent multiplied
    the already-0–100 domain scores by 100 and cited the DeFi default weights
    for an L1 (2026-09-30)."""
    r = res.resolved
    cls = record.get("class") or {}
    head = f"{r.name} ({r.symbol}), {cls.get('label', 'token')}: score {score['final_score']}/100, tier {score['tier']}"
    if res.rank:
        head += f", rank #{res.rank} of {res.peer_count + 1} same-class peers"
    parts = [head + "."]
    if explain_d and explain_d.get("domains"):
        doms = []
        for d in explain_d["domains"]:
            w = round((d.get("weight") or 0) * 100)
            if d.get("score") is None:
                doms.append(f"{d['label'].lower()} no data (its {w}% weight redistributed)")
            else:
                doms.append(f"{d['label'].lower()} {d['score']}/100 (weight {w}%)")
        parts.append("Domains, 0 to 100, with each one's weight in this class's composite: " + ", ".join(doms) + ".")
    cov = score.get("coverage")
    parts.append(f"Data coverage {score.get('features_present')}/{score.get('features_total')} features"
                 + (f" ({round(cov)}%)" if cov is not None else "")
                 + f", confidence {score.get('confidence')}"
                 + (f", {round(score['tier_stability'])}% tier-stable" if score.get("tier_stability") is not None else "") + ".")
    if score.get("gates_applied", True):
        parts.append("Gate flags: " + (", ".join(score["flags"]) if score.get("flags") else "none") + ".")
    else:
        parts.append("Hard disqualifiers switched OFF for this score (final = raw); rules that would have tripped: "
                     + (", ".join(score["flags"]) if score.get("flags") else "none") + ".")
    feeds = record.get("feeds") or {}
    bad = [f"{k} {v}" for k, v in feeds.items() if v in ("error", "stale")]
    if bad:
        parts.append("Data caveat: " + ", ".join(bad) + " (see advisories).")
    if score.get("advisories"):
        parts.append("Advisories: " + " | ".join(score["advisories"]) + ".")
    parts.append("All figures are already on a 0 to 100 scale; do not rescale.")
    return " ".join(parts)


def record_to_dict(rec: dict | None) -> dict[str, Any]:
    rec = rec or {}
    return {
        "features": {f: _num(rec.get(f)) for f in FEATURE_DIRECTION if rec.get(f) is not None},
        "market": rec.get("_market"),
        "categories": rec.get("_categories"),
        "feeds": rec.get("_feeds"),
        "matched": rec.get("_matched"),           # feed → how that source was tied to this coin
        "sources": rec.get("_sources"),            # feed → that source's page for this token
        "stale": rec.get("_stale"),                # feed → date of the stored values carried forward
        "github_account": rec.get("_github_account"),
        "contract_verified": rec.get("contract_verified"),
        "audited": rec.get("audited"),
        "vc": {"num_backers": rec.get("num_vc_backers"),
               "had_public_sale": rec.get("had_public_sale")},
        "class": class_to_dict(rec.get("_class")),
    }


def resolved_to_dict(rt) -> dict[str, Any]:
    return {
        "name": rt.name, "symbol": rt.symbol, "gecko_id": rt.gecko_id,
        "matched_by": rt.matched_by, "market_cap_rank": rt.market_cap_rank,
        "chains": rt.chains, "platforms": rt.platforms,
        "explorers": rt.explorer_links(), "coingecko_url": rt.coingecko_url,
        "links": rt.links,
        # other coins the query named exactly (same ticker or name), best first
        "alternatives": list(getattr(rt, "alternatives", ()) or ()),
        "why": getattr(rt, "why", "") or "",
    }


def analyze_to_dict(res) -> dict[str, Any]:
    score = None if res.result is None else score_to_dict(res.result)
    record = record_to_dict(res.record)
    explain_d = explain(res.record, res.result)
    return {
        "query": res.query,
        "scale": SCORE_SCALE,  # every score / domain score / percentile below is 0–100
        "summary": (analysis_summary(res, score, record, explain_d)
                    if (score is not None and res.resolved is not None) else None),
        "resolved": None if res.resolved is None else resolved_to_dict(res.resolved),
        "score": score,
        "record": record,
        # the working: inputs → formula → value → percentile → weight → composite → gate → tier
        "explain": explain_d,
        "peer_count": res.peer_count,
        "rank": res.rank,
        "on_board": bool(getattr(res, "on_board", False)),  # → a permanent /token/<id> page exists
        "peers": [score_to_dict(r) for r in res.all_results],
        "errors": res.errors,
        "ok": res.ok,
    }


class _Resolved:
    """Minimal identity for a token known only from the stored board."""

    def __init__(self, gecko_id: str, name: str | None, symbol: str | None, image: str | None = None):
        self.gecko_id = gecko_id
        self.name = name or gecko_id
        self.symbol = (symbol or "").upper()
        self.image = image
        self.matched_by = "stored"
        self.market_cap_rank = None
        self.chains: list[str] = []
        self.platforms: dict[str, str] = {}
        self.coingecko_url = f"https://www.coingecko.com/en/coins/{gecko_id}"
        self.links: dict[str, Any] = {}

    def explorer_links(self) -> dict[str, str]:
        return {}


class _StoredRes:
    """Duck-types AnalyzeResult for the serializers (a board row, not a live collect)."""

    def __init__(self, record, result, resolved, ranked, rank):
        self.query = record.get("token")
        self.record = record
        self.result = result
        self.resolved = resolved
        self.all_results = ranked
        self.rank = rank
        self.peer_count = max(len(ranked) - 1, 0)
        self.errors: list = []
        self.ok = result is not None
        self.on_board = True


def stored_analysis_to_dict(record: dict[str, Any], result: ScoreResult, same_class: list[ScoreResult],
                            *, run_id: str | None, collected_at: Any, identity: dict[str, Any] | None = None,
                            peer_limit: int = 12) -> dict[str, Any]:
    """The analyze payload for a token on the stored board — what the server-
    rendered /token/<id> page, its Open Graph image and the sitemap read. No
    live collection: the board is scored once per request set and cached."""
    m = record.get("_market") or {}
    ident = identity or {}
    resolved = _Resolved(record["token"], ident.get("name") or m.get("name"),
                         ident.get("symbol") or m.get("symbol"), ident.get("image") or m.get("image"))
    ranked = sorted(same_class, key=lambda r: (r.final_score != r.final_score, -(r.final_score if r.final_score == r.final_score else 0)))
    rank = next((i + 1 for i, r in enumerate(ranked) if r.token == record["token"]), None)
    res = _StoredRes(record, result, resolved, ranked, rank)
    d = analyze_to_dict(res)
    d["resolved"]["image"] = resolved.image
    d["peers"] = d["peers"][:peer_limit]
    d["source"] = {"kind": "stored", "run_id": run_id,
                   "collected_at": collected_at.isoformat() if hasattr(collected_at, "isoformat") else collected_at}
    return d
