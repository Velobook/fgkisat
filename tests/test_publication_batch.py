"""Publication jobs checkpoint a reservation before any external request."""

from datetime import timedelta

import httpx
import pytest

from app.db import connect, session
from app.metrix.batch import Claim
from app.metrix.publication_batch import execute, reserve
from tests.test_sync import NOW, STORED, env  # noqa: F401


def test_reservation_survives_checkpoint_and_blocks_restart(env, tmp_path):  # noqa: F811
    claim = reserve(env.settings, NOW)
    assert claim.country == "FI" and claim.status == "claimed"
    assert env.metrix.api_requests() == []
    snapshot = tmp_path / "snapshot.db"
    source = connect(env.settings.db_path)
    target = connect(snapshot)
    source.backup(target)
    source.close()
    target.close()
    restarted = env.settings.model_copy(update={"data_dir": tmp_path})
    # The backup is restored as the normal database path of the new job.
    snapshot.replace(restarted.db_path)
    assert reserve(restarted, NOW + timedelta(hours=12)).status == "running"


def test_execute_fetches_reserved_country_and_enforces_intervals(env):  # noqa: F811
    claim = reserve(env.settings, NOW)
    result = execute(env.settings, claim, client=env.client, clock=lambda: NOW)
    assert result["status"] == "ok" and result["country"] == "FI"
    assert len(env.metrix.api_requests()) == 1
    assert env.metrix.api_requests()[0].url.params["country_code"] == "FI"
    with session(env.settings.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM country_competitions WHERE country_code='FI'").fetchone()[0] == len(STORED)
        assert conn.execute("SELECT status FROM sync_batch_countries").fetchone()[0] == "ok"
    assert reserve(env.settings, NOW + timedelta(seconds=599)).retry_after_s == 1
    with pytest.raises(ValueError, match="not running"):
        execute(env.settings, claim, client=env.client)


def test_failed_country_does_not_destroy_previous_dataset(env):  # noqa: F811
    claim = reserve(env.settings, NOW)
    assert execute(env.settings, claim, client=env.client, clock=lambda: NOW)["status"] == "ok"
    then = NOW + timedelta(minutes=10)
    claim = reserve(env.settings, then)
    env.metrix.api_error = httpx.ConnectError
    assert execute(env.settings, claim, client=env.client, clock=lambda: then)["status"] == "error"
    with session(env.settings.db_path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM country_competitions WHERE country_code='FI'").fetchone()[0] == len(STORED)
        assert [r[0] for r in conn.execute("SELECT status FROM sync_batch_countries ORDER BY rowid")] == ["ok", "error"]


def test_invalid_claim_never_fetches(env):  # noqa: F811
    with pytest.raises(ValueError, match="invalid publication claim"):
        execute(env.settings, Claim("waiting"), client=env.client)
    assert env.metrix.api_requests() == []
