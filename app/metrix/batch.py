"""Persistent scheduling primitives for sequential country sync batches.

This module does not send requests. A caller must finish each claim after attempting the
country, and must explicitly resolve interrupted claims before starting another request.
"""

from __future__ import annotations

import math
from datetime import datetime
from pathlib import Path
from typing import Literal, NamedTuple

from app.db import connect, last_request_run
from app.metrix.coordination import active_cycle, active_legacy, latest_external_starts

COUNTRIES = ("FI", "EE", "LV", "LT", "FR")


class Claim(NamedTuple):
    status: Literal["claimed", "waiting", "running"]
    country: str | None = None
    batch_id: int | None = None
    retry_after_s: int = 0


def init_batch_tables(path: Path) -> None:
    """Install the scheduler's tables without changing existing competition data."""
    conn = connect(path)
    try:
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS sync_batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                started_at TEXT NOT NULL,
                completed_at TEXT
            );
            CREATE TABLE IF NOT EXISTS sync_batch_countries (
                batch_id INTEGER NOT NULL REFERENCES sync_batches(id),
                country_code TEXT NOT NULL,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                status TEXT NOT NULL CHECK(status IN ('running', 'ok', 'error')),
                PRIMARY KEY (batch_id, country_code)
            );
        """)
    finally:
        conn.close()


def _seconds_since(now: datetime, value: str) -> float:
    then = datetime.fromisoformat(value)
    if then.tzinfo is None or now.tzinfo is None:
        raise ValueError("batch timestamps must include an offset")
    return (now - then).total_seconds()


def claim_country(path: Path, now: datetime, batch_interval_s: float = 10800,
                  country_interval_s: float = 2) -> Claim:
    """Atomically reserve at most one country, respecting both elapsed intervals.

    Running claims never expire automatically: a process restart must first determine
    whether an in-flight request has stopped and record its outcome with finish_country.
    This prevents another worker from overlapping an uncertain request.
    """
    if (now.utcoffset() is None or not math.isfinite(batch_interval_s) or not math.isfinite(country_interval_s)
            or batch_interval_s < 0 or country_interval_s < 0):
        raise ValueError("invalid timestamp or interval")
    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        running = conn.execute(
            "SELECT batch_id, country_code FROM sync_batch_countries WHERE status='running' LIMIT 1"
        ).fetchone()
        if running:
            conn.commit()
            return Claim("running", running["country_code"], running["batch_id"])
        if active_legacy(conn) or active_cycle(conn):
            conn.commit()
            return Claim("running")
        batch = conn.execute("SELECT * FROM sync_batches ORDER BY id DESC LIMIT 1").fetchone()
        last = conn.execute("SELECT started_at FROM sync_batch_countries ORDER BY rowid DESC LIMIT 1").fetchone()
        wait = max(0, math.ceil(country_interval_s - _seconds_since(now, last["started_at"]))) if last else 0
        if batch is None or batch["completed_at"] is not None:
            if batch:
                wait = max(wait, math.ceil(batch_interval_s - _seconds_since(now, batch["started_at"])))
            if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='sync_runs'").fetchone():
                legacy = last_request_run(conn)
                if legacy:
                    wait = max(wait, math.ceil(batch_interval_s - _seconds_since(now, legacy["started_at"])))
            for started in latest_external_starts(conn):
                wait = max(wait, math.ceil(batch_interval_s - (now - started).total_seconds()))
            if wait > 0:
                conn.commit()
                return Claim("waiting", retry_after_s=wait)
            batch_id = conn.execute("INSERT INTO sync_batches(started_at) VALUES (?)", (now.isoformat(),)).lastrowid
        else:
            batch_id = batch["id"]
            if wait > 0:
                conn.commit()
                return Claim("waiting", batch_id=batch_id, retry_after_s=wait)
        done = {r[0] for r in conn.execute(
            "SELECT country_code FROM sync_batch_countries WHERE batch_id=?", (batch_id,)
        )}
        country = next(code for code in COUNTRIES if code not in done)
        conn.execute(
            "INSERT INTO sync_batch_countries(batch_id, country_code, started_at, status) VALUES (?, ?, ?, 'running')",
            (batch_id, country, now.isoformat()),
        )
        conn.commit()
        return Claim("claimed", country, batch_id)
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def finish_country(path: Path, claim: Claim, now: datetime, *, success: bool) -> None:
    """Record an outcome; failures do not prevent subsequent countries from running."""
    if claim.status != "claimed" or claim.batch_id is None or claim.country not in COUNTRIES or now.utcoffset() is None:
        raise ValueError("invalid claim or timestamp")
    conn = connect(path)
    try:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT started_at FROM sync_batch_countries WHERE batch_id=? AND country_code=? AND status='running'",
            (claim.batch_id, claim.country),
        ).fetchone()
        if row is None:
            raise ValueError("claim is not running")
        if _seconds_since(now, row["started_at"]) < 0:
            raise ValueError("completion precedes claim")
        conn.execute(
            "UPDATE sync_batch_countries SET status=?, completed_at=? WHERE batch_id=? AND country_code=?",
            ("ok" if success else "error", now.isoformat(), claim.batch_id, claim.country),
        )
        count = conn.execute(
            "SELECT COUNT(*) FROM sync_batch_countries WHERE batch_id=?", (claim.batch_id,)
        ).fetchone()[0]
        if count == len(COUNTRIES):
            conn.execute("UPDATE sync_batches SET completed_at=? WHERE id=?", (now.isoformat(), claim.batch_id))
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()
