import argparse
from collections import deque
import gzip
import json
import math
import os
import re
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse
from urllib.request import Request, urlopen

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

HTML_PAGE = r"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EXOR|CANORAN</title>

<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap" rel="stylesheet">

<style>
:root{
 --bg:#090c12;
 --panel:#111622;
 --panel2:#171e2e;
 --line:#253047;
 --txt:#e6edf7;
 --mut:#8fa0bc;
 --up:#34d399;
 --dn:#f87171;
 --sel-txt:#eff6ff;
 --warn:#f59e0b
}
*{box-sizing:border-box}
body{
 margin:0;padding:16px;background:var(--bg);color:var(--txt);
 font:13px/1.45 "Poppins",system-ui,sans-serif
}
.top{
 display:flex;justify-content:space-between;gap:12px;
 flex-wrap:wrap;align-items:center;margin-bottom:12px
}
.title{display:flex;align-items:center;gap:10px}
.dot{
 width:9px;height:9px;border-radius:999px;
 background:#22c55e;box-shadow:0 0 10px #22c55e
}
h2{margin:0;font-size:17px;font-weight:700;letter-spacing:.4px}
.links{display:flex;gap:12px;font-size:12px;flex-wrap:wrap;align-items:center}
.links a{color:#60a5fa;text-decoration:none}
.links a:hover{text-decoration:underline}
.kpis{
 display:grid;grid-template-columns:repeat(5,minmax(120px,1fr));
 gap:8px;margin-bottom:12px
}
.kpi{
 background:var(--panel);border:1px solid var(--line);
 border-radius:10px;padding:9px 12px
}
.kpi .l{
 font-size:11px;color:var(--mut);
 text-transform:uppercase;letter-spacing:.4px
}
.kpi .v{
 font-size:17px;font-weight:700;
 font-variant-numeric:tabular-nums;margin-top:2px
}
.kpi.alert .v{color:var(--warn)}
.bar{
 display:flex;gap:8px;flex-wrap:wrap;margin-bottom:10px;
 align-items:center;background:var(--panel);padding:10px;
 border-radius:10px;border:1px solid var(--line)
}
input,button,select{
 height:34px;border-radius:8px;border:1px solid var(--line);
 background:var(--panel2);color:var(--txt);padding:0 11px;
 font:600 12.5px/1 "Poppins",system-ui,sans-serif
}
input,select{font-weight:500}
input:focus,select:focus{outline:none;border-color:#3b82f6}
button{
 display:inline-flex;align-items:center;gap:6px;
 cursor:pointer;transition:filter .15s,transform .05s,opacity .15s
}
button svg{
 width:14px;height:14px;flex:0 0 auto;
 stroke:currentColor;fill:none;stroke-width:2.2;
 stroke-linecap:round;stroke-linejoin:round
}
button:hover{filter:brightness(1.1)}
button:active{transform:translateY(1px)}
button.is-active{
 opacity:1;filter:none;
 box-shadow:inset 0 0 0 2px rgba(255,255,255,.35);
 transform:none
}
button.is-busy{opacity:.5;pointer-events:none}
.btn-start{background:#16a34a;border-color:#22c55e;color:#fff}
.btn-stop{background:#2563eb;border-color:#3b82f6;color:#fff}
.btn-once{background:#ea580c;border-color:#f97316;color:#fff}
.btn-clear{background:#dc2626;border-color:#ef4444;color:#fff}
.btn-export{background:#475569;border-color:#64748b;color:#fff}
.btn-alarm{background:#b45309;border-color:#f59e0b;color:#fff}
.btn-csv{background:#0f766e;border-color:#14b8a6;color:#fff}
.btn-sm{height:26px;padding:0 8px;font-size:11px}
.similar-market-picker{margin:10px 0;padding:10px;border:1px solid var(--line);border-radius:9px;background:var(--panel)}
.similar-market-title{font-size:12px;font-weight:700;margin-bottom:8px;color:var(--txt)}
.similar-market-grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(76px,1fr));gap:6px}
.similar-market-option{display:flex;align-items:center;gap:6px;padding:6px 8px;border:1px solid var(--line);border-radius:7px;background:var(--panel2);font-size:11.5px;cursor:pointer}
.similar-market-option input{width:14px;height:14px;margin:0;accent-color:#3987ff}
.similar-market-option:has(input:checked){border-color:#3987ff;background:rgba(57,135,255,.12)}

.botex-auto-panel{margin:12px 0;padding:12px;border:1px solid #2563eb;border-radius:10px;background:linear-gradient(135deg,rgba(37,99,235,.12),rgba(15,23,42,.35))}
.botex-auto-head{display:flex;align-items:center;justify-content:space-between;gap:10px;flex-wrap:wrap}
.botex-auto-title{font-size:13px;font-weight:800;color:#dbeafe}
.botex-auto-status{font-size:11px;color:var(--mut);margin-top:7px}
.botex-auto-results{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:10px;margin-top:12px}
.botex-result-card{min-width:0;padding:11px;border:1px solid var(--line);border-radius:9px;background:var(--panel)}
.botex-result-card h5{margin:0 0 8px;font-size:12px;color:#bfdbfe}
.botex-result-card .botex-counts{display:flex;gap:6px;flex-wrap:wrap;margin:7px 0}
.botex-result-card .botex-count{padding:5px 7px;border-radius:6px;background:var(--panel2);font-size:10.5px}
.botex-result-card .botex-count b{display:block;font-size:14px;color:#e2e8f0}
.botex-result-card .botex-markets{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin:8px 0}
.botex-result-card .botex-market{padding:6px;border-radius:6px;background:var(--panel2);font-size:10.5px}
.botex-result-card .botex-market b{display:block;font-size:13px}
.botex-result-card .botex-matches{max-height:260px;overflow:auto;margin-top:8px}
.botex-result-card .botex-matches table{width:100%;font-size:10px}
.botex-result-card .botex-error{color:#fca5a5}
.botex-run{background:#1d4ed8;border-color:#3b82f6;color:#fff;font-weight:800;height:38px;padding:0 16px}
.botex-run:disabled{opacity:.55;cursor:wait}

.chk{
 display:flex;gap:6px;align-items:center;padding:0 10px;
 height:34px;border:1px solid var(--line);
 border-radius:8px;background:var(--panel2);
 cursor:pointer;user-select:none;font-size:12px
}
.chk input{height:auto}
pre{
 margin:0 0 10px;background:var(--panel);padding:9px 12px;
 border-radius:8px;border:1px solid var(--line);color:#cbd5e1;
 font:11.5px/1.45 "Poppins",monospace;
 max-height:70px;overflow:auto;font-variant-numeric:tabular-nums
}
.layout{
 display:block;width:100%
}
.tw{
 overflow:auto;max-height:65vh;width:100%;border:1px solid var(--line);
 border-radius:10px;background:var(--panel);min-width:0
}
table{
 border-collapse:separate;border-spacing:0;font-size:11.5px;
 white-space:nowrap;font-variant-numeric:tabular-nums;width:max-content
}
th,td{
 border-right:1px solid #1e283b;border-bottom:1px solid #1e283b;
 padding:5px 7px;text-align:center
}
thead th{
 position:sticky;top:0;z-index:4;
 background:#141b2b;color:#cbd5e1;font-weight:600
}
thead tr:nth-child(2) th{top:27px;background:#0f1420;color:var(--mut)}
thead tr:nth-child(3) th{
 top:54px;background:#0b1019;color:#64748b;
 font-size:10.5px;font-weight:500
}
td.m{text-align:left;background:var(--panel)}
.c0{position:sticky;left:0;min-width:88px;background:var(--panel)!important}
.c1{position:sticky;left:88px;min-width:58px;background:var(--panel)!important}
.c2{position:sticky;left:146px;min-width:175px;background:var(--panel)!important}
.c3{position:sticky;left:321px;min-width:140px;background:var(--panel)!important}
.c4{position:sticky;left:461px;min-width:140px;background:var(--panel)!important}
.c5{
 position:sticky;left:601px;min-width:60px;background:#161c2b!important;
 text-align:center!important
}
.c6{
 position:sticky;left:661px;min-width:48px;background:#182235!important;
 border-right:2px solid #334155!important;text-align:center!important;
 font-weight:700;color:#38bdf8
}
thead .c0,thead .c1,thead .c2,thead .c3,thead .c4,thead .c5,thead .c6{
 z-index:6;background:#131a29!important
}
thead tr:nth-child(2) .c0,thead tr:nth-child(2) .c1,
thead tr:nth-child(2) .c2,thead tr:nth-child(2) .c3,
thead tr:nth-child(2) .c4,thead tr:nth-child(2) .c5,thead tr:nth-child(2) .c6{
 z-index:6;background:#0e131e!important
}
thead tr:nth-child(3) .c0,thead tr:nth-child(3) .c1,
thead tr:nth-child(3) .c2,thead tr:nth-child(3) .c3,
thead tr:nth-child(3) .c4,thead tr:nth-child(3) .c5,thead tr:nth-child(3) .c6{
 z-index:6;background:#0b1019!important
}
tbody .c0,tbody .c1,tbody .c2,
tbody .c3,tbody .c4,tbody .c5,tbody .c6{z-index:2}
tbody tr{cursor:pointer}
tbody tr:hover td{background:#182235!important}
tbody tr.ended{opacity:.56}
tbody tr.ended td{background:#0d1017!important}
tbody tr.selected td{
 background:#172554!important;color:var(--sel-txt);
 border-bottom-color:#3b82f6
}
tbody tr.selected .c0,tbody tr.selected .c1,
tbody tr.selected .c2,tbody tr.selected .c3,
tbody tr.selected .c4,tbody tr.selected .c5{
 background:#1e3a8a!important
}
tbody tr.has-alarm .c0{
 border-left:3px solid var(--warn)
}
.sk{font-weight:700;color:#fbbf24;background:rgba(245,158,11,.09)}
.sk-chg{background:rgba(245,158,11,.26)!important;color:#fde68a!important}
.dk{color:#ef4444;font-weight:700;background:rgba(239,68,68,.09)}
.dk-live-mark{
 display:inline-block;animation:dk-live-blink 1s steps(2,start) infinite
}
@keyframes dk-live-blink{
 to{visibility:hidden}
}
@media(prefers-reduced-motion:reduce){
 .dk-live-mark{animation:none}
}
.up{color:var(--up);background:rgba(52,211,153,.14);font-weight:600}
.dn{color:var(--dn);background:rgba(248,113,113,.15);font-weight:600}
.grp-a{background:#162238!important;color:#93c5fd!important}
.grp-b{background:#152529!important;color:#6ee7b7!important}
.overlay{
 position:fixed;inset:0;background:rgba(0,0,0,.65);z-index:50;
 display:none;align-items:center;justify-content:center
}
.overlay.open{display:flex}
.modal{
 background:var(--panel);border:1px solid var(--line);border-radius:12px;
 padding:18px;min-width:340px;max-width:92vw;max-height:80vh;overflow:auto
}
.modal h3{margin:0 0 12px;font-size:15px}
.modal label{display:block;font-size:11.5px;color:var(--mut);margin:8px 0 4px}
.modal input,.modal select{width:100%}
.modal .row{display:flex;gap:8px;margin-top:12px}
.alarm-list{list-style:none;padding:0;margin:0}
.alarm-list li{
 display:flex;justify-content:space-between;align-items:center;
 padding:6px 8px;border:1px solid var(--line);border-radius:6px;
 margin-bottom:6px;font-size:12px
}
.toast{
 position:fixed;bottom:16px;right:16px;z-index:60;
 display:flex;flex-direction:column;gap:8px;max-width:360px
}
.toast .item{
 background:#1f2937;border:1px solid var(--warn);border-left:4px solid var(--warn);
 border-radius:8px;padding:10px 12px;font-size:12.5px;
 box-shadow:0 4px 14px rgba(0,0,0,.4);animation:slideIn .25s ease
}
@keyframes slideIn{from{transform:translateX(20px);opacity:0}to{transform:none;opacity:1}}
.detail{
 width:100%;background:var(--panel);
 border:1px solid var(--line);border-radius:10px;padding:14px;
 max-height:none;overflow:visible;display:none;margin-top:12px
}
.detail.open{display:block}
.detail h4{margin:0 0 8px;font-size:13px}
.detail .meta{font-size:11.5px;color:var(--mut);margin-bottom:8px;line-height:1.5}
.detail-tabs{display:flex;gap:6px;margin:8px 0}
.detail-tabs button{flex:1;justify-content:center;font-size:11px}
.detail-tabs button.active{background:#1d4ed8;border-color:#3b82f6;color:#fff}
.similar-controls{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin:8px 0}
.similar-controls select{width:100%;min-width:0;height:30px;font-size:11px}
.similar-controls button{grid-column:1/-1;justify-content:center}
.similar-note{font-size:10.5px;color:var(--mut);line-height:1.5;margin:6px 0}
.similar-summary{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px;margin:8px 0}
.similar-probability-wrap{margin:10px 0}
.similar-probability-heading{font-size:11px;font-weight:700;margin:0 0 6px;color:#dbe7fa}
.similar-probabilities{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:6px}
.similar-prob-card{background:#0b1019;border:1px solid var(--line);border-radius:8px;padding:8px;min-width:0}
.similar-prob-card-title{font-size:11px;font-weight:700;margin-bottom:7px;color:#dbe7fa}
.similar-prob-options{display:grid;grid-template-columns:1fr;gap:7px}
.similar-prob-option{display:grid;grid-template-columns:34px minmax(0,1fr) auto;grid-template-rows:auto 5px;align-items:center;column-gap:8px;row-gap:5px;background:#121a27;border-radius:6px;padding:7px}
.similar-prob-option-label{font-size:10px;font-weight:700;color:#dbe7fa}
.similar-prob-option b{font-size:12px;font-variant-numeric:tabular-nums;text-align:right}
.similar-prob-option small{font-size:9px;color:var(--mut);white-space:nowrap;text-align:right}
.similar-prob-track{grid-column:1/-1;height:5px;border-radius:99px;background:#273244;overflow:hidden}
.similar-prob-fill{display:block;height:100%;width:0;border-radius:99px;transition:width .25s ease}
.similar-prob-fill.color-green{background:#22c55e}
.similar-prob-fill.color-yellow{background:#eab308}
.similar-prob-fill.color-red{background:#ef4444}
.similar-prob-fill.color-blue{background:#3b82f6}
.similar-prob-fill.color-orange{background:#f97316}
@media(min-width:900px){.similar-probabilities{grid-template-columns:repeat(3,minmax(0,1fr))}}

.similar-stat{background:#0b1019;border:1px solid var(--line);border-radius:7px;padding:7px}
.similar-stat b{display:block;font-size:15px}
.similar-stat span{font-size:10px;color:var(--mut)}
.similar-stat small{display:block;margin-top:4px;font-size:9px;color:var(--mut);line-height:1.35}
.similar-results{overflow:auto;max-width:100%}
.similar-results table{min-width:560px}
.similar-results .exact{color:#34d399}
.similar-results .approx{color:#fbbf24}
.detail .market-select{
 width:100%;margin-bottom:8px;height:30px;font-size:12px
}
.spark{
 background:#0b1019;border:1px solid var(--line);border-radius:8px;
 padding:6px;margin-bottom:8px
}
.spark svg{display:block;width:100%;height:80px}
.spark .lbl{
 font-size:10.5px;color:var(--mut);display:flex;justify-content:space-between;
 margin-top:4px
}
.detail .close{
 float:right;background:transparent;border:none;color:var(--mut);
 font-size:16px;cursor:pointer;padding:0 4px;height:auto
}
.detail table{width:100%;font-size:11px}
.detail table th,.detail table td{padding:3px 5px}
@media(max-width:1100px){
 .layout{display:block}
 .detail{width:100%}
}
@media(max-width:700px){
 body{padding:8px}
 .kpis{grid-template-columns:repeat(2,minmax(100px,1fr))}
}
</style>
</head>

<body>
<div class="top">
 <div class="title"><span class="dot"></span><h2>EXOR|CANORAN</h2></div>
 <div class="links">
  <a href="/download">JSON indir</a>
  <a href="#" id="downloadHourlyXlsx" onclick="downloadHourlyArchive(event)">Saatlik Excel indir</a>
  <a href="#" id="downloadCsvLink" onclick="downloadCsv(event)">CSV indir</a>
  <a href="/stats" target="_blank">İstatistik</a>
  <a href="/debug" target="_blank">Debug</a>
  <span id="wsStatus" style="color:#8fa0bc;font-size:11px">WS: durduruldu</span>
  <span id="minuteStatus" style="color:#8fa0bc;font-size:11px" title="Aktif maçların dakika kaynağı">DK: -</span>
   <span id="sseStatus" style="color:#8fa0bc;font-size:11px">SSE: bağlanıyor…</span>
 </div>
</div>

<div class="kpis">
 <div class="kpi"><div class="l">Canlı Maç</div><div class="v" id="kLive">0</div></div>
 <div class="kpi"><div class="l">Gizlenen (Biten)</div><div class="v" id="kEnded">0</div></div>
 <div class="kpi"><div class="l">Gol Değişimi</div><div class="v" id="kGoal">0</div></div>
 <div class="kpi"><div class="l">Toplam Satır</div><div class="v" id="kTotal">0</div></div>
 <div class="kpi alert"><div class="l">Alarm</div><div class="v" id="kAlarm">0</div></div>
</div>

<div class="bar">
 <button id="toggleStart" class="btn-start" onclick="ctrl(LAST_DATA.running?'stop':'start')">
  <svg viewBox="0 0 24 24"><polygon points="6 4 20 12 6 20 6 4" fill="currentColor" stroke="none"/></svg>
  BAŞLAT
 </button>
 <button class="btn-once" onclick="ctrl('once')">
  <svg viewBox="0 0 24 24"><path d="M12 4v12"/><path d="m7 11 5 5 5-5"/><path d="M5 20h14"/></svg>
  Şimdi Çek
 </button>
 <button class="btn-clear" onclick="ctrl('clear')">
  <svg viewBox="0 0 24 24"><path d="M21 12a9 9 0 1 1-2.64-6.36"/><path d="M21 3v6h-6"/></svg>
  Sıfırla
 </button>
 <button class="btn-export" onclick="ctrl('export')">Excel Oluştur</button>
 <button class="btn-alarm" onclick="openAlarmModal()">Alarm Kur</button>
 <button class="btn-csv" onclick="downloadCsv(event)">CSV İndir</button>

 <input id="sec" type="number" value="50" min="5" max="300" style="width:72px" title="Zamanlayıcı (sn)">
 <input id="q" placeholder="Takım veya lig ara..." oninput="onSearchInput()" style="width:185px">

 <label class="chk">Başlangıç <input id="archiveFrom" type="datetime-local" title="Başlangıç tarih ve saati" onchange="persistFiltersToUrl(true)"></label>
 <label class="chk">Bitiş <input id="archiveTo" type="datetime-local" title="Bitiş tarih ve saati" onchange="persistFiltersToUrl()"></label>
 <label class="chk"><input id="hideEnded" type="checkbox" checked onchange="onFilterChange(true)"> Bitenleri Gizle</label>
 <label class="chk"><input id="onlyGoal" type="checkbox" onchange="onFilterChange(true)"> Sadece Gol Olan</label>
 <label class="chk"><input id="soundOn" type="checkbox" checked> Ses</label>
</div>

<pre id="log">Bağlanıyor...</pre>

<div class="layout">
 <div class="tw">
  <table id="tbl"><thead></thead><tbody></tbody></table>
 </div>
</div>
<div class="detail" id="detailPanel">
  <button class="close" onclick="closeDetail()">×</button>
  <h4 id="detailTitle">Maç Detayı</h4>
  <div class="meta" id="detailMeta"></div>
  <div class="detail-tabs">
   <button id="detailHistoryTab" class="active" onclick="setDetailTab('history')">DAKİKA GEÇMİŞİ</button>
   <button id="detailSimilarTab" onclick="setDetailTab('similar')">BENZER MAÇLAR</button>
  </div>
  <div id="detailHistoryView">
  <select class="market-select" id="detailMarket" onchange="renderDetail()">
   <option value="MS1">MS1</option>
   <option value="MSX">MSX</option>
   <option value="MS2">MS2</option>
   <option value="KGV">KGV</option>
   <option value="KGY">KGY</option>
   <option value="0,5A">0,5A</option>
   <option value="0,5Ü">0,5Ü</option>
   <option value="1,5A">1,5A</option>
   <option value="1,5Ü">1,5Ü</option>
   <option value="2,5A">2,5A</option>
   <option value="2,5Ü">2,5Ü</option>
   <option value="3,5A">3,5A</option>
   <option value="3,5Ü">3,5Ü</option>
  </select>
  <div class="spark" id="sparkBox"></div>
  <div id="detailTable"></div>
  </div>
  <div id="detailSimilarView" hidden>
   <div class="similar-note">Yalnızca CANORAN SQLite arşivindeki aynı dakika ve benzer canlı oran kayıtları karşılaştırılır. Tamamlanma durumu doğrulanmış maçlar kullanılır.</div>
   <section class="botex-auto-panel">
    <div class="botex-auto-head">
     <div>
      <div class="botex-auto-title">BOT-EX · OTOMATİK ÇOKLU ANALİZ</div>
      <div class="similar-note">13 marketin tamamı · 5 tolerans · tam dakika ve otomatik ±5 dakika</div>
     </div>
     <button class="botex-run" id="botExAutoRun" onclick="runBotExAutoAnalysis()">BOT-EX ANALİZ ET</button>
    </div>
    <div class="botex-auto-status" id="botExAutoStatus">Yalnızca seçili maç ve CANORAN SQLite tarihsel arşivi kullanılır. Analiz ayarı gerekmez.</div>
    <div class="botex-auto-results" id="botExAutoOutput"></div>
   </section>
   <div class="similar-controls">
    <select id="similarMinute" aria-label="Karşılaştırma dakikası"></select>
    <input id="similarMinMinute" type="number" min="1" max="130" step="1" placeholder="Min DK" aria-label="Arama minimum dakikası">
    <input id="similarMaxMinute" type="number" min="1" max="130" step="1" placeholder="Max DK" aria-label="Arama maksimum dakikası">
    <select id="similarTolerance" aria-label="Oran toleransı">
     <option value="0.01">±0,01 tolerans</option>
     <option value="0.03">±0,03 tolerans</option>
     <option value="0.05" selected>±0,05 tolerans</option>
     <option value="0.10">±0,10 tolerans</option>
     <option value="0.20">±0,20 tolerans</option>
    </select>
    <button class="btn-csv" id="similarRun" onclick="runSimilarMatches()">BENZER MAÇLARI BUL</button>
   </div>
   <div class="similar-market-picker">
    <div class="similar-market-title">Karşılaştırılacak marketleri seç</div>
    <div class="similar-market-grid">
     <label class="similar-market-option"><input type="checkbox" class="similarMarket" value="MS1"><span>MS1</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="MSX"><span>MSX</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="MS2"><span>MS2</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="KGV"><span>KGV</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="KGY"><span>KGY</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="0,5A"><span>0,5A</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="0,5Ü"><span>0,5Ü</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="1,5A"><span>1,5A</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="1,5Ü"><span>1,5Ü</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="2,5A"><span>2,5A</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="2,5Ü"><span>2,5Ü</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="3,5A"><span>3,5A</span></label><label class="similar-market-option"><input type="checkbox" class="similarMarket" value="3,5Ü"><span>3,5Ü</span></label>
    </div>
   </div>
   <div class="similar-note" style="margin-top:10px"><b>Tam dakika analizi</b></div>
   <div id="similarOutput" class="similar-note">Marketleri ve dakikayı seçip arama başlat.</div>
   <div class="similar-note" style="margin-top:14px"><b>Elle girilen dakika aralığı analizi</b></div>
   <div id="similarRangeOutput" class="similar-note">Min DK ve Max DK değerlerini elle girip arama başlat.</div>
  </div>
 </div>

<div class="overlay" id="alarmOverlay">
 <div class="modal">
  <h3>Alarm Kur</h3>
  <label>Alarm Tipi</label>
  <select id="alarmType" onchange="toggleAlarmType()">
   <option value="threshold">Eşik (oran &gt; / &lt; değer)</option>
   <option value="movement">Hareket (% değişim)</option>
   <option value="goal">Gol değişimi</option>
  </select>
  <label>Maç (opsiyonel — boşsa tüm maçlar)</label>
  <input id="alarmMatch" placeholder="Örn: Sassuolo">
  <div id="alarmMarketFields">
   <label>Market</label>
   <select id="alarmMarket">
    <option value="MS1">MS1</option><option value="MSX">MSX</option><option value="MS2">MS2</option>
    <option value="KGV">KGV</option><option value="KGY">KGY</option>
    <option value="0,5A">0,5A</option><option value="0,5Ü">0,5Ü</option>
    <option value="1,5A">1,5A</option><option value="1,5Ü">1,5Ü</option>
    <option value="2,5A">2,5A</option><option value="2,5Ü">2,5Ü</option>
    <option value="3,5A">3,5A</option><option value="3,5Ü">3,5Ü</option>
   </select>
  </div>
  <div id="alarmThresholdFields">
   <label>Koşul</label>
   <select id="alarmOp"><option value=">">Oran &gt; değer</option><option value="<">Oran &lt; değer</option></select>
   <label>Değer</label>
   <input id="alarmValue" type="number" min="0.01" step="0.01" value="2.50">
  </div>
  <div id="alarmMovementFields" hidden>
   <label>Değişim yüzdesi (%)</label>
   <input id="alarmPctChange" type="number" min="0.01" max="1000" step="0.1" value="10">
   <label>Zaman penceresi (dakika)</label>
   <input id="alarmWindow" type="number" min="1" max="1440" step="1" value="5">
   <label>Yön</label>
   <select id="alarmDirection"><option value="down">Düşüş</option><option value="up">Yükseliş</option></select>
  </div>
  <div class="row">
   <button class="btn-start" style="flex:1" onclick="createAlarm()">Kaydet</button>
   <button class="btn-export" style="flex:1" onclick="closeAlarmModal()">Kapat</button>
  </div>
  <h3 style="margin-top:18px">Aktif Alarmlar</h3>
  <ul class="alarm-list" id="alarmList"></ul>
 </div>
</div>

<div class="toast" id="toast"></div>

<script>
const COLS = ["SK","MS1","MSX","MS2","KGV","KGY","0,5A","0,5Ü","1,5A","1,5Ü","2,5A","2,5Ü","3,5A","3,5Ü"];

let LAST_DATA = {rows:[],log:'',running:false,alarms:{}};
let SELECTED_KEY = '';
let ACTIVE_CTRL = '';
let ALARMS = {};
const SEEN_ALARM_EVENT_IDS = new Set();
let ALARM_EVENTS_INITIALIZED = false;
let DETAIL_KEY = '';
let DETAIL_HISTORY_KEY = '';
let DETAIL_HISTORY = null;
let DETAIL_HISTORY_LOADING = false;
let DETAIL_HISTORY_ERROR = '';
let DETAIL_TAB = 'history';
let DETAIL_SIMILAR = null;
let DETAIL_SIMILAR_LOADING = false;
let DETAIL_SIMILAR_ERROR = '';
let DETAIL_SIMILAR_KEY = '';
let SSE_SOURCE = null;
let SSE_RECONNECT_TIMER = null;

const btnMap = {
 start:document.querySelector('#toggleStart'),
 once:document.querySelector('.btn-once'),
 clear:document.querySelector('.btn-clear'),
 export:document.querySelector('.btn-export')
};

const toNum = v => {
 const n = parseFloat(String(v||'').replace(',','.'));
 return Number.isFinite(n) ? n : null;
};

const rowKey = r => `${r.date||''}|${r.time||''}|${r.home||''}|${r.away||''}`;

function syncButtons(running){
 const toggle=btnMap.start;
 if(toggle){
  toggle.classList.toggle('btn-start',!running);
  toggle.classList.toggle('btn-stop',running);
  toggle.innerHTML=running
   ? '<svg viewBox="0 0 24 24"><rect x="6" y="4" width="4" height="16" fill="currentColor" stroke="none"/><rect x="14" y="4" width="4" height="16" fill="currentColor" stroke="none"/></svg> DUR'
   : '<svg viewBox="0 0 24 24"><polygon points="6 4 20 12 6 20 6 4" fill="currentColor" stroke="none"/></svg> BAŞLAT';
  toggle.classList.remove('is-active');
 }
 Object.entries(btnMap).forEach(([k,el])=>{
  if(!el||k==='start')return;
  el.classList.toggle('is-active',k===ACTIVE_CTRL);
 });
}

async function ctrl(act){
 const target=btnMap[act];
 if(target)target.classList.add('is-busy');
 ACTIVE_CTRL=act;
 try{
  const r=await fetch('/api/'+act,{
   method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify({mode:'iddaa',url:'',interval:Number(sec.value)||50})
  });
  const data=await r.json();
  render(data);
  if(act==='export' && data.log && data.log.includes('Excel oluşturuldu')){
   window.location.href='/download-current-xlsx';
  }
 }catch(e){
  log.textContent='İstek hatası: '+e;
 }finally{
  if(target)target.classList.remove('is-busy');
 }
}

async function downloadHourlyArchive(event){
 event.preventDefault();
 const from=document.querySelector('#archiveFrom').value;
 const to=document.querySelector('#archiveTo').value;
 if(!from||!to){
  log.textContent='Hata: Saatlik Excel için başlangıç ve bitiş tarih/saatini birlikte seçmelisin.';
  return;
 }
 if(new Date(from)>new Date(to)){
  log.textContent='Hata: Başlangıç tarih/saat bitişten sonra olamaz.';
  return;
 }
 const params=new URLSearchParams();
 if(from)params.set('from',from);
 if(to)params.set('to',to);
 const link=document.querySelector('#downloadHourlyXlsx');
 link.style.pointerEvents='none';
 try{
  const response=await fetch('/download-xlsx?'+params.toString());
  if(!response.ok){
   log.textContent=await response.text();
   return;
  }
  const filteredRows=response.headers.get('X-EXOR-Export-Rows');
  const filterFrom=response.headers.get('X-EXOR-Filter-From');
  const filterTo=response.headers.get('X-EXOR-Filter-To');
  if(filteredRows===null||filterFrom!==from||filterTo!==to){
   log.textContent='Hata: Sunucu filtre aralığını doğrulayamadı; Excel indirilmedi.';
   return;
  }
  const blob=await response.blob();
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');
  a.href=url;
  a.download='exor-saatlik-arsiv.xlsx';
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  log.textContent='Filtre uygulandı: '+from.replace('T',' ')+' – '+to.replace('T',' ')+' | Excel satırı: '+filteredRows;
 }catch(error){
  log.textContent='Excel indirme hatası: '+error;
 }finally{
  link.style.pointerEvents='';
 }
}

async function downloadCsv(event){
 if(event)event.preventDefault();
 const link=document.querySelector('#downloadCsvLink')||document.querySelector('.btn-csv');
 if(link)link.style.pointerEvents='none';
 try{
  const params=new URLSearchParams({
   q:(q.value||'').trim(),
   hide_ended:hideEnded.checked?'1':'0',
   only_goal:onlyGoal.checked?'1':'0'
  });
  const response=await fetch('/download-csv?'+params.toString());
  if(!response.ok){
   log.textContent=await response.text();
   return;
  }
  const rowCount=response.headers.get('X-EXOR-Export-Rows');
  const exportHideEnded=response.headers.get('X-EXOR-Filter-Hide-Ended');
  const exportOnlyGoal=response.headers.get('X-EXOR-Filter-Only-Goal');
  const exportQuery=response.headers.get('X-EXOR-Filter-Query');
  let decodedQuery='';
  try{decodedQuery=decodeURIComponent(exportQuery||'');}catch(e){}
  if(rowCount===null||exportHideEnded!==(hideEnded.checked?'1':'0')||exportOnlyGoal!==(onlyGoal.checked?'1':'0')||decodedQuery!==(q.value||'').trim()){
   log.textContent='Hata: Sunucu CSV filtrelerini doğrulayamadı; dosya indirilmedi.';
   return;
  }
  const blob=await response.blob();
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');
  a.href=url;
  a.download='exor-dk-matris.csv';
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
  log.textContent='CSV indirildi. Filtrelenmiş maç: '+rowCount;
 }catch(error){
  log.textContent='CSV indirme hatası: '+error;
 }finally{
  if(link)link.style.pointerEvents='';
 }
}

function restoreFiltersFromUrl(){
 const params=new URLSearchParams(window.location.search);
 const search=params.get('q');
 if(search!==null)q.value=search;
 const hide=params.get('hideEnded');
 if(hide!==null)hideEnded.checked=hide!=='0';
 const goals=params.get('onlyGoal');
 if(goals!==null)onlyGoal.checked=goals==='1';
 const from=params.get('from');
 const to=params.get('to');
 if(from!==null)document.querySelector('#archiveFrom').value=from;
 if(to!==null)document.querySelector('#archiveTo').value=to;
}

function persistFiltersToUrl(pushHistory=false){
 const params=new URLSearchParams();
 const search=(q.value||'').trim();
 if(search)params.set('q',search);
 params.set('hideEnded',hideEnded.checked?'1':'0');
 params.set('onlyGoal',onlyGoal.checked?'1':'0');
 const from=document.querySelector('#archiveFrom').value;
 const to=document.querySelector('#archiveTo').value;
 if(from)params.set('from',from);
 if(to)params.set('to',to);
 const query=params.toString();
 const nextUrl=window.location.pathname+(query?'?'+query:'')+window.location.hash;
 const method=pushHistory?'pushState':'replaceState';
 window.history[method]({exorFilters:true},'',nextUrl);
}

function onSearchInput(){
 persistFiltersToUrl(false);
 render(LAST_DATA);
}

function onFilterChange(pushHistory=false){
 persistFiltersToUrl(pushHistory);
 render(LAST_DATA);
}

window.addEventListener('popstate',()=>{
 restoreFiltersFromUrl();
 render(LAST_DATA);
});

function hasGoalChange(r){
 const vals=Object.keys(r.dk||{})
  .sort((a,b)=>{
   const parse=x=>x==='PEN.'?999999:(Number(String(x).split('+')[0])*100+Number(String(x).split('+')[1]||0));
   return parse(a)-parse(b);
  })
  .map(k=>(r.dk[k]||{}).SK)
  .filter(Boolean);
 return new Set(vals).size>1;
}

function esc(v){
 return String(v??'').replace(/[&<>"']/g,c=>({
  '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
 }[c]));
}

function matchHasAlarm(r){
 const key=rowKey(r);
 for(const a of Object.values(ALARMS)){
  if(a.match && !key.toLowerCase().includes(a.match.toLowerCase()))continue;
  return true;
 }
 return false;
}

function render(d){
 LAST_DATA=d||{rows:[],log:'',running:false};
 if(d&&d.alarms)ALARMS=d.alarms;
 syncButtons(Boolean(LAST_DATA.running));

 const allRows=LAST_DATA.rows||[];
 const liveCount=allRows.filter(r=>r.active).length;
 const endedCount=allRows.length-liveCount;
 const goalRows=allRows.filter(hasGoalChange);

 kLive.textContent=liveCount;
 kEnded.textContent=endedCount;
 kGoal.textContent=goalRows.length;
 kTotal.textContent=allRows.length;
 kAlarm.textContent=Object.keys(ALARMS).length;
 log.textContent=LAST_DATA.log||'';
 const ws=LAST_DATA.ws_status||{};
 const wsEl=document.querySelector('#wsStatus');
 if(wsEl){
  const labels={stopped:'WS: durduruldu',starting:'WS: başlatılıyor',
   waiting_for_socket:'WS: soket bekleniyor',connected:'WS: bağlı',
   reconnecting:'WS: yeniden bağlanıyor',unavailable:'WS: Playwright yok'};
  wsEl.textContent=labels[ws.state]||'WS: '+(ws.state||'bilinmiyor');
  wsEl.style.color=ws.state==='connected'?'#34d399':
   ws.state==='reconnecting'?'#f59e0b':
   ws.state==='unavailable'?'#f87171':'#8fa0bc';
  wsEl.title=[
   ws.last_frame_at?'Son çerçeve: '+ws.last_frame_at:'',
   ws.last_score_at?'Son dakika verisi: '+ws.last_score_at:'',
   ws.last_error?'Son hata: '+ws.last_error:'',
   'Alınan çerçeve: '+(ws.frames_received||0),
   'currentScore kayıtları: '+(ws.score_frames||0)
  ].filter(Boolean).join(' | ');
 }

 const minuteDiagnostics=LAST_DATA.minute_diagnostics||[];
 const minuteStatusEl=document.querySelector('#minuteStatus');
 if(minuteStatusEl){
  const countStatus=status=>minuteDiagnostics.filter(item=>item.minute_status===status).length;
  const wsFresh=countStatus('ws_fresh');
  const rest=countStatus('rest');
  const stale=minuteDiagnostics.filter(item=>item.ws_reason==='stale').length;
  const missing=minuteDiagnostics.filter(item=>item.minute==null).length;
  minuteStatusEl.textContent='DK: WS '+wsFresh+'/'+minuteDiagnostics.length+' · REST '+rest+' · Eski '+stale+' · Boş '+missing;
  minuteStatusEl.style.color=missing?'#f59e0b':stale?'#f59e0b':'#34d399';
  minuteStatusEl.title=minuteDiagnostics.map(item=>{
   const age=item.ws_age_seconds==null?'yaş bilinmiyor':item.ws_age_seconds+' sn';
   return item.match+' ['+(item.event_id||'ID yok')+']: DK '+(item.minute??'—')+' · kaynak '+item.minute_source+' · WS '+item.ws_reason+' ('+age+')';
  }).join('\n')||'Aktif maç yok';
 }

 const needle=(q.value||'').trim().toLowerCase();

 const rows=allRows.filter(r=>{
  if(hideEnded.checked&&!r.active)return false;
  if(onlyGoal.checked&&!hasGoalChange(r))return false;
  if(needle&&!`${r.league||''} ${r.home||''} ${r.away||''}`.toLowerCase().includes(needle))return false;
  return true;
 });

 const slotTs={};
 rows.forEach(r=>Object.entries(r.dk||{}).forEach(([k,v])=>{
  if(v&&v.ts&&!slotTs[k])slotTs[k]=v.ts;
 }));
 const minuteKeys=Array.isArray(LAST_DATA.minute_keys)
  ? LAST_DATA.minute_keys.map(String)
  : [];

  let h1='<th colspan="7" class="c0">Ma\u00e7</th>';
  let h2='<th class="c0">Tarih</th><th class="c1">Saat</th><th class="c2">Lig</th><th class="c3">Ev</th><th class="c4">Dep</th><th class="c5">Skor</th><th class="c6">DK</th>';
  let h3='<th class="c0"></th><th class="c1"></th><th class="c2"></th><th class="c3"></th><th class="c4"></th><th class="c5"></th><th class="c6"></th>';

 minuteKeys.forEach((minuteKey,index)=>{
  const cls=index%2===0?'grp-a':'grp-b';
  const tsLbl=slotTs[minuteKey]||'';
  const label=minuteKey==='PEN.'?'PEN.':`DK${minuteKey}`;
  h1+=`<th class="${cls}" colspan="${COLS.length}">${label}</th>`;
  h3+=`<th class="${cls}" colspan="${COLS.length}">${esc(tsLbl)}</th>`;
  COLS.forEach(m=>h2+=`<th class="${cls}">${m}</th>`);
 });

 tbl.tHead.innerHTML=`<tr>${h1}</tr><tr>${h2}</tr><tr>${h3}</tr>`;

 tbl.tBodies[0].innerHTML=rows.map(r=>{
  const key=rowKey(r);
  const minuteText=r.minute==null?'':String(r.minute);
  const minuteCell=!minuteText?'':minuteText==='PEN.'
   ? 'PEN.'
   : r.active
    ? `<span>${esc(minuteText)}</span><span class="dk-live-mark">'</span>`
    : `${esc(minuteText)}'`;
  const meta=[r.date,r.time,r.league,r.home,r.away,r.last_score||''];
  let tds=meta.map((v,idx)=>`<td class="m c${idx}${idx===5?' sk':''}">${esc(v||'')}</td>`);
  tds.push(`<td class="m c6 dk">${minuteCell}</td>`);
  let prevSk='',prevOdd={};

  minuteKeys.forEach(minuteKey=>{
   const b=(r.dk||{})[minuteKey]||{};

   COLS.forEach(m=>{
    const val=b[m]||'';
    let cls='';

    if(m==='SK'){
     cls='sk'+(val&&prevSk&&val!==prevSk?' sk-chg':'');
     if(val)prevSk=val;
    }else if(m==='MIN'){
     cls='dk';
    }else{
     const cur=toNum(val),prev=prevOdd[m];
     if(cur!==null&&prev!==null){
      if(cur>prev)cls='up';
      else if(cur<prev)cls='dn';
     }
     if(cur!==null)prevOdd[m]=cur;
    }

    tds.push(`<td class="${cls}">${esc(val)}</td>`);
   });
  });

  const selCls=key===SELECTED_KEY?' selected':'';
  const alarmCls=matchHasAlarm(r)?' has-alarm':'';
  return `<tr data-key="${encodeURIComponent(key)}" class="${r.active?'':'ended'}${selCls}${alarmCls}">${tds.join('')}</tr>`;
 }).join('');

 if(DETAIL_KEY){
  const found=allRows.find(r=>rowKey(r)===DETAIL_KEY);
  if(found)renderDetail();
  else closeDetail();
 }
}

tbl.tBodies[0].addEventListener('click',ev=>{
 const tr=ev.target.closest('tr');
 if(!tr)return;
 SELECTED_KEY=decodeURIComponent(tr.dataset.key||'');
 tbl.tBodies[0].querySelectorAll('tr.selected').forEach(x=>x.classList.remove('selected'));
 tr.classList.add('selected');
 openDetail(SELECTED_KEY);
});

function openDetail(key){
 DETAIL_KEY=key;
 DETAIL_TAB='history';
 DETAIL_SIMILAR=null;
 DETAIL_SIMILAR_LOADING=false;
 DETAIL_SIMILAR_ERROR='';
 DETAIL_SIMILAR_KEY='';
 document.querySelector('#detailPanel').classList.add('open');
 renderDetail();
 setDetailTab('history');
 loadDetailHistory(key);
}
function closeDetail(){
 DETAIL_KEY='';
 DETAIL_HISTORY_KEY='';
 DETAIL_HISTORY=null;
 DETAIL_HISTORY_LOADING=false;
 DETAIL_HISTORY_ERROR='';
 DETAIL_SIMILAR=null;
 DETAIL_SIMILAR_LOADING=false;
 DETAIL_SIMILAR_ERROR='';
 DETAIL_SIMILAR_KEY='';
 document.querySelector('#detailPanel').classList.remove('open');
}
function setDetailTab(tab){
 DETAIL_TAB=tab==='similar'?'similar':'history';
 document.querySelector('#detailHistoryView').hidden=DETAIL_TAB!=='history';
 document.querySelector('#detailSimilarView').hidden=DETAIL_TAB!=='similar';
 document.querySelector('#detailHistoryTab').classList.toggle('active',DETAIL_TAB==='history');
 document.querySelector('#detailSimilarTab').classList.toggle('active',DETAIL_TAB==='similar');
 if(DETAIL_TAB==='similar')renderSimilarPanel();
}

const BOTEX_AUTO_MARKETS=['MS1','MSX','MS2','KGV','KGY','0,5A','0,5Ü','1,5A','1,5Ü','2,5A','2,5Ü','3,5A','3,5Ü'];
const BOTEX_AUTO_TOLERANCES=[0.01,0.03,0.05,0.10,0.20];

function renderBotExAutoResults(results){
 const output=document.querySelector('#botExAutoOutput');
 if(!output)return;
 output.innerHTML=results.map(item=>{
  const heading=(item.mode==='exact'?'TAM DAKİKA':'OTOMATİK ±5 DK')+' · ±'+String(item.tolerance).replace('.',',');
  if(item.error)return '<section class="botex-result-card"><h5>'+esc(heading)+'</h5><div class="botex-error">Analiz hatası: '+esc(item.error)+'</div></section>';
  const result=item.result||{}, summary=result.summary||{}, matches=result.matches||[];
  const probs=summary.historical_probabilities||{}, reliability=probs.sample_reliability||{};
  const counts=[
   ['Eşleşme',summary.count||0],['Tam',summary.exact_count||0],
   ['Yakın',summary.similar_count||0],['Örneklem',probs.sample_count||0]
  ].map(x=>'<div class="botex-count"><b>'+esc(x[1])+'</b>'+esc(x[0])+'</div>').join('');
  const marketCards=(probs.markets||[]).map(group=>
   '<div class="botex-market"><b>'+esc(group.label)+'</b>'+
   (group.options||[]).map(option=>'<div>'+esc(option.label)+': <strong>'+
    (option.pct===null||option.pct===undefined?'—':'%'+esc(option.pct))+
     '</strong> <small>('+esc(option.count)+'/'+esc(probs.sample_count||0)+') · %95 GA '+
     (option.ci95_low===null||option.ci95_low===undefined?'—':'%'+esc(option.ci95_low)+'–%'+esc(option.ci95_high))+
     '</small></div>').join('')+
   '</div>'
  ).join('');
  const goalStats=summary.next_goal_window_stats||{};
  const goalCards=[5,10,15].map(window=>{
   const stat=goalStats[window]||goalStats[String(window)]||{};
   return '<div class="botex-market"><b>Sonraki '+window+' dk gol</b>'+
    (stat.sample_count?esc(stat.goal_count)+'/'+esc(stat.sample_count)+' · %'+esc(stat.pct):'— · Veri yok')+
    '</div>';
  }).join('');
  const matchRows=matches.map(match=>'<tr><td>'+esc(match.date)+' '+esc(match.time)+'</td>'+
   '<td>'+esc(match.home)+' – '+esc(match.away)+'</td>'+
   '<td>'+esc(match.matched_minute||result.minute||'')+'</td>'+
   '<td>'+esc(match.minute_score)+'</td><td>'+esc(match.final_score)+'</td>'+
   '<td>%'+esc(match.odds_similarity_score??'—')+'</td><td>%'+esc(match.movement_similarity_score??'—')+'</td><td>%'+esc(match.similarity_score??'—')+'</td></tr>').join('');
  const sampleText=esc(reliability.label||'Değerlendirilemedi');
  return '<section class="botex-result-card"><h5>'+esc(heading)+'</h5>'+
   '<div class="similar-note">Hedef DK'+esc(result.minute||'—')+
   ' · Arşiv DK'+esc(result.min_minute)+'–DK'+esc(result.max_minute)+
   ' · Kullanılan market: '+esc((result.target_markets||0))+'/13</div>'+
   '<div class="botex-counts">'+counts+'</div>'+
   '<div class="similar-note">Örneklem güvenilirliği: <b>'+sampleText+'</b></div>'+
   '<div class="botex-markets">'+marketCards+goalCards+'</div>'+
   '<div class="similar-note">Tarihsel frekanslar gerçekleşmiş final skorlarından hesaplanır; tahmin veya garanti değildir. %95 Wilson güven aralıkları mevcut manuel analiz kartlarında ayrıntılı olarak gösterilir.</div>'+
   '<div class="botex-matches"><table><thead><tr><th>Tarih</th><th>Tarihsel maç</th><th>Eşleşen DK</th><th>DK skoru</th><th>Final</th><th>Oran puanı</th><th>Hareket puanı</th><th>Toplam puan</th></tr></thead>'+
   '<tbody>'+(matchRows||'<tr><td colspan="8">Bu koşullarda eşleşme bulunamadı.</td></tr>')+
   '</tbody></table></div></section>';
 }).join('');
}

async function runBotExAutoAnalysis(){
 const key=DETAIL_KEY;
 const minuteSelect=document.querySelector('#similarMinute');
 const minute=minuteSelect.options.length?minuteSelect.options[minuteSelect.options.length-1].value:'';
 const status=document.querySelector('#botExAutoStatus');
 const output=document.querySelector('#botExAutoOutput');
 const button=document.querySelector('#botExAutoRun');
 if(!key){status.textContent='Önce analiz edilecek maçı seç.';return;}
 const minuteMatch=String(minute||'').match(/^(\d+)(?:\+(\d+))?$/);
 if(!minuteMatch){status.textContent='Seçilen maç için geçerli dakika/oran kaydı bulunamadı.';return;}
 const targetMinute=Number(minuteMatch[1])+Number(minuteMatch[2]||0);
 if(!Number.isInteger(targetMinute)||targetMinute<1||targetMinute>130){status.textContent='Seçilen dakika aralık dışında.';return;}
 const minMinute=Math.max(1,targetMinute-5);
 const maxMinute=Math.min(130,targetMinute+5);
 const analyses=[];
 button.disabled=true;
 output.innerHTML='';
 try{
  const total=BOTEX_AUTO_TOLERANCES.length*2;
  let completed=0;
  for(const tolerance of BOTEX_AUTO_TOLERANCES){
   for(const mode of ['exact','range']){
    if(DETAIL_KEY!==key)return;
    completed++;
    status.textContent='Bot-Ex analiz ediyor… '+completed+'/'+total+
     ' · '+(mode==='exact'?'Tam dakika':'±5 dakika')+
     ' · ±'+String(tolerance).replace('.',',');
    const params=new URLSearchParams({
     key:key,minute:minute,tolerance:String(tolerance),
     markets:BOTEX_AUTO_MARKETS.join('|'),limit:'0'
    });
    if(mode==='range'){
     params.set('min_dk',String(minMinute));
     params.set('max_dk',String(maxMinute));
    }
    try{
     const response=await fetch('/api/similar-matches?'+params.toString());
     const payload=await response.json().catch(()=>({}));
     if(!response.ok)throw new Error(payload.error||('HTTP '+response.status));
     analyses.push({mode,tolerance,result:payload});
    }catch(error){
     analyses.push({mode,tolerance,error:String(error)});
    }
   }
   renderBotExAutoResults(analyses);
  }
  if(DETAIL_KEY===key){
   status.textContent='Analiz tamamlandı · '+analyses.length+'/'+total+
    ' tarama · 13 market · 5 tolerans · Tam dakika ve ±5 dakika.';
   renderBotExAutoResults(analyses);
  }
 }finally{
  button.disabled=false;
 }
}

async function runSimilarMatches(){
 const key=DETAIL_KEY;
 const minute=document.querySelector('#similarMinute').value;
 const minMinuteRaw=document.querySelector('#similarMinMinute').value.trim();
 const maxMinuteRaw=document.querySelector('#similarMaxMinute').value.trim();
 const tolerance=document.querySelector('#similarTolerance').value;
 const output=document.querySelector('#similarOutput');
 const rangeOutput=document.querySelector('#similarRangeOutput');
 const markets=Array.from(document.querySelectorAll('.similarMarket:checked')).map(el=>el.value);
 if(!key||!minute){output.textContent='Karşılaştırılabilir dakika kaydı bulunamadı.';return;}
 if(!markets.length){output.textContent='Karşılaştırma için en az bir market seç.';return;}
 const hasMin=minMinuteRaw!=='',hasMax=maxMinuteRaw!=='';
 let rangeMessage='';
 let rangeParams=null;
 if(hasMin!==hasMax){
  rangeMessage='Aralık analizi için Min DK ve Max DK alanlarının ikisini de doldur.';
 }else if(hasMin&&hasMax){
  const minMinute=Number(minMinuteRaw),maxMinute=Number(maxMinuteRaw);
  if(!Number.isInteger(minMinute)||!Number.isInteger(maxMinute)||minMinute<1||maxMinute>130||minMinute>maxMinute){
   rangeMessage='Geçersiz aralık. Min DK ve Max DK 1–130 arasında tam sayı olmalı; Min DK, Max DK değerini aşamaz.';
  }else{
   rangeParams={min_dk:String(minMinute),max_dk:String(maxMinute)};
  }
 }else{
  rangeMessage='Dakika aralığı analizi için Min DK ve Max DK alanlarını elle doldur.';
 }
 DETAIL_SIMILAR=null;DETAIL_SIMILAR_ERROR='';DETAIL_SIMILAR_LOADING=true;DETAIL_SIMILAR_KEY=key;
 renderSimilarPanel();
 try{
  const base={key:key,minute:minute,tolerance:tolerance,markets:markets.join('|')};
  const exactParams=new URLSearchParams(base);
  const requests=[fetch('/api/similar-matches?'+exactParams.toString())];
  if(rangeParams){
   const rangeQuery=new URLSearchParams({...base,...rangeParams});
   requests.push(fetch('/api/similar-matches?'+rangeQuery.toString()));
  }
  const responses=await Promise.all(requests);
  const payloads=await Promise.all(responses.map(response=>response.json().catch(()=>({}))));
  if(!responses[0].ok)throw new Error(payloads[0].error||('Tam dakika HTTP '+responses[0].status));
  if(rangeParams&&!responses[1].ok)throw new Error(payloads[1].error||('Aralık analizi HTTP '+responses[1].status));
  if(DETAIL_KEY!==key)return;
  DETAIL_SIMILAR={exact:payloads[0],range:rangeParams?payloads[1]:null,rangeMessage:rangeMessage};
 }catch(error){
  if(DETAIL_KEY!==key)return;
  DETAIL_SIMILAR_ERROR=String(error);
 }finally{
  if(DETAIL_KEY===key){DETAIL_SIMILAR_LOADING=false;renderSimilarPanel();}
 }
}

function renderSimilarPanel(){
 const output=document.querySelector('#similarOutput');
 const rangeOutput=document.querySelector('#similarRangeOutput');
 if(!output||!rangeOutput)return;
 if(DETAIL_SIMILAR_LOADING){
  output.textContent='Tam dakika analizi çalışıyor...';
  rangeOutput.textContent='Girilen dakika aralığı CANORAN arşivinde taranıyor...';
  return;
 }
 if(DETAIL_SIMILAR_ERROR){
  output.textContent='Analiz hatası: '+DETAIL_SIMILAR_ERROR;
  rangeOutput.textContent='Analiz tamamlanamadı.';
  return;
 }
 const data=DETAIL_SIMILAR_KEY===DETAIL_KEY?DETAIL_SIMILAR:null;
 if(!data){output.textContent='Marketleri ve dakikayı seçip arama başlat.';rangeOutput.textContent='Min DK ve Max DK değerlerini elle girip arama başlat.';return;}
 const renderResult=(container,result,isRange)=>{
  const summary=result.summary||{}, outcomes=summary.outcomes||{}, matches=result.matches||[];
  const goalAfterSample=Number(summary.goal_after_sample_count||0);
  const goalAfterCount=Number(summary.goal_after_count||0);
  const goalAfterValue=goalAfterSample>0
   ?goalAfterCount+'/'+goalAfterSample+' · %'+summary.goal_after_pct
   :'— · Veri yok';
  const cards=[
   ['Eşleşme',summary.count||0],['Tam eşleşme',summary.exact_count||0],
   ['Yakın eşleşme',summary.similar_count||0],
   ['Sonraki dakikalarda gol',goalAfterValue],
   ['MS 1',outcomes['1']||0],['MS X',outcomes.X||0],['MS 2',outcomes['2']||0]
  ];
  const stats=cards.map(item=>'<div class="similar-stat"><b>'+esc(item[1])+'</b><span>'+esc(item[0])+'</span></div>').join('');
  const nextGoalWindowStats=summary.next_goal_window_stats||{};
  const nextGoalCards=[5,10,15].map(window=>{
   const item=nextGoalWindowStats[window]||nextGoalWindowStats[String(window)]||{};
   const value=item.sample_count
    ?item.goal_count+'/'+item.sample_count+' · %'+item.pct
    :'— · Veri yok';
   const interval=item.ci95_low===null||item.ci95_low===undefined
    ?'GA: veri yok'
    :'%95 GA: %'+esc(item.ci95_low)+'–%'+esc(item.ci95_high);
   const reliability=item.sample_reliability||{label:'Değerlendirilemedi'};
   return '<div class="similar-stat"><b>'+esc(value)+'</b>'+
    '<span>Sonraki '+window+' dk gol</span>'+
    '<small>'+interval+' · '+esc(reliability.label)+'</small></div>';
  }).join('');
  const nextGoalBlock='<div class="similar-summary">'+nextGoalCards+'</div>'+
   '<div class="similar-note">Her zaman penceresinin paydası yalnızca sonucu gözlemlenebilen tarihsel maçlardan oluşur. Sonraki gol dakikası kaydedilmiş maçlar ve maç boyunca gol olmadığı final skorla doğrulanan maçlar hesaba katılır. Eksik dakika kaydı nedeniyle zamanlaması belirlenemeyen maçlar dışarıda bırakılır.</div>';
  const probabilities=summary.historical_probabilities||{};
  const probabilityColors=['green','yellow','red','blue','orange'];
  let probabilityColorIndex=0;
  const probabilityCards=(probabilities.markets||[]).map(market=>
   '<div class="similar-prob-card"><div class="similar-prob-card-title">'+esc(market.label)+'</div>'+
   '<div class="similar-prob-options">'+(market.options||[]).map(option=>{
    const rawPct=Number(option.pct);
    const barWidth=option.pct===null||option.pct===undefined||!Number.isFinite(rawPct)?0:Math.max(0,Math.min(100,rawPct));
    const barColor=probabilityColors[probabilityColorIndex++%probabilityColors.length];
    const intervalText=option.ci95_low===null||option.ci95_low===undefined
     ?'GA: veri yok'
     :'%95 GA: %'+esc(option.ci95_low)+'–%'+esc(option.ci95_high);
    return '<div class="similar-prob-option"><span class="similar-prob-option-label">'+esc(option.label)+'</span>'+
     '<b>'+(option.pct===null||option.pct===undefined?'—':'%'+esc(option.pct))+'</b>'+
     '<small>'+esc(option.count)+'/'+esc(probabilities.sample_count||0)+' · '+intervalText+'</small>'+
     '<div class="similar-prob-track"><span class="similar-prob-fill color-'+barColor+'" style="width:'+barWidth+'%"></span></div></div>';
   }).join('')+'</div></div>'
  ).join('');
  const sampleReliability=probabilities.sample_reliability||{label:'Değerlendirilemedi',description:'Örneklem bilgisi bulunamadı.'};
  const probabilityBlock='<div class="similar-probability-wrap">'+
   '<div class="similar-probability-heading">Tarihsel sonuç yüzdeleri · '+esc(probabilities.sample_count||0)+' filtrelenmiş maç</div>'+
   '<div class="similar-note"><b>'+esc(sampleReliability.label)+'</b> · '+esc(sampleReliability.description)+'</div>'+
   '<div class="similar-probabilities">'+probabilityCards+'</div>'+
   '<div class="similar-note">Her seçeneğin %95 güven aralığı Wilson yöntemiyle hesaplanır. Aralık, tarihsel frekans tahminindeki belirsizliği gösterir; gelecek maç için garanti veya tahmin aralığı değildir.</div></div>';
  const movementLabel=(movement,selectedMarkets)=>{
   const values=movement&&movement.markets||{};
   const parts=(selectedMarkets||[]).map(market=>{
    const item=values[market];
    if(!item)return '<span>'+esc(market)+': veri yetersiz</span>';
    const sign=item.delta>0?'+':'';
    const arrow=item.direction==='up'?'↑':(item.direction==='down'?'↓':'→');
    return '<span>'+esc(market)+' '+esc(item.from_odds.toFixed(2))+' → '+esc(item.to_odds.toFixed(2))+
     ' ('+sign+esc(item.pct_change)+'%) '+arrow+' · DK'+esc(item.from_minute)+'–DK'+esc(item.to_minute)+'</span>';
   });
   return parts.join(' <span style="color:#718096">|</span> ')||'Seçili market yok';
  };
  const targetMovement=result.target_movement||{};
  const targetMovementBlock='<div class="similar-note"><b>Seçilen maç · Son 5 dakikalık oran hareketi</b><br>'+
   movementLabel(targetMovement,result.selected_markets)+
   '<br><small>Hesaplama yalnızca arşivde bulunan gerçek dakika kayıtları arasından yapılır; eksik dakikalar tamamlanmaz.</small></div>';
  const similarityLabel=item=>{
   const movementScore=item.movement_similarity_score;
   const movementText=movementScore===null||movementScore===undefined
    ?'Hareket puanı yok ('+esc(item.movement_compared_markets||0)+'/'+esc(item.target_markets)+')'
    :'Hareket %'+esc(movementScore)+' ('+esc(item.movement_compared_markets||0)+'/'+esc(item.target_markets)+' market)';
   return '<b>%'+esc(item.similarity_score??'—')+'</b><br><small>Oran %'+esc(item.odds_similarity_score??'—')+' · '+movementText+'</small>';
  };
  const rows=matches.map(item=>'<tr><td>'+esc(item.date)+' '+esc(item.time)+'</td>'+
   '<td>'+esc(item.home)+' - '+esc(item.away)+'</td>'+
   (isRange?'<td>DK'+esc(item.matched_minute)+' ('+(item.minute_diff===0?'aynı dakika':esc(item.minute_diff)+' dk fark')+')</td>':'')+
   '<td>'+esc(item.minute_score)+'</td><td>'+esc(item.final_score)+'</td><td>'+esc(item.outcome)+'</td>'+
   '<td>'+(item.exact?'<span class="exact">Tam</span>':'<span class="approx">Yakın</span>')+'</td>'+
   '<td>'+esc(item.matched_markets)+'/'+esc(item.target_markets)+'</td>'+
   '<td>'+similarityLabel(item)+'</td>'+
   '<td>'+esc(item.next_goal_minute||'Kayıt yok')+'</td>'+
   '<td>'+movementLabel(item.odds_movement,result.selected_markets)+'</td></tr>').join('');
  const minuteInfo=isRange
   ?'Girilen aralık: DK'+esc(result.min_minute)+'–DK'+esc(result.max_minute)
   :'Tam dakika: DK'+esc(result.minute);
  container.innerHTML='<div class="similar-note">'+minuteInfo+' · Oran toleransı ±'+esc(result.tolerance)+' · '+
   esc(result.target_markets)+' seçili market. Yalnızca CANORAN SQLite arşivi kullanılır.</div>'+
   targetMovementBlock+
   probabilityBlock+
   '<div class="similar-summary">'+stats+'</div>'+
   nextGoalBlock+
   '<div class="similar-note">Sıralama: dakika yakınlığı önce; ardından toplam benzerlik puanı. Toplam puan %70 mevcut oran benzerliği + %30 oran hareketi benzerliğidir. Hareket kaydı bulunmayan adaylar elenmez; puanları mevcut oran benzerliği üzerinden hesaplanır.</div>'+
   (result.message?'<div class="similar-note">'+esc(result.message)+'</div>':'')+
   '<div class="similar-results"><table><thead><tr><th>Tarih</th><th>Maç</th>'+
   (isRange?'<th>Eşleşen DK</th>':'')+'<th>DK skoru</th><th>Final</th><th>MS</th><th>Eşleşme</th><th>Market</th><th>Benzerlik puanı</th><th>İlk sonraki gol</th><th>5 dk oran hareketi</th></tr></thead>'+
   '<tbody>'+(rows||'<tr><td colspan="'+(isRange?11:10)+'">Eşleşen tamamlanmış maç yok.</td></tr>')+'</tbody></table></div>';
 };
 renderResult(output,data.exact,false);
 if(data.range)renderResult(rangeOutput,data.range,true);
 else rangeOutput.textContent=data.rangeMessage||'Dakika aralığı girilmedi.';
}

function _minuteOrder(k){
 if(k==='PEN.')return [999,0];
 const m=String(k).match(/^(\d+)(?:\+(\d+))?$/);
 return m?[Number(m[1]),Number(m[2]||0)]:[998,0];
}

async function loadDetailHistory(key){
 if(DETAIL_HISTORY_KEY===key && (DETAIL_HISTORY_LOADING || DETAIL_HISTORY))return;
 DETAIL_HISTORY_KEY=key;
 DETAIL_HISTORY=null;
 DETAIL_HISTORY_ERROR='';
 DETAIL_HISTORY_LOADING=true;
 renderDetail();
 try{
  const response=await fetch('/api/match-history?key='+encodeURIComponent(key));
  const data=await response.json().catch(()=>({}));
  if(!response.ok)throw new Error(data.error||('HTTP '+response.status));
  if(DETAIL_KEY!==key)return;
  DETAIL_HISTORY=data;
 }catch(error){
  if(DETAIL_KEY!==key)return;
  DETAIL_HISTORY_ERROR=String(error);
 }finally{
  if(DETAIL_KEY===key){
   DETAIL_HISTORY_LOADING=false;
   renderDetail();
  }
 }
}

function renderDetail(){
 const rows=LAST_DATA.rows||[];
 const row=rows.find(r=>rowKey(r)===DETAIL_KEY);
 if(!row){closeDetail();return;}
 document.querySelector('#detailTitle').textContent=`${row.home} - ${row.away}`;
 document.querySelector('#detailMeta').innerHTML=`
  ${esc(row.date||'')} ${esc(row.time||'')} · ${esc(row.league||'')}<br>
  Skor: <b>${esc(row.last_score||'')}</b> · DK: <b>${esc(row.minute??'')}</b>
  · Durum: <b>${row.active?'Canlı':'Bitti'}</b>`;

 const market=document.querySelector('#detailMarket').value;
 const history=DETAIL_HISTORY_KEY===DETAIL_KEY?DETAIL_HISTORY:null;
 const archivedDk={};
 (history&&Array.isArray(history.minute_slots)?history.minute_slots:[]).forEach(slot=>{
  archivedDk[String(slot.minute_key)]={SK:slot.sk||'',MIN:slot.minute_display||'',ts:slot.ts||'',...(slot.odds||{})};
 });
 const dk=Object.keys(archivedDk).length?archivedDk:(row.dk||{});
 const keys=Object.keys(dk).sort((a,b)=>{
  const aa=_minuteOrder(a),bb=_minuteOrder(b);
  return aa[0]-bb[0]||aa[1]-bb[1];
 });

 const points=[];
 for(const k of keys){
  const v=toNum(dk[k]&&dk[k][market]);
  if(v!==null)points.push({x:k,y:v});
 }

 const box=document.querySelector('#sparkBox');
 if(points.length<2){
  box.innerHTML=`<div class="lbl"><span>${esc(market)}</span><span>yetersiz veri</span></div>`;
 }else{
  const W=300,H=80,P=8;
  const ys=points.map(p=>p.y);
  const minY=Math.min(...ys),maxY=Math.max(...ys);
  const range=(maxY-minY)||1;
  const stepX=(W-2*P)/(points.length-1);
  const coords=points.map((p,i)=>{
   const x=P+i*stepX;
   const y=H-P-((p.y-minY)/range)*(H-2*P);
   return [x,y];
  });
  const path=coords.map((c,i)=>(i?'L':'M')+c[0].toFixed(1)+' '+c[1].toFixed(1)).join(' ');
  const last=points[points.length-1];
  const first=points[0];
  const trend=last.y>first.y?'up':(last.y<first.y?'dn':'');
  box.innerHTML=`
   <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none">
    <path d="${path}" fill="none" stroke="#38bdf8" stroke-width="2"/>
    ${coords.map(c=>`<circle cx="${c[0].toFixed(1)}" cy="${c[1].toFixed(1)}" r="2" fill="#38bdf8"/>`).join('')}
   </svg>
   <div class="lbl">
    <span>${esc(market)}</span>
    <span class="${trend}">${first.y.toFixed(2)} → ${last.y.toFixed(2)}</span>
   </div>`;
 }

 const tableRows=keys.map(k=>{
  const slot=dk[k]||{};
  const val=slot[market]||'';
  return `<tr><td>DK${esc(k)}</td><td>${esc(slot.SK||'')}</td><td>${esc(val)}</td><td>${esc(slot.ts||'')}</td></tr>`;
 }).join('');
 const archiveStatus=DETAIL_HISTORY_LOADING
  ?'SQLite geçmişi yükleniyor...'
  :DETAIL_HISTORY_ERROR
   ?'SQLite geçmişi okunamadı: '+DETAIL_HISTORY_ERROR
   :history
    ?'SQLite arşivi: '+(history.minute_slots||[]).length+' dakika kaydı · '+(history.snapshots||[]).length+' oran snapshot'
    :'SQLite arşivinde bu maç anahtarı bulunamadı.';
 const snapshotRows=(history&&Array.isArray(history.snapshots)?history.snapshots:[])
  .slice().reverse().slice(0,50).map(s=>{
   const value=s.odds&&s.odds[market]||'';
   return `<tr><td>${esc(s.captured_at||'')}</td><td>${esc(s.minute_key||'')}</td><td>${esc(s.score||'')}</td><td>${esc(value)}</td></tr>`;
  }).join('');
 document.querySelector('#detailTable').innerHTML=`
  <table>
   <thead><tr><th>DK</th><th>SK</th><th>${esc(market)}</th><th>Saat</th></tr></thead>
   <tbody>${tableRows||'<tr><td colspan="4" style="color:#8fa0bc">Veri yok</td></tr>'}</tbody>
  </table>
  <div style="margin:12px 0 6px;color:#8fa0bc;font-size:11px">${esc(archiveStatus)}</div>
  <div style="font-size:12px;font-weight:600;margin:8px 0">SQLite oran snapshot geçmişi (son 50)</div>
  <table>
   <thead><tr><th>Kaydedilme</th><th>DK</th><th>Skor</th><th>${esc(market)}</th></tr></thead>
   <tbody>${snapshotRows||'<tr><td colspan="4" style="color:#8fa0bc">Snapshot kaydı yok</td></tr>'}</tbody>
  </table>`;

 const minuteSelect=document.querySelector('#similarMinute');
 const currentMinute=minuteSelect.value;
 const comparable=keys.filter(k=>{
  const slot=dk[k]||{};
  return COLS.slice(1).filter(m=>toNum(slot[m])!==null).length>=1;
 });
 minuteSelect.innerHTML=comparable.map(k=>'<option value="'+esc(k)+'">DK'+esc(k)+'</option>').join('')
  ||'<option value="">Yeterli oran verisi yok</option>';
 if(comparable.includes(currentMinute))minuteSelect.value=currentMinute;
 else if(comparable.length)minuteSelect.value=comparable[comparable.length-1];
 renderSimilarPanel();
}

function openAlarmModal(){
 document.querySelector('#alarmOverlay').classList.add('open');
 refreshAlarmList();
}
function closeAlarmModal(){
 document.querySelector('#alarmOverlay').classList.remove('open');
}
function toggleAlarmType(){
 const type=document.querySelector('#alarmType').value;
 const movement=type==='movement';
 const goal=type==='goal';
 document.querySelector('#alarmMarketFields').hidden=goal;
 document.querySelector('#alarmThresholdFields').hidden=movement||goal;
 document.querySelector('#alarmMovementFields').hidden=!movement;
}
function refreshAlarmList(){
 const ul=document.querySelector('#alarmList');
 if(!ul)return;
 const items=Object.entries(ALARMS);
 if(!items.length){ul.innerHTML='<li style="color:#8fa0bc">Henüz alarm yok.</li>';return;}
 ul.innerHTML=items.map(([id,a])=>{
  const type=a.type||'threshold';
  let description='';
  if(type==='goal')description='Gol değişimi';
  else if(type==='movement')description=esc(a.market)+' · '+esc(a.direction==='up'?'yükseliş':'düşüş')+' %'+esc(a.pct_change)+' / '+esc(a.window_minutes)+' dk';
  else description=esc(a.market)+' '+esc(a.op)+' '+esc(a.value);
  return '<li><span>'+esc(a.match||"TÜM") + " · " + description + '</span><button class="btn-sm btn-clear" onclick="deleteAlarm(\''+id+'\')">Sil</button></li>';
 }).join('');
}
async function createAlarm(){
 const type=document.querySelector('#alarmType').value;
 const match=document.querySelector('#alarmMatch').value.trim();
 const payload={type,match};
 if(type==='threshold'){
  const value=Number(document.querySelector('#alarmValue').value);
  if(!Number.isFinite(value)){log.textContent='Alarm: değer geçersiz.';return;}
  Object.assign(payload,{market:document.querySelector('#alarmMarket').value,op:document.querySelector('#alarmOp').value,value});
 }else if(type==='movement'){
  const pct_change=Number(document.querySelector('#alarmPctChange').value);
  const window_minutes=Number(document.querySelector('#alarmWindow').value);
  if(!Number.isFinite(pct_change)||!Number.isFinite(window_minutes)){log.textContent='Alarm: hareket parametreleri geçersiz.';return;}
  Object.assign(payload,{market:document.querySelector('#alarmMarket').value,pct_change,window_minutes,direction:document.querySelector('#alarmDirection').value});
 }
 const r=await fetch('/api/alarms',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
 const data=await r.json().catch(()=>({}));
 if(!r.ok){log.textContent='Alarm kaydedilemedi: '+(data.error||r.status);return;}
 ALARMS=data.alarms||{};
 document.querySelector('#alarmMatch').value='';
 refreshAlarmList();
 log.textContent='Alarm kaydedildi.';
}
async function deleteAlarm(id){
 const r=await fetch('/api/alarms/'+encodeURIComponent(id),{method:'DELETE'});
 if(!r.ok)return;
 const data=await r.json();
 ALARMS=data.alarms||{};
 refreshAlarmList();
 log.textContent='Alarm silindi.';
}

function playBeep(){
 if(!soundOn.checked)return;
 try{
  const ctx=new (window.AudioContext||window.webkitAudioContext)();
  const osc=ctx.createOscillator();
  const gain=ctx.createGain();
  osc.type='sine';osc.frequency.value=880;
  gain.gain.setValueAtTime(0.15,ctx.currentTime);
  gain.gain.exponentialRampToValueAtTime(0.001,ctx.currentTime+0.4);
  osc.connect(gain);gain.connect(ctx.destination);
  osc.start();osc.stop(ctx.currentTime+0.4);
 }catch(e){}
}

function showToast(text){
 const box=document.querySelector('#toast');
 const el=document.createElement('div');
 el.className='item';
 el.textContent=text;
 box.appendChild(el);
 setTimeout(()=>{el.style.opacity='0';setTimeout(()=>el.remove(),400);},6000);
 if('Notification' in window && Notification.permission==='granted'){
  try{new Notification('EXOR Alarm',{body:text});}catch(e){}
 }else if('Notification' in window && Notification.permission!=='denied'){
  Notification.requestPermission();
 }
 playBeep();
}

function handleAlarmEvent(ev){
 if(!ev||!ev.id||SEEN_ALARM_EVENT_IDS.has(ev.id))return;
 SEEN_ALARM_EVENT_IDS.add(ev.id);
 if(SEEN_ALARM_EVENT_IDS.size>500){
  const oldest=SEEN_ALARM_EVENT_IDS.values().next().value;
  SEEN_ALARM_EVENT_IDS.delete(oldest);
 }
 // localStorage sekmeler arasında ortak olduğu için aynı olay yalnızca
 // ilk sekmede bildirim üretir. Okuma/yazma senkrondur; yarış penceresi yoktur.
 try{
  const key='exor_alarm_notified_ids';
  const shared=JSON.parse(localStorage.getItem(key)||'[]');
  if(Array.isArray(shared)&&shared.includes(String(ev.id)))return;
  const ids=Array.isArray(shared)?shared:[];
  ids.push(String(ev.id));
  localStorage.setItem(key,JSON.stringify(ids.slice(-1000)));
 }catch(e){}
 showToast(`ALARM: ${ev.match} · ${ev.market} ${ev.value} (${ev.ts})`);
}

async function primeAlarmEvents(){
 try{
  const r=await fetch('/api/alarm-events');
  if(!r.ok)return;
  const data=await r.json();
  for(const ev of data.events||[]){
   if(ev&&ev.id)SEEN_ALARM_EVENT_IDS.add(ev.id);
  }
  ALARM_EVENTS_INITIALIZED=true;
 }catch(e){}
}

async function pollAlarms(){
 try{
  const r=await fetch('/api/alarm-events');
  if(!r.ok)return;
  const data=await r.json();
  const events=data.events||[];
  if(!ALARM_EVENTS_INITIALIZED){
   for(const ev of events){
    if(ev&&ev.id)SEEN_ALARM_EVENT_IDS.add(ev.id);
   }
   ALARM_EVENTS_INITIALIZED=true;
   return;
  }
  for(const ev of events)handleAlarmEvent(ev);
 }catch(e){}
}

function setSseStatus(text,color){
 const el=document.querySelector('#sseStatus');
 if(el){el.textContent=text;el.style.color=color||'#8fa0bc';}
}

function connectSSE(){
 if(SSE_SOURCE){try{SSE_SOURCE.close();}catch(e){}}
 setSseStatus('SSE: bağlanıyor…','#8fa0bc');
 try{
  SSE_SOURCE=new EventSource('/api/stream');
  SSE_SOURCE.onopen=()=>setSseStatus('SSE: bağlı','#34d399');
  SSE_SOURCE.onerror=()=>{
   setSseStatus('SSE: bağlantı koptu, yeniden deneniyor…','#f87171');
   try{SSE_SOURCE.close();}catch(e){}
   if(SSE_RECONNECT_TIMER)clearTimeout(SSE_RECONNECT_TIMER);
   SSE_RECONNECT_TIMER=setTimeout(connectSSE,5000);
  };
  SSE_SOURCE.onmessage=(ev)=>{
   let msg;
   try{msg=JSON.parse(ev.data);}catch(e){return;}
   if(msg.type==='state' && msg.payload){
    render(msg.payload);
   }else if(msg.type==='alarm' && msg.payload){
    handleAlarmEvent(msg.payload);
   }
  };
 }catch(e){
  setSseStatus('SSE: desteklenmiyor','#f87171');
 }
}

async function poll(){
 try{
  const r=await fetch('/api/state');
  render(await r.json());
 }catch(e){
  log.textContent='Sunucu bağlantısı kesildi: '+e;
 }
}

restoreFiltersFromUrl();
poll();
connectSSE();
primeAlarmEvents();
setInterval(poll,15000);
setInterval(()=>{if(!SSE_SOURCE||SSE_SOURCE.readyState!==EventSource.OPEN)pollAlarms();},10000);
</script>
</body>
</html>"""


# =========================================================
# HTML: İSTATİSTİK SAYFASI
# =========================================================

STATS_PAGE = r"""<!doctype html>
<html lang="tr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>EXOR|İstatistik</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Poppins:wght@400;500;600;700&display=swap" rel="stylesheet">
<style>
:root{
 --bg:#090c12;--panel:#111622;--panel2:#171e2e;--line:#253047;
 --txt:#e6edf7;--mut:#8fa0bc;--up:#34d399;--dn:#f87171;--warn:#f59e0b
}
*{box-sizing:border-box}
body{
 margin:0;padding:16px;background:var(--bg);color:var(--txt);
 font:13px/1.45 "Poppins",system-ui,sans-serif
}
.top{display:flex;justify-content:space-between;gap:12px;flex-wrap:wrap;align-items:center;margin-bottom:12px}
h2{margin:0;font-size:17px;font-weight:700;letter-spacing:.4px}
.links a{color:#60a5fa;text-decoration:none;font-size:12px;margin-left:12px}
.links a:hover{text-decoration:underline}
.grid{display:grid;grid-template-columns:repeat(4,minmax(120px,1fr));gap:8px;margin-bottom:12px}
.kpi{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:9px 12px}
.kpi .l{font-size:11px;color:var(--mut);text-transform:uppercase;letter-spacing:.4px}
.kpi .v{font-size:17px;font-weight:700;font-variant-numeric:tabular-nums;margin-top:2px}
.panel{background:var(--panel);border:1px solid var(--line);border-radius:10px;padding:12px;margin-bottom:12px}
.panel h3{margin:0 0 10px;font-size:13px;color:#cbd5e1}
table{border-collapse:collapse;width:100%;font-size:12px}
th,td{border-bottom:1px solid #1e283b;padding:5px 7px;text-align:left}
th{color:#94a3b8;font-weight:600;font-size:11px;text-transform:uppercase}
tr:hover td{background:#182235}
.up{color:var(--up);font-weight:600}
.dn{color:var(--dn);font-weight:600}
.mut{color:var(--mut)}
.bar{height:8px;background:#1e283b;border-radius:4px;overflow:hidden;margin-top:2px}
.bar > div{height:100%;background:#38bdf8}
@media(max-width:700px){.grid{grid-template-columns:repeat(2,minmax(100px,1fr))}}
</style>
</head>
<body>
<div class="top">
 <h2>EXOR | İstatistik</h2>
 <div class="links">
  <a href="/">← Ana sayfa</a>
  <a href="/api/stats" target="_blank">JSON</a>
 </div>
</div>

<div class="grid">
 <div class="kpi"><div class="l">Canlı Maç</div><div class="v" id="sLive">-</div></div>
 <div class="kpi"><div class="l">Toplam Maç</div><div class="v" id="sTotal">-</div></div>
 <div class="kpi"><div class="l">Gol Ortalaması</div><div class="v" id="sGoals">-</div></div>
 <div class="kpi"><div class="l">Skorlu Maç</div><div class="v" id="sScored">-</div></div>
</div>

<div class="panel">
 <h3>Lig Bazında Canlı Maçlar</h3>
 <table>
  <thead><tr><th>Lig</th><th>Canlı</th><th style="width:40%">Dağılım</th></tr></thead>
  <tbody id="leagueBody"><tr><td colspan="3" class="mut">Yükleniyor...</td></tr></tbody>
 </table>
</div>

<div class="panel">
 <h3>Son 60 Dakikada En Çok Düşen Oranlar</h3>
 <table>
  <thead><tr><th>Maç</th><th>Lig</th><th>Market</th><th>İlk</th><th>Son</th><th>%</th></tr></thead>
  <tbody id="downBody"><tr><td colspan="6" class="mut">Yükleniyor...</td></tr></tbody>
 </table>
</div>

<div class="panel">
 <h3>Son 60 Dakikada En Çok Yükselen Oranlar</h3>
 <table>
  <thead><tr><th>Maç</th><th>Lig</th><th>Market</th><th>İlk</th><th>Son</th><th>%</th></tr></thead>
  <tbody id="upBody"><tr><td colspan="6" class="mut">Yükleniyor...</td></tr></tbody>
 </table>
</div>

<div class="panel">
 <h3>Son Alarmlar</h3>
 <table>
  <thead><tr><th>Zaman</th><th>Maç</th><th>Market</th><th>Değer</th><th>Koşul</th><th>Kaynak</th></tr></thead>
  <tbody id="alarmBody"><tr><td colspan="6" class="mut">Yükleniyor...</td></tr></tbody>
 </table>
</div>

<script>
const esc = v => String(v??'').replace(/[&<>"']/g,c=>({
 '&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'
}[c]));

function pctClass(p){return p<0?'dn':(p>0?'up':'');}
function fmtPct(p){return (p>0?'+':'')+p.toFixed(1)+'%';}

async function loadStats(){
 try{
  const r=await fetch('/api/stats');
  const data=await r.json();
  renderStats(data);
 }catch(e){
  console.error(e);
 }
}

function renderStats(data){
 const s=data.summary||{};
 document.querySelector('#sLive').textContent=s.live_matches??'-';
 document.querySelector('#sTotal').textContent=s.total_matches??'-';
 document.querySelector('#sGoals').textContent=(s.avg_goals??'-')+'';
 document.querySelector('#sScored').textContent=s.scored_matches??'-';

 const leagues=s.leagues||[];
 const maxCnt=Math.max(1,...leagues.map(l=>l.cnt||0));
 document.querySelector('#leagueBody').innerHTML=leagues.length
  ? leagues.map(l=>`
    <tr>
     <td>${esc(l.league||'')}</td>
     <td>${l.cnt}</td>
     <td><div class="bar"><div style="width:${(l.cnt/maxCnt*100).toFixed(0)}%"></div></div></td>
    </tr>`).join('')
  : '<tr><td colspan="3" class="mut">Veri yok</td></tr>';

 const mv=data.odds_movement||{down:[],up:[]};
 function mvRows(items){
  if(!items.length)return '<tr><td colspan="6" class="mut">Veri yok</td></tr>';
  return items.map(x=>`
   <tr>
    <td>${esc(x.home||'')} - ${esc(x.away||'')}</td>
    <td class="mut">${esc(x.league||'')}</td>
    <td>${esc(x.market||'')}</td>
    <td>${x.first.toFixed(2)}</td>
    <td>${x.last.toFixed(2)}</td>
    <td class="${pctClass(x.pct)}">${fmtPct(x.pct)}</td>
   </tr>`).join('');
 }
 document.querySelector('#downBody').innerHTML=mvRows(mv.down||[]);
 document.querySelector('#upBody').innerHTML=mvRows(mv.up||[]);

 const alarms=data.alarms_recent||[];
 document.querySelector('#alarmBody').innerHTML=alarms.length
  ? alarms.map(a=>`
    <tr>
     <td class="mut">${esc(a.fired_at||'')}</td>
     <td>${esc(a.match_text||'')}</td>
     <td>${esc(a.market||'')}</td>
     <td>${esc(a.value||'')}</td>
     <td>${esc(a.op||'')} ${esc(a.target||'')}</td>
     <td class="mut">${esc(a.source||'')}</td>
    </tr>`).join('')
  : '<tr><td colspan="6" class="mut">Veri yok</td></tr>';
}

loadStats();
setInterval(loadStats,10000);
</script>
</body>
</html>"""


# =========================================================
# GENEL YARDIMCILAR
# =========================================================

def fmt_odd(v):
    if v is None or v == "":
        return ""

    try:
        n = float(str(v).replace(",", "."))
        return f"{n:.2f}".replace(".", ",") if n >= 1 else ""
    except (ValueError, TypeError):
        return ""


def http_json(url, timeout=15):
    req = Request(url, headers=IDDAA_HEADERS)

    with urlopen(req, timeout=timeout) as resp:
        raw = resp.read()

        if (
            resp.headers.get("Content-Encoding", "").lower() == "gzip"
            or raw[:2] == b"\x1f\x8b"
        ):
            raw = gzip.decompress(raw)

    return json.loads(raw.decode("utf-8", errors="replace"))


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


def _capture_sportradar_response(response):
    """Persist Sportradar responses observed by the existing browser session."""
    if not HAS_DB or not HAS_SPORTRADAR:
        return
    response_url = str(getattr(response, "url", "") or "")
    target = sportradar_mod.classify_feed_url(response_url)
    if not target:
        return

    feed, match_id = target
    captured_at = datetime.now().isoformat(timespec="milliseconds")
    status = getattr(response, "status", None)
    conn = _db_conn()
    if conn is None:
        print(f"[SPORTRADAR DB] {feed} maç={match_id}: SQLite bağlantısı yok.")
        return

    payload = None
    try:
        if int(status or 0) != 200:
            result = sportradar_mod.capture_response(
                conn, response_url, status, None, captured_at
            )
        else:
            try:
                payload = response.json()
            except Exception as exc:
                sportradar_mod.record_feed_error(
                    conn, response_url, f"JSON okunamadı: {exc}",
                    captured_at, http_status=status,
                )
                print(
                    f"[SPORTRADAR HATA] {feed} maç={match_id}: "
                                       f"JSON okunamadı ({type(exc).__name__})."
                )
                return
            result = sportradar_mod.capture_response(
                conn, response_url, status, payload, captured_at
            )
        if feed == "match_info" and payload is not None and result and result.get("captured"):
            with LOCK:
                if result.get("match_saved"):
                    SPORTRADAR_PENDING_INFO.pop(match_id, None)
                else:
                    SPORTRADAR_PENDING_INFO[match_id] = (payload, captured_at)
        if result and result.get("captured"):
            detail = (
                f"istatistik_kaydedildi={result.get('stats_saved')}"
                if feed == "match_detailsextended"
                else (
                    f"değişen_olay={result.get('events_changed')}"
                    if feed == "match_timelinedelta"
                    else "maç_bilgisi_güncellendi"
                )
            )
            print(
                f"[SPORTRADAR] {feed} maç={match_id} "
                f"{detail}"
            )
        elif result:
            print(
                f"[SPORTRADAR HTTP] {feed} maç={match_id} "
                f"durum={result.get('reason')}"
            )
    except Exception as exc:
        try:
            sportradar_mod.record_feed_error(
                conn, response_url, f"{type(exc).__name__}: {exc}",
                captured_at, http_status=status,
            )
        except Exception:
            pass
        print(
            f"[SPORTRADAR HATA] {feed} maç={match_id}: "
            f"{type(exc).__name__}: {str(exc)[:300]}"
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


def _ws_retry_delay(failures):
    """Exponential reconnect backoff, capped to keep recovery responsive."""
    failures = max(1, int(failures))
    return min(2 ** (failures - 1), 30)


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
    """Build per-active-match minute-source diagnostics for the state API."""
    diagnostics = []
    for row in MATRIX.values():
        if not row.get("active"):
            continue

        event_id = str(row.get("event_id") or "")
        ws = _ws_minute_diagnostic(event_id, now=now)
        minute = _normalize_minute(row.get("minute"))
        source = row.get("minute_source")

        if source not in ("websocket", "rest", "carried", "none"):
            if ws["ws_fresh"]:
                source = "websocket"
            elif minute is not None:
                source = "carried"
            else:
                source = "none"

        if ws["ws_fresh"]:
            status = "ws_fresh"
        elif source == "rest":
            status = "rest"
        elif minute is not None:
            status = "carried"
        elif ws["ws_reason"] == "stale":
            status = "ws_stale"
        elif ws["ws_reason"] in ("invalid_timestamp", "future_timestamp", "invalid_minute"):
            status = "ws_invalid"
        elif ws["ws_reason"] == "event_id_missing":
            status = "event_id_missing"
        elif ws["ws_reason"] == "no_ws_record":
            status = "no_ws_record"
        else:
            status = "minute_missing"

        diagnostics.append({
            "event_id": event_id,
            "match": f"{row.get('home') or ''} - {row.get('away') or ''}",
            "minute": minute,
            "minute_source": source,
            "minute_status": status,
            **ws,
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
    # Tek maç/oran girişi: daha geniş market kapsamı sağlayan type=0 akışı.
    # Canlı futbol filtresi sid=1 ve s=1 ile aşağıda uygulanır.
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
                        f"{ccountry} · {cname}"
                        if ccountry else cname
                    )

    except Exception:
        pass

    merged = {}
    errors = []
    debug_samples = []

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

            for event in events:

                if not isinstance(event, dict):
                    continue

                if int(event.get("sid") or 0) != 1:
                    continue

                event_id = str(
                    event.get("i") or event.get("id") or ""
                )

                if not event_id:
                    continue

                if int(event.get("s") or 0) != 1:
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

                # Gerçek sportsbook şeması: skor data.sc[event.i] altında
                # gelir; eski payload biçimindeki event.sc de geriye uyumludur.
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
                    # İddaa event ID ile Sportradar Gismo maç ID aynı kayıtta tutulur.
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

                if len(debug_samples) < 3 and markets:
                    debug_samples.append({
                        "id": event_id,
                        "match": (
                            f"{item['home']} - {item['away']}"
                        ),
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

                if (
                    not previous
                    or len(item["m"]) >= len(previous["m"])
                ):
                    merged[event_id] = item

        except Exception as exc:
            errors.append(
                f"{url.split('?')[0]} -> {exc}"
            )

    if debug_samples:
        try:
            with open(DEBUG_PATH, "w", encoding="utf-8") as f:
                json.dump(
                    debug_samples,
                    f,
                    ensure_ascii=False,
                    indent=2
                )
        except Exception:
            pass

    # Tek canlı futbol endpoint'i başarısızsa eksik listeyi ingest etme.
    # Hata durumunda mevcut maçları yanlışlıkla pasif işaretleme.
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

        st = int(mkt.get("st") or 0)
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


def ingest(events, source_label="iddaa"):
    global LAST_LOG, POLL_COUNT

    cnt = 0
    skipped = 0
    goal_events = 0
    alarm_hits = 0
    seen_keys = set()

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
            # Maçın anahtarı sağlayıcı kimliğidir; saat/takım yazımı değişince
            # aynı maç için ikinci MATRIX satırı açılmaz.
            key = next(
                (
                    existing_key for existing_key, existing_row in MATRIX.items()
                    if event_id and str(existing_row.get("event_id") or "") == event_id
                ),
                event_id or f"{date}|{time_s}|{home}|{away}",
            )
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
            minute_key = _normalize_minute(minute)
            if minute_key is None:
                row["minute"] = None
                skipped += 1
                continue
            row["minute"] = minute_key
            slot = _seed_minute_slot(row, minute_key, now_hhmm)
            _clear_current_minute_market_odds(slot)
            slot["MIN"] = _minute_display(minute_key)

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
                "slot": f"DK{minute_key}",
                "ts": now_hms,
                "score": row.get("last_score", ""),
                "minute": row.get("minute"),
                "odds": dict(parsed),
            })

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
                        # Son snapshot'ı da yaz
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

def fetch_once(mode, url):
    global MOCK_DK

    if mode == "mock":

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

        ingest(events, source_label="mock")

    elif mode == "url" and url:

        events = fetch_iddaa_live(url)
        ingest(events, source_label="url")

    else:

        events = fetch_iddaa_live()
        ingest(events, source_label="iddaa")


def poll_loop(mode, url, interval):
    global LAST_LOG

    while not POLL_STOP.is_set():

        try:
            fetch_once(mode, url)

        except Exception as exc:

            with LOCK:
                LAST_LOG = (
                    f"{datetime.now().strftime('%H:%M:%S')} "
                    f"· Hata: {exc}"
                )

        POLL_STOP.wait(interval)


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
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Canli_DK"
    _write_matrix_sheet(ws, data.get("rows") or [])
    wb.save(xlsx_path)
    try:
        wb.close()
    except Exception:
        pass
    print(
        f"Tamam: {len(data.get('rows') or [])} mac, "
        f"{len(FIXED_MINUTE_KEYS)} dakika grubu -> {xlsx_path}"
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


class Handler(BaseHTTPRequestHandler):

    def log_message(self, *args):
        pass

    def _send(self, code, content_type, body):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):

        path = urlparse(self.path).path

        if path == "/":

            self._send(
                200,
                "text/html; charset=utf-8",
                HTML_PAGE.encode("utf-8")
            )

        elif path == "/stats":

            self._send(
                200,
                "text/html; charset=utf-8",
                STATS_PAGE.encode("utf-8")
            )

        elif path == "/api/similar-matches":

            query = parse_qs(urlparse(self.path).query)
            match_key = (query.get("key") or [""])[0].strip()
            minute_key = (query.get("minute") or [""])[0].strip()
            tolerance_raw = (query.get("tolerance") or ["0.05"])[0].strip()
            market_keys = [
                item.strip() for item in (query.get("markets") or [""])[0].split("|")
                if item.strip()
            ]
            min_minute_raw = (query.get("min_dk") or [""])[0].strip()
            max_minute_raw = (query.get("max_dk") or [""])[0].strip()
            limit_raw = (query.get("limit") or ["500"])[0].strip()
            try:
                result_limit = int(limit_raw)
            except (TypeError, ValueError, OverflowError):
                result_limit = -1
            if result_limit < 0 or result_limit > 500:
                self._send(400, "application/json; charset=utf-8",
                    json.dumps({"error": "limit 0 (tümü) veya 1–500 arasında olmalı."}, ensure_ascii=False).encode("utf-8"))
                return
            if bool(min_minute_raw) != bool(max_minute_raw):
                self._send(
                    400, "application/json; charset=utf-8",
                    json.dumps({"error": "Min DK ve Max DK birlikte girilmeli."}, ensure_ascii=False).encode("utf-8")
                )
                return
            if not match_key or len(match_key) > 512 or not minute_key:
                self._send(
                    400,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "Maç anahtarı ve dakika gerekli."}, ensure_ascii=False).encode("utf-8")
                )
                return
            if not HAS_DB:
                self._send(
                    503,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "SQLite katmanı yüklü değil."}, ensure_ascii=False).encode("utf-8")
                )
                return
            conn = _db_conn()
            if conn is None:
                self._send(
                    503,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "SQLite bağlantısı kurulamadı."}, ensure_ascii=False).encode("utf-8")
                )
                return
            try:
                target_slot = dbmod.get_match_minute_slot(conn, match_key, minute_key)
                if target_slot is None:
                    self._send(
                        404,
                        "application/json; charset=utf-8",
                        json.dumps({"error": "Seçilen dakika için arşiv kaydı bulunamadı."}, ensure_ascii=False).encode("utf-8")
                    )
                    return
                result = dbmod.find_similar_live_matches(
                    conn, match_key, minute_key, target_slot["odds"],
                    tolerance=tolerance_raw, limit=result_limit, market_keys=market_keys,
                    min_minute=min_minute_raw or None,
                    max_minute=max_minute_raw or None,
                    target_score=target_slot["sk"],
                )
                result["target_score"] = target_slot["sk"]
                result["target_markets_detail"] = target_slot["odds"]
            except ValueError as exc:
                self._send(
                    400,
                    "application/json; charset=utf-8",
                    json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
                )
                return
            except Exception as exc:
                self._send(
                    500,
                    "application/json; charset=utf-8",
                    json.dumps({"error": f"Benzer maç analizi yapılamadı: {exc}"}, ensure_ascii=False).encode("utf-8")
                )
                return
            self._send(
                200,
                "application/json; charset=utf-8",
                json.dumps(result, ensure_ascii=False).encode("utf-8")
            )

        elif path == "/api/match-history":

            query = parse_qs(urlparse(self.path).query)
            match_key = (query.get("key") or [""])[0].strip()
            if not match_key or len(match_key) > 512:
                self._send(
                    400,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "Geçerli maç anahtarı gerekli."}, ensure_ascii=False).encode("utf-8")
                )
                return

            if not HAS_DB:
                self._send(
                    503,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "SQLite katmanı yüklü değil."}, ensure_ascii=False).encode("utf-8")
                )
                return

            conn = _db_conn()
            if conn is None:
                self._send(
                    503,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "SQLite bağlantısı kurulamadı."}, ensure_ascii=False).encode("utf-8")
                )
                return

            try:
                history = dbmod.get_match_history(conn, match_key)
            except Exception as exc:
                self._send(
                    500,
                    "application/json; charset=utf-8",
                    json.dumps({"error": f"Maç geçmişi okunamadı: {exc}"}, ensure_ascii=False).encode("utf-8")
                )
                return

            if history is None:
                self._send(
                    404,
                    "application/json; charset=utf-8",
                    json.dumps({"error": "Maç SQLite arşivinde bulunamadı."}, ensure_ascii=False).encode("utf-8")
                )
                return

            self._send(
                200,
                "application/json; charset=utf-8",
                json.dumps(history, ensure_ascii=False).encode("utf-8")
            )

        elif path == "/api/ws-log":

            try:
                query = parse_qs(urlparse(self.path).query)
                limit_raw = (query.get("limit") or ["30"])[0]
                entries = _read_ws_log_tail(limit_raw)
            except ValueError as exc:
                self._send(
                    400,
                    "application/json; charset=utf-8",
                    json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
                )
                return
            except OSError as exc:
                self._send(
                    500,
                    "application/json; charset=utf-8",
                    json.dumps({"error": f"WS log okunamadı: {exc}"}, ensure_ascii=False).encode("utf-8")
                )
                return

            payload = json.dumps(
                {"count": len(entries), "entries": entries},
                ensure_ascii=False
            )
            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )

        elif path == "/api/stats":

            payload = json.dumps(stats_payload(), ensure_ascii=False)
            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )

        elif path == "/api/state":

            with LOCK:
                payload = state_payload_locked()

            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )

        elif path == "/api/stream":

            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()

            q = BUS.subscribe()
            try:
                with LOCK:
                    initial = state_payload_locked()
                try:
                    self.wfile.write(
                        f"data: {json.dumps({'type': 'state', 'payload': json.loads(initial)}, ensure_ascii=False)}\n\n".encode("utf-8")
                    )
                    self.wfile.flush()
                except Exception:
                    pass

                last_keepalive = time.time()
                while True:
                    try:
                        msg = q.get(timeout=1.0)
                        self.wfile.write(f"data: {msg}\n\n".encode("utf-8"))
                        self.wfile.flush()
                        last_keepalive = time.time()
                    except Exception:
                        if time.time() - last_keepalive > 25:
                            try:
                                self.wfile.write(b": keep-alive\n\n")
                                self.wfile.flush()
                                last_keepalive = time.time()
                            except Exception:
                                break
            except (BrokenPipeError, ConnectionResetError):
                pass
            except Exception as exc:
                print(f"[SSE HATA] {exc}")
            finally:
                BUS.unsubscribe(q)
            return

        elif path == "/api/alarms":

            with LOCK:
                payload = json.dumps(
                    {"alarms": ALARMS},
                    ensure_ascii=False
                )

            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )

        elif path == "/api/alarm-events":

            with LOCK:
                events = list(ALARM_EVENTS[-50:])

            payload = json.dumps(
                {"events": events},
                ensure_ascii=False
            )

            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )

        elif path == "/debug":

            if not os.path.exists(DEBUG_PATH):
                self._send(
                    404,
                    "text/plain; charset=utf-8",
                    b"Debug dosyasi henuz olusturulmadi."
                )
                return

            with open(DEBUG_PATH, "rb") as f:
                self._send(
                    200,
                    "application/json; charset=utf-8",
                    f.read()
                )

        elif path == "/download":

            if not os.path.exists(JSON_PATH):
                self._send(
                    404,
                    "text/plain; charset=utf-8",
                    b"JSON henuz olusturulmadi."
                )
                return

            with open(JSON_PATH, "rb") as f:
                data = f.read()

            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/json; charset=utf-8"
            )
            self.send_header(
                "Content-Disposition",
                'attachment; filename="exor-dk-matris.json"'
            )
            self.send_header(
                "Content-Length",
                str(len(data))
            )
            self.end_headers()
            self.wfile.write(data)

        elif path == "/download-csv":

            try:
                query = parse_qs(urlparse(self.path).query)
                needle = (query.get("q") or [""])[0]
                hide_ended_raw = (query.get("hide_ended") or ["1"])[0].strip().lower()
                only_goal_raw = (query.get("only_goal") or ["0"])[0].strip().lower()
                if hide_ended_raw not in ("0", "1", "true", "false"):
                    raise ValueError("hide_ended 0 veya 1 olmalı")
                if only_goal_raw not in ("0", "1", "true", "false"):
                    raise ValueError("only_goal 0 veya 1 olmalı")
                hide_ended = hide_ended_raw in ("1", "true")
                only_goal = only_goal_raw in ("1", "true")
                with LOCK:
                    rows_snapshot = [dict(r) for r in MATRIX.values()]
                filtered_rows = filter_matrix_rows(
                    rows_snapshot, needle, hide_ended, only_goal
                )
                data = export_matrix_csv(filtered_rows)
            except Exception as exc:
                self._send(500, "text/plain; charset=utf-8", str(exc).encode("utf-8"))
                return

            self.send_response(200)
            self.send_header(
                "Content-Type",
                "text/csv; charset=utf-8"
            )
            self.send_header(
                "Content-Disposition",
                'attachment; filename="exor-dk-matris.csv"'
            )
            self.send_header("Content-Length", str(len(data)))
            self.send_header("X-EXOR-Export-Rows", str(len(filtered_rows)))
            self.send_header("X-EXOR-Filter-Hide-Ended", "1" if hide_ended else "0")
            self.send_header("X-EXOR-Filter-Only-Goal", "1" if only_goal else "0")
            self.send_header("X-EXOR-Filter-Query", csv_filter_query_header(needle))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        elif path in ("/download-xlsx", "/download-current-xlsx"):

            try:
                if path == "/download-current-xlsx":
                    if not os.path.exists(XLSX_PATH):
                        self._send(404, "text/plain; charset=utf-8", b"Excel dosyasi henuz olusturulmadi.")
                        return
                    with open(XLSX_PATH, "rb") as f:
                        data = f.read()
                    download_name = "exor-dk-matris.xlsx"
                else:
                    query = parse_qs(urlparse(self.path).query)
                    def parse_filter_datetime(value):
                        if not value:
                            return None
                        try:
                            return datetime.strptime(value, "%Y-%m-%dT%H:%M")
                        except ValueError as exc:
                            raise ValueError("Tarih/saat biçimi geçersiz.") from exc

                    from_value = (query.get("from") or [""])[0]
                    to_value = (query.get("to") or [""])[0]
                    if not from_value or not to_value:
                        raise ValueError("Filtre uygulanmadı: Başlangıç ve bitiş tarih/saatini birlikte gönder.")
                    start_datetime = parse_filter_datetime(from_value)
                    end_datetime = parse_filter_datetime(to_value)
                    if start_datetime > end_datetime:
                        raise ValueError("Başlangıç tarih/saat bitişten sonra olamaz.")
                    output_path = os.path.join(OUT_DIR, "exor-saatlik-arsiv.xlsx")
                    _, backup_count, row_count = export_hourly_backups_to_xlsx(
                        output_path, start_datetime, end_datetime
                    )
                    with open(output_path, "rb") as f:
                        data = f.read()
                    download_name = "exor-saatlik-arsiv.xlsx"
            except FileNotFoundError as exc:
                self._send(404, "text/plain; charset=utf-8", str(exc).encode("utf-8"))
                return
            except ValueError as exc:
                self._send(400, "text/plain; charset=utf-8", str(exc).encode("utf-8"))
                return
            except Exception as exc:
                self._send(500, "text/plain; charset=utf-8", str(exc).encode("utf-8"))
                return

            self.send_response(200)
            self.send_header(
                "Content-Type",
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            )
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="{download_name}"'
            )
            self.send_header("Content-Length", str(len(data)))
            if path == "/download-xlsx":
                self.send_header("X-EXOR-Filter-From", start_datetime.strftime("%Y-%m-%dT%H:%M"))
                self.send_header("X-EXOR-Filter-To", end_datetime.strftime("%Y-%m-%dT%H:%M"))
                self.send_header("X-EXOR-Export-Rows", str(row_count))
                self.send_header("X-EXOR-Backup-Snapshots", str(backup_count))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(data)

        else:

            self._send(
                404,
                "text/plain; charset=utf-8",
                b"Not found"
            )

    def do_POST(self):

        global POLL_THREAD
        global MOCK_DK
        global POLL_COUNT
        global LAST_LOG

        length = int(
            self.headers.get("Content-Length") or 0
        )

        raw_body = (
            self.rfile.read(length).decode("utf-8")
            if length else "{}"
        )

        try:
            body = json.loads(raw_body or "{}")
        except json.JSONDecodeError:
            body = {}

        path = urlparse(self.path).path

        mode = body.get("mode", "iddaa")
        url = (body.get("url") or "").strip()

        try:
            interval = max(
                5,
                min(300, int(body.get("interval") or DEFAULT_POLL_INTERVAL))
            )
        except (ValueError, TypeError):
            interval = DEFAULT_POLL_INTERVAL

        if path == "/api/start":

            POLL_STOP.clear()
            start_sportradar_capture()

            with LOCK:

                if not (
                    POLL_THREAD
                    and POLL_THREAD.is_alive()
                ):

                    POLL_THREAD = threading.Thread(
                        target=poll_loop,
                        args=(mode, url, interval),
                        daemon=True
                    )

                    POLL_THREAD.start()

                LAST_LOG = (
                    "Veri toplama başlatıldı. "
                    "WebSocket dakika dinleyicisi aktif."
                )

        elif path == "/api/stop":

            POLL_STOP.set()

            with LOCK:
                LAST_LOG = "Veri toplama durduruldu."

        elif path == "/api/once":

            try:
                fetch_once(mode, url)

            except Exception as exc:

                with LOCK:
                    LAST_LOG = (
                        f"{datetime.now().strftime('%H:%M:%S')} "
                        f"· Hata: {exc}"
                    )

        elif path == "/api/clear":

            with LOCK:

                MATRIX.clear()
                WS_MINUTES.clear()
                ALARM_EVENTS.clear()
                MOCK_DK = 1
                POLL_COUNT = 0

                try:
                    tmp = WS_STATE_PATH + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump({}, f, ensure_ascii=False, indent=2)
                    os.replace(tmp, WS_STATE_PATH)
                except Exception as exc:
                    print(f"[WS STATE SIFIRLA HATA] {exc}")

                save_json_locked()

                # SQLite tarihsel arşiv kalıcıdır. Bu işlem yalnızca canlı
                # çalışma görünümünü sıfırlar; hiçbir arşiv tablosuna DELETE uygulanmaz.
                LAST_LOG = (
                    "Canlı görünüm sıfırlandı. SQLite maç, dakika ve oran arşivi korundu."
                )

        elif path == "/api/export":

            try:

                export_json_to_xlsx()

                with LOCK:
                    LAST_LOG = (
                        f"Excel oluşturuldu: {XLSX_PATH}"
                    )

            except Exception as exc:

                with LOCK:
                    LAST_LOG = f"Excel hatası: {exc}"

        elif path == "/api/alarms":

            try:
                alarm_data = _normalize_alarm_payload(body)
            except ValueError as exc:
                payload = json.dumps({"error": str(exc)}, ensure_ascii=False).encode("utf-8")
                self._send(400, "application/json; charset=utf-8", payload)
                return

            with LOCK:
                new_signature = _alarm_rule_signature(alarm_data)
                duplicate = next(
                    (
                        existing for existing in ALARMS.values()
                        if _alarm_rule_signature(existing) == new_signature
                    ),
                    None,
                )
                if duplicate is not None:
                    payload = json.dumps({
                        "error": "Aynı alarm kuralı zaten kayıtlı.",
                        "alarms": ALARMS,
                    }, ensure_ascii=False).encode("utf-8")
                    self._send(409, "application/json; charset=utf-8", payload)
                    return

                alarm_id = _alarm_id()
                alarm_data.update({
                    "id": alarm_id,
                    "created_at": datetime.now().isoformat(timespec="seconds"),
                    "last_fired_ts": 0,
                    "last_fired_at": "",
                })
                ALARMS[alarm_id] = alarm_data
                save_alarms_locked()
                payload = json.dumps(
                    {"alarms": ALARMS, "id": alarm_id}, ensure_ascii=False
                )

            self._send(200, "application/json; charset=utf-8", payload.encode("utf-8"))
            return

        else:

            self._send(
                404,
                "application/json; charset=utf-8",
                b'{"error":"Not found"}'
            )
            return

        with LOCK:
            payload = state_payload_locked()

        self._send(
            200,
            "application/json; charset=utf-8",
            payload.encode("utf-8")
        )

    def do_DELETE(self):

        path = urlparse(self.path).path

        if path.startswith("/api/alarms/"):

            alarm_id = path[len("/api/alarms/"):]

            with LOCK:
                if alarm_id in ALARMS:
                    del ALARMS[alarm_id]
                    save_alarms_locked()
                payload = json.dumps(
                    {"alarms": ALARMS},
                    ensure_ascii=False
                )

            self._send(
                200,
                "application/json; charset=utf-8",
                payload.encode("utf-8")
            )
            return

        self._send(
            404,
            "application/json; charset=utf-8",
            b'{"error":"Not found"}'
        )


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