"""Conservative automatic Iddaa/Sportradar match-link tests."""
import json
import os
import sys
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import sportradar_matching


def setup_conn():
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
    return conn


def add_pair(conn, event_id="3478537", match_id="77872558", score="0-1"):
    metadata = {
        "_dt": {"date": "24/12/26", "time": "15:30", "tz": "UTC", "uts": 1798126200},
        "match": {
            "teams": {
                "home": {"countrycode": "IRQ"},
                "away": {"countrycode": "IRQ"},
            }
        },
    }
    conn.execute(
        """INSERT INTO matches VALUES(?,?,?,?,?,?,?,?,?)""",
        (event_id, "2026-12-24", "18:30", "IQ · Irak Ligi",
         "Karbalaa", "Diyala FC", score, "71", 1),
    )
    conn.execute(
        """INSERT INTO sportradar_matches VALUES(?,?,?,?,?,?,?,?,?)""",
        (match_id, "Karbalaa", "Diyala FC", "Stars League",
         "live", 0, 1, 4139, json.dumps(metadata)),
    )


def test_exact_live_candidate_links_with_utc_offset_and_country_evidence():
    conn = setup_conn()
    add_pair(conn)
    result = sportradar_matching.run_auto_matching(conn, "2026-12-24T20:10:00")
    assert result == {"created": 1, "candidates": 1, "ambiguous": 0}
    row = conn.execute("SELECT * FROM sportradar_match_links").fetchone()
    assert row["sportradar_match_id"] == "77872558"
    assert row["iddaa_event_id"] == "3478537"
    assert row["score"] >= 90
    evidence = json.loads(row["evidence_json"])
    assert evidence["kickoff_minutes_apart"] == 0
    assert evidence["competition_evidence"] == "country_code_and_league"
    conn.close()


def test_score_conflict_blocks_automatic_link():
    conn = setup_conn()
    add_pair(conn, score="0-0")
    result = sportradar_matching.run_auto_matching(conn, "t1")
    assert result["created"] == 0
    assert conn.execute("SELECT COUNT(*) FROM sportradar_match_links").fetchone()[0] == 0
    conn.close()


def test_multiple_qualifying_candidates_are_not_linked():
    conn = setup_conn()
    add_pair(conn)
    conn.execute(
        """INSERT INTO matches VALUES(?,?,?,?,?,?,?,?,?)""",
        ("second-event", "2026-12-24", "18:30", "IQ · Irak Ligi",
         "Karbalaa", "Diyala FC", "0-1", "71", 1),
    )
    result = sportradar_matching.run_auto_matching(conn, "t1")
    assert result["created"] == 0
    assert result["ambiguous"] == 2
    assert conn.execute("SELECT COUNT(*) FROM sportradar_match_links").fetchone()[0] == 0
    conn.close()


def test_team_order_is_mandatory():
    conn = setup_conn()
    add_pair(conn)
    conn.execute(
        "UPDATE sportradar_matches SET home_team='Diyala FC', away_team='Karbalaa'"
    )
    result = sportradar_matching.run_auto_matching(conn, "t1")
    assert result["created"] == 0
    conn.close()


def test_existing_link_is_never_overwritten_or_stolen():
    conn = setup_conn()
    add_pair(conn)
    conn.execute(
        """INSERT INTO sportradar_match_links(
               sportradar_match_id, iddaa_event_id, score, evidence_json,
               status, created_at, updated_at
           ) VALUES('77872558','manual-event',100,'{}','manual','old','old')"""
    )
    result = sportradar_matching.run_auto_matching(conn, "new")
    row = conn.execute("SELECT iddaa_event_id,status FROM sportradar_match_links").fetchone()
    assert result["created"] == 0
    assert row["iddaa_event_id"] == "manual-event"
    assert row["status"] == "manual"
    conn.close()



def test_iddaa_upsert_triggers_match_after_sportradar_info_arrives(tmp_path):
    import db
    import sportradar

    db.close_all()
    conn = db.init_db(str(tmp_path / "integration.db"))
    try:
        payload = {
            "doc": [{
                "data": {
                    "_dt": {
                        "date": "24/12/26", "time": "15:30",
                        "tz": "UTC", "uts": 1798126200,
                    },
                    "match": {
                        "_id": 77872558,
                        "matchstatus": "live",
                        "p": "2",
                        "result": {"home": 0, "away": 1},
                        "timeinfo": {"played": "4139"},
                        "teams": {
                            "home": {"_id": 1184083, "name": "Karbalaa", "countrycode": "IRQ"},
                            "away": {"_id": 1441765, "name": "Diyala FC", "countrycode": "IRQ"},
                        },
                    },
                    "tournament": {"name": "Stars League"},
                }
            }]
        }
        db.upsert_match(conn, {
            "event_id": "3478537", "sportradar_match_id": "77872558",
            "date": "2026-12-24", "time": "18:30",
            "league": "IQ · Irak Ligi", "home": "Karbalaa", "away": "Diyala FC",
            "last_score": "0-1", "minute": "71", "active": True,
        }, "2026-12-24T20:10:01")
        sportradar.store_match_info(conn, payload, "2026-12-24T20:10:02")
        rows = conn.execute(
            "SELECT event_id, sportradar_match_id, home, away, last_score "
            "FROM matches"
        ).fetchall()
        assert len(rows) == 1
        assert rows[0]["event_id"] == "3478537"
        assert rows[0]["sportradar_match_id"] == "77872558"
        assert rows[0]["home"] == "Karbalaa"
        assert rows[0]["away"] == "Diyala FC"
        assert rows[0]["last_score"] == "0-1"
    finally:
        db.close_all()



def test_real_live_pair_links_when_sportradar_omits_top_level_dt():
    """Regression for the observed Karbalaa-Diyala record with _dt=null."""
    conn = setup_conn()
    metadata = {
        "_dt": None,
        "match": {
            "teams": {
                "home": {"countrycode": "IRQ"},
                "away": {"countrycode": "IRQ"},
            }
        },
    }
    conn.execute(
        "INSERT INTO matches VALUES(?,?,?,?,?,?,?,?,?)",
        ("3478537", "2026-12-24", "18:30", "IQ · Irak Ligi",
         "Karbalaa", "Diyala FC", "0-1", "82", 1),
    )
    conn.execute(
        "INSERT INTO sportradar_matches VALUES(?,?,?,?,?,?,?,?,?)",
        ("77872558", "Karbalaa", "Diyala FC", "Stars League",
         "live", 0, 1, 4793, json.dumps(metadata)),
    )

    # captured_at is optional for a direct/manual matcher invocation.
    result = sportradar_matching.run_auto_matching(conn)

    assert result == {"created": 1, "candidates": 1, "ambiguous": 0}
    row = conn.execute("SELECT * FROM sportradar_match_links").fetchone()
    assert row["iddaa_event_id"] == "3478537"
    assert row["sportradar_match_id"] == "77872558"
    evidence = json.loads(row["evidence_json"])
    assert evidence["kickoff_known"] is False
    assert evidence["score_match"] is True
    assert evidence["minute_delta"] == 3
    conn.close()


def test_missing_kickoff_does_not_link_without_independent_live_evidence():
    conn = setup_conn()
    metadata = {
        "_dt": None,
        "match": {"teams": {
            "home": {"countrycode": "IRQ"},
            "away": {"countrycode": "IRQ"},
        }},
    }
    conn.execute(
        "INSERT INTO matches VALUES(?,?,?,?,?,?,?,?,?)",
        ("e1", "2026-12-24", "18:30", "IQ · Irak Ligi",
         "Karbalaa", "Diyala FC", "0-0", "82", 1),
    )
    conn.execute(
        "INSERT INTO sportradar_matches VALUES(?,?,?,?,?,?,?,?,?)",
        ("s1", "Karbalaa", "Diyala FC", "Stars League",
         "live", 0, 1, 4793, json.dumps(metadata)),
    )
    result = sportradar_matching.run_auto_matching(conn)
    assert result["created"] == 0
    assert result["candidates"] == 0
    conn.close()



def test_turkish_dotless_i_team_names_normalize_consistently():
    assert sportradar_matching._norm("Şanlıurfaspor") == sportradar_matching._norm("Sanliurfaspor")
