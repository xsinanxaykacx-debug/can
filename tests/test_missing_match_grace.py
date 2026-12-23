""""Grace period for matches temporarily absent from complete live feeds."""
import json
import sqlite3

import pytest

import db
import exor_dk_server as srv


@pytest.fixture
def isolated_state(monkeypatch, tmp_path):
    out = tmp_path / "KAYITLAR"
    out.mkdir()
    paths = {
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


def _event(event_id, home, away):
    return {
        "event_id": event_id,
        "date": "2026-12-23",
        "time": "21:00",
        "league": "Test League",
        "home": home,
        "away": away,
        "minute": 60,
        "sc": {"score": "0-0"},
        "m": [],
    }


def _active_from_db(db_path, event_id):
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute(
            "SELECT active FROM matches WHERE event_id=?", (event_id,)
        ).fetchone()[0]
    finally:
        conn.close()


def test_match_is_not_ended_until_three_complete_iddaa_feed_misses(isolated_state):
    paths = isolated_state
    target = _event("target-1", "Target Home", "Target Away")
    other = _event("other-1", "Other Home", "Other Away")
    key = "2026-12-23|21:00|Target Home|Target Away"

    srv.ingest([target], source_label="iddaa")
    assert srv.MATRIX[key]["active"] is True
    assert _active_from_db(paths["DB_PATH"], "target-1") == 1

    srv.ingest([other], source_label="iddaa")
    assert srv.MATRIX[key]["active"] is True
    assert srv.MATRIX[key]["missing_polls"] == 1
    assert _active_from_db(paths["DB_PATH"], "target-1") == 1

    srv.ingest([other], source_label="iddaa")
    assert srv.MATRIX[key]["active"] is True
    assert srv.MATRIX[key]["missing_polls"] == 2
    assert _active_from_db(paths["DB_PATH"], "target-1") == 1

    srv.ingest([other], source_label="iddaa")
    assert srv.MATRIX[key]["active"] is False
    assert srv.MATRIX[key]["missing_polls"] == 3
    assert _active_from_db(paths["DB_PATH"], "target-1") == 0

    with paths["JSON_PATH"].open(encoding="utf-8") as handle:
        saved = json.load(handle)["rows"]
    target_row = next(row for row in saved if row["event_id"] == "target-1")
    assert target_row["active"] is False
    assert target_row["missing_polls"] == 3


def test_reappearing_match_resets_missing_counter_and_stays_active(isolated_state):
    target = _event("target-2", "Target Home", "Target Away")
    other = _event("other-2", "Other Home", "Other Away")
    key = "2026-12-23|21:00|Target Home|Target Away"

    srv.ingest([target], source_label="iddaa")
    srv.ingest([other], source_label="iddaa")
    srv.ingest([other], source_label="iddaa")
    assert srv.MATRIX[key]["missing_polls"] == 2

    srv.ingest([target], source_label="iddaa")
    assert srv.MATRIX[key]["active"] is True
    assert srv.MATRIX[key]["missing_polls"] == 0


def test_custom_url_feed_does_not_advance_authoritative_missing_counter(isolated_state):
    target = _event("target-3", "Target Home", "Target Away")
    other = _event("other-3", "Other Home", "Other Away")
    key = "2026-12-23|21:00|Target Home|Target Away"

    srv.ingest([target], source_label="iddaa")
    srv.ingest([other], source_label="url")
    srv.ingest([other], source_label="url")
    srv.ingest([other], source_label="url")

    assert srv.MATRIX[key]["active"] is True
    assert srv.MATRIX[key]["missing_polls"] == 0
    assert _active_from_db(isolated_state["DB_PATH"], "target-3") == 1
