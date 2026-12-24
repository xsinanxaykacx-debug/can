"""Conservative one-to-one matching between live Iddaa and Sportradar matches."""
import json
import re
import sqlite3
import unicodedata
from datetime import datetime, timedelta, timezone


SCHEMA = """
CREATE TABLE IF NOT EXISTS sportradar_match_links (
    sportradar_match_id TEXT PRIMARY KEY,
    iddaa_event_id TEXT NOT NULL UNIQUE,
    score INTEGER NOT NULL,
    evidence_json TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'automatic',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sr_match_links_event
    ON sportradar_match_links(iddaa_event_id);
"""


def init_schema(conn):
    conn.executescript(SCHEMA)


def _norm(value):
    # NFKD does not decompose Turkish dotless ı; normalize it explicitly.
    value = str(value or "").translate(str.maketrans({"ı": "i", "İ": "i", "ß": "ss", "æ": "ae", "ø": "o", "ł": "l"}))
    value = unicodedata.normalize("NFKD", value)
    value = "".join(ch for ch in value if not unicodedata.combining(ch))
    value = value.casefold()
    return re.sub(r"[^a-z0-9]+", "", value)


def _minute(value):
    match = re.search(r"\d+", str(value or ""))
    return int(match.group()) if match else None


def _score(value):
    match = re.fullmatch(r"\s*(\d+)\s*[-:]\s*(\d+)\s*", str(value or ""))
    return (int(match.group(1)), int(match.group(2))) if match else None


def _kickoff(metadata_json):
    try:
        metadata = json.loads(metadata_json or "{}")
        dt = metadata.get("_dt") or {}
        uts = dt.get("uts")
        if uts is not None:
            return datetime.fromtimestamp(float(uts), tz=timezone.utc)
        date = datetime.strptime(str(dt.get("date")), "%d/%m/%y").date()
        clock = datetime.strptime(str(dt.get("time")), "%H:%M").time()
        return datetime.combine(date, clock, tzinfo=timezone.utc)
    except (TypeError, ValueError, OverflowError):
        return None


def _iddaa_kickoff(row):
    try:
        local = datetime.strptime(
            str(row["date"]) + " " + str(row["time"]), "%Y-%m-%d %H:%M"
        )
        return local.replace(tzinfo=timezone(timedelta(hours=3))).astimezone(timezone.utc)
    except (TypeError, ValueError):
        return None


def _country_compatible(league, metadata_json):
    try:
        metadata = json.loads(metadata_json or "{}")
        match = metadata.get("match") or {}
        teams = match.get("teams") or {}
        home = teams.get("home") or {}
        away = teams.get("away") or {}
        codes = {
            str(home.get("countrycode") or "").upper(),
            str(away.get("countrycode") or "").upper(),
        } - {""}
    except (TypeError, ValueError):
        codes = set()
    league_norm = _norm(league)
    return bool(
        ("IRQ" in codes and any(x in league_norm for x in ("iraq", "irak", "iq")))
        or ("TUR" in codes and any(x in league_norm for x in ("turkey", "turkiye", "turkiye")))
    )


def _candidate(iddaa, sr):
    home_ok = _norm(iddaa["home"]) == _norm(sr["home_team"])
    away_ok = _norm(iddaa["away"]) == _norm(sr["away_team"])
    if not (home_ok and away_ok):
        return None

    sr_status = _norm(sr["match_status"])
    if sr_status not in ("live", "inplay", "playing"):
        return None

    iddaa_start = _iddaa_kickoff(iddaa)
    sr_start = _kickoff(sr["metadata_json"])
    kickoff_known = bool(iddaa_start and sr_start)
    if kickoff_known:
        kickoff_delta = abs((iddaa_start - sr_start).total_seconds()) / 60
        if kickoff_delta > 30:
            return None
        kickoff_points = 20 if kickoff_delta <= 5 else 15 if kickoff_delta <= 15 else 8
    else:
        # Kickoff metadata is absent; require independent live evidence below.
        kickoff_delta = None
        kickoff_points = 0

    league_iddaa = _norm(iddaa["league"])
    league_sr = _norm(sr["tournament"])
    if league_iddaa and league_sr and (
        league_iddaa in league_sr or league_sr in league_iddaa
    ):
        league_points, league_reason = 15, "competition_name"
    elif _country_compatible(iddaa["league"], sr["metadata_json"]):
        league_points, league_reason = 15, "country_code_and_league"
    else:
        league_points, league_reason = 0, "competition_not_confirmed"

    iddaa_minute = _minute(iddaa["minute"])
    sr_minute = (
        int(sr["played_seconds"]) // 60
        if sr["played_seconds"] is not None else None
    )
    minute_delta = (
        abs(iddaa_minute - sr_minute)
        if iddaa_minute is not None and sr_minute is not None else None
    )
    minute_points = (
        10 if minute_delta is not None and minute_delta <= 2
        else 8 if minute_delta is not None and minute_delta <= 5
        else 5 if minute_delta is not None and minute_delta <= 8
        else 0
    )

    iddaa_score = _score(iddaa["last_score"])
    sr_score = (
        (sr["home_score"], sr["away_score"])
        if sr["home_score"] is not None and sr["away_score"] is not None
        else None
    )
    score_match = bool(iddaa_score and sr_score and iddaa_score == sr_score)
    score_conflict = bool(iddaa_score and sr_score and iddaa_score != sr_score)
    score_points = 5 if score_match else (-10 if score_conflict else 0)

    total = 25 + 25 + (kickoff_points if kickoff_known else 0) + league_points + minute_points + score_points
    if not kickoff_known:
        # Missing kickoff is accepted only with independent, mutually
        # corroborating live evidence. Never infer a link from team names alone.
        if not (league_points > 0 and score_match and minute_delta is not None and minute_delta <= 5):
            return None
    return {
        "score": total,
        "evidence": {
            "home_team": 25,
            "away_team": 25,
            "kickoff_known": kickoff_known,
            "kickoff_minutes_apart": round(kickoff_delta, 2) if kickoff_known else None,
            "kickoff_points": kickoff_points if kickoff_known else 0,
            "competition_evidence": league_reason,
            "competition_points": league_points,
            "minute_delta": minute_delta,
            "minute_points": minute_points,
            "score_match": score_match,
            "score_conflict": score_conflict,
            "score_points": score_points,
        },
    }


def run_auto_matching(conn, captured_at=None, threshold=90, event_id=None):
    """Persist only unique, reciprocal, high-confidence live match pairs."""
    if captured_at is None:
        captured_at = datetime.now().astimezone().isoformat(timespec="seconds")
    tables = {
        row[0] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    required = {"matches", "sportradar_matches", "sportradar_match_links"}
    if not required.issubset(tables):
        return {"created": 0, "candidates": 0, "ambiguous": 0}

    if event_id is None:
        iddaa_rows = conn.execute(
            """SELECT event_id, date, time, league, home, away, last_score, minute
               FROM matches WHERE active=1 AND COALESCE(event_id, '')<>''"""
        ).fetchall()
    else:
        iddaa_rows = conn.execute(
            """SELECT event_id, date, time, league, home, away, last_score, minute
               FROM matches WHERE active=1 AND event_id=?""",
            (str(event_id),),
        ).fetchall()
    sr_rows = conn.execute(
        """SELECT match_id, home_team, away_team, tournament, match_status,
                  home_score, away_score, played_seconds, metadata_json
           FROM sportradar_matches
           WHERE LOWER(COALESCE(match_status, '')) IN ('live','inplay','playing')"""
    ).fetchall()

    candidates = []
    by_iddaa = {}
    by_sr = {}
    for sr in sr_rows:
        for iddaa in iddaa_rows:
            result = _candidate(iddaa, sr)
            if result:
                # Missing kickoff is acceptable only through the strict
                # corroboration gate in _candidate; its score threshold is 78.
                required_threshold = (
                    min(threshold, 78)
                    if not result["evidence"]["kickoff_known"]
                    else threshold
                )
                if result["score"] < required_threshold:
                    continue
                item = (str(sr["match_id"]), str(iddaa["event_id"]), result)
                candidates.append(item)
                by_iddaa.setdefault(item[1], []).append(item)
                by_sr.setdefault(item[0], []).append(item)

    created = 0
    ambiguous = 0
    for sr_id, event_id, result in candidates:
        if len(by_iddaa[event_id]) != 1 or len(by_sr[sr_id]) != 1:
            ambiguous += 1
            continue
        try:
            cur = conn.execute(
                """INSERT OR IGNORE INTO sportradar_match_links(
                       sportradar_match_id, iddaa_event_id, score,
                       evidence_json, status, created_at, updated_at
                   ) VALUES(?,?,?,?,?,?,?)""",
                (
                    sr_id, event_id, result["score"],
                    json.dumps(result["evidence"], ensure_ascii=False, sort_keys=True),
                    "automatic", captured_at, captured_at,
                ),
            )
            created += max(cur.rowcount, 0)
        except sqlite3.IntegrityError:
            # Either side is already linked; never steal or overwrite a link.
            continue

    return {
        "created": created,
        "candidates": len(candidates),
        "ambiguous": ambiguous,
    }
