"""Publication jobs checkpoint a complete-cycle reservation before any request."""

from datetime import timedelta

import httpx
import pytest

from app.db import connect, session
from app.metrix import cycle_runner
from app.metrix.publication_batch import execute, reserve
from app.metrix.sync_coordinator import CycleReservation
from tests.test_sync import NOW, STORED, env  # noqa: F401


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += timedelta(seconds=seconds)


def test_reservation_survives_checkpoint_and_blocks_restart(env, tmp_path):  # noqa: F811
    claim = reserve(env.settings, NOW)
    assert claim.status == "reserved" and claim.cycle_id
    assert env.metrix.api_requests() == []
    snapshot = tmp_path / "snapshot.db"
    source = connect(env.settings.db_path)
    target = connect(snapshot)
    source.backup(target)
    source.close()
    target.close()
    restarted = env.settings.model_copy(update={"data_dir": tmp_path})
    snapshot.replace(restarted.db_path)
    assert reserve(restarted, NOW + timedelta(hours=12)).status == "running"


def test_execute_fetches_complete_cycle_and_enforces_interval(env):  # noqa: F811
    claim = reserve(env.settings, NOW)
    clock = Clock(NOW)
    result = execute(env.settings, claim, client=env.client, clock=clock, sleep=clock.sleep)
    assert result["status"] == "ok" and all(result["countries"].values())
    assert [r.url.params["country_code"] for r in env.metrix.api_requests()] == ["FI", "EE", "LV", "LT", "FR"]
    assert clock.now == NOW + timedelta(seconds=8)
    with session(env.settings.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM country_competitions WHERE country_code='FI'").fetchone()[0] == len(STORED)
        assert conn.execute("SELECT status FROM competition_sync_cycles").fetchone()[0] == "completed"
    assert reserve(env.settings, NOW + timedelta(hours=3, seconds=-1)).retry_after_s == 1
    with pytest.raises(ValueError, match="not running"):
        execute(env.settings, claim, client=env.client)


def test_failed_country_preserves_data_and_cycle_continues(env, monkeypatch):  # noqa: F811
    clock = Clock(NOW)
    assert execute(env.settings, reserve(env.settings, NOW), client=env.client, clock=clock, sleep=clock.sleep)["status"] == "ok"
    with session(env.settings.db_path) as conn:
        before = [tuple(row) for row in conn.execute("SELECT * FROM country_competitions WHERE country_code='EE' ORDER BY id")]
    actual = cycle_runner.sync_country

    def fail_ee(settings, country, now, client):
        env.metrix.api_error = httpx.ConnectError if country == "EE" else None
        return actual(settings, country, now, client)

    monkeypatch.setattr(cycle_runner, "sync_country", fail_ee)
    clock.now = NOW + timedelta(hours=3)
    result = execute(env.settings, reserve(env.settings, clock.now), client=env.client, clock=clock, sleep=clock.sleep)
    assert result["countries"] == {"FI": True, "EE": False, "LV": True, "LT": True, "FR": True}
    with session(env.settings.db_path) as conn:
        assert [tuple(row) for row in conn.execute("SELECT * FROM country_competitions WHERE country_code='EE' ORDER BY id")] == before


def test_invalid_claim_never_fetches(env):  # noqa: F811
    with pytest.raises(ValueError, match="invalid publication claim"):
        execute(env.settings, CycleReservation("waiting"), client=env.client)
    assert env.metrix.api_requests() == []
