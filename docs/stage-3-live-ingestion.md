# Aşama 3 — Canlı veri toplama doğrulaması

Tarih: 2026-12-25

## Kod incelemesi ve değişiklikler

- İddaa HTTP JSON taşıması `ingestion/transport.py` içine alındı. 429 ve 5xx cevapları ile bağlantı/timeout hataları sınırlı sayıda yeniden denenir. `Retry-After` desteklenir; üstel bekleme jitter ile uygulanır. 400/401/403/404 ve bozuk JSON tekrar denenmez.
- Sportradar Gismo çağrıları İddaa sayfasının tarayıcı oturumundan gözlemlenir. Süreli `T` imzası koda sabitlenmez ve feed durum tablosuna yazılmaz. Feed HTTP hataları `sportradar_feed_state` içinde durum ve hata olarak tutulur.
- Sportradar tarayıcı yakalama döngüsünün yeniden bağlanma beklemesi üstel ve jitter tabanlıdır.
- İddaa `event_id` ve Sportradar maç kimliği farklı canonical satırlara işaret ediyorsa kayıt sessizce birleştirilmez; matris katmanında loglanıp izole edilir. SQLite upsert katmanı da çelişkili/tekil olmayan kimliklerde hata verir.
- Maç dakikası geriye sıçrarsa yeni dakika yazılmaz; önceki geçerli dakika korunur. `90+N`, 91–120, 120+N ve penaltı fazı normalizasyonu mevcut testlerle korunur.
- 13 marketin tamamı için provider şema testi eklendi. Sayısal olmayan market kimliği veya geçersiz oran diğer marketlerin parse edilmesini kesmez.
- Aynı dakika içindeki değişen oranların `_odds_history` dizisine zaman damgasıyla eklenmesi ve SQLite `minute_slots.odds_json` içinde saklanması mevcut entegrasyon testiyle doğrulanır.

## Simüle edilen testler

- HTTP 429 + Retry-After
- HTTP 500/502/503/504
- bağlantı kopması ve timeout
- 400/401/403/404 için tekrar denememe
- azami deneme sayısının sınırlandırılması
- bozuk JSON'un tekrar denenmemesi
- WebSocket yeniden bağlanma jitter/backoff
- maç kimliği çakışmasının izole edilmesi
- dakika geri sarma anomalisinin reddedilmesi
- 13 marketin tamamının parse edilmesi ve bozuk market izolasyonu
- aynı dakika içinde birden fazla oran değişiminin kaybolmadan SQLite'a yazılması

## Sınırlar

GitHub Actions testleri sentetik/izole fixture'larla çalışır; canlı `KAYITLAR/exor.db` kullanılmamıştır. Bu nedenle gerçek iddaa.com oturumunun o anki erişilebilirliği, gerçek Sportradar token yenileme davranışı ve canlı 429/5xx frekansı bu aşamada uçtan uca üretim ortamında doğrulanmış sayılmaz. Gerçek bağlantı kontrolü, yerel collector çalışırken gözlenen HTTP/feed durumlarıyla ayrıca teyit edilmelidir.

## CI

Bu aşamanın kabulü için PR #6 üzerindeki `Python regression tests` ve `EXOR minute matrix tests` iş akışlarının yeşil olması gerekir.
