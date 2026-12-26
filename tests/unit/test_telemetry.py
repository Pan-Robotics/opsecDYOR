"""Site-analytics call counts: off without a token, buffered, pushed, retried, and invisible to MCP schemas."""

import httpx
import pytest
import respx

from dyor import telemetry
from dyor.config import get_settings


@pytest.fixture
def on(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "analytics_token", "t0k", raising=False)
    monkeypatch.setattr(s, "analytics_url", "http://accounts.test/analytics/server", raising=False)
    monkeypatch.setattr(telemetry, "_ensure_thread", lambda: None)
    telemetry._drain()
    yield
    telemetry._drain()


def test_off_without_token(monkeypatch):
    monkeypatch.setattr(get_settings(), "analytics_token", None, raising=False)
    telemetry._drain()
    telemetry.record("api", "GET /api/x", True, 5)
    assert telemetry._drain() == []


@respx.mock
def test_counts_are_pushed_and_restored_on_failure(on):
    telemetry.record("api", "GET /api/analyze", True, 100)
    telemetry.record("api", "GET /api/analyze", False, 50)
    telemetry.record("mcp", "analyze_token", True, 10)
    route = respx.post("http://accounts.test/analytics/server").mock(return_value=httpx.Response(500))
    assert telemetry.flush() == 0                               # failed: counts kept
    route.mock(return_value=httpx.Response(200, json={"ok": True}))
    assert telemetry.flush() == 2
    body = route.calls.last.request
    assert body.headers["authorization"] == "Bearer t0k"
    import json
    items = {(i["kind"], i["name"]): i for i in json.loads(body.content)["items"]}
    assert items[("api", "GET /api/analyze")] == {"kind": "api", "name": "GET /api/analyze", "ok": 1, "err": 1, "ms": 150}
    assert json.loads(body.content)["site"] == "dyor"
    assert telemetry.flush() == 0                               # nothing left


def test_classify_request():
    assert telemetry.classify_request({}, "127.0.0.1") == "ssr"
    assert telemetry.classify_request({"x-forwarded-for": "1.2.3.4", "sec-fetch-site": "same-origin"}, "127.0.0.1") == "web"
    assert telemetry.classify_request({"x-forwarded-for": "1.2.3.4"}, "127.0.0.1") == "api"


def test_mcp_wrapper_keeps_tool_schemas_and_counts(on):
    import asyncio

    from dyor import mcp_server

    tools = {t.name: t for t in asyncio.run(mcp_server.mcp.list_tools())}
    assert len(tools) == 14
    props = tools["analyze_token"].inputSchema["properties"]
    assert set(props) == {"query", "peer_mode", "penalize_missing_core", "apply_gates"}
    assert "Vet ONE crypto token" in tools["analyze_token"].description
    mcp_server.asset_classes()
    assert ("mcp", "asset_classes") in {(i["kind"], i["name"]) for i in telemetry._drain()}
