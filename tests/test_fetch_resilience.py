"""Fail-safe behavior for incomplete or empty live-feed responses."""
import json
import sqlite3

import pytest

import db
import exor_dk_server as srv


@pytest.fixture
def isolated_feed_state(monkeypatch, tmp_path):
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


def _event(event_id="feed-1", home="Home", away="Away"):
    return {
        "id": event_id,
        "sid": 1,
        "s": 1,
        "hn": home,
        "an": away,
        "d": 1798052400,
        "sc": {"score": "0-0"},
        "m": [],
    }


def test_empty_successful_poll_does_not_mark_existing_matches_inactive(
    isolated_feed_state,
):
    paths = isolated_feed_state
    event = {
        "event_id": "feed-1",
        "date": "2026-12-23",
        "time": "21:00",
        "home": "Home",
        "away": "Away",
        "minute": 60,
        "sc": {"score": "0-0"},
        "m": [],
    }
    srv.ingest([event], source_label="test")
    key = "2026-12-23|21:00|Home|Away"
    assert srv.MATRIX[key]["active"] is True

    # A structurally valid but empty response is not sufficient evidence
    # that every previously observed match has ended.
    srv.ingest([], source_label="empty-test")

    assert srv.MATRIX[key]["active"] is True
    with paths["JSON_PATH"].open(encoding="utf-8") as handle:
        payload = json.load(handle)
    assert payload["rows"][0]["active"] is True

    conn = sqlite3.connect(paths["DB_PATH"])
    try:
        active = conn.execute(
            "SELECT active FROM matches WHERE event_id=?", ("feed-1",)
        ).fetchone()[0]
        assert active == 1
    finally:
        conn.close()


def test_single_live_feed_failure_raises_instead_of_returning_partial_data(
    monkeypatch, tmp_path,
):
    calls = []

    def fake_http_json(url, timeout=15):
        calls.append(url)
        if "competitions" in url:
            return {"data": []}
        raise OSError("simulated live feed timeout")

    monkeypatch.setattr(srv, "http_json", fake_http_json)
    monkeypatch.setattr(srv, "DEBUG_PATH", str(tmp_path / "debug.json"))

    with pytest.raises(RuntimeError, match="eksik veya erişilemedi"):
        srv.fetch_iddaa_live()

    event_calls = [url for url in calls if "/sportsbook/events" in url]
    assert event_calls == [
        "https://sportsbookv2.iddaa.com/sportsbook/events?st=1&type=1&version=0"
    ]


def test_malformed_event_payload_is_not_treated_as_empty_success(monkeypatch):
    def fake_http_json(url, timeout=15):
        if "competitions" in url:
            return {"data": []}
        return {"data": {"unexpected": []}}

    monkeypatch.setattr(srv, "http_json", fake_http_json)

    with pytest.raises(RuntimeError, match="events listesi yok"):
        srv.fetch_iddaa_live("https://example.invalid/events")


def test_valid_empty_event_list_is_returned_without_fabricating_events(
    monkeypatch,
):
    def fake_http_json(url, timeout=15):
        if "competitions" in url:
            return {"data": []}
        return {"data": {"events": []}}

    monkeypatch.setattr(srv, "http_json", fake_http_json)

    assert srv.fetch_iddaa_live("https://example.invalid/events") == []
