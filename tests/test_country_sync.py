"""Exercise country-scoped updates with the real Metrix parser and a fake transport."""

import json
from datetime import timedelta

import httpx
import pytest

from app.db import session
from app.metrix.batch_runner import run_due_country
from app.metrix.country_sync import sync_country
from tests.test_sync import NOW, STORED, api_doc, api_rows, env  # noqa: F401


@pytest.fixture
def isolated_country_primitive(monkeypatch):
    # This fixture is limited to storage primitive tests using the fake transport.
    monkeypatch.setattr("app.metrix.api.validate_request_context", lambda settings: None)
    monkeypatch.setattr("app.metrix.client.consume_competition_request", lambda country: None)


def test_country_fetch_is_isolated_even_with_identical_metrix_ids(env, isolated_country_primitive):  # noqa: F811
    assert sync_country(env.settings, "FI", NOW, env.client)["status"] == "ok"
    env.metrix.api_text = api_doc(api_rows(**{"9100001": {"Name": "France competition"}}))
    assert sync_country(env.settings, "FR", NOW + timedelta(minutes=10), env.client)["status"] == "ok"
    assert [r.url.params["country_code"] for r in env.metrix.api_requests()] == ["FI", "FR"]
    with session(env.settings.db_path) as conn:
        names = {r["country_code"]: r["name"] for r in conn.execute(
            "SELECT country_code, name FROM country_competitions WHERE id=9100001"
        )}
        assert names == {"FI": "Talin talvikisa", "FR": "France competition"}
        assert conn.execute("SELECT COUNT(*) FROM country_competitions WHERE country_code='FI'").fetchone()[0] == len(STORED)
        assert conn.execute("SELECT COUNT(*) FROM competitions").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM country_sync_runs WHERE status='ok'").fetchone()[0] == 2
        assert conn.execute(
            "SELECT lat FROM country_competitions WHERE country_code='FI' AND id=9100001"
        ).fetchone()[0] is not None
        conn.execute("UPDATE country_competitions SET lat=48.86, lng=2.35 WHERE country_code='FR' AND id=9100001")
    assert sync_country(env.settings, "FI", NOW + timedelta(hours=6), env.client)["status"] == "ok"
    with session(env.settings.db_path) as conn:
        assert tuple(conn.execute(
            "SELECT lat, lng FROM country_competitions WHERE country_code='FR' AND id=9100001"
        ).fetchone()) == (48.86, 2.35)


def test_failed_and_partial_country_fetch_preserves_all_existing_data(env, isolated_country_primitive):  # noqa: F811
    assert sync_country(env.settings, "FI", NOW, env.client)["status"] == "ok"
    assert sync_country(env.settings, "FR", NOW, env.client)["status"] == "ok"
    env.metrix.api_text = api_doc(api_rows(drop=[int(r["ID"]) for r in json.loads(env.metrix.api_text)["Competitions"][2:]]))
    assert sync_country(env.settings, "FI", NOW + timedelta(hours=6), env.client)["status"] == "error"
    env.metrix.api_error = httpx.ConnectError
    assert sync_country(env.settings, "FR", NOW + timedelta(hours=6), env.client)["status"] == "error"
    with session(env.settings.db_path) as conn:
        assert [(r[0], r[1]) for r in conn.execute(
            "SELECT country_code, COUNT(*) FROM country_competitions GROUP BY country_code ORDER BY country_code"
        )] == [("FI", len(STORED)), ("FR", len(STORED))]
        assert conn.execute("SELECT COUNT(*) FROM country_sync_runs WHERE status='error'").fetchone()[0] == 2


def test_location_exception_keeps_previous_country_data(env, monkeypatch, isolated_country_primitive):  # noqa: F811
    assert sync_country(env.settings, "FI", NOW, env.client)["status"] == "ok"
    with session(env.settings.db_path) as conn:
        before = [tuple(r) for r in conn.execute("SELECT * FROM country_competitions ORDER BY id")]
    env.metrix.api_text = api_doc(api_rows(**{"9100001": {"Name": "Changed competition"}}))

    def fail(*args):
        raise RuntimeError("location failure")

    monkeypatch.setattr("app.metrix.country_sync.location_updates", fail)
    with pytest.raises(RuntimeError, match="location failure"):
        sync_country(env.settings, "FI", NOW + timedelta(hours=6), env.client)
    with session(env.settings.db_path) as conn:
        assert [tuple(r) for r in conn.execute("SELECT * FROM country_competitions ORDER BY id")] == before
        assert conn.execute("SELECT status FROM country_sync_runs ORDER BY id DESC LIMIT 1").fetchone()[0] == "error"


def test_failure_after_writes_rolls_back_country_transaction(env, monkeypatch, isolated_country_primitive):  # noqa: F811
    assert sync_country(env.settings, "FI", NOW, env.client)["status"] == "ok"
    with session(env.settings.db_path) as conn:
        before = [tuple(r) for r in conn.execute("SELECT * FROM country_competitions ORDER BY id")]
    env.metrix.api_text = api_doc(api_rows(**{"9100001": {"Name": "Changed competition"}}))

    def fail(*args):
        raise RuntimeError("storage failure")

    monkeypatch.setattr("app.metrix.country_sync.compute_hidden", fail)
    with pytest.raises(RuntimeError, match="storage failure"):
        sync_country(env.settings, "FI", NOW + timedelta(hours=6), env.client)
    with session(env.settings.db_path) as conn:
        assert [tuple(r) for r in conn.execute("SELECT * FROM country_competitions ORDER BY id")] == before
        assert conn.execute("SELECT status FROM country_sync_runs ORDER BY id DESC LIMIT 1").fetchone()[0] == "error"


def test_batch_runner_runs_cycle_and_records_failures(env):  # noqa: F811
    settings = env.settings.model_copy(update={"country_request_delay_seconds": 0})

    def run(now):
        return run_due_country(settings, client=env.client, clock=lambda: now)

    assert run(NOW)["status"] == "ok"
    assert run(NOW + timedelta(hours=3, seconds=-1))["retry_after_s"] == 1
    env.metrix.api_error = httpx.ConnectError
    assert run(NOW + timedelta(hours=3))["status"] == "error"
    assert [r.url.params["country_code"] for r in env.metrix.api_requests()] == ["FI", "EE", "LV", "LT", "FR"] * 2
    with session(env.settings.db_path) as conn:
        assert [tuple(r) for r in conn.execute(
            "SELECT country_code, status FROM competition_sync_attempts ORDER BY rowid"
        )] == [(country, status) for status in ("ok", "error") for country in ("FI", "EE", "LV", "LT", "FR")]


def test_batch_runner_records_unexpected_failure(env, monkeypatch):  # noqa: F811
    def fail(*args):
        raise RuntimeError("unexpected failure")

    monkeypatch.setattr("app.metrix.cycle_runner.sync_country", fail)
    with pytest.raises(RuntimeError, match="unexpected failure"):
        run_due_country(env.settings, client=env.client, clock=lambda: NOW)
    with session(env.settings.db_path) as conn:
        assert conn.execute("SELECT status FROM competition_sync_attempts").fetchone()[0] == "running"
    assert run_due_country(env.settings, client=env.client, clock=lambda: NOW + timedelta(days=1))["status"] == "running"
