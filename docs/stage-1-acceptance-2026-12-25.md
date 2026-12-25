# Aşama 1 kabul ve risk raporu — 2026-12-25

## Kapsam ve başlangıç noktası

- Depo: `xsinanxaykacx-debug/can`
- Çalışma dalı: `feat/stage-1-backup`
- Başlangıç/rollback noktası: `main` commit `6694250bec1e71885b219860809ffe5ef7fd5f91` (PR #1 birleştirme commit'i).
- SQLite canlı veritabanı ve yedekleri Git'e eklenmemiştir. Yerel yedek dizini `.gitignore` içindeki `backups/` ve `*.partial` kurallarıyla dışarıda tutulur.
- Gerçek DB yolu: `KAYITLAR/exor.db`.

## Yedekleme ve geri yükleme kanıtı

Windows üzerinde `tools/backup_sqlite.py` ile SQLite Online Backup API kullanılarak yedek alındı. Yedekleme aracı önce `wal_checkpoint(PASSIVE)` dener; ardından kaynak ve hedef bağlantılarını açıkça kapatır. Bu, Windows'ta açık SQLite handle'ı nedeniyle `os.replace` işleminin WinError 32 ile başarısız olması sorununu giderir. Mevcut hedefi ezmeyi reddeder ve geçici `.partial` dosyasını doğrulama bitmeden nihai ada taşımaz.

Doğrulanmış yedek:
- Dosya: `backups/exor-stage1-windows-fixed-20261225-130240-763.sqlite3`
- Boyut: 60,805,120 byte
- Kaynak `PRAGMA integrity_check`: `ok`
- Yedek `PRAGMA integrity_check`: `ok`
- Kaynak ve yedek `PRAGMA foreign_key_check`: 0 ihlal
- 11 tablonun satır sayıları kaynak ve yedekte birebir aynı:
  - `alarms_fired`: 21
  - `matches`: 329
  - `meta`: 2
  - `minute_slots`: 22,251
  - `odds_snapshots`: 415,341
  - `sportradar_events`: 477
  - `sportradar_feed_state`: 3
  - `sportradar_match_links`: 0
  - `sportradar_matches`: 1
  - `sportradar_stats_snapshots`: 48
  - `sportradar_stats_state`: 1

Ayrı restore denemesinde `RESTORE INTEGRITY: ok` sonucu alındı; kaynak/restore karşılaştırmasında kontrol edilen tablo sayıları eşleşti. Bu restore denemesi canlı DB üzerinde değil, ayrı restore hedefinde yapıldı.

## Canlı şema envanteri

Tam canlı tablo/kolon/indeks/constraint/FK dökümü `docs/live-db-inventory-2026-12-25.md` içindedir. Canlı veritabanında 11 tablo vardır. Statik kaynak DDL'siyle iki fark kaydedilmiştir:
1. Canlı DB'de `sportradar_match_links` tablosu bulunur; statik DDL envanterinde yoktur.
2. Canlı DB'de `matches(event_id)` için UNIQUE indeks yoktur; `sportradar_match_id` için kısmi UNIQUE indeks vardır.

## Veri kaybı, duplicate, yarış ve kilit riskleri

| Risk | Kanıt / durum | Etki ve güvenli işlem |
|---|---|---|
| Uygulama açılışında veri silinmesi | `init_db()` içinde `alarms_fired` için `source='test'` ve `match_text='A - B' AND source='rest'` koşullu DELETE işlemleri mevcut. | Gerçek alarm geçmişi silinebilir. Stage 2'de bu başlangıç temizliği kaldırılmalı; testler yalnızca izole test DB'sinde çalışmalı. |
| FK cascade ile geçmiş kaybı | `minute_slots.match_id` ve `odds_snapshots.match_id`, `matches.id` alanına `ON DELETE CASCADE` ile bağlı. | Bir maç satırının silinmesi dakika ve oran geçmişini de siler. `matches` ve `minute_slots` için otomatik silme yapılmamalı. |
| Maç duplicate riski | Canlı DB'de `matches(event_id)` UNIQUE indeksi yok; `sportradar_match_id` için kısmi UNIQUE indeks var. `sportradar_match_links.iddaa_event_id` UNIQUE. | İddaa event kimliği tek başına DB seviyesinde duplicate engeli sağlamıyor. Önce salt-okunur duplicate raporu çıkarılmalı; veri silerek indeks oluşturulmamalı. |
| Oran snapshot tekrarları | `odds_snapshots` üzerinde snapshot içeriği/zamanı için UNIQUE anahtar yok. | Yeniden deneme veya aynı payload'ın tekrar alınması duplicate snapshot üretebilir. İdempotency anahtarı ve tekrar politikası ayrıca tasarlanmalı. |
| Dakika slotu çakışması | `minute_slots` üzerinde `UNIQUE(match_id, minute_key)` var. | Aynı maç/dakika tek satırdır; aynı dakika içindeki her oran değişiminin geçmişi bu tabloda tutulamaz. Ayrıntılı değişim geçmişi `odds_snapshots` ile korunmalı. |
| Kilitlenme / eşzamanlı yazma | SQLite WAL kullanımı ve 30 saniyelik busy timeout yapılandırması mevcut. Yedek aracı PASSIVE checkpoint ve online backup kullanır. | Yoğun eşzamanlı yazmada `SQLITE_BUSY`/bekleme görülebilir. Hata/timeout telemetrisi izlenmeli; canlı DB dosyası WAL yan dosyalarından bağımsız kopyalanmamalı. |
| Yarıda kalan yazma | SQLite transaction mekanizması atomiklik sağlar; ancak uygulama seviyesinde birden fazla bağımsız işlem tek transaction değilse kısmi iş akışı oluşabilir. | Çok tablolı tek bir mantıksal kayıt işlemi transaction sınırında tutulmalı; hata durumunda rollback doğrulanmalı. Bu rapor mevcut tüm yazma yollarının transaction audit'ini tamamladığını iddia etmez. |
| Yedek dosyasının kilitli kalması | Python sqlite3 connection context manager'ı bağlantıyı kapatmaz; açık handle Windows'ta rename/replace işlemini engelleyebilir. | Yedek aracı `contextlib.closing` kullanır; Windows rename testi eklendi. |

## Test ve doğrulama

- `tests/test_backup_sqlite.py`: Windows bağlantı kapatma/rename, online backup bütünlüğü, hedefi ezmeme ve kaynak yokluğu testleri; yerel sonuç: 4 passed.
- PR #2'de Windows düzeltmesi için Python regression ve minute-matrix CI kontrolleri başarılıydı.
- PR #3'ün son head commit'i için henüz CI sonucu alınmamıştı; main ile dal senkronlandıktan sonra PR kontrolleri yeniden çalıştırılmalıdır.

## Aşama 1 kabul durumu

- [x] WAL checkpoint / SQLite online backup mekanizması
- [x] Gerçek veritabanı yedeği
- [x] Kaynak ve yedek integrity kontrolü
- [x] Foreign key kontrolü
- [x] Kaynak/yedek tablo satır sayısı karşılaştırması
- [x] Ayrı restore integrity kontrolü
- [x] Canlı tablo, kolon, constraint, indeks ve FK envanteri
- [x] Veri kaybı / duplicate / lock / yarım yazma risk raporu
- [x] Başlangıç rollback commit'i kaydedildi
- [ ] PR #3 main'e birleştirilmeli ve güncel head için CI başarılı olmalı

**Kapı:** Teknik ve yerel veri doğrulama kriterleri sağlandı. Depo entegrasyonu (PR #3 merge ve güncel CI) tamamlanmadan Aşama 1 tamamen kapatılmış sayılmaz.