# Canlı SQLite envanteri — 2026-12-25

**Kaynak:** Kullanıcının Windows makinesindeki `KAYITLAR/exor.db`
**Alım yöntemi:** Salt okunur bağlantı; `sqlite_master`, `PRAGMA table_info`, `index_list`, `index_info`, `foreign_key_list`, `integrity_check`, `foreign_key_check`.
**Bu dosya:** Canlı DB'den alınan terminal çıktısının belgelenmiş özeti. DB dosyası veya yedek Git'e eklenmemiştir.

## Doğrulama

- `PRAGMA integrity_check`: `ok`
- `PRAGMA foreign_key_check`: 0 ihlal
- Tablo sayısı: 11
- Kaynak/yedek doğrulamasında 11 tablonun tüm kayıt sayıları eşleşti.

## Canlı tablo ve satır sayıları

| Tablo | Satır |
|---|---:|
| alarms_fired | 21 |
| matches | 329 |
| meta | 2 |
| minute_slots | 22,251 |
| odds_snapshots | 415,341 |
| sportradar_events | 477 |
| sportradar_feed_state | 3 |
| sportradar_match_links | 0 |
| sportradar_matches | 1 |
| sportradar_stats_snapshots | 48 |
| sportradar_stats_state | 1 |

## Canlı şema

### alarms_fired
Kolonlar: `id INTEGER PRIMARY KEY AUTOINCREMENT`, `alarm_id TEXT`, `match_text TEXT`, `league TEXT`, `market TEXT`, `value TEXT`, `op TEXT`, `target TEXT`, `source TEXT`, `fired_at TEXT`.
İndeks: `idx_alarms_fired_at(fired_at)`. FK yok.

### matches
Kolonlar: `id INTEGER PRIMARY KEY AUTOINCREMENT`, `match_key TEXT UNIQUE NOT NULL`, `event_id TEXT`, `date TEXT`, `time TEXT`, `league TEXT`, `home TEXT`, `away TEXT`, `last_score TEXT`, `minute TEXT`, `active INTEGER DEFAULT 1`, `first_seen TEXT`, `last_seen TEXT`, `status TEXT DEFAULT ''`, `sportradar_match_id TEXT`, `sportradar_metadata_json TEXT NOT NULL DEFAULT '{}'`.
İndeksler: `idx_matches_active(active)`, `idx_matches_date(date)`, `idx_matches_league(league)`, kısmi UNIQUE `idx_matches_sportradar_id_unique(sportradar_match_id)` (NULL/boş olmayanlar için), otomatik UNIQUE `match_key`. FK yok.

### meta
Kolonlar: `key TEXT PRIMARY KEY`, `value TEXT`. FK yok.

### minute_slots
Kolonlar: `id INTEGER PRIMARY KEY AUTOINCREMENT`, `match_id INTEGER NOT NULL`, `minute_key TEXT NOT NULL`, `ts TEXT`, `minute_display TEXT`, `sk TEXT`, `odds_json TEXT`, `updated_at TEXT`, `minute_num INTEGER`.
Constraint: UNIQUE(`match_id`, `minute_key`); FK `match_id -> matches.id ON DELETE CASCADE`.
İndeksler: `idx_slots_match(match_id)`, `idx_slots_match_minute(match_id, minute_num)`, `idx_slots_minute(minute_key)`, `idx_slots_minute_match(minute_num, match_id)`.

### odds_snapshots
Kolonlar: `id INTEGER PRIMARY KEY AUTOINCREMENT`, `match_id INTEGER NOT NULL`, `captured_at TEXT NOT NULL`, `minute_key TEXT`, `score TEXT`, `odds_json TEXT`.
FK `match_id -> matches.id ON DELETE CASCADE`. İndeksler: `idx_snapshots_captured(captured_at)`, `idx_snapshots_match(match_id)`.

### sportradar_events
Kolonlar: `match_id TEXT NOT NULL`, `event_id TEXT NOT NULL`, `event_type TEXT`, `event_name TEXT`, `event_time INTEGER`, `event_seconds INTEGER`, `team TEXT`, `disabled INTEGER NOT NULL DEFAULT 0`, `injury_time INTEGER`, `updated_uts TEXT`, `payload_json TEXT NOT NULL`, `first_seen_at TEXT NOT NULL`, `last_seen_at TEXT NOT NULL`.
PK(`match_id`, `event_id`). İndeks: `idx_sr_events_match_time(match_id, event_seconds, event_time)`.

### sportradar_feed_state
Kolonlar: `feed_name TEXT PRIMARY KEY`, `last_match_id TEXT`, `last_http_status INTEGER`, `last_success_at TEXT`, `last_error TEXT NOT NULL DEFAULT ''`, `response_count INTEGER NOT NULL DEFAULT 0`.

### sportradar_match_links
Kolonlar: `sportradar_match_id TEXT PRIMARY KEY`, `iddaa_event_id TEXT NOT NULL UNIQUE`, `score INTEGER NOT NULL`, `evidence_json TEXT NOT NULL`, `status TEXT NOT NULL DEFAULT 'automatic'`, `created_at TEXT NOT NULL`, `updated_at TEXT NOT NULL`.
İndeks: `idx_sr_match_links_event(iddaa_event_id)` (ayrıca UNIQUE otomatik indeks).

### sportradar_matches
Kolonlar: `match_id TEXT PRIMARY KEY`, `home_team_id TEXT`, `away_team_id TEXT`, `home_team TEXT`, `away_team TEXT`, `country TEXT`, `tournament TEXT`, `season TEXT`, `match_status TEXT`, `period TEXT`, `home_score INTEGER`, `away_score INTEGER`, `played_seconds INTEGER`, `coverage_json TEXT NOT NULL DEFAULT '{}'`, `metadata_json TEXT NOT NULL DEFAULT '{}'`, `captured_at TEXT NOT NULL`.

### sportradar_stats_snapshots
Kolonlar: `id INTEGER PRIMARY KEY AUTOINCREMENT`, `match_id TEXT NOT NULL`, `captured_at TEXT NOT NULL`, `match_minute INTEGER`, `period TEXT`, `payload_hash TEXT NOT NULL`, `payload_json TEXT NOT NULL`.
İndeks: `idx_sr_stats_match_time(match_id, captured_at)`.

### sportradar_stats_state
Kolonlar: `match_id TEXT PRIMARY KEY`, `payload_hash TEXT NOT NULL`, `updated_at TEXT NOT NULL`.

## Kaynak DDL belgesiyle farklar

Karşılaştırılan kaynak: `docs/db-inventory.md` (main, 2026-12-25).

1. Canlı DB'de `sportradar_match_links` tablosu var (şu anda 0 satır); statik DDL envanterindeki tablo listesinde bulunmuyor.
2. Statik belgede `matches(event_id)` için migration sonrası kısmi UNIQUE indeks olabileceği yazıyor. Canlı DB'de böyle bir indeks yok. Canlı DB'de yalnızca `sportradar_match_id` için kısmi UNIQUE indeks mevcut.
3. Diğer belgelenmiş temel tablolar, kolonlar ve indeksler canlı PRAGMA çıktısıyla genel olarak örtüşüyor; yukarıdaki iki fark açıkça kaydedildi.
4. Canlı DB'de `minute_slots` ve `odds_snapshots` FK'leri `matches(id)` alanına `ON DELETE CASCADE` ile bağlı. Bu nedenle maç kayıtlarının silinmesi geçmişi de silebilir; Stage 2 kapsamında otomatik silme davranışı ayrıca ele alınmalıdır.

## Stage 1 canlı kanıt durumu

- [x] Gerçek DB integrity kontrolü.
- [x] Foreign key kontrolü.
- [x] Gerçek DB'den ayrı online backup.
- [x] Yedek integrity ve foreign key kontrolü.
- [x] 11 tablo satır sayısının kaynak/yedek karşılaştırması.
- [x] Canlı tablo/kolon/indeks/FK envanteri.
- [x] Statik kaynak envanteriyle farkların kaydı.
- [ ] Windows düzeltmesini içeren PR'nin main'e alınması ve CI kontrolü.
