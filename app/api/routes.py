from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app import settings_store
from app.config import get_settings
from app.db import last_successful_sync, latest_sync, session
from app.filters import Criteria, apply_filters, build_view, summarize_series
from app.geo import geocode, routing
from app.geo.distance import Point
from app.metrix.client import FetchError
from app.metrix.country_sync import COUNTRY_TIMEZONES
from app.metrix.cycle_runner import run_country_cycle
from app.metrix.sync import STATE, add_months

Country = Literal["FI", "EE", "LV", "LT", "FR"]
router = APIRouter(prefix="/api")


def _load_views(now: datetime, country: Country | None = None):
    s = get_settings()
    home = settings_store.get_home_point(s.settings_file)
    with session(s.db_path) as conn:
        if country is None:
            rows = [dict(r) for r in conn.execute("SELECT * FROM competitions")]
        else:
            rows = [dict(r) for r in conn.execute(
                "SELECT * FROM country_competitions WHERE country_code=?", (country,)
            )]
    provider, driving_status = None, "disabled" if not s.driving_enabled else "no_home"
    if home and s.driving_enabled:
        dests = []
        for r in rows:
            if r["lat"] is not None and r["lng"] is not None:
                try:
                    dests.append(Point(r["lat"], r["lng"]))
                except ValueError:
                    pass
        table, driving_status = routing.ensure_table(s, home, dests)
        if table:
            provider = routing.DrivingProvider(table)
    return ([build_view(r, now, home, provider=provider, base_url=s.metrix_base_url,
                        country_code=country or s.country_code) for r in rows], home, driving_status)


@router.get("/competitions")
def competitions(
    date_from: date | None = None,
    date_to: date | None = None,
    min_days: int | None = Query(None, ge=1),
    max_days: int | None = Query(None, ge=1),
    max_km: float | None = Query(None, gt=0),
    registration: Literal["open", "not_open", "any"] = "any",
    include_hidden: bool = False,
    series: str | None = Query(None, max_length=300),
    weekends_only: bool = False,
    country_code: Country | None = None,
):
    now = datetime.now(UTC)
    views, home, driving_status = _load_views(now, country_code)
    crit = Criteria(
        date_from=date_from,
        date_to=date_to,
        min_days=min_days,
        max_days=max_days,
        max_km=max_km if home else None,
        registration=registration,
        include_hidden=include_hidden,
        series=series or None,
        weekends_only=weekends_only,
    )
    res = apply_filters(views, crit)
    visible = [v for v in views if not v.hidden_reason]
    parents = {
        v.name: {"id": v.id, "url": v.url}
        for v in views
        if v.hidden_reason == "series_parent"
    }
    return {
        "series": summarize_series(res.items, parents),
        "without_location": sum(1 for v in res.items if v.lat is None),
        "visible_total": len(visible),
        "count": len(res.items),
        "total": res.total_before_filters,
        "excluded_unknown": res.excluded_unknown,
        "has_home": home is not None,
        "driving_status": driving_status,
        "distance_kind": "driving" if any(v.distance_kind == "driving" for v in res.items) else "straight_line",
        "max_km_applied": crit.max_km is not None,
        "items": [v.to_dict() for v in res.items],
    }


class HomeIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    label: str | None = None


@router.get("/home")
def get_home():
    return settings_store.get_home(get_settings().settings_file)


@router.put("/home")
def put_home(h: HomeIn):
    return settings_store.set_home(get_settings().settings_file, h.lat, h.lng, h.label)


@router.delete("/home")
def delete_home():
    settings_store.clear_home(get_settings().settings_file)
    return {"ok": True}


@router.get("/geocode")
def geocode_search(
    q: str = Query(..., min_length=2, max_length=200),
    language: Literal["fi", "en", "fr", "et", "lv", "lt"] = "fi",
    country_code: Country | None = None,
):
    try:
        settings = get_settings()
        if country_code is not None:
            settings = settings.model_copy(update={"country_code": country_code})
        return geocode.search(settings, q, language=language)
    except FetchError as e:
        raise HTTPException(502, "Address search failed") from e


@router.get("/route")
def route(competition_id: int, country_code: Country | None = None):
    """Driving route from home to a competition's venue: {km, minutes, coords: [[lat, lng], ...]}."""
    s = get_settings()
    home = settings_store.get_home_point(s.settings_file)
    if not home:
        raise HTTPException(404, "Home location not set")
    if not s.driving_enabled:
        raise HTTPException(404, "Driving routes disabled")
    with session(s.db_path) as conn:
        if country_code is None:
            row = conn.execute("SELECT lat, lng FROM competitions WHERE id=?", (competition_id,)).fetchone()
        else:
            row = conn.execute(
                "SELECT lat, lng FROM country_competitions WHERE country_code=? AND id=?",
                (country_code, competition_id),
            ).fetchone()
    if not row or row["lat"] is None or row["lng"] is None:
        raise HTTPException(404, "Competition has no known location")
    try:
        return routing.get_route(s, home, Point(row["lat"], row["lng"]))
    except (routing.RoutingError, ValueError) as e:
        raise HTTPException(502, "Route not available") from e


@router.get("/status")
def status(country_code: Country | None = None):
    s = get_settings()
    with session(s.db_path) as conn:
        if country_code is None:
            ok = last_successful_sync(conn)
            last = latest_sync(conn)
        else:
            ok = conn.execute(
                "SELECT * FROM country_sync_runs WHERE country_code=? AND status='ok' ORDER BY id DESC LIMIT 1",
                (country_code,),
            ).fetchone()
            last = conn.execute(
                "SELECT * FROM country_sync_runs WHERE country_code=? ORDER BY id DESC LIMIT 1", (country_code,)
            ).fetchone()
        batch_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sync_batch_countries'"
        ).fetchone()
        pending = conn.execute(
            "SELECT country_code FROM sync_batch_countries WHERE status='running' LIMIT 1"
        ).fetchone() if batch_exists else None
        cycle_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='competition_sync_attempts'"
        ).fetchone()
        if pending is None and cycle_exists:
            pending = conn.execute(
                "SELECT country_code FROM competition_sync_attempts WHERE status='running' LIMIT 1"
            ).fetchone()
        legacy_available = conn.execute("SELECT 1 FROM competitions LIMIT 1").fetchone() is not None
        country_available = conn.execute(
            "SELECT 1 FROM country_sync_runs WHERE status='ok' LIMIT 1"
        ).fetchone() is not None
    today = datetime.now(ZoneInfo(COUNTRY_TIMEZONES[country_code])).date() if country_code else date.today()
    return {
        "last_success_at": ok["finished_at"] if ok else None,
        "without_coordinates": ok["without_coordinates"] if ok else None,
        "last_run": dict(last) if last else None,
        "sync": STATE.snapshot(),
        "batch_pending_country": pending["country_code"] if pending else None,
        "legacy_available": legacy_available,
        "country_available": country_available,
        "window": {"from": today.isoformat(), "to": add_months(today, s.window_months).isoformat()},
        "sync_interval_hours": s.sync_cycle_interval_hours,
        "manual_refresh_cooldown_s": int(s.sync_cycle_interval_hours * 3600),
    }


@router.post("/refresh", status_code=202)
def refresh():
    """Run a complete due cycle under the automatic scheduler's reservation."""
    result = run_country_cycle(get_settings())
    if result["status"] == "waiting":
        return {"started": False, "reason": "cooldown", "retry_after_s": result["retry_after_s"]}
    if result["status"] == "running":
        return {"started": False, "reason": "already_running"}
    if result["status"] != "ok":
        raise HTTPException(502, result.get("error", "Country sync failed"))
    return {"started": True, "countries": result["countries"]}
