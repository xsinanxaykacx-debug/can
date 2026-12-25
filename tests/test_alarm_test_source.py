"""Test kaynaklı alarmların üretim geçmişinden temizlenmesi ve engellenmesi."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import db  # noqa: E402


def _event(source, alarm_id):
    return {
        "alarm_id": alarm_id,
        "match": "Real Fixture - Opponent",
        "league": "Test Lig",
        "market": "MS1",
        "value": "2,50",
        "op": ">",
        "target": 2.0,
        "source": source,
        "ts": "2026-12-24T00:17:38",
    }


def test_test_alarm_is_never_inserted(tmp_path):
    db.close_all()
    conn = db.init_db(str(tmp_path / "alarms.db"))
    try:
        assert db.insert_alarm_fired(conn, _event("test", "test-1")) is False
        assert conn.execute("SELECT COUNT(*) FROM alarms_fired").fetchone()[0] == 0
        assert db.insert_alarm_fired(conn, _event("rest", "rest-1")) is not False
        assert conn.execute("SELECT COUNT(*) FROM alarms_fired").fetchone()[0] == 1
    finally:
        db.close_all()


def test_init_db_preserves_all_existing_alarm_history(tmp_path):
    path = str(tmp_path / "legacy.db")
    db.close_all()
    conn = db.connect(path)
    db.insert_alarm_fired(conn, _event("rest", "real-1"))
    # Eski testten kalmış olabilecek kayıtlar da geçmişten otomatik silinmemeli.
    conn.execute(
        """INSERT INTO alarms_fired(
            alarm_id, match_text, league, market, value, op, target, source, fired_at
        ) VALUES(?,?,?,?,?,?,?,?,?)""",
        ("fake-ab", "A - B", "L", "MS1", "2,50", ">", "2.0", "rest",
         "2026-12-24T00:25:55"),
    )
    conn.execute(
        """INSERT INTO alarms_fired(
            alarm_id, match_text, league, market, value, op, target, source, fired_at
        ) VALUES(?,?,?,?,?,?,?,?,?)""",
        ("test-old", "A - B", "Test Lig", "MS1", "2,50", ">", "2.0", "test",
         "2026-12-24T00:17:38"),
    )
    db.close_all()

    conn = db.init_db(path)
    try:
        rows = conn.execute(
            "SELECT alarm_id, source FROM alarms_fired ORDER BY alarm_id"
        ).fetchall()
        assert [(r["alarm_id"], r["source"]) for r in rows] == [
            ("fake-ab", "rest"), ("real-1", "rest"), ("test-old", "test")
        ]
        # Görüntüleme sorgusu test kaynaklı kayıtları göstermemeye devam eder;
        # saklanan geçmiş satırları ise fiziksel olarak korunur.
        recent = db.stats_alarms_recent(conn, limit=50)
        assert {row["alarm_id"] for row in recent} == {"fake-ab", "real-1"}
    finally:
        db.close_all()


def test_recent_alarm_query_excludes_test_rows(tmp_path):
    db.close_all()
    conn = db.connect(str(tmp_path / "query.db"))
    try:
        db.insert_alarm_fired(conn, _event("rest", "rest-1"))
        conn.execute(
            """INSERT INTO alarms_fired(
                alarm_id, match_text, league, market, value, op, target, source, fired_at
            ) VALUES(?,?,?,?,?,?,?,?,?)""",
            ("legacy-test", "A - B", "Test Lig", "MS1", "2,50", ">", "2.0", "test",
             "2026-12-24T00:17:38"),
        )
        rows = db.stats_alarms_recent(conn, limit=50)
        assert len(rows) == 1
        assert rows[0]["source"] == "rest"
    finally:
        db.close_all()
