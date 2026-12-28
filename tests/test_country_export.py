"""Multi-country export keeps datasets and freshness separate."""

import json

import pytest

from app import export as export_mod
from app.db import connect, init_db
from app.export import ExportError, build_country_export, export_countries, write_json_atomic
from tests.conftest import make_settings


def test_export_country_data_and_last_failure_without_private_fields(tmp_path):
    settings = make_settings(tmp_path)
    init_db(settings.db_path)
    conn = connect(settings.db_path)
    for country, name in [("FI", "Finland"), ("FR", "France")]:
        run = conn.execute(
            "INSERT INTO country_sync_runs(country_code, started_at, finished_at, status) VALUES (?, ?, ?, 'ok')",
            (country, "2026-01-01T23:30:00+00:00", "2026-01-01T23:31:00+00:00"),
        ).lastrowid
        conn.execute(
            "INSERT INTO country_competitions(country_code, id, name, date_start, seen_run, comment) "
            "VALUES (?, 7, ?, '2026-02-01', ?, 'private comment')", (country, name, run)
        )
    conn.execute(
        "INSERT INTO country_sync_runs(country_code, started_at, status, error) VALUES ('FR', ?, 'error', 'private error')",
        ("2026-01-02T00:00:00+00:00",),
    )
    conn.commit()
    document = build_country_export(conn, settings)
    conn.close()
    assert document["schema_version"] == 4
    assert list(document["countries"]) == ["FI", "EE", "LV", "LT", "FR"]
    fi, fr, ee = (document["countries"][country] for country in ("FI", "FR", "EE"))
    assert fi["window"]["from"] == "2026-01-02"
    assert fr["window"]["from"] == "2026-01-02"
    assert fi["competitions"][0]["name"] == "Finland"
    assert fr["competitions"][0]["name"] == "France"
    assert fr["last_run_status"] == "error" and fr["generated_at"] == "2026-01-01T23:31:00+00:00"
    assert ee == {"generated_at": None, "window": None, "last_run_status": None, "competitions": []}
    path = tmp_path / "competitions.json"
    write_json_atomic(document, path)
    text = path.read_text(encoding="utf-8")
    assert "private comment" not in text and "private error" not in text
    assert json.loads(text) == document


def test_site_export_snapshot_uses_country_data_without_metrix(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    init_db(settings.db_path)
    with connect(settings.db_path) as conn:
        conn.execute("INSERT INTO country_sync_runs(country_code, started_at, finished_at, status) "
                     "VALUES ('FI', '2026-01-01T00:00:00+00:00', '2026-01-01T00:01:00+00:00', 'ok')")
        conn.execute("INSERT INTO country_competitions(country_code, id, name, date_start, seen_run) "
                     "VALUES ('FI', 1, 'Event', '2026-02-01', 1)")
    monkeypatch.setattr(export_mod, "get_settings", lambda: settings)
    site = tmp_path / "site"
    assert export_mod.main(["--site-dir", str(site), "--country-snapshot", "--no-sync"]) == 0
    data = json.loads((site / "data" / "competitions.json").read_text(encoding="utf-8"))
    assert data["schema_version"] == 4 and data["countries"]["FI"]["competitions"][0]["name"] == "Event"
    assert (site / "store.js").is_file()
    assert export_mod.main(["--site-dir", str(site), "--country-snapshot"]) == 0
    with pytest.raises(SystemExit):
        export_mod.main(["--site-dir", str(site), "--country-snapshot", "--sync"])


def test_empty_country_export_preserves_existing_file(tmp_path):
    settings = make_settings(tmp_path)
    out = tmp_path / "old.json"
    out.write_text("previous", encoding="utf-8")
    with pytest.raises(ExportError, match="no successful country sync"):
        export_countries(settings, out)
    assert out.read_text(encoding="utf-8") == "previous"
