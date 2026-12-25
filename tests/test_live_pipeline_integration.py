"""Single live-feed -> canonical ingest -> JSON/SQLite/XLSX integration tests."""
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
    srv.SPORTRADAR_PENDING_INFO.clear()
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()
    monkeypatch.setattr(srv, "POLL_COUNT", 0)
    yield paths
    db.close_all()
    srv.MATRIX.clear()
    srv.WS_MINUTES.clear()
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()


def _market(odd):
    return [{
        "st": 4,
        "sov": "",
        "o": [
            {"n": "1", "odd": odd},
            {"n": "0", "odd": 3.20},
            {"n": "2", "odd": 4.10},
        ],
    }]


def _event(event_id, minute, score, odd=None):
    return {
        "event_id": event_id,
        "sportradar_match_id": "sr-" + event_id,
        "date": "2026-12-23",
        "time": "20:15",
        "league": "Integration League",
        "home": "Pipeline Home",
        "away": "Pipeline Away",
        "minute": minute,
        "sc": {"score": score},
        "m": _market(odd) if odd is not None else [],
    }


def test_single_feed_ingest_json_sqlite_xlsx_pipeline(isolated_pipeline, tmp_path):
    openpyxl = pytest.importorskip("openpyxl")
    paths = isolated_pipeline

    # Sportradar match_info erken gelmiş olsun: payload ayrı maç satırı açmaz,
    # tek feed canonical maç satırını oluşturunca aynı satıra eklenir.
    provider_payload = {
        "doc": [{
            "data": {
                "match": {
                    "_id": "sr-integration-123",
                    "matchstatus": "live",
                    "p": "2",
                    "result": {"home": 1, "away": 0},
                    "timeinfo": {"played": "5520"},
                    "teams": {
                        "home": {"name": "Pipeline Home"},
                        "away": {"name": "Pipeline Away"},
                    },
                },
                "coverage": {"hasstats": True, "liveodds": True},
                "country": {"name": "Test"},
                "tournament": {"name": "Integration League"},
            }
        }]
    }
    srv.SPORTRADAR_PENDING_INFO["sr-integration-123"] = (
        provider_payload, "2026-12-23T20:15:01"
    )

    # Tek canlı feed aynı payload içinde event ID, Sportradar ID, dakika ve skoru taşır.
    srv.ingest([_event("integration-123", "90+2", "1-0")], source_label="iddaa")

    row = srv.MATRIX["integration-123"]
    assert row["minute"] == "90+2"
    assert row["sportradar_match_id"] == "sr-integration-123"
    assert row["dk"]["90+2"]["MIN"] == "90+2'"
    assert row["dk"]["90+2"]["SK"] == "1-0"

    with paths["JSON_PATH"].open(encoding="utf-8") as handle:
        payload = json.load(handle)
    assert len(payload["rows"]) == 1
    assert payload["rows"][0]["event_id"] == "integration-123"

    conn = sqlite3.connect(paths["DB_PATH"])
    try:
        match = conn.execute(
            """SELECT id, minute, last_score, sportradar_match_id
               FROM matches WHERE event_id=?""",
            ("integration-123",),
        ).fetchone()
        assert match == (1, "92", "1-0", "sr-integration-123")
        metadata = conn.execute(
            "SELECT sportradar_metadata_json FROM matches WHERE event_id=?",
            ("integration-123",),
        ).fetchone()[0]
        assert json.loads(metadata)["coverage"]["liveodds"] is True
        assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
        slot = conn.execute(
            """SELECT minute_display, sk FROM minute_slots
               WHERE match_id=? AND minute_key=?""",
            (match[0], "90+2"),
        ).fetchone()
        assert slot == ("90+2'", "1-0")
        assert conn.execute(
            "SELECT COUNT(*) FROM matches WHERE sportradar_match_id=?",
            ("sr-integration-123",),
        ).fetchone()[0] == 1
    finally:
        conn.close()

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


def test_single_feed_keeps_multiple_odds_changes_in_one_minute(isolated_pipeline):
    paths = isolated_pipeline

    # Aynı maç ve aynı dakika için üç ayrı feed turu; üç fiyat da geçmişte kalır.
    for odd in (2.10, 2.05, 2.00):
        srv.ingest([_event("integration-456", "65", "0-0", odd)], source_label="iddaa")

    # Sonraki dakikalarda skor ve oran değişimleri aynı maç kaydına eklenir.
    srv.ingest([_event("integration-456", "66", "0-0", 1.95)], source_label="iddaa")
    srv.ingest([_event("integration-456", "67", "1-0", 1.92)], source_label="iddaa")

    row = srv.MATRIX["integration-456"]
    assert row["minute"] == "67"
    assert row["last_score"] == "1-0"
    assert row["dk"]["65"]["SK"] == "0-0"
    assert row["dk"]["66"]["SK"] == "0-0"
    assert row["dk"]["67"]["SK"] == "1-0"
    assert srv._market_export_value(row["dk"]["65"], "MS1") == (
        "2,10 - 2,05 - 2,00"
    )
    assert len(row["snapshots"]) == 5

    with paths["JSON_PATH"].open(encoding="utf-8") as handle:
        payload = json.load(handle)
    assert len(payload["rows"]) == 1
    assert payload["rows"][0]["sportradar_match_id"] == "sr-integration-456"

    conn = sqlite3.connect(paths["DB_PATH"])
    try:
        match_id, minute, score = conn.execute(
            """SELECT id, minute, last_score FROM matches
               WHERE event_id=?""",
            ("integration-456",),
        ).fetchone()
        assert (minute, score) == ("67", "1-0")
        assert conn.execute(
            "SELECT COUNT(*) FROM matches WHERE sportradar_match_id=?",
            ("sr-integration-456",),
        ).fetchone()[0] == 1

        slots = conn.execute(
            """SELECT minute_key, sk, odds_json FROM minute_slots
               WHERE match_id=? ORDER BY minute_num""",
            (match_id,),
        ).fetchall()
        assert [(item[0], item[1]) for item in slots] == [
            ("65", "0-0"), ("66", "0-0"), ("67", "1-0")
        ]
        minute_65_odds = json.loads(slots[0][2])
        assert [item["value"] for item in minute_65_odds["_odds_history"]["MS1"]] == [
            "2,10", "2,05", "2,00"
        ]

        snapshots = conn.execute(
            """SELECT minute_key, score, odds_json FROM odds_snapshots
               WHERE match_id=? ORDER BY id""",
            (match_id,),
        ).fetchall()
        assert len(snapshots) == 5
        assert [(item[0], item[1]) for item in snapshots] == [
            ("65", "0-0"), ("65", "0-0"), ("65", "0-0"),
            ("66", "0-0"), ("67", "1-0"),
        ]
        assert [json.loads(item[2])["MS1"] for item in snapshots] == [
            "2,10", "2,05", "2,00", "1,95", "1,92"
        ]
    finally:
        conn.close()


def test_matrix_deduplicates_changed_event_id_by_stable_sportradar_id(isolated_pipeline):
    first = _event("event-old", "65", "0-0", 2.10)
    first["sportradar_match_id"] = "77872558"
    second = _event("event-new", "66", "1-0", 2.00)
    second["sportradar_match_id"] = "77872558"

    srv.ingest([first], source_label="iddaa")
    srv.ingest([second], source_label="iddaa")

    assert len(srv.MATRIX) == 1
    row = next(iter(srv.MATRIX.values()))
    assert row["event_id"] == "event-new"
    assert row["sportradar_match_id"] == "77872558"
    assert row["minute"] == "66"
    assert row["last_score"] == "1-0"

    conn = sqlite3.connect(isolated_pipeline["DB_PATH"])
    try:
        assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
        saved = conn.execute(
            "SELECT event_id, sportradar_match_id, last_score FROM matches"
        ).fetchone()
        assert saved == ("event-new", "77872558", "1-0")
    finally:
        conn.close()


def test_minute_clock_rollback_is_rejected_and_current_minute_is_preserved(isolated_pipeline):
    srv.ingest([_event("clock-rollback", "65", "0-0", 2.10)], source_label="iddaa")
    srv.ingest([_event("clock-rollback", "63", "1-0", 2.00)], source_label="iddaa")

    row = srv.MATRIX["clock-rollback"]
    assert row["minute"] == "65"
    assert "63" not in row["dk"]
    assert row["dk"]["65"]["SK"] == "1-0"

    conn = sqlite3.connect(isolated_pipeline["DB_PATH"])
    try:
        minute, score = conn.execute(
            "SELECT minute, last_score FROM matches WHERE event_id=?",
            ("clock-rollback",),
        ).fetchone()
        assert (minute, score) == ("65", "1-0")
    finally:
        conn.close()


def test_conflicting_provider_ids_are_logged_and_isolated(isolated_pipeline, capsys):
    first = _event("event-A", "40", "0-0", 2.10)
    first.update(home="Home A", away="Away A", sportradar_match_id="provider-A")
    second = _event("event-B", "40", "0-0", 2.20)
    second.update(home="Home B", away="Away B", sportradar_match_id="provider-B")
    conflict = _event("event-A", "41", "0-0", 2.00)
    conflict.update(home="Home A", away="Away A", sportradar_match_id="provider-B")

    srv.ingest([first, second], source_label="iddaa")
    srv.ingest([conflict], source_label="iddaa")

    assert len(srv.MATRIX) == 2
    assert srv.MATRIX["event-A"]["sportradar_match_id"] == "provider-A"
    assert srv.MATRIX["event-B"]["sportradar_match_id"] == "provider-B"
    assert "MATCH ID ÇAKIŞMA" in capsys.readouterr().out

    conn = sqlite3.connect(isolated_pipeline["DB_PATH"])
    try:
        assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 2
    finally:
        conn.close()
