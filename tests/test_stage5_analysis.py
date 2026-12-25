"""Stage 5 mathematical, temporal-leakage, and deterministic batch tests."""
import json

import pytest

from storage import sqlite as db
from matcher.odds import (
    ALLOWED_MARKETS,
    TOLERANCE_WINDOWS,
    _within_tolerance,
    compare_adjacent_minute_odds,
    find_similar_live_matches,
    _historical_result_probabilities,
    _next_goal_window_statistics,
    run_auto_matching,
    wilson_interval,
)


@pytest.fixture
def conn(tmp_path):
    db.close_all()
    connection = db.connect(str(tmp_path / "stage5.sqlite3"))
    try:
        yield connection
    finally:
        db.close_all()


def _add_match(conn, event_id, home, active, status, final_score):
    row = {
        "date": "2026-12-25", "time": "12:00", "league": "Test League",
        "home": home, "away": "Away", "event_id": event_id,
        "last_score": final_score, "minute": "50",
        "active": active, "status": status,
    }
    return db.upsert_match(conn, row, "2026-12-25T12:00:00")


def _slot(conn, match_id, minute, score, odds):
    db.upsert_minute_slot(
        conn, match_id, str(minute),
        {"MIN": f"{minute}'", "SK": score, "MS1": str(odds), "MSX": "3.20"},
        f"2026-12-25T12:{int(minute):02d}:00",
    )


def _seed(conn):
    target_id = _add_match(conn, "target", "Target", True, "live", "1-0")
    candidate_id = _add_match(conn, "candidate", "Candidate", False, "ended", "2-0")
    for minute in (49, 50, 51):
        target_odds = {49: "2.00", 50: "1.95", 51: "1.90"}[minute]
        _slot(conn, target_id, minute, "1-0", target_odds)
    for minute in (49, 50, 51, 52, 53, 54, 55):
        score = "2-0" if minute >= 52 else "1-0"
        odds = "2.01" if minute == 49 else "1.96"
        _slot(conn, candidate_id, minute, score, odds)
    target_key = "2026-12-25|12:00|Target|Away"
    target_slot = db.get_match_minute_slot(conn, target_key, "50")
    return target_id, candidate_id, target_key, target_slot


@pytest.mark.parametrize(
    ("left", "right", "tolerance", "expected"),
    [
        ("2.01", "2.00", 0.01, True),
        ("2,03", "2,00", 0.03, True),
        ("2.05", "2.00", 0.05, True),
        ("2.10", "2.00", 0.10, True),
        ("2.20", "2.00", 0.20, True),
        ("2.0101", "2.00", 0.01, False),
        ("1.99", "2.00", 0.01, True),
        ("0", "2.00", 0.20, False),
        ("nan", "2.00", 0.20, False),
    ],
)
def test_tolerance_windows_are_inclusive_and_decimal_safe(left, right, tolerance, expected):
    assert _within_tolerance(left, right, tolerance) is expected


def test_tolerance_configuration_is_fixed_and_ordered():
    assert TOLERANCE_WINDOWS == (0.01, 0.03, 0.05, 0.10, 0.20)
    assert len(ALLOWED_MARKETS) == 13
    assert len(set(ALLOWED_MARKETS)) == 13


@pytest.mark.parametrize(
    ("successes", "total", "expected"),
    [
        (0, 10, (0.0, 27.8)),
        (5, 10, (23.7, 76.3)),
        (10, 10, (72.2, 100.0)),
        (0, 0, (None, None)),
    ],
)
def test_wilson_95_percent_interval_known_values(successes, total, expected):
    assert wilson_interval(successes, total) == expected


@pytest.mark.parametrize(
    ("successes", "total"),
    [(-1, 10), (11, 10), (1, -1), (True, 1), (1.5, 2)],
)
def test_wilson_rejects_invalid_counts(successes, total):
    with pytest.raises(ValueError):
        wilson_interval(successes, total)


def test_previous_and_next_minute_context_is_explicit_and_next_is_not_scoring_input(conn):
    target_id, _, _, _ = _seed(conn)
    context = compare_adjacent_minute_odds(conn, target_id, "50", ["MS1"])
    assert context["previous"]["minute_key"] == "49"
    assert context["current"]["minute_key"] == "50"
    assert context["next"]["minute_key"] == "51"
    assert context["previous_to_current"]["MS1"]["delta"] == pytest.approx(-0.05)
    assert context["current_to_next"]["MS1"]["delta"] == pytest.approx(-0.05)
    assert context["next_excluded_from_similarity"] is True


def test_next_minute_context_is_reported_but_cannot_change_similarity_score(conn):
    _, candidate_id, target_key, target_slot = _seed(conn)
    before = find_similar_live_matches(
        conn, target_key, "50", target_slot["odds"],
        tolerance=0.05, limit=0, market_keys=["MS1", "MSX"],
        target_score="1-0",
    )
    assert before["summary"]["count"] == 1
    score_before = before["matches"][0]["similarity_score"]

    # Change only a future-minute price. It must not affect same-minute matching
    # or the similarity score calculated from information available at minute 50.
    _slot(conn, candidate_id, 51, "1-0", "9.99")
    after = find_similar_live_matches(
        conn, target_key, "50", target_slot["odds"],
        tolerance=0.05, limit=0, market_keys=["MS1", "MSX"],
        target_score="1-0",
    )
    assert after["summary"]["count"] == 1
    assert after["matches"][0]["similarity_score"] == score_before
    context = after["matches"][0]["minute_context"]
    assert context["next"]["minute_key"] == "51"
    assert context["next_excluded_from_similarity"] is True


def test_batch_runs_all_tolerances_and_modes_in_stable_order(conn):
    _, _, target_key, target_slot = _seed(conn)
    first = run_auto_matching(
        conn, target_key, "50", target_slot["odds"], "1-0",
        market_keys=["MS1", "MSX"],
    )
    second = run_auto_matching(
        conn, target_key, "50", target_slot["odds"], "1-0",
        market_keys=["MS1", "MSX"],
    )
    assert first["analysis_count"] == 10
    assert first["tolerance_windows"] == [0.01, 0.03, 0.05, 0.10, 0.20]
    assert [(item["tolerance"], item["mode"]) for item in first["analyses"]] == [
        (tolerance, mode)
        for tolerance in TOLERANCE_WINDOWS
        for mode in ("exact", "range")
    ]
    assert json.dumps(first, sort_keys=True, ensure_ascii=False) == json.dumps(
        second, sort_keys=True, ensure_ascii=False
    )


def test_batch_exact_mode_is_same_minute_and_range_mode_is_bounded_plus_minus_five(conn):
    _, _, target_key, target_slot = _seed(conn)
    result = run_auto_matching(
        conn, target_key, "50", target_slot["odds"], "1-0",
        market_keys=["MS1"],
    )
    exact, ranged = result["analyses"][:2]
    assert (exact["min_minute"], exact["max_minute"]) == (50, 50)
    assert (ranged["min_minute"], ranged["max_minute"]) == (45, 55)



def test_final_result_probabilities_use_completed_scores_and_wilson_intervals():
    result = _historical_result_probabilities([
        {"final_score": "2-1"},
        {"final_score": "1-1"},
        {"final_score": "0-2"},
        {"final_score": "1-0"},
    ])
    assert result["sample_count"] == 4
    markets = {group["key"]: group for group in result["markets"]}
    ms = {item["key"]: item for item in markets["MS"]["options"]}
    assert (ms["1"]["count"], ms["X"]["count"], ms["2"]["count"]) == (2, 1, 1)
    assert ms["1"]["pct"] == 50.0
    assert ms["1"]["ci95_low"] is not None
    assert ms["1"]["ci95_high"] is not None


def test_next_goal_windows_use_only_fully_observed_denominators():
    result = _next_goal_window_statistics([
        {"next_goal_observation": "goal_recorded", "next_goal_delta": 3,
         "next_goal_observed_through": 15},
        {"next_goal_observation": "goal_recorded", "next_goal_delta": 8,
         "next_goal_observed_through": 15},
        {"next_goal_observation": "no_goal", "next_goal_delta": None,
         "next_goal_observed_through": 15},
        {"next_goal_observation": "goal_recorded", "next_goal_delta": 12,
         "next_goal_observed_through": 10},
    ])
    assert (result[5]["goal_count"], result[5]["sample_count"]) == (1, 4)
    assert (result[10]["goal_count"], result[10]["sample_count"]) == (2, 4)
    assert (result[15]["goal_count"], result[15]["sample_count"]) == (2, 3)
    assert result[15]["ci95_low"] is not None
