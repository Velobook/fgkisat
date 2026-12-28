"""Reserve and execute a publication cycle with durable external checkpointing.

The caller must persist the database after reserve() and before execute(). Independent
copies still require external serialization and durable coordination across runners.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime

from app.config import Settings
from app.metrix.client import CachingClient
from app.metrix.cycle_runner import coordinator_for, run_country_cycle
from app.metrix.sync_coordinator import CycleReservation


def reserve(settings: Settings, now: datetime) -> CycleReservation:
    """Reserve a complete cycle without sending requests."""
    if settings.metrix_integration_code is None:
        raise ValueError("METRIX_INTEGRATION_CODE is not configured")
    coordinator = coordinator_for(settings)
    coordinator.initialize()
    return coordinator.reserve_cycle(now)


def execute(settings: Settings, claim: CycleReservation, *, client: CachingClient | None = None,
            clock: Callable[[], datetime] = lambda: datetime.now(UTC),
            sleep: Callable[[float], None] = time.sleep) -> dict:
    """Execute a checkpointed complete cycle at most once per shared database."""
    if claim.status != "reserved" or claim.cycle_id is None:
        raise ValueError("invalid publication claim")
    return run_country_cycle(settings, reservation=claim, client=client, clock=clock, sleep=sleep)
