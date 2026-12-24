"""Arşiv büyümesi için indeks ve 30 bin maç ölçeği regresyon testi."""
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import db


def test_30k_match_archive_minute_lookup_uses_composite_index(tmp_path):
    db.close_all()
    conn = db.init_db(str(tmp_path / "scale.db"))
    try:
        conn.execute("BEGIN")
        matches = [
            (f"scale-{i}", f"2026-12-{(i % 28) + 1:02d}", "12:00", "League",
             f"Home {i}", f"Away {i}", "1-0", "0", "", 0,
             "2026-12-01T00:00:00", "2026-12-01T00:00:00")
            for i in range(30000)
        ]
        conn.executemany(
            """INSERT INTO matches(
                match_key,date,time,league,home,away,last_score,minute,status,active,first_seen,last_seen
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            matches,
        )
        slot_rows = []
        for match_id in range(1, 30001):
            slot_rows.append((match_id, "65", 65, "1-0", '{"MS1":"2,10"}'))
            slot_rows.append((match_id, "70", 70, "1-0", '{"MS1":"1,90"}'))
        conn.executemany(
            """INSERT INTO minute_slots(match_id,minute_key,minute_num,sk,odds_json)
               VALUES(?,?,?,?,?)""",
            slot_rows,
        )
        conn.commit()

        plan = conn.execute(
            """EXPLAIN QUERY PLAN
               SELECT match_id, minute_key, sk, odds_json
               FROM minute_slots
               WHERE minute_num BETWEEN 65 AND 65"""
        ).fetchall()
        plan_text = " ".join(str(tuple(row)) for row in plan)
        assert "idx_slots_minute_match" in plan_text

        found = conn.execute(
            "SELECT COUNT(*) FROM minute_slots WHERE minute_num BETWEEN 65 AND 65"
        ).fetchone()[0]
        assert found == 30000
        assert conn.execute("SELECT COUNT(*) FROM matches").fetchone()[0] == 30000
        assert conn.execute("SELECT COUNT(*) FROM minute_slots").fetchone()[0] == 60000
    finally:
        db.close_all()
