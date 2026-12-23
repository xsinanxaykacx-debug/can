"""
Dakika matrisi testleri.
Çalıştırma: pytest tests/test_minute_matrix.py -vv
"""
import json
import os
import sys

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import exor_dk_server as srv  # noqa: E402


def _setup_paths(monkeypatch, tmp_path):
    """Tüm kalıcı yolları tmp_path altına yönlendir; KAYITLAR klasörünü oluştur."""
    out_dir = tmp_path / "KAYITLAR"
    out_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(srv, "OUT_DIR", str(out_dir))
    monkeypatch.setattr(srv, "JSON_PATH", str(out_dir / "exor-dk-matris.json"))
    monkeypatch.setattr(srv, "ARCHIVE_JSON_PATH", str(out_dir / "exor-dk-saatlik-arsiv.json"))
    monkeypatch.setattr(srv, "XLSX_PATH", str(out_dir / "exor-dk-matris.xlsx"))
    monkeypatch.setattr(srv, "DEBUG_PATH", str(out_dir / "debug_markets.json"))
    monkeypatch.setattr(srv, "WS_LOG_PATH", str(out_dir / "canli_ws_log.jsonl"))
    monkeypatch.setattr(srv, "WS_STATE_PATH", str(out_dir / "canli_dakikalar.json"))
    monkeypatch.setattr(srv, "ALARMS_PATH", str(out_dir / "alarms.json"))

    return out_dir


@pytest.fixture(autouse=True)
def _clean_globals(monkeypatch, tmp_path):
    """Her testten önce global state'i temizle ve yolları tmp_path'e yönlendir."""
    out_dir = _setup_paths(monkeypatch, tmp_path)

    srv.MATRIX.clear()
    srv.WS_MINUTES.clear()
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()
    srv.POLL_COUNT = 0
    srv.MOCK_DK = 1
    srv.LAST_BACKUP_KEY = ""
    srv.LAST_BACKUP_FILE = ""

    yield out_dir

    srv.MATRIX.clear()
    srv.WS_MINUTES.clear()
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()


# =========================================================
# WS frame -> matris güncelleme
# =========================================================

def _make_row():
    return {
        "date": "2026-12-19",
        "time": "17:00",
        "league": "Test",
        "home": "A",
        "away": "B",
        "event_id": "123",
        "last_score": "1-0",
        "active": True,
        "dk": {
            "65": {"SK": "1-0", "MS1": "2,50", "ts": "10:00"},
        },
        "snapshots": [],
    }


def test_websocket_persists_carried_gaps_even_when_current_cell_exists():
    """
    65. dakika slot'u var, WS 68 gönderiyor.
    66, 67 boşlukları 65'in değerleriyle doldurulmalı,
    mevcut 65 bozulmamalı, 68 güncellenmeli.
    """
    row = _make_row()
    srv.MATRIX["2026-12-19|17:00|A|B"] = row

    frame = json.dumps({
        "target": "currentScore",
        "arguments": [{"id": "123", "min": 68}],
    })

    srv._handle_ws_frame(frame)

    dk = row["dk"]
    assert "66" in dk, "66. dakika boşluğu doldurulmalı"
    assert "67" in dk, "67. dakika boşluğu doldurulmalı"
    assert dk["66"]["SK"] == "1-0"
    assert dk["67"]["MS1"] == "2,50"
    # 65 bozulmadı
    assert dk["65"]["SK"] == "1-0"
    assert dk["65"]["MS1"] == "2,50"
    # 68 oluştu ve MIN yazıldı
    assert "68" in dk
    assert dk["68"]["MIN"] == "68'"
    # Satırın güncel dakikası
    assert row["minute"] == "68"


def test_websocket_updates_existing_minute_cell():
    row = _make_row()
    srv.MATRIX["2026-12-19|17:00|A|B"] = row

    frame = json.dumps({
        "target": "currentScore",
        "arguments": [{"id": "123", "min": 65}],
    })
    srv._handle_ws_frame(frame)

    assert row["dk"]["65"]["MIN"] == "65'"
    assert row["minute"] == "65"


def test_websocket_ignores_unknown_event_id():
    row = _make_row()
    srv.MATRIX["2026-12-19|17:00|A|B"] = row
    before = dict(row["dk"])

    frame = json.dumps({
        "target": "currentScore",
        "arguments": [{"id": "999", "min": 70}],
    })
    srv._handle_ws_frame(frame)

    # Matris değişmedi
    assert row["dk"] == before
    # Ama WS_MINUTES kaydı düştü
    assert "999" in srv.WS_MINUTES
    assert srv.WS_MINUTES["999"]["minute"] == "70"


def test_websocket_state_file_written():
    """WS state dosyası tmp_path altına yazılmalı."""
    row = _make_row()
    srv.MATRIX["2026-12-19|17:00|A|B"] = row

    frame = json.dumps({
        "target": "currentScore",
        "arguments": [{"id": "123", "min": 70}],
    })
    srv._handle_ws_frame(frame)

    assert os.path.exists(srv.WS_STATE_PATH)
    with open(srv.WS_STATE_PATH, "r", encoding="utf-8") as f:
        data = json.load(f)
    assert "123" in data
    assert data["123"]["minute"] == "70"


def test_websocket_log_written():
    """WS log dosyası tmp_path altına yazılmalı."""
    frame = json.dumps({
        "target": "currentScore",
        "arguments": [{"id": "123", "min": 70}],
    })
    srv._handle_ws_frame(frame)

    assert os.path.exists(srv.WS_LOG_PATH)
    with open(srv.WS_LOG_PATH, "r", encoding="utf-8") as f:
        lines = f.readlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["records"] == [{"event_id": "123", "minute": "70"}]


def test_websocket_empty_frame_is_noop():
    srv._handle_ws_frame("")
    srv._handle_ws_frame("   ")
    srv._handle_ws_frame(None)
    assert srv.WS_MINUTES == {}


def test_websocket_non_json_frame_writes_log():
    """Bozuk JSON log'a yine de yazılmalı, hata fırlatmamalı."""
    srv._handle_ws_frame("not json at all")
    assert os.path.exists(srv.WS_LOG_PATH)
    with open(srv.WS_LOG_PATH, "r", encoding="utf-8") as f:
        lines = f.readlines()
    assert len(lines) == 1
    entry = json.loads(lines[0])
    assert entry["records"] == []
    assert entry["parsed_count"] == 0


# =========================================================
# _seed_minute_slot
# =========================================================

def test_seed_slot_carries_previous_values():
    row = {"dk": {"65": {"SK": "1-0", "MS1": "2,50", "ts": "10:00"}}}
    slot = srv._seed_minute_slot(row, "68", "10:05")
    assert slot["SK"] == "1-0"
    assert slot["MS1"] == "2,50"
    assert slot["ts"] == "10:05"
    assert "66" in row["dk"]
    assert "67" in row["dk"]
    assert row["dk"]["66"]["SK"] == "1-0"
    assert row["dk"]["67"]["MS1"] == "2,50"


def test_seed_slot_extra_time_gap():
    row = {"dk": {"90+1": {"SK": "0-0", "ts": "11:00"}}}
    srv._seed_minute_slot(row, "90+4", "11:05")
    assert "90+2" in row["dk"]
    assert "90+3" in row["dk"]
    assert row["dk"]["90+2"]["SK"] == "0-0"


def test_seed_slot_does_not_overwrite_existing():
    row = {"dk": {"65": {"SK": "1-0", "MS1": "2,50", "ts": "10:00"}}}
    srv._seed_minute_slot(row, "66", "10:01")
    assert row["dk"]["66"]["SK"] == "1-0"
    assert row["dk"]["65"]["SK"] == "1-0"