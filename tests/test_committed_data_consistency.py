"""Repository artifact consistency checks: committed JSON -> SQLite -> XLSX."""
import json
import sqlite3
from datetime import date, datetime, time
from pathlib import Path

import pytest

import db
import exor_dk_server as srv

ROOT = Path(__file__).resolve().parents[1]
JSON_PATH = ROOT / "exor-dk-matris.json"
COMMITTED_XLSX_PATH = ROOT / "exor-dk-matris.xlsx"


def _key(date_value, time_value, home, away):
    if isinstance(date_value, (datetime, date)):
        date_text = date_value.strftime("%Y-%m-%d")
    else:
        date_text = str(date_value or "").strip()
        if "." in date_text:
            date_text = datetime.strptime(date_text, "%d.%m.%Y").strftime("%Y-%m-%d")

    if isinstance(time_value, time):
        time_text = time_value.strftime("%H:%M")
    else:
        time_text = str(time_value or "").strip()[:5]

    return (date_text, time_text, str(home or "").strip(), str(away or "").strip())


def _excel_value(value):
    if value in (None, ""):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    try:
        return float(text.replace(",", "."))
    except ValueError:
        return text


def _json_rows():
    assert JSON_PATH.is_file(), f"Tracked JSON artifact missing: {JSON_PATH}"
    with JSON_PATH.open(encoding="utf-8") as handle:
        payload = json.load(handle)
    rows = payload.get("rows")
    assert isinstance(rows, list), "JSON rows must be a list"
    assert all(isinstance(row, dict) for row in rows), "JSON contains a non-object row"
    return rows


def _assert_unique_keys(rows, source):
    keys = [_key(row.get("date"), row.get("time"), row.get("home"), row.get("away")) for row in rows]
    assert len(keys) == len(set(keys)), f"{source} contains duplicate match keys"
    return set(keys)


def test_committed_json_migrates_to_isolated_sqlite_without_loss(tmp_path):
    rows = _json_rows()
    json_keys = _assert_unique_keys(rows, "JSON")

    db_path = tmp_path / "consistency.sqlite"
    conn = db.connect(str(db_path))
    try:
        migrated, migrated_count = db.migrate_from_json(conn, str(JSON_PATH))
        assert migrated is True
        assert migrated_count == len(rows)

        db_rows = conn.execute(
            "SELECT date, time, home, away FROM matches"
        ).fetchall()
        db_keys = {
            _key(row["date"], row["time"], row["home"], row["away"])
            for row in db_rows
        }
        assert db_keys == json_keys

        expected_slots = sum(
            len(row.get("dk") or {}) for row in rows
        )
        actual_slots = conn.execute(
            "SELECT COUNT(*) FROM minute_slots"
        ).fetchone()[0]
        assert actual_slots == expected_slots

        for row in rows:
            match_id = conn.execute(
                """SELECT id FROM matches
                   WHERE date=? AND time=? AND home=? AND away=?""",
                (row.get("date"), row.get("time"), row.get("home"), row.get("away")),
            ).fetchone()[0]
            actual = {
                item["minute_key"]: (item["sk"], item["odds_json"])
                for item in conn.execute(
                    "SELECT minute_key, sk, odds_json FROM minute_slots WHERE match_id=?",
                    (match_id,),
                )
            }
            expected = set((row.get("dk") or {}).keys())
            assert set(actual) == expected
    finally:
        db.close_all()


def test_json_export_round_trip_preserves_all_match_keys_and_minute_groups(tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    rows = _json_rows()
    json_keys = _assert_unique_keys(rows, "JSON")
    exported = tmp_path / "round-trip.xlsx"

    srv.export_json_to_xlsx(str(JSON_PATH), str(exported))

    workbook = openpyxl.load_workbook(exported, read_only=False, data_only=True)
    try:
        sheet = workbook["Canli_DK"]
        assert sheet.max_row - 3 == len(rows)
        assert sheet.max_column == 7 + len(srv.FIXED_MINUTE_KEYS) * (
            len([column for column in srv.DK_COLS if column != "MIN"])
        )
        exported_keys = {
            _key(values[0], values[1], values[3], values[4])
            for values in sheet.iter_rows(min_row=4, max_col=7, values_only=True)
            if values[0] is not None
        }
        assert exported_keys == json_keys

        market_columns = [column for column in srv.DK_COLS if column != "MIN"]
        for row_index, source_row in enumerate(rows, start=4):
            minute_map = source_row.get("dk") or {}
            for minute_index, minute_key in enumerate(srv.FIXED_MINUTE_KEYS):
                slot = minute_map.get(minute_key) or {}
                first_column = 8 + minute_index * len(market_columns)
                for field_index, field in enumerate(market_columns):
                    raw = slot.get(field)
                    actual = sheet.cell(
                        row_index, first_column + field_index
                    ).value
                    if raw in (None, ""):
                        assert actual in (None, ""), (
                            f"{source_row.get('home')} - {source_row.get('away')} "
                            f"{minute_key}/{field}: expected empty, got {actual!r}"
                        )
                    elif field == "SK":
                        assert str(actual) == str(raw)
                    else:
                        try:
                            expected = float(str(raw).replace(",", "."))
                        except (TypeError, ValueError):
                            expected = str(raw)
                        assert actual == expected, (
                            f"{source_row.get('home')} - {source_row.get('away')} "
                            f"{minute_key}/{field}: expected {expected!r}, got {actual!r}"
                        )
    finally:
        workbook.close()
