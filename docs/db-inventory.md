# SQLite güvenlik başlangıç envanteri

**İncelenen ref:** `main` @ `07b389ba6abbccbe22f906ce4069635d36e9c758`  
**Çalışma dalı:** `feat/stage-1-backup`  
**Tarih:** 2026-12-25  
**Durum:** Kod ve şema kaynaklarından statik envanter çıkarıldı. Gerçek `KAYITLAR/exor.db` bu GitHub deposunda bulunmuyor; dolayısıyla canlı veritabanının yedeği, tablo sayıları ve `PRAGMA integrity_check` sonucu henüz doğrulanmış değildir.

## 1. Veri dosyası tespiti

- Uygulama yolu `exor_dk_server.py` içinde `DB_PATH = os.path.join(OUT_DIR, "exor.db")`; varsayılan canlı dosya `KAYITLAR/exor.db`.
- `.gitignore` içinde `KAYITLAR/exor.db*` bulunuyor.
- Git ağacında `.db`, `.sqlite` veya SQLite yedek dosyası yok.
- Buna karşılık `KAYITLAR/canli_ws_log.jsonl` (17,756,182 byte), `KAYITLAR/exor-dk-matris.json` (6,675,455 byte), dakika JSON'u ve Excel arşivleri takip ediliyor. Bunlar SQLite yedeği değildir.
- GitHub çalışma ortamı kullanıcının Windows makinesindeki yerel dosya sistemine erişmiyor. Bu nedenle gerçek DB'ye erişim ve fiziksel yedek bu aşamada yapılamadı.

## 2. Kaynak kodundan çıkarılan tablo envanteri

Aşağıdaki liste `db.py:SCHEMA` ve `sportradar.py:SCHEMA` DDL tanımlarından çıkarılmıştır. Bu, canlı DB üzerinde `sqlite_master` ve PRAGMA sorgularıyla alınmış envanterin yerine geçmez. Eski kurulumlarda migration nedeniyle ek kolon/indeks bulunabilir.

| Tablo | Kolonlar | Constraint / ilişki |
|---|---|---|
| `meta` | `key TEXT`, `value TEXT` | `key PRIMARY KEY` |
| `matches` | `id INTEGER`, `match_key TEXT`, `event_id TEXT`, `sportradar_match_id TEXT`, `sportradar_metadata_json TEXT`, `date TEXT`, `time TEXT`, `league TEXT`, `home TEXT`, `away TEXT`, `last_score TEXT`, `minute TEXT`, `status TEXT`, `active INTEGER`, `first_seen TEXT`, `last_seen TEXT` | `id PRIMARY KEY`; `match_key UNIQUE NOT NULL`; event/provider ID için boş olmayan değerlerde kısmi UNIQUE indeks (yalnızca mevcut veride duplicate yoksa kurulur) |
| `minute_slots` | `id INTEGER`, `match_id INTEGER`, `minute_key TEXT`, `minute_num INTEGER`, `ts TEXT`, `minute_display TEXT`, `sk TEXT`, `odds_json TEXT`, `updated_at TEXT` | `id PRIMARY KEY`; `UNIQUE(match_id, minute_key)`; `matches(id)` FK, `ON DELETE CASCADE` |
| `odds_snapshots` | `id INTEGER`, `match_id INTEGER`, `captured_at TEXT`, `minute_key TEXT`, `score TEXT`, `odds_json TEXT` | `id PRIMARY KEY`; `matches(id)` FK, `ON DELETE CASCADE`; snapshot tekrarını engelleyen UNIQUE constraint tanımlı değil |
| `alarms_fired` | `id INTEGER`, `alarm_id TEXT`, `match_text TEXT`, `league TEXT`, `market TEXT`, `value TEXT`, `op TEXT`, `target TEXT`, `source TEXT`, `fired_at TEXT` | `id PRIMARY KEY`; DDL'de FK/UNIQUE yok |
| `sportradar_stats_snapshots` | `id INTEGER`, `match_id TEXT`, `captured_at TEXT`, `match_minute INTEGER`, `period TEXT`, `payload_hash TEXT`, `payload_json TEXT` | `id PRIMARY KEY`; DDL'de hash UNIQUE değil |
| `sportradar_stats_state` | `match_id TEXT`, `payload_hash TEXT`, `updated_at TEXT` | `match_id PRIMARY KEY` |
| `sportradar_events` | `match_id TEXT`, `event_id TEXT`, `event_type TEXT`, `event_name TEXT`, `event_time INTEGER`, `event_seconds INTEGER`, `team TEXT`, `disabled INTEGER`, `injury_time INTEGER`, `updated_uts TEXT`, `payload_json TEXT`, `first_seen_at TEXT`, `last_seen_at TEXT` | `PRIMARY KEY(match_id, event_id)` |
| `sportradar_feed_state` | `feed_name TEXT`, `last_match_id TEXT`, `last_http_status INTEGER`, `last_success_at TEXT`, `last_error TEXT`, `response_count INTEGER` | `feed_name PRIMARY KEY` |

### Kaynakta tanımlanan indeksler

- `matches`: `idx_matches_active(active)`, `idx_matches_league(league)`, `idx_matches_date(date)`; migration sonrası `idx_matches_event_id_unique(event_id)` ve `idx_matches_sportradar_id_unique(sportradar_match_id)` kısmi UNIQUE indeksleri.
- `minute_slots`: `idx_slots_match(match_id)`, `idx_slots_minute(minute_key)`, `idx_slots_minute_match(minute_num, match_id)`, `idx_slots_match_minute(match_id, minute_num)`.
- `odds_snapshots`: `idx_snapshots_match(match_id)`, `idx_snapshots_captured(captured_at)`.
- `alarms_fired`: `idx_alarms_fired_at(fired_at)`.
- `sportradar_stats_snapshots`: `idx_sr_stats_match_time(match_id, captured_at)`.
- `sportradar_events`: `idx_sr_events_match_time(match_id, event_seconds, event_time)`.

## 3. Veri bütünlüğü ve çalışma riskleri

| Öncelik | Bulgu | Etki / gerekli önlem |
|---|---|---|
| Kritik | `init_db()`, `source='test'` olan alarm satırlarını ve ayrıca `match_text='A - B' AND source='rest'` satırlarını silen DELETE sorguları çalıştırıyor. | Uygulama başlangıcında üretim DB'sinden kayıt silinebilir. Test/üretim ayrımı ve bu temizliğin kaldırılması Stage 2 öncesi zorunlu. |
| Yüksek | `connect()` çağrısı şema oluşturma ve migration çalıştırıyor; yalnızca bağlantı açmak salt-okuma davranışı değil. | Başlangıçtan önce doğrulanmış yedek gerekir; migration işlemleri açıkça yönetilmeli. |
| Yüksek | `minute_slots` ve `odds_snapshots`, `matches` satırına `ON DELETE CASCADE` ile bağlı. | Bir maç satırının silinmesi dakika ve snapshot geçmişini de siler. Maç/dakika geçmişi koruma politikası DB katmanında güvenceye alınmalı. |
| Yüksek | event/provider ID UNIQUE indeksleri, mevcut duplicate bulunursa oluşturulmuyor; uygulama yalnızca uyarı veriyor. | Eski DB'de duplicate varsa tek-maç garantisi DB constraint seviyesinde aktif olmayabilir. Kayıt silmeden duplicate raporu ve kontrollü çözüm gerekir. |
| Orta | `minute_slots` aynı maç/dakika için tek satır tutar. | Aynı dakika içindeki her oran değişimini korumak için bu tablo tek başına yeterli değildir; snapshot geçmişi ayrı tutulmalı. |
| Orta | `odds_snapshots` üzerinde aynı timestamp/market payload tekrarlarını engelleyen UNIQUE constraint yok. | Idempotency ve tekrar yazma politikası tanımlanmalı; her değişim kaydı ile aynı payload'ın yeniden alınması ayrıştırılmalı. |
| Orta | SQLite bağlantısı WAL, `synchronous=NORMAL`, 30 saniye timeout ve thread-local bağlantı kullanıyor. | WAL yan dosyaları canlı kopyalanmamalı; online backup API kullanılmalı. Kilit/busy ve checkpoint davranışı ölçülmeli. |

## 4. Güvenli yedekleme aracı

Bu dalda `tools/backup_sqlite.py` eklendi. Araç:

1. Kaynak DB'nin varlığını ve hedefin daha önce bulunmadığını doğrular; var olan yedeği ezmez.
2. WAL için bloklamayan `wal_checkpoint(PASSIVE)` dener.
3. SQLite Online Backup API ile tutarlı kopya üretir.
4. Kaynak ve yedek üzerinde `PRAGMA integrity_check` çalıştırır.
5. Yedek boyutunu ve tablo satır sayılarını raporlar.
6. Geçici dosyayı doğrulama tamamlanmadan nihai yedek adına taşımaz.

Windows PowerShell (uygulama kapatılmadan, DB dosyasının gerçek yolunu kullanarak):

```powershell
cd C:\Users\bzdye\Downloads\can-git-transfer
New-Item -ItemType Directory -Force .\backups | Out-Null
python .\tools\backup_sqlite.py .\KAYITLAR\exor.db .\backups\exor-before-stage1.sqlite3
```

Hedef dosya zaten varsa araç güvenlik gereği durur; farklı tarihli/yeni hedef adı kullanın. Yedekleri Git'e eklemeyin; `backups/` ve `*.partial` `.gitignore` kapsamına alındı. Yedek dosyasını ayrı disk/şifreli depoya kopyalamak operasyonel adımdır.

## 5. Aşama 1 doğrulama durumu

- [x] Başlangıç commit'i ve branch kaydedildi.
- [x] Kaynak DDL'den tablo/kolon/constraint/indeks envanteri çıkarıldı.
- [x] Güvenli online backup aracı ve izole testleri eklendi.
- [x] PR CI: Python regression suite ve minute-matrix/UI syntax suite başarılı (25.12.2026; run 51764902051 ve 51764901993).
- [x] Başlangıç rollback noktası: `main` commit `07b389ba6abbccbe22f906ce4069635d36e9c758`; çalışma dalı bu SHA'dan açıldı.
- [ ] Kullanıcının gerçek `KAYITLAR/exor.db` dosyasından yedek alınması.
- [ ] Gerçek yedek üzerinde `PRAGMA integrity_check = ok` doğrulaması.
- [ ] Gerçek yedekten ayrı bir geçici konuma restore edilip tekrar `integrity_check` yapılması.
- [ ] Canlı DB'nin gerçek tablo/kolon/indeks envanterinin PRAGMA ile alınması ve kaynak DDL ile farklarının kaydedilmesi.

**Kapı kararı: Aşama 1 henüz kabul edilmedi.** GitHub deposunda SQLite DB bulunmadığı için gerçek veri yedeği ve restore testi uzaktan tamamlanamaz. Gerçek dosya üzerinde bu kontroller yapılmadan Aşama 2'ye geçilmeyecek.

## 6. Sonraki operasyon

Kullanıcı Windows makinesinde yukarıdaki PowerShell komutunu çalıştırmalı ve çıktıdaki `BACKUP VERIFIED`, `integrity_check: ok` ile tablo sayılarını paylaşmalı. Ardından yedeğin restore kontrolü ve canlı şema envanteri tamamlanabilir. Gerçek DB dosyasını Git'e yüklemeyin.
