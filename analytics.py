"""Read-only aggregate analytics queries over the SQLite archive."""
import json
from datetime import datetime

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
