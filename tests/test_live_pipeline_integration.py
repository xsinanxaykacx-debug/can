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
        assert sheet.max_row == 4
        assert sheet.max_column == 7 + len(srv.FIXED_MINUTE_KEYS) * (
            len([column for column in srv.DK_COLS if column != "MIN"])
        )

        minute_index = srv.FIXED_MINUTE_KEYS.index("90+2")
        market_columns = [column for column in srv.DK_COLS if column != "MIN"]
        first_column = 8 + minute_index * len(market_columns)
        minute_values = {
            field: sheet.cell(4, first_column + index).value
            for index, field in enumerate(market_columns)
        }
        assert minute_values["SK"] == "1-0"
        assert minute_values["MS1"] is None
    finally:
        workbook.close()

def test_repeated_websocket_updates_and_score_changes_keep_snapshot_history(
    isolated_pipeline,
):
    paths = isolated_pipeline

    def send_minute(minute):
        frame = json.dumps({
            "target": "currentScore",
            "arguments": [{"id": "integration-456", "min": minute}],
        })
        srv._handle_ws_frame(frame)

    def event(score, odd):
        return {
            "event_id": "integration-456",
            "date": "2026-12-23",
            "time": "21:30",
            "league": "Integration League",
            "home": "Snapshot Home",
            "away": "Snapshot Away",
            "sc": {"score": score},
            "m": [{
                "st": 4,
                "sov": "",
                "o": [
                    {"n": "1", "odd": odd},
                    {"n": "0", "odd": 3.2},
                    {"n": "2", "odd": 4.1},
                ],
            }],
        }

    # First observation creates the match and its first persisted snapshot.
    send_minute("65")
    send_minute("65")  # duplicate WS delivery must remain idempotent
    srv.ingest([event("0-0", 2.10)], source_label="integration-test")

    # A repeated WS minute is delivered twice; the DB minute slot is an upsert,
    # not a duplicate row. The next REST poll still creates one new snapshot.
    send_minute("66")
    send_minute("66")
    srv.ingest([event("0-0", 2.05)], source_label="integration-test")

    # Score changes at the next minute and must be reflected in the new slot
    # and snapshot without replacing the earlier score history.
    send_minute("67")
    send_minute("67")
    srv.ingest([event("1-0", 1.92)], source_label="integration-test")

    key = "2026-12-23|21:30|Snapshot Home|Snapshot Away"
    row = srv.MATRIX[key]
    assert row["minute"] == "67"
    assert row["last_score"] == "1-0"
    assert row["dk"]["65"]["SK"] == "0-0"
    assert row["dk"]["66"]["SK"] == "0-0"
    assert row["dk"]["67"]["SK"] == "1-0"
    assert len(row["snapshots"]) == 3

    with paths["JSON_PATH"].open(encoding="utf-8") as handle:
        payload = json.load(handle)
    saved = payload["rows"][0]
    assert saved["minute"] == "67"
    assert [snap["score"] for snap in saved["snapshots"]] == [
        "0-0", "0-0", "1-0"
    ]

    conn = sqlite3.connect(paths["DB_PATH"])
    try:
        match_id, minute, score = conn.execute(
            """SELECT id, minute, last_score FROM matches
               WHERE event_id=?""",
            ("integration-456",),
        ).fetchone()
        assert (minute, score) == ("67", "1-0")

        slots = conn.execute(
            """SELECT minute_key, sk FROM minute_slots
               WHERE match_id=? ORDER BY minute_key""",
            (match_id,),
        ).fetchall()
        assert slots == [("65", "0-0"), ("66", "0-0"), ("67", "1-0")]

        snapshots = conn.execute(
            """SELECT minute_key, score, odds_json FROM odds_snapshots
               WHERE match_id=? ORDER BY id""",
            (match_id,),
        ).fetchall()
        assert len(snapshots) == 3
        assert [(item[0], item[1]) for item in snapshots] == [
            ("65", "0-0"), ("66", "0-0"), ("67", "1-0")
        ]
        assert [json.loads(item[2])["MS1"] for item in snapshots] == [
            "2,10", "2,05", "1,92"
        ]

        # Re-delivered WS frames must not create duplicate minute-slot rows.
        slot_count = conn.execute(
            "SELECT COUNT(*) FROM minute_slots WHERE match_id=?",
            (match_id,),
        ).fetchone()[0]
        assert slot_count == 3
    finally:
        conn.close()

