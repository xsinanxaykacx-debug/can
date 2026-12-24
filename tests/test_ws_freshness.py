"""WebSocket freshness and REST reconciliation regression tests."""
import json
from datetime import datetime, timedelta

import pytest

import exor_dk_server as srv


@pytest.fixture
def isolated_ws_state(monkeypatch, tmp_path):
    out = tmp_path / "KAYITLAR"
    out.mkdir()
    for name, filename in (
        ("JSON_PATH", "exor-dk-matris.json"),
        ("WS_STATE_PATH", "canli_dakikalar.json"),
        ("WS_LOG_PATH", "canli_ws_log.jsonl"),
        ("DB_PATH", "exor.db"),
    ):
        monkeypatch.setattr(srv, name, str(out / filename))
    monkeypatch.setattr(srv, "HAS_DB", False)
    monkeypatch.setattr(srv, "POLL_COUNT", 0)
    srv.MATRIX.clear()
    srv.WS_MINUTES.clear()
    srv.WS_STATUS.clear()
    srv.WS_STATUS.update({
        "state": "stopped", "last_frame_at": None, "last_score_at": None,
        "last_error": "", "last_error_at": None, "connected_at": None,
        "reconnect_attempt": 0, "frames_received": 0, "score_frames": 0,
        "websocket_url": "",
    })
    yield out
    srv.MATRIX.clear()
    srv.WS_MINUTES.clear()


def _event():
    return {
        "event_id": "ws-101",
        "date": "2026-12-23",
        "time": "21:00",
        "league": "Test League",
        "home": "Home",
        "away": "Away",
        "minute": "65",
        "sc": {"score": "1-0"},
        "m": [],
    }


def test_stale_websocket_minute_is_rejected():
    now = datetime.now()
    srv.WS_MINUTES["ws-101"] = {
        "minute": "72",
        "updated_at": (now - timedelta(seconds=121)).isoformat(timespec="seconds"),
    }
    assert srv._fresh_ws_minute("ws-101", now=now) is None


def test_fresh_websocket_minute_is_accepted():
    now = datetime.now()
    srv.WS_MINUTES["ws-101"] = {
        "minute": "72",
        "updated_at": (now - timedelta(seconds=30)).isoformat(timespec="seconds"),
    }
    assert srv._fresh_ws_minute("ws-101", now=now) == "72"


def test_invalid_or_future_websocket_timestamp_is_rejected():
    now = datetime.now()
    srv.WS_MINUTES["ws-101"] = {
        "minute": "72",
        "updated_at": "not-a-timestamp",
    }
    assert srv._fresh_ws_minute("ws-101", now=now) is None

    srv.WS_MINUTES["ws-101"] = {
        "minute": "72",
        "updated_at": (now + timedelta(seconds=31)).isoformat(timespec="seconds"),
    }
    assert srv._fresh_ws_minute("ws-101", now=now) is None


def test_ingest_uses_rest_minute_when_websocket_cache_is_stale(isolated_ws_state):
    now = datetime.now()
    srv.WS_MINUTES["ws-101"] = {
        "minute": "72",
        "updated_at": (now - timedelta(seconds=180)).isoformat(timespec="seconds"),
    }

    srv.ingest([_event()], source_label="url")

    row = next(iter(srv.MATRIX.values()))
    assert row["minute"] == "65"


def test_ingest_uses_single_feed_minute_even_if_legacy_ws_cache_has_value(isolated_ws_state):
    now = datetime.now()
    srv.WS_MINUTES["ws-101"] = {
        "minute": "72",
        "updated_at": (now - timedelta(seconds=20)).isoformat(timespec="seconds"),
    }

    srv.ingest([_event()], source_label="url")

    row = next(iter(srv.MATRIX.values()))
    assert row["minute"] == "65"
    assert row["minute_source"] == "rest"


def test_current_score_frame_reactivates_known_match_after_rest_misses(
    isolated_ws_state,
):
    row = {
        "date": "2026-12-23",
        "time": "21:00",
        "league": "Test League",
        "home": "Home",
        "away": "Away",
        "event_id": "ws-101",
        "minute": "70",
        "missing_polls": 3,
        "active": False,
        "dk": {},
        "snapshots": [],
    }
    srv.MATRIX["2026-12-23|21:00|Home|Away"] = row

    srv._handle_ws_frame(json.dumps({
        "target": "currentScore",
        "arguments": [{"id": "ws-101", "min": 71}],
    }))

    assert row["active"] is True
    assert row["missing_polls"] == 0
    assert row["minute"] == "71"



def test_websocket_frame_updates_connection_diagnostics(isolated_ws_state):
    srv._ws_status_update(state="connected", websocket_url="wss://example.test/socket")

    srv._handle_ws_frame(json.dumps({
        "target": "currentScore",
        "arguments": [{"id": "ws-101", "min": 72}],
    }))

    status = srv._ws_status_snapshot()
    assert status["state"] == "connected"
    assert status["websocket_url"] == "wss://example.test/socket"
    assert status["frames_received"] == 1
    assert status["score_frames"] == 1
    assert status["last_frame_at"]
    assert status["last_score_at"]


def test_state_payload_exposes_websocket_health(isolated_ws_state):
    srv._ws_status_update(
        state="reconnecting",
        reconnect_attempt=3,
        last_error="temporary network failure",
    )

    payload = json.loads(srv.state_payload_locked())

    assert payload["ws_status"]["state"] == "reconnecting"
    assert payload["ws_status"]["reconnect_attempt"] == 3
    assert payload["ws_status"]["last_error"] == "temporary network failure"
