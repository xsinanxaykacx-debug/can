"""End-to-end WebSocket -> ingest -> JSON/SQLite -> XLSX integration tests.

All persistent paths are redirected to pytest's temporary directory.
"""
import json
import sqlite3

import pytest

import db
import exor_dk_server as srv


@pytest.fixture
def isolated_pipeline(monkeypatch, tmp_path):
    out = tmp_path / "KAYITLAR"
    out.mkdir()

    paths = {
        "OUT_DIR": out,
        "JSON_PATH": out / "exor-dk-matris.json",
        "ARCHIVE_JSON_PATH": out / "exor-dk-saatlik-arsiv.json",
        "XLSX_PATH": out / "exor-dk-matris.xlsx",
        "DEBUG_PATH": out / "debug_markets.json",
        "WS_LOG_PATH": out / "canli_ws_log.jsonl",
        "WS_STATE_PATH": out / "canli_dakikalar.json",
        "ALARMS_PATH": out / "alarms.json",
        "DB_PATH": out / "exor.db",
    }
    for name, path in paths.items():
        monkeypatch.setattr(srv, name, str(path))

    db.close_all()
    monkeypatch.setattr(srv, "HAS_DB", True)
    monkeypatch.setattr(srv, "save_hourly_json_backup_locked", lambda: None)

    srv.MATRIX.clear()
    srv.WS_MINUTES.clear()
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()
    monkeypatch.setattr(srv, "POLL_COUNT", 0)

    yield paths

    db.close_all()
    srv.MATRIX.clear()
    srv.WS_MINUTES.clear()
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()


def test_websocket_ingest_json_sqlite_xlsx_pipeline(isolated_pipeline, tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    paths = isolated_pipeline

    # 1) WebSocket currentScore message supplies the authoritative minute.
    frame = json.dumps({
        "target": "currentScore",
        "arguments": [{"id": "integration-123", "min": "90 + 2"}],
    })
    srv._handle_ws_frame(frame)

    assert srv.WS_MINUTES["integration-123"]["minute"] == "90+2"

    # 2) REST event ingestion joins the WebSocket minute to the match,
    # updates the matrix and writes JSON + SQLite.
    event = {
        "event_id": "integration-123",
        "date": "2026-12-23",
        "time": "20:15",
        "league": "Integration League",
        "home": "Pipeline Home",
        "away": "Pipeline Away",
        "sc": {"score": "1-0"},
        "m": [],
    }
    srv.ingest([event], source_label="integration-test")

    key = "2026-12-23|20:15|Pipeline Home|Pipeline Away"
    row = srv.MATRIX[key]
    assert row["minute"] == "90+2"
    assert row["dk"]["90+2"]["MIN"] == "90+2'"
    assert row["dk"]["90+2"]["SK"] == "1-0"

    with paths["JSON_PATH"].open(encoding="utf-8") as handle:
        payload = json.load(handle)
    json_rows = payload["rows"]
    assert len(json_rows) == 1
    assert json_rows[0]["event_id"] == "integration-123"
    assert json_rows[0]["dk"]["90+2"]["SK"] == "1-0"

    # 3) SQLite has the same match and minute slot plus the ingest snapshot.
    conn = sqlite3.connect(paths["DB_PATH"])
    try:
        match = conn.execute(
            """SELECT id, minute, last_score FROM matches
               WHERE event_id=?""",
            ("integration-123",),
        ).fetchone()
        assert match == (1, "90+2", "1-0")

        slot = conn.execute(
            """SELECT minute_display, sk FROM minute_slots
               WHERE match_id=? AND minute_key=?""",
            (match[0], "90+2"),
        ).fetchone()
        assert slot == ("90+2'", "1-0")

        snapshot_count = conn.execute(
            "SELECT COUNT(*) FROM odds_snapshots WHERE match_id=?",
            (match[0],),
        ).fetchone()[0]
        assert snapshot_count == 1
    finally:
        conn.close()

    # 4) XLSX export retains the exact match, minute display and score.
    exported = tmp_path / "pipeline.xlsx"
    srv.export_json_to_xlsx(str(paths["JSON_PATH"]), str(exported))

    workbook = openpyxl.load_workbook(exported, read_only=False, data_only=True)
    try:
        sheet = workbook["Canli_DK"]
        assert sheet.max_row == 3
        assert sheet.max_column == 7 + len(srv.FIXED_MINUTE_KEYS) * (
            len([column for column in srv.DK_COLS if column != "MIN"])
        )

        minute_index = srv.FIXED_MINUTE_KEYS.index("90+2")
        market_columns = [column for column in srv.DK_COLS if column != "MIN"]
        first_column = 8 + minute_index * len(market_columns)
        minute_values = {
            field: sheet.cell(3, first_column + index).value
            for index, field in enumerate(market_columns)
        }
        assert minute_values["SK"] == "1-0"
        assert minute_values["MS1"] is None
    finally:
        workbook.close()
