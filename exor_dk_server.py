import argparse
from collections import deque
import json
import math
import os
import random
import re
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse
from ingestion.transport import request_json

from ingestion import pipeline as ingestion_pipeline
from ui.pages import HTML_PAGE, STATS_PAGE

try:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
    HAS_XLSX = True
except ImportError:
    HAS_XLSX = False

try:
    from playwright.sync_api import sync_playwright
    HAS_PLAYWRIGHT = True
except ImportError:
    HAS_PLAYWRIGHT = False

try:
    from event_bus import BUS
except ImportError:
    class _DummyBus:
        def publish(self, *a, **kw):
            pass
        def subscribe(self):
            import queue
            return queue.Queue()
        def unsubscribe(self, q):
            pass
    BUS = _DummyBus()

try:
    import db as dbmod
    HAS_DB = True
except ImportError:
    HAS_DB = False
    dbmod = None

try:
    import sportradar as sportradar_mod
    HAS_SPORTRADAR = True
except ImportError:
    HAS_SPORTRADAR = False
    sportradar_mod = None


# =========================================================
# CONFIG
# =========================================================

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.json")

DEFAULT_CONFIG = {
    "host": "127.0.0.1",
    "port": 8766,
    "poll_interval": 50,
    "ws_headless": True,
    "markets": [
        "MS1", "MSX", "MS2",
        "KGV", "KGY",
        "0,5A", "0,5Ü",
        "1,5A", "1,5Ü",
        "2,5A", "2,5Ü",
        "3,5A", "3,5Ü",
    ],
    "ws_log_max_mb": 50,
    "ws_log_keep_backups": 3,
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            if isinstance(user_cfg, dict):
                cfg.update(user_cfg)
        except Exception as exc:
            print(f"[CONFIG HATA] {exc} — varsayılanlar kullanılıyor.")
    return cfg


CONFIG = load_config()

HOST = str(CONFIG.get("host") or "127.0.0.1")
PORT = int(CONFIG.get("port") or 8766)
DEFAULT_POLL_INTERVAL = int(CONFIG.get("poll_interval") or 15)
WS_MINUTE_MAX_AGE_SECONDS = 120
WS_CLOCK_SKEW_SECONDS = 30
WS_HEADLESS = bool(CONFIG.get("ws_headless", True))
WS_LOG_MAX_MB = float(CONFIG.get("ws_log_max_mb") or 50)
WS_LOG_KEEP_BACKUPS = int(CONFIG.get("ws_log_keep_backups") or 3)

MARKETS = list(CONFIG.get("markets") or DEFAULT_CONFIG["markets"])

OUT_DIR = os.path.join(BASE_DIR, "KAYITLAR")
os.makedirs(OUT_DIR, exist_ok=True)

JSON_PATH = os.path.join(OUT_DIR, "exor-dk-matris.json")
ARCHIVE_JSON_PATH = os.path.join(OUT_DIR, "exor-dk-saatlik-arsiv.json")
XLSX_PATH = os.path.join(OUT_DIR, "exor-dk-matris.xlsx")
DEBUG_PATH = os.path.join(OUT_DIR, "debug_markets.json")
WS_LOG_PATH = os.path.join(OUT_DIR, "canli_ws_log.jsonl")
WS_STATE_PATH = os.path.join(OUT_DIR, "canli_dakikalar.json")
ALARMS_PATH = os.path.join(OUT_DIR, "alarms.json")
DB_PATH = os.path.join(OUT_DIR, "exor.db")

DK_COLS = ["SK", "MIN"] + MARKETS

FIXED_MINUTE_KEYS = (
    [str(value) for value in range(1, 91)]
    + [f"90+{value}" for value in range(1, 11)]
    + [str(value) for value in range(91, 121)]
    + ["120+1", "120+2", "PEN."]
)

IDDAA_HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Language": "tr-TR,tr;q=0.9,en-US;q=0.8",
    "Accept-Encoding": "gzip",
    "Origin": "https://www.iddaa.com",
    "Referer": "https://www.iddaa.com/",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
}

LOCK = threading.RLock()
MATRIX = {}
# match_info bazen ilk event feed turundan önce gelir; canonical satır açılınca
# aynı payload bu satıra bağlanır. Ayrı maç tablosu oluşturulmaz.
SPORTRADAR_PENDING_INFO = {}
WS_MINUTES = {}
FINISHED_EVENT_IDS = set()
WS_STATUS = {
    "state": "stopped",
    "last_frame_at": None,
    "last_score_at": None,
    "last_error": "",
    "last_error_at": None,
    "connected_at": None,
    "reconnect_attempt": 0,
    "frames_received": 0,
    "score_frames": 0,
    "websocket_url": "",
}
ALARMS = {}
ALARM_EVENTS = []

MOCK_DK = 1
POLL_COUNT = 0
MISSING_POLLS_TO_END = 3

POLL_THREAD = None
WS_THREAD = None

POLL_STOP = threading.Event()
POLL_CONTROL_LOCK = threading.Lock()
WS_STOP = threading.Event()

LAST_BACKUP_KEY = ""
LAST_BACKUP_FILE = ""

LAST_LOG = "Hazır. Başlat veya Şimdi Çek."


def _ws_status_update(**fields):
    with LOCK:
        WS_STATUS.update(fields)


def _ws_status_snapshot():
    with LOCK:
        return dict(WS_STATUS)

SNAPSHOT_RETENTION_DAYS = int(CONFIG.get("snapshot_retention_days") or 7)
MOVEMENT_CLEANUP_INTERVAL_MIN = int(CONFIG.get("movement_cleanup_interval_min") or 60)

# =========================================================
# HTML: ANA SAYFA
# =========================================================




# =========================================================
# HTML: İSTATİSTİK SAYFASI
# =========================================================




# =========================================================
# GENEL YARDIMCILAR
# =========================================================

def fmt_odd(v):
    if v is None or v == "":
        return ""

    try:
        n = float(str(v).replace(",", "."))
        return f"{n:.2f}".replace(".", ",") if math.isfinite(n) and 1 <= n <= 100000 else ""
    except (ValueError, TypeError):
        return ""


def http_json(url, timeout=15):
    return request_json(url, headers=IDDAA_HEADERS, timeout=timeout)



# =========================================================
# SQLITE YARDIMCILARI
# =========================================================

def _db_conn():
    if not HAS_DB:
        return None
    try:
        return dbmod.connect(DB_PATH)
    except Exception as exc:
        print(f"[DB HATA] {exc}")
        return None


def _remember_sportradar_info(match_id, payload, captured_at, result):
    with LOCK:
        if result.get("match_saved"):
            SPORTRADAR_PENDING_INFO.pop(match_id, None)
        else:
            SPORTRADAR_PENDING_INFO[match_id] = (payload, captured_at)


def _capture_sportradar_response(response):
    return ingestion_pipeline.capture_provider_response(
        response,
        enabled=HAS_DB and HAS_SPORTRADAR,
        adapter=sportradar_mod,
        get_connection=_db_conn,
        on_match_info=_remember_sportradar_info,
    )

def _db_sync_match(conn, row, now_iso):
    """Matris satırını SQLite'a yaz; match_id döndür."""
    if conn is None:
        return None
    try:
        match_id = dbmod.upsert_match(conn, row, now_iso)
        provider_id = str(row.get("sportradar_match_id") or "").strip()
        if provider_id:
            pending = SPORTRADAR_PENDING_INFO.get(provider_id)
            if pending:
                payload, captured_at = pending
                if sportradar_mod.store_match_info(conn, payload, captured_at):
                    SPORTRADAR_PENDING_INFO.pop(provider_id, None)
        dk_map = row.get("dk") or {}
        for minute_key, slot in dk_map.items():
            if isinstance(slot, dict):
                dbmod.upsert_minute_slot(conn, match_id, minute_key, slot, now_iso)
        return match_id
    except Exception as exc:
        print(f"[DB MATCH HATA] {exc}")
        return None


def _db_mark_inactive(conn, seen_keys, now_iso):
    if conn is None:
        return
    try:
        dbmod.mark_inactive_except(conn, seen_keys, now_iso)
    except Exception as exc:
        print(f"[DB INACTIVE HATA] {exc}")


def _db_alarm(conn, event):
    if conn is None or str(event.get("source") or "").strip().lower() == "test":
        return
    try:
        dbmod.insert_alarm_fired(conn, event)
    except Exception as exc:
        print(f"[DB ALARM HATA] {exc}")


def _read_ws_log_tail(limit=30):
    """Son WebSocket ham kayıtlarını oku; limit en fazla 100 satırdır."""
    try:
        limit = int(limit)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("limit 1 ile 100 arasında tam sayı olmalı") from None
    if not 1 <= limit <= 100:
        raise ValueError("limit 1 ile 100 arasında olmalı")

    if not os.path.exists(WS_LOG_PATH):
        return []

    tail = deque(maxlen=limit)
    with open(WS_LOG_PATH, "r", encoding="utf-8", errors="replace") as log_file:
        for line in log_file:
            line = line.strip()
            if not line:
                continue
            try:
                entry = json.loads(line)
                if isinstance(entry, dict):
                    tail.append(entry)
                else:
                    tail.append({"raw": line[:20000], "parse_error": "Kayıt JSON nesnesi değil"})
            except json.JSONDecodeError:
                tail.append({"raw": line[:20000], "parse_error": "Bozuk JSON satırı"})

    return list(tail)


# =========================================================
# LOG ROTASYONU
# =========================================================

def _rotate_ws_log_if_needed():
    try:
        if not os.path.exists(WS_LOG_PATH):
            return
        size_mb = os.path.getsize(WS_LOG_PATH) / (1024 * 1024)
        if size_mb < WS_LOG_MAX_MB:
            return

        oldest = f"{WS_LOG_PATH}.{WS_LOG_KEEP_BACKUPS}"
        if os.path.exists(oldest):
            os.remove(oldest)

        for idx in range(WS_LOG_KEEP_BACKUPS - 1, 0, -1):
            src = f"{WS_LOG_PATH}.{idx}"
            dst = f"{WS_LOG_PATH}.{idx + 1}"
            if os.path.exists(src):
                os.replace(src, dst)

        os.replace(WS_LOG_PATH, f"{WS_LOG_PATH}.1")
        with open(WS_LOG_PATH, "w", encoding="utf-8") as f:
            f.write("")
    except Exception as exc:
        print(f"[WS LOG ROTASYON HATA] {exc}")


# =========================================================
# ALARM SİSTEMİ
# =========================================================

def _alarm_id():
    return f"a{int(time.time() * 1000)}{os.getpid() % 1000}"


def _normalize_alarm_payload(body):
    """Alarm API girdisini türüne göre doğrula ve kalıcı kayda hazırla."""
    if not isinstance(body, dict):
        raise ValueError("Gövde JSON nesnesi olmalı")
    alarm_type = str(body.get("type") or "threshold").strip().lower()
    if alarm_type not in ("threshold", "movement", "goal"):
        raise ValueError("Geçersiz alarm tipi")
    alarm = {"type": alarm_type, "match": str(body.get("match") or "").strip()}
    if alarm_type == "goal":
        return alarm
    market = str(body.get("market") or "").strip()
    if market not in MARKETS:
        raise ValueError("Geçersiz market")
    alarm["market"] = market
    if alarm_type == "threshold":
        op = str(body.get("op") or ">").strip()
        if op not in (">", "<"):
            raise ValueError("Geçersiz karşılaştırma")
        try:
            value = float(body.get("value"))
        except (ValueError, TypeError):
            raise ValueError("Geçersiz değer") from None
        if not math.isfinite(value):
            raise ValueError("Değer sonlu bir sayı olmalı")
        alarm.update({"op": op, "value": value})
        return alarm
    try:
        pct_change = float(body.get("pct_change"))
        window_raw = float(body.get("window_minutes"))
        if not math.isfinite(window_raw) or not window_raw.is_integer():
            raise ValueError("Zaman penceresi tam sayı olmalı")
        window_minutes = int(window_raw)
    except (ValueError, TypeError, OverflowError):
        raise ValueError("Hareket yüzdesi ve pencere sayısal olmalı") from None
    if not math.isfinite(pct_change) or not 0 < pct_change <= 1000:
        raise ValueError("Değişim yüzdesi 0 ile 1000 arasında olmalı")
    if not 1 <= window_minutes <= 1440:
        raise ValueError("Zaman penceresi 1 ile 1440 dakika arasında olmalı")
    direction = str(body.get("direction") or "down").strip().lower()
    if direction not in ("up", "down"):
        raise ValueError("Yön up veya down olmalı")
    alarm.update({"pct_change": pct_change, "window_minutes": window_minutes, "direction": direction})
    return alarm


def load_alarms_locked():
    global ALARMS

    if not os.path.exists(ALARMS_PATH):
        return

    try:
        with open(ALARMS_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            ALARMS = {
                str(k): v for k, v in data.items()
                if isinstance(v, dict)
            }
        print(f"[ALARM] {len(ALARMS)} alarm yüklendi.")
    except Exception as exc:
        print(f"[ALARM YÜKLEME HATA] {exc}")


def save_alarms_locked():
    try:
        tmp = ALARMS_PATH + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(ALARMS, f, ensure_ascii=False, indent=2)
        os.replace(tmp, ALARMS_PATH)
    except Exception as exc:
        print(f"[ALARM KAYIT HATA] {exc}")


def _alarm_matches_match(alarm, row):
    needle = str(alarm.get("match") or "").strip().lower()
    if not needle:
        return True
    hay = f"{row.get('league','')} {row.get('home','')} {row.get('away','')}".lower()
    return needle in hay


def _alarm_match_key(row):
    """REST ve WS için aynı fikstürü tek anahtarda birleştir."""
    event_id = str(row.get("event_id") or "").strip()
    if event_id:
        return f"event:{event_id}"
    return "|".join(
        str(row.get(key) or "").strip().casefold()
        for key in ("date", "time", "home", "away")
    )


def _alarm_rule_signature(alarm):
    """Alarm ID'sinden bağımsız, eşdeğer kural imzası üret."""
    if not isinstance(alarm, dict):
        return None
    alarm_type = str(alarm.get("type") or "threshold").strip().lower()
    match = str(alarm.get("match") or "").strip().casefold()
    if alarm_type == "goal":
        return (alarm_type, match)
    market = str(alarm.get("market") or "").strip().upper()
    if alarm_type == "threshold":
        try:
            target = float(alarm.get("value"))
        except (TypeError, ValueError, OverflowError):
            return None
        if not math.isfinite(target):
            return None
        return (alarm_type, match, market, str(alarm.get("op") or ">"), target)
    if alarm_type == "movement":
        try:
            pct = float(alarm.get("pct_change"))
            window = int(alarm.get("window_minutes") or 5)
        except (TypeError, ValueError, OverflowError):
            return None
        direction = str(alarm.get("direction") or "down").strip().lower()
        if not math.isfinite(pct):
            return None
        return (alarm_type, match, market, direction, pct, window)
    return None


def _alarm_condition(value, op, target):
    try:
        v = float(str(value).replace(",", "."))
        t = float(target)
    except (ValueError, TypeError):
        return False
    if op == ">":
        return v > t
    if op == "<":
        return v < t
    return False


def evaluate_alarms_locked(row, slot, source="rest", goal_changed=False):
    # Test/simülasyon olayları canlı alarm geçmişine veya bildirime giremez.
    if str(source or "").strip().lower() == "test":
        return []
    if not ALARMS:
        return []

    now_iso = datetime.now().isoformat(timespec="seconds")
    now_ts = time.time()
    fired = []
    state_changed = False
    match_key = _alarm_match_key(row)
    seen_rule_signatures = {}
    # Farklı kapsamlarla (ör. tüm maçlar + takım adı) tanımlanmış
    # kurallar aynı maçta aynı koşulu tetikleyebilir. Aynı ingest turunda
    # kullanıcıya görünen aynı alarm olayını yalnızca bir kez üret.
    seen_event_signatures = set()

    for alarm_id, alarm in list(ALARMS.items()):
        if not isinstance(alarm, dict) or not _alarm_matches_match(alarm, row):
            continue

        # Eski config dosyalarında aynı kural birden fazla ID ile bulunabilir.
        # İlk kuralı çalıştır; durumunu eşdeğer kayıtlara da aktar ki ilk kayıt
        # silinirse ikinci kayıt aynı aktif koşul için tekrar alarm üretmesin.
        rule_signature = _alarm_rule_signature(alarm)
        if rule_signature is not None and rule_signature in seen_rule_signatures:
            canonical_alarm = seen_rule_signatures[rule_signature]
            if "_active_conditions" in canonical_alarm:
                alarm["_active_conditions"] = dict(
                    canonical_alarm.get("_active_conditions") or {}
                )
            if "_last_goal_by_match" in canonical_alarm:
                alarm["_last_goal_by_match"] = dict(
                    canonical_alarm.get("_last_goal_by_match") or {}
                )
            continue
        if rule_signature is not None:
            seen_rule_signatures[rule_signature] = alarm

        alarm_type = alarm.get("type", "threshold")
        market = alarm.get("market")
        op = alarm.get("op")
        target = alarm.get("value")
        condition_met = False
        raw_value = None

        if alarm_type == "goal":
            if not goal_changed:
                continue
            market = "GOL"
            raw_value = str(row.get("last_score") or slot.get("SK") or "")
            if not raw_value:
                continue
            last_goal = alarm.get("_last_goal_by_match") or {}
            if last_goal.get(match_key) == raw_value:
                continue
            last_goal[match_key] = raw_value
            alarm["_last_goal_by_match"] = last_goal
            state_changed = True

        elif alarm_type == "movement":
            if market not in MARKETS:
                continue
            try:
                window = int(alarm.get("window_minutes") or 5)
                pct_target = float(alarm.get("pct_change") or 10)
            except (ValueError, TypeError, OverflowError):
                continue
            direction = alarm.get("direction", "down")
            if not math.isfinite(pct_target) or not 0 < pct_target <= 1000:
                continue
            conn_mv = _db_conn()
            if conn_mv is None:
                continue
            row_key = (
                f"{row.get('date','')}|{row.get('time','')}|"
                f"{row.get('home','')}|{row.get('away','')}"
            )
            mrow = conn_mv.execute(
                "SELECT id FROM matches WHERE match_key=?", (row_key,)
            ).fetchone()
            if not mrow:
                continue
            mv = dbmod.odds_movement_for_match(
                conn_mv, mrow["id"], market, window
            )
            if mv is None:
                continue
            first_v, last_v = mv
            if first_v <= 0:
                continue
            pct = (last_v - first_v) / first_v * 100.0
            condition_met = (
                (direction == "down" and pct <= -abs(pct_target))
                or (direction == "up" and pct >= abs(pct_target))
            )
            raw_value = f"{first_v:.2f}→{last_v:.2f} ({pct:+.1f}%)"

        elif alarm_type == "threshold":
            if market not in MARKETS or op not in (">", "<") or target is None:
                continue
            raw_value = slot.get(market)
            if raw_value in (None, ""):
                continue
            condition_met = _alarm_condition(raw_value, op, target)
        else:
            continue

        if alarm_type in ("threshold", "movement"):
            active_conditions = alarm.get("_active_conditions") or {}
            was_active = bool(active_conditions.get(match_key, False))
            if not condition_met:
                if was_active:
                    active_conditions.pop(match_key, None)
                    alarm["_active_conditions"] = active_conditions
                    state_changed = True
                continue
            # REST ve WS aynı koşulu görürse ikinci kaynak tekrar bildirim üretmez.
            if was_active:
                continue
            active_conditions[match_key] = True
            while len(active_conditions) > 500:
                active_conditions.pop(next(iter(active_conditions)))
            alarm["_active_conditions"] = active_conditions
            state_changed = True

        event_op = op if alarm_type == "threshold" else ("~" if alarm_type == "movement" else "!=")
        event_target = target if alarm_type == "threshold" else (
            alarm.get("pct_change") if alarm_type == "movement" else "gol değişimi"
        )
        event_signature = (
            match_key, alarm_type, str(market or "").upper(),
            str(event_op), str(event_target), str(raw_value),
        )
        if event_signature in seen_event_signatures:
            # Bu alarm da koşulu aktif gördü; sonraki REST/WS turunda tekrar
            # değerlendirilip aynı bildirimi üretmesin.
            continue
        seen_event_signatures.add(event_signature)

        event = {
            "id": f"{alarm_id}-{int(now_ts * 1000)}",
            "alarm_id": alarm_id,
            "type": alarm_type,
            "match": f"{row.get('home','')} - {row.get('away','')}",
            "league": row.get("league", ""),
            "market": market,
            "value": raw_value,
            "op": event_op,
            "target": event_target,
            "source": source,
            "ts": now_iso,
        }
        ALARM_EVENTS.append(event)
        if len(ALARM_EVENTS) > 200:
            del ALARM_EVENTS[:-200]
        fired.append(event)
        print(f"[ALARM] {event['match']} · {market}={raw_value} ({alarm_type}) · {source}")
        try:
            BUS.publish("alarm", event)
        except Exception:
            pass
        conn = _db_conn()
        if conn is not None:
            _db_alarm(conn, event)

    if fired or state_changed:
        save_alarms_locked()
    return fired


def _normalize_minute(value):
    if value is None or isinstance(value, bool):
        return None
    text = str(value).strip().upper().replace("'", "").replace("’", "")
    text = re.sub(r"\s+", "", text)
    if text in ("PEN", "PEN.", "PENALTIES", "PENALTY"):
        return "PEN."
    match = re.fullmatch(r"(\d+)(?:\+(\d+))?", text)
    if match:
        base = int(match.group(1))
        added = match.group(2)
        if added is not None:
            return f"{base}+{int(added)}" if 0 <= base <= 180 else None
        return str(base) if 0 <= base <= 180 else None
    try:
        number = int(float(text.replace(",", ".")))
        return str(number) if 0 <= number <= 180 else None
    except (ValueError, TypeError):
        return None


def _minute_sort_key(value):
    text = str(value).upper()
    if text == "PEN.":
        return (999, 0, 1)
    match = re.fullmatch(r"(\d+)(?:\+(\d+))?", text)
    if not match:
        return (998, 0, 0)
    return (int(match.group(1)), int(match.group(2) or 0), 0)


def _minute_display(value):
    key = _normalize_minute(value)
    if key is None:
        return ""
    return "PEN." if key == "PEN." else f"{key}'"


def _event_id(obj):
    if not isinstance(obj, dict):
        return None

    for key in ("eventId", "event_id", "eid", "i", "id"):
        value = obj.get(key)

        if value is not None and not isinstance(value, (dict, list)):
            return str(value)

    return None


def _find_current_score(obj, inherited_id=None):
    found = []

    def add_minute(item, fallback_id=None):
        if not isinstance(item, dict):
            return

        eid = _event_id(item) or fallback_id

        data = item.get("data")
        if isinstance(data, dict):
            eid = _event_id(data) or eid
            minute_value = data.get("min")
            if minute_value is None:
                minute_value = data.get("dk")
        else:
            minute_value = item.get("min")
            if minute_value is None:
                minute_value = item.get("dk")

        if eid is None or minute_value is None:
            return

        try:
            minute = _normalize_minute(minute_value)
            if minute is not None:
                found.append((str(eid), minute))

        except (ValueError, TypeError):
            pass

    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except (ValueError, TypeError):
            return found

    if isinstance(obj, list):
        for item in obj:
            found.extend(_find_current_score(item, inherited_id))

        return list(dict.fromkeys(found))

    if not isinstance(obj, dict):
        return found

    current_id = _event_id(obj) or inherited_id

    if _event_id(obj) is not None and (
        obj.get("min") is not None or obj.get("dk") is not None
    ):
        add_minute(obj, current_id)

    target = str(obj.get("target") or "").lower()

    if target == "currentscore":
        arguments = obj.get("arguments")

        if isinstance(arguments, list):
            for item in arguments:
                add_minute(item, current_id)

        elif isinstance(arguments, dict):
            add_minute(arguments, current_id)

        if not arguments:
            add_minute(obj.get("data"), current_id)

    for key, value in obj.items():

        if str(key).lower() == "currentscore":
            if isinstance(value, dict):
                add_minute(value, current_id)

        elif isinstance(value, (dict, list)):
            found.extend(_find_current_score(value, current_id))

    msg_type = str(
        obj.get("type") or obj.get("name") or obj.get("event") or ""
    ).lower()

    if msg_type == "currentscore":
        add_minute(obj.get("data"), current_id)

    return list(dict.fromkeys(found))


def _contains_current_odds(obj):
    """Identify currentOdds WebSocket frames without assuming their payload schema."""
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except (ValueError, TypeError):
            return False
    if isinstance(obj, list):
        return any(_contains_current_odds(item) for item in obj)
    if not isinstance(obj, dict):
        return False

    for key in ("target", "type", "name", "event", "method"):
        if str(obj.get(key) or "").strip().lower() == "currentodds":
            return True
    return any(
        _contains_current_odds(value)
        for value in obj.values()
        if isinstance(value, (dict, list, str))
    )


def _find_current_odds_records(obj, inherited_id=None):
    """Extract (event_id, normalized_market_odds) from currentOdds payloads."""
    found = []

    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except (ValueError, TypeError):
            return found

    if isinstance(obj, list):
        for item in obj:
            found.extend(_find_current_odds_records(item, inherited_id))
        return found

    if not isinstance(obj, dict):
        return found

    current_id = _event_id(obj) or inherited_id
    has_market_payload = (
        isinstance(obj.get("m"), list)
        or isinstance(obj.get("markets"), dict)
        or isinstance(obj.get("odds"), dict)
    )
    if current_id and has_market_payload:
        odds = extract_iddaa_markets(obj)
        if odds:
            found.append((str(current_id), odds))

    for key, value in obj.items():
        if isinstance(value, (dict, list)):
            found.extend(_find_current_odds_records(value, current_id))
        elif isinstance(value, str) and key in ("data", "arguments"):
            found.extend(_find_current_odds_records(value, current_id))

    return found


def _find_finished_event_ids(obj):
    """Extract explicit terminal status from Iddaa currentScore frames (s=6)."""
    found = set()
    if isinstance(obj, str):
        try:
            obj = json.loads(obj)
        except (ValueError, TypeError):
            return found
    if isinstance(obj, list):
        for item in obj:
            found.update(_find_finished_event_ids(item))
        return found
    if not isinstance(obj, dict):
        return found

    target = str(obj.get("target") or "").lower()
    msg_type = str(obj.get("type") or obj.get("name") or obj.get("event") or "").lower()
    if target == "currentscore" or msg_type == "currentscore":
        args = obj.get("arguments")
        if isinstance(args, dict):
            args = [args]
        if not isinstance(args, list):
            args = [obj.get("data")] if isinstance(obj.get("data"), dict) else []
        for item in args:
            if not isinstance(item, dict):
                continue
            event_id = _event_id(item)
            if event_id and str(item.get("s")) == "6":
                found.add(str(event_id))

    for value in obj.values():
        if isinstance(value, (dict, list)):
            found.update(_find_finished_event_ids(value))
    return found


def _handle_ws_frame(payload):
    if isinstance(payload, bytes):
        raw = payload.decode("utf-8", errors="replace")
    else:
        raw = str(payload)

    raw = raw.strip()

    if not raw:
        return

    _ws_status_update(
        last_frame_at=datetime.now().isoformat(timespec="seconds"),
        frames_received=WS_STATUS.get("frames_received", 0) + 1
    )

    parsed_items = []

    try:
        parsed_items.append(json.loads(raw))
    except json.JSONDecodeError:
        decoder = json.JSONDecoder()
        position = 0

        while position < len(raw):
            while position < len(raw) and (
                raw[position].isspace() or raw[position] in "\x00"
            ):
                position += 1

            if position >= len(raw):
                break

            try:
                obj, end_position = decoder.raw_decode(raw, position)
                parsed_items.append(obj)
                position = end_position
            except json.JSONDecodeError:
                position += 1

    records = []
    finished_ids = set()
    odds_records = []
    current_odds_frames = [
        item for item in parsed_items if _contains_current_odds(item)
    ]

    # Keep raw currentOdds frames as a diagnostic trail alongside parsed odds.
    if current_odds_frames:
        captured_at = datetime.now().isoformat(timespec="seconds")
        try:
            with LOCK:
                _rotate_ws_log_if_needed()
                with open(WS_LOG_PATH, "a", encoding="utf-8") as f:
                    for frame in current_odds_frames:
                        f.write(json.dumps({
                            "captured_at": captured_at,
                            "kind": "currentOdds",
                            "raw": json.dumps(frame, ensure_ascii=False)[:20000],
                        }, ensure_ascii=False) + "\n")
        except Exception as exc:
            print(f"[WS ODDS LOG HATA] {exc}")

    for item in parsed_items:
        records.extend(_find_current_score(item))
        finished_ids.update(_find_finished_event_ids(item))
        if _contains_current_odds(item):
            odds_records.extend(_find_current_odds_records(item))

    unique_records = {}

    for event_id, minute in records:
        if event_id and minute is not None:
            unique_records[str(event_id)] = minute

    records = list(unique_records.items())

    # Preserve every frame in arrival order: several distinct odds updates can
    # be concatenated into one WebSocket payload during the same minute.
    odds_records = [
        (str(event_id), odds)
        for event_id, odds in odds_records
        if event_id and odds
    ]

    now = datetime.now().isoformat(timespec="seconds")
    if records:
        _ws_status_update(
            last_score_at=now,
            score_frames=WS_STATUS.get("score_frames", 0) + len(records)
        )

    try:
        with LOCK:
            _rotate_ws_log_if_needed()
            with open(WS_LOG_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps({
                    "captured_at": now,
                    "records": [
                        {
                            "event_id": eid,
                            "minute": minute
                        }
                        for eid, minute in records
                    ],
                    "raw": raw[:20000],
                    "parsed_count": len(parsed_items)
                }, ensure_ascii=False) + "\n")
    except Exception as exc:
        print(f"[WS LOG HATA] {exc}")

    if not records and not finished_ids and not odds_records:
        return

    try:
        with LOCK:
            matrix_changed = False
            db_updates = []
            db_finished_rows = []

            for event_id in finished_ids:
                FINISHED_EVENT_IDS.add(event_id)
                WS_MINUTES.pop(event_id, None)
                for row in MATRIX.values():
                    if str(row.get("event_id") or "") == event_id:
                        row["active"] = False
                        row["status"] = "ended"
                        row["minute_source"] = "none"
                        row["missing_polls"] = 0
                        db_finished_rows.append(dict(row))
                        matrix_changed = True

            for event_id, minute in records:
                if event_id in FINISHED_EVENT_IDS:
                    continue
                WS_MINUTES[event_id] = {
                    "minute": minute,
                    "updated_at": now
                }

                minute_key = _normalize_minute(minute)

                for row in MATRIX.values():
                    if str(row.get("event_id") or "") != event_id:
                        continue

                    if row.get("minute") != minute_key:
                        row["minute"] = minute_key
                        matrix_changed = True

                    if row.get("minute_source") != "websocket":
                        row["minute_source"] = "websocket"
                        matrix_changed = True

                    # A fresh currentScore frame is evidence that this known
                    # event is live again after a temporary REST omission.
                    if not row.get("active") or row.get("missing_polls", 0):
                        row["active"] = True
                        row["missing_polls"] = 0
                        matrix_changed = True

                    if minute_key is not None:
                        timestamp = datetime.now().strftime("%H:%M")
                        slot = _seed_minute_slot(row, minute_key, timestamp)
                        minute_text = _minute_display(minute_key)

                        if slot.get("MIN") != minute_text:
                            slot["MIN"] = minute_text
                            matrix_changed = True

                        evaluate_alarms_locked(row, slot, source="ws")
                        db_updates.append((row, minute_key, slot))

                    break

            # currentOdds frames can arrive several times inside one football
            # minute. Keep each distinct price in that minute's sequence.
            for event_id, odds in odds_records:
                if event_id in FINISHED_EVENT_IDS:
                    continue
                for row in MATRIX.values():
                    if str(row.get("event_id") or "") != event_id:
                        continue
                    ws_minute = (WS_MINUTES.get(event_id) or {}).get("minute")
                    minute_key = _normalize_minute(ws_minute or row.get("minute"))
                    if minute_key is None:
                        break
                    timestamp = datetime.now().strftime("%H:%M")
                    is_new_minute_slot = minute_key not in (row.get("dk") or {})
                    slot = _seed_minute_slot(row, minute_key, timestamp)
                    if is_new_minute_slot:
                        _clear_current_minute_market_odds(slot)
                    if not slot.get("MIN"):
                        slot["MIN"] = _minute_display(minute_key)
                    captured_at = datetime.now().isoformat(timespec="milliseconds")
                    if _append_minute_odds(slot, odds, captured_at):
                        matrix_changed = True
                        evaluate_alarms_locked(row, slot, source="ws")
                        db_updates.append((row, minute_key, slot))
                    break

            tmp = WS_STATE_PATH + ".tmp"

            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(
                    WS_MINUTES,
                    f,
                    ensure_ascii=False,
                    indent=2
                )

            os.replace(tmp, WS_STATE_PATH)

            if matrix_changed:
                try:
                    save_json_locked()
                except Exception as exc:
                    print(f"[WS MATRIX KAYIT HATA] {exc}")

            # SQLite'a yansıt
            if (db_updates or db_finished_rows) and HAS_DB:
                conn = _db_conn()
                if conn is not None:
                    for finished_row in db_finished_rows:
                        _db_sync_match(conn, finished_row, now)
                    for row, minute_key, slot in db_updates:
                        mid = _db_sync_match(conn, row, now)
                        if mid is not None:
                            try:
                                dbmod.upsert_minute_slot(conn, mid, minute_key, slot, now)
                            except Exception as exc:
                                print(f"[DB SLOT HATA] {exc}")

            try:
                BUS.publish("state", json.loads(state_payload_locked()))
            except Exception:
                pass

        for event_id, minute in records:
            print(
                f"[WS DAKIKA] event_id={event_id} dakika={minute}'"
            )

    except Exception as exc:
        print(f"[WS MATRIX HATA] {exc}")
        for event_id, minute in records:
            print(
                f"[WS DAKIKA] event_id={event_id} dakika={minute}'"
            )


def _ws_retry_delay(failures, random_value=None):
    """Capped exponential reconnect backoff with full jitter."""
    failures = max(1, int(failures))
    ceiling = min(2 ** (failures - 1), 30)
    jitter = random.random() if random_value is None else float(random_value())
    return max(0.0, min(1.0, jitter)) * ceiling


def sportradar_capture_loop():
    if not HAS_PLAYWRIGHT:
        _ws_status_update(state="unavailable")
        print("[WS] Playwright kurulu değil. Dakika yakalama kapalı.")
        return

    print(
        f"[WS] İddaa WebSocket dinleyicisi başlatılıyor... "
        f"(headless={WS_HEADLESS})"
    )

    failures = 0
    _ws_status_update(state="starting", last_error="", reconnect_attempt=0)

    while not WS_STOP.is_set():
        browser = None
        context = None

        try:
            with sync_playwright() as p:
                try:
                    browser = p.chromium.launch(headless=WS_HEADLESS)
                    context = browser.new_context()
                    page = context.new_page()
                    # Bu tarayıcı oturumu yalnızca iddaa.com sayfasının
                    # Sportradar Gismo HTTP yanıtlarını gözlemler. Ayrı SignalR
                    # currentScore/currentOdds veri girişi bağlanmaz.
                    # Signed Sportradar URLs are observed from the live page;
                    # the expiring T token is never hardcoded or persisted.
                    page.on("response", _capture_sportradar_response)

                    page.goto(
                        "https://www.iddaa.com",
                        wait_until="domcontentloaded",
                        timeout=60000
                    )

                    _ws_status_update(
                        state="capturing_sportradar",
                        last_error="",
                        reconnect_attempt=0,
                    )
                    failures = 0
                    print("[SPORTRADAR] İddaa sayfası açıldı; Gismo yanıtları dinleniyor.")

                    while not WS_STOP.is_set():
                        page.wait_for_timeout(500)

                finally:
                    if context is not None:
                        try:
                            context.close()
                        except Exception as exc:
                            print(f"[WS CONTEXT KAPATMA HATA] {exc}")

                    if browser is not None:
                        try:
                            browser.close()
                        except Exception as exc:
                            print(f"[WS BROWSER KAPATMA HATA] {exc}")

            if not WS_STOP.is_set():
                raise RuntimeError("Sportradar yakalama oturumu beklenmedik şekilde sona erdi.")

        except Exception as exc:
            if WS_STOP.is_set():
                break

            failures += 1
            delay = _ws_retry_delay(failures)
            _ws_status_update(
                state="reconnecting",
                last_error=str(exc)[:500],
                last_error_at=datetime.now().isoformat(timespec="seconds"),
                reconnect_attempt=failures
            )
            print(
                f"[WS HATA] {exc} | {delay} sn sonra yeniden denenecek "
                f"(deneme={failures})"
            )
            WS_STOP.wait(delay)

    _ws_status_update(state="stopped", reconnect_attempt=0)
    print("[SPORTRADAR] Gismo yanıt dinleyicisi durduruldu.")


def start_sportradar_capture():
    global WS_THREAD

    if not HAS_PLAYWRIGHT:
        _ws_status_update(state="unavailable")
        print("[WS] Playwright kurulu değil.")
        return

    if WS_THREAD and WS_THREAD.is_alive():
        return

    WS_STOP.clear()
    _ws_status_update(state="starting", last_error="", reconnect_attempt=0)

    WS_THREAD = threading.Thread(
        target=sportradar_capture_loop,
        daemon=True
    )

    WS_THREAD.start()


# =========================================================
# REST SKOR
# =========================================================

def _extract_live_score(raw):
    sc = raw.get("sc") if isinstance(raw.get("sc"), dict) else {}

    for key in ("score", "ft", "current", "result"):
        value = sc.get(key)

        if isinstance(value, str):
            m = re.search(r"(\d+)\s*[-:]\s*(\d+)", value)
            if m:
                return f"{m.group(1)}-{m.group(2)}"

    # Gerçek toplu feed skoru data.sc[event.i] içindeki ht/at nesnelerinde.
    # Sağlayıcıya göre r veya c alanı gelir; mevcut r öncelikli, yoksa c kullan.
    home_score = sc.get("ht") if isinstance(sc.get("ht"), dict) else {}
    away_score = sc.get("at") if isinstance(sc.get("at"), dict) else {}
    for score_key in ("r", "c"):
        home_value = home_score.get(score_key)
        away_value = away_score.get(score_key)
        if home_value is not None and away_value is not None:
            try:
                return f"{int(home_value)}-{int(away_value)}"
            except (TypeError, ValueError, OverflowError):
                continue

    m_list = raw.get("m")

    if isinstance(m_list, list):
        for mkt in m_list:

            if not isinstance(mkt, dict):
                continue

            if int(mkt.get("st") or 0) == 23:
                sov = str(mkt.get("sov") or "").strip()
                m = re.search(r"^(\d+)\s*[:\-]\s*(\d+)$", sov)

                if m:
                    return f"{m.group(1)}-{m.group(2)}"

    return ""


def _ws_minute_diagnostic(event_id, now=None):
    """Describe WebSocket cache availability without changing freshness policy."""
    if not event_id:
        return {
            "ws_minute": None,
            "ws_updated_at": None,
            "ws_age_seconds": None,
            "ws_fresh": False,
            "ws_reason": "event_id_missing",
        }

    data = WS_MINUTES.get(str(event_id))
    if not isinstance(data, dict):
        return {
            "ws_minute": None,
            "ws_updated_at": None,
            "ws_age_seconds": None,
            "ws_fresh": False,
            "ws_reason": "no_ws_record",
        }

    updated_raw = data.get("updated_at")
    try:
        updated_at = datetime.fromisoformat(str(updated_raw or ""))
        current_time = now or datetime.now(updated_at.tzinfo)
        if updated_at.tzinfo is None and current_time.tzinfo is not None:
            current_time = current_time.replace(tzinfo=None)
        elif updated_at.tzinfo is not None and current_time.tzinfo is None:
            current_time = current_time.replace(tzinfo=updated_at.tzinfo)
        age_seconds = (current_time - updated_at).total_seconds()
    except (TypeError, ValueError, OverflowError):
        return {
            "ws_minute": _normalize_minute(data.get("minute")),
            "ws_updated_at": updated_raw,
            "ws_age_seconds": None,
            "ws_fresh": False,
            "ws_reason": "invalid_timestamp",
        }

    minute = _normalize_minute(data.get("minute"))
    if minute is None:
        reason = "invalid_minute"
    elif age_seconds > WS_MINUTE_MAX_AGE_SECONDS:
        reason = "stale"
    elif age_seconds < -WS_CLOCK_SKEW_SECONDS:
        reason = "future_timestamp"
    else:
        reason = "fresh"

    return {
        "ws_minute": minute,
        "ws_updated_at": updated_at.isoformat(timespec="seconds"),
        "ws_age_seconds": round(age_seconds, 1),
        "ws_fresh": reason == "fresh",
        "ws_reason": reason,
    }


def _fresh_ws_minute(event_id, now=None):
    """Return a recent WebSocket minute; reject stale or invalid cache entries."""
    diagnostic = _ws_minute_diagnostic(event_id, now=now)
    if not diagnostic["ws_fresh"]:
        return None
    return diagnostic["ws_minute"]


def _minute_diagnostics_locked(now=None):
    """Build minute diagnostics for the single authoritative match feed."""
    diagnostics = []
    for row in MATRIX.values():
        if not row.get("active"):
            continue

        event_id = str(row.get("event_id") or "")
        minute = _normalize_minute(row.get("minute"))
        source = row.get("minute_source")

        # Legacy WebSocket cache is deliberately ignored by the live pipeline.
        if source not in ("rest", "carried", "none"):
            source = "carried" if minute is not None else "none"

        status = "rest" if source == "rest" else (
            "carried" if minute is not None else "minute_missing"
        )
        diagnostics.append({
            "event_id": event_id,
            "match": f"{row.get('home') or ''} - {row.get('away') or ''}",
            "minute": minute,
            "minute_source": source,
            "minute_status": status,
            "ws_minute": None,
            "ws_age_seconds": None,
            "ws_fresh": False,
            "ws_reason": "disabled_single_feed",
        })

    return diagnostics




def _extract_live_minute(raw):
    for key in ("live_minute", "minute", "min", "elapsed", "dk"):
        value = raw.get(key)

        if value is not None:
            try:
                minute = _normalize_minute(value)
                if minute is not None:
                    return minute

            except (ValueError, TypeError):
                pass

    sc = raw.get("sc") if isinstance(raw.get("sc"), dict) else {}

    for key in ("minute", "min", "elapsed", "dk"):
        value = sc.get(key)

        if value is not None:
            try:
                minute = _normalize_minute(value)
                if minute is not None:
                    return minute

            except (ValueError, TypeError):
                pass

    return None


def fetch_iddaa_live(custom_url=""):
    # st=1 uç noktası canlı akışı ister. sid varsa futbol filtresi uygulanır;
    # s alanı farklı API sürümlerinde değişebildiği için maç eleme koşulu değildir.
    urls = [custom_url] if custom_url else [
        "https://sportsbookv2.iddaa.com/sportsbook/events?st=1&type=0&version=0",
    ]

    comp_map = {}

    try:
        comp_data = http_json(
            "https://sportsbookv2.iddaa.com/sportsbook/competitions",
            timeout=12
        )

        comps = (
            comp_data.get("data")
            if isinstance(comp_data, dict)
            else comp_data
        )

        if isinstance(comps, list):
            for c in comps:
                if not isinstance(c, dict):
                    continue
                cid = c.get("i")
                if cid is not None:
                    cname = str(
                        c.get("n") or c.get("sn") or "Diğer Lig"
                    ).strip()
                    ccountry = str(c.get("cid") or "").strip()
                    comp_map[int(cid)] = (
                        f"{ccountry} · {cname}" if ccountry else cname
                    )
    except Exception:
        pass

    merged = {}
    errors = []
    debug_samples = []
    diagnostics = {
        "captured_at": datetime.now().isoformat(timespec="seconds"),
        "events_total": 0,
        "accepted": 0,
        "non_object": 0,
        "missing_id": 0,
        "filtered_non_football": 0,
        "filtered_not_live": 0,
        "live_flag_missing": 0,
        "sid_missing": 0,
        "il_values": {},
        "s_values": {},
        "sid_values": {},
        "rejected_samples": [],
    }

    for url in urls:
        try:
            payload = http_json(url, timeout=15)
            data = (
                payload.get("data")
                if isinstance(payload, dict)
                else payload
            )

            if isinstance(data, dict):
                events = data.get("events")
                score_map = data.get("sc") if isinstance(data.get("sc"), dict) else {}
                if not isinstance(events, list):
                    raise ValueError("Etkinlik yanıtında events listesi yok")
            elif isinstance(data, list):
                events = data
                score_map = {}
            else:
                raise ValueError("Etkinlik yanıtı liste veya events nesnesi değil")

            diagnostics["events_total"] += len(events)

            for event in events:
                if not isinstance(event, dict):
                    diagnostics["non_object"] += 1
                    continue

                sid_raw = event.get("sid")
                s_raw = event.get("s")
                il_raw = event.get("il")
                sid_label = str(sid_raw) if sid_raw is not None else "<missing>"
                s_label = str(s_raw) if s_raw is not None else "<missing>"
                il_label = str(il_raw) if il_raw is not None else "<missing>"
                diagnostics["sid_values"][sid_label] = (
                    diagnostics["sid_values"].get(sid_label, 0) + 1
                )
                diagnostics["s_values"][s_label] = (
                    diagnostics["s_values"].get(s_label, 0) + 1
                )
                diagnostics["il_values"][il_label] = (
                    diagnostics["il_values"].get(il_label, 0) + 1
                )

                # İddaa event feed'i maç önü ve canlı kayıtları birlikte
                # döndürebilir. "il" alanı canlı/in-play göstergesidir.
                # Canlı olduğu pozitif doğrulanmayan kaydı canlıya ekleme.
                if isinstance(il_raw, bool):
                    is_live = il_raw
                elif isinstance(il_raw, (int, float)):
                    is_live = il_raw == 1
                elif isinstance(il_raw, str):
                    is_live = il_raw.strip().casefold() in {
                        "1", "true", "yes", "live", "inplay", "in-play"
                    }
                else:
                    is_live = False

                if not is_live:
                    diagnostics["filtered_not_live"] += 1
                    if il_raw is None:
                        diagnostics["live_flag_missing"] += 1
                    if len(diagnostics["rejected_samples"]) < 20:
                        diagnostics["rejected_samples"].append({
                            "reason": "not_confirmed_live",
                            "id": event.get("i") or event.get("id"),
                            "il": il_raw,
                            "s": s_raw,
                            "sid": sid_raw,
                            "home": event.get("hn"),
                            "away": event.get("an"),
                            "keys": sorted(str(k) for k in event.keys())[:50],
                        })
                    continue

                # sid alanı varsa futbol dışı kayıtları ele; alan yoksa
                # kaydı kaybetme ve şema farkını tanılama dosyasına yaz.
                if sid_raw is None:
                    diagnostics["sid_missing"] += 1
                else:
                    try:
                        sid_num = int(sid_raw)
                    except (TypeError, ValueError, OverflowError):
                        sid_num = None

                    if sid_num is not None and sid_num != 1:
                        diagnostics["filtered_non_football"] += 1
                        if len(diagnostics["rejected_samples"]) < 20:
                            diagnostics["rejected_samples"].append({
                                "reason": "sid_not_football",
                                "id": event.get("i") or event.get("id"),
                                "sid": sid_raw,
                                "s": s_raw,
                                "home": event.get("hn"),
                                "away": event.get("an"),
                                "market_count": len(event.get("m") or [])
                                    if isinstance(event.get("m"), list) else 0,
                                "keys": sorted(str(k) for k in event.keys())[:50],
                            })
                        continue

                event_id = str(
                    event.get("i") or event.get("id") or ""
                ).strip()
                if not event_id:
                    diagnostics["missing_id"] += 1
                    if len(diagnostics["rejected_samples"]) < 20:
                        diagnostics["rejected_samples"].append({
                            "reason": "missing_event_id",
                            "sid": sid_raw,
                            "s": s_raw,
                            "home": event.get("hn"),
                            "away": event.get("an"),
                            "keys": sorted(str(k) for k in event.keys())[:50],
                        })
                    continue

                ci = event.get("ci")
                league = (
                    comp_map.get(int(ci), str(ci or "Diğer Lig"))
                    if str(ci or "").isdigit()
                    else str(ci or "Diğer Lig")
                )

                ts = event.get("d")
                date_str = datetime.now().strftime("%Y-%m-%d")
                time_str = "00:00"
                if ts:
                    try:
                        dt = datetime.fromtimestamp(float(ts))
                        date_str = dt.strftime("%Y-%m-%d")
                        time_str = dt.strftime("%H:%M")
                    except Exception:
                        pass

                sc = event.get("sc") if isinstance(event.get("sc"), dict) else {}
                if not sc and isinstance(score_map, dict):
                    sc = score_map.get(event_id) or {}
                    if not sc and event_id.isdigit():
                        sc = score_map.get(str(int(event_id))) or {}
                if not isinstance(sc, dict):
                    sc = {}

                minute_source = dict(event)
                minute_source["sc"] = sc
                markets = (
                    event.get("m")
                    if isinstance(event.get("m"), list)
                    else []
                )

                item = {
                    "id": event_id,
                    "event_id": event_id,
                    "sportradar_match_id": str(event.get("bri") or "").strip(),
                    "date": date_str,
                    "time": time_str,
                    "league": league,
                    "home": str(event.get("hn") or "").strip(),
                    "away": str(event.get("an") or "").strip(),
                    "sc": sc,
                    "m": markets,
                    "minute": _extract_live_minute(minute_source),
                }

                diagnostics["accepted"] += 1
                if len(debug_samples) < 3 and markets:
                    debug_samples.append({
                        "id": event_id,
                        "match": f"{item['home']} - {item['away']}",
                        "sc": sc,
                        "minute_extracted": item["minute"],
                        "markets": [
                            {
                                "t": mkt.get("t"),
                                "st": mkt.get("st"),
                                "sov": mkt.get("sov"),
                                "name": mkt.get("name"),
                                "o": mkt.get("o"),
                            }
                            for mkt in markets[:12]
                            if isinstance(mkt, dict)
                        ],
                    })

                previous = merged.get(event_id)
                if not previous or len(item["m"]) >= len(previous["m"]):
                    merged[event_id] = item

        except Exception as exc:
            errors.append(f"{url.split('?')[0]} -> {exc}")

    diagnostics["unique_events"] = len(merged)
    diagnostics["captured_at"] = datetime.now().isoformat(timespec="seconds")
    try:
        with open(os.path.join(OUT_DIR, "iddaa_feed_diagnostics.json"), "w", encoding="utf-8") as f:
            json.dump(diagnostics, f, ensure_ascii=False, indent=2)
    except Exception as exc:
        print(f"[IDDAA TANILAMA YAZMA HATASI] {exc}")

    if debug_samples:
        try:
            with open(DEBUG_PATH, "w", encoding="utf-8") as f:
                json.dump(debug_samples, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    print(
        "[IDDAA FEED] "
        f"toplam={diagnostics['events_total']} "
        f"benzersiz={diagnostics['unique_events']} "
        f"kabul={diagnostics['accepted']} "
        f"futbol_disi={diagnostics['filtered_non_football']} "
        f"canli_disi={diagnostics['filtered_not_live']} "
        f"il_yok={diagnostics['live_flag_missing']} "
        f"sid_yok={diagnostics['sid_missing']} "
        f"id_yok={diagnostics['missing_id']} "
        f"il={diagnostics['il_values']} sid={diagnostics['sid_values']} "
        f"s={diagnostics['s_values']}"
    )

    # Başarısız/eksik feed sonucu mevcut maçları pasif işaretlememeli.
    if errors:
        raise RuntimeError(
            "İddaa verisi eksik veya erişilemedi: " + " | ".join(errors)
        )

    return list(merged.values())

# =========================================================
# ORANLAR
# =========================================================

def extract_iddaa_markets(raw):
    out = {}

    src = raw.get("markets") or raw.get("odds") or {}

    if isinstance(src, dict):
        for key in MARKETS:
            value = fmt_odd(src.get(key))

            if value:
                out[key] = value

    m_list = raw.get("m")

    if not isinstance(m_list, list):
        return out

    for mkt in m_list:

        if not isinstance(mkt, dict):
            continue

        try:
            st = int(mkt.get("st") or 0)
        except (TypeError, ValueError, OverflowError):
            # Bozuk market diğer 12 marketin parse edilmesini durdurmamalı.
            continue
        sov_raw = str(mkt.get("sov") or "").strip()
        sov = sov_raw.replace(".", ",")

        outcomes = (
            mkt.get("o")
            if isinstance(mkt.get("o"), list)
            else []
        )

        # SignalR currentOdds uses a different schema from the REST feed:
        # market key "k", outcome label "na", and price "o".
        # These keys were verified against captured live currentOdds frames.
        ws_market_key = str(mkt.get("k") or "").strip()
        if ws_market_key in ("4_1", "4_131", "4_14"):
            for outcome in outcomes:
                if not isinstance(outcome, dict):
                    continue
                odd = fmt_odd(
                    outcome.get("o")
                    if outcome.get("o") is not None
                    else outcome.get("odd")
                )
                if not odd:
                    continue
                name = re.sub(
                    r"\s+",
                    "",
                    str(
                        outcome.get("na")
                        if outcome.get("na") is not None
                        else outcome.get("n") or ""
                    ).strip().lower()
                )

                if ws_market_key == "4_1" and not sov_raw:
                    if name == "1":
                        out.setdefault("MS1", odd)
                    elif name in ("0", "x"):
                        out.setdefault("MSX", odd)
                    elif name == "2":
                        out.setdefault("MS2", odd)

                elif ws_market_key == "4_131" and not sov_raw:
                    if name in ("var", "kgvar", "evet"):
                        out.setdefault("KGV", odd)
                    elif name in ("yok", "kgyok", "hayır", "hayir"):
                        out.setdefault("KGY", odd)

                elif ws_market_key == "4_14":
                    ws_line = sov.replace(".", ",")
                    if ws_line not in ("0,5", "1,5", "2,5", "3,5"):
                        continue
                    if name in ("alt", "a"):
                        out.setdefault(f"{ws_line}A", odd)
                    elif name in ("üst", "ust", "ü", "u"):
                        out.setdefault(f"{ws_line}Ü", odd)

        if st == 4 and not sov_raw:

            for outcome in outcomes:

                if not isinstance(outcome, dict):
                    continue

                odd = fmt_odd(outcome.get("odd"))

                if not odd:
                    continue

                name = str(
                    outcome.get("n") or ""
                ).strip()

                if name == "1":
                    out.setdefault("MS1", odd)

                elif name in ("0", "X"):
                    out.setdefault("MSX", odd)

                elif name == "2":
                    out.setdefault("MS2", odd)

        elif st == 131:

            for outcome in outcomes:

                if not isinstance(outcome, dict):
                    continue

                odd = fmt_odd(outcome.get("odd"))

                if not odd:
                    continue

                name = re.sub(
                    r"\s+",
                    "",
                    str(outcome.get("n") or "").lower()
                )

                if name in ("var", "kgvar", "evet"):
                    out.setdefault("KGV", odd)

                elif name in ("yok", "kgyok", "hayır", "hayir"):
                    out.setdefault("KGY", odd)

        elif st == 14 and sov in (
            "0,5", "1,5", "2,5", "3,5"
        ):

            for outcome in outcomes:

                if not isinstance(outcome, dict):
                    continue

                odd = fmt_odd(outcome.get("odd"))

                if not odd:
                    continue

                name = re.sub(
                    r"\s+",
                    "",
                    str(outcome.get("n") or "").lower()
                )

                if "alt" in name or name == "a":
                    out.setdefault(f"{sov}A", odd)

                elif (
                    "üst" in name
                    or "ust" in name
                    or name == "ü"
                ):
                    out.setdefault(f"{sov}Ü", odd)

    return out


# =========================================================
# MATRİS / JSON KAYIT
# =========================================================

def _previous_minute_slot(row, minute_key):
    dk_map = row.get("dk") or {}
    current_order = _minute_sort_key(minute_key)
    earlier = [key for key in dk_map if _minute_sort_key(key) < current_order]
    if not earlier:
        return None, None
    previous_key = max(earlier, key=_minute_sort_key)
    return previous_key, dk_map.get(previous_key)


def _clear_current_minute_market_odds(slot):
    """Remove stale odds from the current minute before applying this poll."""
    for market in MARKETS:
        slot.pop(market, None)


def _append_minute_odds(slot, odds, captured_at):
    """Append only changed prices within the same minute while keeping the latest scalar odds."""
    history = slot.setdefault("_odds_history", {})
    changed = False
    for market, raw_value in (odds or {}).items():
        if market not in MARKETS:
            continue
        value = fmt_odd(raw_value)
        if not value:
            continue
        series = history.get(market)
        if not isinstance(series, list):
            series = []
            history[market] = series
        previous = series[-1].get("value") if series and isinstance(series[-1], dict) else (
            series[-1] if series else None
        )
        if previous != value:
            series.append({"value": value, "at": captured_at})
            changed = True
        slot[market] = value
    return changed


def _market_export_value(slot, market):
    """Return a minute's distinct observed prices as a readable Excel/CSV string."""
    history = (slot or {}).get("_odds_history") or {}
    series = history.get(market) or []
    values = []
    for item in series:
        value = item.get("value") if isinstance(item, dict) else item
        if value not in (None, "") and (not values or values[-1] != str(value)):
            values.append(str(value))
    if values:
        return " - ".join(values)
    return (slot or {}).get(market, "")


def _seed_minute_slot(row, minute_key, timestamp):
    dk_map = row.setdefault("dk", {})
    slot = dk_map.setdefault(minute_key, {"ts": timestamp})
    slot.setdefault("ts", timestamp)
    previous_key, previous = _previous_minute_slot(row, minute_key)

    if isinstance(previous, dict):
        for field in ["SK"] + MARKETS:
            value = previous.get(field)
            if value not in (None, ""):
                slot.setdefault(field, value)

        missing_keys = []
        previous_text = str(previous_key or "")
        current_text = str(minute_key)
        previous_parts = previous_text.split("+", 1)
        current_parts = current_text.split("+", 1)

        try:
            previous_base = int(previous_parts[0])
            current_base = int(current_parts[0])
            previous_extra = int(previous_parts[1]) if len(previous_parts) > 1 else 0
            current_extra = int(current_parts[1]) if len(current_parts) > 1 else 0

            if previous_base == current_base and current_extra > previous_extra + 1:
                if current_extra - previous_extra <= 10:
                    missing_keys = [
                        str(current_base) + "+" + str(value)
                        for value in range(previous_extra + 1, current_extra)
                    ]

            elif len(previous_parts) == 1 and len(current_parts) == 1:
                if 0 < current_base - previous_base <= 10:
                    missing_keys = [
                        str(value)
                        for value in range(previous_base + 1, current_base)
                    ]

            elif previous_base == current_base and len(previous_parts) == 1 and len(current_parts) > 1:
                if 0 < current_extra <= 10:
                    missing_keys = [
                        str(current_base) + "+" + str(value)
                        for value in range(1, current_extra)
                    ]
        except (TypeError, ValueError):
            missing_keys = []

        for missing_key in missing_keys:
            gap = dk_map.setdefault(missing_key, {"ts": timestamp})
            for field in ["SK"] + MARKETS:
                value = previous.get(field)
                if value not in (None, ""):
                    gap.setdefault(field, value)

    return slot


def _read_hourly_archive():
    if not os.path.exists(ARCHIVE_JSON_PATH):
        return {"format": "exor-hourly-archive-v1", "snapshots": []}
    with open(ARCHIVE_JSON_PATH, "r", encoding="utf-8") as f:
        archive = json.load(f)
    if not isinstance(archive, dict) or not isinstance(archive.get("snapshots"), list):
        raise ValueError("Saatlik JSON arşiv biçimi geçersiz.")
    return archive


def _write_hourly_archive(archive):
    tmp_path = ARCHIVE_JSON_PATH + ".tmp"
    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(archive, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp_path, ARCHIVE_JSON_PATH)


def migrate_hourly_backups_to_single_archive():
    global LAST_BACKUP_KEY, LAST_BACKUP_FILE

    archive = _read_hourly_archive()
    by_time = {
        item.get("captured_at"): item
        for item in archive["snapshots"]
        if isinstance(item, dict) and item.get("captured_at")
    }
    legacy_files = []
    for backup_time, path in find_hourly_json_backups():
        captured_at = backup_time.isoformat(timespec="minutes")
        legacy_files.append(path)
        if captured_at in by_time:
            continue
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        by_time[captured_at] = {
            "captured_at": captured_at,
            "rows": data.get("rows") or [],
            "poll_count": data.get("poll_count", 0),
        }

    archive["snapshots"] = [
        by_time[key] for key in sorted(by_time)
    ]
    if legacy_files or not os.path.exists(ARCHIVE_JSON_PATH):
        _write_hourly_archive(archive)

    for path in legacy_files:
        try:
            os.remove(path)
        except OSError:
            pass

    if archive["snapshots"]:
        latest = archive["snapshots"][-1].get("captured_at", "")
        try:
            latest_dt = datetime.fromisoformat(latest)
            LAST_BACKUP_KEY = latest_dt.strftime("%Y%m%d_%H")
            LAST_BACKUP_FILE = ARCHIVE_JSON_PATH
        except ValueError:
            pass


def save_hourly_json_backup_locked():
    global LAST_BACKUP_KEY, LAST_BACKUP_FILE

    if not os.path.exists(JSON_PATH):
        return

    now = datetime.now()
    hour_key = now.strftime("%Y%m%d_%H")
    if hour_key == LAST_BACKUP_KEY:
        return

    try:
        with open(JSON_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        archive = _read_hourly_archive()
        captured_at = now.strftime("%Y-%m-%dT%H:00")
        snapshots = archive["snapshots"]
        existing = next(
            (item for item in snapshots if item.get("captured_at") == captured_at),
            None,
        )
        snapshot = {
            "captured_at": captured_at,
            "rows": data.get("rows") or [],
            "poll_count": data.get("poll_count", 0),
        }
        if existing is None:
            snapshots.append(snapshot)
        else:
            existing.update(snapshot)
        snapshots.sort(key=lambda item: item.get("captured_at", ""))
        _write_hourly_archive(archive)

        LAST_BACKUP_KEY = hour_key
        LAST_BACKUP_FILE = ARCHIVE_JSON_PATH
    except Exception as exc:
        print(f"[JSON ARSIV HATA] {exc}")


def save_json_locked():
    payload = {
        "updated_at": datetime.now().isoformat(timespec="seconds"),
        "poll_count": POLL_COUNT,
        "markets": MARKETS,
        "dk_cols": DK_COLS,
        "minute_keys": FIXED_MINUTE_KEYS,
        "rows": list(MATRIX.values()),
    }

    tmp_path = JSON_PATH + ".tmp"

    with open(tmp_path, "w", encoding="utf-8") as f:
        json.dump(
            payload,
            f,
            ensure_ascii=False,
            separators=(",", ":")
        )

    os.replace(tmp_path, JSON_PATH)
    save_hourly_json_backup_locked()


def load_existing_json_locked():
    if not os.path.exists(JSON_PATH):
        return

    try:
        with open(JSON_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        for row in data.get("rows") or []:

            key = (
                f"{row.get('date')}|{row.get('time')}|"
                f"{row.get('home')}|{row.get('away')}"
            )

            row["active"] = False
            if row.get("status") == "ended" and row.get("event_id"):
                FINISHED_EVENT_IDS.add(str(row.get("event_id")))
            row.setdefault("snapshots", [])
            legacy_dk = row.setdefault("dk", {})
            rebuilt = {}

            for snap in row.get("snapshots") or []:
                if not isinstance(snap, dict):
                    continue
                minute_key = _normalize_minute(snap.get("minute"))
                if minute_key is None:
                    continue
                target = rebuilt.setdefault(minute_key, {"ts": str(snap.get("ts") or "")[:5]})
                score = snap.get("score")
                if score not in (None, ""):
                    target["SK"] = score
                odds = snap.get("odds") if isinstance(snap.get("odds"), dict) else {}
                for market, value in odds.items():
                    if market in MARKETS and value not in (None, ""):
                        target[market] = value

            for old_slot in legacy_dk.values():
                if not isinstance(old_slot, dict):
                    continue
                minute_key = _normalize_minute(old_slot.get("MIN"))
                if minute_key is None:
                    continue
                target = rebuilt.setdefault(minute_key, {"ts": str(old_slot.get("ts") or "")[:5]})
                for field in ["SK"] + MARKETS:
                    value = old_slot.get(field)
                    if value not in (None, ""):
                        target[field] = value
                target["MIN"] = _minute_display(minute_key)

            row["dk"] = rebuilt
            current_minute = _normalize_minute(row.get("minute"))
            if current_minute is not None:
                row["minute"] = current_minute
            MATRIX[key] = row

        _restore_finished_events_from_ws_log_locked()

    except Exception as exc:
        print(f"[JSON YÜKLEME HATASI] {exc}")


def _restore_finished_events_from_ws_log_locked():
    """Replay terminal currentScore markers captured before terminal handling existed."""
    if not os.path.exists(WS_LOG_PATH):
        return 0

    restored = set()
    try:
        with open(WS_LOG_PATH, "r", encoding="utf-8") as f:
            for line in f:
                try:
                    record = json.loads(line)
                except (ValueError, TypeError):
                    continue
                raw = record.get("raw") if isinstance(record, dict) else None
                if not raw:
                    continue
                restored.update(_find_finished_event_ids(raw))
    except OSError as exc:
        print(f"[WS TERMINAL RECOVERY HATA] {exc}")
        return 0

    changed = 0
    for event_id in restored:
        matched = False
        for row in MATRIX.values():
            if str(row.get("event_id") or "") != event_id:
                continue
            matched = True
            if (
                row.get("status") != "ended"
                or row.get("active") is not False
                or row.get("minute_source") != "none"
            ):
                row["status"] = "ended"
                row["active"] = False
                row["minute_source"] = "none"
                row["missing_polls"] = 0
                changed += 1
        if matched:
            FINISHED_EVENT_IDS.add(event_id)

    if changed:
        save_json_locked()
        print(f"[WS] Geçmiş terminal durumları geri yüklendi: {changed} maç")
    return changed


def load_ws_state_locked():
    global WS_MINUTES

    if not os.path.exists(WS_STATE_PATH):
        return

    try:
        with open(WS_STATE_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)

        if isinstance(data, dict):
            WS_MINUTES = {
                str(event_id): value
                for event_id, value in data.items()
                if (
                    isinstance(value, dict)
                    and value.get("minute") is not None
                    and str(event_id) not in FINISHED_EVENT_IDS
                )
            }

        print(
            f"[WS] Önceki dakika kayıtları yüklendi: "
            f"{len(WS_MINUTES)}"
        )

    except Exception as exc:
        print(f"[WS STATE HATA] {exc}")


def _resolve_match_key(event_id, sportradar_match_id, date, time_s, home, away):
    """Resolve one canonical matrix row; refuse contradictory provider identities."""
    event_id = str(event_id or "").strip()
    sportradar_match_id = str(sportradar_match_id or "").strip()
    event_keys = [
        key for key, row in MATRIX.items()
        if event_id and str(row.get("event_id") or "").strip() == event_id
    ]
    provider_keys = [
        key for key, row in MATRIX.items()
        if sportradar_match_id
        and str(row.get("sportradar_match_id") or "").strip() == sportradar_match_id
    ]

    if len(event_keys) > 1 or len(provider_keys) > 1:
        print(
            "[MATCH ID ÇAKIŞMA] Bir kimlik birden fazla satıra bağlı; "
            f"event_id={event_id or '-'} sportradar_match_id={sportradar_match_id or '-'}"
        )
        return None
    if event_keys and provider_keys and event_keys[0] != provider_keys[0]:
        print(
            "[MATCH ID ÇAKIŞMA] İddaa ve Sportradar kimlikleri farklı maç satırlarına bağlı; "
            f"event_id={event_id} sportradar_match_id={sportradar_match_id}"
        )
        return None
    if event_keys:
        return event_keys[0]
    if provider_keys:
        return provider_keys[0]
    return event_id or sportradar_match_id or f"{date}|{time_s}|{home}|{away}"


def _guard_minute_rollback(previous, candidate, event_id):
    """Reject backward clock jumps while preserving stoppage/extra-time ordering."""
    previous_key = _normalize_minute(previous)
    candidate_key = _normalize_minute(candidate)
    if previous_key is None or candidate_key is None:
        return candidate_key, False
    if _minute_sort_key(candidate_key) < _minute_sort_key(previous_key):
        print(
            "[DAKİKA ANOMALİ] Geriye sıçrama reddedildi; "
            f"event_id={event_id or '-'} önceki={previous_key} gelen={candidate_key}"
        )
        return previous_key, True
    return candidate_key, False


def ingest(events, source_label="iddaa"):
    global LAST_LOG, POLL_COUNT

    cnt = 0
    skipped = 0
    goal_events = 0
    alarm_hits = 0
    seen_keys = set()
    snapshot_keys = set()

    now_hhmm = datetime.now().strftime("%H:%M")
    now_hms = datetime.now().strftime("%H:%M:%S")
    now_iso = datetime.now().isoformat(timespec="seconds")

    with LOCK:
        POLL_COUNT += 1
        seq = POLL_COUNT

        for event in events:

            if not isinstance(event, dict):
                continue

            home = str(
                event.get("home") or event.get("hn") or ""
            ).strip()

            away = str(
                event.get("away") or event.get("an") or ""
            ).strip()

            if not home or not away:
                continue

            date = str(
                event.get("date")
                or datetime.now().strftime("%Y-%m-%d")
            )

            time_s = str(event.get("time") or "00:00")
            league = str(
                event.get("league") or event.get("ci") or "Diğer Lig"
            )

            event_id = str(event.get("event_id") or event.get("id") or "").strip()
            sportradar_match_id = str(event.get("sportradar_match_id") or "").strip()
            # Deterministic ID resolution; contradictory IDs are isolated and logged.
            key = _resolve_match_key(
                event_id, sportradar_match_id, date, time_s, home, away
            )
            if key is None:
                skipped += 1
                continue
            seen_keys.add(key)

            row = MATRIX.setdefault(
                key,
                {
                    "date": date,
                    "time": time_s,
                    "league": league,
                    "home": home,
                    "away": away,
                    "event_id": event_id,
                    "sportradar_match_id": str(event.get("sportradar_match_id") or "").strip(),
                    "last_dk": 0,
                    "last_poll": 0,
                    "last_score": "",
                    "missing_polls": 0,
                    "active": True,
                    "dk": {},
                    "snapshots": [],
                },
            )

            if row.get("status") != "ended":
                row["active"] = True
                row["missing_polls"] = 0

            if event_id and (
                event_id in FINISHED_EVENT_IDS or row.get("status") == "ended"
            ):
                row["active"] = False
                row["status"] = "ended"
                skipped += 1
                continue

            if event_id:
                row["event_id"] = event_id
            sportradar_match_id = str(event.get("sportradar_match_id") or "").strip()
            if sportradar_match_id:
                row["sportradar_match_id"] = sportradar_match_id

            ws_minute = None  # Dakika bu tek polling girişinden; ayrı WS hattı kullanılmaz.
            rest_minute = _extract_live_minute(event)
            if ws_minute is not None:
                minute = ws_minute
                minute_source = "websocket"
            elif rest_minute is not None:
                minute = rest_minute
                minute_source = "rest"
            elif row.get("minute") is not None:
                minute = row.get("minute")
                minute_source = "carried"
            else:
                minute = None
                minute_source = "none"

            row["minute_source"] = minute_source
            minute_key, minute_rollback = _guard_minute_rollback(
                row.get("minute"), minute, event_id
            )
            if minute_rollback:
                minute_source = "carried"
                row["minute_source"] = minute_source
            row["minute"] = minute_key

            # Dakika henüz gelmemiş olsa da canlı etkinlik ve oranları kaybetme.
            # Bilinmeyen dakika için sahte DK0 üretme; snapshot SQLite'a boş
            # minute_key ile yazılır ve Excel'de ayrı oran geçmişi sayfasında görünür.
            if minute_key is not None:
                slot = _seed_minute_slot(row, minute_key, now_hhmm)
                _clear_current_minute_market_odds(slot)
                slot["MIN"] = _minute_display(minute_key)
            else:
                slot = {"ts": now_hhmm, "MIN": "", "_odds_history": {}}

            score = _extract_live_score(event)

            goal_changed = bool(
                score and row.get("last_score") and row["last_score"] != score
            )
            if goal_changed:
                goal_events += 1

            if score:
                row["last_score"] = score
                slot["SK"] = score

            elif row.get("last_score"):
                slot.setdefault("SK", row["last_score"])

            parsed = extract_iddaa_markets(event)

            # Tek veri girişinin her başarılı turunda yalnız değişen fiyatı
            # aynı dakika hücresinin geçmişine ekle; son fiyat da slotta kalır.
            _append_minute_odds(slot, parsed, now_iso)

            row["snapshots"].append({
                "slot": f"DK{minute_key}" if minute_key is not None else "",
                "ts": now_hms,
                "score": row.get("last_score", ""),
                "minute": row.get("minute"),
                "odds": dict(parsed),
            })
            snapshot_keys.add(key)

            if len(row["snapshots"]) > 240:
                del row["snapshots"][:-240]

            # Mock veri yalnızca arayüz/test amaçlıdır; gerçek alarm üretmez
            # ve hiçbir koşulda üretim alarm geçmişine yazılmaz.
            alarm_source = "test" if source_label == "mock" else "rest"
            hits = evaluate_alarms_locked(
                row, slot, source=alarm_source, goal_changed=goal_changed
            )
            alarm_hits += len(hits)

            cnt += 1

        ended_now = 0

        # Yalnızca varsayılan İddaa uç noktalarının tam ve boş olmayan
        # başarılı poll sonucu eksik maçlar için yokluk sayılır. Özel URL,
        # mock, entegrasyon ve boş poll sonuçları bu sayacı ilerletmez.
        if source_label == "iddaa" and seen_keys:
            for key, row in MATRIX.items():
                if key in seen_keys or not row.get("active"):
                    continue

                try:
                    missing_polls = int(row.get("missing_polls") or 0) + 1
                except (TypeError, ValueError):
                    missing_polls = 1
                row["missing_polls"] = missing_polls

                if missing_polls >= MISSING_POLLS_TO_END:
                    row["active"] = False
                    ended_now += 1

        save_json_locked()

        # SQLite'a yansıt
        if HAS_DB:
            conn = _db_conn()
            if conn is not None:
                try:
                    conn.execute("BEGIN")
                    for key, row in MATRIX.items():
                        mid = _db_sync_match(conn, row, now_iso)
                        if mid is None:
                            continue
                        # Yalnızca bu poll turunda gerçekten güncellenen
                        # maçın snapshot'ını yaz; eski maçların son kaydını
                        # her turda tekrar çoğaltma.
                        if key in snapshot_keys:
                            snaps = row.get("snapshots") or []
                            if snaps:
                                last_snap = snaps[-1]
                                if isinstance(last_snap, dict):
                                    dbmod.insert_snapshot(
                                        conn,
                                        mid,
                                        now_iso,
                                        last_snap.get("minute", ""),
                                        last_snap.get("score", ""),
                                        last_snap.get("odds", {}),
                                    )
                    if seen_keys:
                        active_keys = {
                            f"{row.get('date','')}|{row.get('time','')}|{row.get('home','')}|{row.get('away','')}"
                            for row in MATRIX.values() if row.get("active")
                        }
                        _db_mark_inactive(conn, active_keys, now_iso)
                    conn.execute("COMMIT")
                except Exception as exc:
                    try:
                        conn.execute("ROLLBACK")
                    except Exception:
                        pass
                    print(f"[DB INGEST HATA] {exc}")

        backup_note = (
            f" · Yedek: {os.path.basename(LAST_BACKUP_FILE)}"
            if LAST_BACKUP_FILE else ""
        )

        goal_note = (
            f" · Gol değişimi: {goal_events}"
            if goal_events else ""
        )

        skipped_note = (
            f" · Atlandı: {skipped}"
            if skipped else ""
        )

        alarm_note = (
            f" · Alarm: {alarm_hits}"
            if alarm_hits else ""
        )

        ws_count = len(WS_MINUTES)

        LAST_LOG = (
            f"{datetime.now().strftime('%H:%M:%S')} "
            f"[{source_label}] · Çekim:{seq} · "
            f"{cnt} canlı maç · Yeni biten: {ended_now}"
            f"{goal_note}{skipped_note}{alarm_note} · WS dakika kaydı: {ws_count} · "
            f"JSON: {JSON_PATH}{backup_note}"
        )

        try:
            BUS.publish("state", json.loads(state_payload_locked()))
        except Exception:
            pass


# =========================================================
# VERİ ÇEKME / MOCK
# =========================================================

def _build_mock_events():
    global MOCK_DK


    dk = MOCK_DK
    MOCK_DK += 1

    fmt = lambda value: f"{value:.2f}".replace(".", ",")

    score = (
        "0-0" if dk == 1
        else ("1-0" if dk == 2 else "1-1")
    )

    minute = dk * 5

    base_rows = [
        (
            "2026-12-19", "17:00",
            "İtalya · Serie A",
            "Sassuolo", "Parma", 3.25
        ),
        (
            "2026-12-19", "17:00",
            "İtalya · Serie B",
            "Benevento", "Pisa", 1.28
        ),
        (
            "2026-12-19", "17:00",
            "İtalya · Serie B",
            "Carrarese", "Avellino", 1.18
        ),
    ]

    if dk % 3 == 0:
        base_rows = base_rows[:2]

    events = [
        {
            "date": date,
            "time": time_s,
            "league": league,
            "home": home,
            "away": away,
            "sc": {"score": score},
            "minute": minute,
            "markets": {
                "MS1": fmt(base),
                "MSX": fmt(3.35),
                "MS2": fmt(4.1),
                "KGV": fmt(1.72),
                "KGY": fmt(2.02),
                "2,5A": fmt(1.88),
                "2,5Ü": fmt(1.88),
            },
        }
        for date, time_s, league, home, away, base in base_rows
    ]

    return events

def fetch_once(mode, url):
    return ingestion_pipeline.fetch_once(mode, url, fetch_live=fetch_iddaa_live, ingest=ingest, mock_events=_build_mock_events)

def _poll_error(exc):
    global LAST_LOG
    with LOCK:
        LAST_LOG = f"{datetime.now().strftime('%H:%M:%S')} · Hata: {exc}"

def poll_loop(mode, url, interval):
    return ingestion_pipeline.poll_loop(POLL_STOP, mode, url, interval, fetch_once, _poll_error)

def start_polling(mode, url, interval):
    """Start one polling worker; do not revive a worker that is still stopping."""
    global POLL_THREAD
    with POLL_CONTROL_LOCK:
        if POLL_THREAD is not None and POLL_THREAD.is_alive():
            return False
        POLL_STOP.clear()
        POLL_THREAD = threading.Thread(target=poll_loop, args=(mode, url, interval), daemon=True)
        POLL_THREAD.start()
        return True

# =========================================================
# CSV DIŞA AKTARIM
# =========================================================

def _csv_escape(value):
    text = str(value if value is not None else "")
    if any(ch in text for ch in (",", '"', "\n", "\r")):
        return '"' + text.replace('"', '""') + '"'
    return text


def _row_has_goal_change(row):
    dk_map = row.get("dk") or {}
    score_values = []

    def minute_order(value):
        raw = str(value)
        if raw == "PEN.":
            return (999999, 0)
        match = re.match(r"^(\d+)(?:\+(\d+))?$", raw)
        return (int(match.group(1)), int(match.group(2) or 0)) if match else (999998, 0)

    for minute_key in sorted(dk_map, key=minute_order):
        slot = dk_map.get(minute_key) or {}
        score = slot.get("SK") if isinstance(slot, dict) else None
        if score:
            score_values.append(str(score))
    return len(set(score_values)) > 1


def csv_filter_query_header(query):
    """Echo the exact trimmed search term so the client can verify its export."""
    return quote(str(query or "").strip(), safe="")


def filter_matrix_rows(rows, query="", hide_ended=True, only_goal=False):
    needle = str(query or "").strip().casefold()
    filtered = []
    for row in rows:
        if hide_ended and not row.get("active"):
            continue
        if only_goal and not _row_has_goal_change(row):
            continue
        if needle:
            searchable = " ".join(str(row.get(key) or "") for key in ("league", "home", "away"))
            if needle not in searchable.casefold():
                continue
        filtered.append(row)
    return filtered


def export_matrix_csv(rows):
    cols = [col for col in DK_COLS if col != "MIN"]
    header = ["Tarih", "Saat", "Lig", "Ev", "Dep", "Son_Skor", "DK"]
    for minute_key in FIXED_MINUTE_KEYS:
        label = "PEN." if minute_key == "PEN." else f"DK{minute_key}"
        for market in cols:
            header.append(f"{label}_{market}")

    lines = [",".join(_csv_escape(h) for h in header)]

    for row in rows:
        dk_map = row.get("dk") or {}
        current_minute_key = _normalize_minute(row.get("minute"))
        minute_display = ""
        if current_minute_key is not None:
            slot = dk_map.get(current_minute_key)
            if isinstance(slot, dict) and slot.get("MIN"):
                minute_display = slot.get("MIN")
            else:
                minute_display = _minute_display(current_minute_key)
        else:
            minute_display = _minute_display(row.get("minute"))

        values = [
            _excel_date_display(row.get("date")),
            row.get("time", ""),
            row.get("league", ""),
            row.get("home", ""),
            row.get("away", ""),
            row.get("last_score", ""),
            minute_display,
        ]

        for minute_key in FIXED_MINUTE_KEYS:
            slot = dk_map.get(minute_key, {})
            for market in cols:
                raw = _market_export_value(slot, market)
                values.append(raw if raw not in (None, "") else "")

        lines.append(",".join(_csv_escape(v) for v in values))

    return ("\ufeff" + "\n".join(lines) + "\n").encode("utf-8")


# =========================================================
# XLSX DIŞA AKTARIM
# =========================================================

def _excel_date_display(value):
    if value in (None, ""):
        return value
    raw = str(value).strip()
    for date_format in ("%Y-%m-%d", "%d.%m.%Y"):
        try:
            return datetime.strptime(raw, date_format).strftime("%d.%m.%Y")
        except ValueError:
            continue
    return raw


def _minute_slot_time_display(slot):
    """Return the capture time shown beneath each minute-group header."""
    raw = str((slot or {}).get("ts") or "").strip()
    if not raw:
        return ""
    if "T" in raw:
        raw = raw.rsplit("T", 1)[-1]
    return raw[:5] if re.match(r"^\d{2}:\d{2}", raw) else raw


def _write_matrix_sheet(ws, rows):
    cols = [col for col in DK_COLS if col != "MIN"]
    minute_keys = FIXED_MINUTE_KEYS

    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=7)
    ws.cell(1, 1, "Maç").alignment = Alignment(horizontal="center")

    headers = ["Tarih", "Saat", "Lig", "Ev", "Dep", "Skor", "DK"]
    for idx, header in enumerate(headers, 1):
        ws.cell(2, idx, header).font = Font(bold=True)

    col = 8
    group_fill = PatternFill("solid", fgColor="D9E1F2")
    time_fill = PatternFill("solid", fgColor="E9EEF5")
    for minute_key in minute_keys:
        ws.merge_cells(
            start_row=1, start_column=col,
            end_row=1, end_column=col + len(cols) - 1
        )
        label = "PEN." if minute_key == "PEN." else f"DK{minute_key}"
        cell = ws.cell(1, col, label)
        cell.font = Font(bold=True)
        cell.alignment = Alignment(horizontal="center")
        cell.fill = group_fill
        for market in cols:
            ws.cell(2, col, market).font = Font(bold=True)
            col += 1

    # The timestamp row is shared by the matrix: use the first row's
    # per-minute capture times and repeat each time across that minute group.
    timestamp_source = (rows[0].get("dk") or {}) if rows else {}
    col = 8
    for minute_key in minute_keys:
        timestamp = _minute_slot_time_display(timestamp_source.get(minute_key))
        for market in cols:
            time_cell = ws.cell(3, col, timestamp)
            time_cell.fill = time_fill
            time_cell.font = Font(italic=True, color="64748B")
            time_cell.alignment = Alignment(horizontal="center")
            col += 1

    row_idx = 4
    for row in rows:
        dk_map = row.get("dk") or {}
        minute_display = ""
        current_minute_key = _normalize_minute(row.get("minute"))
        if current_minute_key is not None:
            slot = dk_map.get(current_minute_key)
            if isinstance(slot, dict) and slot.get("MIN"):
                minute_display = slot.get("MIN")
            else:
                minute_display = _minute_display(current_minute_key)
        else:
            minute_display = _minute_display(row.get("minute"))

        values = [
            _excel_date_display(row.get("date")), row.get("time"), row.get("league"),
            row.get("home"), row.get("away"), row.get("last_score", ""),
            minute_display,
        ]
        for idx, value in enumerate(values, 1):
            ws.cell(row_idx, idx, value)

        col = 8
        for minute_key in minute_keys:
            slot = dk_map.get(minute_key, {})
            for market in cols:
                raw = (
                    slot.get(market, "")
                    if market == "SK"
                    else _market_export_value(slot, market)
                )
                if raw not in (None, ""):
                    if market == "SK":
                        ws.cell(row_idx, col, str(raw))
                    else:
                        try:
                            cell = ws.cell(
                                row_idx, col,
                                float(str(raw).replace(",", "."))
                            )
                            cell.number_format = "0.00"
                        except (ValueError, TypeError):
                            # Multiple prices in one minute are intentionally text.
                            ws.cell(row_idx, col, str(raw))
                col += 1
        row_idx += 1

    ws.freeze_panes = "H4"
    ws.auto_filter.ref = ws.dimensions
    widths = {"A": 13, "B": 10, "C": 27, "D": 24, "E": 24, "F": 12, "G": 10}
    for column, width in widths.items():
        ws.column_dimensions[column].width = width


def export_json_to_xlsx(json_path=JSON_PATH, xlsx_path=XLSX_PATH):
    if not HAS_XLSX:
        raise RuntimeError("openpyxl kurulu degil.")
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
    rows = data.get("rows") or []
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Canli_DK"
    _write_matrix_sheet(ws, rows)

    # SQLite tam geçmişin kaynağıdır; JSON'daki son 240 snapshot sınırına
    # takılmadan bütün oran gözlemlerini dışa aktar.
    history = wb.create_sheet("Oran_Gecmisi")
    history_headers = [
        "Tarih", "Saat", "Lig", "Ev", "Dep", "Dakika", "Skor",
        "Yakalama_Zamani", *MARKETS,
    ]
    history.append(history_headers)
    history_rows = []
    if HAS_DB and json_path == JSON_PATH:
        try:
            conn = _db_conn()
            if conn is not None:
                db_rows = conn.execute(
                    """
                    SELECT m.date, m.time, m.league, m.home, m.away,
                           o.minute_key, o.score, o.captured_at, o.odds_json
                    FROM odds_snapshots AS o
                    JOIN matches AS m ON m.id=o.match_id
                    ORDER BY o.captured_at, o.id
                    """
                ).fetchall()
                for item in db_rows:
                    try:
                        odds = json.loads(item["odds_json"] or "{}")
                    except (TypeError, ValueError):
                        odds = {}
                    history_rows.append([
                        item["date"], item["time"], item["league"],
                        item["home"], item["away"], item["minute_key"] or "",
                        item["score"] or "", item["captured_at"],
                        *[odds.get(market, "") for market in MARKETS],
                    ])
        except Exception as exc:
            print(f"[EXCEL DB GEÇMİŞ HATA] {type(exc).__name__}: {exc}")

    # DB henüz yoksa (ör. izole test veya eski JSON dışa aktarımı) bellekteki
    # snapshot listesi yedek kaynak olarak kullanılır.
    if not history_rows:
        for row in rows:
            for snapshot in row.get("snapshots") or []:
                if not isinstance(snapshot, dict):
                    continue
                odds = snapshot.get("odds") or {}
                history_rows.append([
                    row.get("date", ""),
                    row.get("time", ""),
                    row.get("league", ""),
                    row.get("home", ""),
                    row.get("away", ""),
                    snapshot.get("minute") or "",
                    snapshot.get("score") or "",
                    snapshot.get("ts") or "",
                    *[odds.get(market, "") for market in MARKETS],
                ])
    for history_row in history_rows:
        history.append(history_row)
    history.freeze_panes = "A2"
    history.auto_filter.ref = history.dimensions
    for cell in history[1]:
        cell.font = Font(bold=True)
    for column_cells in history.columns:
        letter = column_cells[0].column_letter
        history.column_dimensions[letter].width = min(
            28, max(12, max((len(str(cell.value or "")) for cell in column_cells[:200]), default=12) + 2)
        )

    wb.save(xlsx_path)
    try:
        wb.close()
    except Exception:
        pass
    print(
        f"Tamam: {len(rows)} maç, {len(FIXED_MINUTE_KEYS)} dakika grubu, "
        f"{history.max_row - 1} oran snapshot -> {xlsx_path}"
    )
    return xlsx_path


HOURLY_BACKUP_RE = re.compile(
    r"^exor-dk-matris_(\d{8})_(\d{2})00\.json$"
)


def find_hourly_json_backups(start_datetime=None, end_datetime=None):
    if start_datetime and end_datetime and start_datetime > end_datetime:
        raise ValueError("Başlangıç tarihi/saat bitişten sonra olamaz.")

    matches = []
    for filename in os.listdir(OUT_DIR):
        match = HOURLY_BACKUP_RE.match(filename)
        if not match:
            continue
        try:
            backup_time = datetime.strptime(
                match.group(1) + match.group(2), "%Y%m%d%H"
            )
        except ValueError:
            continue
        if start_datetime and backup_time < start_datetime:
            continue
        if end_datetime and backup_time > end_datetime:
            continue
        matches.append((backup_time, os.path.join(OUT_DIR, filename)))

    return sorted(matches, key=lambda item: item[0])


def export_hourly_backups_to_xlsx(
    xlsx_path, start_datetime=None, end_datetime=None
):
    if not HAS_XLSX:
        raise RuntimeError("openpyxl kurulu degil.")

    if not os.path.exists(ARCHIVE_JSON_PATH):
        migrate_hourly_backups_to_single_archive()
    if not os.path.exists(ARCHIVE_JSON_PATH):
        raise FileNotFoundError("Saatlik JSON arşivi henüz oluşturulmadı.")

    with open(ARCHIVE_JSON_PATH, "r", encoding="utf-8") as f:
        archive = json.load(f)

    snapshots = []
    for snapshot in archive.get("snapshots") or []:
        try:
            captured_at = datetime.fromisoformat(snapshot.get("captured_at", ""))
        except (TypeError, ValueError):
            continue
        snapshots.append((captured_at, snapshot))

    if not snapshots:
        raise FileNotFoundError("Saatlik JSON arşivinde kayıt bulunamadı.")

    merged_rows = {}
    for _backup_time, snapshot in sorted(snapshots, key=lambda item: item[0]):
        for source_row in snapshot.get("rows") or []:
            row = dict(source_row)
            match_key = (
                str(row.get("date") or "").strip(),
                str(row.get("time") or "").strip(),
                str(row.get("home") or "").strip(),
                str(row.get("away") or "").strip(),
            )

            if match_key not in merged_rows:
                row["dk"] = {
                    str(minute): dict(slot or {})
                    for minute, slot in (row.get("dk") or {}).items()
                }
                merged_rows[match_key] = row
                continue

            current = merged_rows[match_key]
            merged_dk = current.setdefault("dk", {})
            for minute, slot in (row.get("dk") or {}).items():
                merged_dk.setdefault(str(minute), {}).update(slot or {})

            current.update({key: value for key, value in row.items() if key != "dk"})

    def match_datetime(row):
        date_value = str(row.get("date") or "").strip()
        time_value = str(row.get("time") or "").strip()
        if not date_value or not time_value:
            return None
        parsed_date = None
        for date_format in ("%Y-%m-%d", "%d.%m.%Y"):
            try:
                parsed_date = datetime.strptime(date_value, date_format).date()
                break
            except ValueError:
                continue
        if parsed_date is None:
            return None
        parsed_time = None
        for time_format in ("%H:%M", "%H:%M:%S"):
            try:
                parsed_time = datetime.strptime(time_value, time_format).time()
                break
            except ValueError:
                continue
        if parsed_time is None:
            return None
        return datetime.combine(parsed_date, parsed_time)

    rows = []
    for row in merged_rows.values():
        kickoff = match_datetime(row)
        if kickoff is None:
            continue
        if start_datetime and kickoff < start_datetime:
            continue
        if end_datetime and kickoff > end_datetime:
            continue
        rows.append(row)

    if not rows:
        raise FileNotFoundError("Seçilen tarih/saat aralığında maç bulunamadı.")

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Saatlik_Arsiv"
    _write_matrix_sheet(ws, rows)

    wb.save(xlsx_path)
    try:
        wb.close()
    except Exception:
        pass
    return xlsx_path, len(snapshots), len(rows)


# =========================================================
# HTTP API
# =========================================================

def state_payload_locked():
    running = bool(
        POLL_THREAD
        and POLL_THREAD.is_alive()
        and not POLL_STOP.is_set()
    )

    ws_running = bool(
        WS_THREAD
        and WS_THREAD.is_alive()
        and not WS_STOP.is_set()
    )
    ws_status = _ws_status_snapshot()
    minute_diagnostics = _minute_diagnostics_locked()

    return json.dumps(
        {
            "minute_keys": FIXED_MINUTE_KEYS,
            "rows": list(MATRIX.values()),
            "minute_diagnostics": minute_diagnostics,
            "log": LAST_LOG,
            "running": running,
            "ws_running": ws_running,
            "ws_status": ws_status,
            "ws_minutes": len(WS_MINUTES),
            "alarms": ALARMS,
        },
        ensure_ascii=False,
    )


def stats_payload():
    """İstatistik sayfası için tüm veriyi döndür."""
    if not HAS_DB:
        return {"error": "SQLite katmanı yüklü değil."}

    conn = _db_conn()
    if conn is None:
        return {"error": "SQLite bağlantısı kurulamadı."}

    try:
        summary = dbmod.stats_summary(conn)
        movement = dbmod.stats_odds_movement(conn, minutes=60, limit=20)
        alarms = dbmod.stats_alarms_recent(conn, limit=50)
        histogram = dbmod.stats_minute_histogram(conn)
    except Exception as exc:
        return {"error": f"İstatistik hatası: {exc}"}

    return {
        "summary": summary,
        "odds_movement": movement,
        "alarms_recent": alarms,
        "minute_histogram": histogram,
    }


from api import create_handler
Handler = create_handler(globals())

# =========================================================
# BAŞLAT
# =========================================================

if __name__ == "__main__":

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--xlsx",
        nargs="?",
        const=XLSX_PATH,
        help="Mevcut JSON'u XLSX dosyasına çevir"
    )

    parser.add_argument(
        "--json",
        dest="src_json",
        default=JSON_PATH,
        help="Kaynak JSON yolu"
    )

    parser.add_argument(
        "--ws-headless",
        choices=("0", "1"),
        default=None,
        help="Playwright tarayıcı headless modu (0=görünür, 1=gizli)"
    )

    parser.add_argument(
        "--csv",
        nargs="?",
        const="exor-dk-matris.csv",
        help="Mevcut JSON'u CSV dosyasına çevir"
    )

    args = parser.parse_args()

    if args.ws_headless is not None:
        WS_HEADLESS = args.ws_headless == "1"

    if args.csv:

        with open(JSON_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        csv_bytes = export_matrix_csv(data.get("rows") or [])
        csv_path = args.csv if args.csv != "exor-dk-matris.csv" else os.path.join(OUT_DIR, args.csv)
        with open(csv_path, "wb") as f:
            f.write(csv_bytes)
        print(f"CSV yazıldı: {csv_path}")
        raise SystemExit(0)

    if args.xlsx:

        export_json_to_xlsx(
            args.src_json,
            args.xlsx
        )

    else:

        with LOCK:
            migrate_hourly_backups_to_single_archive()
            load_existing_json_locked()
            load_ws_state_locked()
            load_alarms_locked()

            # SQLite init + migration (ilk açılışta JSON'dan yazar)
            if HAS_DB:
                try:
                    conn = dbmod.init_db(DB_PATH)
                    migrated, count = dbmod.migrate_from_json(conn, JSON_PATH)
                    recovered_finished = dbmod.mark_finished_event_ids(
                        conn, FINISHED_EVENT_IDS
                    )
                    if recovered_finished:
                        print(
                            f"[DB] WebSocket terminal kayıtlarından tamamlandı durumu geri yüklendi: "
                            f"{recovered_finished} maç"
                        )
                    if migrated:
                        print(
                            f"[DB] JSON'dan SQLite'a migration tamamlandı: "
                            f"{count} maç"
                        )
                    else:
                        print(f"[DB] SQLite hazır: {DB_PATH}")
                except Exception as exc:
                    print(f"[DB INIT HATA] {exc}")

        print("=" * 60)
        print("EXOR | CANORAN")
        print(f"Arayüz: http://{HOST}:{PORT}")
        print(f"İstatistik: http://{HOST}:{PORT}/stats")
        print(f"Kayıt klasörü: {OUT_DIR}")
        print(f"JSON: {JSON_PATH}")
        print(f"Excel: {XLSX_PATH}")
        print(f"SQLite: {DB_PATH}")
        print(f"Alarm dosyası: {ALARMS_PATH}")
        print(f"WS headless: {WS_HEADLESS}")
        print(f"WS log limiti: {WS_LOG_MAX_MB} MB × {WS_LOG_KEEP_BACKUPS} yedek")
        print("=" * 60)

        if not HAS_PLAYWRIGHT:
            print(
                "[UYARI] Playwright kurulu değil. "
                "WS dakika yakalama çalışmaz."
            )

        if not HAS_XLSX:
            print(
                "[UYARI] OpenPyXL kurulu değil. "
                "Excel dışa aktarımı çalışmaz."
            )

        if not HAS_DB:
            print(
                "[UYARI] db.py yok veya yüklenemedi. "
                "SQLite arşivi ve /stats çalışmaz."
            )
                # Snapshot temizliği için arka plan thread'i
        def _cleanup_loop():
            import time as _t
            while True:
                _t.sleep(MOVEMENT_CLEANUP_INTERVAL_MIN * 60)
                if not HAS_DB:
                    continue
                try:
                    c = _db_conn()
                    if c is None:
                        continue
                    deleted = dbmod.cleanup_old_snapshots(c, SNAPSHOT_RETENTION_DAYS)
                    if deleted:
                        print(f"[DB TEMİZLİK] {deleted} eski snapshot silindi")
                    # VACUUM her saat büyük arşivi baştan yazabileceği için
                    # otomatik temizlik döngüsünde çalıştırılmaz.
                except Exception as exc:
                    print(f"[DB TEMİZLİK HATA] {exc}")

        threading.Thread(target=_cleanup_loop, daemon=True).start()
        start_sportradar_capture()

        try:

            server = ThreadingHTTPServer(
                (HOST, PORT),
                Handler
            )

            server.serve_forever()

        except KeyboardInterrupt:

            print("\nSunucu kapatılıyor...")

            POLL_STOP.set()
            WS_STOP.set()

            if HAS_DB:
                try:
                    dbmod.close_all()
                except Exception:
                    pass

        finally:

            try:
                server.server_close()
            except Exception:
                pass