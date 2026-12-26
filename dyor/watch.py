"""Watchlist alerts: per-token changes for the tokens people watch, handed to
the accounts service, which delivers them (Telegram, signed webhooks, team
routes) to every account watching the token.

Two producers:
  * `dyor refresh` (weekly, the whole board): run-over-run changes
  * `dyor watch-check` (daily): a live re-score of each watched token against
    the last state we alerted from, plus unlocks due in the next 7 days

Both compare against `data/watch_state.json`, the last seen score / tier /
flags per watched token, so the daily check and the weekly refresh never send
the same change twice. Every alert also carries a stable `key`; accounts drops
a key a channel has already received.

Scores here are on the 0–100 display scale.
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dyor.config import PROJECT_ROOT, get_settings

STATE_PATH = PROJECT_ROOT / "data" / "watch_state.json"
SITE = "https://dyor.cryptoopsec.com"
_TIER_ORDER = {"A": 0, "B": 1, "C": 2, "D": 3}

SCORE_DROP = 10.0       # points on 0–100
SCORE_RISE = 15.0
UNLOCK_SUPPLY_SHARE = 0.01   # 1% of max supply in the next 7 days
UNLOCK_VOLUME_SHARE = 0.25   # or a quarter of a day's trading volume
UNLOCK_HORIZON_DAYS = 7


def tier_letter(tier: str | None) -> str:
    return (tier or "?").strip()[:1] or "?"


def state_of(score: float | None, tier: str | None, flags: list[str] | None) -> dict[str, Any]:
    """The comparable state of one token. `score` on 0–100 (None when unscored)."""
    s = None if score is None or (isinstance(score, float) and math.isnan(score)) else round(float(score), 1)
    return {"score": s, "tier": tier_letter(tier), "flags": sorted(set(flags or []))}


def state_from_result(r: Any) -> dict[str, Any]:
    """From an engine ScoreResult ([0, 1] scale)."""
    fs = r.final_score
    return state_of(None if fs is None or math.isnan(fs) else fs * 100, r.tier, list(r.flags))


def _url(token: str) -> str:
    return f"{SITE}/token/{token}"


def compare(token: str, prev: dict[str, Any] | None, curr: dict[str, Any], *, name: str | None = None,
            day: str | None = None) -> list[dict[str, Any]]:
    """Alerts for one token between two states. No previous state = nothing to compare."""
    if not prev:
        return []
    day = day or datetime.now(timezone.utc).date().isoformat()
    base = {"token": token, "name": name, "url": _url(token)}
    out: list[dict[str, Any]] = []
    for flag in curr["flags"]:
        if flag not in prev.get("flags", []):
            out.append({**base, "kind": "new_flag", "severity": "critical",
                        "message": f"New gate flag: {flag.replace('_', ' ')}. The score is capped until it clears.",
                        "key": f"new_flag:{token}:{flag}:{day}"})
    old_t, new_t = prev.get("tier", "?"), curr["tier"]
    if old_t != new_t and "?" not in (old_t, new_t):
        worse = _TIER_ORDER.get(new_t, 9) > _TIER_ORDER.get(old_t, 9)
        score = f" (score {curr['score']:.1f})" if curr["score"] is not None else ""
        out.append({**base, "kind": "tier_change", "severity": "warn" if worse else "info",
                    "message": f"Tier moved from {old_t} to {new_t}{score}.",
                    "key": f"tier_change:{token}:{old_t}{new_t}:{day}"})
    ps, cs = prev.get("score"), curr["score"]
    if ps is not None and cs is not None:
        delta = cs - ps
        if delta <= -SCORE_DROP:
            out.append({**base, "kind": "score_drop", "severity": "warn",
                        "message": f"Score fell {abs(delta):.1f} points, from {ps:.1f} to {cs:.1f}.",
                        "key": f"score_drop:{token}:{day}"})
        elif delta >= SCORE_RISE:
            out.append({**base, "kind": "score_rise", "severity": "info",
                        "message": f"Score rose {delta:.1f} points, from {ps:.1f} to {cs:.1f}.",
                        "key": f"score_rise:{token}:{day}"})
    return out


def _compact(n: float) -> str:
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if abs(n) >= div:
            return f"{n / div:.1f}{suf}"
    return f"{n:.0f}"


def unlock_alert(token: str, summary: dict[str, Any] | None, *, name: str | None = None,
                 price: float | None = None, volume_24h: float | None = None,
                 now: datetime | None = None) -> dict[str, Any] | None:
    """An alert when the next 7 days unlock a large share of supply or of daily volume.

    `summary` is llama_unlocks.unlock_summary(schedule, horizon_days=7)."""
    if not summary or not summary.get("max_supply"):
        return None
    tokens = float(summary.get("unlock_next_tokens") or 0.0)
    if tokens <= 0:
        return None
    share = tokens / float(summary["max_supply"])
    usd = tokens * price if price else None
    vol_share = usd / volume_24h if usd and volume_24h else None
    if share < UNLOCK_SUPPLY_SHARE and (vol_share is None or vol_share < UNLOCK_VOLUME_SHARE):
        return None
    now = now or datetime.now(timezone.utc)
    year, week, _ = now.isocalendar()
    parts = [f"{share:.1%} of max supply", f"{_compact(tokens)} tokens"]
    if usd:
        parts.append(f"about ${_compact(usd)}")
    tail = f", {vol_share:.0%} of a day's volume" if vol_share is not None and vol_share >= 0.05 else ""
    return {"token": token, "name": name, "url": _url(token), "kind": "unlock_soon",
            "severity": "warn" if share >= 0.03 or (vol_share or 0) >= 1 else "info",
            "message": f"Unlocking in the next {summary.get('horizon_days', UNLOCK_HORIZON_DAYS)} days: {', '.join(parts)}{tail}.",
            "key": f"unlock_soon:{token}:{year}-W{week:02d}"}


# ---- state ---------------------------------------------------------------------------

def load_state(path: Path = STATE_PATH) -> dict[str, dict[str, Any]]:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict[str, dict[str, Any]], path: Path = STATE_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=0, sort_keys=True), encoding="utf-8")
    tmp.replace(path)


# ---- accounts (loopback, shared secret) -------------------------------------------------

def _accounts(method: str, path: str, body: dict | None = None, timeout: float = 60) -> dict[str, Any]:
    s = get_settings()
    if not s.internal_secret:
        raise RuntimeError("DYOR_INTERNAL_SECRET is unset; alerts cannot reach the accounts service")
    req = urllib.request.Request(f"{s.accounts_internal_url}{path}", method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Content-Type": "application/json", "X-Internal-Secret": s.internal_secret})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def fetch_watched() -> list[str]:
    """Tokens watched by an account that has a live alert channel and a plan with alerts."""
    return [t for t in _accounts("GET", "/internal/alerts/watched").get("tokens", []) if isinstance(t, str)]


def dispatch(alerts: list[dict[str, Any]]) -> dict[str, Any]:
    if not alerts:
        return {"received": 0, "sent": 0}
    return _accounts("POST", "/internal/alerts/dispatch", {"alerts": alerts}, timeout=300)


def board_alerts(prev_results, curr_results, names: dict[str, str | None], watched: set[str],
                 state: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Run-over-run alerts for watched tokens (the weekly refresh). Updates `state` in place.

    The baseline is the state we last alerted from when there is one (so a change the
    daily check already sent is not sent again), else the previous run."""
    prev = {r.token: r for r in prev_results}
    out: list[dict[str, Any]] = []
    for r in curr_results:
        if r.token not in watched:
            continue
        curr = state_from_result(r)
        if curr["score"] is None:
            continue
        base = state.get(r.token) or (state_from_result(prev[r.token]) if r.token in prev else None)
        out += compare(r.token, base, curr, name=names.get(r.token))
        state[r.token] = curr
    return out


def safe(fn, default=None):
    """Alerts must never break a refresh: log and carry on."""
    try:
        return fn()
    except (urllib.error.URLError, OSError, RuntimeError, ValueError) as exc:
        print(f"(alerts: {type(exc).__name__}: {exc})")
        return default
