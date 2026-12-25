"""Plan limits: the usage meter, caller resolution, and MCP enforcement."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from dyor import access, usage

T0 = datetime(2027, 1, 31, 23, 0, tzinfo=timezone.utc)


@pytest.fixture
def metering(monkeypatch):
    monkeypatch.setenv("DYOR_METERING", "1")
    access._cache.clear()
    yield


# ---- usage meter -----------------------------------------------------------------------

def test_charge_refuses_past_the_limit_and_counts_nothing_then():
    for _ in range(3):
        assert usage.charge("u:1", {"live": (1, 3)}, now=T0) is None
    r = usage.charge("u:1", {"live": (1, 3)}, now=T0)
    assert r and r.bucket == "live" and r.limit == 3 and r.used == 3
    assert r.resets_at.startswith("2027-02-01T00:00")
    assert usage.snapshot("u:1", now=T0)["live_today"] == 3


def test_charge_is_all_or_nothing_across_buckets():
    assert usage.charge("u:2", {"calls_m": (1, 1)}, now=T0) is None
    r = usage.charge("u:2", {"calls_m": (1, 1), "live": (1, 10)}, now=T0)
    assert r and r.bucket == "calls_m"
    assert usage.snapshot("u:2", now=T0)["live_today"] == 0


def test_periods_roll_over_daily_and_monthly():
    usage.charge("u:3", {"calls_d": (5, None), "calls_m": (5, None)}, now=T0)
    nxt = datetime(2027, 2, 1, 0, 30, tzinfo=timezone.utc)
    snap = usage.snapshot("u:3", now=nxt)
    assert snap["calls_today"] == 0 and snap["calls_month"] == 0
    assert usage.snapshot("u:3", now=T0)["calls_month"] == 5


def test_exempt_is_counted_never_refused():
    for _ in range(5):
        assert usage.charge("u:4", {"live": (1, 1)}, enforce=False, now=T0) is None
    assert usage.snapshot("u:4", now=T0)["live_today"] == 5


def test_key_totals_mirror_and_refund():
    usage.charge("t:9", {"live": (3, None)}, key_id="k1", now=T0)
    assert usage.snapshot("k:k1", now=T0)["live_today"] == 3
    usage.refund("t:9", {"live": 5}, key_id="k1", now=T0)
    assert usage.snapshot("t:9", now=T0)["live_today"] == 0
    assert usage.snapshot("k:k1", now=T0)["live_today"] == 0


# ---- caller resolution --------------------------------------------------------------

def test_ssr_and_client_ip():
    assert access.resolve({}, {}, {}, "127.0.0.1", surface="api").kind == "ssr"
    # nginx appends the real peer: the last entry counts, a spoofed first entry does not.
    a = access.resolve({"x-forwarded-for": "1.2.3.4, 9.9.9.9"}, {}, {}, "127.0.0.1", surface="api")
    b = access.resolve({"x-forwarded-for": "5.6.7.8, 9.9.9.9"}, {}, {}, "127.0.0.1", surface="api")
    assert a.kind == "anon" and a.subject == b.subject
    assert a.limits["live_per_day"] == 10 and a.limits["calls_per_day"] == 25


def test_key_from_headers_and_query():
    assert access.key_from({"authorization": "Bearer cos_abc"}, {}) == "cos_abc"
    assert access.key_from({"authorization": "Bearer eyJhbGciOi"}, {}) is None
    assert access.key_from({"x-api-key": "cos_x"}, {}) == "cos_x"
    assert access.key_from({}, {"key": "cos_q"}) == "cos_q"


def test_key_resolves_to_the_account_pool(monkeypatch, metering):
    calls = []

    def fake_verify(key):
        calls.append(key)
        return {"valid": True, "key_id": "k7", "user_id": "u7", "plan": "business", "bs": "t:team",
                "limits": {"live_per_day": 2000, "calls_per_day": None, "calls_per_month": 100000}, "exempt": False}

    monkeypatch.setattr(access, "verify_key", fake_verify)
    c = access.resolve({"x-forwarded-for": "8.8.8.8", "x-api-key": "cos_k"}, {}, {}, "127.0.0.1", surface="mcp")
    assert (c.kind, c.subject, c.key_id, c.plan) == ("key", "t:team", "k7", "business")


def test_bad_key_is_rejected_not_anonymous(monkeypatch, metering):
    monkeypatch.setattr(access, "verify_key", lambda key: None)
    with pytest.raises(access.KeyRejected):
        access.resolve({"x-forwarded-for": "8.8.8.8"}, {"key": "cos_nope"}, {}, "127.0.0.1", surface="mcp")


def test_cookie_claims_carry_limits(monkeypatch, metering):
    import dyor.api.auth as auth
    monkeypatch.setattr(auth, "decode_token", lambda t: {"sub": "u5", "plan": "pro", "bs": "u:u5", "ex": False,
                                                         "lim": {"live_per_day": 200, "calls_per_day": None, "calls_per_month": 10000}})
    c = access.resolve({"x-forwarded-for": "8.8.8.8"}, {}, {"__Secure-cos_at": "jwt"}, "127.0.0.1", surface="web")
    assert (c.kind, c.subject, c.limits["live_per_day"]) == ("user", "u:u5", 200)


# ---- charging rules ----------------------------------------------------------------------

def test_web_counts_only_live_api_counts_calls(metering):
    web = access.Caller("anon", "ip:a", dict(access.ANON_LIMITS), surface="web")
    for _ in range(40):
        assert access.charge(web) is None          # browsing is free
    api = access.Caller("anon", "ip:b", dict(access.ANON_LIMITS), surface="api")
    for _ in range(25):
        assert access.charge(api) is None
    r = access.charge(api)
    assert r and r["bucket"] == "calls_d" and r["limit"] == 25 and "API key" in r["error"]


def test_paid_counts_monthly_and_live(metering):
    pro = access.Caller("key", "u:p", {"live_per_day": 2, "calls_per_day": None, "calls_per_month": 10000}, plan="pro", surface="api")
    assert access.charge(pro, live=2) is None
    r = access.charge(pro, live=1)
    assert r and r["bucket"] == "live"
    snap = usage.snapshot("u:p")
    assert snap["calls_month"] == 1 and snap["calls_today"] == 1 and snap["live_today"] == 2


def test_exempt_and_disabled(metering, monkeypatch):
    ex = access.Caller("user", "u:admin", {"live_per_day": None, "calls_per_day": None, "calls_per_month": None}, exempt=True)
    for _ in range(50):
        assert access.charge(ex, live=1) is None
    monkeypatch.setenv("DYOR_METERING", "0")
    anon = access.Caller("anon", "ip:z", {"live_per_day": 0, "calls_per_day": 0, "calls_per_month": None})
    assert access.charge(anon, live=1) is None


# ---- MCP enforcement ----------------------------------------------------------------------

def _fake_request(headers, query=None):
    return SimpleNamespace(headers=headers, query_params=query or {}, cookies={}, client=SimpleNamespace(host="127.0.0.1"))


def test_mcp_tool_refuses_with_an_error_dict(monkeypatch, metering):
    from dyor import mcp_server

    monkeypatch.setattr(mcp_server, "_http_request", lambda: _fake_request({"x-forwarded-for": "7.7.7.7"}))
    out = None
    for _ in range(26):
        out = mcp_server.methodology()
    assert isinstance(out, dict) and out.get("bucket") == "calls_d"


def test_mcp_stdio_is_unlimited(monkeypatch, metering):
    from dyor import mcp_server

    monkeypatch.setattr(mcp_server, "_http_request", lambda: None)
    for _ in range(30):
        assert "error" not in mcp_server.methodology()


def test_mcp_live_cost_is_refunded_on_failure(monkeypatch, metering):
    from dyor import mcp_server
    import dyor.analyze as analyze

    monkeypatch.setattr(mcp_server, "_http_request", lambda: _fake_request({"x-forwarded-for": "6.6.6.6"}))

    def boom(*a, **k):
        raise RuntimeError("upstream down")

    monkeypatch.setattr(analyze, "analyze_token", boom)
    with pytest.raises(RuntimeError):
        mcp_server.analyze_token("aave")
    subject = access.resolve({"x-forwarded-for": "6.6.6.6"}, {}, {}, "127.0.0.1", surface="mcp").subject
    snap = usage.snapshot(subject)
    assert snap["live_today"] == 0 and snap["calls_today"] == 1


def test_access_log_redacts_url_keys():
    import logging

    rec = logging.LogRecord("uvicorn.access", logging.INFO, "", 0, '%s - "%s %s HTTP/%s" %d', ("1.2.3.4:5", "POST", "/mcp?key=cos_AbCdEfGh_secretpart-xyz&x=1", "1.1", 200), None)
    access._RedactKeys().filter(rec)
    msg = rec.getMessage()
    assert "secretpart" not in msg and "key=cos_AbCdEfGh_…&x=1" in msg
