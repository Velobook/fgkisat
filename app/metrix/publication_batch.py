"""Two-phase batch execution for publication jobs with durable external checkpoints.

The caller must persist the database after reserve() and before execute(). If a job
stops after the checkpoint, the running claim remains blocked until explicitly resolved.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime

from app.config import Settings
from app.db import session
from app.metrix.batch import Claim, claim_country, finish_country, init_batch_tables
from app.metrix.client import CachingClient
from app.metrix.country_sync import sync_country


def reserve(settings: Settings, now: datetime) -> Claim:
    """Reserve a country, without sending any requests."""
    if settings.metrix_integration_code is None:
        raise ValueError("METRIX_INTEGRATION_CODE is not configured")
    init_batch_tables(settings.db_path)
    return claim_country(settings.db_path, now, settings.batch_interval_hours * 3600,
                         settings.batch_country_interval_s)


def execute(settings: Settings, claim: Claim, *, client: CachingClient | None = None,
            clock: Callable[[], datetime] = lambda: datetime.now(UTC)) -> dict:
    """Execute a previously checkpointed claim. The caller must serialize job execution."""
    if claim.status != "claimed" or claim.country is None or claim.batch_id is None:
        raise ValueError("invalid publication claim")
    with session(settings.db_path) as conn:
        row = conn.execute(
            "SELECT started_at FROM sync_batch_countries WHERE batch_id=? AND country_code=? AND status='running'",
            (claim.batch_id, claim.country),
        ).fetchone()
    if row is None:
        raise ValueError("publication claim is not running")
    started = datetime.fromisoformat(row["started_at"])
    own_client = None
    success = False
    try:
        if client is None:
            client = own_client = CachingClient(
                settings.cache_dir, settings.http_user_agent, settings.min_request_interval_s
            )
        result = sync_country(settings, claim.country, started, client)
        success = result["status"] == "ok"
        return result
    finally:
        try:
            if own_client is not None:
                own_client.close()
        finally:
            finish_country(settings.db_path, claim, clock(), success=success)
