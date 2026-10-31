"""Per-endpoint call counts for the admin panel's site analytics.

Counts are kept in memory as (kind, name) -> ok / err / total ms and pushed to
the CryptoOpsec accounts service once a minute from a daemon thread. Nothing
about the caller is recorded: no address, no key, no arguments.

Off unless DYOR_ANALYTICS_TOKEN is set, so tests, local runs and the CLI never
send anything. A failed push keeps the counts for the next attempt.
"""

from __future__ import annotations

import atexit
import threading
import time
from typing import Any

from dyor.config import get_settings

SITE = "dyor"
FLUSH_EVERY_SEC = 60.0

_lock = threading.Lock()
_counts: dict[tuple[str, str], list[int]] = {}
_thread: threading.Thread | None = None


def enabled() -> bool:
    s = get_settings()
    return bool(getattr(s, "analytics_token", None))


def record(kind: str, name: str, ok: bool, ms: float) -> None:
    """Count one call. Cheap; safe from any thread."""
    if not enabled():
        return
    with _lock:
        c = _counts.setdefault((kind, name[:120]), [0, 0, 0])
        c[0 if ok else 1] += 1
        c[2] += int(ms)
    _ensure_thread()


def _drain() -> list[dict[str, Any]]:
    with _lock:
        items = [{"kind": k, "name": n, "ok": v[0], "err": v[1], "ms": v[2]} for (k, n), v in _counts.items()]
        _counts.clear()
    return items


def _restore(items: list[dict[str, Any]]) -> None:
    with _lock:
        for it in items:
            c = _counts.setdefault((it["kind"], it["name"]), [0, 0, 0])
            c[0] += it["ok"]; c[1] += it["err"]; c[2] += it["ms"]


def flush() -> int:
    """Push the current counts; returns how many rows were sent (0 on failure or nothing to send)."""
    items = _drain()
    if not items:
        return 0
    s = get_settings()
    try:
        import httpx

        r = httpx.post(s.analytics_url, json={"site": SITE, "items": items},
                       headers={"Authorization": f"Bearer {s.analytics_token}"}, timeout=5.0)
        r.raise_for_status()
        return len(items)
    except Exception:
        _restore(items)     # try again next minute
        return 0


def _loop() -> None:
    while True:
        time.sleep(FLUSH_EVERY_SEC)
        flush()


def _ensure_thread() -> None:
    global _thread
    if _thread is not None:
        return
    with _lock:
        if _thread is not None:
            return
        _thread = threading.Thread(target=_loop, name="dyor-telemetry", daemon=True)
        _thread.start()
    atexit.register(flush)


def classify_request(headers: Any, client_host: str | None) -> str:
    """Who called the REST API: the site's own server render (loopback, no proxy
    header), the site's own pages in a browser (same-origin fetch), or an outside client."""
    if not headers.get("x-forwarded-for") and client_host in ("127.0.0.1", "::1", None):
        return "ssr"
    if headers.get("sec-fetch-site") == "same-origin":
        return "web"
    return "api"
