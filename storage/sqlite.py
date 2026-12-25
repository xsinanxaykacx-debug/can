"""
EXOR DK SQLite arşiv katmanı.
- WAL modu (eşzamanlı okuma/yazma)
- Thread-safe bağlantı (thread-local)
- Migration: meta tablosunda 'migrated' bayrağı
"""
import json
import os
import re
import sqlite3
import threading
from datetime import datetime

import sportradar

def _minute_number(value):
    text = str(value or "").strip()
    match = __import__("re").fullmatch(r"(\d+)(?:\+(\d+))?", text)
    if not match:
        return None
    return int(match.group(1)) + int(match.group(2) or 0)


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
    sportradar_match_id TEXT,
    sportradar_metadata_json TEXT NOT NULL DEFAULT '{}',
    date TEXT,
    time TEXT,
    league TEXT,
    home TEXT,
    away TEXT,
    last_score TEXT,
    minute TEXT,
    status TEXT DEFAULT '',
    active INTEGER DEFAULT 1,
    first_seen TEXT,
    last_seen TEXT
);

CREATE TABLE IF NOT EXISTS minute_slots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    match_id INTEGER NOT NULL,
    minute_key TEXT NOT NULL,
    minute_num INTEGER,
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
CREATE INDEX IF NOT EXISTS idx_snapshots_match_captured_id
    ON odds_snapshots(match_id, captured_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_alarms_fired_at ON alarms_fired(fired_at);

-- Legacy duplicate provider IDs may already exist. These triggers prevent
-- introducing new duplicates without deleting or rewriting legacy records.
CREATE TRIGGER IF NOT EXISTS trg_matches_event_id_unique_insert
BEFORE INSERT ON matches
WHEN NEW.event_id IS NOT NULL AND TRIM(NEW.event_id) <> ''
 AND EXISTS (SELECT 1 FROM matches WHERE event_id = NEW.event_id)
BEGIN
    SELECT RAISE(ABORT, 'duplicate matches.event_id');
END;

CREATE TRIGGER IF NOT EXISTS trg_matches_event_id_unique_update
BEFORE UPDATE OF event_id ON matches
WHEN NEW.event_id IS NOT NULL AND TRIM(NEW.event_id) <> ''
 AND EXISTS (
     SELECT 1 FROM matches
     WHERE event_id = NEW.event_id AND id <> OLD.id
 )
BEGIN
    SELECT RAISE(ABORT, 'duplicate matches.event_id');
END;

CREATE TRIGGER IF NOT EXISTS trg_matches_sportradar_id_unique_insert
BEFORE INSERT ON matches
WHEN NEW.sportradar_match_id IS NOT NULL
 AND TRIM(NEW.sportradar_match_id) <> ''
 AND EXISTS (
     SELECT 1 FROM matches
     WHERE sportradar_match_id = NEW.sportradar_match_id
 )
BEGIN
    SELECT RAISE(ABORT, 'duplicate matches.sportradar_match_id');
END;

CREATE TRIGGER IF NOT EXISTS trg_matches_sportradar_id_unique_update
BEFORE UPDATE OF sportradar_match_id ON matches
WHEN NEW.sportradar_match_id IS NOT NULL
 AND TRIM(NEW.sportradar_match_id) <> ''
 AND EXISTS (
     SELECT 1 FROM matches
     WHERE sportradar_match_id = NEW.sportradar_match_id
       AND id <> OLD.id
 )
BEGIN
    SELECT RAISE(ABORT, 'duplicate matches.sportradar_match_id');
END;

-- Historical match and minute rows are append/update-only. Snapshot retention
-- is the sole supported deletion path and never touches these tables.
CREATE TRIGGER IF NOT EXISTS trg_matches_prevent_delete
BEFORE DELETE ON matches
BEGIN
    SELECT RAISE(ABORT, 'matches history is permanent');
END;

CREATE TRIGGER IF NOT EXISTS trg_minute_slots_prevent_delete
BEFORE DELETE ON minute_slots
BEGIN
    SELECT RAISE(ABORT, 'minute_slots history is permanent');
END;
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
    conn.execute("PRAGMA recursive_triggers=ON")
    conn.executescript(SCHEMA)
    # Mevcut KAYITLAR/exor.db dosyalarını silmeden geriye uyumlu şema genişletmesi.
    columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(matches)").fetchall()
    }
    if "status" not in columns:
        conn.execute("ALTER TABLE matches ADD COLUMN status TEXT DEFAULT ''")
    if "sportradar_match_id" not in columns:
        conn.execute("ALTER TABLE matches ADD COLUMN sportradar_match_id TEXT")
    if "sportradar_metadata_json" not in columns:
        conn.execute(
            "ALTER TABLE matches ADD COLUMN sportradar_metadata_json TEXT NOT NULL DEFAULT '{}'"
        )

    # Eski çift-kaynak mimarisindeki güvenilir linkleri bir defa canonical
    # matches satırına taşı. Eski tabloları/satırları silme; yeni akış bunları
    # artık üretmez veya kullanmaz.
    legacy_tables = {
        row["name"] for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
    }
    if "sportradar_match_links" in legacy_tables:
        conn.execute("""
            UPDATE matches
            SET sportradar_match_id = (
                SELECT l.sportradar_match_id
                FROM sportradar_match_links AS l
                WHERE l.iddaa_event_id = matches.event_id
                LIMIT 1
            )
            WHERE (sportradar_match_id IS NULL OR TRIM(sportradar_match_id) = '')
              AND EXISTS (
                SELECT 1 FROM sportradar_match_links AS l
                WHERE l.iddaa_event_id = matches.event_id
              )
        """)

    # Sayısal dakika alanı eski arşivi silmeden eklenir. Bir defalık migration
    # meta bayrağıyla korunur; her açılışta milyonlarca slot yeniden taranmaz.
    slot_columns = {
        row["name"] for row in conn.execute("PRAGMA table_info(minute_slots)").fetchall()
    }
    if "minute_num" not in slot_columns:
        conn.execute("ALTER TABLE minute_slots ADD COLUMN minute_num INTEGER")

    migrated = conn.execute(
        "SELECT value FROM meta WHERE key='minute_num_migrated'"
    ).fetchone()
    if not migrated or migrated["value"] != "1":
        cursor = conn.execute(
            "SELECT id, minute_key FROM minute_slots WHERE minute_num IS NULL"
        )
        while True:
            batch = cursor.fetchmany(5000)
            if not batch:
                break
            updates = []
            for item in batch:
                match = re.fullmatch(r"(\d+)(?:\+(\d+))?", str(item["minute_key"] or "").strip())
                number = int(match.group(1)) + int(match.group(2) or 0) if match else None
                if number is not None:
                    updates.append((number, item["id"]))
            if updates:
                conn.executemany(
                    "UPDATE minute_slots SET minute_num=? WHERE id=?", updates
                )
        conn.execute(
            "INSERT INTO meta(key, value) VALUES('minute_num_migrated', '1') "
            "ON CONFLICT(key) DO UPDATE SET value='1'"
        )

    # Hem dakika aralığı taramasını hem maç bazlı kısa geçmiş okumalarını hızlandır.
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_slots_minute_match "
        "ON minute_slots(minute_num, match_id)"
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_slots_match_minute "
        "ON minute_slots(match_id, minute_num)"
    )

    # event_id İddaa tarafındaki kalıcı maç kimliğidir. Aynı maçın
    # başlama saati/isim yazımı değişse bile yeni matches satırı açılmasını önle.
    duplicate_event_ids = conn.execute(
        """
        SELECT event_id, COUNT(*) AS n
        FROM matches
        WHERE event_id IS NOT NULL AND TRIM(event_id) <> ''
        GROUP BY event_id HAVING COUNT(*) > 1
        LIMIT 5
        """
    ).fetchall()
    if duplicate_event_ids:
        print(
            "[DB UYARI] Eski veride mükerrer event_id var; otomatik silinmedi: "
            + ", ".join(f"{row['event_id']} ({row['n']})" for row in duplicate_event_ids)
        )
    else:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_matches_event_id_unique "
            "ON matches(event_id) "
            "WHERE event_id IS NOT NULL AND TRIM(event_id) <> ''"
        )

    duplicate_sr_ids = conn.execute(
        """
        SELECT sportradar_match_id, COUNT(*) AS n
        FROM matches
        WHERE sportradar_match_id IS NOT NULL AND TRIM(sportradar_match_id) <> ''
        GROUP BY sportradar_match_id HAVING COUNT(*) > 1
        LIMIT 5
        """
    ).fetchall()
    if not duplicate_sr_ids:
        conn.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS idx_matches_sportradar_id_unique "
            "ON matches(sportradar_match_id) "
            "WHERE sportradar_match_id IS NOT NULL AND TRIM(sportradar_match_id) <> ''"
        )
    else:
        print("[DB UYARI] Eski veride mükerrer Sportradar ID var; otomatik silinmedi.")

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
        sportradar.init_schema(conn)
        # Alarm geçmişi uygulama başlangıcında temizlenmez.
        # Test kaynaklı olayların üretim geçmişine yazılması insert_alarm_fired()
        # içinde engellenir; mevcut geçmiş kayıtları burada silinmez.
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

    event_id = str(row.get("event_id") or "").strip()
    sportradar_match_id = str(row.get("sportradar_match_id") or "").strip()
    existing = None

    # Kimlikler ayrı satırlara işaret ediyorsa sessizce birleştirme yapma.
    if event_id:
        event_rows = conn.execute(
            "SELECT id, first_seen, match_key, event_id, sportradar_match_id FROM matches "
            "WHERE event_id=? ORDER BY id",
            (event_id,),
        ).fetchall()
    else:
        event_rows = []

    if sportradar_match_id:
        provider_rows = conn.execute(
            "SELECT id, first_seen, match_key, event_id, sportradar_match_id FROM matches "
            "WHERE sportradar_match_id=? ORDER BY id",
            (sportradar_match_id,),
        ).fetchall()
    else:
        provider_rows = []

    if len(event_rows) > 1 or len(provider_rows) > 1:
        print(
            "[MATCH DB ÇAKIŞMA] Tekil olmayan sağlayıcı kimliği; "
            f"event_id={event_id or '-'} sportradar_match_id={sportradar_match_id or '-'}"
        )
        raise ValueError("Sağlayıcı maç kimliği birden fazla kayıtla eşleşiyor")

    if event_rows and provider_rows and event_rows[0]["id"] != provider_rows[0]["id"]:
        print(
            "[MATCH DB ÇAKIŞMA] İddaa ve Sportradar kimlikleri farklı DB satırlarında; "
            f"event_id={event_id} sportradar_match_id={sportradar_match_id}"
        )
        raise ValueError("İddaa ve Sportradar maç kimlikleri çakışıyor")

    if event_rows:
        existing = event_rows[0]
    elif provider_rows:
        existing = provider_rows[0]

    if existing is None:
        existing = conn.execute(
            "SELECT id, first_seen, match_key, event_id, sportradar_match_id FROM matches WHERE match_key=?",
            (match_key,),
        ).fetchone()

    if existing:
        # Yeni match_key başka bir satır tarafından kullanılıyorsa UNIQUE
        # kısıtını aşmaya çalışma; mevcut event_id satırını koru.
        key_owner = conn.execute(
            "SELECT id FROM matches WHERE match_key=? AND id<>? LIMIT 1",
            (match_key, existing["id"]),
        ).fetchone()
        saved_match_key = existing["match_key"] if key_owner else match_key
        conn.execute(
            """
            UPDATE matches SET
                match_key=?, event_id=?, sportradar_match_id=?, date=?, time=?, league=?,
                home=?, away=?, last_score=?, minute=?, status=?,
                active=?, last_seen=?
            WHERE id=?
            """,
            (
                saved_match_key,
                event_id or row.get("event_id") or existing["event_id"] or "",
                sportradar_match_id or row.get("sportradar_match_id") or existing["sportradar_match_id"] or "",
                row.get("date", ""),
                row.get("time", ""),
                row.get("league", ""),
                row.get("home", ""),
                row.get("away", ""),
                row.get("last_score", ""),
                row.get("minute") if row.get("minute") is not None else "",
                str(row.get("status") or ""),
                1 if row.get("active") else 0,
                now_iso,
                existing["id"],
            ),
        )
        return existing["id"]

    cur = conn.execute(
        """
        INSERT INTO matches(
            match_key, event_id, sportradar_match_id, date, time, league,
            home, away, last_score, minute, status, active,
            first_seen, last_seen
        ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
        """,
        (
            match_key,
            row.get("event_id", ""),
            row.get("sportradar_match_id", ""),
            row.get("date", ""),
            row.get("time", ""),
            row.get("league", ""),
            row.get("home", ""),
            row.get("away", ""),
            row.get("last_score", ""),
            row.get("minute") if row.get("minute") is not None else "",
            str(row.get("status") or ""),
            1 if row.get("active") else 0,
            now_iso,
            now_iso,
        ),
    )
    return cur.lastrowid


def mark_finished_event_ids(conn, event_ids):
    """Yalnızca terminal WebSocket işareti bulunan maçları tamamlandı olarak işaretle."""
    updated = 0
    for event_id in set(str(value) for value in (event_ids or []) if value):
        cur = conn.execute(
            "UPDATE matches SET status='ended', active=0 WHERE event_id=?",
            (event_id,),
        )
        updated += max(0, cur.rowcount)
    return updated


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
            match_id, minute_key, minute_num, ts, minute_display,
            sk, odds_json, updated_at
        ) VALUES(?,?,?,?,?,?,?,?)
        ON CONFLICT(match_id, minute_key) DO UPDATE SET
            minute_num=excluded.minute_num,
            ts=excluded.ts,
            minute_display=excluded.minute_display,
            sk=excluded.sk,
            odds_json=excluded.odds_json,
            updated_at=excluded.updated_at
        """,
        (
            match_id,
            str(minute_key),
            _minute_number(minute_key),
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
        SELECT id, match_key, event_id, sportradar_match_id,
               sportradar_metadata_json, date, time, league,
               home, away, last_score, minute, status, active,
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

    match_data = dict(match)
    try:
        provider_metadata = json.loads(match_data.get("sportradar_metadata_json") or "{}")
        if not isinstance(provider_metadata, dict):
            provider_metadata = {}
    except (TypeError, ValueError):
        provider_metadata = {}

    sportradar_data = {
        "match_id": match_data.get("sportradar_match_id") or "",
        "metadata": provider_metadata,
        "stats_snapshots": [],
        "events": [],
    }
    provider_match_id = str(match_data.get("sportradar_match_id") or "").strip()
    if provider_match_id:
        tables = {
            row["name"] for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "sportradar_stats_snapshots" in tables:
            stats_rows = conn.execute(
                """
                SELECT captured_at, match_minute, period, payload_json
                FROM sportradar_stats_snapshots
                WHERE match_id=? ORDER BY id ASC
                """,
                (provider_match_id,),
            ).fetchall()
            for item in stats_rows:
                try:
                    payload = json.loads(item["payload_json"] or "{}")
                except (TypeError, ValueError):
                    payload = {}
                sportradar_data["stats_snapshots"].append({
                    "captured_at": item["captured_at"],
                    "minute": item["match_minute"],
                    "period": item["period"],
                    "data": payload,
                })
        if "sportradar_events" in tables:
            event_rows = conn.execute(
                """
                SELECT event_id, event_type, event_name, event_time,
                       event_seconds, team, disabled, injury_time,
                       updated_uts, payload_json, first_seen_at, last_seen_at
                FROM sportradar_events
                WHERE match_id=?
                ORDER BY COALESCE(event_seconds, 2147483647),
                         COALESCE(event_time, 2147483647), event_id
                """,
                (provider_match_id,),
            ).fetchall()
            for item in event_rows:
                try:
                    payload = json.loads(item["payload_json"] or "{}")
                except (TypeError, ValueError):
                    payload = {}
                sportradar_data["events"].append({
                    "event_id": item["event_id"],
                    "type": item["event_type"],
                    "name": item["event_name"],
                    "time": item["event_time"],
                    "seconds": item["event_seconds"],
                    "team": item["team"],
                    "disabled": bool(item["disabled"]),
                    "injury_time": item["injury_time"],
                    "updated_uts": item["updated_uts"],
                    "payload": payload,
                    "first_seen_at": item["first_seen_at"],
                    "last_seen_at": item["last_seen_at"],
                })

    return {
        "match": match_data,
        "minute_slots": minute_slots,
        "snapshots": snapshots,
        "sportradar": sportradar_data,
    }




# =========================================================
def cleanup_old_snapshots(conn, retention_days=7, now=None):
    """Yalnızca retention süresini aşan odds_snapshots kayıtlarını sil.

    matches ve minute_slots tablolarına bu fonksiyondan hiçbir zaman DELETE
    uygulanmaz. now parametresi deterministik testler için kullanılabilir.
    """
    from datetime import datetime, timedelta

    if isinstance(retention_days, bool):
        raise ValueError("retention_days pozitif bir tam sayı olmalı")
    try:
        retention_days = int(retention_days)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("retention_days pozitif bir tam sayı olmalı") from exc
    if retention_days < 1:
        raise ValueError("retention_days en az 1 olmalı")

    reference_time = now if now is not None else datetime.now()
    if not isinstance(reference_time, datetime):
        raise TypeError("now datetime olmalı")
    cutoff = (reference_time - timedelta(days=retention_days)).isoformat(timespec="seconds")
    cur = conn.execute(
        "DELETE FROM odds_snapshots WHERE captured_at < ?",
        (cutoff,),
    )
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


# Domain operations are implemented in dedicated modules.
from analytics import stats_summary, stats_odds_movement, stats_alarms_recent, stats_minute_histogram
from matcher.odds import (
    get_match_minute_slot,
    find_similar_live_matches,
    run_auto_matching,
    compare_adjacent_minute_odds,
    TOLERANCE_WINDOWS,
    wilson_interval,
    _parse_score_pair,
    _numeric_odds,
    _minute_odds_movement,
    _historical_result_probabilities,
    _next_goal_window_statistics,
    _movement_similarity,
)
