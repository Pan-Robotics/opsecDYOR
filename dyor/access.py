"""Who is calling, and may they: plan limits for the REST API and the MCP server.

A caller is, in order of precedence:

  ssr     the site's own server render (loopback, no proxy header): never limited
  key     an API key from accounts (``Authorization: Bearer cos_...``, ``X-API-Key``,
          or ``?key=`` for MCP clients that only take a URL); verified against the
          accounts service over loopback and cached for a minute
  user    a signed-in account (the access cookie or a bearer JWT), whose limits are
          signed into the token
  anon    everyone else, counted per IP at the free allowance

What counts:
  * a live analysis (analyze, memo, each portfolio holding; the MCP equivalents)
    counts against ``live_per_day`` for every caller
  * an API or MCP call counts against ``calls_per_month`` (paid) or
    ``calls_per_day`` (free); the site's own pages in a browser do not, so
    browsing stays free and only live analyses are metered there
  * exempt accounts (admins, and accounts an admin designates) are counted but
    never refused

Turned off entirely when ``DYOR_METERING=0`` (and in tests unless enabled).
"""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Mapping

from dyor import usage
from dyor.config import get_settings

# Anonymous callers get the free plan's allowance (kept in step with accounts' PLAN_LIMITS.free).
ANON_LIMITS = {"live_per_day": 10, "calls_per_day": 25, "calls_per_month": None}

UPGRADE_URL = "https://dyor.cryptoopsec.com/pricing"

# Tools and deeper data: paid plans get all of it, free and anonymous callers a sample.
FREE_PORTFOLIO_HOLDINGS = 3
FREE_BARBELL_SATELLITES = 2


def enabled() -> bool:
    return os.environ.get("DYOR_METERING", "1") != "0"


@dataclass(frozen=True)
class Caller:
    kind: str                         # ssr | key | user | anon
    subject: str                      # billing subject usage counts against
    limits: dict[str, Any] = field(default_factory=dict)
    exempt: bool = False
    key_id: str | None = None
    user_id: str | None = None
    plan: str = "free"
    surface: str = "api"              # api | mcp | web


class KeyRejected(Exception):
    """An API key was sent but is not valid (revoked, mistyped, or unknown)."""


def full_access(caller: "Caller | None") -> bool:
    """Paid tools and deeper data. None means no plan check applies: metering is off
    (tests, a stdio MCP server) or the call never went through one."""
    if caller is None:
        return True
    return caller.kind == "ssr" or caller.exempt or caller.plan not in ("free", "")


# ---- client identity -------------------------------------------------------------

def client_ip(headers: Mapping[str, str], client_host: str | None) -> str:
    """nginx appends the peer address to X-Forwarded-For, so the LAST entry is the one
    it vouches for (earlier entries are whatever the client sent)."""
    xff = headers.get("x-forwarded-for")
    if xff:
        return xff.split(",")[-1].strip()
    return client_host or "unknown"


def is_ssr(headers: Mapping[str, str], client_host: str | None) -> bool:
    return not headers.get("x-forwarded-for") and client_host in ("127.0.0.1", "::1", None)


def _ip_subject(ip: str) -> str:
    salt = get_settings().internal_secret or "dyor"
    return "ip:" + hashlib.sha256(f"{salt}:{ip}".encode()).hexdigest()[:20]


def key_from(headers: Mapping[str, str], query: Mapping[str, str]) -> str | None:
    auth = headers.get("authorization", "")
    if auth.startswith("Bearer cos_"):
        return auth[7:].strip()
    return (headers.get("x-api-key") or query.get("key") or "").strip() or None


# ---- API key verification (accounts, loopback) ---------------------------------------

_cache: dict[str, tuple[float, dict[str, Any] | None]] = {}
_cache_lock = threading.Lock()
KEY_TTL = 60.0


def verify_key(key: str) -> dict[str, Any] | None:
    digest = hashlib.sha256(key.encode()).hexdigest()
    now = time.monotonic()
    with _cache_lock:
        hit = _cache.get(digest)
        if hit and now - hit[0] < KEY_TTL:
            return hit[1]
    s = get_settings()
    if not s.internal_secret:
        raise RuntimeError("API keys are not connected (DYOR_INTERNAL_SECRET is unset)")
    req = urllib.request.Request(f"{s.accounts_internal_url}/internal/keys/verify", method="POST",
                                 data=json.dumps({"key": key}).encode(),
                                 headers={"Content-Type": "application/json", "X-Internal-Secret": s.internal_secret})
    with urllib.request.urlopen(req, timeout=4) as r:
        body = json.loads(r.read())
    info = body if body.get("valid") else None
    with _cache_lock:
        if len(_cache) > 5000:
            _cache.clear()
        _cache[digest] = (now, info)
    return info


# ---- resolving the caller ------------------------------------------------------------

def resolve(headers: Mapping[str, str], query: Mapping[str, str], cookies: Mapping[str, str],
            client_host: str | None, *, surface: str) -> Caller:
    """The caller behind a request. Raises KeyRejected for a bad key (never silently anonymous)."""
    if is_ssr(headers, client_host):
        return Caller("ssr", "ssr", surface=surface)
    key = key_from(headers, query)
    if key:
        info = verify_key(key)
        if not info:
            raise KeyRejected("this API key is not valid (revoked or mistyped); create one at https://accounts.cryptoopsec.com/account#keys")
        return Caller("key", str(info["bs"]), dict(info.get("limits") or {}), bool(info.get("exempt")),
                      key_id=str(info["key_id"]), user_id=str(info["user_id"]), plan=str(info.get("plan", "free")),
                      surface=surface)
    from dyor.api.auth import decode_token  # PyJWT and the JWKS client load only when needed
    auth = headers.get("authorization", "")
    token = auth[7:].strip() if auth.startswith("Bearer ") else cookies.get(get_settings().accounts_cookie)
    if token:
        try:
            c = decode_token(token)
            if c.get("bs"):
                return Caller("user", str(c["bs"]), dict(c.get("lim") or ANON_LIMITS), bool(c.get("ex")),
                              user_id=str(c["sub"]), plan=str(c.get("plan", "free")), surface=surface)
            # A token from before plan limits existed: the account's own pool at the free allowance.
            return Caller("user", f"u:{c['sub']}", dict(ANON_LIMITS), False, user_id=str(c["sub"]),
                          plan=str(c.get("plan", "free")), surface=surface)
        except Exception:
            pass  # expired or invalid: anonymous, like any visitor
    return Caller("anon", _ip_subject(client_ip(headers, client_host)), dict(ANON_LIMITS), surface=surface)


# ---- charging ------------------------------------------------------------------------

def costs_for(caller: Caller, *, live: int = 0, call: bool = True) -> dict[str, tuple[int, int | None]]:
    lim = caller.limits
    costs: dict[str, tuple[int, int | None]] = {}
    if call and caller.surface != "web":
        monthly = lim.get("calls_per_month")
        costs["calls_m"] = (1, monthly)
        costs["calls_d"] = (1, lim.get("calls_per_day") if monthly is None else None)
    if live:
        costs["live"] = (live, lim.get("live_per_day"))
    return costs


def refund_live(caller: Caller, live: int) -> None:
    """A live analysis that failed (unresolved token, busy) does not use up the allowance."""
    if enabled() and caller.kind != "ssr" and live:
        usage.refund(caller.subject, {"live": live}, key_id=caller.key_id)


def charge(caller: Caller, *, live: int = 0, call: bool = True) -> dict[str, Any] | None:
    """Count a request. None when allowed; otherwise the refusal body (HTTP 429 / MCP error)."""
    if not enabled() or caller.kind == "ssr":
        return None
    costs = costs_for(caller, live=live, call=call)
    refusal = usage.charge(caller.subject, costs, key_id=caller.key_id, enforce=not caller.exempt)
    if refusal is None:
        return None
    what = {"live": "live analyses today", "calls_d": "API and MCP calls today", "calls_m": "API and MCP calls this month"}[refusal.bucket]
    if caller.kind == "anon":
        hint = ("Sign in for your own allowance, or create a free API key at https://accounts.cryptoopsec.com/account#keys "
                "(MCP clients: add ?key=cos_... to the server URL).")
    elif caller.plan == "free":
        hint = f"Upgrade for a higher limit: {UPGRADE_URL}"
    else:
        hint = f"Your plan's limit resets at {refusal.resets_at} UTC; higher limits: {UPGRADE_URL}"
    return {"error": f"limit reached: {refusal.limit} {what}. {hint}", "bucket": refusal.bucket,
            "limit": refusal.limit, "used": refusal.used, "resets_at": refusal.resets_at, "upgrade": UPGRADE_URL}


# ---- keep keys out of the logs -------------------------------------------------------

class _RedactKeys:
    """uvicorn's access log prints the full path, which carries ``?key=`` for URL-only MCP clients."""

    import re as _re
    _pat = _re.compile(r"(key=cos_[A-Za-z0-9]{8})_[A-Za-z0-9_-]+")

    def filter(self, record) -> bool:  # logging.Filter protocol
        if record.args and isinstance(record.args, tuple):
            record.args = tuple(self._pat.sub(r"\1_…", a) if isinstance(a, str) else a for a in record.args)
        return True


def install_log_redaction() -> None:
    import logging

    lg = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, _RedactKeys) for f in lg.filters):
        lg.addFilter(_RedactKeys())
