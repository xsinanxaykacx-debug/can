"""Sportradar live match ingestion primitives.

This module deliberately does not fetch signed Sportradar URLs. It normalizes
provider payloads and persists only observed data; transport/token renewal is
a separate, explicitly testable stage.
"""
import hashlib
import json
import re
from urllib.parse import urlsplit


SCHEMA = """
CREATE TABLE IF NOT EXISTS sportradar_stats_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id TEXT NOT NULL,
    captured_at TEXT NOT NULL,
    match_minute INTEGER,
    period TEXT,
    payload_hash TEXT NOT NULL,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_sr_stats_match_time
    ON sportradar_stats_snapshots(match_id, captured_at);
CREATE TABLE IF NOT EXISTS sportradar_stats_state (
    match_id TEXT PRIMARY KEY,
    payload_hash TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS sportradar_events (
    match_id TEXT NOT NULL,
    event_id TEXT NOT NULL,
    event_type TEXT,
    event_name TEXT,
    event_time INTEGER,
    event_seconds INTEGER,
    team TEXT,
    disabled INTEGER NOT NULL DEFAULT 0,
    injury_time INTEGER,
    updated_uts TEXT,
    payload_json TEXT NOT NULL,
    first_seen_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    PRIMARY KEY(match_id, event_id)
);
CREATE TABLE IF NOT EXISTS sportradar_feed_state (
    feed_name TEXT PRIMARY KEY,
    last_match_id TEXT,
    last_http_status INTEGER,
    last_success_at TEXT,
    last_error TEXT NOT NULL DEFAULT '',
    response_count INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_sr_events_match_time
    ON sportradar_events(match_id, event_seconds, event_time);
"""


def _dict(value):
    return value if isinstance(value, dict) else {}


def _root(payload):
    """Unwrap the Gismo doc[0].data envelope; also accept normalized test payloads."""
    if not isinstance(payload, dict):
        raise ValueError("Sportradar payload bir JSON nesnesi olmalı")
    docs = payload.get("doc")
    if isinstance(docs, list) and docs:
        first = _dict(docs[0])
        data = first.get("data")
        if isinstance(data, dict):
            return data
    data = payload.get("data")
    return data if isinstance(data, dict) else payload


def _text(value):
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _int_or_none(value):
    try:
        if value is None or value == "":
            return None
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _team(match, side):
    direct = _dict(match.get(side))
    teams = _dict(match.get("teams"))
    nested = _dict(teams.get(side))
    candidate = direct or nested
    if not candidate:
        return None, None
    team_id = candidate.get("_id", candidate.get("id"))
    name = candidate.get("name", candidate.get("shortname"))
    return _text(team_id), _text(name)


def normalize_match_info(payload):
    """Normalize match_info without guessing missing values."""
    root = _root(payload)
    match = _dict(root.get("match"))
    match_id = _text(match.get("_id", match.get("id", root.get("_id"))))
    if not match_id:
        raise ValueError("match_info içinde maç kimliği (_id) bulunamadı")

    home_id, home = _team(match, "home")
    away_id, away = _team(match, "away")
    result = _dict(match.get("result"))
    status = _dict(match.get("status"))
    timeinfo = _dict(match.get("timeinfo"))
    country = _dict(root.get("country"))
    tournament = _dict(root.get("tournament"))
    season = _dict(root.get("season"))
    coverage = _dict(root.get("coverage"))
    if not coverage:
        coverage = _dict(match.get("coverage"))

    return {
        "match_id": match_id,
        "home_team_id": home_id,
        "away_team_id": away_id,
        "home_team": home,
        "away_team": away,
        "country": _text(country.get("name")),
        "tournament": _text(tournament.get("name")),
        "season": _text(season.get("name")),
        "match_status": _text(match.get("matchstatus", status.get("name"))),
        "period": _text(match.get("p", status.get("period"))),
        "home_score": _int_or_none(result.get("home")),
        "away_score": _int_or_none(result.get("away")),
        "played_seconds": _int_or_none(timeinfo.get("played")),
        "coverage": coverage,
        "metadata": {
            "_dt": _dict(root.get("_dt")),
            "match": match,
            "country": country,
            "tournament": tournament,
            "season": season,
        },
    }


def _canonical_json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def normalize_stats(payload):
    """Keep the provider's original stat schema; do not reinterpret period strings."""
    root = _root(payload)
    values = root.get("values")
    index = root.get("index")
    types = root.get("types")
    if not isinstance(values, (dict, list)) or not isinstance(index, (dict, list)):
        raise ValueError("match_detailsextended içinde index/values alanları bulunamadı")
    # Gismo details values are keyed by stat and each entry contains
    # {name, value: {home, away}}. Preserve this provider structure verbatim.
    return {
        "match_id": _text(root.get("_matchid")),
        "teams": _dict(root.get("teams")),
        "index": index,
        "types": types if isinstance(types, (dict, list)) else {},
        "values": values,
    }


def normalize_timeline(payload):
    """Return match id and validated event dictionaries; preserve unknown fields."""
    root = _root(payload)
    match = _dict(root.get("match"))
    match_id = _text(match.get("_id", match.get("id", root.get("_id", root.get("_matchid")))))
    events = root.get("events")
    if not isinstance(events, list):
        raise ValueError("match_timelinedelta içinde events dizisi bulunamadı")
    if not match_id:
        raise ValueError("match_timelinedelta içinde maç kimliği bulunamadı")
    normalized = []
    for event in events:
        if not isinstance(event, dict):
            continue
        event_id = _text(event.get("_id", event.get("id")))
        if not event_id:
            continue
        normalized.append({
            "event_id": event_id,
            "event_type": _text(event.get("type", event.get("_typeid"))),
            "event_name": _text(event.get("name")),
            "event_time": _int_or_none(event.get("time")),
            "event_seconds": _int_or_none(event.get("seconds")),
            "team": _text(event.get("team")),
            "disabled": bool(event.get("disabled", False)),
            "injury_time": _int_or_none(event.get("injurytime")),
            "updated_uts": _text(event.get("updated_uts")),
            "payload": event,
        })
    return {"match_id": match_id, "events": normalized}


def init_schema(conn):
    """Install Sportradar tables and migrate the early hash-unique snapshot schema."""
    conn.executescript(SCHEMA)
    indexes = conn.execute(
        "PRAGMA index_list(sportradar_stats_snapshots)"
    ).fetchall()
    has_hash_unique = any(
        bool(row[2]) and str(row[3] or "") == "u"
        for row in indexes
    )
    if has_hash_unique:
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute("""
                CREATE TABLE sportradar_stats_snapshots_v2 (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    match_id TEXT NOT NULL,
                    captured_at TEXT NOT NULL,
                    match_minute INTEGER,
                    period TEXT,
                    payload_hash TEXT NOT NULL,
                    payload_json TEXT NOT NULL
                )
            """)
            conn.execute("""
                INSERT INTO sportradar_stats_snapshots_v2(
                    id, match_id, captured_at, match_minute, period,
                    payload_hash, payload_json
                )
                SELECT id, match_id, captured_at, match_minute, period,
                       payload_hash, payload_json
                FROM sportradar_stats_snapshots
            """)
            conn.execute("DROP TABLE sportradar_stats_snapshots")
            conn.execute(
                "ALTER TABLE sportradar_stats_snapshots_v2 "
                "RENAME TO sportradar_stats_snapshots"
            )
            conn.execute("""
                CREATE INDEX idx_sr_stats_match_time
                ON sportradar_stats_snapshots(match_id, captured_at)
            """)
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise


def classify_feed_url(url):
    """Return (feed, provider match id) without retaining signed query tokens."""
    path = urlsplit(str(url or "")).path
    match = re.search(
        r"/(match_info|match_detailsextended|match_timelinedelta)/(\d+)(?:/|$)",
        path,
    )
    if not match:
        return None
    return match.group(1), match.group(2)


def _record_feed_state(conn, feed, match_id, http_status, captured_at,
                       error="", success=False):
    conn.execute(
        """
        INSERT INTO sportradar_feed_state(
            feed_name, last_match_id, last_http_status, last_success_at,
            last_error, response_count
        ) VALUES(?,?,?,?,?,1)
        ON CONFLICT(feed_name) DO UPDATE SET
            last_match_id=excluded.last_match_id,
            last_http_status=excluded.last_http_status,
            last_success_at=CASE WHEN ? THEN excluded.last_success_at
                                 ELSE sportradar_feed_state.last_success_at END,
            last_error=excluded.last_error,
            response_count=sportradar_feed_state.response_count+1
        """,
        (feed, str(match_id), http_status,
         captured_at if success else None, str(error or "")[:500], 1 if success else 0),
    )


def record_feed_error(conn, url, error, captured_at, http_status=None):
    target = classify_feed_url(url)
    if not target:
        return False
    feed, match_id = target
    _record_feed_state(
        conn, feed, match_id, http_status, captured_at,
        error=str(error or "unknown error"), success=False,
    )
    return True


def capture_response(conn, url, http_status, payload, captured_at):
    """Persist one observed browser response; signed URL query is never stored."""
    target = classify_feed_url(url)
    if not target:
        return None
    feed, url_match_id = target
    if int(http_status or 0) != 200:
        error = "HTTP status " + str(http_status)
        _record_feed_state(
            conn, feed, url_match_id, http_status, captured_at,
            error=error, success=False,
        )
        return {"feed": feed, "match_id": url_match_id,
                "captured": False, "reason": error}

    if not isinstance(payload, dict):
        error = "response JSON object değil"
        _record_feed_state(
            conn, feed, url_match_id, http_status, captured_at,
            error=error, success=False,
        )
        return {"feed": feed, "match_id": url_match_id,
                "captured": False, "reason": error}

    if feed == "match_info":
        item = normalize_match_info(payload)
        body_match_id = item["match_id"]
        if body_match_id != url_match_id:
            raise ValueError("match_info URL ve gövde maç kimlikleri farklı")
        stored = store_match_info(conn, payload, captured_at)
        result = {"match_saved": bool(stored), "canonical_match_updated": bool(stored)}
    elif feed == "match_detailsextended":
        stats = normalize_stats(payload)
        body_match_id = stats.get("match_id")
        if body_match_id and body_match_id != url_match_id:
            raise ValueError("stats URL ve gövde maç kimlikleri farklı")
        match_minute = None
        period = None
        match_columns = {
            row[1] for row in conn.execute("PRAGMA table_info(matches)").fetchall()
        }
        canonical = None
        if {"minute", "sportradar_metadata_json", "sportradar_match_id"}.issubset(match_columns):
            canonical = conn.execute(
                """
                SELECT minute, sportradar_metadata_json
                FROM matches WHERE sportradar_match_id=? LIMIT 1
                """,
                (url_match_id,),
            ).fetchone()
        if canonical:
            minute_text = str(canonical["minute"] or "").strip()
            minute_match = re.fullmatch(r"(\d+)(?:\+(\d+))?", minute_text)
            if minute_match:
                match_minute = int(minute_match.group(1)) + int(minute_match.group(2) or 0)
            try:
                metadata = json.loads(canonical["sportradar_metadata_json"] or "{}")
                if isinstance(metadata, dict):
                    period = _text(metadata.get("period"))
            except (TypeError, ValueError):
                pass
        saved = store_stats(
            conn, url_match_id, payload, captured_at,
            match_minute=match_minute, period=period,
        )
        result = {"stats_saved": saved}
    else:
        normalized = normalize_timeline(payload)
        if normalized["match_id"] != url_match_id:
            raise ValueError("timeline URL ve gövde maç kimlikleri farklı")
        result = {"events_changed": store_timeline(conn, payload, captured_at)}

    _record_feed_state(
        conn, feed, url_match_id, http_status, captured_at,
        error="", success=True,
    )
    return {
        "feed": feed, "match_id": url_match_id,
        "captured": True, **result,
    }


def store_match_info(conn, payload, captured_at):
    """Enrich the existing canonical match row; never create a second match row."""
    item = normalize_match_info(payload)
    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(matches)").fetchall()
    }
    required = {"sportradar_match_id", "sportradar_metadata_json", "home",
                "away", "league", "last_score", "minute", "status",
                "active", "last_seen"}
    if not required.issubset(columns):
        # Standalone parser tests / legacy databases may not have the canonical
        # match table yet. Do not create a parallel provider match record.
        return None

    score = None
    if item["home_score"] is not None and item["away_score"] is not None:
        score = f'{item["home_score"]}-{item["away_score"]}'
    minute = (
        str(max(0, item["played_seconds"] // 60))
        if item["played_seconds"] is not None else None
    )
    status = str(item["match_status"] or "")
    active = 0 if status.casefold() in {"ended", "closed", "finished", "complete"} else 1

    cur = conn.execute(
        """
        UPDATE matches SET
            home=COALESCE(NULLIF(?, ''), home),
            away=COALESCE(NULLIF(?, ''), away),
            league=COALESCE(NULLIF(?, ''), league),
            last_score=COALESCE(?, last_score),
            minute=COALESCE(?, minute),
            status=COALESCE(NULLIF(?, ''), status),
            active=CASE WHEN ? IN ('ended','closed','finished','complete') THEN 0 ELSE active END,
            sportradar_metadata_json=?,
            last_seen=?
        WHERE sportradar_match_id=?
        """,
        (
            item["home_team"] or "", item["away_team"] or "",
            " · ".join(part for part in (item["country"], item["tournament"]) if part),
            score, minute, status, status.casefold(),
            _canonical_json({
                "coverage": item["coverage"],
                "metadata": item["metadata"],
                "home_team_id": item["home_team_id"],
                "away_team_id": item["away_team_id"],
                "period": item["period"],
                "played_seconds": item["played_seconds"],
            }),
            captured_at, item["match_id"],
        ),
    )
    return item if cur.rowcount else None


def store_stats(conn, match_id, payload, captured_at, match_minute=None, period=None):
    """Store a stats snapshot only when its observed payload changes."""
    normalized = normalize_stats(payload)
    serialized = _canonical_json(normalized)
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    current = conn.execute(
        "SELECT payload_hash FROM sportradar_stats_state WHERE match_id=?",
        (str(match_id),),
    ).fetchone()
    if current and current["payload_hash"] == digest:
        return False
    conn.execute(
        """
        INSERT OR IGNORE INTO sportradar_stats_snapshots(
            match_id, captured_at, match_minute, period, payload_hash, payload_json
        ) VALUES(?,?,?,?,?,?)
        """,
        (str(match_id), captured_at, _int_or_none(match_minute),
         _text(period), digest, serialized),
    )
    conn.execute(
        """
        INSERT INTO sportradar_stats_state(match_id, payload_hash, updated_at)
        VALUES(?,?,?)
        ON CONFLICT(match_id) DO UPDATE SET
            payload_hash=excluded.payload_hash, updated_at=excluded.updated_at
        """,
        (str(match_id), digest, captured_at),
    )
    return True


def store_timeline(conn, payload, captured_at):
    """Upsert timeline events by provider event id, including disabled updates."""
    normalized = normalize_timeline(payload)
    changed = 0
    for event in normalized["events"]:
        cur = conn.execute(
            """
            INSERT INTO sportradar_events(
                match_id, event_id, event_type, event_name, event_time,
                event_seconds, team, disabled, injury_time, updated_uts,
                payload_json, first_seen_at, last_seen_at
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(match_id, event_id) DO UPDATE SET
                event_type=excluded.event_type,
                event_name=excluded.event_name,
                event_time=excluded.event_time,
                event_seconds=excluded.event_seconds,
                team=excluded.team,
                disabled=excluded.disabled,
                injury_time=excluded.injury_time,
                updated_uts=excluded.updated_uts,
                payload_json=excluded.payload_json,
                last_seen_at=excluded.last_seen_at
            WHERE sportradar_events.payload_json <> excluded.payload_json
            """,
            (
                normalized["match_id"], event["event_id"], event["event_type"],
                event["event_name"], event["event_time"], event["event_seconds"],
                event["team"], 1 if event["disabled"] else 0, event["injury_time"],
                event["updated_uts"], _canonical_json(event["payload"]),
                captured_at, captured_at,
            ),
        )
        changed += max(cur.rowcount, 0)
    return changed


def persist_bundle(conn, match_info, stats, timeline, captured_at):
    """Persist related Sportradar feeds; reject cross-match payload combinations."""
    info = normalize_match_info(match_info)
    events = normalize_timeline(timeline)
    if info["match_id"] != events["match_id"]:
        raise ValueError("match_info ve timeline maç kimlikleri farklı")
    store_match_info(conn, match_info, captured_at)
    stats_saved = store_stats(
        conn, info["match_id"], stats, captured_at,
        match_minute=None, period=info["period"],
    )
    events_changed = store_timeline(conn, timeline, captured_at)
    return {
        "match_id": info["match_id"],
        "stats_saved": stats_saved,
        "events_changed": events_changed,
    }
