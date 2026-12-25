"""
EXOR DK sunucu birim testleri.
Çalıştırma: pytest -q
"""
import json
import os
import sys

import pytest

# Proje kökünü sys.path'e ekle
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import exor_dk_server as srv  # noqa: E402


# =========================================================
# _contains_current_odds
# =========================================================

def test_contains_current_odds_detects_signalr_target():
    frame = {
        "target": "currentOdds",
        "arguments": [{"eid": "123", "m": []}],
    }
    assert srv._contains_current_odds(frame) is True


def test_contains_current_odds_detects_nested_frame():
    frame = [{"type": "message", "data": {"event": "currentOdds"}}]
    assert srv._contains_current_odds(frame) is True


def test_contains_current_odds_rejects_other_frames():
    assert srv._contains_current_odds({"target": "currentScore"}) is False
    assert srv._contains_current_odds({"target": "heartbeat"}) is False


def test_find_current_odds_records_extracts_event_markets():
    frame = {
        "target": "currentOdds",
        "arguments": [{
            "eid": "123",
            "m": [{
                "st": 4, "sov": "",
                "o": [
                    {"n": "1", "odd": 1.42},
                    {"n": "0", "odd": 3.30},
                    {"n": "2", "odd": 5.10},
                ],
            }],
        }],
    }
    assert srv._find_current_odds_records(frame) == [
        ("123", {"MS1": "1,42", "MSX": "3,30", "MS2": "5,10"})
    ]


def test_find_current_odds_records_parses_real_signalr_market_schema():
    frame = {
        "type": 1,
        "target": "currentOdds",
        "arguments": [{
            "eid": 3494789,
            "sid": 1,
            "m": [
                {
                    "i": 93548933, "k": "4_1", "s": 1,
                    "o": [
                        {"n": 1, "na": "1", "o": 1.42},
                        {"n": 2, "na": "0", "o": 3.30},
                        {"n": 3, "na": "2", "o": 5.10},
                    ],
                },
                {
                    "i": 93548934, "k": "4_131", "s": 1,
                    "o": [
                        {"n": 1, "na": "Var", "o": 1.72},
                        {"n": 2, "na": "Yok", "o": 2.02},
                    ],
                },
                {
                    "i": 93548935, "k": "4_14", "s": 1, "sov": "2.5",
                    "o": [
                        {"n": 1, "na": "Alt", "o": 1.88},
                        {"n": 2, "na": "Üst", "o": 1.92},
                    ],
                },
                {
                    "i": 93548936, "k": "4_14", "s": 1, "sov": "0.5",
                    "o": [
                        {"n": 1, "na": "Alt", "o": 1.12},
                        {"n": 2, "na": "Üst", "o": 4.80},
                    ],
                },
                {
                    "i": 93548937, "k": "4_14", "s": 1, "sov": "4.5",
                    "o": [
                        {"n": 1, "na": "Alt", "o": 1.40},
                        {"n": 2, "na": "Üst", "o": 2.60},
                    ],
                },
            ],
        }],
    }
    assert srv._find_current_odds_records(frame) == [
        ("3494789", {
            "MS1": "1,42", "MSX": "3,30", "MS2": "5,10",
            "KGV": "1,72", "KGY": "2,02",
            "2,5A": "1,88", "2,5Ü": "1,92",
            "0,5A": "1,12", "0,5Ü": "4,80",
        })
    ]


def test_extract_signalr_markets_ignores_unavailable_and_unselected_lines():
    raw = {
        "sid": 1,
        "m": [
            {
                "k": "4_14", "sov": "1.5",
                "o": [
                    {"na": "Alt", "o": "-"},
                    {"na": "Üst", "o": 2.04},
                ],
            },
            {
                "k": "4_14", "sov": "5.5",
                "o": [
                    {"na": "Alt", "o": 1.20},
                    {"na": "Üst", "o": 4.10},
                ],
            },
        ],
    }
    assert srv.extract_iddaa_markets(raw) == {"1,5Ü": "2,04"}


def test_append_minute_odds_keeps_distinct_prices_in_order():
    slot = {}
    assert srv._append_minute_odds(slot, {"MS1": "1,42"}, "2026-12-24T13:00:01.000")
    assert not srv._append_minute_odds(slot, {"MS1": "1,42"}, "2026-12-24T13:00:02.000")
    assert srv._append_minute_odds(slot, {"MS1": "1,38"}, "2026-12-24T13:00:03.000")
    assert srv._append_minute_odds(slot, {"MS1": "1,45"}, "2026-12-24T13:00:04.000")
    assert slot["MS1"] == "1,45"
    assert [item["value"] for item in slot["_odds_history"]["MS1"]] == [
        "1,42", "1,38", "1,45"
    ]


def test_market_export_value_joins_minute_history_and_falls_back_to_latest():
    slot = {
        "MS1": "1,45",
        "_odds_history": {
            "MS1": [
                {"value": "1,42", "at": "t1"},
                {"value": "1,38", "at": "t2"},
                {"value": "1,45", "at": "t3"},
            ]
        },
    }
    assert srv._market_export_value(slot, "MS1") == "1,42 - 1,38 - 1,45"
    assert srv._market_export_value({"MSX": "3,30"}, "MSX") == "3,30"


def test_export_csv_includes_minute_internal_odds_sequence():
    row = {
        "date": "2026-12-24", "time": "13:00", "league": "Test",
        "home": "A", "away": "B", "last_score": "0-0", "minute": "65",
        "dk": {
            "65": {
                "SK": "0-0", "MS1": "1,45",
                "_odds_history": {
                    "MS1": [
                        {"value": "1,42", "at": "t1"},
                        {"value": "1,38", "at": "t2"},
                        {"value": "1,45", "at": "t3"},
                    ]
                },
            }
        },
    }
    exported = srv.export_matrix_csv([row]).decode("utf-8")
    assert '"1,42 - 1,38 - 1,45"' in exported


def test_export_xlsx_writes_minute_internal_odds_sequence_as_text():
    if not srv.HAS_XLSX:
        pytest.skip("openpyxl kurulu değil")
    row = {
        "date": "2026-12-24", "time": "13:00", "league": "Test",
        "home": "A", "away": "B", "last_score": "0-0", "minute": "65",
        "dk": {
            "65": {
                "ts": "13:05:42",
                "SK": "0-0", "MS1": "1,45",
                "_odds_history": {
                    "MS1": [
                        {"value": "1,42", "at": "t1"},
                        {"value": "1,38", "at": "t2"},
                        {"value": "1,45", "at": "t3"},
                    ]
                },
            }
        },
    }
    wb = srv.openpyxl.Workbook()
    ws = wb.active
    srv._write_matrix_sheet(ws, [row])
    market_columns = [column for column in srv.DK_COLS if column != "MIN"]
    minute_index = srv.FIXED_MINUTE_KEYS.index("65")
    group_start = 8 + minute_index * len(market_columns)
    ms1_column = group_start + market_columns.index("MS1")
    assert ws.cell(1, group_start).value == "DK65"
    assert ws.cell(2, 6).value == "Skor"
    assert ws.cell(3, group_start).value == "13:05"
    assert ws.cell(3, ms1_column).value == "13:05"
    assert ws.cell(4, ms1_column).value == "1,42 - 1,38 - 1,45"
    assert isinstance(ws.cell(4, ms1_column).value, str)
    assert ws.freeze_panes == "H4"
    wb.close()


# =========================================================
# _normalize_minute
# =========================================================

@pytest.mark.parametrize("raw,expected", [
    (65, "65"),
    ("65", "65"),
    ("65'", "65"),
    ("65’", "65"),
    (" 65 ", "65"),
    ("90+2", "90+2"),
    ("90+2'", "90+2"),
    ("90 + 2", "90+2"),
    ("PEN", "PEN."),
    ("PEN.", "PEN."),
    ("pen", "PEN."),
    ("penalties", "PEN."),
    ("penalty", "PEN."),
    (0, "0"),
    (180, "180"),
    (181, None),
    (-1, None),
    ("abc", None),
    (None, None),
    (True, None),
    (False, None),
])
def test_normalize_minute(raw, expected):
    assert srv._normalize_minute(raw) == expected


# =========================================================
# _minute_sort_key
# =========================================================

def test_minute_sort_key_ordering():
    keys = ["1", "2", "10", "45", "90", "90+1", "90+2", "91", "120+1", "PEN."]
    sorted_keys = sorted(keys, key=srv._minute_sort_key)
    assert sorted_keys == [
        "1", "2", "10", "45", "90",
        "90+1", "90+2", "91", "120+1", "PEN."
    ]


# =========================================================
# _minute_display
# =========================================================

@pytest.mark.parametrize("raw,expected", [
    (65, "65'"),
    ("90+2", "90+2'"),
    ("PEN.", "PEN."),
    (None, ""),
    ("abc", ""),
])
def test_minute_display(raw, expected):
    assert srv._minute_display(raw) == expected


# =========================================================
# fmt_odd
# =========================================================

@pytest.mark.parametrize("raw,expected", [
    (2.5, "2,50"),
    ("2.5", "2,50"),
    ("2,5", "2,50"),
    (1.0, "1,00"),
    (1.01, "1,01"),
    (0.99, ""),
    (None, ""),
    ("", ""),
    ("abc", ""),
])
def test_fmt_odd(raw, expected):
    assert srv.fmt_odd(raw) == expected


# =========================================================
# _seed_minute_slot
# =========================================================

def test_seed_slot_carries_previous_values_for_unobserved_minute_gaps():
    row = {"dk": {"65": {"SK": "1-0", "MS1": "2,50", "ts": "10:00"}}}
    slot = srv._seed_minute_slot(row, "68", "10:05")
    assert slot["SK"] == "1-0"
    assert slot["MS1"] == "2,50"
    assert slot["ts"] == "10:05"
    # Boşluk dakikaları dolduruldu: 66, 67
    assert "66" in row["dk"]
    assert "67" in row["dk"]
    assert row["dk"]["66"]["SK"] == "1-0"
    assert row["dk"]["67"]["MS1"] == "2,50"


def test_clear_current_minute_market_odds_removes_stale_values_only():
    slot = {"SK": "0-0", "MIN": "73'", "MS1": "1,28", "1,5A": "1,50"}
    srv._clear_current_minute_market_odds(slot)
    assert slot == {"SK": "0-0", "MIN": "73'"}


def test_clear_current_minute_market_odds_handles_same_minute_repoll():
    slot = {"SK": "0-0", "MS1": "1,28", "1,5A": "1,50"}
    srv._clear_current_minute_market_odds(slot)
    # İddaa bu poll'da Alt marketini sunmuyorsa artık güncel slotta kalmaz.
    assert "MS1" not in slot
    assert "1,5A" not in slot


def test_seed_slot_extra_time_gap():
    row = {"dk": {"90+1": {"SK": "0-0", "ts": "11:00"}}}
    srv._seed_minute_slot(row, "90+4", "11:05")
    assert "90+2" in row["dk"]
    assert "90+3" in row["dk"]
    assert row["dk"]["90+2"]["SK"] == "0-0"


def test_seed_slot_does_not_overwrite_existing():
    row = {"dk": {"65": {"SK": "1-0", "MS1": "2,50", "ts": "10:00"}}}
    srv._seed_minute_slot(row, "66", "10:01")
    # 66'ya ait değerler 65'ten kopyalanır
    assert row["dk"]["66"]["SK"] == "1-0"
    # 65 değişmedi
    assert row["dk"]["65"]["SK"] == "1-0"


# =========================================================
# extract_iddaa_markets
# =========================================================

def _mk_outcome(name, odd):
    return {"n": name, "odd": odd}


def test_extract_markets_ms():
    raw = {"m": [
        {"st": 4, "sov": "", "o": [
            _mk_outcome("1", 2.10),
            _mk_outcome("0", 3.30),
            _mk_outcome("2", 3.50),
        ]}
    ]}
    out = srv.extract_iddaa_markets(raw)
    assert out["MS1"] == "2,10"
    assert out["MSX"] == "3,30"
    assert out["MS2"] == "3,50"


def test_extract_markets_kg():
    raw = {"m": [
        {"st": 131, "sov": "", "o": [
            _mk_outcome("Var", 1.72),
            _mk_outcome("Yok", 2.02),
        ]}
    ]}
    out = srv.extract_iddaa_markets(raw)
    assert out["KGV"] == "1,72"
    assert out["KGY"] == "2,02"


def test_extract_markets_alt_ust():
    raw = {"m": [
        {"st": 14, "sov": "2.5", "o": [
            _mk_outcome("Alt", 1.88),
            _mk_outcome("Üst", 1.88),
        ]}
    ]}
    out = srv.extract_iddaa_markets(raw)
    assert out["2,5A"] == "1,88"
    assert out["2,5Ü"] == "1,88"


def test_extract_markets_ignores_unavailable_dash_outcomes():
    raw = {"m": [
        {"st": 14, "sov": "1.5", "o": [
            _mk_outcome("Alt", "-"),
            _mk_outcome("Üst", 4.06),
        ]}
    ]}
    out = srv.extract_iddaa_markets(raw)
    assert "1,5A" not in out
    assert out["1,5Ü"] == "4,06"


def test_extract_markets_ignores_unknown_st():
    raw = {"m": [
        {"st": 999, "sov": "", "o": [_mk_outcome("1", 2.0)]}
    ]}
    assert srv.extract_iddaa_markets(raw) == {}


# =========================================================
# export_matrix_csv
# =========================================================

def test_export_csv_bom_and_header():
    rows = [{
        "date": "2026-12-19",
        "time": "17:00",
        "league": "Test",
        "home": "A",
        "away": "B",
        "last_score": "1-0",
        "minute": "65",
        "dk": {
            "65": {"SK": "1-0", "MS1": "2,50", "ts": "10:00"}
        },
    }]
    data = srv.export_matrix_csv(rows)
    text = data.decode("utf-8")
    assert text.startswith("\ufeff")
    lines = text.strip().split("\n")
    assert len(lines) == 2
    header = lines[0].lstrip("\ufeff").split(",")
    assert header[:7] == ["Tarih", "Saat", "Lig", "Ev", "Dep", "Son_Skor", "DK"]
    # İlk dakika grubu DK1_...
    assert header[7] == "DK1_SK"
    assert header[8] == "DK1_MS1"


def test_export_csv_escapes_comma_and_quote():
    rows = [{
        "date": "2026-12-19",
        "time": "17:00",
        "league": 'Lig, "özel"',
        "home": "A",
        "away": "B",
        "last_score": "",
        "minute": None,
        "dk": {},
    }]
    data = srv.export_matrix_csv(rows)
    text = data.decode("utf-8")
    line = text.strip().split("\n")[1]
    assert '"Lig, ""özel"""' in line


# =========================================================
# Alarm değerlendirme
# =========================================================

def test_alarm_condition_gt():
    assert srv._alarm_condition("2,50", ">", 2.0) is True
    assert srv._alarm_condition("1,50", ">", 2.0) is False
    assert srv._alarm_condition("abc", ">", 2.0) is False


def test_alarm_condition_lt():
    assert srv._alarm_condition("1,50", "<", 2.0) is True
    assert srv._alarm_condition("2,50", "<", 2.0) is False


def test_alarm_matches_match():
    alarm = {"match": "sassuolo"}
    row = {"league": "Serie A", "home": "Sassuolo", "away": "Parma"}
    assert srv._alarm_matches_match(alarm, row) is True
    row2 = {"league": "Serie A", "home": "Inter", "away": "Milan"}
    assert srv._alarm_matches_match(alarm, row2) is False


def test_evaluate_alarms_fires_and_cooldown(monkeypatch):
    monkeypatch.setattr(srv, "_db_conn", lambda: None)
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()
    alarm_id = "test-1"
    srv.ALARMS[alarm_id] = {
        "id": alarm_id,
        "match": "",
        "market": "MS1",
        "op": ">",
        "value": 2.0,
        "created_at": "2026-01-01T00:00:00",
        "last_fired_ts": 0,
        "last_fired_at": "",
    }
    row = {"league": "L", "home": "A", "away": "B"}
    slot = {"MS1": "2,50"}

    fired = srv.evaluate_alarms_locked(row, slot, source="rest")
    assert len(fired) == 1
    assert fired[0]["market"] == "MS1"

    # Koşul devam ederken REST/WS tekrarları bildirim üretmez.
    fired2 = srv.evaluate_alarms_locked(row, slot, source="rest")
    fired3 = srv.evaluate_alarms_locked(row, slot, source="ws")
    assert len(fired2) == 0
    assert len(fired3) == 0

    # Koşul bozulursa alarm yeniden kurulmalı; tekrar gerçekleşince bir kez çalmalı.
    assert srv.evaluate_alarms_locked(row, {"MS1": "1,50"}, source="rest") == []
    fired4 = srv.evaluate_alarms_locked(row, slot, source="ws")
    assert len(fired4) == 1
    assert fired4[0]["source"] == "ws"

    # Farklı maç aynı alarmı bağımsız tetikleyebilir.
    other_row = {"league": "L", "home": "C", "away": "D"}
    fired5 = srv.evaluate_alarms_locked(other_row, slot, source="rest")
    assert len(fired5) == 1

    # Temizlik
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()


def test_alarm_match_key_prefers_stable_event_id():
    first = {
        "event_id": "3499999", "date": "2026-12-24", "time": "20:00",
        "home": "A", "away": "B",
    }
    second = {
        "event_id": "3499999", "date": "2026-12-24", "time": "20:01",
        "home": "A", "away": "B",
    }
    assert srv._alarm_match_key(first) == srv._alarm_match_key(second)


def test_duplicate_alarm_rules_fire_once_and_share_active_state(monkeypatch):
    monkeypatch.setattr(srv, "_db_conn", lambda: None)
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()
    base = {
        "type": "threshold", "match": "", "market": "MS1",
        "op": ">", "value": 2.0, "last_fired_ts": 0,
    }
    srv.ALARMS["rule-one"] = dict(base, id="rule-one")
    srv.ALARMS["rule-two"] = dict(base, id="rule-two")
    row = {
        "event_id": "3499999", "date": "2026-12-24", "time": "20:00",
        "league": "L", "home": "A", "away": "B",
    }

    fired = srv.evaluate_alarms_locked(row, {"MS1": "3,01"}, source="rest")
    assert len(fired) == 1
    assert fired[0]["alarm_id"] == "rule-one"
    assert srv.evaluate_alarms_locked(
        dict(row, time="20:01"), {"MS1": "3,01"}, source="ws"
    ) == []

    # Koşul bozulunca yeniden kurulmalı; tekrar aşılınca tek alarm üretmeli.
    assert srv.evaluate_alarms_locked(row, {"MS1": "1,50"}, source="rest") == []
    fired_again = srv.evaluate_alarms_locked(
        row, {"MS1": "3,02"}, source="ws"
    )
    assert len(fired_again) == 1

    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()



def test_overlapping_alarm_scopes_emit_one_identical_event(monkeypatch):
    monkeypatch.setattr(srv, "_db_conn", lambda: None)
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()
    # Tüm maçlara açık kural ile Tondela'ya özel kural farklı imzalıdır,
    # ancak aynı maç/oran/koşul için aynı kullanıcı bildirimini üretir.
    common = {
        "type": "threshold", "market": "MS1", "op": ">",
        "value": 3.37, "last_fired_ts": 0,
    }
    srv.ALARMS["all-matches"] = dict(common, id="all-matches", match="")
    srv.ALARMS["tondela-only"] = dict(common, id="tondela-only", match="Tondela")
    row = {
        "event_id": "3500001", "date": "2026-12-24", "time": "00:49",
        "league": "L", "home": "Tondela", "away": "Benfica B",
    }

    fired = srv.evaluate_alarms_locked(row, {"MS1": "3,42"}, source="rest")
    assert len(fired) == 1
    assert len(srv.ALARM_EVENTS) == 1
    assert srv.ALARMS["all-matches"]["_active_conditions"]["event:3500001"] is True
    assert srv.ALARMS["tondela-only"]["_active_conditions"]["event:3500001"] is True
    assert srv.evaluate_alarms_locked(row, {"MS1": "3,42"}, source="rest") == []

    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()

def test_alarm_rule_signature_normalizes_numeric_threshold():
    first = {
        "type": "threshold", "match": "Tondela", "market": "MS1",
        "op": ">", "value": 2.0,
    }
    second = {
        "type": "threshold", "match": " tondela ", "market": "MS1",
        "op": ">", "value": "2.00",
    }
    assert srv._alarm_rule_signature(first) == srv._alarm_rule_signature(second)


def test_evaluate_alarms_no_match():
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()
    srv.ALARMS["a1"] = {
        "id": "a1",
        "match": "fenerbahce",
        "market": "MS1",
        "op": ">",
        "value": 1.0,
        "last_fired_ts": 0,
    }
    row = {"league": "L", "home": "Galatasaray", "away": "Beşiktaş"}
    slot = {"MS1": "2,00"}
    assert srv.evaluate_alarms_locked(row, slot, source="test") == []
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()


# =========================================================
# _find_current_score
# =========================================================

def test_find_current_score_signalr():
    msg = {
        "target": "currentScore",
        "arguments": [{"id": 123, "min": 65}],
    }
    assert srv._find_current_score(msg) == [("123", "65")]


def test_find_finished_event_ids_from_current_score_terminal_state():
    msg = {
        "type": 1,
        "target": "currentScore",
        "arguments": [{"sid": 1, "id": 3490422, "t": 1798063991644, "s": 6, "min": 97}],
    }
    assert srv._find_finished_event_ids(msg) == {"3490422"}


def test_find_finished_event_ids_ignores_nonterminal_score_frames():
    msg = {
        "type": 1,
        "target": "currentScore",
        "arguments": [
            {"sid": 1, "id": 3490422, "min": 96},
            {"sid": 1, "id": 3490423, "s": 1, "min": 90},
        ],
    }
    assert srv._find_finished_event_ids(msg) == set()


def test_find_current_score_nested_data():
    msg = {
        "type": "currentScore",
        "data": {"id": 456, "min": "90+2"},
    }
    assert srv._find_current_score(msg) == [("456", "90+2")]


def test_find_current_score_list():
    msg = [
        {"id": 1, "min": 10},
        {"id": 2, "min": "20"},
    ]
    result = srv._find_current_score(msg)
    assert ("1", "10") in result
    assert ("2", "20") in result


def test_live_terminal_ws_frame_blocks_late_minute_updates(tmp_path, monkeypatch):
    ws_log_path = tmp_path / "canli_ws_log.jsonl"
    ws_state_path = tmp_path / "canli_dakikalar.json"
    monkeypatch.setattr(srv, "WS_LOG_PATH", str(ws_log_path))
    monkeypatch.setattr(srv, "WS_STATE_PATH", str(ws_state_path))
    monkeypatch.setattr(srv, "save_json_locked", lambda: None)
    monkeypatch.setattr(srv, "state_payload_locked", lambda: "{}")
    monkeypatch.setattr(srv, "HAS_DB", False)
    monkeypatch.setattr(srv.BUS, "publish", lambda *_args, **_kwargs: None)

    srv.MATRIX.clear()
    srv.WS_MINUTES.clear()
    srv.FINISHED_EVENT_IDS.clear()
    srv.MATRIX["match"] = {
        "event_id": "3490422",
        "active": True,
        "status": "live",
        "minute": "96",
        "minute_source": "websocket",
        "missing_polls": 0,
        "snapshots": [{"minute": "96"}],
        "dk": {"96": {"MIN": "96"}},
    }
    srv.WS_MINUTES["3490422"] = {"minute": "96", "updated_at": "before"}

    # Terminal marker and minute arrive in the same SignalR frame.
    srv._handle_ws_frame(json.dumps({
        "type": 1,
        "target": "currentScore",
        "arguments": [{
            "sid": 1, "id": 3490422, "s": 6, "min": 97
        }],
    }))

    row = srv.MATRIX["match"]
    assert "3490422" in srv.FINISHED_EVENT_IDS
    assert "3490422" not in srv.WS_MINUTES
    assert row["status"] == "ended"
    assert row["active"] is False
    assert row["minute"] == "96"
    assert row["minute_source"] == "none"
    assert len(row["snapshots"]) == 1

    # A delayed nonterminal minute frame must not reopen or update the match.
    srv._handle_ws_frame(json.dumps({
        "type": 1,
        "target": "currentScore",
        "arguments": [{
            "sid": 1, "id": 3490422, "min": 98
        }],
    }))

    assert row["status"] == "ended"
    assert row["active"] is False
    assert row["minute"] == "96"
    assert row["minute_source"] == "none"
    assert "3490422" not in srv.WS_MINUTES
    assert len(row["snapshots"]) == 1

    srv.MATRIX.clear()
    srv.WS_MINUTES.clear()
    srv.FINISHED_EVENT_IDS.clear()


def test_ingest_does_not_reactivate_terminal_event(monkeypatch):
    monkeypatch.setattr(srv, "save_json_locked", lambda: None)
    monkeypatch.setattr(srv, "HAS_DB", False)
    srv.MATRIX.clear()
    srv.FINISHED_EVENT_IDS.clear()
    srv.FINISHED_EVENT_IDS.add("3490422")
    event = {
        "event_id": "3490422", "date": "2026-12-23", "time": "23:15",
        "home": "Tondela", "away": "Benfica B", "minute": "97",
        "markets": {"MS1": 14.70},
    }

    srv.ingest([event], source_label="iddaa")

    row = next(iter(srv.MATRIX.values()))
    assert row["active"] is False
    assert row["status"] == "ended"
    assert row["snapshots"] == []
    assert row["dk"] == {}

    srv.MATRIX.clear()
    srv.FINISHED_EVENT_IDS.clear()


def test_restore_finished_events_from_existing_ws_log(tmp_path, monkeypatch):
    log_path = tmp_path / "canli_ws_log.jsonl"
    log_path.write_text(
        json.dumps({
            "captured_at": "2026-12-24T01:13:11",
            "raw": json.dumps({
                "type": 1,
                "target": "currentScore",
                "arguments": [{
                    "sid": 1, "id": 3490422, "s": 6, "min": 97
                }],
            }),
        }),
        encoding="utf-8",
    )
    monkeypatch.setattr(srv, "WS_LOG_PATH", str(log_path))
    monkeypatch.setattr(srv, "save_json_locked", lambda: None)
    srv.MATRIX.clear()
    srv.FINISHED_EVENT_IDS.clear()
    srv.MATRIX["match"] = {
        "event_id": "3490422",
        "active": False,
        "minute_source": "websocket",
        "minute": "97",
        "snapshots": [{"minute": "97"}],
        "dk": {"97": {"MIN": "97"}},
    }

    restored = srv._restore_finished_events_from_ws_log_locked()

    assert restored == 1
    assert "3490422" in srv.FINISHED_EVENT_IDS
    assert srv.MATRIX["match"]["status"] == "ended"
    assert srv.MATRIX["match"]["active"] is False
    assert srv.MATRIX["match"]["minute_source"] == "none"
    assert srv.MATRIX["match"]["minute"] == "97"
    assert len(srv.MATRIX["match"]["snapshots"]) == 1

    srv.MATRIX.clear()
    srv.FINISHED_EVENT_IDS.clear()


# =========================================================
# EventBus
# =========================================================

def test_event_bus_publish_and_receive():
    from event_bus import EventBus
    bus = EventBus()
    q = bus.subscribe()
    bus.publish("test", {"a": 1})
    msg = q.get(timeout=1)
    data = json.loads(msg)
    assert data["type"] == "test"
    assert data["payload"] == {"a": 1}
    bus.unsubscribe(q)


def test_event_bus_slow_subscriber_drops_oldest():
    from event_bus import EventBus
    bus = EventBus(max_queue=2)
    q = bus.subscribe()
    bus.publish("t", 1)
    bus.publish("t", 2)
    bus.publish("t", 3)  # kuyruk dolu, en eski atılır
    # İlk mesaj atılmış olmalı
    first = json.loads(q.get(timeout=1))
    assert first["payload"] in (2, 3)
    bus.unsubscribe(q)


# =========================================================
# Alarm türleri: payload doğrulama ve tetikleme
# =========================================================

def test_alarm_payload_threshold_keeps_legacy_default():
    alarm = srv._normalize_alarm_payload({
        "market": "MS1", "op": ">", "value": "2.15"
    })
    assert alarm == {
        "type": "threshold", "match": "", "market": "MS1",
        "op": ">", "value": 2.15,
    }


def test_alarm_payload_goal_needs_no_market_or_value():
    alarm = srv._normalize_alarm_payload({"type": "goal", "match": "Fener"})
    assert alarm == {"type": "goal", "match": "Fener"}


def test_alarm_payload_movement_validates_window_and_direction():
    alarm = srv._normalize_alarm_payload({
        "type": "movement", "market": "MS1",
        "pct_change": 12.5, "window_minutes": 5, "direction": "down",
    })
    assert alarm["type"] == "movement"
    assert alarm["pct_change"] == 12.5
    assert alarm["window_minutes"] == 5
    assert alarm["direction"] == "down"


@pytest.mark.parametrize("payload", [
    {"type": "unknown"},
    {"type": "movement", "market": "MS1", "pct_change": 0, "window_minutes": 5},
    {"type": "movement", "market": "MS1", "pct_change": 10, "window_minutes": 1441},
    {"type": "movement", "market": "MS1", "pct_change": 10, "window_minutes": 5, "direction": "sideways"},
    {"type": "threshold", "market": "MS1", "op": "=", "value": 2},
    {"type": "threshold", "market": "MS1", "op": ">", "value": "NaN"},
])
def test_alarm_payload_rejects_invalid_values(payload):
    with pytest.raises(ValueError):
        srv._normalize_alarm_payload(payload)


def test_goal_alarm_only_fires_on_score_change(monkeypatch):
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()
    monkeypatch.setattr(srv, "_db_conn", lambda: None)
    srv.ALARMS["goal-test"] = {
        "id": "goal-test", "type": "goal", "match": "",
        "last_fired_ts": 0,
    }
    row = {"date": "2026-12-23", "time": "20:00", "league": "L",
           "home": "A", "away": "B", "last_score": "1-0"}
    slot = {"SK": "1-0"}
    assert srv.evaluate_alarms_locked(row, slot, source="test") == []
    fired = srv.evaluate_alarms_locked(
        row, slot, source="rest", goal_changed=True
    )
    assert len(fired) == 1
    assert fired[0]["type"] == "goal"
    assert fired[0]["market"] == "GOL"
    assert fired[0]["value"] == "1-0"
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()


def test_movement_alarm_does_not_require_threshold_value(monkeypatch):
    class FakeRow:
        def __getitem__(self, key):
            return 42

    class FakeCursor:
        def fetchone(self):
            return FakeRow()

    class FakeConnection:
        def execute(self, *_args):
            return FakeCursor()

    conn = FakeConnection()
    monkeypatch.setattr(srv, "_db_conn", lambda: conn)
    monkeypatch.setattr(
        srv.dbmod, "odds_movement_for_match",
        lambda *_args: (2.0, 1.7),
    )
    monkeypatch.setattr(srv, "_db_alarm", lambda *_args: None)
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()
    srv.ALARMS["movement-test"] = {
        "id": "movement-test", "type": "movement", "match": "",
        "market": "MS1", "pct_change": 10, "window_minutes": 5,
        "direction": "down", "last_fired_ts": 0,
    }
    row = {"date": "2026-12-23", "time": "20:00", "league": "L",
           "home": "A", "away": "B"}
    fired = srv.evaluate_alarms_locked(row, {"MS1": "1,70"}, source="rest")
    assert len(fired) == 1
    assert fired[0]["type"] == "movement"
    assert fired[0]["market"] == "MS1"
    assert "-15.0%" in fired[0]["value"]
    # Hareket koşulu devam ettiği sürece sonraki REST/WS çağrıları susturulur.
    assert srv.evaluate_alarms_locked(row, {"MS1": "1,70"}, source="ws") == []
    srv.ALARMS.clear()
    srv.ALARM_EVENTS.clear()


# =========================================================
# UI filtreleri ve CSV dışa aktarımı
# =========================================================

def test_filter_matrix_rows_applies_search_and_hides_ended():
    rows = [
        {"league": "Premier League", "home": "Arsenal", "away": "Chelsea", "active": True, "dk": {}},
        {"league": "Premier League", "home": "Liverpool", "away": "Everton", "active": False, "dk": {}},
        {"league": "La Liga", "home": "Real Madrid", "away": "Sevilla", "active": True, "dk": {}},
    ]
    result = srv.filter_matrix_rows(rows, query="ARSENAL", hide_ended=True)
    assert [row["home"] for row in result] == ["Arsenal"]


def test_filter_matrix_rows_can_include_ended_matches():
    rows = [
        {"league": "L", "home": "A", "away": "B", "active": True, "dk": {}},
        {"league": "L", "home": "C", "away": "D", "active": False, "dk": {}},
    ]
    assert len(srv.filter_matrix_rows(rows, hide_ended=False)) == 2


def test_filter_matrix_rows_only_goal_matches():
    rows = [
        {"home": "Goal", "active": True, "dk": {
            "9": {"SK": "0-0"}, "10": {"SK": "1-0"}, "11": {"SK": "1-0"}
        }},
        {"home": "No Goal", "active": True, "dk": {
            "9": {"SK": "0-0"}, "10": {"SK": "0-0"}
        }},
        {"home": "No Data", "active": True, "dk": {}},
    ]
    result = srv.filter_matrix_rows(rows, hide_ended=False, only_goal=True)
    assert [row["home"] for row in result] == ["Goal"]


def test_filter_matrix_rows_combines_search_status_and_goal_filters():
    rows = [
        {"league": "Serie A", "home": "Roma", "away": "Lazio", "active": True,
         "dk": {"1": {"SK": "0-0"}, "2": {"SK": "1-0"}}},
        {"league": "Serie A", "home": "Milan", "away": "Inter", "active": False,
         "dk": {"1": {"SK": "0-0"}, "2": {"SK": "1-0"}}},
        {"league": "Serie A", "home": "Roma", "away": "Torino", "active": True,
         "dk": {"1": {"SK": "0-0"}, "2": {"SK": "0-0"}}},
    ]
    result = srv.filter_matrix_rows(
        rows, query="roma", hide_ended=True, only_goal=True
    )
    assert [(row["home"], row["away"]) for row in result] == [("Roma", "Lazio")]



def test_filter_url_supports_browser_history_navigation():
    assert 'window.addEventListener(\'popstate\'' in srv.HTML_PAGE
    assert "window.history[method]({exorFilters:true},'',nextUrl)" in srv.HTML_PAGE
    assert 'function restoreFiltersFromUrl()' in srv.HTML_PAGE
    assert 'function onSearchInput()' in srv.HTML_PAGE


def test_csv_filter_query_header_preserves_original_search_case():
    assert srv.csv_filter_query_header("  ARSENAL  ") == "ARSENAL"
    assert srv.csv_filter_query_header("İstanbul") == "%C4%B0stanbul"
    assert srv.csv_filter_query_header("") == ""


def test_csv_export_client_verifies_server_filter_flags():
    assert "X-EXOR-Filter-Hide-Ended" in srv.HTML_PAGE
    assert "X-EXOR-Filter-Only-Goal" in srv.HTML_PAGE
    assert 'X-EXOR-Filter-Query' in srv.HTML_PAGE
    assert "decodedQuery!==(q.value||'').trim()" in srv.HTML_PAGE
    assert "exportHideEnded!==(hideEnded.checked?'1':'0')" in srv.HTML_PAGE
    assert "exportOnlyGoal!==(onlyGoal.checked?'1':'0')" in srv.HTML_PAGE




def test_bot_ex_auto_analysis_runs_all_markets_tolerances_and_minute_ranges():
    from pathlib import Path

    root = Path(__file__).resolve().parents[1]
    source = (root / "ui" / "pages.py").read_text(encoding="utf-8") + (root / "api.py").read_text(encoding="utf-8")
    assert 'id="botExAutoRun"' in source
    assert "function runBotExAutoAnalysis()" in source
    assert "BOTEX_AUTO_MARKETS=['MS1','MSX','MS2','KGV','KGY','0,5A','0,5Ü','1,5A','1,5Ü','2,5A','2,5Ü','3,5A','3,5Ü']" in source
    assert "BOTEX_AUTO_TOLERANCES=[0.01,0.03,0.05,0.10,0.20]" in source
    assert "Math.max(1,targetMinute-5)" in source
    assert "Math.min(130,targetMinute+5)" in source
    assert "minuteSelect.options[minuteSelect.options.length-1].value" in source
    assert "markets:BOTEX_AUTO_MARKETS.join('|')" in source
    assert "for(const mode of ['exact','range'])" in source
    assert 'match(/^(\\\\d+)(?:\\\\+(\\\\d+))?$/.test' not in source
    assert 'tolerance=tolerance_raw, limit=result_limit, market_keys=market_keys,' in source
    assert "markets:BOTEX_AUTO_MARKETS.join('|'),limit:'0'" in source
    assert 'limit 0 (tümü) veya 1–500 arasında olmalı.' in source
    assert "fetch('/api/similar-matches?'+params.toString())" in source


def test_clear_endpoint_never_deletes_sqlite_archive():
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "api.py").read_text(encoding="utf-8")
    start = source.index('elif path == "/api/clear":')
    end = source.index('elif path == "/api/export":', start)
    clear_handler = source[start:end]
    assert "DELETE FROM matches" not in clear_handler
    assert "DELETE FROM minute_slots" not in clear_handler
    assert "DELETE FROM odds_snapshots" not in clear_handler
    assert "SQLite maç, dakika ve oran arşivi korundu" in clear_handler


def test_fetch_iddaa_live_uses_one_match_feed_and_keeps_sportradar_id(monkeypatch, tmp_path):
    calls = []

    def fake_http_json(url, timeout=15):
        calls.append(url)
        if url.endswith("/sportsbook/competitions"):
            return {"data": [{"i": 9, "n": "Stars League", "cid": "IQ"}]}
        if "sportsbook/events" in url:
            return {"data": {
                "events": [{
                    "sid": 1, "s": 1, "i": 3478537, "bri": 77872558,
                    "ci": 9, "d": 1798126200,
                    "hn": "Karbalaa", "an": "Diyala FC",
                    "min": 71,
                    "m": [{"st": 1, "sov": "", "o": [{"n": "1", "o": 2.5}]}],
                }],
                "sc": {
                    "3478537": {
                        "sid": 1, "id": 3478537, "s": 3,
                        "ht": {"r": 0, "c": 0},
                        "at": {"r": 1, "c": 1},
                        "min": 71,
                    }
                },
            }}
        raise AssertionError("Beklenmeyen ikinci maç/veri endpoint'i: " + url)

    monkeypatch.setattr(srv, "http_json", fake_http_json)
    monkeypatch.setattr(srv, "DEBUG_PATH", str(tmp_path / "debug.json"))

    events = srv.fetch_iddaa_live()

    event_urls = [url for url in calls if "/sportsbook/events" in url]
    assert event_urls == [
        "https://sportsbookv2.iddaa.com/sportsbook/events?st=1&type=0&version=0"
    ]
    assert len(events) == 1
    assert events[0]["event_id"] == "3478537"
    assert events[0]["sportradar_match_id"] == "77872558"
    assert events[0]["home"] == "Karbalaa"
    assert events[0]["away"] == "Diyala FC"
    assert srv._extract_live_score(events[0]) == "0-1"
    assert events[0]["minute"] == "71"
