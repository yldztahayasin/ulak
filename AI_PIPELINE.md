# YZ Analiz Pipeline'ı (Phase 4)

```mermaid
flowchart TD
  A[raw_documents: pending] -->|beat: stratos.ai.dispatch_pending, 2 dk| B[worker-ai, concurrency 1]
  B --> C[HTML temizleme → clean_text]
  C --> D{>= 60 karakter + başlık?}
  D -- hayır --> X[insufficient_text<br/>LLM çağrılmaz]
  D -- evet --> E[Dil tespiti<br/>langdetect ≥0.80, yoksa feed dili]
  E --> F[Prompt: sabit sistem + rastgele sınır içinde belge]
  F --> G[LLM: Ollama qwen3:8b, JSON schema kısıtlı<br/>tüm alanlar zorunlu, kategori enum]
  G --> H{Pydantic geçerli mi?}
  H -- hayır --> G2[Hata mesajıyla tekrar<br/>en fazla ai.max_json_retries]
  G2 --> H
  H -- hâlâ hayır --> G3[Yedek model qwen2.5:7b] --> H
  H -- evet --> I{is_relevant?}
  I -- hayır --> Y[irrelevant]
  I -- evet --> J[Grounding: her alanın kanıt alıntısı<br/>metinde birebir + adı içeriyor mu]
  J --> K[Normalizasyon: ülke ISO, kategori, tarih parçaları]
  K --> L[Üretilmiş metin kontrolü<br/>sayı / isim / yazı sistemi]
  L --> M{Kanıtlı ülke veya iddia var mı?}
  M -- hayır --> Z[processed, olay yok]
  M -- evet --> N[events + event_sources + event_claims span'leri<br/>+ ülkeler/kurumlar/yerler + doğrulama kaydı]
  N --> O[translations: başlıklar + varlık koruma kontrolü]
  O --> P[bge-m3 embedding → event_embeddings]
  P --> Q[Redis pubsub stratos:events]
```

## Halüsinasyon / güvenilmeyen içerik kontrolleri
| Kontrol | Yer | Davranış |
|---|---|---|
| Prompt injection | `ai/prompts.py` | Sistem kuralları sabit; belge istek başına rastgele `<<<DOC-xxxx>>>` sınırında veri olarak verilir; modelin aracı yok |
| Çıktı biçimi | Ollama `format` = JSON schema | Tüm anahtarlar zorunlu (null serbest); `category` ve `subcategory` (`kategori.alt`) enum ile sınırlı |
| Şema doğrulaması | `ai/schemas.py` (Pydantic) | Geçersiz JSON/şema → doğrulayıcı mesajıyla tekrar → yedek model → `failed` |
| Kanıt (span) | `ai/grounding.py` | Alıntı normalize metinde birebir bulunmalı; ülke/kurum/yer için alıntı adı da içermeli; `event_claims.span_start/end` tam karakter aralığı |
| Ülke | `ai/validate.py` | Yazılan ad ISO koduna göre önceliklidir (CLDR TR/EN + takma adlar + milliyet sıfatları); bilinmeyen ad atılır |
| Olay tarihi | `date_parts_in_quote` | Yalnız alıntıda yazan parçalar kabul edilir. Yıl yazmıyorsa ve ay yazıyorsa yıl yayın tarihinden alınır, `provenance.event_date_year_inferred=true`. Yayın tarihi olay tarihi olarak kabul edilmez |
| Kategori | `validate.py` | Pasif/olmayan kategori veya başka kategoriye ait alt kategori reddedilir |
| Özet/başlık | `ai/summary_check.py` | İngilizce kaynakta: kaynakta olmayan özel ad veya sayı → metin atılır. Diğer dillerde: sayı + yabancı yazı sistemi kontrolü. EN özet reddedilirse TR özet de atılır |
| Çeviri varlık koruması | `pipeline.entity_check` | Orijinal başlıktaki Latin harfli kurum adları/kısaltmalar çeviride aynen olmalı → `translations.entity_check_passed` |
| Koordinat | — | Model koordinat üretmez; `events.geom` / `event_locations.geom` boş kalır (Phase 6 ülke geometrisi) |
| Atılan her değer | `processed_documents.extraction.unsupported`, `ai_processing_logs.unsupported_fields` | Neden ile birlikte saklanır |

`ai_extraction_score` = kanıtla doğrulanan öğe oranı (0–100). Model kalitesi sinyalidir, **doğruluk olasılığı değildir**.

## Veri ayrımı
- Orijinal: `processed_documents.clean_text` (span'ler buna göre)
- Çeviri: `translations` (alan, hedef dil, model, varlık kontrolü)
- YZ özeti: `processed_documents.summary_tr/en`, `events.summary_tr/en`. API'de `"label": "AI-generated summary"`

## Model seçimi (2026-12-17, 12 gerçek belge üzerinde elle karşılaştırma)
| | qwen2.5:7b | qwen3:8b |
|---|---|---|
| Hız (RTX 4060) | ~50 tok/s, 6–35 s/belge | ~47 tok/s, 8–30 s/belge (nadiren 80+ s) |
| İlgililik | İlk prompt'ta aşırı "ilgisiz" | Gerekçeli, daha dengeli |
| Türkçe | Zayıf, karışık yazı sistemi görüldü | Daha iyi, hâlâ terim hataları ("peacekeepers"→"pazaryeri") |

Varsayılan: **qwen3:8b**, yedek **qwen2.5:7b**, temperature 0, num_ctx 8192. Yönetim: `GET/PATCH /api/v1/ai/models`.

## Bilinen sınırlar
- Belge başına tek olay; aynı olayın farklı kaynaklardaki kayıtları **Phase 5**'te eşleştirilip birleştirilecek.
- RSS'ler çoğunlukla başlık + kısa özet içerir; tam metin çekilmiyor → az kanıt, kısa olaylar.
- GDELT Events satırlarında başlık/gövde yok → `insufficient_text` (metaverisi Phase 5'te doğrulama sinyali olabilir).
- Ülkeler arası ilişkiler ayrı adımda çıkarılır (`app/ai/relations.py`, `services/relations.py`; `processed_documents.relations_version`). Deneme: 50 haberde 45 temel ilişkinin 37'si bulundu; v2'de rastgele okunan 45 kaydın yaklaşık 4'ü yanlış veya zayıftı (tek değerlendirici).
- Elle yüklenen belgede aynı adım belgeye göre çalışır (`DOCUMENT_SYSTEM`): parça başına bir çağrı, en çok 20 parça; geçmiş gelişme yalnız yılı o parçada yazıyorsa saklanır (`document_relations.act_year`). Günlük sınırın %95'ine kadar kullanabilir; haberlerden önce gelir. Metin, varsayılan modelin sunucusuna gider.
- Türkçe başlık ayrı adımda çevrilir (`app/ai/titles.py`, `services/titles.py`; `events.title_tr_version`: boş = yenilenecek). Türkçe özet hâlâ analizle birlikte yazılır, kalitesi ölçülmedi.
- Türkçe başlık/özet çevirisi makine çevirisidir; terim hataları olabilir. Arayüzde "YZ çıktısı" etiketiyle gösterilecek, insan incelemesi Phase 5.
- Özet kontrolü sezgiseldir: anlam çarpıtmasını (ör. yanlış fiil) yakalamaz, yalnızca yeni ad/sayı/yazı sistemini yakalar.
- Hugging Face yerel sağlayıcısı (`hf_local`) henüz yok. OpenAI/Anthropic/OpenAI-uyumlu sağlayıcılar yazıldı ve birim testli ama gerçek anahtarla denenmedi.
- Değerlendirme metrikleri (precision/recall/F1) için etiketli veri seti henüz yok (Phase 11, etiketleme arayüzü).

## API
- `GET /api/v1/ai/models`, `POST /api/v1/ai/models`, `PATCH /api/v1/ai/models/{id}` (ai:admin; anahtarlar asla dönmez)
- `POST /api/v1/ai/process/{raw_document_id}?force=` (ai:admin)
- `GET /api/v1/ai/logs`, `GET /api/v1/ai/stats`
- `GET /api/v1/ai/documents/{raw_document_id}` — orijinal metin, çeviriler, YZ özeti ve çıkarım ayrı alanlarda


## Asistan / RAG (Phase 8, `rag-v2`)
- Getirme: `document_chunks` üzerinde bge-m3 vektör (cosine, HNSW) + `to_tsvector('simple')` önek araması → RRF (k=60), belge başına ≤2 parça, ilk 8 parça.
- Üretim: `app/ai/rag.py`. Parçalar `<<SNIPPETS-rastgele>>` sınırı içinde veri; sistem promptu: yalnız parçalardan yanıt, her cümle için atıf + birebir alıntı, tek olgu/cümle, hedefleme/konum/kişi takibi reddi. JSON şeması Pydantic ile doğrulanır, geçersizse 1 onarım denemesi, sonra yedek model.
- Denetim (`app/domain/rag.py::check_sentence`): geçerli atıf, alıntı atıflı parçada birebir (büyük/küçük harf ve boşluk normalize), cümledeki her sayı alıntıda. Geçmeyen cümle `rejected` (gerekçeli) — kullanıcıya yanıt olarak gösterilmez.
- Sınır: anlam (ör. "öldü" ↔ "yaralandı") otomatik doğrulanmaz; arayüz her cümlenin alıntısını gösterir ve bunu açıkça yazar.
- Kayıt: `assistant_queries` (soru, filtre, getirilen parçalar, yanıt + reddedilenler, model, prompt sürümü, süre) + `ai_processing_logs` task=`assistant`.

## Konum rolü ve konumlandırma (`extract-v4`, 2026-12-17)
- Denendi, alınmadı (2026-12-19): "kararın konusu olan yer olay yeri değildir" kuralı. 10 haberde `qwen3.8-27b` ile kazanç yok; bir askerî üs `force_position` → `mentioned`, bir saldırı yeri `event_site` → `mentioned` kaydı.
- Her konuma rol: `event_site` / `mentioned` / `reported_origin` / `force_position`. Model emin değilse `force_position` seçmeli (prompt).
- `force_position` hiç kaydedilmez (ne konum ne konum iddiası). `reported_origin` en fazla il, koordinatsız. Rolü olmayan eski konumlar çatışma olaylarında en fazla il.
- Koordinat yalnız gazeteciden (`app/domain/geocode.py` kuralları, `app/services/geocoding.py`): tam ad eşleşmesi (normalize, Türkçe harf katlama), ülke ipucu, ", Eyalet" niteleyicisi (eşleşmezse belirsiz), "kuzey/southern" → alan (nokta yok), "mahallesi/köyü/base/airport" → şehir altı (çözülmez), genel terimler ("Gulf", "border") yer değildir. Aynı adlı birden çok yer: nüfus 10 kat baskın değilse belirsiz kalır.
.
- Bilinen sınırlar: LLM ile aday seçimi yok (yalnız kural); CGAZ il adları yerel dilde ("Sardegna"); CGAZ Rusya ADM2 Moskova hatası.

## Kurum modeli karşılaştırması (`extract-v6`, 2026-12-19)
- Varsayılan çıkarım modeli `qwen3.8-27b` (`openai_compatible`, yalnız kampüs ağı); yedek `qwen3:8b`. Metinler dış sunucuya gider.
- 20 haber (8B'nin ilgili dediği 14 + ilgisiz dediği 6), 8B'nin kayıtlı çıktısına karşı; elle etiketli set değil. Konum: 7 → 13, gazetecide çözülen 3 → 5, elenen alan 70 → 34, ilgili 14 → 10. Medyan süre 20 → 37 sn (test 4 eşzamanlı istekle).
- Çözülemeyenler çoğunlukla gazeteci eksikliği (Yunanistan yerlerinin Türkçe adları: Dimetoka, Kumçiftliği, Meriç).

## Görsellerden konum önerisi (`media-geo-v3`, 2026-12-18)
- Model: yerel `qwen2.5vl:7b` (Ollama, Apache-2.0). Görsel 1024 px JPEG'e küçültülür; dış API'ye görsel gönderilmez (sağlayıcı katmanında zorunlu).
- Çıktı (Pydantic, `extra=forbid`): içerik bayrakları (askerî unsur/ekipman, atış/fırlatma, askerî tesis, tanınabilir kişi), görünen yazılar, sahne, ≤5 yer adı adayı + dayanak (`visible_text` / `landmark` / `article_context`) + kanıt. Koordinat, mesafe, yön alanı yoktur.

- `visible_text` dayanağı yalnız kanıt transkripsiyonda geçiyorsa kalır; değilse `unverified`.
- Aday adlar normal gazeteci kurallarıyla çözülür (`decide`, rol event_site). Konum yalnız analist onayıyla oluşur; koordinat gazeteciden gelir. Yakın tarihli çatışma olaylarında normal gizleme geçerli.
- Liste ucu, dayanağı `visible_text` / `landmark` olan şehir adaylarına sunum anında gazetteer noktasını ekler (`gazetteer.city_point`; saklanmaz, modelden gelmez).
- Kamera GPS'inin tam noktası (`gazetteer.camera_point`) onaydan önce yalnız `events:review` yetkisine döner. Çatışma gecikmesi önerilerdeki bu iki alana uygulanmaz, onaylanan konuma (`location_view`) uygulanır.
- Yüz tanıma yoktur; `identifiable_people` yalnız bilgi amaçlı bayraktır.
- v3 (2026-12-18): canlıda model haber başlığını görselde yazıyormuş gibi `visible_text`'e kopyalıyordu (Yunanca örnek; şemasız OCR denemesi aynı görselde "yazı yok" dedi). İstem: "başlığı visible_text'e kopyalama"; ayrıca `drop_headline_echo` başlığa ≥%60 benzeyen ≥12 karakterlik transkripsiyonları atar (kısa tabelalar, ör. "YHT", kalır). Yeniden denemede yankı yok, "Athens" önerisi `unverified`. Okuma ölçümü (6 görsel, şemasız OCR ile karşılaştırma): yazı olan görselde ikisi de okudu (YHT / HT 80001; OCR ek olarak TCDD), yazısız 4 görselde v2 bir kez "OLAT" uydurdu. Gecikme 65–260 sn (GPU haber kuyruğuyla paylaşılıyor).
- Gölge denetimi (ShadowFinder benzeri, `app/domain/sun.py`, NOAA güneş konumu): analist nesne yüksekliği + gölge uzunluğu + UTC zaman (± belirsizlik) girer; ölçülen güneş yüksekliği her çözülmüş adayın ve her ilin (iç nokta) o andaki güneş yüksekliğiyle karşılaştırılır. Çıktı yalnız karar (uyumlu / uyumsuz / güneş ufkun altında) ve ülke adları; koordinat ya da enlem bandı döndürülmez, sonuç saklanmaz (yalnız denetim kaydı). Reddedilmiş (kuvvet/atış) analizlerde çalışmaz.
- Ölçüm (`python -m evals.media_geo`, OSV-5M test, 2026-12-18): OSV-5M ülke ilk tahmin isabeti ham görselle %70,5, ilk 3'te ~%66 (1000 görsel, q78 ile). Depolama kalitesi kritik: WebP q78 → %51, q95 → %68,5. Varsayılan 95'e çıkarıldı.
- OSV-5M ülke ipucu (isteğe bağlı): eleme geçen görsel `osv5m` servisine gider; 11.399 quadtree hücresinin softmax skorları ülke bazında toplanır, ilk 3 ülke (≥0,03) `country_hints` olarak saklanır. Model skorudur, olasılık değildir; adayları değiştirmez, konum üretmez. Regresyon başlığı yok (nokta hiç hesaplanmaz). Canlı ilk ölçüm (8 haber görseli): tabelalı/bayraklı/resmî bina görsellerinde doğru ülke 0,83–0,91; tren, liman, enkaz, havalimanı görsellerinde yanlış (model sokak düzeyi görüntüyle eğitildi).
- v2 notu: Ollama `format` şeması yalnız zorunlu alanları üretir; görsel şemasında varsayılanlı alan bırakma. Alan sırası = modelin düşünme sırası (önce yazı, sonra sahne, sonra bayraklar ve adaylar).

### Uydu görüntüsünden konum (2026-12-21)
- Dil modeli kullanılmaz. EarthLoc (MIT) betimleyicisiyle benzer 20 parça bulunur; DISK + LightGlue ortak noktaları ve RANSAC homografisi ile görüntü referansın üstüne oturtulur. En az 60 ortak nokta, %25 oran ve makul bir dörtgen yoksa aday atılır (`infra/satloc/match.py`).
- Bütün dünyada arama (2026-12-21): yeri bilinen 16 astronot fotoğrafının 9'u bulundu, 1'i yanlış yere kondu (31 ortak nokta); eşik 30'dan 60'a çıkarıldı. Eşik seçiminde kullanılmayan yeni 16 fotoğrafta 12 bulundu (merkez hatası 2-26 km), 4 "bulunamadı", yanlış yer yok. Örnek küçüktür; fotoğraflar EarthLoc veri setindendir.
- Haber görsellerindeki doğruluk **ölçülmedi**. Bölge aramasında yalnız işlerlik denemesi yapıldı: Roma'da 5 Aralık 2026 Sentinel-2 görüntüsünden kesilmiş 6 parça (1,5-20 km, döndürülmüş), 12 Aralık görüntüsünde 10 m içinde bulundu; yanlış bölgede aranan 3 parçanın üçünde "bulunamadı" döndü. Aynı uydu ailesi olduğu için kolay durumdur; başka uydu ve haber görsellerinde sonuç daha kötü olabilir.

### "Görselden Konum" sayfası (2026-12-21)
- Olaysız yükleme (`services/image_geo.py`), aynı analiz (`media_geo.run`). `event_id` boşken kayıt yalnız yükleyene görünür, onaylanamaz ve `KEEP_DAYS` (7) sonra silinir; olaya bağlanınca olağan olay görseli olur. Günlük sınır denetim kaydından sayılır (silmek hakkı geri vermez).

### Otomatik öneri (kapalı, 2026-12-19)
- `stratos.ai.media_geo_auto`: konumu olmayan olayların görselini kuyruk boşken sıraya koyar (olay başına 1, 24 saatte en çok 100). Zamanlama satırı `app/workers/celery_app.py` içinde yorumda; GPU desteği gelince `#` kaldırılır ve `beat` ile `worker-ai` yeniden kurulur.
- Yalnız öneri üretir; konum analist onayıyla oluşur. İçerik elemesi yok: askerî unsur, atış, askerî tesis ve tanınabilir kişi işaretleri yalnız kaydedilir.

### EXIF ve kamera GPS (2026-12-18)


## Güvenlik sayfası bölge özeti (`area-sum-v2`, 2026-12-25)
- Seyahat kontrolünde (il/ilçe) "YZ özeti oluştur": son 90 günde o alanda listelenen haberlerin 2–5 cümlelik yeniden anlatımı. Kişi ister (`assistant:use`), `assistant` kuyruğunda yapılır, `area_summaries`'e yazılır; liste değişince "güncel değil" işaretlenir.
- Girdi yalnız sayfanın gösterdiği liste (`safety.area_summary`): C = sistemin saydığı toplamlar, E1… = olaylar (tarih, tür, kaynağın kullandığı yer adı, başlık, doğrulama durumu). Koordinat yok.
- Elenen cümle (`ai/area_summary.check`): geçerli kanıt numarası yok; güvenlik hükmü / risk / tavsiye / tahmin kalıbı ("güvenli", "tehlikeli", "kaçının", "bekleniyor"…; "güvenlikle ilgili" hariç); dayandığı kanıtta olmayan sayı (tarihten yalnız yıl ve gün sayılır, ay sayısı değil). Cümle içine yazılan "[E3]" işaretleri silinir. Hiç cümle kalmazsa ikinci deneme reddin nedeniyle yapılır, yine kalmazsa özet yayımlanmaz (`unsupported_answer`).
- v2: canlı Kiev örneğinde "Rusya savaşı sonlandırırsa istifaya hazır" başlığı "istifa açıklaması"na kısaltıldı; istem koşul ve niteleyicileri korumayı söyler.
- Denetlenmeyen: cümlenin kanıtı doğru özetleyip özetlemediği (yalnız numara ve sayı denetlenir). Kalıp listesi Türkçe/İngilizce; başka dilde hüküm cümlesi kaçabilir.

## Ülke çifti değerlendirmesi (`assess-v3`, 2026-12-19)
- v3: yalnız Rusya'yı kapsayan 2017–2018 tatbikat seti başka çiftlere "kayıt yok" diye veriliyordu; İsrail–Türkiye'de "iş birliği askıda" yanlış çıkarımına yol açtı. İstem: kayıt yokluğundan sonuç çıkarma, iddiayı iddia olarak yaz, beklenti öteki ülkeye yönelik olsun.
- v2: model kanıt numarasını cümle içine de yazınca ("[G3]") sayı denetimi doğru cümleleri eliyordu; işaretler artık sayı sayılmaz ve metinden çıkarılır. İkinci deneme reddin nedenini modele söyler (sıcaklık 0'da aynı soru aynı yanıtı veriyordu).
- Girdi yalnız sistemdeki kayıtlar: G = son bir yılda iki ülke arasındaki gelişmeler (en çok 18), B = birinin üçüncü ülkelerle gelişmeleri (en çok 8), P = geçmiş veri setleri. Yalnız varsayılan sohbet modeli.
- Elenen ifade: kanıt numarası yok/bilinmiyor, kanıtta olmayan sayı, konum/fırlatma/hedef ifadesi, AB yerine ABD. Özet ya da hiç beklenti kalmazsa değerlendirme gösterilmez; ifadeler düzeltilmez, atılır.
- Kod sınırı: tek kaynağa dayanan beklenti "muhtemel" olamaz; 3'ten az kaynak → güven düşük; 5'ten az kaynak ya da 100'den çok okunmamış haber → en çok orta.
- Denetlenmeyen: gerekçenin mantığı ve kaydın kendisinin doğruluğu (gelişme kayıtlarının ~%9'u hatalı/zayıftı). İsabet ölçülmedi.
