"""Compatibility entry point for the complete country-cycle runner."""

from __future__ import annotations

import time
from collections.abc import Callable
from datetime import UTC, datetime

from app.config import Settings
from app.metrix.client import CachingClient
from app.metrix.cycle_runner import run_country_cycle


def run_due_country(
    settings: Settings,
    *,
    client: CachingClient | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    sleep: Callable[[float], None] = time.sleep,
) -> dict:
    """Run the next eligible complete cycle, rather than a single country."""
    return run_country_cycle(settings, client=client, clock=clock, sleep=sleep)
