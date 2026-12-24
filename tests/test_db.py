"""
SQLite katmanı testleri.
Çalıştırma: pytest tests/test_db.py -vv
"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import db  # noqa: E402


@pytest.fixture
def conn(tmp_path):
    db_path = str(tmp_path / "test.db")
    db.close_all()
    conn = db.init_db(db_path)
    yield conn
    db.close_all()


def _sample_row():
    return {
        "date": "2026-12-19",
        "time": "17:00",
        "league": "Serie A",
        "home": "Sassuolo",
        "away": "Parma",
        "event_id": "123",
        "last_score": "1-0",
        "minute": "65",
        "active": True,
        "dk": {
            "65": {"SK": "1-0", "MS1": "2,50", "MSX": "3,35", "ts": "10:00", "MIN": "65'"},
            "66": {"SK": "1-0", "MS1": "2,40", "MSX": "3,40", "ts": "10:01", "MIN": "66'"},
        },
    }


# =========================================================
# Şema ve temel CRUD
# =========================================================

def test_schema_tables_exist(conn):
    tables = {
        r["name"] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    assert "meta" in tables
    assert "matches" in tables
    assert "minute_slots" in tables
    assert "odds_snapshots" in tables
    assert "alarms_fired" in tables


def test_upsert_match_insert_then_update(conn):
    row = _sample_row()
    mid1 = db.upsert_match(conn, row, "2026-12-19T10:00:00")
    mid2 = db.upsert_match(conn, {**row, "last_score": "2-0"}, "2026-12-19T10:01:00")
    assert mid1 == mid2

    r = conn.execute("SELECT * FROM matches WHERE id=?", (mid1,)).fetchone()
    assert r["last_score"] == "2-0"
    assert r["first_seen"] == "2026-12-19T10:00:00"
    assert r["last_seen"] == "2026-12-19T10:01:00"


def test_upsert_match_uses_stable_event_id_when_match_key_changes(conn):
    first = _sample_row()
    first_id = db.upsert_match(conn, first, "2026-12-19T10:00:00")

    # Aynı İddaa event_id; saat/takım yazımı değişse bile yeni maç satırı açılmaz.
    changed = {
        **first,
        "time": "17:01",
        "home": "SASSUOLO",
        "last_score": "2-0",
        "minute": "66",
    }
    second_id = db.upsert_match(conn, changed, "2026-12-19T10:01:00")

    assert second_id == first_id
    assert conn.execute(
        "SELECT COUNT(*) FROM matches WHERE event_id='123'"
    ).fetchone()[0] == 1
    saved = conn.execute(
        "SELECT match_key, home, last_score, minute, first_seen, last_seen "
        "FROM matches WHERE id=?",
        (first_id,),
    ).fetchone()
    assert saved["match_key"] == (
        "2026-12-19|17:01|SASSUOLO|Parma"
    )
    assert saved["home"] == "SASSUOLO"
    assert saved["last_score"] == "2-0"
    assert saved["minute"] == "66"
    assert saved["first_seen"] == "2026-12-19T10:00:00"
    assert saved["last_seen"] == "2026-12-19T10:01:00"


def test_matches_event_id_has_partial_unique_index(conn):
    indexes = {
        row["name"]: row
        for row in conn.execute("PRAGMA index_list(matches)").fetchall()
    }
    assert "idx_matches_event_id_unique" in indexes
    assert "idx_matches_sportradar_id_unique" in indexes

    row = _sample_row()
    db.upsert_match(conn, row, "2026-12-19T10:00:00")
    with pytest.raises(Exception):
        conn.execute(
            "INSERT INTO matches(match_key,event_id) VALUES(?,?)",
            ("another-key", "123"),
        )


def test_upsert_match_uses_sportradar_id_as_same_canonical_record(conn):
    first = {
        **_sample_row(),
        "sportradar_match_id": "77872558",
    }
    first_id = db.upsert_match(conn, first, "2026-12-19T10:00:00")

    # Aynı Sportradar karşılaşması yeni bir event_id ile tekrar gelirse
    # ikinci maç satırı açılmaz; mevcut canonical satır güncellenir.
    changed = {
        **first,
        "event_id": "456",
        "time": "17:02",
        "last_score": "2-1",
    }
    second_id = db.upsert_match(conn, changed, "2026-12-19T10:02:00")

    assert second_id == first_id
    assert conn.execute(
        "SELECT COUNT(*) FROM matches WHERE sportradar_match_id='77872558'"
    ).fetchone()[0] == 1
    saved = conn.execute(
        "SELECT event_id, sportradar_match_id, last_score FROM matches WHERE id=?",
        (first_id,),
    ).fetchone()
    assert saved["event_id"] == "456"
    assert saved["sportradar_match_id"] == "77872558"
    assert saved["last_score"] == "2-1"

    # Event ID geçici olarak eksik gelse de Sportradar ID aynı satırı bulur
    # ve mevcut event_id değerini silmez.
    third_id = db.upsert_match(
        conn,
        {**changed, "event_id": "", "last_score": "3-1"},
        "2026-12-19T10:03:00",
    )
    assert third_id == first_id
    saved = conn.execute(
        "SELECT event_id, sportradar_match_id, last_score FROM matches WHERE id=?",
        (first_id,),
    ).fetchone()
    assert saved["event_id"] == "456"
    assert saved["sportradar_match_id"] == "77872558"
    assert saved["last_score"] == "3-1"


def test_upsert_minute_slot_insert_then_update(conn):
    row = _sample_row()
    mid = db.upsert_match(conn, row, "2026-12-19T10:00:00")

    db.upsert_minute_slot(conn, mid, "65", row["dk"]["65"], "2026-12-19T10:00:00")
    r = conn.execute(
        "SELECT * FROM minute_slots WHERE match_id=? AND minute_key=?",
        (mid, "65"),
    ).fetchone()
    assert r["sk"] == "1-0"
    odds = json.loads(r["odds_json"])
    assert odds["MS1"] == "2,50"
    assert odds["MSX"] == "3,35"

    # Güncelle
    updated = dict(row["dk"]["65"])
    updated["MS1"] = "2,60"
    db.upsert_minute_slot(conn, mid, "65", updated, "2026-12-19T10:05:00")
    r2 = conn.execute(
        "SELECT * FROM minute_slots WHERE match_id=? AND minute_key=?",
        (mid, "65"),
    ).fetchone()
    odds2 = json.loads(r2["odds_json"])
    assert odds2["MS1"] == "2,60"
    # Tek satır olmalı
    cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM minute_slots WHERE match_id=? AND minute_key=?",
        (mid, "65"),
    ).fetchone()["c"]
    assert cnt == 1


def test_mark_inactive_except(conn):
    row = _sample_row()
    mid = db.upsert_match(conn, row, "2026-12-19T10:00:00")
    # Başka bir maç ekle
    row2 = {**row, "event_id": "124", "home": "Inter", "away": "Milan"}
    mid2 = db.upsert_match(conn, row2, "2026-12-19T10:00:00")

    seen = {f"{row['date']}|{row['time']}|{row['home']}|{row['away']}"}
    db.mark_inactive_except(conn, seen, "2026-12-19T10:05:00")

    r1 = conn.execute("SELECT active FROM matches WHERE id=?", (mid,)).fetchone()
    r2 = conn.execute("SELECT active FROM matches WHERE id=?", (mid2,)).fetchone()
    assert r1["active"] == 1
    assert r2["active"] == 0


def test_insert_snapshot_and_alarm(conn):
    row = _sample_row()
    mid = db.upsert_match(conn, row, "2026-12-19T10:00:00")
    db.insert_snapshot(
        conn, mid, "2026-12-19T10:00:00", "65", "1-0",
        {"MS1": "2,50", "MSX": "3,35"},
    )
    cnt = conn.execute(
        "SELECT COUNT(*) AS c FROM odds_snapshots WHERE match_id=?", (mid,)
    ).fetchone()["c"]
    assert cnt == 1

    db.insert_alarm_fired(conn, {
        "alarm_id": "a1",
        "match": "Sassuolo - Parma",
        "league": "Serie A",
        "market": "MS1",
        "value": "2,50",
        "op": ">",
        "target": 2.0,
        "source": "rest",
        "ts": "2026-12-19T10:00:00",
    })
    cnt2 = conn.execute(
        "SELECT COUNT(*) AS c FROM alarms_fired"
    ).fetchone()["c"]
    assert cnt2 == 1


# =========================================================
# Migration
# =========================================================

def test_migrate_from_json_runs_once(conn, tmp_path):
    json_path = tmp_path / "matris.json"
    payload = {
        "rows": [_sample_row()],
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f)

    migrated, count = db.migrate_from_json(conn, str(json_path))
    assert migrated is True
    assert count == 1

    # Maç ve slotlar yazıldı
    m = conn.execute("SELECT COUNT(*) AS c FROM matches").fetchone()["c"]
    s = conn.execute("SELECT COUNT(*) AS c FROM minute_slots").fetchone()["c"]
    assert m == 1
    assert s == 2

    # İkinci çağrı: tekrar etmez
    migrated2, count2 = db.migrate_from_json(conn, str(json_path))
    assert migrated2 is False
    assert count2 == 0


def test_migrate_from_json_missing_file_marks_migrated(conn, tmp_path):
    json_path = tmp_path / "yok.json"
    migrated, count = db.migrate_from_json(conn, str(json_path))
    assert migrated is False
    assert count == 0
    assert db.get_meta(conn, "migrated") == "1"


# =========================================================
# İstatistik sorguları
# =========================================================

def test_stats_summary_empty_db(conn):
    summary = db.stats_summary(conn)
    assert summary["live_matches"] == 0
    assert summary["total_matches"] == 0
    assert summary["leagues"] == []
    assert summary["avg_goals"] == 0.0


def test_stats_summary_with_data(conn):
    row = _sample_row()
    mid = db.upsert_match(conn, row, "2026-12-19T10:00:00")
    row2 = {**row, "event_id": "124", "home": "Inter", "away": "Milan", "last_score": "2-2", "league": "Serie A"}
    db.upsert_match(conn, row2, "2026-12-19T10:00:00")

    summary = db.stats_summary(conn)
    assert summary["live_matches"] == 2
    assert summary["total_matches"] == 2
    assert summary["avg_goals"] == 2.5  # (1+4)/2
    assert summary["scored_matches"] == 2
    assert any(l["league"] == "Serie A" and l["cnt"] == 2 for l in summary["leagues"])


def test_stats_odds_movement(conn):
    row = _sample_row()
    mid = db.upsert_match(conn, row, "2026-12-19T10:00:00")

    from datetime import datetime, timedelta
    now = datetime.now()
    t1 = (now - timedelta(minutes=10)).isoformat(timespec="seconds")
    t2 = (now - timedelta(minutes=5)).isoformat(timespec="seconds")
    t3 = now.isoformat(timespec="seconds")

    db.insert_snapshot(conn, mid, t1, "65", "0-0", {"MS1": "2,00"})
    db.insert_snapshot(conn, mid, t2, "66", "0-0", {"MS1": "1,80"})
    db.insert_snapshot(conn, mid, t3, "67", "1-0", {"MS1": "1,20"})

    result = db.stats_odds_movement(conn, minutes=60)
    assert len(result["down"]) >= 1
    down_ms1 = [m for m in result["down"] if m["market"] == "MS1"]
    assert down_ms1
    assert down_ms1[0]["first"] == 2.0
    assert down_ms1[0]["last"] == 1.2
    assert down_ms1[0]["pct"] < 0


def test_stats_alarms_recent(conn):
    for i in range(3):
        db.insert_alarm_fired(conn, {
            "alarm_id": f"a{i}",
            "match": f"M{i}",
            "league": "L",
            "market": "MS1",
            "value": "2,00",
            "op": ">",
            "target": 1.5,
            "source": "rest",
            "ts": f"2026-12-19T10:0{i}:00",
        })
    rows = db.stats_alarms_recent(conn, limit=10)
    assert len(rows) == 3
    assert rows[0]["alarm_id"] == "a2"  # en yeni başta


def test_stats_minute_histogram(conn):
    row = _sample_row()
    mid = db.upsert_match(conn, row, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, mid, "65", row["dk"]["65"], "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, mid, "66", row["dk"]["66"], "2026-12-19T10:01:00")

    hist = db.stats_minute_histogram(conn)
    assert len(hist) == 2
    minute_keys = {h["minute_key"] for h in hist}
    assert minute_keys == {"65", "66"}

def test_get_match_history_returns_minute_slots_and_snapshots(conn):
    row = {**_sample_row(), "sportradar_match_id": "77872558"}
    mid = db.upsert_match(conn, row, "2026-12-19T10:00:00")
    for minute_key, slot in row["dk"].items():
        db.upsert_minute_slot(conn, mid, minute_key, slot, "2026-12-19T10:00:00")

    db.insert_snapshot(
        conn, mid, "2026-12-19T10:00:00", "65", "1-0",
        {"MS1": "2,50", "MSX": "3,35"},
    )
    db.insert_snapshot(
        conn, mid, "2026-12-19T10:01:00", "66", "1-0",
        {"MS1": "2,40", "MSX": "3,40"},
    )

    conn.execute(
        "UPDATE matches SET sportradar_metadata_json=? WHERE id=?",
        ('{"coverage":{"liveodds":true}}', mid),
    )
    conn.execute("""
        INSERT INTO sportradar_stats_snapshots(
            match_id, captured_at, match_minute, period, payload_hash, payload_json
        ) VALUES(?,?,?,?,?,?)
    """, ("77872558", "2026-12-19T10:02:00", 66, "2", "hash-1", '{"values":{}}'))
    conn.execute("""
        INSERT INTO sportradar_events(
            match_id, event_id, event_type, event_name, event_time,
            event_seconds, team, disabled, injury_time, updated_uts,
            payload_json, first_seen_at, last_seen_at
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
    """, ("77872558", "goal-1", "goal", "Goal", 66, 3960,
          "home", 0, None, None, '{"score":"1-0"}', "t1", "t1"))

    history = db.get_match_history(conn, row["date"] + "|" + row["time"] + "|" + row["home"] + "|" + row["away"])
    assert history is not None
    assert history["match"]["event_id"] == "123"
    assert history["sportradar"]["match_id"] == "77872558"
    assert history["sportradar"]["metadata"]["coverage"]["liveodds"] is True
    assert len(history["sportradar"]["stats_snapshots"]) == 1
    assert history["sportradar"]["events"][0]["event_id"] == "goal-1"
    assert len(history["minute_slots"]) == 2
    assert history["minute_slots"][0]["minute_key"] == "65"
    assert history["minute_slots"][0]["odds"]["MS1"] == "2,50"
    assert len(history["snapshots"]) == 2
    assert history["snapshots"][0]["captured_at"] == "2026-12-19T10:00:00"
    assert history["snapshots"][1]["odds"]["MS1"] == "2,40"


def test_get_match_history_missing_match_returns_none(conn):
    assert db.get_match_history(conn, "missing|match|key") is None


# =========================================================
# Benzer canlı maç analizi
# =========================================================

def test_match_status_is_persisted_and_can_be_updated(conn):
    row = {**_sample_row(), "status": "ended", "active": False}
    mid = db.upsert_match(conn, row, "2026-12-19T12:00:00")
    saved = conn.execute(
        "SELECT status, active FROM matches WHERE id=?", (mid,)
    ).fetchone()
    assert saved["status"] == "ended"
    assert saved["active"] == 0


def test_get_match_minute_slot_returns_saved_odds(conn):
    row = _sample_row()
    mid = db.upsert_match(conn, row, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, mid, "65", row["dk"]["65"], "2026-12-19T10:00:00")

    key = row["date"] + "|" + row["time"] + "|" + row["home"] + "|" + row["away"]
    slot = db.get_match_minute_slot(conn, key, "65")
    assert slot is not None
    assert slot["sk"] == "1-0"
    assert slot["odds"]["MS1"] == "2,50"
    assert db.get_match_minute_slot(conn, key, "66") is None


def test_find_similar_live_matches_includes_inactive_scored_matches(conn):
    target = {
        **_sample_row(), "home": "Target", "away": "Match",
        "status": "", "active": True,
    }
    target_id = db.upsert_match(conn, target, "2026-12-19T10:00:00")
    target_slot = {
        "SK": "0-0", "MIN": "65'", "MS1": "2,50", "MSX": "3,35",
        "MS2": "2,80", "KGV": "1,90",
    }
    db.upsert_minute_slot(conn, target_id, "65", target_slot, "2026-12-19T10:00:00")

    completed = {
        **_sample_row(), "event_id": "124", "home": "Historical", "away": "Completed",
        "last_score": "2-1", "status": "ended", "active": False,
    }
    completed_id = db.upsert_match(conn, completed, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, completed_id, "65", {
        "SK": "0-0", "MIN": "65'", "MS1": "2,51", "MSX": "3,34",
        "MS2": "2,81", "KGV": "1,91",
    }, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, completed_id, "70", {
        "SK": "1-0", "MIN": "70'", "MS1": "2,20",
    }, "2026-12-19T10:05:00")

    # active=0 + geçerli son skor: eski kayıtlar status alanı boş olsa da
    # tamamlanmış arşiv maçı olarak değerlendirilir.
    inactive_scored = {
        **_sample_row(), "event_id": "125", "home": "Unknown", "away": "Status",
        "last_score": "0-0", "status": "", "active": False,
    }
    inactive_id = db.upsert_match(conn, inactive_scored, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, inactive_id, "65", target_slot, "2026-12-19T10:00:00")

    # status=ended tek başına yeterlidir; active=1 olsa da geçmişe alınır.
    ended_active = {
        **_sample_row(), "event_id": "126", "home": "Ended", "away": "Still Active",
        "last_score": "1-0", "status": "ended", "active": True,
    }
    ended_active_id = db.upsert_match(conn, ended_active, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, ended_active_id, "65", target_slot, "2026-12-19T10:00:00")

    # active=1 ve ended olmayan maç aday havuzuna girmemeli.
    active_unfinished = {
        **_sample_row(), "event_id": "127", "home": "Still", "away": "Live",
        "last_score": "0-0", "status": "", "active": True,
    }
    active_id = db.upsert_match(conn, active_unfinished, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, active_id, "65", target_slot, "2026-12-19T10:00:00")

    inactive_no_score = {
        **_sample_row(), "event_id": "128", "home": "No", "away": "Score",
        "last_score": "", "status": "", "active": False,
    }
    no_score_id = db.upsert_match(conn, inactive_no_score, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, no_score_id, "65", target_slot, "2026-12-19T10:00:00")

    target_key = target["date"] + "|" + target["time"] + "|" + target["home"] + "|" + target["away"]
    result = db.find_similar_live_matches(
        conn, target_key, "65", target_slot, tolerance=0.05,
        target_score=target_slot["SK"],
    )
    assert result["summary"]["count"] == 3
    assert result["summary"]["exact_count"] == 2
    assert result["summary"]["similar_count"] == 1
    by_home = {item["home"]: item for item in result["matches"]}
    assert set(by_home) == {"Historical", "Unknown", "Ended"}
    match = by_home["Historical"]
    assert match["minute_score"] == "0-0"
    assert match["final_score"] == "2-1"
    assert match["outcome"] == "1"
    assert match["goal_after_minute"] is True
    assert match["next_goal_minute"] == "70"


def test_find_similar_live_matches_accepts_user_selected_market_count_and_bad_tolerance(conn):
    result = db.find_similar_live_matches(
        conn, "some-key", "65", {"MS1": "2,00", "MSX": "3,00"},
        tolerance=0.05, market_keys=["MS1", "MSX"], target_score="0-0",
    )
    assert result["matches"] == []
    assert result["target_markets"] == 2
    assert result["selected_markets"] == ["MS1", "MSX"]
    with pytest.raises(ValueError):
        db.find_similar_live_matches(
            conn, "some-key", "65",
            {"MS1": "2,00", "MSX": "3,00", "MS2": "4,00"},
            tolerance=1.0, target_score="0-0",
        )



def test_find_similar_live_matches_uses_manual_minute_range_and_deduplicates(conn):
    target = {
        **_sample_row(), "home": "Target", "away": "Live",
        "status": "", "active": True,
    }
    target_id = db.upsert_match(conn, target, "2026-12-19T10:00:00")
    target_slot = {"SK": "0-0", "MS1": "2.50"}
    db.upsert_minute_slot(conn, target_id, "53", target_slot, "2026-12-19T10:00:00")

    historical = {
        **_sample_row(), "event_id": "124", "home": "Range", "away": "Candidate",
        "last_score": "2-1", "status": "ended", "active": False,
    }
    historical_id = db.upsert_match(conn, historical, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, historical_id, "50", {
        "SK": "0-0", "MS1": "2.50",
    }, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, historical_id, "54", {
        "SK": "0-0", "MS1": "2.50",
    }, "2026-12-19T10:04:00")
    db.upsert_minute_slot(conn, historical_id, "56", {
        "SK": "1-0", "MS1": "2.20",
    }, "2026-12-19T10:06:00")

    mismatched = {
        **_sample_row(), "event_id": "125", "home": "Wrong", "away": "Score",
        "last_score": "2-0", "status": "ended", "active": False,
    }
    mismatched_id = db.upsert_match(conn, mismatched, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, mismatched_id, "52", {
        "SK": "1-0", "MS1": "2.50",
    }, "2026-12-19T10:02:00")

    target_key = target["date"] + "|" + target["time"] + "|" + target["home"] + "|" + target["away"]
    result = db.find_similar_live_matches(
        conn, target_key, "53", target_slot, tolerance=0.05,
        market_keys=["MS1"], min_minute=50, max_minute=55,
        target_score=target_slot["SK"],
    )

    assert result["min_minute"] == 50
    assert result["max_minute"] == 55
    assert result["summary"]["count"] == 1
    assert [item["home"] for item in result["matches"]] == ["Range"]
    match = result["matches"][0]
    assert match["minute_score"] == "0-0"
    assert match["matched_minute"] == "54"
    assert match["minute_diff"] == 1
    assert match["next_goal_minute"] == "56"
    assert match["next_goal_delta"] == 2


def test_find_similar_live_matches_rejects_invalid_manual_minute_range(conn):
    with pytest.raises(ValueError, match="Min DK"):
        db.find_similar_live_matches(
            conn, "some-key", "53", {"MS1": "2.50"},
            market_keys=["MS1"], min_minute=56, max_minute=50,
            target_score="0-0",
        )


def test_connect_adds_status_column_to_existing_database(tmp_path):
    import sqlite3

    db.close_all()
    path = str(tmp_path / "legacy.db")
    legacy = sqlite3.connect(path)
    legacy.execute("""
        CREATE TABLE matches (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            match_key TEXT UNIQUE NOT NULL,
            event_id TEXT, date TEXT, time TEXT, league TEXT,
            home TEXT, away TEXT, last_score TEXT, minute TEXT,
            active INTEGER DEFAULT 1, first_seen TEXT, last_seen TEXT
        )
    """)
    legacy.commit()
    legacy.close()

    conn = db.connect(path)
    columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(matches)").fetchall()
    }
    assert "status" in columns
    db.close_all()


def test_mark_finished_event_ids_only_updates_terminal_ids(conn):
    ended = {**_sample_row(), "event_id": "terminal-1", "active": True}
    live = {**_sample_row(), "home": "Live", "away": "Match",
            "event_id": "still-live", "active": True}
    ended_id = db.upsert_match(conn, ended, "2026-12-19T10:00:00")
    live_id = db.upsert_match(conn, live, "2026-12-19T10:00:00")

    updated = db.mark_finished_event_ids(conn, {"terminal-1"})
    assert updated == 1
    ended_saved = conn.execute(
        "SELECT status, active FROM matches WHERE id=?", (ended_id,)
    ).fetchone()
    live_saved = conn.execute(
        "SELECT status, active FROM matches WHERE id=?", (live_id,)
    ).fetchone()
    assert ended_saved["status"] == "ended"
    assert ended_saved["active"] == 0
    assert live_saved["status"] == ""
    assert live_saved["active"] == 1

def test_similar_match_probabilities_use_only_filtered_final_scores(conn):
    target = {
        **_sample_row(), "home": "Target", "away": "Live",
        "status": "", "active": True,
    }
    target_id = db.upsert_match(conn, target, "2026-12-19T10:00:00")
    target_slot = {"SK": "0-0", "MS1": "2.50"}
    db.upsert_minute_slot(conn, target_id, "53", target_slot, "2026-12-19T10:00:00")

    final_scores = ["1-0", "1-1", "0-2", "2-2"]
    for index, final_score in enumerate(final_scores):
        historical = {
            **_sample_row(),
            "event_id": f"hist-{index}",
            "date": f"2026-12-{20 + index}",
            "home": f"Historical{index}",
            "away": "Candidate",
            "last_score": final_score,
            "status": "ended",
            "active": False,
        }
        historical_id = db.upsert_match(
            conn, historical, "2026-12-19T10:00:00"
        )
        db.upsert_minute_slot(conn, historical_id, "53", {
            "SK": "0-0", "MS1": "2.50",
        }, "2026-12-19T10:00:00")

    target_key = (
        target["date"] + "|" + target["time"] + "|"
        + target["home"] + "|" + target["away"]
    )
    result = db.find_similar_live_matches(
        conn, target_key, "53", target_slot, tolerance=0.05,
        market_keys=["MS1"], target_score="0-0",
    )

    assert result["summary"]["count"] == 4
    probabilities = result["summary"]["historical_probabilities"]
    assert probabilities["sample_count"] == 4
    markets = {item["key"]: item for item in probabilities["markets"]}

    ms = {item["key"]: item for item in markets["MS"]["options"]}
    assert (ms["1"]["count"], ms["1"]["pct"]) == (1, 25.0)
    assert (ms["X"]["count"], ms["X"]["pct"]) == (2, 50.0)
    assert (ms["2"]["count"], ms["2"]["pct"]) == (1, 25.0)

    kg = {item["key"]: item for item in markets["KG"]["options"]}
    assert (kg["KGV"]["count"], kg["KGV"]["pct"]) == (2, 50.0)
    assert (kg["KGY"]["count"], kg["KGY"]["pct"]) == (2, 50.0)

    over_25 = {item["key"]: item for item in markets["2,5"]["options"]}
    assert (over_25["2,5A"]["count"], over_25["2,5A"]["pct"]) == (3, 75.0)
    assert (over_25["2,5Ü"]["count"], over_25["2,5Ü"]["pct"]) == (1, 25.0)


def test_similar_matches_include_separate_five_minute_odds_movement(conn):
    target = {
        "date": "2026-12-24", "time": "14:55", "league": "Test",
        "home": "Live Home", "away": "Live Away", "last_score": "1-0",
        "minute": "10", "active": True,
    }
    target_id = db.upsert_match(conn, target, "2026-12-24T15:05:00")
    db.upsert_minute_slot(conn, target_id, "5", {
        "SK": "0-0", "MS1": "1.50"
    }, "2026-12-24T15:00:00")
    db.upsert_minute_slot(conn, target_id, "10", {
        "SK": "1-0", "MS1": "2.00"
    }, "2026-12-24T15:05:00")

    historical = {
        "date": "2026-12-20", "time": "12:00", "league": "Test",
        "home": "Old Home", "away": "Old Away", "last_score": "2-0",
        "minute": "10", "active": False, "status": "ended",
    }
    historical_id = db.upsert_match(conn, historical, "2026-12-20T12:00:00")
    db.upsert_minute_slot(conn, historical_id, "5", {
        "SK": "0-0", "MS1": "1.60"
    }, "2026-12-20T12:05:00")
    db.upsert_minute_slot(conn, historical_id, "10", {
        "SK": "1-0", "MS1": "2.10"
    }, "2026-12-20T12:10:00")

    result = db.find_similar_live_matches(
        conn,
        "2026-12-24|14:55|Live Home|Live Away",
        "10",
        {"MS1": "2.00"},
        tolerance=0.20,
        market_keys=["MS1"],
        target_score="1-0",
    )

    assert result["target_movement"]["markets"]["MS1"]["from_odds"] == 1.5
    assert result["target_movement"]["markets"]["MS1"]["to_odds"] == 2.0
    assert result["target_movement"]["markets"]["MS1"]["direction"] == "up"
    assert len(result["matches"]) == 1
    movement = result["matches"][0]["odds_movement"]["markets"]["MS1"]
    assert movement["from_odds"] == 1.6
    assert movement["to_odds"] == 2.1
    assert movement["direction"] == "up"
    assert movement["elapsed_minutes"] == 5


def test_similar_matches_mark_missing_odds_movement_unavailable(conn):
    target = {
        "date": "2026-12-24", "time": "14:55", "league": "Test",
        "home": "Live Home", "away": "Live Away", "last_score": "1-0",
        "minute": "10", "active": True,
    }
    target_id = db.upsert_match(conn, target, "2026-12-24T15:05:00")
    db.upsert_minute_slot(conn, target_id, "10", {
        "SK": "1-0", "MS1": "2.00"
    }, "2026-12-24T15:05:00")

    historical = {
        "date": "2026-12-20", "time": "12:00", "league": "Test",
        "home": "Old Home", "away": "Old Away", "last_score": "2-0",
        "minute": "10", "active": False, "status": "ended",
    }
    historical_id = db.upsert_match(conn, historical, "2026-12-20T12:00:00")
    db.upsert_minute_slot(conn, historical_id, "10", {
        "SK": "1-0", "MS1": "2.05"
    }, "2026-12-20T12:10:00")

    result = db.find_similar_live_matches(
        conn,
        "2026-12-24|14:55|Live Home|Live Away",
        "10",
        {"MS1": "2.00"},
        tolerance=0.10,
        market_keys=["MS1"],
        target_score="1-0",
    )
    assert len(result["matches"]) == 1
    assert result["target_movement"]["markets"] == {}
    assert result["matches"][0]["odds_movement"]["markets"] == {}


def test_similar_match_ranking_uses_movement_direction_and_magnitude(conn):
    target = {
        "date": "2026-12-24", "time": "14:55", "league": "Test",
        "home": "Live Home", "away": "Live Away", "last_score": "1-0",
        "minute": "10", "active": True,
    }
    target_id = db.upsert_match(conn, target, "2026-12-24T15:05:00")
    db.upsert_minute_slot(conn, target_id, "5", {
        "SK": "0-0", "MS1": "1.50"
    }, "2026-12-24T15:00:00")
    db.upsert_minute_slot(conn, target_id, "10", {
        "SK": "1-0", "MS1": "2.00"
    }, "2026-12-24T15:05:00")

    # Aynı mevcut oran ve skor: hareketi canlı maça benzeyen aday önce gelmeli.
    candidates = [
        ("Similar Move", "1.60", "2.10"),  # +31.25%, canlı +33.33%'e yakın
        ("Opposite Move", "2.50", "2.10"), # -16.00%, yön ters
    ]
    for index, (home, start_odds, end_odds) in enumerate(candidates):
        historical = {
            "date": f"2026-12-{20 + index}", "time": "12:00", "league": "Test",
            "home": home, "away": "Candidate", "last_score": "2-0",
            "minute": "10", "active": False, "status": "ended",
        }
        historical_id = db.upsert_match(conn, historical, "2026-12-20T12:00:00")
        db.upsert_minute_slot(conn, historical_id, "5", {
            "SK": "0-0", "MS1": start_odds
        }, "2026-12-20T12:05:00")
        db.upsert_minute_slot(conn, historical_id, "10", {
            "SK": "1-0", "MS1": end_odds
        }, "2026-12-20T12:10:00")

    result = db.find_similar_live_matches(
        conn,
        "2026-12-24|14:55|Live Home|Live Away",
        "10",
        {"MS1": "2.00"},
        tolerance=0.20,
        market_keys=["MS1"],
        target_score="1-0",
    )

    assert [item["home"] for item in result["matches"]] == [
        "Similar Move", "Opposite Move"
    ]
    similar, opposite = result["matches"]
    assert similar["movement_similarity_score"] > opposite["movement_similarity_score"]
    assert similar["movement_compared_markets"] == 1
    assert similar["movement_direction_matches"] == 1
    assert similar["similarity_score"] > opposite["similarity_score"]


def test_similar_match_without_movement_keeps_odds_only_score(conn):
    target = {
        "date": "2026-12-24", "time": "14:55", "league": "Test",
        "home": "Live Home", "away": "Live Away", "last_score": "1-0",
        "minute": "10", "active": True,
    }
    target_id = db.upsert_match(conn, target, "2026-12-24T15:05:00")
    db.upsert_minute_slot(conn, target_id, "5", {
        "SK": "0-0", "MS1": "1.50"
    }, "2026-12-24T15:00:00")
    db.upsert_minute_slot(conn, target_id, "10", {
        "SK": "1-0", "MS1": "2.00"
    }, "2026-12-24T15:05:00")

    historical = {
        "date": "2026-12-20", "time": "12:00", "league": "Test",
        "home": "Old Home", "away": "Old Away", "last_score": "2-0",
        "minute": "10", "active": False, "status": "ended",
    }
    historical_id = db.upsert_match(conn, historical, "2026-12-20T12:00:00")
    db.upsert_minute_slot(conn, historical_id, "10", {
        "SK": "1-0", "MS1": "2.05"
    }, "2026-12-20T12:10:00")

    result = db.find_similar_live_matches(
        conn,
        "2026-12-24|14:55|Live Home|Live Away",
        "10",
        {"MS1": "2.00"},
        tolerance=0.10,
        market_keys=["MS1"],
        target_score="1-0",
    )

    assert len(result["matches"]) == 1
    item = result["matches"][0]
    assert item["movement_similarity_score"] is None
    assert item["movement_compared_markets"] == 0
    assert item["similarity_score"] == item["odds_similarity_score"]


def test_historical_probabilities_show_wide_wilson_interval_for_three_of_three():
    candidates = [{"final_score": "0-1"} for _ in range(3)]
    result = db._historical_result_probabilities(candidates)

    assert result["sample_count"] == 3
    assert result["sample_reliability"]["level"] == "very_low"
    ms = next(item for item in result["markets"] if item["key"] == "MS")
    away = next(item for item in ms["options"] if item["key"] == "2")
    assert away["count"] == 3
    assert away["pct"] == 100.0
    assert away["ci95_low"] == 43.9
    assert away["ci95_high"] == 100.0


def test_historical_probabilities_use_wilson_interval_for_zero_successes():
    result = db._historical_result_probabilities(
        [{"final_score": "0-1"} for _ in range(3)]
    )
    ms = next(item for item in result["markets"] if item["key"] == "MS")
    home = next(item for item in ms["options"] if item["key"] == "1")
    assert home["pct"] == 0.0
    assert home["ci95_low"] == 0.0
    assert home["ci95_high"] == 56.1


def test_historical_probabilities_sample_reliability_thresholds():
    cases = [
        (0, "veri_yok"),
        (3, "very_low"),
        (10, "low"),
        (30, "moderate"),
        (100, "larger"),
    ]
    for count, expected_level in cases:
        result = db._historical_result_probabilities(
            [{"final_score": "1-0"} for _ in range(count)]
        )
        assert result["sample_reliability"]["level"] == expected_level
        for market in result["markets"]:
            for option in market["options"]:
                if count == 0:
                    assert option["ci95_low"] is None
                    assert option["ci95_high"] is None
                else:
                    assert 0 <= option["ci95_low"] <= option["ci95_high"] <= 100


def test_historical_probabilities_report_wilson_method_and_confidence_level():
    result = db._historical_result_probabilities([{"final_score": "1-1"}])
    assert result["interval_method"] == "Wilson"
    assert result["confidence_level"] == 95

def test_next_goal_window_statistics_use_window_specific_observed_samples():
    candidates = [
        {"next_goal_delta": 3, "next_goal_observation": "goal_recorded",
         "next_goal_observed_through": 3},
        # İlk 5 dakika kesintisiz gözlenmiş; 8. dakikadaki golün 5 dk
        # penceresinden sonra olduğu biliniyor, ancak 10 dk penceresi bilinmiyor.
        {"next_goal_delta": 8, "next_goal_observation": "goal_recorded",
         "next_goal_observed_through": 5},
        {"next_goal_delta": 20, "next_goal_observation": "goal_recorded",
         "next_goal_observed_through": 20},
        {"next_goal_delta": None, "next_goal_observation": "no_goal",
         "next_goal_observed_through": 0},
        {"next_goal_delta": None, "next_goal_observation": "unknown",
         "next_goal_observed_through": 0},
    ]

    result = db._next_goal_window_statistics(candidates)

    assert result[5]["goal_count"] == 1
    assert result[5]["sample_count"] == 4
    assert result[5]["pct"] == 25.0
    assert result[5]["ci95_low"] == 4.6
    assert result[5]["ci95_high"] == 69.9

    assert result[10]["goal_count"] == 1
    assert result[10]["sample_count"] == 3
    assert result[10]["pct"] == 33.3
    assert result[10]["ci95_low"] == 6.1
    assert result[10]["ci95_high"] == 79.2

    assert result[15]["goal_count"] == 1
    assert result[15]["sample_count"] == 3
    assert result[15]["pct"] == 33.3
    assert result[15]["sample_reliability"]["level"] == "very_low"


def test_next_goal_window_statistics_show_no_data_without_observed_matches():
    result = db._next_goal_window_statistics([
        {"next_goal_delta": None, "next_goal_observation": "unknown"},
    ])

    for window in (5, 10, 15):
        assert result[window]["goal_count"] == 0
        assert result[window]["sample_count"] == 0
        assert result[window]["pct"] is None
        assert result[window]["ci95_low"] is None
        assert result[window]["ci95_high"] is None
        assert result[window]["sample_reliability"]["level"] == "veri_yok"


def test_similar_matches_count_final_no_goal_as_observed_but_exclude_unknown_timing(conn):
    target = {
        "date": "2026-12-24", "time": "15:00", "league": "Test",
        "home": "Target", "away": "Live", "last_score": "0-0",
        "minute": "10", "active": True,
    }
    target_id = db.upsert_match(conn, target, "2026-12-24T15:10:00")
    db.upsert_minute_slot(conn, target_id, "10", {
        "SK": "0-0", "MS1": "2.00",
    }, "2026-12-24T15:10:00")

    no_goal = {
        "date": "2026-12-20", "time": "12:00", "league": "Test",
        "home": "No Goal", "away": "Match", "last_score": "0-0",
        "minute": "10", "active": False, "status": "ended",
    }
    no_goal_id = db.upsert_match(conn, no_goal, "2026-12-20T12:00:00")
    db.upsert_minute_slot(conn, no_goal_id, "10", {
        "SK": "0-0", "MS1": "2.00",
    }, "2026-12-20T12:10:00")

    unknown_timing = {
        "date": "2026-12-21", "time": "12:00", "league": "Test",
        "home": "Unknown", "away": "Timing", "last_score": "1-0",
        "minute": "10", "active": False, "status": "ended",
    }
    unknown_id = db.upsert_match(conn, unknown_timing, "2026-12-21T12:00:00")
    db.upsert_minute_slot(conn, unknown_id, "10", {
        "SK": "0-0", "MS1": "2.00",
    }, "2026-12-21T12:10:00")

    target_key = "2026-12-24|15:00|Target|Live"
    result = db.find_similar_live_matches(
        conn, target_key, "10", {"MS1": "2.00"},
        market_keys=["MS1"], target_score="0-0",
    )

    assert result["summary"]["count"] == 2
    by_home = {item["home"]: item for item in result["matches"]}
    assert by_home["No Goal"]["next_goal_observation"] == "no_goal"
    assert by_home["Unknown"]["next_goal_observation"] == "unknown"

    stats = result["summary"]["next_goal_window_stats"]
    for window in (5, 10, 15):
        assert stats[window]["goal_count"] == 0
        assert stats[window]["sample_count"] == 1
        assert stats[window]["pct"] == 0.0
        assert stats[window]["ci95_low"] == 0.0
        assert stats[window]["ci95_high"] == 79.3

    # Genel sonraki gol sayacı da yalnızca gözlemlenebilir maçları paydaya alır.
    assert result["summary"]["goal_after_count"] == 0
    assert result["summary"]["goal_after_sample_count"] == 1
    assert result["summary"]["goal_after_pct"] == 0.0



def test_similar_match_query_uses_minute_range_and_keeps_exact_score_filter(conn):
    target = _sample_row()
    target["home"] = "Target"
    target["away"] = "Match"
    target["active"] = True
    target_id = db.upsert_match(conn, target, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, target_id, "65", target["dk"]["65"], "2026-12-19T10:00:00")

    candidate = _sample_row()
    candidate["home"] = "Historical"
    candidate["away"] = "Match"
    candidate["active"] = False
    candidate["last_score"] = "2-0"
    candidate_id = db.upsert_match(conn, candidate, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, candidate_id, "65", candidate["dk"]["65"], "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, candidate_id, "80", {"SK":"2-0","MS1":"2,00"}, "2026-12-19T10:15:00")

    result = db.find_similar_live_matches(
        conn, target["date"]+"|"+target["time"]+"|"+target["home"]+"|"+target["away"],
        "65", {"MS1":"2,50"}, tolerance=0.05, market_keys=["MS1"],
        min_minute=64, max_minute=66, target_score="1-0",
    )
    assert len(result["matches"]) == 1
    assert result["matches"][0]["home"] == "Historical"


def test_legacy_match_link_is_migrated_into_canonical_match_row(tmp_path):
    import sqlite3

    db.close_all()
    path = str(tmp_path / "legacy-links.db")
    legacy = sqlite3.connect(path)
    legacy.execute("""
        CREATE TABLE matches(
            id INTEGER PRIMARY KEY, match_key TEXT UNIQUE NOT NULL,
            event_id TEXT, date TEXT, time TEXT, league TEXT,
            home TEXT, away TEXT, last_score TEXT, minute TEXT,
            status TEXT DEFAULT '', active INTEGER DEFAULT 1,
            first_seen TEXT, last_seen TEXT
        )
    """)
    legacy.execute("""
        INSERT INTO matches VALUES(
            1, '2026-12-24|18:30|Karbalaa|Diyala FC', '3478537',
            '2026-12-24', '18:30', 'Irak Ligi', 'Karbalaa',
            'Diyala FC', '0-1', '71', 'live', 1, 't0', 't0'
        )
    """)
    legacy.execute("""
        CREATE TABLE sportradar_match_links(
            sportradar_match_id TEXT, iddaa_event_id TEXT
        )
    """)
    legacy.execute(
        "INSERT INTO sportradar_match_links VALUES(?,?)",
        ("77872558", "3478537"),
    )
    legacy.commit()
    legacy.close()

    conn = db.init_db(path)
    try:
        row = conn.execute(
            "SELECT event_id, sportradar_match_id FROM matches WHERE id=1"
        ).fetchone()
        assert row["event_id"] == "3478537"
        assert row["sportradar_match_id"] == "77872558"
        assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 1
    finally:
        db.close_all()
