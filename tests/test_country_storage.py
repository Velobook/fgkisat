"""Country storage is additive until the multi-country sync is wired in."""

import sqlite3

import pytest

from app.db import connect, init_db, session


def test_init_preserves_legacy_data_and_keeps_country_data_separate(tmp_path):
    path = tmp_path / "app.db"
    init_db(path)
    with session(path) as conn:
        conn.execute("INSERT INTO competitions(id, name, date_start) VALUES (1, 'legacy', '2027-01-01')")
        conn.execute("INSERT INTO sync_runs(started_at, status) VALUES ('2026-01-01T00:00:00+00:00', 'ok')")
        conn.execute("DROP TABLE country_competitions")
        conn.execute("DROP TABLE country_sync_runs")
    # Simulate the original version-2 database: its data has no trustworthy country tag.
    init_db(path)
    with session(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM country_competitions").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM country_sync_runs").fetchone()[0] == 0
        conn.executemany(
            "INSERT INTO country_competitions(country_code, id, name, date_start) VALUES (?, 1, ?, '2027-01-01')",
            [("FI", "Finland"), ("FR", "France")],
        )
    init_db(path)
    with session(path) as conn:
        assert conn.execute("SELECT name FROM competitions WHERE id=1").fetchone()[0] == "legacy"
        assert conn.execute("SELECT COUNT(*) FROM sync_runs").fetchone()[0] == 1
        assert [(r["country_code"], r["name"]) for r in conn.execute(
            "SELECT country_code, name FROM country_competitions ORDER BY country_code"
        )] == [("FI", "Finland"), ("FR", "France")]
        conn.execute("DELETE FROM country_competitions WHERE country_code=?", ("FI",))
        assert conn.execute("SELECT name FROM country_competitions WHERE country_code='FR'").fetchone()[0] == "France"


def test_country_and_sync_run_constraints(tmp_path):
    path = tmp_path / "app.db"
    init_db(path)
    conn = connect(path)
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO country_competitions(country_code, id, name, date_start) VALUES ('ZZ', 1, 'x', '2027-01-01')")
        conn.execute("INSERT INTO country_sync_runs(country_code, started_at, status) VALUES ('FI', '2026-01-01T00:00:00+00:00', 'ok')")
        run_id = conn.execute("SELECT id FROM country_sync_runs").fetchone()[0]
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO country_competitions(country_code, id, name, date_start, seen_run) VALUES ('FR', 1, 'x', '2027-01-01', ?)",
                (run_id,),
            )
        conn.execute(
            "INSERT INTO country_competitions(country_code, id, name, date_start, seen_run) VALUES ('FI', 1, 'x', '2027-01-01', ?)",
            (run_id,),
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO country_competitions(country_code, id, name, date_start) VALUES ('FI', 1, 'y', '2027-01-01')")
    finally:
        conn.close()
