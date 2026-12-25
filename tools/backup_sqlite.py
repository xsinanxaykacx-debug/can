"""Create a consistent, verified SQLite online backup without modifying source data."""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path


def integrity_check(conn: sqlite3.Connection) -> None:
    rows = conn.execute("PRAGMA integrity_check").fetchall()
    messages = [str(row[0]) for row in rows]
    if messages != ["ok"]:
        raise RuntimeError("SQLite integrity_check failed: " + "; ".join(messages))


def backup_database(source: Path, destination: Path) -> dict:
    source = source.expanduser().resolve()
    destination = destination.expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(f"Source database not found: {source}")
    if source == destination:
        raise ValueError("Source and destination must be different files")
    if destination.exists():
        raise FileExistsError(f"Refusing to overwrite existing backup: {destination}")

    destination.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary_name = tempfile.mkstemp(
        prefix=destination.name + ".", suffix=".partial", dir=destination.parent
    )
    os.close(fd)
    temporary = Path(temporary_name)
    reserved_destination = False
    try:
        # sqlite3.Connection's context manager commits/rolls back but DOES NOT
        # close the connection. Explicit closing is required before os.replace
        # on Windows, where an open SQLite handle prevents renaming the file.
        with closing(sqlite3.connect(str(source), timeout=30)) as src:
            src.execute("PRAGMA busy_timeout=30000")
            checkpoint = src.execute("PRAGMA wal_checkpoint(PASSIVE)").fetchone()
            integrity_check(src)

            with closing(sqlite3.connect(str(temporary), timeout=30)) as dst:
                src.backup(dst, pages=256, sleep=0.05)
                integrity_check(dst)
                table_rows = dst.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' "
                    "AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
                table_counts = {
                    row[0]: dst.execute(
                        'SELECT COUNT(*) FROM "' + row[0].replace('"', '""') + '"'
                    ).fetchone()[0]
                    for row in table_rows
                }

        # Both SQLite handles are now closed. Reserve the final path exclusively
        # so concurrent runs cannot overwrite an existing backup.
        reserve_fd = os.open(str(destination), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        os.close(reserve_fd)
        reserved_destination = True
        os.replace(temporary, destination)
        reserved_destination = False
        return {
            "source": str(source),
            "backup": str(destination),
            "backup_bytes": destination.stat().st_size,
            "integrity_check": "ok",
            "wal_checkpoint": list(checkpoint) if checkpoint is not None else None,
            "table_counts": table_counts,
        }
    finally:
        if temporary.exists():
            temporary.unlink()
        if reserved_destination and destination.exists():
            destination.unlink()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Path to the live SQLite database")
    parser.add_argument("destination", type=Path, help="New backup path; must not exist")
    args = parser.parse_args()
    try:
        result = backup_database(args.source, args.destination)
    except Exception as exc:
        print(f"BACKUP FAILED: {exc}", file=sys.stderr)
        return 1
    print("BACKUP VERIFIED")
    for key, value in result.items():
        print(f"{key}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
