"""Per-match WebSocket minute source and freshness diagnostics tests."""
import json
from datetime import datetime, timedelta

import exor_dk_server as srv


def _isolated_state(monkeypatch, tmp_path):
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
    return out


def _event(minute=None, event_id="diag-101"):
    event = {
        "event_id": event_id,
        "date": "2026-12-24",
        "time": "20:00",
        "league": "Test League",
        "home": "Home",
        "away": "Away",
        "m": [],
    }
    if minute is not None:
        event["minute"] = minute
    return event


def test_ws_minute_diagnostic_reports_fresh_cache():
    now = datetime(2026, 12, 24, 20, 0, 0)
    srv.WS_MINUTES["diag-101"] = {
        "minute": "65",
        "updated_at": (now - timedelta(seconds=30)).isoformat(),
    }

    result = srv._ws_minute_diagnostic("diag-101", now=now)

    assert result["ws_fresh"] is True
    assert result["ws_minute"] == "65"
    assert result["ws_age_seconds"] == 30.0
    assert result["ws_reason"] == "fresh"


def test_ws_minute_diagnostic_distinguishes_missing_stale_and_invalid():
    now = datetime(2026, 12, 24, 20, 0, 0)

    assert srv._ws_minute_diagnostic("missing", now)["ws_reason"] == "no_ws_record"
    assert srv._ws_minute_diagnostic("", now)["ws_reason"] == "event_id_missing"

    srv.WS_MINUTES["stale"] = {
        "minute": "65",
        "updated_at": (now - timedelta(seconds=srv.WS_MINUTE_MAX_AGE_SECONDS + 1)).isoformat(),
    }
    assert srv._ws_minute_diagnostic("stale", now)["ws_reason"] == "stale"

    srv.WS_MINUTES["invalid"] = {
        "minute": "65",
        "updated_at": "not-a-timestamp",
    }
    assert srv._ws_minute_diagnostic("invalid", now)["ws_reason"] == "invalid_timestamp"

    srv.WS_MINUTES["future"] = {
        "minute": "65",
        "updated_at": (now + timedelta(seconds=srv.WS_CLOCK_SKEW_SECONDS + 1)).isoformat(),
    }
    assert srv._ws_minute_diagnostic("future", now)["ws_reason"] == "future_timestamp"


def test_ingest_diagnostics_identify_rest_fallback_when_ws_is_stale(
    monkeypatch, tmp_path
):
    _isolated_state(monkeypatch, tmp_path)
    now = datetime.now()
    srv.WS_MINUTES["diag-101"] = {
        "minute": "72",
        "updated_at": (now - timedelta(seconds=180)).isoformat(),
    }

    srv.ingest([_event(minute="65")], source_label="url")

    row = next(iter(srv.MATRIX.values()))
    diagnostic = srv._minute_diagnostics_locked()[0]

    assert row["minute"] == "65"
    assert row["minute_source"] == "rest"
    assert diagnostic["minute_status"] == "rest"
    assert diagnostic["ws_reason"] == "disabled_single_feed"
    assert diagnostic["ws_minute"] is None


def test_ingest_diagnostics_ignore_legacy_ws_cache(monkeypatch, tmp_path):
    _isolated_state(monkeypatch, tmp_path)
    now = datetime.now()
    srv.WS_MINUTES["diag-101"] = {
        "minute": "72",
        "updated_at": (now - timedelta(seconds=20)).isoformat(),
    }

    srv.ingest([_event(minute="65")], source_label="url")

    row = next(iter(srv.MATRIX.values()))
    diagnostic = srv._minute_diagnostics_locked()[0]

    assert row["minute"] == "65"
    assert row["minute_source"] == "rest"
    assert diagnostic["minute_status"] == "rest"
    assert diagnostic["ws_reason"] == "disabled_single_feed"
    assert diagnostic["ws_minute"] is None


def test_ingest_diagnostics_distinguish_missing_minute_and_carried_minute(
    monkeypatch, tmp_path
):
    _isolated_state(monkeypatch, tmp_path)

    srv.ingest([_event(minute="65")], source_label="url")
    row = next(iter(srv.MATRIX.values()))
    assert row["minute_source"] == "rest"

    srv.ingest([_event(minute=None)], source_label="url")
    row = next(iter(srv.MATRIX.values()))
    diagnostic = srv._minute_diagnostics_locked()[0]

    assert row["minute"] == "65"
    assert row["minute_source"] == "carried"
    assert diagnostic["minute_status"] == "carried"
    assert diagnostic["ws_reason"] == "disabled_single_feed"

    srv.MATRIX.clear()
    srv.ingest([_event(minute=None, event_id="diag-102")], source_label="url")
    diagnostic = srv._minute_diagnostics_locked()[0]

    assert diagnostic["minute"] is None
    assert diagnostic["minute_source"] == "none"
    assert diagnostic["minute_status"] == "minute_missing"


def test_legacy_ws_frame_does_not_override_single_feed_diagnostics(
    monkeypatch, tmp_path
):
    _isolated_state(monkeypatch, tmp_path)
    srv.ingest([_event(minute="65")], source_label="url")
    row = next(iter(srv.MATRIX.values()))

    srv._handle_ws_frame(json.dumps({
        "target": "currentScore",
        "arguments": [{"id": "diag-101", "min": "66"}],
    }))

    assert row["minute"] == "66"
    assert row["minute_source"] == "websocket"

    payload = json.loads(srv.state_payload_locked())
    assert len(payload["minute_diagnostics"]) == 1
    assert payload["minute_diagnostics"][0]["event_id"] == "diag-101"
    assert payload["minute_diagnostics"][0]["minute_status"] == "carried"
    assert payload["minute_diagnostics"][0]["ws_reason"] == "disabled_single_feed"
