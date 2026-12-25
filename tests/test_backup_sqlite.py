import os
import sqlite3

import pytest

from tools.backup_sqlite import backup_database


def test_online_backup_is_integrity_checked_and_preserves_rows(tmp_path):
    source = tmp_path / "live.db"
    backup = tmp_path / "backups" / "live.db"
    with sqlite3.connect(source) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE matches(id INTEGER PRIMARY KEY, name TEXT)")
        conn.execute("INSERT INTO matches(name) VALUES ('real-row')")

    result = backup_database(source, backup)

    assert result["integrity_check"] == "ok"
    assert result["table_counts"]["matches"] == 1
    with sqlite3.connect(backup) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert conn.execute("SELECT name FROM matches").fetchone()[0] == "real-row"


def test_backup_file_is_unlocked_after_creation(tmp_path):
    source = tmp_path / "live.db"
    backup = tmp_path / "backup.db"
    moved = tmp_path / "backup-renamed.db"
    with sqlite3.connect(source) as conn:
        conn.execute("CREATE TABLE sample(value INTEGER)")
        conn.execute("INSERT INTO sample VALUES (7)")

    backup_database(source, backup)

    # Windows refuses this rename if a SQLite connection still holds the file.
    os.replace(backup, moved)
    os.replace(moved, backup)
    assert backup.exists()


def test_backup_refuses_to_overwrite_existing_destination(tmp_path):
    source = tmp_path / "live.db"
    destination = tmp_path / "backup.db"
    sqlite3.connect(source).close()
    destination.write_bytes(b"keep-me")

    with pytest.raises(FileExistsError):
        backup_database(source, destination)

    assert destination.read_bytes() == b"keep-me"


def test_backup_requires_existing_source(tmp_path):
    with pytest.raises(FileNotFoundError):
        backup_database(tmp_path / "missing.db", tmp_path / "backup.db")
