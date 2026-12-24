import json, os, sys
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path: sys.path.insert(0, ROOT)
import pytest, db

@pytest.fixture
def conn(tmp_path):
    db.close_all()
    c = db.init_db(str(tmp_path / "t.db"))
    yield c
    db.close_all()

def test_cleanup_old_snapshots(conn):
    from datetime import datetime, timedelta
    row = {"date":"2026-12-19","time":"17:00","league":"L","home":"A","away":"B",
           "event_id":"1","last_score":"0-0","minute":"10","active":True,"dk":{}}
    mid = db.upsert_match(conn, row, datetime.now().isoformat(timespec="seconds"))
    old = (datetime.now() - timedelta(days=10)).isoformat(timespec="seconds")
    new = datetime.now().isoformat(timespec="seconds")
    db.insert_snapshot(conn, mid, old, "10", "0-0", {"MS1":"2,00"})
    db.insert_snapshot(conn, mid, new, "11", "0-0", {"MS1":"1,90"})
    deleted = db.cleanup_old_snapshots(conn, retention_days=7)
    assert deleted == 1
    cnt = conn.execute("SELECT COUNT(*) AS c FROM odds_snapshots").fetchone()["c"]
    assert cnt == 1

def test_odds_movement_for_match(conn):
    from datetime import datetime, timedelta
    row = {"date":"2026-12-19","time":"17:00","league":"L","home":"A","away":"B",
           "event_id":"1","last_score":"0-0","minute":"10","active":True,"dk":{}}
    mid = db.upsert_match(conn, row, datetime.now().isoformat(timespec="seconds"))
    now = datetime.now()
    db.insert_snapshot(conn, mid, (now - timedelta(minutes=4)).isoformat(timespec="seconds"), "10", "0-0", {"MS1":"2,00"})
    db.insert_snapshot(conn, mid, now.isoformat(timespec="seconds"), "11", "0-0", {"MS1":"1,60"})
    mv = db.odds_movement_for_match(conn, mid, "MS1", 5)
    assert mv == (2.0, 1.6)
    assert db.odds_movement_for_match(conn, mid, "MSX", 5) is None

def test_snapshot_cleanup_never_deletes_match_or_minute_history(conn):
    from datetime import datetime, timedelta
    row = {"date":"2026-12-19","time":"17:00","league":"L","home":"Archive A","away":"Archive B",
           "event_id":"archive-1","last_score":"1-0","minute":"65","active":False,"dk":{}}
    mid = db.upsert_match(conn, row, datetime.now().isoformat(timespec="seconds"))
    db.upsert_minute_slot(
        conn, mid, "65",
        {"SK":"1-0", "MS1":"2,10"},
        datetime.now().isoformat(timespec="seconds"),
    )
    old = (datetime.now() - timedelta(days=30)).isoformat(timespec="seconds")
    db.insert_snapshot(conn, mid, old, "65", "1-0", {"MS1":"2,10"})

    deleted = db.cleanup_old_snapshots(conn, retention_days=7)

    assert deleted == 1
    assert conn.execute("SELECT COUNT(*) FROM matches WHERE id=?", (mid,)).fetchone()[0] == 1
    slot = conn.execute(
        "SELECT minute_key, sk, odds_json FROM minute_slots WHERE match_id=?", (mid,)
    ).fetchone()
    assert slot["minute_key"] == "65"
    assert slot["sk"] == "1-0"
    assert json.loads(slot["odds_json"])["MS1"] == "2,10"
    assert conn.execute("SELECT COUNT(*) FROM odds_snapshots").fetchone()[0] == 0


def test_minute_number_migration_and_composite_indexes(conn):
    row = {"date":"2026-12-19","time":"17:00","league":"L","home":"Migration A","away":"Migration B",
           "event_id":"migration-1","last_score":"1-0","minute":"90+2","active":False,"dk":{}}
    mid = db.upsert_match(conn, row, "2026-12-19T10:00:00")
    db.upsert_minute_slot(conn, mid, "90+2", {"SK":"1-0"}, "2026-12-19T10:00:00")
    slot = conn.execute(
        "SELECT minute_num FROM minute_slots WHERE match_id=?", (mid,)
    ).fetchone()
    assert slot["minute_num"] == 92

    indexes = {r["name"] for r in conn.execute("PRAGMA index_list(minute_slots)")}
    assert "idx_slots_minute_match" in indexes
    assert "idx_slots_match_minute" in indexes
