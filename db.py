"""
EXOR DK SQLite arşiv katmanı.
- WAL modu (eşzamanlı okuma/yazma)
- Thread-safe bağlantı (thread-local)
- Migration: meta tablosunda 'migrated' bayrağı
"""
import json
import os
import sqlite3
import threading
from datetime import datetime

_LOCK = threading.RLock()
_LOCAL = threading.local()

SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_key TEXT UNIQUE NOT NULL,
    event_id TEXT,
    date TEXT,
    time TEXT,
    league TEXT,
    home TEXT,
    away TEXT,
    last_score TEXT,
    minute TEXT,
    active INTEGER DEFAULT 1,
    first_seen TEXT,
    last_seen TEXT
);

CREATE TABLE IF NOT EXISTS minute_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL,
    minute_key TEXT NOT NULL,
    ts TEXT,
    minute_display TEXT,
    sk TEXT,
    odds_json TEXT,
    updated_at TEXT,
    UNIQUE(match_id, minute_key),
    FOREIGN KEY(match_id) REFERENCES matches(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS odds_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL,
    captured_at TEXT NOT NULL,
    minute_key TEXT,
    score TEXT,
    odds_json TEXT,
    FOREIGN KEY(match_id) REFERENCES matches(id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS alarms_fired (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alarm_id TEXT,
    match_text TEXT,
    league TEXT,
    market TEXT,
    value TEXT,
    op TEXT,
    target TEXT,
    source TEXT,
    fired_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_matches_active ON matches(active);
CREATE INDEX IF NOT EXISTS idx_matches_league ON matches(league);
CREATE INDEX IF NOT EXISTS idx_matches_date ON matches(date);
CREATE INDEX IF NOT EXISTS idx_slots_match ON minute_slots(match_id);
CREATE INDEX IF NOT EXISTS idx_slots_minute ON minute_slots(minute_key);
CREATE INDEX IF NOT EXISTS idx_snapshots_match ON odds_snapshots(match_id);
CREATE INDEX IF NOT EXISTS idx_snapshots_captured ON odds_snapshots(captured_at);
CREATE INDEX IF NOT EXISTS idx_alarms_fired_at ON alarms_fired(fired_at);
"""


def connect(db_path):
    """Thread-local SQLite bağlantısı döndür."""
    conn = getattr(_LOCAL, "conn", None)
    if conn is not None and getattr(_LOCAL, "path", None) == db_path:
        return conn

    os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
    conn = sqlite3.connect(db_path, timeout=30, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA synchronous=NORMAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA)

    _LOCAL.conn = conn
    _LOCAL.path = db_path
    return conn


def close_all():
    """Testlerde temizlik için."""
    conn = getattr(_LOCAL, "conn", None)
    if conn is not None:
        try:
            conn.close()
        except Exception:
            pass
    _LOCAL.conn = None
    _LOCAL.path = None


def init_db(db_path):
    conn = connect(db_path)
    with _LOCK:
        conn.executescript(SCHEMA)
        # Eski test alarm kayıtlarını kalıcı geçmişten temizle.
        conn.execute(
            "DELETE FROM alarms_fired WHERE LOWER(TRIM(COALESCE(source, ''))) = 'test'"
        )
        # Önceki alarm unit testi, DB bağlantısı izole edilmediği için bu
        # sentetik kaydı yanlışlıkla source=rest olarak üretim DB'sine yazdı.
        conn.execute(
            "DELETE FROM alarms_fired "
            "WHERE match_text = 'A - B' "
            "AND LOWER(TRIM(COALESCE(source, ''))) = 'rest'"
        )
    return conn


def get_meta(conn, key, default=None):
    row = conn.execute(
        "SELECT value FROM meta WHERE key=?", (key,)
    ).fetchone()
    return row["value"] if row else default


def set_meta(conn, key, value):
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, str(value)),
    )


# =========================================================
# MATCH
# =========================================================

def upsert_match(conn, row, now_iso):
    """Matris satırını matches tablosuna yaz/güncelle, match_id döndür."""
    match_key = (
        f"{row.get('date','')}|{row.get('time','')}|"
        f"{row.get('home','')}|{row.get('away','')}"
    )

    existing = conn.execute(
        "SELECT id, first_seen FROM matches WHERE match_key=?",
        (match_key,),
    ).fetchone()

    if existing:
        conn.execute(
            """
            UPDATE matches SET
                event_id=?, date=?, time=?, league=?,
                home=?, away=?, last_score=?, minute=?,
                active=?, last_seen=?
            WHERE id=?
            """,
            (
                row.get("event_id", ""),
                row.get("date", ""),
                row.get("time", ""),
                row.get("league", ""),
                row.get("home", ""),
                row.get("away", ""),
                row.get("last_score", ""),
                row.get("minute") if row.get("minute") is not None else "",
                1 if row.get("active") else 0,
                now_iso,
                existing["id"],
            ),
        )
        return existing["id"]

    cur = conn.execute(
        """
        INSERT INTO matches(
            match_key, event_id, date, time, league,
            home, away, last_score, minute, active,
            first_seen, last_seen
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            match_key,
            row.get("event_id", ""),
            row.get("date", ""),
            row.get("time", ""),
            row.get("league", ""),
            row.get("home", ""),
            row.get("away", ""),
            row.get("last_score", ""),
            row.get("minute") if row.get("minute") is not None else "",
            1 if row.get("active") else 0,
            now_iso,
            now_iso,
        ),
    )
    return cur.lastrowid


def mark_inactive_except(conn, seen_keys, now_iso):
    """seen_keys dışındaki tüm aktif maçları pasif yap."""
    rows = conn.execute(
        "SELECT id, match_key FROM matches WHERE active=1"
    ).fetchall()

    for r in rows:
        if r["match_key"] not in seen_keys:
            conn.execute(
                "UPDATE matches SET active=0, last_seen=? WHERE id=?",
                (now_iso, r["id"]),
            )


# =========================================================
# MINUTE SLOT
# =========================================================

def upsert_minute_slot(conn, match_id, minute_key, slot, now_iso):
    sk = slot.get("SK", "")
    odds = {
        k: v for k, v in slot.items()
        if k not in ("SK", "MIN", "ts") and v not in (None, "")
    }
    odds_json = json.dumps(odds, ensure_ascii=False)

    conn.execute(
        """
        INSERT INTO minute_slots(
            match_id, minute_key, ts, minute_display,
            sk, odds_json, updated_at
        ) VALUES(?,?,?,?,?,?,?)
        ON CONFLICT(match_id, minute_key) DO UPDATE SET
            ts=excluded.ts,
            minute_display=excluded.minute_display,
            sk=excluded.sk,
            odds_json=excluded.odds_json,
            updated_at=excluded.updated_at
        """,
        (
            match_id,
            str(minute_key),
            slot.get("ts", ""),
            slot.get("MIN", ""),
            str(sk) if sk else "",
            odds_json,
            now_iso,
        ),
    )


def insert_snapshot(conn, match_id, captured_at, minute_key, score, odds):
    conn.execute(
        """
        INSERT INTO odds_snapshots(
            match_id, captured_at, minute_key, score, odds_json
        ) VALUES(?,?,?,?,?)
        """,
        (
            match_id,
            captured_at,
            str(minute_key) if minute_key is not None else "",
            str(score) if score else "",
            json.dumps(odds or {}, ensure_ascii=False),
        ),
    )


def insert_alarm_fired(conn, event):
    # Test kaynaklı olayların üretim alarm geçmişine yazılmasını engelle.
    if str(event.get("source") or "").strip().lower() == "test":
        return False
    conn.execute(
        """
        INSERT INTO alarms_fired(
            alarm_id, match_text, league, market,
            value, op, target, source, fired_at
        ) VALUES(?,?,?,?,?,?,?,?,?)
        """,
        (
            event.get("alarm_id", ""),
            event.get("match", ""),
            event.get("league", ""),
            event.get("market", ""),
            str(event.get("value", "")),
            event.get("op", ""),
            str(event.get("target", "")),
            event.get("source", ""),
            event.get("ts", ""),
        ),
    )


def get_match_history(conn, match_key, snapshot_limit=500):
    """Bir maçın SQLite dakika slotlarını ve zaman damgalı oran geçmişini döndür."""
    match = conn.execute(
        """
        SELECT id, match_key, event_id, date, time, league,
               home, away, last_score, minute, active,
               first_seen, last_seen
        FROM matches
        WHERE match_key=?
        LIMIT 1
        """,
        (str(match_key),),
    ).fetchone()
    if match is None:
        return None

    match_id = match["id"]
    slot_rows = conn.execute(
        """
        SELECT minute_key, ts, minute_display, sk, odds_json, updated_at
        FROM minute_slots
        WHERE match_id=?
        ORDER BY id ASC
        """,
        (match_id,),
    ).fetchall()

    minute_slots = []
    for row in slot_rows:
        try:
            odds = json.loads(row["odds_json"] or "{}")
            if not isinstance(odds, dict):
                odds = {}
        except (TypeError, ValueError):
            odds = {}
        minute_slots.append({
            "minute_key": row["minute_key"],
            "ts": row["ts"] or "",
            "minute_display": row["minute_display"] or "",
            "sk": row["sk"] or "",
            "odds": odds,
            "updated_at": row["updated_at"] or "",
        })

    try:
        snapshot_limit = max(1, min(2000, int(snapshot_limit)))
    except (TypeError, ValueError, OverflowError):
        snapshot_limit = 500

    snapshot_rows = conn.execute(
        """
        SELECT captured_at, minute_key, score, odds_json
        FROM odds_snapshots
        WHERE match_id=?
        ORDER BY captured_at DESC, id DESC
        LIMIT ?
        """,
        (match_id, snapshot_limit),
    ).fetchall()

    snapshots = []
    for row in reversed(snapshot_rows):
        try:
            odds = json.loads(row["odds_json"] or "{}")
            if not isinstance(odds, dict):
                odds = {}
        except (TypeError, ValueError):
            odds = {}
        snapshots.append({
            "captured_at": row["captured_at"],
            "minute_key": row["minute_key"] or "",
            "score": row["score"] or "",
            "odds": odds,
        })

    return {
        "match": dict(match),
        "minute_slots": minute_slots,
        "snapshots": snapshots,
    }


# =========================================================
# MIGRATION: JSON -> SQLite
# =========================================================

def migrate_from_json(conn, json_path):
    """
    Eğer meta.migrated yoksa ve json_path varsa, tüm satırları SQLite'a yaz.
    Dönüş: (migrated: bool, row_count: int)
    """
    if get_meta(conn, "migrated") == "1":
        return False, 0

    if not os.path.exists(json_path):
        set_meta(conn, "migrated", "1")
        return False, 0

    try:
        with open(json_path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except Exception:
        set_meta(conn, "migrated", "1")
        return False, 0

    rows = data.get("rows") or []
    now_iso = datetime.now().isoformat(timespec="seconds")
    count = 0

    conn.execute("BEGIN")
    try:
        for row in rows:
            if not isinstance(row, dict):
                continue
            match_id = upsert_match(conn, row, now_iso)
            dk_map = row.get("dk") or {}
            for minute_key, slot in dk_map.items():
                if not isinstance(slot, dict):
                    continue
                upsert_minute_slot(conn, match_id, minute_key, slot, now_iso)
            count += 1
        set_meta(conn, "migrated", "1")
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise

    return True, count


# =========================================================
# İSTATİSTİK SORGULARI
# =========================================================

def stats_summary(conn):
    """Genel özet: canlı/biten maç, lig dağılımı, gol ortalaması."""
    live = conn.execute(
        "SELECT COUNT(*) AS c FROM matches WHERE active=1"
    ).fetchone()["c"]

    total = conn.execute(
        "SELECT COUNT(*) AS c FROM matches"
    ).fetchone()["c"]

    # Lig bazında canlı maç sayısı
    leagues = conn.execute(
        """
        SELECT league, COUNT(*) AS cnt
        FROM matches WHERE active=1
        GROUP BY league
        ORDER BY cnt DESC
        LIMIT 20
        """
    ).fetchall()

    # Skor dağılımı (canlı maçlarda)
    score_rows = conn.execute(
        """
        SELECT last_score FROM matches
        WHERE active=1 AND last_score != ''
        """
    ).fetchall()

    total_goals = 0
    score_count = 0
    for r in score_rows:
        parts = str(r["last_score"]).replace(":", "-").split("-")
        if len(parts) == 2:
            try:
                total_goals += int(parts[0]) + int(parts[1])
                score_count += 1
            except ValueError:
                pass

    avg_goals = round(total_goals / score_count, 2) if score_count else 0.0

    return {
        "live_matches": live,
        "total_matches": total,
        "leagues": [dict(r) for r in leagues],
        "avg_goals": avg_goals,
        "scored_matches": score_count,
    }


def stats_odds_movement(conn, minutes=60, limit=20):
    """
    Son N dakikada en çok düşen/yükselen oranlar.
    odds_snapshots üzerinden market bazlı first/last karşılaştırma.
    """
    # Son N dakikada snapshot alınmış maçlar
    cutoff = datetime.now().timestamp() - minutes * 60
    cutoff_iso = datetime.fromtimestamp(cutoff).isoformat(timespec="seconds")

    rows = conn.execute(
        """
        SELECT s.match_id, s.captured_at, s.odds_json,
               m.home, m.away, m.league
        FROM odds_snapshots s
        JOIN matches m ON m.id = s.match_id
        WHERE s.captured_at >= ?
        ORDER BY s.captured_at ASC
        """,
        (cutoff_iso,),
    ).fetchall()

    # match_id + market -> [(captured_at, value)]
    series = {}
    meta = {}

    for r in rows:
        try:
            odds = json.loads(r["odds_json"] or "{}")
        except Exception:
            continue
        mid = r["match_id"]
        meta[mid] = {
            "home": r["home"],
            "away": r["away"],
            "league": r["league"],
        }
        for market, raw in odds.items():
            try:
                v = float(str(raw).replace(",", "."))
            except (ValueError, TypeError):
                continue
            key = (mid, market)
            series.setdefault(key, []).append((r["captured_at"], v))

    movers = []
    for (mid, market), points in series.items():
        if len(points) < 2:
            continue
        first_v = points[0][1]
        last_v = points[-1][1]
        if first_v <= 0:
            continue
        pct = (last_v - first_v) / first_v * 100.0
        movers.append({
            "match_id": mid,
            "market": market,
            "first": round(first_v, 2),
            "last": round(last_v, 2),
            "pct": round(pct, 2),
            **meta.get(mid, {}),
        })

    down = sorted(movers, key=lambda x: x["pct"])[:limit]
    up = sorted(movers, key=lambda x: x["pct"], reverse=True)[:limit]

    return {"down": down, "up": up, "window_minutes": minutes}


def stats_alarms_recent(conn, limit=50):
    rows = conn.execute(
        """
        SELECT * FROM alarms_fired
        WHERE LOWER(TRIM(COALESCE(source, ''))) <> 'test'
        ORDER BY id DESC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return [dict(r) for r in rows]


def stats_minute_histogram(conn):
    """Hangi dakikalarda kaç slot kaydedilmiş (canlı maçlar)."""
    rows = conn.execute(
        """
        SELECT ms.minute_key, COUNT(*) AS cnt
        FROM minute_slots ms
        JOIN matches m ON m.id = ms.match_id
        WHERE m.active = 1
        GROUP BY ms.minute_key
        ORDER BY cnt DESC
        LIMIT 30
        """
    ).fetchall()
    return [dict(r) for r in rows]
def cleanup_old_snapshots(conn, retention_days=7):
    """N günden eski odds_snapshots kayıtlarını sil."""
    from datetime import datetime, timedelta
    cutoff = (datetime.now() - timedelta(days=retention_days)).isoformat(timespec="seconds")
    cur = conn.execute("DELETE FROM odds_snapshots WHERE captured_at < ?", (cutoff,))
    return cur.rowcount


def vacuum_db(conn):
    try:
        conn.execute("VACUUM")
        return True
    except Exception:
        return False


def odds_movement_for_match(conn, match_id, market, window_minutes):
    """Son N dakikada marketin first/last değerini döndür."""
    from datetime import datetime, timedelta
    cutoff = (datetime.now() - timedelta(minutes=window_minutes)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT captured_at, odds_json FROM odds_snapshots "
        "WHERE match_id=? AND captured_at >= ? ORDER BY captured_at ASC",
        (match_id, cutoff),
    ).fetchall()
    vals = []
    for r in rows:
        try:
            o = json.loads(r["odds_json"] or "{}")
            raw = o.get(market)
            if raw not in (None, ""):
                vals.append(float(str(raw).replace(",", ".")))
        except Exception:
            continue
    if len(vals) < 2:
        return None
    return vals[0], vals[-1]


def cleanup_old_snapshots(conn, retention_days=7):
    """N günden eski odds_snapshots kayıtlarını sil."""
    from datetime import datetime, timedelta
    cutoff = (datetime.now() - timedelta(days=retention_days)).isoformat(timespec="seconds")
    cur = conn.execute("DELETE FROM odds_snapshots WHERE captured_at < ?", (cutoff,))
    return cur.rowcount


def vacuum_db(conn):
    try:
        conn.execute("VACUUM")
        return True
    except Exception:
        return False


def odds_movement_for_match(conn, match_id, market, window_minutes):
    """Son N dakikada marketin first/last değerini döndür."""
    from datetime import datetime, timedelta
    cutoff = (datetime.now() - timedelta(minutes=window_minutes)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT captured_at, odds_json FROM odds_snapshots "
        "WHERE match_id=? AND captured_at >= ? ORDER BY captured_at ASC",
        (match_id, cutoff),
    ).fetchall()
    vals = []
    for r in rows:
        try:
            o = json.loads(r["odds_json"] or "{}")
            raw = o.get(market)
            if raw not in (None, ""):
                vals.append(float(str(raw).replace(",", ".")))
        except Exception:
            continue
    if len(vals) < 2:
        return None
    return vals[0], vals[-1]