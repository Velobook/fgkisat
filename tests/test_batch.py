from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.metrix.batch import COUNTRIES, claim_country, finish_country, init_batch_tables
from tests.conftest import make_settings

NOW = datetime(2026, 12, 24, 12, tzinfo=UTC)


@pytest.fixture
def database(tmp_path):
    path = tmp_path / "batch.db"
    init_batch_tables(path)
    return path


def test_five_countries_are_separated_by_ten_minutes_and_batches_by_six_hours(database):
    for i, country in enumerate(COUNTRIES):
        now = NOW + timedelta(minutes=10 * i)
        claim = claim_country(database, now)
        assert (claim.status, claim.country) == ("claimed", country)
        assert claim_country(database, now).status == "running"
        finish_country(database, claim, now + timedelta(seconds=2), success=i != 2)
        if i < 4:
            waiting = claim_country(database, now + timedelta(minutes=9, seconds=59))
            assert (waiting.status, waiting.retry_after_s) == ("waiting", 1)
    waiting = claim_country(database, NOW + timedelta(hours=5, minutes=59))
    assert (waiting.status, waiting.retry_after_s) == ("waiting", 60)
    assert claim_country(database, NOW + timedelta(hours=6)).country == "FI"


def test_intervals_are_configurable(database):
    first = claim_country(database, NOW, batch_interval_s=20, country_interval_s=5)
    finish_country(database, first, NOW, success=True)
    assert claim_country(database, NOW + timedelta(seconds=4), 20, 5).retry_after_s == 1
    assert claim_country(database, NOW + timedelta(seconds=5), 20, 5).country == "EE"


def test_batch_settings_have_valid_defaults_and_can_be_configured(tmp_path):
    defaults = make_settings(tmp_path)
    assert defaults.batch_interval_hours == 6
    assert defaults.batch_country_interval_s == 600
    custom = make_settings(tmp_path, batch_interval_hours=4.5, batch_country_interval_s=120)
    assert custom.batch_interval_hours == 4.5 and custom.batch_country_interval_s == 120
    for name in ("batch_interval_hours", "batch_country_interval_s"):
        for value in (0, -1, float("nan"), float("inf")):
            with pytest.raises(ValidationError):
                make_settings(tmp_path, **{name: value})


def test_claim_is_atomic_between_workers(database):
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims = list(pool.map(lambda _: claim_country(database, NOW), range(2)))
    assert sorted(claim.status for claim in claims) == ["claimed", "running"]
    assert {claim.country for claim in claims} == {"FI"}


def test_interrupted_claim_must_be_resolved_explicitly(database):
    claim = claim_country(database, NOW)
    assert claim_country(database, NOW + timedelta(days=1)).status == "running"
    finish_country(database, claim, NOW + timedelta(days=1), success=False)
    assert claim_country(database, NOW + timedelta(days=1)).country == "EE"


def test_rejects_invalid_timestamps_and_duplicate_completion(database):
    with pytest.raises(ValueError):
        claim_country(database, datetime(2026, 1, 1))
    for value in (float("nan"), float("inf"), -1):
        with pytest.raises(ValueError):
            claim_country(database, NOW, country_interval_s=value)
        with pytest.raises(ValueError):
            claim_country(database, NOW, batch_interval_s=value)
    claim = claim_country(database, NOW)
    with pytest.raises(ValueError):
        finish_country(database, claim, NOW - timedelta(seconds=1), success=True)
    finish_country(database, claim, NOW, success=True)
    with pytest.raises(ValueError):
        finish_country(database, claim, NOW, success=True)
