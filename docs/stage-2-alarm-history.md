# Aşama 2 — Alarm geçmişinin korunması

## Değişiklik

`db.init_db()` başlangıç sırasında artık `alarms_fired` tablosundan kayıt silmez. Önceden yapılan iki otomatik DELETE kaldırıldı:
- `source='test'` olan eski alarm satırlarının temizlenmesi.
- `match_text='A - B' AND source='rest'` olan satırların temizlenmesi.

Test kaynağından gelen yeni olaylar `insert_alarm_fired()` içinde hâlâ reddedilir. Böylece test olayı yeni üretim alarm geçmişine yazılmaz; fakat geçmişte mevcut olan satırlar uygulama açılışında fiziksel olarak silinmez. Alarm görüntüleme sorgusunun test kaynaklı kayıtları filtrelemesi korunur.

## Test

`tests/test_alarm_test_source.py` içindeki başlangıç testi artık izole `tmp_path` SQLite DB'sine gerçek ve eski kayıt örnekleri yazar, bağlantıyı kapatır, `init_db()` ile yeniden açar ve üç kaydın da veritabanında kaldığını doğrular. Ayrıca son alarm sorgusunda `source='test'` satırının gösterilmediğini, ancak iki `rest` satırının korunduğunu doğrular.

Canlı `KAYITLAR/exor.db` üzerinde test veya migration çalıştırılmamıştır. Bu değişiklik `matches`, `minute_slots` veya `odds_snapshots` tablolarına DELETE eklemez ve bu tablolardaki geçmişi değiştirmez.

## Sınırlar

Bu aşama yalnızca uygulama başlangıcındaki alarm geçmişi temizliğini kaldırır. `odds_snapshots` için ayrı 7 günlük saklama politikası ve saatlik temizlik davranışı bu değişikliğin kapsamı değildir; maç ve dakika geçmişi hiçbir koşulda otomatik silinmemelidir.
