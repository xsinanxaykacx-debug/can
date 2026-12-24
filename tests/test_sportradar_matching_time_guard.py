"""Kickoff guard regression test for Sportradar/Iddaa matching."""
import json
import os
import sys
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import sportradar_matching


def test_kickoff_outside_thirty_minutes_is_not_a_candidate():
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript("""
        CREATE TABLE matches(
            event_id TEXT, date TEXT, time TEXT, league TEXT,
            home TEXT, away TEXT, last_score TEXT, minute TEXT, active INTEGER
        );
        CREATE TABLE sportradar_matches(
            match_id TEXT, home_team TEXT, away_team TEXT, tournament TEXT,
            match_status TEXT, home_score INTEGER, away_score INTEGER,
            played_seconds INTEGER, metadata_json TEXT
        );
    """)
    sportradar_matching.init_schema(conn)
    metadata = {
        "_dt": {"date": "24/12/26", "time": "14:30", "tz": "UTC", "uts": 1798122600},
        "match": {"teams": {
            "home": {"countrycode": "IRQ"},
            "away": {"countrycode": "IRQ"},
        }},
    }
    conn.execute(
        "INSERT INTO matches VALUES(?,?,?,?,?,?,?,?,?)",
        ("e1", "2026-12-24", "18:30", "IQ · Irak Ligi",
         "Karbalaa", "Diyala FC", "0-1", "71", 1),
    )
    conn.execute(
        "INSERT INTO sportradar_matches VALUES(?,?,?,?,?,?,?,?,?)",
        ("s1", "Karbalaa", "Diyala FC", "Stars League",
         "live", 0, 1, 4139, json.dumps(metadata)),
    )
    result = sportradar_matching.run_auto_matching(conn, "t1")
    assert result["created"] == 0
    assert conn.execute("SELECT COUNT(*) FROM sportradar_match_links").fetchone()[0] == 0
    conn.close()
