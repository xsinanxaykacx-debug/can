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

    event_id = str(row.get("event_id") or "").strip()
    sportradar_match_id = str(row.get("sportradar_match_id") or "").strip()
    existing = None

    # Önce sağlayıcının değişmeyen event_id kimliğiyle bul. match_key tarih,
    # saat veya takım yazımı değişince değişebilir; tek başına kimlik değildir.
    if event_id:
        existing = conn.execute(
            "SELECT id, first_seen, match_key, event_id, sportradar_match_id FROM matches "
            "WHERE event_id=? ORDER BY id LIMIT 1",
            (event_id,),
        ).fetchone()

    if existing is None and sportradar_match_id:
        existing = conn.execute(
            "SELECT id, first_seen, match_key, event_id, sportradar_match_id FROM matches "
            "WHERE sportradar_match_id=? ORDER BY id LIMIT 1",
            (sportradar_match_id,),
        ).fetchone()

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
# BENZER CANLI MAÇLAR
# =========================================================

def _parse_score_pair(value):
    text = str(value or "").strip().replace(":", "-")
    match = __import__("re").fullmatch(r"(\d+)\s*-\s*(\d+)", text)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _minute_number(value):
    text = str(value or "").strip()
    match = __import__("re").fullmatch(r"(\d+)(?:\+(\d+))?", text)
    if not match:
        return None
    return int(match.group(1)) + int(match.group(2) or 0)


def _numeric_odds(value):
    try:
        number = float(str(value).strip().replace(",", "."))
    except (TypeError, ValueError, OverflowError):
        return None
    return number if number > 0 and number < float("inf") else None


def _minute_odds_movement(conn, match_id, minute_key, markets, window_minutes=5):
    """Seçilen dakika ile önceki gerçek slotlar arasındaki oran hareketini hesapla."""
    end_minute = _minute_number(minute_key)
    if end_minute is None:
        return {"window_minutes": window_minutes, "from_minute": None,
                "to_minute": str(minute_key), "markets": {}}

    rows = conn.execute(
        """
        SELECT minute_key, odds_json
        FROM minute_slots
        WHERE match_id=? AND minute_num BETWEEN ? AND ?
        ORDER BY minute_num ASC
        """,
        (match_id, max(1, end_minute - window_minutes), end_minute),
    ).fetchall()
    slots = []
    for row in rows:
        number = _minute_number(row["minute_key"])
        if number is None or number > end_minute:
            continue
        try:
            odds = json.loads(row["odds_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if isinstance(odds, dict):
            slots.append((number, str(row["minute_key"]), odds))

    end_slots = [slot for slot in slots if slot[0] == end_minute]
    if not end_slots:
        return {"window_minutes": window_minutes, "from_minute": None,
                "to_minute": str(minute_key), "markets": {}}
    end_slot = end_slots[-1]
    start_candidates = [
        slot for slot in slots
        if 0 < end_minute - slot[0] <= window_minutes
    ]
    start_slot = min(start_candidates, key=lambda item: item[0]) if start_candidates else None

    result = {}
    for market in markets:
        end_value = _numeric_odds(end_slot[2].get(market))
        start_value = _numeric_odds(start_slot[2].get(market)) if start_slot else None
        if start_value is None or end_value is None:
            continue
        delta = end_value - start_value
        result[market] = {
            "from_odds": start_value,
            "to_odds": end_value,
            "delta": round(delta, 4),
            "pct_change": round(delta * 100 / start_value, 2),
            "direction": "up" if delta > 0 else ("down" if delta < 0 else "flat"),
            "from_minute": start_slot[1],
            "to_minute": end_slot[1],
            "elapsed_minutes": end_minute - start_slot[0],
        }

    return {
        "window_minutes": window_minutes,
        "from_minute": start_slot[1] if start_slot else None,
        "to_minute": end_slot[1],
        "markets": result,
    }


def get_match_minute_slot(conn, match_key, minute_key):
    """Bir maçın seçilen dakika slotunu ve oranlarını döndür."""
    row = conn.execute(
        """
        SELECT ms.minute_key, ms.ts, ms.minute_display, ms.sk, ms.odds_json
        FROM minute_slots ms
        JOIN matches m ON m.id = ms.match_id
        WHERE m.match_key=? AND ms.minute_key=?
        LIMIT 1
        """,
        (str(match_key), str(minute_key)),
    ).fetchone()
    if row is None:
        return None
    try:
        odds = json.loads(row["odds_json"] or "{}")
    except (TypeError, ValueError):
        odds = {}
    if not isinstance(odds, dict):
        odds = {}
    return {
        "minute_key": row["minute_key"],
        "minute_display": row["minute_display"] or "",
        "sk": row["sk"] or "",
        "odds": odds,
    }


def _historical_result_probabilities(candidates):
    """Filtrelenmiş tarihsel final skor frekansları ve Wilson %95 güven aralıkları."""
    import math

    count = len(candidates)
    if count == 0:
        reliability = {"level": "veri_yok", "label": "Veri yok",
                       "description": "Güvenilirlik değerlendirilemedi."}
    elif count < 10:
        reliability = {"level": "very_low", "label": "Çok sınırlı örneklem",
                       "description": "Sonuç yüzdeleri çok az tarihsel maça dayanıyor."}
    elif count < 30:
        reliability = {"level": "low", "label": "Sınırlı örneklem",
                       "description": "Sonuç yüzdeleri temkinli yorumlanmalı."}
    elif count < 100:
        reliability = {"level": "moderate", "label": "Orta büyüklükte örneklem",
                       "description": "Belirsizlik sürer; sonuçlar kesin tahmin değildir."}
    else:
        reliability = {"level": "larger", "label": "Daha geniş örneklem",
                       "description": "Örneklem daha geniştir; bu yine de gelecek sonucu garanti etmez."}

    def wilson_interval(successes, total):
        if total <= 0:
            return None, None
        z = 1.959963984540054
        p = successes / total
        z2 = z * z
        denominator = 1 + z2 / total
        center = (p + z2 / (2 * total)) / denominator
        margin = (z * math.sqrt((p * (1 - p) / total) +
                                (z2 / (4 * total * total)))) / denominator
        return round(max(0.0, (center - margin) * 100), 1), round(min(100.0, (center + margin) * 100), 1)

    groups = [
        ("MS", "Maç Sonucu", [
            ("1", "1", lambda h, a, total: h > a),
            ("X", "X", lambda h, a, total: h == a),
            ("2", "2", lambda h, a, total: h < a),
        ]),
        ("KG", "Karşılıklı Gol", [
            ("KGV", "VAR", lambda h, a, total: h > 0 and a > 0),
            ("KGY", "YOK", lambda h, a, total: h == 0 or a == 0),
        ]),
    ]
    for threshold in (0.5, 1.5, 2.5, 3.5):
        key = str(threshold).replace(".", ",")
        groups.append((
            key, f"{key} Gol",
            [
                (f"{key}A", "ALT", lambda h, a, total, t=threshold: total < t),
                (f"{key}Ü", "ÜST", lambda h, a, total, t=threshold: total > t),
            ],
        ))

    markets = []
    for key, label, options in groups:
        values = []
        for option_key, option_label, predicate in options:
            matched = 0
            for item in candidates:
                score = _parse_score_pair(item.get("final_score"))
                if score is None:
                    continue
                home_goals, away_goals = score
                if predicate(home_goals, away_goals, home_goals + away_goals):
                    matched += 1
            low, high = wilson_interval(matched, count)
            values.append({
                "key": option_key,
                "label": option_label,
                "count": matched,
                "pct": round(matched * 100 / count, 1) if count else None,
                "ci95_low": low,
                "ci95_high": high,
            })
        markets.append({"key": key, "label": label, "options": values})

    return {
        "sample_count": count,
        "sample_reliability": reliability,
        "confidence_level": 95,
        "interval_method": "Wilson",
        "markets": markets,
    }


def _next_goal_window_statistics(candidates):
    """Her pencere için gözlemlenebilir maçları kullanarak gol frekansı ve Wilson GA hesapla."""
    import math

    def reliability(sample_count):
        if sample_count == 0:
            return {"level": "veri_yok", "label": "Veri yok",
                    "description": "Bu zaman penceresi için yeterli gözlem yok."}
        if sample_count < 10:
            return {"level": "very_low", "label": "Çok sınırlı örneklem",
                    "description": "Sonuç çok az gözlemlenebilir tarihsel maça dayanıyor."}
        if sample_count < 30:
            return {"level": "low", "label": "Sınırlı örneklem",
                    "description": "Sonuç temkinli yorumlanmalı."}
        if sample_count < 100:
            return {"level": "moderate", "label": "Orta büyüklükte örneklem",
                    "description": "Belirsizlik sürer; sonuç kesin tahmin değildir."}
        return {"level": "larger", "label": "Daha geniş örneklem",
                "description": "Örneklem daha geniştir; gelecek sonucu garanti etmez."}

    def wilson_interval(successes, total):
        if total <= 0:
            return None, None
        z = 1.959963984540054
        p = successes / total
        z2 = z * z
        denominator = 1 + z2 / total
        center = (p + z2 / (2 * total)) / denominator
        margin = (z * math.sqrt((p * (1 - p) / total) +
                                (z2 / (4 * total * total)))) / denominator
        return (
            round(max(0.0, (center - margin) * 100), 1),
            round(min(100.0, (center + margin) * 100), 1),
        )

    result = {}
    for window in (5, 10, 15):
        observed = []
        for item in candidates:
            delta = item.get("next_goal_delta")
            observation = item.get("next_goal_observation")
            if observation == "no_goal":
                # Final skor, eşleşen dakika skoruyla aynı: maç boyunca yeni gol yok.
                observed.append(False)
                continue
            if delta is not None:
                try:
                    delta = int(delta)
                    observed_through = int(item.get("next_goal_observed_through") or 0)
                except (TypeError, ValueError, OverflowError):
                    continue
                if delta <= 0:
                    continue
                if delta <= window and observed_through >= delta:
                    observed.append(True)
                elif delta > window and observed_through >= window:
                    observed.append(False)
            # Eksik dakika kaydı nedeniyle pencerenin tamamı gözlemlenemiyorsa
            # aday bu pencerenin paydasına alınmaz.

        successes = sum(observed)
        sample_count = len(observed)
        low, high = wilson_interval(successes, sample_count)
        result[window] = {
            "goal_count": successes,
            "sample_count": sample_count,
            "pct": round(successes * 100 / sample_count, 1) if sample_count else None,
            "ci95_low": low,
            "ci95_high": high,
            "sample_reliability": reliability(sample_count),
        }
    return result


def _movement_similarity(target_movement, historical_movement, markets):
    """İki maçın seçili marketlerdeki 5 dakikalık oran hareketini puanla."""
    import math

    target_values = (target_movement or {}).get("markets") or {}
    historical_values = (historical_movement or {}).get("markets") or {}
    market_scores = []
    direction_matches = 0

    for market in markets:
        target_item = target_values.get(market)
        historical_item = historical_values.get(market)
        if not isinstance(target_item, dict) or not isinstance(historical_item, dict):
            continue
        try:
            target_pct = float(target_item["pct_change"])
            historical_pct = float(historical_item["pct_change"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not math.isfinite(target_pct) or not math.isfinite(historical_pct):
            continue

        same_direction = target_item.get("direction") == historical_item.get("direction")
        if same_direction:
            direction_matches += 1
            # Yüzde değişim farkı yüzde-puan cinsinden ölçülür.
            market_scores.append(max(0.0, 100.0 - abs(target_pct - historical_pct)))
        else:
            # Zıt yöndeki hareket, büyüklük yakın olsa bile benzer kabul edilmez.
            market_scores.append(0.0)

    return {
        "score": round(sum(market_scores) / len(market_scores), 1) if market_scores else None,
        "compared_markets": len(market_scores),
        "direction_matches": direction_matches,
    }


def find_similar_live_matches(conn, match_key, minute_key, target_odds,
                              tolerance=0.05, limit=100, market_keys=None,
                              min_minute=None, max_minute=None, target_score=None):
    """Kullanıcının belirlediği dakika aralığındaki benzer tamamlanmış maçları bul."""
    import math

    try:
        tolerance = float(tolerance)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Tolerans sayısal olmalı") from None
    if not math.isfinite(tolerance) or not 0 <= tolerance <= 0.50:
        raise ValueError("Tolerans 0 ile 0.50 arasında olmalı")

    minute_key = str(minute_key or "").strip()
    target_minute = _minute_number(minute_key)
    target_score_pair = _parse_score_pair(target_score)
    if target_score_pair is None:
        raise ValueError("Canlı maçın geçerli anlık skoru gerekli")
    if target_minute is None:
        raise ValueError("Geçerli karşılaştırma dakikası gerekli")
    try:
        min_minute = target_minute if min_minute is None else int(min_minute)
        max_minute = target_minute if max_minute is None else int(max_minute)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("Min DK ve Max DK tam sayı olmalı") from None
    if not (1 <= min_minute <= 130 and 1 <= max_minute <= 130):
        raise ValueError("Dakika aralığı 1 ile 130 arasında olmalı")
    if min_minute > max_minute:
        raise ValueError("Min DK, Max DK değerinden büyük olamaz")

    allowed_markets = {
        "MS1", "MSX", "MS2", "KGV", "KGY",
        "0,5A", "0,5Ü", "1,5A", "1,5Ü",
        "2,5A", "2,5Ü", "3,5A", "3,5Ü",
    }
    if market_keys is None:
        selected_markets = list(allowed_markets)
    else:
        selected_markets = list(dict.fromkeys(
            str(market).strip() for market in market_keys
            if str(market).strip() in allowed_markets
        ))
    target = {
        market: number
        for market in selected_markets
        if (number := _numeric_odds((target_odds or {}).get(market))) is not None
    }
    if not target:
        return {
            "minute": minute_key, "min_minute": min_minute, "max_minute": max_minute,
            "tolerance": tolerance, "target_markets": 0,
            "selected_markets": selected_markets, "matches": [],
            "summary": {"count": 0, "exact_count": 0, "similar_count": 0,
                        "historical_probabilities": _historical_result_probabilities([])},
            "message": "Seçilen marketlerde bu dakika için geçerli oran kaydı bulunamadı.",
        }

    target_match = conn.execute(
        "SELECT id FROM matches WHERE match_key=? LIMIT 1", (str(match_key),)
    ).fetchone()
    target_movement = (
        _minute_odds_movement(conn, target_match["id"], minute_key, list(target.keys()))
        if target_match else {"window_minutes": 5, "from_minute": None,
                              "to_minute": minute_key, "markets": {}}
    )

    rows = conn.execute(
        """
        SELECT m.id, m.match_key, m.date, m.time, m.league, m.home, m.away,
               m.last_score, ms.minute_key, ms.minute_num, ms.sk, ms.odds_json
        FROM matches m
        JOIN minute_slots ms ON ms.match_id = m.id
        WHERE (
              m.active = 0
              OR LOWER(TRIM(COALESCE(m.status, ''))) = 'ended'
          )
          AND m.match_key <> ?
          AND TRIM(COALESCE(m.last_score, '')) <> ''
          AND ms.minute_num BETWEEN ? AND ?
        ORDER BY ms.minute_num ASC, m.id ASC
        """,
        (str(match_key), min_minute, max_minute),
    )

    # Aynı tarihsel maç aralıkta birden fazla dakika kaydıyla eşleşebilir.
    # Her maç için en yakın dakika, ardından en küçük oran farkı seçilir.
    best_by_match = {}
    for row in rows:
        historical_minute = row["minute_num"]
        if historical_minute is None or not min_minute <= historical_minute <= max_minute:
            continue
        minute_score = _parse_score_pair(row["sk"])
        final_score = _parse_score_pair(row["last_score"])
        if minute_score is None or final_score is None:
            continue
        # Canlı maçın skoru, geçmiş adayın eşleşen dakikasındaki skorla
        # birebir aynı olmalı. Bu koşul tam dakika ve aralık aramasında ortaktır.
        if minute_score != target_score_pair:
            continue
        try:
            historical = json.loads(row["odds_json"] or "{}")
        except (TypeError, ValueError):
            continue
        if not isinstance(historical, dict):
            continue

        diffs = []
        for market, target_value in target.items():
            historical_value = _numeric_odds(historical.get(market))
            if historical_value is not None:
                diffs.append((market, abs(historical_value - target_value),
                              historical_value, target_value))

        coverage = len(diffs) / len(target)
        minimum_coverage = max(1, math.ceil(len(target) * 0.60))
        if len(diffs) < minimum_coverage:
            continue
        max_diff = max(item[1] for item in diffs)
        avg_diff = sum(item[1] for item in diffs) / len(diffs)
        exact = len(diffs) == len(target) and max_diff <= 0.005
        if not exact and max_diff > tolerance:
            continue

        minute_total = sum(minute_score)
        final_total = sum(final_score)
        goal_after = final_total > minute_total
        next_goal_minute = None
        later_rows = conn.execute(
            """
            SELECT minute_num, minute_key, sk
            FROM minute_slots
            WHERE match_id=? AND minute_num > ?
            ORDER BY minute_num ASC
            """,
            (row["id"], historical_minute),
        ).fetchall()
        later_scores = []
        later_observed_offsets = set()
        for later in later_rows:
            number = later["minute_num"]
            score = _parse_score_pair(later["sk"])
            if number is not None and number > historical_minute and score is not None:
                later_scores.append((number, str(later["minute_key"]), sum(score)))
                later_observed_offsets.add(number - historical_minute)
        observed_through = 0
        for offset in sorted(later_observed_offsets):
            if offset == observed_through + 1:
                observed_through = offset
            elif offset > observed_through + 1:
                break
        for number, display, total_goals in sorted(later_scores):
            if total_goals > minute_total:
                next_goal_minute = display
                break

        next_goal_delta = None
        if next_goal_minute is not None:
            next_number = _minute_number(next_goal_minute)
            next_goal_delta = next_number - historical_minute
        next_goal_observation = (
            "goal_recorded" if next_goal_delta is not None else
            "no_goal" if final_total == minute_total else "unknown"
        )

        home_goals, away_goals = final_score
        outcome = "1" if home_goals > away_goals else ("X" if home_goals == away_goals else "2")
        movement_cache_key = row["id"]
        historical_movement = _minute_odds_movement(
            conn, movement_cache_key, row["minute_key"], list(target.keys())
        )
        movement_similarity = _movement_similarity(
            target_movement, historical_movement, list(target.keys())
        )
        odds_similarity_score = (
            100.0 if exact else
            max(0.0, 100.0 * (1.0 - avg_diff / max(tolerance, 0.005)))
        )
        movement_similarity_score = movement_similarity["score"]
        similarity_score = (
            odds_similarity_score if movement_similarity_score is None else
            odds_similarity_score * 0.70 + movement_similarity_score * 0.30
        )
        candidate = {
            "match_id": row["id"],
            "odds_movement": historical_movement,
            "odds_similarity_score": round(odds_similarity_score, 1),
            "movement_similarity_score": movement_similarity_score,
            "movement_compared_markets": movement_similarity["compared_markets"],
            "movement_direction_matches": movement_similarity["direction_matches"],
            "similarity_score": round(similarity_score, 1),
            "date": row["date"] or "", "time": row["time"] or "",
            "league": row["league"] or "", "home": row["home"] or "",
            "away": row["away"] or "", "minute_score": row["sk"] or "",
            "matched_minute": str(row["minute_key"]),
            "minute_diff": abs(historical_minute - target_minute),
            "final_score": row["last_score"] or "", "outcome": outcome,
            "exact": exact, "matched_markets": len(diffs),
            "target_markets": len(target), "coverage_pct": round(coverage * 100, 1),
            "avg_diff": round(avg_diff, 4), "max_diff": round(max_diff, 4),
            "goal_after_minute": goal_after,
            "next_goal_minute": next_goal_minute,
            "next_goal_delta": next_goal_delta,
            "next_goal_observation": next_goal_observation,
            "next_goal_observed_through": observed_through,
        }
        current = best_by_match.get(row["id"])
        rank = (
            candidate["minute_diff"], -candidate["similarity_score"],
            candidate["avg_diff"], candidate["max_diff"],
        )
        if current is None or rank < current["_rank"]:
            candidate["_rank"] = rank
            best_by_match[row["id"]] = candidate

    candidates = list(best_by_match.values())
    for item in candidates:
        item.pop("match_id", None)
        item.pop("_rank", None)
    candidates.sort(key=lambda item: (
        item["minute_diff"], -item["similarity_score"],
        not item["exact"], -item["coverage_pct"],
        item["avg_diff"], item["date"], item["time"]
    ))
    # limit=0, otomatik analizde bütün eşleşmeleri döndürür.
    try:
        result_limit = int(limit)
    except (TypeError, ValueError, OverflowError):
        result_limit = 100
    if result_limit > 0:
        candidates = candidates[:max(1, min(500, result_limit))]

    outcomes = {"1": 0, "X": 0, "2": 0}
    goal_after_count = 0
    next_goal_window_stats = _next_goal_window_statistics(candidates)
    next_goal_windows = {
        window: stats["goal_count"]
        for window, stats in next_goal_window_stats.items()
    }
    next_goal_known = sum(
        1 for item in candidates
        if item.get("next_goal_observation") in ("goal_recorded", "no_goal")
    )
    goal_after_count = sum(
        1 for item in candidates
        if item.get("next_goal_observation") == "goal_recorded"
    )
    for item in candidates:
        outcomes[item["outcome"]] += 1

    count = len(candidates)
    return {
        "minute": minute_key,
        "min_minute": min_minute, "max_minute": max_minute,
        "tolerance": tolerance,
        "target_markets": len(target),
        "selected_markets": list(target.keys()),
        "target_movement": target_movement,
        "matches": candidates,
        "summary": {
            "count": count,
            "exact_count": sum(1 for item in candidates if item["exact"]),
            "similar_count": sum(1 for item in candidates if not item["exact"]),
            "goal_after_count": goal_after_count,
            "goal_after_sample_count": next_goal_known,
            "goal_after_pct": round(goal_after_count * 100 / next_goal_known, 1) if next_goal_known else None,
            "outcomes": outcomes,
            "next_goal_known": next_goal_known,
            "next_goal_windows": next_goal_windows,
            "next_goal_window_stats": next_goal_window_stats,
            "historical_probabilities": _historical_result_probabilities(candidates),
        },
        "message": "" if candidates else "Girilen dakika aralığı ve oran koşullarında tamamlanmış eşleşme bulunamadı.",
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