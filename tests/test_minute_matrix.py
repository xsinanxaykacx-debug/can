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
    monkeypatch.setattr(srv, "DB_PATH", str(out_dir / "exor.db"))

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


def test_current_odds_websocket_records_all_changes_in_same_minute(monkeypatch):
    monkeypatch.setattr(srv, "_db_conn", lambda: None)
    row = _make_row()
    row["minute"] = "65"
    srv.MATRIX["2026-12-19|17:00|A|B"] = row
    srv.WS_MINUTES["123"] = {"minute": "65", "updated_at": "2026-12-24T13:00:00"}

    def frame(odd):
        return json.dumps({
            "target": "currentOdds",
            "arguments": [{
                "eid": "123",
                "m": [{
                    "st": 4, "sov": "",
                    "o": [
                        {"n": "1", "odd": odd},
                        {"n": "0", "odd": 3.30},
                        {"n": "2", "odd": 5.10},
                    ],
                }],
            }],
        })

    # Tek WebSocket payload'ına art arda gelen üç fiyat değişimi.
    srv._handle_ws_frame(frame(1.42) + frame(1.38) + frame(1.45) + frame(1.45))

    slot = row["dk"]["65"]
    assert slot["MS1"] == "1,45"
    assert [item["value"] for item in slot["_odds_history"]["MS1"]] == [
        "1,42", "1,38", "1,45"
    ]
    assert srv._market_export_value(slot, "MS1") == "1,42 - 1,38 - 1,45"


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

# =========================================================
# Gercek dakika sinir degerleri ve sabit matris sirasi
# =========================================================

@pytest.mark.parametrize("raw, expected", [
    ("90+1", "90+1"),
    ("90+2", "90+2"),
    ("91", "91"),
    ("92", "92"),
    ("119", "119"),
    ("120", "120"),
    ("120+1", "120+1"),
    ("120+2", "120+2"),
    ("PEN", "PEN."),
    ("PEN.", "PEN."),
    ("penalties", "PEN."),
    ("90+1'", "90+1"),
])
def test_normalize_minute_boundary_values(raw, expected):
    assert srv._normalize_minute(raw) == expected


@pytest.mark.parametrize("raw", [
    None, True, False, "", "90+abc", "90++1", "-1", "181", "181+1",
    "PENALTY TIME",
])
def test_normalize_minute_rejects_invalid_values(raw):
    assert srv._normalize_minute(raw) is None


def test_fixed_minute_columns_have_expected_order_and_count():
    expected = (
        [str(value) for value in range(1, 91)]
        + [f"90+{value}" for value in range(1, 11)]
        + [str(value) for value in range(91, 121)]
        + ["120+1", "120+2", "PEN."]
    )
    assert len(srv.FIXED_MINUTE_KEYS) == 133
    assert srv.FIXED_MINUTE_KEYS == expected
    assert len(set(srv.FIXED_MINUTE_KEYS)) == 133


def test_minute_sort_orders_stoppage_extra_time_and_penalties():
    values = ["PEN.", "120+2", "91", "90+2", "120", "90+1", "120+1", "90"]
    assert sorted(values, key=srv._minute_sort_key) == [
        "90", "90+1", "90+2", "91", "120", "120+1", "120+2", "PEN."
    ]


def test_seed_slot_carries_values_into_120_plus_two_without_overwrite():
    row = {
        "dk": {
            "120": {"SK": "2-1", "MS1": "1,85", "2,5Ü": "1,72", "ts": "12:00"},
            "120+1": {"SK": "2-1", "MS1": "1,80", "2,5Ü": "1,68", "ts": "12:01"},
        }
    }
    slot = srv._seed_minute_slot(row, "120+2", "12:02")
    assert row["dk"]["120+1"]["MS1"] == "1,80"
    assert slot["SK"] == "2-1"
    assert slot["MS1"] == "1,80"
    assert slot["2,5Ü"] == "1,68"
    assert slot["ts"] == "12:02"


def test_seed_slot_penalty_phase_carries_last_extra_time_values():
    row = {
        "dk": {
            "120+2": {"SK": "3-2", "MS2": "4,10", "KGV": "1,25", "ts": "12:10"}
        }
    }
    slot = srv._seed_minute_slot(row, "PEN.", "12:11")
    assert slot["SK"] == "3-2"
    assert slot["MS2"] == "4,10"
    assert slot["KGV"] == "1,25"
    assert slot["ts"] == "12:11"


def test_seed_slot_transition_from_stoppage_to_extra_time_preserves_values():
    row = {
        "dk": {
            "90+10": {"SK": "1-1", "MSX": "2,90", "1,5Ü": "1,40", "ts": "12:20"}
        }
    }
    slot = srv._seed_minute_slot(row, "91", "12:21")
    assert slot["SK"] == "1-1"
    assert slot["MSX"] == "2,90"
    assert slot["1,5Ü"] == "1,40"
    assert slot["ts"] == "12:21"


def test_seed_slot_does_not_overwrite_existing_stoppage_minute_data():
    row = {
        "dk": {
            "90+1": {"SK": "0-0", "MS1": "2,10", "ts": "12:30"},
            "90+2": {"SK": "1-0", "MS1": "2,40", "ts": "12:31"},
        }
    }
    slot = srv._seed_minute_slot(row, "90+3", "12:32")
    assert row["dk"]["90+1"]["SK"] == "0-0"
    assert row["dk"]["90+1"]["MS1"] == "2,10"
    assert row["dk"]["90+2"]["SK"] == "1-0"
    assert row["dk"]["90+2"]["MS1"] == "2,40"
    assert slot["SK"] == "1-0"
    assert slot["MS1"] == "2,40"

def test_websocket_maps_all_boundary_minutes_to_exact_slots(monkeypatch):
    monkeypatch.setattr(srv, "_db_conn", lambda: None)
    row = _make_row()
    srv.MATRIX["2026-12-19|17:00|A|B"] = row

    boundary_minutes = [
        "90+1", "90+2", "91", "120", "120+1", "120+2", "PEN."
    ]
    for minute in boundary_minutes:
        frame = json.dumps({
            "target": "currentScore",
            "arguments": [{"id": "123", "min": minute}],
        })
        srv._handle_ws_frame(frame)

        expected_display = "PEN." if minute == "PEN." else f"{minute}'"
        assert row["minute"] == minute
        assert row["dk"][minute]["MIN"] == expected_display
        assert srv.WS_MINUTES["123"]["minute"] == minute

    # Önceki dakikaların skor ve oranları değişmeden kalmalı.
    assert row["dk"]["65"]["SK"] == "1-0"
    assert row["dk"]["65"]["MS1"] == "2,50"
    for minute in boundary_minutes:
        assert row["dk"][minute]["SK"] == "1-0"
        assert row["dk"][minute]["MS1"] == "2,50"


@pytest.mark.parametrize("minute, expected", [
    ("90+1", "90+1"),
    ("90+2", "90+2"),
    ("91", "91"),
    ("120", "120"),
    ("120+1", "120+1"),
    ("120+2", "120+2"),
    ("PEN.", "PEN."),
    ("90 + 2", "90+2"),
])
def test_websocket_normalizes_boundary_minute_payloads(monkeypatch, minute, expected):
    monkeypatch.setattr(srv, "_db_conn", lambda: None)
    row = _make_row()
    srv.MATRIX["2026-12-19|17:00|A|B"] = row

    frame = json.dumps({
        "target": "currentScore",
        "arguments": [{"id": "123", "min": minute}],
    })
    srv._handle_ws_frame(frame)

    assert row["minute"] == expected
    assert row["dk"][expected]["MIN"] == (
        "PEN." if expected == "PEN." else f"{expected}'"
    )



def test_malformed_market_is_isolated_without_losing_valid_markets():
    raw = {
        "m": [
            {"st": "not-a-number", "sov": "", "o": [{"n": "1", "odd": 2.10}]},
            {"st": 4, "sov": "", "o": [
                {"n": "1", "odd": 2.10},
                {"n": "0", "odd": 3.20},
                {"n": "2", "odd": 4.10},
            ]},
        ]
    }
    assert srv.extract_iddaa_markets(raw) == {
        "MS1": "2,10", "MSX": "3,20", "MS2": "4,10"
    }


@pytest.mark.parametrize("value", ["NaN", "inf", "-inf", 100001, 0.99, None])
def test_invalid_odds_values_are_rejected(value):
    assert srv.fmt_odd(value) == ""


def test_all_thirteen_iddaa_markets_parse_from_provider_schema():
    markets = [{
        "st": 4, "sov": "", "o": [
            {"n": "1", "odd": 2.10}, {"n": "0", "odd": 3.20},
            {"n": "2", "odd": 4.10},
        ],
    }, {
        "st": 131, "sov": "", "o": [
            {"n": "Var", "odd": 1.70}, {"n": "Yok", "odd": 2.00},
        ],
    }]
    for line in ("0.5", "1.5", "2.5", "3.5"):
        markets.append({
            "st": 14, "sov": line, "o": [
                {"n": "Alt", "odd": 1.80}, {"n": "Üst", "odd": 1.90},
            ],
        })

    parsed = srv.extract_iddaa_markets({"m": markets})
    assert set(parsed) == {
        "MS1", "MSX", "MS2", "KGV", "KGY",
        "0,5A", "0,5Ü", "1,5A", "1,5Ü",
        "2,5A", "2,5Ü", "3,5A", "3,5Ü",
    }
    assert len(parsed) == 13
