"""Historical live-match similarity and odds-movement algorithms."""
import json
import math
import os
import re
from datetime import datetime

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
