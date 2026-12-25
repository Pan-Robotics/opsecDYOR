"""Usage meter for plan limits: one small SQLite file shared by the API and MCP processes.

Counters are keyed by (subject, bucket, period):

  subject  the billing subject from accounts: ``u:<user id>``, ``t:<team id>``, or
           ``ip:<hash>`` for anonymous callers; ``k:<key id>`` mirrors per-key totals
  bucket   ``live`` (fresh analyses), ``calls_d`` (API/MCP calls per day),
           ``calls_m`` (API/MCP calls per month)
  period   ``YYYY-MM-DD`` for daily buckets, ``YYYY-MM`` for monthly, all UTC

``charge`` checks every limit first and only then increments, inside one
``BEGIN IMMEDIATE`` transaction, so a burst across both processes cannot overshoot.
DuckDB stays single-writer for the scoring data; this file is separate on purpose.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dyor.config import PROJECT_ROOT

_lock = threading.Lock()
_conns: dict[str, sqlite3.Connection] = {}


def db_path() -> Path:
    return Path(os.environ.get("DYOR_USAGE_DB") or (PROJECT_ROOT / "data" / "usage.sqlite"))


def _conn() -> sqlite3.Connection:
    path = str(db_path())
    con = _conns.get(path)
    if con is None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        con = sqlite3.connect(path, timeout=5, isolation_level=None, check_same_thread=False)
        con.execute("pragma journal_mode=wal")
        con.execute("pragma busy_timeout=5000")
        con.execute("""create table if not exists usage (
                         subject text not null, bucket text not null, period text not null,
                         n integer not null default 0, updated_at text not null,
                         primary key (subject, bucket, period))""")
        _conns[path] = con
    return con


def _periods(now: datetime) -> dict[str, tuple[str, datetime]]:
    """bucket -> (period key, when it resets)."""
    day = now.strftime("%Y-%m-%d")
    tomorrow = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    month = now.strftime("%Y-%m")
    next_month = (now.replace(day=1, hour=0, minute=0, second=0, microsecond=0) + timedelta(days=32)).replace(day=1)
    return {"live": (day, tomorrow), "calls_d": (day, tomorrow), "calls_m": (month, next_month)}


@dataclass(frozen=True)
class Refusal:
    bucket: str
    limit: int
    used: int
    resets_at: str


def charge(subject: str, costs: dict[str, tuple[int, int | None]], *, key_id: str | None = None,
           enforce: bool = True, now: datetime | None = None) -> Refusal | None:
    """Count ``costs`` ({bucket: (amount, limit or None)}) against ``subject``.

    Returns a Refusal (and counts nothing) when any limited bucket would go over;
    otherwise increments every bucket and returns None. ``enforce=False`` (exempt
    accounts) always counts and never refuses.
    """
    costs = {b: c for b, c in costs.items() if c[0] > 0}
    if not costs:
        return None
    now = now or datetime.now(timezone.utc)
    per = _periods(now)
    stamp = now.isoformat(timespec="seconds")
    with _lock:
        con = _conn()
        con.execute("begin immediate")
        try:
            if enforce:
                for bucket, (amount, limit) in costs.items():
                    if limit is None:
                        continue
                    period, resets = per[bucket]
                    row = con.execute("select n from usage where subject=? and bucket=? and period=?",
                                      (subject, bucket, period)).fetchone()
                    used = row[0] if row else 0
                    if used + amount > limit:
                        con.execute("rollback")
                        return Refusal(bucket, limit, used, resets.isoformat(timespec="seconds"))
            for bucket, (amount, _limit) in costs.items():
                period, _ = per[bucket]
                for subj in (subject, f"k:{key_id}") if key_id else (subject,):
                    con.execute("""insert into usage (subject, bucket, period, n, updated_at) values (?, ?, ?, ?, ?)
                                   on conflict (subject, bucket, period) do update set n = n + excluded.n, updated_at = excluded.updated_at""",
                                (subj, bucket, period, amount, stamp))
            con.execute("commit")
            return None
        except Exception:
            con.execute("rollback")
            raise


def snapshot(subject: str, now: datetime | None = None) -> dict[str, int]:
    """Current counts for a subject: live_today, calls_today, calls_month."""
    now = now or datetime.now(timezone.utc)
    per = _periods(now)
    out = {"live_today": 0, "calls_today": 0, "calls_month": 0}
    names = {"live": "live_today", "calls_d": "calls_today", "calls_m": "calls_month"}
    with _lock:
        con = _conn()
        for bucket, (period, _) in per.items():
            row = con.execute("select n from usage where subject=? and bucket=? and period=?", (subject, bucket, period)).fetchone()
            out[names[bucket]] = row[0] if row else 0
    return out


def prune(keep_days: int = 100, now: datetime | None = None) -> int:
    """Drop counters older than ``keep_days`` (daily) or three months (monthly)."""
    now = now or datetime.now(timezone.utc)
    day_cut = (now - timedelta(days=keep_days)).strftime("%Y-%m-%d")
    month_cut = (now - timedelta(days=95)).strftime("%Y-%m")
    with _lock:
        con = _conn()
        cur = con.execute("delete from usage where (length(period)=10 and period < ?) or (length(period)=7 and period < ?)",
                          (day_cut, month_cut))
        return cur.rowcount


def refund(subject: str, costs: dict[str, int], *, key_id: str | None = None, now: datetime | None = None) -> None:
    """Give back counts for a request that failed after it was charged (never below zero)."""
    costs = {b: n for b, n in costs.items() if n > 0}
    if not costs:
        return
    per = _periods(now or datetime.now(timezone.utc))
    with _lock:
        con = _conn()
        for bucket, amount in costs.items():
            for subj in (subject, f"k:{key_id}") if key_id else (subject,):
                con.execute("update usage set n = max(0, n - ?) where subject=? and bucket=? and period=?",
                            (amount, subj, bucket, per[bucket][0]))
