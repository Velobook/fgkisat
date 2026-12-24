"""Synchronize one country's competitions without touching other datasets."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.config import Settings
from app.db import session
from app.metrix import api
from app.metrix.batch import COUNTRIES
from app.metrix.client import CachingClient, FetchError
from app.metrix.parsers import ParseError
from app.metrix.sync import MIN_ROWS_FOR_DROP_CHECK, _row, add_months, compute_hidden, drop_finished, location_updates

log = logging.getLogger(__name__)

COUNTRY_TIMEZONES = {
    "FI": "Europe/Helsinki", "EE": "Europe/Tallinn", "LV": "Europe/Riga",
    "LT": "Europe/Vilnius", "FR": "Europe/Paris",
}

UPSERT_COUNTRY = """
INSERT INTO country_competitions (country_code, id, parent_id, name, parent_name, date_start, date_end,
    start_time, course_id, course_name, comment, reg_start, reg_end, registered_players, pdga_tier,
    seen_run, warnings_json)
VALUES (:country_code, :id, :parent_id, :name, :parent_name, :date_start, :date_end, :start_time,
    :course_id, :course_name, :comment, :reg_start, :reg_end, :registered_players, :pdga_tier,
    :seen_run, :warnings_json)
ON CONFLICT(country_code, id) DO UPDATE SET
    lat = CASE WHEN country_competitions.course_id IS excluded.course_id
               AND country_competitions.course_name IS excluded.course_name THEN country_competitions.lat END,
    lng = CASE WHEN country_competitions.course_id IS excluded.course_id
               AND country_competitions.course_name IS excluded.course_name THEN country_competitions.lng END,
    location_source = CASE WHEN country_competitions.course_id IS excluded.course_id
               AND country_competitions.course_name IS excluded.course_name THEN country_competitions.location_source END,
    location_note = CASE WHEN country_competitions.course_id IS excluded.course_id
               AND country_competitions.course_name IS excluded.course_name THEN country_competitions.location_note END,
    parent_id=excluded.parent_id, name=excluded.name, parent_name=excluded.parent_name,
    date_start=excluded.date_start, date_end=excluded.date_end, start_time=excluded.start_time,
    course_id=excluded.course_id, course_name=excluded.course_name, comment=excluded.comment,
    reg_start=excluded.reg_start, reg_end=excluded.reg_end, registered_players=excluded.registered_players,
    pdga_tier=excluded.pdga_tier, seen_run=excluded.seen_run, warnings_json=excluded.warnings_json
"""


def sync_country(settings: Settings, country: str, now: datetime, client: CachingClient) -> dict:
    """Fetch one country, atomically replacing only that country's competition rows.

    This is a storage primitive; callers must enforce request scheduling and concurrency.
    """
    if country not in COUNTRIES or now.utcoffset() is None:
        raise ValueError("unsupported country or naive timestamp")
    country_settings = settings.model_copy(update={"country_code": country})
    secret = settings.metrix_integration_code.get_secret_value() if settings.metrix_integration_code else None
    before_requests = client.requests_made
    with session(settings.db_path) as conn:
        run_id = conn.execute(
            "INSERT INTO country_sync_runs(country_code, started_at, status) VALUES (?, ?, 'running')",
            (country, now.isoformat()),
        ).lastrowid

    def fail(message: str) -> str:
        message = api.redact(message, secret)[:500]
        with session(settings.db_path) as conn:
            conn.execute(
                "UPDATE country_sync_runs SET status='error', finished_at=?, requests_made=?, error=? WHERE id=?",
                (datetime.now(UTC).isoformat(), client.requests_made - before_requests, message, run_id),
            )
        log.error("Country sync %s failed: %s", country, message)
        return message

    try:
        today = now.astimezone(ZoneInfo(COUNTRY_TIMEZONES[country])).date()
        last_day = add_months(today, settings.window_months)
        result = api.fetch_competitions(client, country_settings, today - timedelta(days=api.LOOKBACK_DAYS), last_day)
        comps = result.competitions
        if not comps:
            raise FetchError("the competitions API listed no public competitions; keeping previous data")
        rows = [{**_row(c, run_id, settings.store_comments), "country_code": country} for c in comps]
        with session(settings.db_path) as conn:
            existing = {r["id"]: r for r in conn.execute(
                "SELECT id, course_id, course_name, lat FROM country_competitions WHERE country_code=?", (country,)
            )}
        unresolved = [r for r in rows if r["id"] not in existing or existing[r["id"]]["lat"] is None
                      or existing[r["id"]]["course_id"] != r["course_id"]
                      or existing[r["id"]]["course_name"] != r["course_name"]]
        updates = location_updates(client, country_settings, unresolved)
        with session(settings.db_path) as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM country_competitions WHERE country_code=? AND date_start BETWEEN ? AND ?",
                (country, today.isoformat(), last_day.isoformat()),
            ).fetchone()[0]
            current = sum(1 for c in comps if today <= c.date_start <= last_day)
            if count >= MIN_ROWS_FOR_DROP_CHECK and current * 2 < count:
                raise FetchError(f"competition count dropped from {count} to {current}; keeping previous data")
            conn.executemany(UPSERT_COUNTRY, rows)
            conn.execute("DELETE FROM country_competitions WHERE country_code=? AND seen_run IS NOT ?", (country, run_id))
            drop_finished(conn, today, country)
            compute_hidden(conn, country)
            conn.executemany(
                "UPDATE country_competitions SET lat=?, lng=?, location_source=?, location_note=? "
                "WHERE id=? AND country_code=? AND lat IS NULL",
                [(*update, country) for update in updates],
            )
            stored, missing = conn.execute(
                "SELECT COUNT(*), COUNT(CASE WHEN hidden_reason IS NULL AND lat IS NULL THEN 1 END) "
                "FROM country_competitions WHERE country_code=?", (country,),
            ).fetchone()
            conn.execute(
                "UPDATE country_sync_runs SET status='ok', finished_at=?, requests_made=?, competitions=?, "
                "without_coordinates=? WHERE id=?", (datetime.now(UTC).isoformat(),
                    client.requests_made - before_requests, stored, missing, run_id),
            )
        return {"status": "ok", "country": country, "competitions": stored, "without_coordinates": missing}
    except (FetchError, ParseError) as exc:
        return {"status": "error", "country": country, "error": fail(str(exc))}
    except Exception as exc:
        fail(f"{type(exc).__name__}: {exc}")
        raise
