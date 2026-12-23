"""Bounded WebSocket raw-log diagnostics tests."""
import json

import pytest

import exor_dk_server as srv


def test_ws_log_tail_returns_newest_entries_in_original_order(tmp_path, monkeypatch):
    path = tmp_path / "canli_ws_log.jsonl"
    entries = [
        {"captured_at": "t1", "raw": '{"target":"heartbeat"}'},
        {"captured_at": "t2", "raw": '{"target":"currentScore"}'},
        {"captured_at": "t3", "raw": '{"target":"matchStatus"}'},
    ]
    path.write_text(
        "\n".join(json.dumps(item) for item in entries) + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(srv, "WS_LOG_PATH", str(path))

    result = srv._read_ws_log_tail(2)

    assert result == entries[-2:]


def test_ws_log_tail_handles_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(srv, "WS_LOG_PATH", str(tmp_path / "missing.jsonl"))
    assert srv._read_ws_log_tail(30) == []


def test_ws_log_tail_preserves_malformed_line_as_diagnostic(tmp_path, monkeypatch):
    path = tmp_path / "canli_ws_log.jsonl"
    path.write_text('{"captured_at":"ok"}\nnot-json\n', encoding="utf-8")
    monkeypatch.setattr(srv, "WS_LOG_PATH", str(path))

    result = srv._read_ws_log_tail(2)

    assert result[0] == {"captured_at": "ok"}
    assert result[1]["parse_error"] == "Bozuk JSON satırı"
    assert result[1]["raw"] == "not-json"


@pytest.mark.parametrize("limit", [0, 101, "abc", None])
def test_ws_log_tail_rejects_invalid_limit(limit):
    with pytest.raises(ValueError):
        srv._read_ws_log_tail(limit)


def test_ws_log_tail_rejects_float_string_limit():
    with pytest.raises(ValueError):
        srv._read_ws_log_tail("2.5")
