"""Execute a single due country from the persistent batch schedule."""

from __future__ import annotations

from datetime import UTC, datetime
from collections.abc import Callable

from app.config import Settings
from app.metrix.batch import claim_country, finish_country, init_batch_tables
from app.metrix.client import CachingClient
from app.metrix.country_sync import sync_country
from app.metrix.sync import STATE


def run_due_country(
    settings: Settings,
    *,
    client: CachingClient | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> dict:
    """Claim and process at most one country; never bypass the persisted intervals.

    An interrupted claim remains running and requires explicit recovery after the
    operator has verified that no worker is still using the database.
    """
    if settings.metrix_integration_code is None:
        return {"status": "error", "error": "METRIX_INTEGRATION_CODE is not configured"}
    if not STATE.lock.acquire(blocking=False):
        return {"status": "running"}
    own_client = None
    claim = None
    success = False
    try:
        init_batch_tables(settings.db_path)
        started = clock()
        claim = claim_country(
            settings.db_path, started, settings.batch_interval_hours * 3600,
            settings.batch_country_interval_s,
        )
        if claim.status != "claimed":
            return {"status": claim.status, "country": claim.country, "retry_after_s": claim.retry_after_s}
        if claim.country is None:
            raise RuntimeError("claimed batch country is missing")
        STATE.running, STATE.started_at, STATE.last_error = True, started, None
        STATE.phase, STATE.done, STATE.total = "fetch", 0, 0
        if client is None:
            client = own_client = CachingClient(
                settings.cache_dir, settings.http_user_agent, settings.min_request_interval_s
            )
        result = sync_country(settings, claim.country, started, client)
        success = result["status"] == "ok"
        if not success:
            STATE.last_error = result.get("error")
        return result
    finally:
        try:
            if own_client is not None:
                own_client.close()
        finally:
            try:
                if claim is not None and claim.status == "claimed":
                    finish_country(settings.db_path, claim, clock(), success=success)
            finally:
                STATE.running, STATE.phase = False, ""
                STATE.lock.release()
