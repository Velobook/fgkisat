"""The local version's scheduler must not send requests more often than Metrix allows.

Skipped where FastAPI is not installed (the publish job)."""

import logging
import threading
from datetime import UTC, datetime, timedelta

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from app import main  # noqa: E402
from app.db import connect, init_db  # noqa: E402
from tests.conftest import make_settings  # noqa: E402


def add_run(settings, started_at: datetime, status: str, requests_made: int) -> None:
    conn = connect(settings.db_path)
    conn.execute(
        "INSERT INTO sync_runs (started_at, finished_at, status, requests_made) VALUES (?, ?, ?, ?)",
        (started_at.isoformat(), started_at.isoformat(), status, requests_made),
    )
    conn.commit()
    conn.close()


@pytest.fixture
def local(tmp_path, monkeypatch):
    s = make_settings(tmp_path, country_request_delay_seconds=0)
    init_db(s.db_path)
    calls = []

    def failing_sync(settings, country, now, client):
        calls.append(country)
        return {"status": "error", "country": country, "error": "test failure"}

    monkeypatch.setattr(main, "get_settings", lambda: s)
    monkeypatch.setattr("app.metrix.cycle_runner.sync_country", failing_sync)
    return s, calls


def test_a_failed_fetch_is_not_retried_at_every_check(local):
    _, calls = local
    for _ in range(3):
        main._tick()
    assert calls == ["FI", "EE", "LV", "LT", "FR"]


def test_recent_legacy_request_delays_first_batch(local):
    s, calls = local
    add_run(s, datetime.now(UTC) - timedelta(hours=2), "ok", 2)
    main._tick()
    assert calls == []


def test_scheduler_logs_exception_type_without_secret(local, monkeypatch, caplog):
    s, _ = local
    secret = s.metrix_integration_code.get_secret_value()

    def fail(_):
        raise RuntimeError(f"sensitive URL containing {secret}")

    monkeypatch.setattr(main, "run_country_cycle", fail)
    with caplog.at_level(logging.ERROR, logger="app"):
        main._tick()
    assert any("RuntimeError" in record.message for record in caplog.records)
    assert secret not in caplog.text


def test_legacy_failure_without_requests_does_not_delay_first_batch(local):
    s, calls = local
    add_run(s, datetime.now(UTC) - timedelta(minutes=5), "error", 0)
    main._tick()
    assert calls == ["FI", "EE", "LV", "LT", "FR"]


@pytest.mark.parametrize("auto_sync", [True, False])
def test_auto_sync_setting_controls_the_scheduler(tmp_path, monkeypatch, auto_sync):
    s = make_settings(tmp_path, auto_sync=auto_sync)
    ran = threading.Event()
    monkeypatch.setattr(main, "get_settings", lambda: s)
    monkeypatch.setattr(main, "_scheduler", lambda stop: ran.set())
    with TestClient(main.app):
        pass
    assert ran.wait(2 if auto_sync else 0.2) is auto_sync


def test_automatic_sync_is_disabled_by_default(tmp_path, monkeypatch):
    s = make_settings(tmp_path)
    ran = threading.Event()
    monkeypatch.setattr(main, "get_settings", lambda: s)
    monkeypatch.setattr(main, "_scheduler", lambda stop: ran.set())
    with TestClient(main.app):
        pass
    assert not s.auto_sync and not ran.wait(0.2)


def test_without_the_integration_code_the_scheduler_does_not_start(tmp_path, monkeypatch, caplog):
    """Every scheduled run would fail before sending anything, and such a run does not delay
    the next: the server would log an error and add a run every 5 minutes, for good."""
    s = make_settings(tmp_path, auto_sync=True, metrix_integration_code="  ")  # blank in .env
    assert s.auto_sync and s.metrix_integration_code is None
    ran = threading.Event()
    monkeypatch.setattr(main, "get_settings", lambda: s)
    monkeypatch.setattr(main, "_scheduler", lambda stop: ran.set())
    with caplog.at_level(logging.WARNING, logger="app"):
        with TestClient(main.app):
            pass
    assert not ran.wait(0.2)
    assert any("METRIX_INTEGRATION_CODE" in m for m in caplog.messages)
