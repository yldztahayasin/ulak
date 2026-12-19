# Eşleştirme ve Doğrulama (Phase 5)

Kod: `app/domain/{simhash,matching,independence,verification}.py` (saf mantık), `app/services/verification.py` (DB), `app/api/v1/verification.py` (API).

## Akış
```mermaid
flowchart TD
  P[Pipeline: yeni olay + embedding] --> L[pg advisory lock: tek eşleştirici]
  L --> C[Adaylar: pgvector cosine top-10<br/>aynı data_origin, birleştirilmemiş, tarih ±pencere+7]
  C --> D{decide}
  D -- merge --> M[Yeni kayıt eskiye taşınır<br/>kaynak, iddia, yer; ülke/kurum iddialardan yeniden kurulur<br/>merged_into ilişkisi + gerekçe]
  D -- candidate --> R[same_event_candidate ilişkisi<br/>→ inceleme kuyruğu]
  D -- none --> N[ayrı olay]
  M --> V[recompute]
  R --> V
  N --> V
  V --> I[Bağımsızlık grupları] --> K[Çelişkiler] --> S[Değerlendirme puanı + statü + kayıt]
```
Pipeline'dan önce oluşmuş olaylar için `stratos.ai.match_backfill` görevi çalışır (beat, 10 dk; `ai` kuyruğu, pipeline ile yarışmaz).

## Eşleştirme kararı
Kalibrasyon (2026-12-17, canlı 38 olay, bge-m3, başlık + özet): aynı olay çiftleri cosine 0.71–0.75, ilişkili ama farklı olaylar (tepki açıklamaları, devam haberleri) 0.65–0.72. Cosine tek başına yetmiyor. **Yanlış birleştirme, kaçırılmış birleştirmeden daha kötü** kabul edildi: belirsiz durum otomatik birleştirilmez, aday olur.

| Koşul | Sonuç |
|---|---|
| Biri demo, diğeri değil (`matching.same_pool`; elle yüklenen ve içe aktarılan kayıt gerçek haberle eşleşebilir) | asla |
| Tarih farkı > `dedup.date_window_days` (her iki olay tarihi gün hassasiyetinde ise olay tarihi, değilse yayın tarihi) | yok |
| Her ikisinde de ülke var ve ortak ülke yok | yok |
| SimHash mesafesi ≤ `dedup.simhash_max_distance` (neredeyse aynı metin) | birleştir |
| cosine ≥ `dedup.cosine_threshold` (0.85), kategori çatışması yok, ortak ülke var | birleştir |
| cosine ≥ `dedup.anchor_cosine_threshold` (0.70) + aynı kategori + ülke Jaccard ≥ 0.5 + ortak **çapa** | birleştir |
| cosine ≥ `dedup.candidate_threshold` (0.62) | aday → insan |

Çapa dile bağımlı değildir: yıl olmayan sayı (`1,15` ≈ `1.15`) veya belirli kısaltma (NDAA, UNDOF; US/UN/AB/AI gibi genel kısaltmalar hariç). Kurum ve yer adları çapa **sayılmaz**: ilk canlı denemede "United Nations" ve "southern Syria" ortak çapa sayıldı ve bir TIMELINE arka plan haberi olayla yanlış birleşti. Aynı dilde yazılmış tepki haberleri ("X saldırıyı kınadı") olay haberine 0.80 benzerlik verdi; bu yüzden düz cosine ile birleştirme eşiği 0.85.
Her karar `event_sources.match_details` veya `event_relationships.details` içinde özellikler ve gerekçelerle saklanır.

## Bağımsızlık
Bir grup **bir** bağımsız kaynak sayılır. Aşağıdakiler aynı gruba girer:
- aynı kaynak (aynı yayın organının birden fazla haberi),
- aynı `sources.parent_agency` (ör. AA İngilizce ve AA Türkçe),
- metinde ajans dateline'ı veya açık atfı olan haberler, ilgili ajansla aynı gruba girer: `(Reuters)`, `according to AFP`, `AA muhabiri`, …; konu olarak geçen ajans adı sayılmaz,
- ingest sırasında birebir kopya diye işaretlenen haberler (`content_duplicate_of`) ve SimHash mesafesi ≤ 3 olan neredeyse aynı metinler.

Grubun en erken haberi temsilci olur. Diğerleri `is_independent=false` ve `syndicated_from=<neden>` ile işaretlenir.

## Çelişkiler
Yalnızca **farklı bağımsızlık gruplarından** gelen kanıtlı iddialar karşılaştırılır (kopya, aslıyla çelişemez).
- `event_date`, gün hassasiyetinde: 1–2 gün fark → low (raporlama gecikmesi veya saat dilimi olabilir); 3–7 gün → medium; >7 gün → high. Ay veya yıl hassasiyetinde: ay/yıl farkı → medium.
- `figure`: aynı nesne için farklı sayı → low, "olası çelişki; güncelleme olabilir" notuyla (ölü sayısı gibi rakamlar zamanla değişir).
- Olay statüsü kanıt alıntısıyla gelmediği için karşılaştırılmaz (bilinen sınır).
Medium veya high seviyede açık çelişki → `disputed`. İnceleyici çelişkiyi `resolved` veya `dismissed` yapınca puan ve statü yeniden hesaplanır.

## Değerlendirme puanı (0–100, olasılık DEĞİL)
| Kriter | Puan |
|---|---|
| Bağımsız grup sayısı | 1→10, 2→25, 3→33, ≥4→40 |
| Resmî / birincil kaynak | 20 |
| Çapraz teyit: ≥2 bağımsız grubun desteklediği kilit olgu oranı (ülkeler, olay tarihi) | 0–15 |
| Kaynak güvenilirliği (`sources.reliability_score` atanmışsa; yoksa "değerlendirilmedi", 0) | 0–10 |
| YZ çıkarım kanıt oranı (`ai_extraction_score`) | 0–15 |
| Açık çelişki cezası | high −15, medium −8, low −2 |

Statü önceliği: `human_reviewed`/`retracted` (insan kararı, otomatik değişmez) → `disputed` → `multiple_sources` (≥2 grup) → `primary_source_supported` → `single_source`.
Döküm `events.verification_breakdown` alanında tutulur. Her statü veya puan değişikliği `verification_records` tablosuna yazılır.

## API
| Yöntem | Yol | Yetki |
|---|---|---|
| GET | `/api/v1/verification/queue?reason=contradictions\|disputed\|candidate\|unreviewed` | events:read |
| GET | `/api/v1/verification/candidates` | events:read |
| POST | `/api/v1/verification/candidates/{id}/accept` \| `/reject` | events:review |
| GET | `/api/v1/events/{id}/verification` (döküm, gruplar, kaynaklar, çelişkiler + alıntılar, geçmiş) | events:read |
| POST | `/api/v1/events/{id}/merge` `{target_event_id}` | events:review |
| POST | `/api/v1/events/{id}/split` `{event_source_ids}` | events:review |
| POST | `/api/v1/events/{id}/recompute` | events:review |
| PATCH | `/api/v1/contradictions/{id}` `{status, note}` | events:review |

Bütün insan işlemleri `audit_logs` tablosuna kaydedilir. Reddedilen aday `related` ilişkisine dönüşür ve aynı çift bir daha önerilmez.

## Bilinen sınırlar
- Eşikler 38 olaylık küçük bir canlı örnekle ayarlandı. Etiketli çiftlerle precision/recall ölçümü yapılmadı (Phase 11).
- `sources.reliability_score` henüz hiçbir kaynağa atanmadı. Kriter şeffaf biçimde 0 ve "değerlendirilmedi" görünür.
- Birleştirmede başlık ve özet en eski kayıttan kalır; çok kaynaklı özet üretimi yok.
- Ayırma işleminde yeni olayın başlığı, taşınan ilk belgenin orijinal başlığıdır. Çeviri başlık yeniden üretilmez.
