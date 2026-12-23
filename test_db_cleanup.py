import os, sys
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