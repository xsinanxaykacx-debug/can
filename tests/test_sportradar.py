"""Sportradar payload normalization and SQLite persistence tests."""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import sportradar


@pytest.fixture
def conn(tmp_path):
    import sqlite3
    connection = sqlite3.connect(str(tmp_path / "sportradar.db"))
    connection.row_factory = sqlite3.Row
    connection.execute("""
        CREATE TABLE matches(
            id INTEGER PRIMARY KEY, match_key TEXT UNIQUE, event_id TEXT,
            sportradar_match_id TEXT, sportradar_metadata_json TEXT DEFAULT '{}',
            date TEXT, time TEXT, league TEXT, home TEXT, away TEXT,
            last_score TEXT, minute TEXT, status TEXT, active INTEGER,
            first_seen TEXT, last_seen TEXT
        )
    """)
    connection.execute("""
        INSERT INTO matches VALUES(
            1, '2026-12-24|18:30|Karbalaa|Diyala FC', '3478537',
            '77872558', '{}', '2026-12-24', '18:30', 'IQ · Irak Ligi',
            'Karbalaa', 'Diyala FC', '0-1', '71', 'live', 1, 't0', 't0'
        )
    """)
    sportradar.init_schema(connection)
    yield connection
    connection.close()


def match_info(score_home=0):
    return {
        "doc": [{
            "event": "match_info",
            "data": {
            "_doc": "match_info",
            "match": {
                "_id": 77872558,
                "matchstatus": "live",
                "p": "2",
                "result": {"home": score_home, "away": 0},
                "timeinfo": {"played": "3069", "running": True},
                "teams": {
                    "home": {"_id": 1184083, "name": "Karbalaa"},
                    "away": {"_id": 1441765, "name": "Diyala FC"},
                },
                "coverage": {"hasstats": True, "liveodds": True, "scoutconnected": True},
            },
            "country": {"name": "Irak"},
            "tournament": {"name": "Stars League"},
            "season": {"name": "Stars League 26/27"},
            }
        }]
    }


def stats_payload(home_attacks=76):
    return {
        "doc": [{
            "data": {
                "_doc": "details",
                "_matchid": 77872558,
                "teams": {"home": {"_id": 1184083}, "away": {"_id": 1441765}},
                "index": ["goalattempts", 125, 126, 1029, 1126],
                "types": {"125": "İsabetli Şut", "1029": "Tehlikeli atak"},
                "values": {
                    "goalattempts": {"name": "Gol girişimi", "value": {"home": 7, "away": 4}},
                    "1029": {"name": "Tehlikeli atak", "value": {"home": home_attacks, "away": 34}},
                    "attackperiod": {"name": "Atak dönemi", "value": {"home": "71/5", "away": "59/8"}},
                },
            }
        }]
    }


def timeline_payload(disabled=False, seconds=2906):
    return {
        "doc": [{
            "data": {
            "match": {"_id": 77872558},
            "events": [
                {
                    "_id": "event-1",
                    "type": "matchsituation",
                    "name": "safe",
                    "time": 49,
                    "seconds": seconds,
                    "team": "home",
                    "disabled": disabled,
                    "updated_uts": "2026-12-24T16:00:00Z",
                    "X": 32,
                    "Y": 25,
                },
                {"name": "malformed event without provider id", "time": 49},
                None,
            ],
            }
        }]
    }


def test_normalize_match_info_preserves_provider_identity_and_coverage():
    result = sportradar.normalize_match_info(match_info())
    assert result["match_id"] == "77872558"
    assert result["home_team_id"] == "1184083"
    assert result["away_team"] == "Diyala FC"
    assert result["match_status"] == "live"
    assert result["period"] == "2"
    assert result["played_seconds"] == 3069
    assert result["coverage"]["hasstats"] is True


def test_normalize_match_info_rejects_missing_match_id():
    with pytest.raises(ValueError, match="maç kimliği"):
        sportradar.normalize_match_info({"data": {"match": {"matchstatus": "live"}}})


def test_stats_keep_period_strings_without_interpretation():
    result = sportradar.normalize_stats(stats_payload())
    assert result["values"]["attackperiod"]["value"]["home"] == "71/5"
    assert result["types"]["1029"] == "Tehlikeli atak"


def test_store_stats_deduplicates_unchanged_and_keeps_changed_values(conn):
    assert sportradar.store_stats(conn, "77872558", stats_payload(), "t1", 49, "2") is True
    assert sportradar.store_stats(conn, "77872558", stats_payload(), "t2", 49, "2") is False
    assert sportradar.store_stats(
        conn, "77872558", stats_payload(home_attacks=57), "t3", 50, "2"
    ) is True
    rows = conn.execute(
        "SELECT captured_at, payload_json FROM sportradar_stats_snapshots ORDER BY id"
    ).fetchall()
    assert [row["captured_at"] for row in rows] == ["t1", "t3"]
    assert json.loads(rows[1]["payload_json"])["values"]["1029"]["value"]["home"] == 57


def test_timeline_events_are_deduplicated_and_disabled_updates_are_saved(conn):
    assert sportradar.store_timeline(conn, timeline_payload(), "t1") == 1
    assert sportradar.store_timeline(conn, timeline_payload(), "t2") == 0
    assert sportradar.store_timeline(
        conn, timeline_payload(disabled=True, seconds=2910), "t3"
    ) == 1
    row = conn.execute(
        "SELECT event_time, event_seconds, disabled, first_seen_at, last_seen_at "
        "FROM sportradar_events WHERE match_id='77872558' AND event_id='event-1'"
    ).fetchone()
    assert row["event_time"] == 49
    assert row["event_seconds"] == 2910
    assert row["disabled"] == 1
    assert row["first_seen_at"] == "t1"
    assert row["last_seen_at"] == "t3"
    assert conn.execute("SELECT COUNT(*) FROM sportradar_events").fetchone()[0] == 1


def test_persist_bundle_checks_match_ids_before_writing(conn):
    wrong_timeline = timeline_payload()
    wrong_timeline["doc"][0]["data"]["match"]["_id"] = 999
    with pytest.raises(ValueError, match="maç kimlikleri farklı"):
        sportradar.persist_bundle(
            conn, match_info(), stats_payload(), wrong_timeline, "t1"
        )
    saved = conn.execute("SELECT event_id, sportradar_match_id, last_score FROM matches").fetchone()
    assert saved["event_id"] == "3478537"
    assert saved["sportradar_match_id"] == "77872558"
    assert saved["last_score"] == "0-1"


def test_persist_bundle_writes_match_stats_and_events(conn):
    result = sportradar.persist_bundle(
        conn, match_info(), stats_payload(), timeline_payload(), "t1"
    )
    assert result == {
        "match_id": "77872558",
        "stats_saved": True,
        "events_changed": 1,
    }
    saved = conn.execute(
        "SELECT home, away, last_score, minute, sportradar_match_id, "
        "sportradar_metadata_json FROM matches "
        "WHERE sportradar_match_id='77872558'"
    ).fetchone()
    assert saved["home"] == "Karbalaa"
    assert saved["away"] == "Diyala FC"
    assert saved["last_score"] == "0-0"
    assert saved["minute"] == "51"
    assert saved["sportradar_match_id"] == "77872558"
    metadata = json.loads(saved["sportradar_metadata_json"])
    assert metadata["coverage"]["liveodds"] is True


def test_db_init_installs_sportradar_schema(tmp_path):
    import db
    db.close_all()
    connection = db.init_db(str(tmp_path / "integrated.db"))
    try:
        names = {
            row["name"] for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "matches" in names
        assert "sportradar_matches" not in names
        assert "sportradar_stats_snapshots" in names
        assert "sportradar_events" in names
    finally:
        db.close_all()


def test_classify_feed_url_ignores_signed_query_and_accepts_only_known_endpoints():
    signed = (
        "https://lmt.fn.sportradar.com/common/tr/Etc:UTC/gismo/"
        "match_detailsextended/77872558?T=secret-signed-token"
    )
    assert sportradar.classify_feed_url(signed) == (
        "match_detailsextended", "77872558"
    )
    assert sportradar.classify_feed_url(
        "https://example.test/gismo/match_timelinedelta/77872558/"
    ) == ("match_timelinedelta", "77872558")
    assert sportradar.classify_feed_url(
        "https://example.test/gismo/other/77872558?T=secret"
    ) is None


def test_capture_response_persists_all_three_live_feeds(conn):
    base = "https://lmt.fn.sportradar.com/common/tr/Etc:UTC/gismo"
    info_url = base + "/match_info/77872558?T=private-token"
    stats_url = base + "/match_detailsextended/77872558?T=rotating-token"
    timeline_url = base + "/match_timelinedelta/77872558?T=another-token"

    info_result = sportradar.capture_response(
        conn, info_url, 200, match_info(), "2026-12-24T16:00:00.000"
    )
    stats_result = sportradar.capture_response(
        conn, stats_url, 200, stats_payload(), "2026-12-24T16:00:01.000"
    )
    timeline_result = sportradar.capture_response(
        conn, timeline_url, 200, timeline_payload(), "2026-12-24T16:00:02.000"
    )

    assert info_result["captured"] is True
    assert stats_result["stats_saved"] is True
    assert timeline_result["events_changed"] == 1
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM sportradar_stats_snapshots").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM sportradar_events").fetchone()[0] == 1
    feeds = {
        row["feed_name"]: row
        for row in conn.execute("SELECT * FROM sportradar_feed_state").fetchall()
    }
    assert set(feeds) == {
        "match_info", "match_detailsextended", "match_timelinedelta"
    }
    assert all(row["last_http_status"] == 200 for row in feeds.values())
    assert all(row["last_success_at"] for row in feeds.values())
    assert "private-token" not in json.dumps([
        dict(row) for row in conn.execute("SELECT * FROM sportradar_feed_state")
    ])


def test_capture_response_rejects_url_body_match_id_mismatch(conn):
    payload = match_info()
    payload["doc"][0]["data"]["match"]["_id"] = 123
    with pytest.raises(ValueError, match="kimlikleri farklı"):
        sportradar.capture_response(
            conn,
            "https://example.test/gismo/match_info/77872558?T=secret",
            200, payload, "t1",
        )
    assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1


def test_capture_response_records_http_errors_without_fake_data(conn):
    result = sportradar.capture_response(
        conn,
        "https://example.test/gismo/match_detailsextended/77872558?T=secret",
        403, None, "t1",
    )
    assert result == {
        "feed": "match_detailsextended",
        "match_id": "77872558",
        "captured": False,
        "reason": "HTTP status 403",
    }
    state = conn.execute(
        "SELECT last_http_status, last_success_at, last_error, response_count "
        "FROM sportradar_feed_state WHERE feed_name='match_detailsextended'"
    ).fetchone()
    assert state["last_http_status"] == 403
    assert state["last_success_at"] is None
    assert state["last_error"] == "HTTP status 403"
    assert state["response_count"] == 1
    assert conn.execute("SELECT COUNT(*) FROM sportradar_stats_snapshots").fetchone()[0] == 0


def test_stats_change_sequence_can_return_to_an_earlier_value(conn):
    assert sportradar.store_stats(conn, "77872558", stats_payload(76), "t1") is True
    assert sportradar.store_stats(conn, "77872558", stats_payload(57), "t2") is True
    assert sportradar.store_stats(conn, "77872558", stats_payload(76), "t3") is True
    rows = conn.execute(
        "SELECT captured_at FROM sportradar_stats_snapshots ORDER BY id"
    ).fetchall()
    assert [row["captured_at"] for row in rows] == ["t1", "t2", "t3"]


def test_init_schema_migrates_old_unique_hash_snapshot_table(tmp_path):
    import sqlite3
    connection = sqlite3.connect(str(tmp_path / "legacy.db"))
    connection.row_factory = sqlite3.Row
    connection.execute("""
        CREATE TABLE sportradar_stats_snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_id TEXT NOT NULL,
            captured_at TEXT NOT NULL,
            match_minute INTEGER,
            period TEXT,
            payload_hash TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            UNIQUE(match_id, payload_hash)
        )
    """)
    connection.execute("""
        INSERT INTO sportradar_stats_snapshots(
            match_id, captured_at, payload_hash, payload_json
        ) VALUES('77872558','t1','same-hash','{}')
    """)
    sportradar.init_schema(connection)
    indexes = connection.execute(
        "PRAGMA index_list(sportradar_stats_snapshots)"
    ).fetchall()
    assert not any(bool(row[2]) and str(row[3] or "") == "u" for row in indexes)
    connection.execute("""
        INSERT INTO sportradar_stats_snapshots(
            match_id, captured_at, payload_hash, payload_json
        ) VALUES('77872558','t2','same-hash','{}')
    """)
    assert connection.execute(
        "SELECT COUNT(*) FROM sportradar_stats_snapshots"
    ).fetchone()[0] == 2
    connection.close()
