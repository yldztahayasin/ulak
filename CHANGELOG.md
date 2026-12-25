# Changelog
- Görsel konum önerilerinde içerik elemesi kaldırıldı: askerî birlik/teçhizat/atış/tesis görünen fotoğraflar artık reddedilmiyor; adaylar üretiliyor ve GPS noktası tam koordinat adayı olarak saklanıyor. `screen()` her zaman kabul eder, `facility_cap` kullanılmıyor. Prompt `media-geo-v5`.
## [Unreleased] — 2026-12-17
### Added (güvenlik sayfası YZ bölge özeti) — 2026-12-25
- Seyahat kontrolü panelinde "YZ özeti": o il/ilçede son 90 günde listelenen haberlerin birkaç cümlelik özeti; her cümle köşeli parantezle kaynak olaylara bağlanır. Risk değerlendirmesi ya da tavsiye değildir; hüküm veren, kaynak göstermeyen ya da kanıtta olmayan sayı kullanan cümleler atılır (AI_PIPELINE.md). Prompt `area-sum-v2`.
- `GET|POST /safety/areas/{id}/summary` (POST: `assistant:use`), görev `stratos.assistant.summarize_area`, tablo `area_summaries` (migration `0030`).

### Changed (güvenlik haritası, ana sayfa haritası, kaynaklar) — 2026-12-25
- Güvenlik haritası izleme bölgelerini çizer (il/ilçe sınırı ya da yarıçap çemberi); listede bölge adına tıklayınca harita oraya gider. İzleme bölgesi yanıtına `geometry` ve `bbox` eklendi.
- Ana sayfa haritası: katman paneli (tarayıcıda hatırlanır; ülke baloncukları ve bağlantılar varsayılan kapalı), tam ekran, dünya görünümü.
- Kaynaklar: CSIS yeni besleme adresiyle (`/rss.xml`) aktif; Hellenic Navy pasif (2026-12-20'den beri 403); GDELT DOC denendi, asıl sorguyla yine HTTP 429 verdi, pasif kaldı (çekim aralığı 180 dk).
- Ön yüz `UI_BIND_ADDR` ile yerel ağa açılabilir (varsayılan 127.0.0.1); `scripts/start.ps1` yığını başlatır, gerekirse güvenlik duvarı kuralı ekler.

### Fixed (görsel yükleme sınırı) — 2026-12-21
- Sayfada 20 MB yazdığı hâlde 2 MB üstü görseller reddediliyordu ("Request Entity Too Large"). Görselden Konum ve olay sayfası yüklemelerinde sınır nginx, API ve işleme adımında 20 MB / 100 megapiksel oldu; diğer uçlar 2 MB kaldı. 40 megapikselden büyük fotoğraflarda kamera GPS'i artık okunuyor. Telefonların çok kareli JPEG'i (MPO) kabul ediliyor; ilk kare kullanılır.

### Added (uydu görüntüsünden konum) — 2026-12-21
- "Görselden Konum" sayfasında "Uydu görüntüsü olarak ara": (a) şehir yazılır, görüntü o yerin 10 km çevresindeki son bulutsuz Sentinel-2 görüntüsünde aranır; (b) bütün dünyada, EarthLoc 2021 arşivinde (yalnız uzaydan geniş görünümler). Sonuç nokta değil alandır; görüntü haritaya serilir. Üst üste oturmayan görüntüde "bulunamadı" yazar.
- Yüklemede "Normal fotoğraf / Uydu görüntüsü" seçilir (`kind`); uydu görüntüsünde görsel model çalışmaz. Yanlış seçim sonuçtaki sekmeden düzeltilir.
- Yeni isteğe bağlı iç servis `satloc` (`infra/satloc`, profil `satloc`), `satellite_searches` tablosu (migration `0029`), `GET /image-geo/places`, `POST /image-geo/{id}/satellite`. Yalnız yükleyen görür, olaya konum yazmaz, günlük 20 hakka dahildir. Kurulum: OPERATIONS.md §13. `SATLOC_URL` boşsa sayfada görünmez.

### Added ("Görselden Konum" sayfası) — 2026-12-21
- `/image-geo`: olaydan bağımsız görsel yükleme; kamera GPS'i hemen (MGRS + enlem/boylam), şehir önerileri görsel modelden, ayrı küçük harita. Yalnız `events:review`; herkes yalnız kendi yüklemesini görür. Kişi başı 24 saatte 20 analiz; olaya bağlanmayan görsel 7 gün sonra silinir (`stratos.system.purge_image_geo`, saatlik).
- `GET|POST /image-geo`, `GET /image-geo/{id}/image`, `POST /image-geo/{id}/retry|attach`, `DELETE /image-geo/{id}`. Haritaya yalnız olaya bağlanıp olay sayfasında onaylanınca düşer. Migration `0028`: `analyst_images.event_id` ve `media_geo_analyses.event_id` isteğe bağlı.

### Added (görsel konum önerilerinde şehir noktası) — 2026-12-21
- Dayanağı "görünen yazı" ya da "tanınan yer" olan şehir önerilerinde gazetteer noktası enlem/boylam olarak gösterilir (`gazetteer.city_point`); fotoğrafın çekildiği yer değildir. Doğrulanmamış / yalnız başlık önerilerinde, il/ilçede gösterilmez.
- Kamera GPS'i olan görsellerde tam çekim noktası (enlem/boylam, 6 ondalık) onaydan önce inceleme yetkisi olanlara gösterilir (`gazetteer.camera_point`); izleyicilere gösterilmez. Çatışma gecikmesi bu iki alana uygulanmaz; onaylanan konumun haritada sunumunda sürer. GPS'i olmayan görselde çekim noktası bilinemez, tahmin edilmez.
- Noktası olan önerilerde il/ilçe yerine MGRS yazılır (`shared/mgrs.ts`; çekim noktası 10 m, şehir noktası 1 km), yanında enlem/boylam. Noktası olmayanlarda il/ilçe kalır.

### Added (otomatik konum önerisi, kapalı) — 2026-12-19
- `stratos.ai.media_geo_auto` yazıldı; zamanlaması GPU desteği gelene kadar yorum satırında (`app/workers/celery_app.py`). Haritaya eklemek için onay zorunlu; içerik elemesi yok, işaretler yalnız kaydedilir.

### Changed (bilgi grafiği yeniden tasarlandı) — 2026-12-19
- Ülke/kuruluş seçilince adım adım açılan harita: taraf → konular (kategori) → olaylar → olayda geçenler. Aynı anda tek konu ve tek olay açık; olaylar 10'ar gelir.
- İkinci taraf seçilebilir ("Türkiye ile İsrail"): yalnız ortak olaylar kalır; seçim adreste durur (`?center=…&with=…`). Dönem: tüm tarihler / son 30 / son 7 gün.
- Genel görünümde her düğümün yalnız en güçlü 2 bağı çizilir (çizilen ve toplam sayı yazar); tıklanan düğümün haritası açılır. Aynı veri hep aynı yerleşimi verir.
- `GET /graph` `limit` üst sınırı 40 → 200.

### Added (YZ değerlendirmesi) — 2026-12-19
- `country_assessments` (migration `0027`, istem `assess-v3`): ülke çifti için YZ'nin 3 aylık davranış beklentisi, gerekçe, izlenecek işaretler, karşı senaryo ve bilinmeyenler; her ifade numaralı kanıta bağlı. Her çalıştırma yeni satırdır, eskiler saklanır.
- `GET|POST /relations/{a}/{b}/assessment`, `POST /assessments/{id}/review` (analist onayı/reddi); örüntü listesinde ilk beklenti. Görev `stratos.ai.refresh_assessments` (saatlik; en az 2 kaynaklı ve değişen çiftler, çift başına günde en çok bir kez).

### Added (geçmiş kayıtlar ve örüntüler) — 2026-12-19
- `history_records` (migration `0025`): haberlerden ayrı, açık veri setlerinden geçmiş kayıtlar. DCAD v1.0 (savunma anlaşmaları, 1980–2010) ve ABD silah satış bildirimleri (Federal Register API; taranmış eski yıllar okunamaz). `python -m app.cli history dcad|us-sales [--from-year Y]`; yeni bildirimler günlük görevle gelir. Veri paketine girmez.
- `GET /countries/{iso2}/history[?partner=XX]` ve `GET /stats/patterns[?country=XX]`: bugünkü gelişmelerin geçmişle kural tabanlı karşılaştırması, sayılarıyla. Ülke ve ülke çifti sayfasında "Geçmiş"; analiz ve ülke sayfasında "Örüntüler".
- Ortak tatbikatlar: JME (1977–2016) ve Rusya (2017–2018), elle indirilen dosyalardan `python -m app.cli history exercises`. Yalnız en çok 5 ülkeli tatbikatlar ülke çifti bağı sayılır; yer ve kuvvet bilgisi alınmaz.
- Yüklenen belgeler (`relations-doc-v2`, migration `0026`): olay üretmese de ilk ~120.000 karakteri (yaklaşık 40 sayfa) parça parça okunur; yılı metinde yazan eski gelişmeler "Geçmiş"e, son bir yılınkiler bugünkü gelişmelere girer. Tarihsiz belge örüntülerde bugün sayılmaz. Belgeler sayfasında bulunan kayıt sayısı.
- Kategori filtresinde "Tümünü seç / Seçimi kaldır".

### Fixed (robots.txt) — 2026-12-19
- `robots.txt` isteğine 200 dışında başarılı yanıt (ör. 202, bot doğrulaması) artık izin sayılmaz; kaynak o an okunmaz.

### Added (ülkeler arası ilişki kaydı) — 2026-12-19
- `document_relations` (migration `0023`, `0024`): haber başına "kim, kime/kiminle, ne yaptı" — tür, aşama, dayanak (olgu / resmî iddia / basın iddiası), iddia eden, sistem, haberdeki birebir alıntı ve kısa Türkçe cümle. Alıntısı haberde bulunmayan, yorum olan, eski arka plan bilgisi veren, koordinat içeren kayıt saklanmaz.
- `GET /countries/{iso2}/acts[?partner=XX]`: aynı sistem/proje veya aynı türde yakın tarihli benzer olaylar tek konu sayılır (kural tabanlı, `domain/relations.py`). Ülke ve ülke çifti sayfasında "Ülkeler arası gelişmeler".
- `ai-extract-relations` görevi (10 dk) ve `python -m app.cli relations [--dry-run|--limit N|--pause S]`; modelin günlük sınırının %80'inden sonra durur, kalan pay yeni haberlere kalır.

### Changed (Türkçe başlıklar) — 2026-12-19
- Türkçe başlık ayrı bir adımda çevrilir (`app/ai/titles.py`, `title-v2`; özel ad yazım listesi, yarım İngilizce/eksik ad/uydurma sayı denetimi). Türkçe haberde özgün başlık kullanılır. Ölçüm: analizle birlikte yazılan 83 başlığın 34'ü anlamı bozuyordu; ayrı adım 44'te 2, kurallar düzeltilince 39'da 0 (tek değerlendirici).
- Yalnız varsayılan sohbet modeli çevirir; ulaşılamazsa analizin başlığı kalır, `ai-translate-titles` görevi (10 dk) sonra yeniler. Her çeviri modelin günlük sınırından bir çağrı kullanır.
- Migration `0022`: `events.title_tr_version`, `title_tr_previous` (eski başlık saklanır). `python -m app.cli titles [--dry-run|--undo|--limit N]`. Elle düzenlenen başlık değiştirilmez.

### Added (yedek, git) / Fixed (tarih filtresi) — 2026-12-19
- `backup` servisi: günlük, doğrulanan `pg_dump`; ayrı diske; son 14 yedek (OPERATIONS.md §11). Proje git deposu oldu.
- Tarih filtresi: olay tarihi bilinmeyen olaylar (501'in 459'u) yayın tarihine göre süzülür; önceden filtre seçilince görünmüyorlardı. Zaman çizelgesi ve güvenlik sayfasıyla aynı kural.

### Changed (ilgi filtresi `rel-v2`) — 2026-12-19
- Ege, Kıbrıs, Mavi Vatan, Batı Trakya, Türkiye savunma ve Suriye haberlerinden 300 yeni etiketle yeniden eğitildi. Konu testinde (eğitime girmeyen 104 haber; tartışmalı 16 haber hariç) yakalama 0,91 → 0,99, isabet 0,96 → 0,97; genel testte (185 haber) yakalama 0,975 → 1,00, isabet 0,93 aynı. Aynı olayın farklı haberleri iki tarafta da olabildiği için konu testi biraz iyimserdir.

### Added (ilgisiz olayları gizleme) — 2026-12-19
- `events.hidden_at` / `hidden_reason` (migration `0021`): gizli olay silinmez; harita, liste, istatistik, rapor, bildirim, asistan, grafik ve eşleştirmede yer almaz. Doğrulama sayfasında "Gizlenenler" sekmesi, olay sayfasında Gizle / Yeniden göster (`events:review`, denetim kaydı).
- `python -m app.cli hide-irrelevant --below 0.2 [--dry-run] [--undo]`: bütün haberleri eşiğin altında puan alan, insan eli değmemiş gerçek olayları toplu gizler.
- Yeniden işlenen haber ilgisiz çıkarsa, tek kaynağı o haber olan olay gizlenir.

### Fixed (haberi yeniden işleme) — 2026-12-19
- `process_document(force=True)` işlenmiş haberde `uq_translations_doc_field_lang` hatası veriyordu. Artık haberin bağlı olduğu olay güncellenir, ikinci olay açılmaz; olayın başka kaynakları varsa yalnız bu haberin kanıtı yenilenir.
- İnsan eli değmiş olay (inceleme, düzenleme, birleştirme, ayırma, çözülmüş çelişki) yeniden işlemede değişmez, model çağrılmaz.

### Fixed (belge yükleme testi) — 2026-12-19
- **Otomatik eşleştirme 2026-12-17'den beri çalışmıyordu:** uygulama oturumu `autoflush=False`, yeni olayın gömmesi yazılmadan aranıyordu. `match_event` başta `flush` yapıyor; entegrasyon testleri de artık canlıdaki oturum ayarıyla koşuyor (düzeltme olmadan 7 test düşüyor).
- Elle yüklenen belge gerçek haberle eşleşebiliyor ve birleşebiliyor; yalnız demo ayrı (`matching.same_pool`). Birleşen olayın kökeni kaynaklarından belirlenir. Asistan ve bilgi grafiği de yüklenen belgeleri kapsar.
- HTML yüklemede yalnız `<main>`/`<article>` metni saklanır; menü, üst ve alt bilgi atılır (`ai/text.py::page_text`). Toplanan haberlerin temizliği (`build_clean_text`) değişmedi: 5.000 haberde aynı çıktı.
- Özetler: kendini tekrar eden cümleler ve uzunluk sınırında yarım kalan son cümle atılır (`tidy_summary`). Sayı denetiminde ondalık artık tam sayıya eşit sayılmaz ("3,6 ay" ≠ "36 ay").
- Yer rolü hatası (Kulevi) eski `qwen3:8b` modelindendi; `qwen3.8-27b` aynı istemle doğru işaretliyor. Denenen istem eki başka yerleri bozduğu için alınmadı.
- Kaynak seçilmemişse özgün bağlantının sitesinden bulunur (tek eşleşme varsa). Yeni kaynak kaydı: Avrupa Komisyonu (yalnız yükleme).
### Added (anlamsal ilgi filtresi) — 2026-12-19
- Her kaynağın haberi büyük modelden önce anlamına göre puanlanır (`app/ai/relevance.py`: bge-m3 gömmesi + lojistik regresyon, `rel-v1`; migration `0020`). Eşik ayarı `ai.relevance_threshold` (0,5). Puan ≥ eşiğin yarısı ve başlıkta strateji terimi varsa kararı büyük model verir.
- Kelime ön filtresi yalnız puanlanamayan haberlerde yedek kaldı. Filtreye takılan haber silinmez, `irrelevant` olur; gerekçesi ve puanı kayıtlıdır.
- Ölçüm (elle etiketli, eğitimde kullanılmamış 185 haber; tartışmalı 15 haber hariç): isabet 0,93, yakalama 0,975 (0,25'lik alt sınır aynı örnekte seçildi, biraz iyimser). Kelime filtresi: 0,38 / 0,90. Etiketler ve eğitim: `backend/evals/relevance/`.
- Canlı: bekleyen 4.300 → ~2.100; eski filtrenin yanlış elediği 246 haber geri alındı.

### Added (OpenAI uyumlu kurum API'si) — 2026-12-19
- `OPENAI_COMPATIBLE_DISABLE_THINKING`: `openai_compatible` isteklerine `chat_template_kwargs.enable_thinking=false` ekler (varsayılan kapalı).
- `qwen3.8-27b` (`llm.ticaret.edu.tr`, yalnız kampüs ağı) varsayılan çıkarım modeli yapıldı; yedek: yerel `qwen3:8b` → `qwen2.5:7b`. Haber ve yüklenen belge metinleri bu sunucuya gider. 20 haberlik karşılaştırma: `AI_PIPELINE.md`.
- Compose `extra_hosts`: adres kampüsün birinci DNS sunucusunda olmadığı için sabit IP (`10.1.4.87`); DNS düzelince kaldırılmalı.
- Bağlantı süresi sınırı 5 sn; HTTP 429/503'te aynı modele tekrar denenmez, yedek modele geçilir.

### Added (haritada YENİ rozeti) — 2026-12-19
- Son 24 saatte gelen olaylar haritada kırmızı "YENİ" rozetiyle işaretlenir: olay yeri noktası/kümesi ve ülke düzeyinde. Haberin yayını 48 saatten eskiyse (kuyruktan geç işlenen) rozet almaz. `/map/countries` → `new_events`, `new_window_hours`; `/map/locations` → `is_new`. Çatışma gecikmesi aynen geçerli: bekletilen olay rozetle de görünmez.
- Harita noktaları ve ülke sayıları dakikada bir yenilenir.

### Fixed (ön filtre Rusça/Türkçe boşlukları, dil etiketi) — 2026-12-19
- Ön filtrede Rusça liste yoktu, Türkçede donanma, abluka, istihbarat, Hizbullah, işgal vb. eksikti: stratejik haberler modele gitmeden eleniyordu. Terimler eklendi; yanlış elenen 68 haber kuyruğa geri alındı.
- Ülke eşleşmesine Hürmüz / Devrim Muhafızları (İran), Husiler (Yemen), Seul, Ketaib, Mossad eklendi (`FACTS_VERSION` 2).
- `language_hint`: kaynakta tanımlı dil, beslemenin bildirdiğinden önce gelir (Şarku'l Avsat Türkçe "ar", Cyprus Mail "el" bildiriyordu). Toplanan haberlerde Arapça metin yok.

### Added (kuyrukta ülke önceliği, yönetici ayarı) — 2026-12-19
- Kuyruk sayfasında "Ülke önceliği" paneli (`ai:admin`): ağırlıklı ülke grupları (varsayılan Türkiye 100, komşular 85, en çok etkileşilen ülkeler 70, Balkanlar / Orta Asya 55, Orta Doğu ve Kuzey Afrika 50), grup/ülke ekleme-çıkarma, otomatik etki ağırlığı (son 30 günün olay sayısı), en yeni haberlere ayrılan pay (%20), Türkiye ile ortak olaylardan öneri. Kayıt anında uygulanır, denetim kaydına yazılır. `GET/PUT /queue/priority`, ayar `queue.priority`.
- Puan = ülke ağırlığı × yer (başlık 1, ilk satırlar 0,7) × konu (stratejik terim başlıkta 1, ilk satırlarda 0,75, yoksa 0,4). Model çağrısı yok; ülke adları TR/EN/EL/BG/RU (`domain/priority.py`); Arapça kaynak yok, Arapça liste de yok. Yalnız sırayı değiştirir. Migration `0019_queue_priority`.
- "En çok etkileşilen ülkeler" listesi elle seçilmiş varsayılandır; kendi verimiz henüz yetersiz (en çok 2 ortak olay).

### Changed (çıkarım şeması küçüldü, kuyruk) — 2026-12-19
- `extract-v6`: modele giden şemada liste/uzunluk sınırları (`MAX_ITEMS`, `MAX_CHARS`, alıntı 200), ilgisiz haberde `is_relevant: false` sonrası erken bitiş (yalnız Ollama). Pydantic doğrulaması ve alıntı denetimi aynı. İlgililik kuralı sıkılaştı: 56 haberde "ilgili" 44 → 33 (eski istem 42); elenenlerde savunma/çatışma haberi yok, sınırda iki haber var.
- Çıktı sınırında kesilen yanıt aynı girdiyle tekrar denenmiyor; bir kez "daha kısa" isteniyor, sonra yedek model.
- `pipeline.settle_cheap`: model gerektirmeyen haberler (ön filtre, kısa metin) dağıtımdan önce sonuçlanıyor. İlk çalıştırma: 3.573 haber, 69 sn.
- Aynı 25 haberde eski → yeni: ilgili 26 → 20 sn, ilgisiz 10,7 → 4,7 sn, kesilen 118 → 29 sn (3 örnek). "Kısa yaz" talimatı da denendi; doğrulanan ülke/iddia sayısını düşürdüğü için alınmadı.

### Fixed (görsel eleme kaydı) — 2026-12-19
- `media-geo-v4` şemasının serbest metin alanı (`classification_reason`) reddedilen fotoğraflarda da `flags` içinde saklanacaktı; artık yalnız dört evet/hayır işareti yazılır (`SCREENING_FLAGS`). Test sahteleri v4 alanlarına uyarlandı; lejant E2E testi harita yerleşimini bekliyor.

### Changed (ad: Haberci) — 2026-12-19
- Projenin görünen adı STRATOS yerine **Haberci**: arayüz (TR/EN), sekme başlığı, API başlığı, rapor dosya adı (`haberci-…`), Grafana panosu, asistan istemi (`rag-v3`), dış isteklerdeki User-Agent (`Haberci-research-bot`), belgeler.
- Teknik kimlikler bilerek aynı: compose projesi ve hacimler, DB adı/kullanıcısı, `STRATOS_*` ortam değişkenleri, Celery görev adları, Redis anahtarları, metrik adları, veri paketi biçimi, `admin@stratos.local`, tarayıcı saklama anahtarları. Çıkarım istemi (`extract-v4`) de değişmedi.

### Added (son dakika bandı; harita lejantı) — 2026-12-18
- Gösterge panelinde "Son dakika" kayan bandı: en son gelen 15 olay (`/events?sort=created_at`, panel filtreleri uygulanmaz, demo ayarı uygulanır), dakikada bir yenilenir. Üzerine gelince/odakta durur; `prefers-reduced-motion` kullanıcıda durağan, elle kaydırılır. Tıklayınca olay sayfası. `features/events/NewsTicker.tsx`, i18n `ticker.*`.
- Harita lejantı haritanın üstünden alındı, altında ayrı şerit: künye ve verilerle çakışmıyor.
- E2E: lejant haritanın altında, bant olaya gidiyor; kategori filtresi testi konumsal seçimden ada geçti (harita katman kutularına denk gelebiliyordu). Salt okuma e2e 27 geçti / 16 atlandı.

### Changed (açık tema: kırık beyaz) — 2026-12-18
- Koyu tema kaldırıldı; tek tema açık (kırık beyaz `#f7f5f0`, kartlar `#fdfcfa`, sıcak taş tonları). Bileşenler değişmedi: `index.css` `@theme` içinde slate ölçeği ters çevrildi, vurgu renklerinin açık/koyu tonları yer değiştirdi (500/600 aynı). Metin tonları zeminde WCAG AA.
- Harita Protomaps `light` stiline geçti (`basemap/assets/sprites/light*`, basemaps-assets v4; `dark*` duruyor). Okyanus, sınır, yoğunluk ve nokta renkleri, popup, zaman çizelgesi, grafik ve kategori paleti açık zemine göre koyulaştırıldı. Tehlike düğmesi `rose-600`.
- Doğrulama: tsc, vitest 13/13, build, e2e (salt okuma) 25 geçti / 16 atlandı (yazma akışları ayrı yığında).
### Changed (EXIF otomatik, GPS nokta adayı) — 2026-12-18
- EXIF yüklemede otomatik çıkarılır; özet genişledi: lens, odak (35 mm eşd.), diyafram, pozlama, ISO, flaş, orijinal boyut, yön. Seri no / sahip / benzersiz kimlik hâlâ alınmaz.
- Kamera GPS'i içerik elemesi geçince **nokta adayı** olur (önceden yalnız ilçe); analist onaylarsa `precision=point` konum. Askerî tesis görünen fotoğrafta ilçe sınırı sürer; çatışma olaylarında nokta gecikme dolana kadar verilmez (`point_withheld`). Nokta onaydan önce API'de dönmez.
- Analist yüklemesi: tarayıcının orijinali yeniden göndermesi kaldırıldı. Orijinal `analyst_images.original_data`'da (migration `0018`) yalnız eleme bitene kadar tutulur; eleme geçince GPS sunucuda okunur, reddedilince okunmadan silinir. Haber görsellerinde de aynı (orijinal kaynaktan yeniden okunur).
- İçerik elemesi değişmedi (askerî unsur / atış noktası konumu yazılmaz kuralı).
### Added (barındırılan API karşılaştırması) — 2026-12-18
- Kapasite panelinde "Barındırılan API ile çalışsaydı": ölçülen token'lar Claude (Fable 5.2, Opus 5.5, Sonnet 5.5, Haiku 5.5) ve GPT (6.3 Astra, 6.2 Sol, 6.1 Terra, 6 Luna) liste fiyatlarıyla; pencere, aylık (30 gün), Batch API (%50) ve 1000 haber başına. Fiyatlar `cost.compare_prices` ayarında tarih ve kaynakla (2026-12-18); koda gömülü değil. Yaklaşık: tokenizer farkı, düşünme token'ları, önbellek panelde yazılı.
### Added (token ve maliyet, yalnız yönetici) — 2026-12-18
- Kapasite paneline "Token ve maliyet": görev ve model bazında girdi/çıktı token (`ai_processing_logs` + görsel konum), haber başına token, harici API maliyeti (yalnız `cost.model_prices` girilmiş modeller), elektrik tahmini (model süresi × `cost.gpu_watts` × `cost.kwh_price`), 1000 haber başına maliyet. Ayar yoksa tahmin yok ("ayarlanmadı"); yerel modelin maliyeti 0 gösterilmez.
- Migration `0017_media_geo_tokens`: `media_geo_analyses.input_tokens/output_tokens`. Embedding çağrıları token kaydı tutmadığı için sayılmaz.
### Added (YZ kapasite göstergesi, yalnız yönetici) — 2026-12-18
- `GET /queue/capacity` (`ai:admin`), `domain/capacity.py`, `services/capacity.py`: saatlik gelen/işlenen haber, YZ işçisinde ölçülen haber başına süre (Celery `task_prerun/postrun` → Redis `stratos:busy:<saat>`, 3 gün; migration yok), gereken kapasite payı (gelen ÷ %100 meşgul işçinin hızı), gereken işçi/GPU sayısı, kuyruğun erime süresi, model çağrı süresi payı (GPU yerine geçen tahmin), Ollama `/api/ps` yüklü modeller, VRAM ve CPU'ya taşan pay. İpuçları: kapasite yetmiyor, kuyruk büyürken işçi boşta, dağıtıcı sınırı, model dışı süre baskın, model CPU'da. Kuyruk sayfasında "Kapasite" paneli; perf bütçesi 800 ms.
- Düzeltildi: il/ilçe adayında gölge denetimi 500 veriyordu (gazeteci `ref` bir shapeID dizesi) → `gazetteer_area_id`.
### Added (ölçüm) / Fixed (görsel kalitesi) — 2026-12-18
- `backend/evals/`: `osv5m_testset` (OSV-5M test meta verisi + `04.zip`, CC BY-SA 4.0, SafeHttpClient, sha256) ve `media_geo` (görsel model + gazeteci + OSV-5M çevrimdışı ölçümü; veritabanına yazmaz, sonuçlarda koordinat yok, veri setinin `creator_*` sütunları okunmaz).
- OSV-5M doğrulaması: ham görselle ülke isabeti %70,5 (yayımlanan %68) → dönüştürme ve yeniden yazılan model doğru. Depolanan WebP q78 isabeti %51'e düşürüyordu (WebP q90 %65, q95 %68,5). `MEDIA_IMAGE_QUALITY` ayarı, varsayılan 95 (görsel başına ~28 KB → ~69 KB). Mevcut 1.998 görsel q78 kalır (orijinaller saklanmıyor).
### Added (Aşama 3b — OSV-5M ülke ipucu) — 2026-12-18
- `infra/osv5m/` (net.py: CLIP ViT-L/14 + hücre sınıflandırıcısı, hydra/uzak kod yok; convert.py: pickle → safetensors `weights_only=True`; server.py: `POST /predict` → hücre skorları), compose servisi `osv5m` (profil `geoml`, `internal` ağ, salt okunur, root değil), `OSV5M_URL`/`OSV5M_DIR` ayarları, netguard izinli host.
- `app/services/osv5m.py`: `python -m app.cli osv5m fetch|cells` (SafeHttpClient + sha256 `SOURCES.json`; hücre → ülke tek sorguda), ülke toplama (ilk 3, skor ≥ 0,03). Alembic 0016 `media_geo_analyses.country_hints`; yalnız eleme geçen analizlerde çağrılır. Arayüzde "Ülke ipucu (OSV-5M)" satırı. OPERATIONS.md §10.
### Added (Aşama 3b — gölge denetimi) / Fixed (görsel yazı okuma) — 2026-12-18
- İstem `media-geo-v3` + `domain/media_geo.py::drop_headline_echo`: modelin haber başlığını görünen yazı gibi kopyalaması süzülür (başlık tahmini "görünen yazı" kanıtına yükselemez).
- `app/domain/sun.py` (NOAA güneş konumu, gölge → güneş yüksekliği, zaman penceresi) + `POST /media-geo/{id}/shadow-check` (events:review): adaylar ve iller için uyum kararı, koordinatsız, saklanmaz. Olay sayfasındaki görsel panelinde "Gölge denetimi" formu. Testler: unit 5, integration 2, E2E yığını 1.
### Added (Aşama 3a — görsellerden konum önerisi)
- İstem `media-geo-v2`: v1'de görünen yazı hiç gelmiyordu — Ollama yapılandırılmış çıktısı varsayılanlı (zorunlu olmayan) alanları atlıyordu. Tüm alanlar zorunlu, `visible_text` ilk sırada; adaylar şehir/ilçe/il (cadde/bina kanıta). Sentetik tabela testinde: "İSTİKLAL CADDESİ", "Beyoğlu Belediyesi" okundu → Beyoğlu; "ROMA TERMINI" → Roma.
- Görsel şeması da `_require_all` ile (iç içe alanlar dahil) zorunlu. "Görünen yazı" dayanağı için önerilen ad kanıt metninde geçmeli (yazım farkına tolerans: Rome/ROMA): canlı denemede Yunanca bir başlıktan London/Paris/Amsterdam "görünen yazı" sayılıyordu.
- Analist görsel ekleme (Alembic 0015 `analyst_images`, `media_geo_analyses.analyst_image_id` + CHECK tek görsel): `POST /events/{id}/media-geo-uploads` (events:review, 20 MB), `GET .../media-geo-uploads/{image_id}`, `POST /media-geo/{id}/exif-gps`. Görsel EXIF'siz WebP saklanır; orijinal ve GPS saklanmaz. Tarayıcı orijinali bellekte tutar, eleme geçince bir kez yeniden gönderir → ilçe adayı (hash eşleşmesi zorunlu; eleme öncesi/reddedilende 409).
- EXIF analizi (Alembic 0014 `document_images.exif`): indirmede çekim zamanı, kamera, yazılım, GPS var/yok saklanır (koordinat, seri no, kişi adı saklanmaz). Olay sayfasında tarih kontrolü (olaydan eski fotoğraf → yeniden kullanım uyarısı) ve düzenleme yazılımı uyarısı. GPS yalnız analist analizinde, içerik elemesi geçtikten sonra orijinal dosya yeniden okunarak ilçe adayına çevrilir; nokta saklanmaz.
- `media_geo_analyses` (Alembic 0013), `app/ai/media_geo.py` (şema + istem `media-geo-v1`, koordinat alanı yok), `app/domain/media_geo.py` (eleme + kanıt doğrulama), `app/services/media_geo.py`, API `GET /events/{id}/media-geo`, `POST /events/{id}/media-geo/{raw_document_id}` (events:review, 202), `POST /media-geo/{id}/approve|reject`; Celery `stratos.ai.media_geo_analyze` (priority kuyruğu: haber birikimini beklemez).
- `ChatMessage.images`: yalnız Ollama gönderir; dış sağlayıcılar görselli isteği reddeder. Ayar `VISION_MODEL` (varsayılan `qwen2.5vl:7b`).
- Analist onaylı konumlar otomatik yeniden konumlandırmada atlanır.
- Canlı denemeden düzeltmeler: ülke kısa adları (`COMMON_COUNTRY_ALIASES`: Turkey, USA, UK…) — önce "Turkey" ABD'de bir kasabaya eşleşiyordu; genel sahne sözcükleri (airport, port, station…) yer adı sayılmaz; tekrar eden adaylar elenir.
### Added (Aşama 2b — altlık harita)
- Protomaps PMTiles dünya altlığı (OpenStreetMap, z0–8) + yerel Noto fontlar ve sprite; nginx `/basemap/` (salt okunur bağlama, Range), `pmtiles` 4.5.0 ve `@protomaps/basemaps` 5.7.2. Altlık yoksa eski sınır stiline düşer. OPERATIONS.md §9.
### Added (konumlandırma, Aşama 2a — Güvenlik)
- `/safety` sayfası ve API: `GET /safety/danger?level=1|2&days=` (il/ilçe bazında çatışma/insani kriz/tatbikat sayıları), `GET /safety/search?q=`, `GET /safety/areas/{id}?days=` (seyahat kontrolü), `/safety/watch-zones` CRUD (yalnız kendi bölgeleri).
- `watch_zones`, `watch_zone_hits` (Alembic 0012) + beat `safety-check-watch-zones` (5 dk) → `watch_zone_match` bildirimi (koordinatsız). Kişisel veri: veri paketlerine girmez. Merkez yalnız gazetecideki bir yer (ev adresi saklanmaz).
- Gazeteci ad tablolarına önek indeksleri (`varchar_pattern_ops`).
### Added (konumlandırma, Aşama 1)
- Gazeteci: `geo_admin_areas` (geoBoundaries CGAZ ADM1/ADM2), `geo_places` + `geo_place_names` (GeoNames cities500) — Alembic `0009_geocoding`. CLI `python -m app.cli geodata fetch-boundaries|import [--replace] [--boundaries-only]|geocode [--all]`; compose bağlaması `./geodata:/geodata`.
- `event_locations`: `role` (event_site/mentioned/reported_origin/force_position), `geocode_status`, `geocode_note`, `admin1_id`, `admin2_id`; `location_precision` + `admin2`, `point`.
- `app/domain/geocode.py` (kural tabanlı karar), `app/services/geocoding.py` (aday, uygulama, sunum), boru hattında konumlandırma, beat `geo-geocode-pending`.
- Çıkarım `extract-v4`: konum rolü. `force_position` hiç kaydedilmez; `reported_origin` koordinatsız, en fazla il.
- API: olay kanıtında zengin konumlar + künye (yakın tarihli çatışma olaylarında koordinat gizli, en fazla ilçe); `GET /map/locations`, `GET /map/areas?level=1|2`.
- Arayüz: haritada il/ilçe yoğunluğu ve kümeli olay yeri noktaları ("Olay yerleri" anahtarı), olay sayfasında konum paneli.
- `geo_admin_area_names` (Alembic 0011) + `python -m app.cli geodata aliases`: CGAZ il/ilçelerine GeoNames adları (iki yönlü çoğunluk, aynı ülke).
- GeoNames yüklendi; Alembic `0010_geo_admin_parent_index` (`--replace` silmesi 10 dk+ sürüyordu → ~2 dk).
- Çözümleyici: askerî tesis adları en fazla ilçe ve koordinatsız; aynı adlı küçük kasabalar varken tekil il/ilçe; ad içindeki yön kelimesi korunur; IL/PS uyumu; "occupied" öneki.
### Changed
- CLAUDE.md "Kesin sınırlar": olay yerleri (askerî olaylar dahil) konumlanır; kuvvet konumu, çıkış/atış noktası koordinatı, askerî tesis koordinatı, kişi takibi yasak kalır.
### Added (Phase 11 devamı)
- Videolu haberler: `document_videos` tablosu (Alembic `0007_document_videos`); RSS'te video tespiti (`connectors/rss.py::video_info`: `media:content`, video `enclosure`, `media:player`, YouTube/Vimeo/`<video>` gömme, video bölümü adresi tahmini) ve makale sayfasında `og:video` (`media.page_video`). Video indirilmez/gömülmez; yalnız kaynağında izleme bağlantısı.
- `has_video` filtresi (`EventFilters`; liste, harita, zaman çizelgesi, KPI, kayıtlı filtre, rapor parametresi); `EventListItem.has_video`; kanıt belgelerinde `video` alanı.
- DVIDS connector (`connectors/dvids.py`, kaynak `dvids_video`, `DVIDS_API_KEY`) ve `stratos.ingest.recheck_dvids` (DVIDS'in kaldırdığı varlıkların küçük resmi silinir, video `removed`).
- Arayüz: listede **Video** etiketi, "Yalnız videolu haberler" filtresi, olay sayfasında izleme bağlantısı/süre/künye; çatışma ve insani kriz görselleri varsayılan bulanık, tıklayınca açılır (Hesabım → Görsel tercihleri).
- Kullanıcı listesinden 70 yeni etkin RSS kaynağı (Yunanistan, Bulgaristan, GKRY, Türkiye, uluslararası) + 35 nedenli pasif kayıt; ayrıntı SOURCE_INTEGRATION.md.
- Kaynak bazında anahtar kelime ön filtresi (`config.prefilter: strategic`, `app/domain/prefilter.py`): genel gündem haberleri LLM'e gitmeden elenir.
- Haber görselleri: besleme görsel adresi (`connectors/rss.py::image_url`), `document_images` tablosu (Alembic `0006_document_images`), worker görevi `stratos.ingest.fetch_images` (`app/services/media.py`: SafeHttpClient + Pillow ile WebP'ye yeniden kodlama), `GET /events/{id}/images/{raw_document_id}`; olay listesinde küçük resim, olay sayfasında künyeli ana görsel ve kaynak başına küçük resim. Ayar `MEDIA_IMAGES_ENABLED`. Bağımlılık: `Pillow`.
- Makale sayfasından görsel (`og:image`) — kaynak bazında `config.page_image` (açık: AA TR/EN; RAND 403 verdiği için kapalı). `seeds.run` mevcut kaynaklara yalnız eksik `config` anahtarlarını ekler.
- Harita: deniz/kara ayrımı belirgin, 30°'lik enlem-boylam ızgarası; WebGL yoksa veya sınırlar yüklenemezse açıklayıcı uyarı (önceden boş kalıyordu).
- Manuel belge yükleme: `POST /documents/upload` (izin `documents:upload`, analist + yönetici), `app/ingest/extract.py` (PDF/DOCX/TXT/HTML metin çıkarma), `app/services/uploads.py`; arayüz **Belgeler** sayfası. Bağımlılıklar: `python-multipart`, `pypdf`.
- Kullanıcı yönetimi: `GET/POST /users`, `PATCH /users/{id}`, `POST /users/{id}/password`, `GET /roles`, `POST /auth/password`; `app/domain/passwords.py` parola politikası; arayüz **Kullanıcılar** ve **Hesabım** sayfaları.
- Yazan akışlar için ayrı E2E yığını: `scripts/e2e_stack.py` (compose projesi `stratos-e2e`), `backend/tests/e2e_seed.py` (yalnız `*_e2e` veritabanı), `frontend/e2e/write.spec.ts`. `docker-compose.yml`: `env_file` artık `STRATOS_ENV_FILE` ile değiştirilebilir (varsayılan `.env`).
- **Kuyruk** sayfası (yalnız yönetici, `ai:admin`): `GET /queue/summary` (durum sayıları, videolu bekleyen, son 1 sa/24 sa işlenen, tahmini bitiş), `GET /queue/documents` (durum/kaynak/videolu/başlık süzgeci, işçi sırasıyla yaklaşık konum, olay bağlantısı, işçiye gönderildi/öne alındı işareti), `POST /queue/documents/{id}/prioritize` (yalnız bekleyen/hatalı; Celery `priority` kuyruğu, bir saatte bir kez, denetim kaydı `queue.prioritize`).
- Vitest: koddaki her sabit `t("…")` anahtarının sözlükte bulunduğu denetimi.
### Changed
- AI worker `-Q assistant,priority,ai`.
- Arayüzden "Demo veriyi göster" seçeneği kaldırıldı (panel filtresi ve Raporlar). Canlıda demo veri yok; API'nin `include_demo` parametresi ve varsayılan hariç tutma aynen duruyor.
### Fixed
- Kuyruk anahtarları ilk denemede Doğrulama Merkezi'nin `queue.*` çevirilerinin üzerine yazdı; Doğrulama Merkezi metinleri koddan, kılavuzdan ve E2E etiketlerinden yeniden kuruldu (yeni sayfa `aiQueue.*`). İlk metinlerle birebir aynı olmayabilir.
### Added (video)
- Videoyu kendi sayfamızda izleme: olay sayfasında **Oynat** düğmesi (`VideoPlayer.tsx`); basılmadan hiçbir şey yüklenmez. YouTube (`youtube-nocookie.com`) / Vimeo (`dnt=1`) oynatıcısı yalnız doğrulanmış kimlikten kurulur, sandbox'lı iframe'de; yanında "tarayıcınız sağlayıcıya bağlanır" notu. Çevrimdışıda gömme kimliği gönderilmez. CSP: `frame-src` yalnız bu iki host, `media-src 'self'`.
- Kamu malı DVIDS videolarının yerel kopyası (`app/services/videos.py`, Alembic `0008_local_videos`, beat `ingest-local-videos` 10 dk): yalnız olaya bağlı haberler, ≤720p MP4, dosya başına `MEDIA_VIDEO_MAX_FILE_MB` (80), toplam `MEDIA_VIDEO_MAX_TOTAL_GB` (20, en eskiler silinir), MP4 imza denetimi, `SafeHttpClient.download`; DVIDS kaldırınca yerel kopya da silinir. Oynatma: `GET /events/{id}/videos/{raw_id}/play` → 2 saatlik, tek dosyaya bağlı `media` belirteci → `GET /api/v1/media/videos/{raw_id}`. Volume `mediadata`.
### Security
- `SafeHttpClient`: URL'deki kimlik bilgisi parametreleri (`api_key`, `token`, `key`, …) hata iletilerinde, getirme log'larında ve httpx istek log'unda `***` ile maskelenir (`http.py::redact_url`).
- DVIDS'ten birlik adı, şehir/eyalet ve bireysel künye saklanmaz (kişi/birlik takibi yasağı).
- Yükleme: tür içerikten belirlenir, uzantıya güvenilmez; zip/PDF bombası sınırları; makrolu DOCX, şifreli PDF reddedilir; özgün dosya saklanmaz. nginx yalnız yükleme ucunda 11 MB gövdeye izin verir.
- Kullanıcı yönetiminde kendini devre dışı bırakma / kendi yönetici rolünü kaldırma / son etkin yöneticiyi kaybetme engellenir; rol değişikliği, devre dışı bırakma ve parola değişikliği tüm oturumları sonlandırır; parolalar denetim kaydına yazılmaz.
### Added (Phase 11)
- Playwright E2E (`frontend/e2e`, `npm run e2e`), sistem Chrome ile; konsol hatası / dış istek / 5xx yakalayan ortak fixture.
- `backend/perf/bench.py` (bütçeli gecikme testi) ve `backend/perf/seed_events.sql` (sentetik demo yük verisi).
- `scripts/ci.ps1` yerel CI; `.github/workflows/ci.yml` (henüz çalıştırılmadı).
- `pip-audit` geliştirme bağımlılığı; `@playwright/test` frontend geliştirme bağımlılığı.
- Kullanıcı kılavuzu `docs/KULLANIM_KILAVUZU.md`.

### Added (Phase 10)
- Çevrimdışı ağ koruması (`app/core/netguard.py`): `STRATOS_MODE=offline` iken API ve Celery süreçlerinde audit hook; genel IP'ye bağlantı ve yapılandırılmamış ad için DNS sorgusu reddedilir (ikinci katman; SafeHttpClient/LLM sağlayıcı engelleri sürüyor). Kabul testi: `tests/unit/test_hardening.py::test_offline_acceptance_no_external_connection`.
- Veri paketleri: `python -m app.cli datapack export|import [--dry-run]` (`app/services/datapack.py`): COPY CSV + manifest (SHA-256, Alembic revizyonu), isteğe bağlı HMAC imza (`DATAPACK_SIGNING_KEY`); kişisel/kurulum tabloları dışarıda; içe aktarmada yerel kayıt kazanır, `data_origin='imported'`.
- Prometheus `/metrics` (HTTP sayaç/gecikme + DB/Redis'ten boru hattı göstergeleri) ve `--profile monitoring` ile Prometheus v3.5.0 + Grafana 12.1.0 (hazır pano, uyarı kuralları; ikisi de yalnız localhost).
- `python -m app.cli security-check` (üretim yapılandırma denetimi).
- Arayüz: çevrimdışı mod rozeti, 429 giriş mesajı (TR/EN).
### Security
- Katalog okumaları (`/categories`, `/countries`) artık giriş ister (`AUTH_REQUIRED_FOR_READ=true`, varsayılan).
- Başarısız giriş sınırlama (e-posta başına 10 / IP başına 50, 15 dk; Redis; 429 + `Retry-After`; denetim kaydı + metrik).
- İstek gövdesi sınırı (2 MB, chunked gövdesiz uzunluk → 411), API yanıtlarında `CSP default-src 'none'`, `Cache-Control: no-store`, `CORP same-origin`.
- Üretimde: zayıf `JWT_SECRET` (<32), `CORS *`, kısa bootstrap parolası, örnek DB parolası, okuma auth'u kapalı → API başlamaz. `/docs` üretimde ve çevrimdışıda kapalı (Swagger CDN kullanır).
- nginx `X-Forwarded-For`'u gerçek istemci adresiyle ezer; uvicorn yalnız özel ağdan gelen proxy başlıklarına güvenir.
- Grafana: anonim giriş, kayıt, telemetri, güncelleme/haber denetimi, eklenti indirme kapalı; parola yoksa başlamaz.
### Changed
- `/graph` genel görünümü: sayım PostgreSQL'de (100k olayda 680 → 248 ms).

### Added (Phase 9)
- Raporlar: `POST/GET /reports`, `GET /reports/{id}/download?format=pdf|docx|xlsx|csv|json|geojson|html`; `/report-schedules` CRUD; `/saved-filters` CRUD (abonelik); `/notifications` (+ `read`, `read-all`, `channels`).
- `report_schedules` tablosu, `saved_filters.last_notified_at` (Alembic 0005); beat: `reports-run-schedules`, `reports-check-subscriptions` (5 dk).
- Bağımlılıklar: openpyxl, python-docx, reportlab; API imajına fonts-dejavu-core.
- Arayüz: Raporlar sayfası, bildirim zili, kayıtlı filtreler.

### Added (Phase 8)
- `document_chunks`, `assistant_queries` (Alembic 0004); hibrit arama `GET /search`; asistan `POST/GET /assistant/queries` (Celery `assistant` kuyruğu); `GET /graph`, `GET /organizations`.
- `assistant:use` izni (seed mevcut varsayılan rollere ekler).
- Arayüz: Asistan ve Bilgi Grafiği sayfaları.
### Changed
- AI worker `-Q assistant,ai` (sorular toplu işlerin önüne geçer); beat `ai-index-chunks` 5 dk.

### Added (Phase 7)
- Analiz API'si (`/countries/{iso2}/profile`, `/relations/{a}/{b}`, `/stats/countries`, `/stats/overview`) — her yanıtta `provenance`.
- Dünya Bankası WDI gösterge servisi + günlük Celery görevi + `POST /countries/indicators/refresh`; `countries.iso3` tohumu.
- Arayüz: Analiz, Ülke profili, İkili ilişki sayfaları.

### Added (Phase 6)
- `frontend/`: React arayüzü (panel, harita, zaman çizelgesi, olay ayrıntısı, Doğrulama Merkezi, kaynaklar), TR/EN, Nginx konteyneri (127.0.0.1:8090, CSP).
- Natural Earth ülke sınırları tohumu; `/map/*`, `/stats/*`, `/events/{id}/evidence`; puan kriterlerinde `code`/`params` (yerelleştirme).
### Security
- `/events*` okuma uçları artık kimlik doğrulama + `events:read` ister.
### Changed
- bbox filtresi olay geometrisi yerine ülke sınırlarıyla çalışır; olay listesinde `source_assessment_score`, `has_contradictions`.

### Added (Phase 5)
- Olay eşleştirme (pgvector + çok-özellikli karar), birleştirme/ayırma, inceleme adayları, bağımsızlık grupları, çelişki tespiti, açıklanabilir değerlendirme puanı.
- `/api/v1/verification/*`, `/events/{id}/verification|merge|split|recompute`, `PATCH /contradictions/{id}`. `stratos.ai.match_backfill`.
- Migration 0003 (`event_relationships.details`). VERIFICATION.md.
### Changed
- `dedup.cosine_threshold` 0.86 → 0.85 (canlı kalibrasyon); yeni ayarlar `dedup.anchor_cosine_threshold`, `dedup.candidate_threshold`.
### Fixed
- Genel kurum/yer adlarının "çapa" sayılmasıyla oluşan yanlış birleştirme; insan ayırma kararının otomatik eşleştirmede ezilebilmesi.

### Added (Phase 4)
- YZ pipeline: temizleme, dil tespiti, enjeksiyona dayanıklı prompt, JSON schema kısıtlı çıkarım, Pydantic doğrulama/tekrar/yedek model, kanıt span'leri, özet kontrolü, olay + iddia + embedding kaydı.
- Provider'lar: Ollama, OpenAI, OpenAI-uyumlu, Anthropic. worker-ai servisi, dispatch_pending görevi, /api/v1/ai/*.
- Migration 0002 (`insufficient_text`). AI_PIPELINE.md.
### Changed
- Varsayılan model qwen3:8b (yedek qwen2.5:7b), temperature 0.

### Added (Phase 3)
- SafeHttpClient (SSRF, offline, robots.txt, Redis rate limit, retry), connector registry: rss, gdelt_events, gdelt_doc.
- Ingest servisi (URL normalizasyonu, content hash), Celery dispatch_due/fetch_source, documents API, fetch tetikleme.
- 21 kaynak tohumu, SOURCE_INTEGRATION.md, bge-m3 embedding modeli.

### Added
- Phase 1 dokümanları: ARCHITECTURE, ROADMAP, TASKS, CLAUDE.md, PROJECT_STATUS.
- Docker Compose (db, redis, api, worker, beat, opsiyonel ollama), PostGIS+pgvector DB imajı.
- Backend iskeleti: FastAPI, SQLAlchemy 2 modelleri (31 tablo), Alembic ilk migration, tohum yükleyici.
- API v1: health, auth, categories, countries, sources, events, settings.
- Unit ve entegrasyon testleri.

### Fixed
- Login: `EmailStr` özel alan adlarını (.local/.test) reddediyordu → varsayılan admin giriş yapamıyordu.

### Changed
- api/worker/beat tek `stratos-backend:dev` imajını paylaşıyor.
