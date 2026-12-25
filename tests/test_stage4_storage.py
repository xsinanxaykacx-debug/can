"""Stage 4 storage, retention, and permanent-history guarantees."""
import sqlite3
from datetime import datetime, timedelta

import pytest

from storage import sqlite as storage_db


@pytest.fixture
def conn(tmp_path):
    storage_db.close_all()
    connection = storage_db.connect(str(tmp_path / "stage4.sqlite3"))
    try:
        yield connection
    finally:
        storage_db.close_all()


def _match(event_id="event-1", provider_id="sr-1", home="Home"):
    return {
        "date": "2026-12-25",
        "time": "12:00",
        "league": "Stage 4 League",
        "home": home,
        "away": "Away",
        "event_id": event_id,
        "sportradar_match_id": provider_id,
        "minute": "12",
        "last_score": "0-0",
        "active": True,
    }


def test_match_upsert_is_idempotent_for_provider_and_match_key(conn):
    first_id = storage_db.upsert_match(conn, _match(), "2026-12-25T12:00:00")
    second = _match()
    second.update(minute="13", last_score="1-0")
    second_id = storage_db.upsert_match(conn, second, "2026-12-25T12:01:00")

    assert second_id == first_id
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
    assert tuple(conn.execute(
        "SELECT minute, last_score FROM matches WHERE id=?", (first_id,)
    ).fetchone()) == ("13", "1-0")


@pytest.mark.parametrize(
    "column,value",
    [("event_id", "event-1"), ("sportradar_match_id", "sr-1")],
)
def test_provider_identity_unique_constraints_reject_raw_duplicate_insert(conn, column, value):
    storage_db.upsert_match(conn, _match(), "2026-12-25T12:00:00")
    duplicate = _match(event_id="event-other", provider_id="sr-other", home="Other")
    duplicate[column] = value

    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO matches(match_key, event_id, sportradar_match_id, date, time, home, away) "
            "VALUES(?, ?, ?, ?, ?, ?, ?)",
            (
                "2026-12-25|12:02|Other|Away",
                duplicate["event_id"],
                duplicate["sportradar_match_id"],
                duplicate["date"],
                duplicate["time"],
                duplicate["home"],
                duplicate["away"],
            ),
        )

    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1


def test_legacy_duplicate_provider_ids_are_preserved_but_new_duplicates_blocked(conn):
    storage_db.upsert_match(conn, _match(), "2026-12-25T12:00:00")
    conn.execute("DROP INDEX idx_matches_event_id_unique")
    conn.execute("DROP TRIGGER trg_matches_event_id_unique_insert")
    conn.execute(
        """INSERT INTO matches(match_key, event_id, date, time, home, away)
           VALUES(?, ?, ?, ?, ?, ?)""",
        ("2026-12-25|12:01|Legacy|Away", "event-1",
         "2026-12-25", "12:01", "Legacy", "Away"),
    )

    db_path = str(conn.execute("PRAGMA database_list").fetchone()[2])
    storage_db.close_all()
    reopened = storage_db.connect(db_path)
    try:
        assert reopened.execute(
            "SELECT COUNT(*) FROM matches WHERE event_id='event-1'"
        ).fetchone()[0] == 2
        assert reopened.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='index' "
            "AND name='idx_matches_event_id_unique'"
        ).fetchone()[0] == 0
        with pytest.raises(sqlite3.IntegrityError, match="duplicate matches.event_id"):
            reopened.execute(
                """INSERT INTO matches(match_key, event_id, date, time, home, away)
                   VALUES(?, ?, ?, ?, ?, ?)""",
                ("2026-12-25|12:02|New|Away", "event-1",
                 "2026-12-25", "12:02", "New", "Away"),
            )
    finally:
        storage_db.close_all()


def test_minute_upsert_preserves_one_complete_slot_per_minute(conn):
    match_id = storage_db.upsert_match(conn, _match(), "2026-12-25T12:00:00")
    storage_db.upsert_minute_slot(
        conn, match_id, "12", {"MIN": "12'", "SK": "0-0", "MS1": "2,10"},
        "2026-12-25T12:00:00",
    )
    storage_db.upsert_minute_slot(
        conn, match_id, "12", {"MIN": "12'", "SK": "1-0", "MS1": "2,00"},
        "2026-12-25T12:00:30",
    )

    rows = conn.execute(
        "SELECT minute_key, sk, odds_json FROM minute_slots WHERE match_id=?",
        (match_id,),
    ).fetchall()
    assert len(rows) == 1
    assert rows[0][0:2] == ("12", "1-0")


def test_history_delete_guards_block_match_cascade_and_direct_minute_delete(conn):
    match_id = storage_db.upsert_match(conn, _match(), "2026-12-25T12:00:00")
    storage_db.upsert_minute_slot(
        conn, match_id, "12", {"MIN": "12'", "SK": "0-0"},
        "2026-12-25T12:00:00",
    )
    storage_db.insert_snapshot(
        conn, match_id, "2026-12-25T12:00:00", "12", "0-0", {"MS1": "2,10"}
    )

    with pytest.raises(sqlite3.IntegrityError, match="matches history is permanent"):
        conn.execute("DELETE FROM matches WHERE id=?", (match_id,))
    with pytest.raises(sqlite3.IntegrityError, match="minute_slots history is permanent"):
        conn.execute("DELETE FROM minute_slots WHERE match_id=?", (match_id,))

    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM minute_slots").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0] == 1


def test_snapshot_retention_deletes_only_expired_snapshots(conn):
    match_id = storage_db.upsert_match(conn, _match(), "2026-12-25T12:00:00")
    storage_db.upsert_minute_slot(
        conn, match_id, "12", {"MIN": "12'", "SK": "0-0"},
        "2026-12-25T12:00:00",
    )
    now = datetime(2026, 12, 25, 12, 0, 0)
    for captured_at in (
        (now - timedelta(days=8)).isoformat(timespec="seconds"),
        (now - timedelta(days=7)).isoformat(timespec="seconds"),
        (now - timedelta(days=1)).isoformat(timespec="seconds"),
    ):
        storage_db.insert_snapshot(conn, match_id, captured_at, "12", "0-0", {})

    deleted = storage_db.cleanup_old_snapshots(conn, retention_days=7, now=now)

    assert deleted == 1
    assert conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM minute_slots").fetchone()[0] == 1


@pytest.mark.parametrize("days", [0, -1, True, "invalid", None])
def test_snapshot_retention_rejects_invalid_retention_period(conn, days):
    with pytest.raises(ValueError):
        storage_db.cleanup_old_snapshots(conn, retention_days=days)


def test_storage_query_plans_use_match_time_and_minute_indexes(conn):
    snapshot_plan = " ".join(
        str(row[3]) for row in conn.execute(
            """EXPLAIN QUERY PLAN
               SELECT captured_at, minute_key, score, odds_json
               FROM odds_snapshots
               WHERE match_id=?
               ORDER BY captured_at DESC, id DESC LIMIT ?""",
            (1, 100),
        )
    )
    minute_plan = " ".join(
        str(row[3]) for row in conn.execute(
            """EXPLAIN QUERY PLAN
               SELECT minute_key, odds_json
               FROM minute_slots
               WHERE match_id=?
               ORDER BY minute_num""",
            (1,),
        )
    )

    assert "idx_snapshots_match_captured_id" in snapshot_plan
    assert "idx_slots_match_minute" in minute_plan


def test_schema_migration_is_repeatable_and_keeps_existing_history(conn, tmp_path):
    match_id = storage_db.upsert_match(conn, _match(), "2026-12-25T12:00:00")
    storage_db.upsert_minute_slot(
        conn, match_id, "12", {"MIN": "12'", "SK": "0-0"},
        "2026-12-25T12:00:00",
    )
    path = str(tmp_path / "stage4.sqlite3")
    storage_db.close_all()

    migrated = storage_db.connect(path)
    try:
        assert migrated.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
        assert migrated.execute("SELECT COUNT(*) FROM minute_slots").fetchone()[0] == 1
        assert migrated.execute(
            "SELECT COUNT(*) FROM sqlite_master WHERE type='trigger' "
            "AND name='trg_matches_prevent_delete'"
        ).fetchone()[0] == 1
    finally:
        storage_db.close_all()
