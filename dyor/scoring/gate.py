"""Hard disqualifier gating — gate, don't average.

A fatal flaw (unverified contract, anonymous team, no audit, extreme dilution
overhang, or dead-token criteria) must not be offset by a strong factor
elsewhere. Each triggered rule either zeroes the score or caps it at a ceiling;
when several fire, the strictest (lowest) outcome wins.

Each rule is a pure predicate over a token's metric record (a plain dict). A
rule returns True when the flag is *tripped*. Missing data does NOT trip a rule
(we don't punish absence here — surface it upstream instead).
"""

from __future__ import annotations

from dataclasses import dataclass, field

from dyor.config import load_config


@dataclass(frozen=True)
class GateResult:
    """Outcome of applying all disqualifier rules to one token."""

    flags: list[str] = field(default_factory=list)
    cap: float | None = None  # ceiling in [0, 1]; None = no cap

    @property
    def zeroed(self) -> bool:
        return self.cap == 0.0

    def apply(self, raw_score: float) -> float:
        """Clamp a raw [0, 1] score to the gate's ceiling."""
        if self.cap is None:
            return raw_score
        return min(raw_score, self.cap)


# --- Rule predicates -------------------------------------------------------
# Each takes (record, rule_cfg, gating_cfg) and returns True if the flag trips.

def _unverified_contract(rec: dict, _rule: dict, _cfg: dict) -> bool:
    return rec.get("contract_verified") is False


def _anonymous_team(rec: dict, _rule: dict, _cfg: dict) -> bool:
    return rec.get("team_anonymous") is True


def _no_audit(rec: dict, _rule: dict, _cfg: dict) -> bool:
    return rec.get("audited") is False


def _extreme_fdv_mcap(rec: dict, rule: dict, _cfg: dict) -> bool:
    ratio = rec.get("fdv_mcap_ratio")
    if ratio is None:
        return False
    return ratio > rule.get("threshold", 10.0)


def _dead_token(rec: dict, _rule: dict, cfg: dict) -> bool:
    """Any one criterion trips it: stale repo or no volume.

    The stale-repo criterion is GitHub's most recent push across the accounts
    the collector could discover for the token — a proxy only as good as that
    discovery. CoinGecko's repo URLs outlive org migrations (solana-labs →
    anza-xyz), so when Santiment's curated per-project repo set recorded dev
    events in its window the project is demonstrably alive and the GitHub
    signal is treated as a stale org, not as death. No Santiment data means no
    corroboration either way, and the GitHub signal stands.

    Price drawdown from ATH is deliberately NOT a criterion — a deep drawdown
    alone reflects price action, not project death, and must not zero a token.
    """
    crit = cfg.get("dead_token", {})
    days = rec.get("days_since_last_commit")
    if days is not None and days >= crit.get("no_commits_days", 180):
        events = rec.get("dev_activity_events")
        if not (events is not None and events > 0):
            return True
    vol = rec.get("daily_volume_usd")
    return vol is not None and vol < crit.get("min_daily_volume_usd", 1000.0)


def _honeypot(rec: dict, _rule: dict, _cfg: dict) -> bool:
    """GoPlus simulated a sell and it failed, or the sell tax is above 50%."""
    return rec.get("honeypot") is True


def _supply_control(rec: dict, rule: dict, _cfg: dict) -> bool:
    """A live mint / freeze authority, only for the classes the rule names (a
    memecoin's supply is supposed to be fixed; a protocol token's often is not)."""
    if rec.get("supply_control") is not True:
        return False
    classes = rule.get("classes")
    return not classes or rec.get("_class") in classes


# Rules whose inputs the open-data collector actually produces. `audited` comes
# from DefiLlama's audit record (since 2026-09-26). `contract_verified` was
# True-or-None while Sourcify was its only source (it can't prove a negative);
# GoPlus reads explorer verification and can say False, so `unverified_contract`
# fires since 2026-12-25, as do `honeypot` and `supply_control` (GoPlus too).
# `team_anonymous` has no keyless source. The methodology surfaces this rather
# than listing every configured gate as active.
OPEN_DATA_ACTIVE: frozenset[str] = frozenset({
    "extreme_fdv_mcap", "dead_token", "no_audit", "unverified_contract", "honeypot", "supply_control",
})


def rule_activity(config: dict | None = None) -> dict[str, dict]:
    """{rule: {**rule_cfg, "active_on_open_data": bool}} for the methodology."""
    cfg = config if config is not None else load_config()
    return {
        name: {**rule_cfg, "active_on_open_data": name in OPEN_DATA_ACTIVE}
        for name, rule_cfg in cfg["gating"]["rules"].items()
    }


RULES = {
    "unverified_contract": _unverified_contract,
    "anonymous_team": _anonymous_team,
    "no_audit": _no_audit,
    "extreme_fdv_mcap": _extreme_fdv_mcap,
    "dead_token": _dead_token,
    "honeypot": _honeypot,
    "supply_control": _supply_control,
}


def evaluate(record: dict, config: dict | None = None) -> GateResult:
    """Run every configured rule over `record` and combine the outcomes.

    `action: zero` sets cap = 0.0; `action: cap` sets cap = its `cap` value.
    The strictest (lowest) cap across all tripped rules wins.
    """
    cfg = config if config is not None else load_config()
    gating = cfg["gating"]
    rules_cfg = gating["rules"]

    flags: list[str] = []
    cap: float | None = None

    for name, rule_cfg in rules_cfg.items():
        predicate = RULES.get(name)
        if predicate is None:  # config references an unimplemented rule
            continue
        if predicate(record, rule_cfg, gating):
            flags.append(name)
            this_cap = 0.0 if rule_cfg.get("action") == "zero" else rule_cfg.get("cap", 1.0)
            cap = this_cap if cap is None else min(cap, this_cap)

    return GateResult(flags=flags, cap=cap)
