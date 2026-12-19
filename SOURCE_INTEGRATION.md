# Kaynak Entegrasyonu

## Akış
```mermaid
sequenceDiagram
  participant Beat
  participant Worker
  participant DB
  participant Web as Açık kaynak
  Beat->>Worker: stratos.ingest.dispatch_due (her 60 sn)
  Worker->>DB: aktif + periyodu dolmuş kaynaklar
  Worker->>Worker: fetch_source (Redis kuyruk işareti + kaynak kilidi)
  Worker->>Web: SafeHttpClient (SSRF, robots.txt, rate limit, retry)
  Web-->>Worker: feed / CSV
  Worker->>DB: raw_documents (ON CONFLICT url_normalized DO NOTHING) + source_fetch_logs
```

## SafeHttpClient kuralları (`app/ingest/http.py`)
| Kural | Davranış |
|---|---|
| Offline mod | Her istek `OfflineModeError` |
| SSRF | Sadece http/https; URL'de kullanıcı/şifre yok; her yönlendirme adımında DNS çözümü → private/loopback/link-local/multicast/reserved IP reddi; `localhost`, `*.local`, `*.internal` reddi |
| robots.txt | Origin başına 6 saat cache; 4xx = izinli (RFC 9309), 5xx = geçici hata |
| Rate limit | Host başına minimum aralık = 60 / `rate_limit_per_minute`; worker'lar arası Redis ile paylaşılır |
| Retry | 429/5xx/ağ hatası → üstel backoff (2, 4, 8 sn), `Retry-After` dikkate alınır, en fazla 3 tekrar |
| Boyut | 10 MB üstü yanıt kesilir |
| Kimlik | `HTTP_USER_AGENT` (kendini tanıtan bot). Tarayıcı taklidi / TLS parmak izi gizleme **yapılmaz** |

Bilinen sınır: DNS rebinding yarışı (adres kontrolünden sonra httpx yeniden çözer). Kaynaklar admin tarafından eklendiği için risk sınırlı.

## Connector'lar
| Anahtar | Ne alır | Not |
|---|---|---|
| `rss` | RSS/Atom: başlık, feed özeti, link, tarih, dil | feedparser sadece byte parse eder, ağ erişimi yok |
| `gdelt_events` | GDELT 2.0 15 dk export: URL başına olay metaverisi (CAMEO kodları, aktör ülkeleri, makale sayısı, eylem ülkesi) | Manifest MD5 + boyut bütünlük kontrolü. Nokta koordinatları **saklanmaz** |
| `gdelt_doc` | GDELT DOC 2.0 API makale listesi | 2026-12-17'de sürekli HTTP 429 → kaynak pasif |
| `dvids` | DVIDS search API (ABD Savunma Bakanlığı kamu medyası), yalnız `type=video`: başlık, kısa açıklama (300 krk), anahtar kelimeler, yayın tarihi, çekim ülkesi, küçük resim, varlık sayfası | Anahtar `DVIDS_API_KEY` (ücretsiz). Video dosyası/HLS/altyazı indirilmez. Birlik adı, şehir/eyalet ve kişi künyesi **saklanmaz** |

Yeni connector: `app/ingest/connectors/<ad>.py` içinde `key` ve `fetch(source: SourceSpec, http: SafeHttpClient) -> ConnectorResult`; `connectors/__init__.py` REGISTRY'ye ekle; birim testi yaz.

## Tekrar engeli (ham belge seviyesi)
- `normalize_url`: küçük harf host, `www.` atma, varsayılan port, fragment, izleme parametreleri (`utm_*`, `fbclid`, …), sıralı query, sondaki `/`; http=https.
- `url_normalized` UNIQUE → aynı URL ikinci kez yazılmaz (`items_duplicate`).
- `content_hash` (normalize başlık+gövde sha256): farklı URL'de aynı metin **saklanır**, `raw_metadata.content_duplicate_of` ile işaretlenir (Phase 5 bağımsızlık analizi için ajans kopyası kanıtı).

## Kaynak durumu (2026-12-17 doğrulaması)
| Kaynak | Durum | Neden |
|---|---|---|
| gdelt_events, defense_news, breaking_defense, bbc_world, aa_en, aa_tr, us_dod_news, rand_news | active | Gerçek veriyle otomatik çekim başarılı |
| un_news_peace_security | inactive | Host'tan 200, container'dan 404 (CDN TLS filtrelemesi şüphesi); aşılmadı |
| gdelt_doc_defense | inactive | API HTTP 429 |
| reliefweb | missing_credentials | RSS 406; API v2 onaylı `RELIEFWEB_APPNAME` ister; connector yok |
| acled, reuters, janes | missing_credentials | Anahtar/abonelik gerekli; connector yok |
| nato_news, eeas_press, tr_msb, tr_ssb, iiss | inactive | Çalışan public feed yok; web connector'ı yazılmadı (izinli scraping ayrı iş) |
| csis | inactive | Bot'lara 403 |
| sipri_arms_transfers | inactive | Manuel veri seti içe aktarma (connector yok) |

Lisans: her kaynağın `license` / `terms_url` alanı var; ticari haber kaynaklarından yalnızca başlık + feed özeti + link saklanır. Üretim/yeniden dağıtım öncesi operatör koşulları incelemeli.

## Ulusal göstergeler (Phase 7)
- Kaynak: Dünya Bankası WDI API `https://api.worldbank.org/v2` — anahtarsız, kamuya açık, CC BY 4.0 (kullanım şartları: worldbank.org/en/about/legal/terms-of-use-for-datasets).
- Göstergeler: SP.POP.TOTL, NY.GDP.MKTP.CD, MS.MIL.XPND.CD, MS.MIL.XPND.GD.ZS, MS.MIL.TOTL.P1, MS.MIL.XPRT.KD, MS.MIL.MPRT.KD (`app/services/indicators.py`). Askerî veriler SIPRI / IISS kaynaklıdır; yalnız ulusal toplamlar, birlik/tesis/kişi verisi yok.
- `mrnev=1` → ülke başına en son dolu yıl. Bölgesel toplamlar (ISO3 eşleşmeyen) atlanır.
- 20 istek/dk, robots.txt'ye uyulur (5xx → yasak sayılır; 2026-12-17'de geçici 502 gözlendi). Gösterge başına hata izolasyonu. Günlük beat, offline modda atlanır.
- Saklama: `countries.profile.indicators.<key>` = değer, yıl, birim, gösterge kodu, özgün kaynak kuruluşu, veri kümesi, lisans, URL, `retrieved_at`.

## API
- `POST /api/v1/sources/{id}/fetch?force=false` (sources:write) → Celery görevi
- `GET /api/v1/sources/{id}/logs`
- `GET /api/v1/documents` (source_id, status, date_from/to, q, include_demo), `GET /api/v1/documents/{id}` — `raw_content` güvenilmeyen veridir, istemci düz metin göstermeli.

## Haber görselleri (2026-12-17)

- Görsel adresi yalnız beslemenin kendisinden alınır (sırasıyla `media:content` (yalnız görsel), `media:thumbnail`, görsel `enclosure`, öğe HTML'indeki ilk `<img>`); makale sayfası çekilmez.
- İndirme worker'da (`stratos.ingest.fetch_images`, 5 dk): yalnız `SafeHttpClient`, görsel sunucusunun robots.txt'si ve kaynağın hız sınırı; en fazla 5 MB; 3 deneme. Çevrimdışı modda ve `MEDIA_IMAGES_ENABLED=false` iken hiç istek yapılmaz.
- Pillow ile çözülür (izinli: JPEG/PNG/WebP/GIF; 40 MP üstü reddedilir; 64 px altı izleme pikseli sayılır), en fazla 960 px WebP'ye yeniden kodlanır (EXIF/GPS dahil meta veri atılır). Özgün dosya saklanmaz. Tablo `document_images`; veri paketlerine girmez.
- Tarayıcıya yalnız `GET /api/v1/events/{id}/images/{raw_document_id}` (giriş + `events:read`) üzerinden, kendi origin'imizden verilir; arayüzde yayımcı adı ve bağlantısıyla, "hakları yayımcıya aittir" notuyla.
- İlk canlı çalıştırma (2026-12-17): 63 aday → 43 indirildi; 10 robots.txt yasağı (Defense News görsel sunucusu `one.sightlinemg.com`), 10 ret (çoğu `media.defense.gov` HTTP 403 — aşılmaz). AA, RAND ve GDELT görsel vermiyor. BBC yalnız 240 px küçük resim veriyor.
- Geriye dönük: yalnız beslemede hâlâ bulunan eski haberlerin görseli eklenir (ham kayıt değişmez).
- **Makale sayfasından görsel (`config.page_image: true`)**: beslemesi görsel vermeyen kaynaklarda, yalnız bir olaya bağlanmış haberler için makale sayfası bir kez okunur ve yayımcının paylaşım görseli (`og:image`, yoksa `twitter:image`) kuyruğa alınır. Sayfa HTML'i yalnız `<meta>` etiketleri için ayrıştırılır, saklanmaz. Makale sitesinin robots.txt'si ve kaynağın hız sınırı geçerli; 403/robots yasağı kaydedilir ve o sayfa bir daha istenmez. Açık: `aa_tr`, `aa_en` (robots izinli, 864 px görsel). **RAND kapalı**: makale sayfaları otomatik istemcilere HTTP 403 veriyor (bot engeli, aşılmaz). Yönetici `config.page_image=false` ile kaynak bazında kapatabilir; tohum bu değeri ezmez.
- Durum 2026-12-17 (AA sonrası): 152 olayda görsel. aa_en 63/66, aa_tr 62/63, bbc_world 29, breaking_defense 15 indirildi; defense_news 12 robots yasağı; us_dod_news 10 HTTP 403.
- **Lisans notu:** AA abonelikli bir ajanstır; fotoğrafları ticari üründür. Görseller künyeli ve bağlantılı gösterilir, ama bu kullanımın AA kullanım koşullarına uygunluğu hukuken doğrulanmadı. Kamuya açık bir kurulumdan önce gözden geçirin (gerekirse `page_image=false` veya `MEDIA_IMAGES_ENABLED=false`).

## Videolu haberler (2026-12-17)

Amaç: video içeren haberleri (özellikle çatışma, atış, tatbikat görüntüleri) işaretlemek ve kaynağında izlenebilmesini sağlamak. 

Tespit (`connectors/rss.py::video_info`, ek istek yok), sırasıyla:
1. `media:content` (medium/type video) · 2. video `enclosure` · 3. `media:player` · 4. öğe HTML'inde YouTube/Vimeo iframe'i veya `<video>`; feedparser'ın temizleyicisi iframe'leri sildiği için yalnız bu amaçla temizlenmemiş ikinci bir ayrıştırma yapılır (ham beslemede youtube/vimeo/`<video` geçiyorsa; sonuç saklanmaz, gösterilmez) · 5. makale adresi bir video bölümünde (`/video/`, `/videolar/`, `/video-galeri/` …) — **tahmin**, arayüzde öyle etiketlenir.
6. `config.page_image` açık kaynaklarda makale sayfası zaten okunurken `og:video` / `twitter:player` meta etiketi.

İzleme bağlantısı: YouTube/Vimeo ise o sayfa, değilse makale sayfası. Medya dosyasının adresi arayüze verilmez.

İlk canlı tarama (77 RSS kaynağı, tek tur): 20 videolu haber — 11 YouTube/Vimeo gömme, 4 `media:content`, 2 `<video>`, 1 enclosure, 1 `media:player`, 1 adres tahmini; çoğu Yunan savunma siteleri ve Defense News. Türk kaynaklarının beslemeleri videoyu belirtmiyor (yalnız adres tahmini yakalayabilir).

**YouTube:** kanal RSS'i (`/feeds/videos.xml`) ve video/altyazı indirme robots.txt ile yasak → kullanılmaz. Resmî kanallar için YouTube Data API v3 (anahtarlı) ileride ayrı connector olarak eklenebilir.

### DVIDS (`dvids_video`)
- Kaynak tohumda `missing_credentials`. Etkinleştirme: https://api.dvidshub.net adresinden ücretsiz anahtar al → `.env` içine `DVIDS_API_KEY=` → `docker compose up -d` → Kaynaklar sayfasında `dvids_video`'yu etkinleştir.
- Saatlik çekim; her turda son 3 günün en yeni 50 videosu (`config.lookback_days`, `max_items`); `categories_exclude: [Greetings, Commercials, PSA]`. İsteğe bağlı `config.categories: ["Combat Operations", "B-Roll", …]` veya `config.q` ile daraltılır. robots.txt yalnız `/api/` yolunu yasaklar; `/search` ve `/asset` izinli.
- Anahtar sorgu parametresinde gider (API böyle istiyor). `SafeHttpClient` hata iletilerinde, `fetch_logs`'ta ve httpx'in kendi istek log'unda `api_key`/`token`/`key`… değerlerini `***` ile maskeler (`http.py::redact_url`, birim testli).
- Künye: "DVIDS · <kuvvet>" (ör. "DVIDS · Army"). DVIDS çekeni anmayı rica ediyor, ama kişi takibi yasağı gereği bireysel künye ve birlik/şehir bilgisi tutulmaz. Açıklama metninde birlik adı geçebilir; YZ çıkarımı bunu kurum olarak alabilir (konum yine ülke düzeyinde kalır).
- Lisans: ABD hükümeti eseri (kamu malı). DVIDS API koşulları, DVIDS'in yayından kaldırdığı varlıkların istemci önbelleğinden de silinmesini istiyor → `stratos.ingest.recheck_dvids` (saatlik, her video en çok haftada bir, 50'lik parti) `/asset` ile sorar; 403/404/410 gelen video `removed` olur, küçük resmi silinir, arayüzde bağlantı gösterilmez. 403 ancak aynı anahtarla bir arama başarılıysa varlık kaldırılmış sayılır (yanlış anahtar hiçbir şeyi silmez). **Sınır:** ham belge metni (başlık/açıklama) kanıt zinciri için tutulmaya devam eder.
- İçerik çoğunlukla ABD ordusunun tatbikat, atış ve eğitim görüntüleri; gerçek muharebe görüntüsü azdır. Videoların olaya dönüşüp dönüşmeyeceğine YZ ilgililik kararı verir.

## Kullanıcı listesinden eklenen kaynaklar (2026-12-17, `HABER LİNKLERİ.docx`)

Belgedeki ~160 bağlantı (Yunanistan, Bulgaristan, GKRY, çatışma/uluslararası) işlendi. Yöntem: her site için robots.txt'ye uyan keşif (sayfadaki `rel=alternate` beslemeleri, WordPress `/feed/`, bilinen genel RSS adresleri), beslemenin gerçekten ayrıştırıldığı doğrulandı. Kategori/etiket sayfası verilen sitelerde savunma kategorisinin beslemesi tercih edildi.

- **70 etkin RSS kaynağı** (`seeds/sources.yaml`, yorum satırıyla ayrılmış blok). Savunma odaklı siteler/kategori beslemeleri her haberi YZ'ye gönderir.
- **Anlamsal ilgi filtresi (2026-12-19, bütün kaynaklar)**: haber LLM'den önce bge-m3 gömmesiyle puanlanır (`app/ai/relevance.py`, ayar `ai.relevance_threshold`). Aşağıdaki kelime filtresi yalnız puanlanamayan haberlerde yedektir.
- **Genel gündem beslemeleri `config.prefilter: strategic`**: `app/domain/prefilter.py`'deki TR/EN/EL/BG strateji terimlerinden (kelime başı, aksan/harf duyarsız) hiçbirini içermeyen haber LLM'e gitmeden `irrelevant` olur, gerekçe `processed_documents.extraction.reason`'da ("keyword prefilter…"); `force` ile yeniden işlenebilir. Amaç YZ kapasitesi (tek YZ işçisi, ~14 sn/çağrı). Bedeli: terim listesinde olmayan ilgili haber kaçabilir (recall ölçülmedi).
- **Bağlılık notları** `reliability_notes.affiliation`: TASS, Sputnik Türkiye (Anlatılanın Ötesi), SANA = devlet medyası; TRT, ERT, BNR, DW = kamu yayıncısı; Al Jazeera (Katar finansmanı), Şark'ul Avsat (Suudi SRMG), PALINFO (Hamas bağlantılı olarak raporlanır), Clash Report (çoğu sosyal medya kaynaklı, doğrulanmamış), Sondakika.com (ajans metni toplayıcı). Güvenilirlik puanı atanmadı. Aynı kuruluş yayınları `parent_agency` ile tek bağımsız kaynak sayılır (trt, ert, bnr, dw, bbc, tass, sana, rossiya_segodnya). Not: mevcut `bbc_world` kaydında `parent_agency` boş; BBC Türkçe ile eşleşmesi için yönetici `bbc` yapmalı (tohum mevcut alanları değiştirmez).
- **35 pasif kayıt** (`config.inactive_reason`): otomatik istemcilere HTTP 403 (Yunan MSB/ΓΕΕΘΑ/Hava Kuvvetleri/Cumhurbaşkanlığı, gov.cy, BTA, AP, ISW, Critical Threats, bazı Yunan savunma siteleri), robots.txt yasağı (Kathimerini, eKathimerini; Reuters zaten ücretli API kaydı olarak mevcut), besleme yok (TASS dışı bazı siteler, İLKHA, Rudaw, United24, pan.bg, mod.bg…), DNS/TLS hatası (bulgarianmilitary.com, landforce.armf.bg, comd.bg, geostratigika). Hiçbiri aşılmadı.
- **Eklenmeyenler**: X ve Facebook hesapları (kimlik doğrulamalı API gerekir, kazıma yapılmaz); Telegram kanalları (bağlayıcı yok); canlı cephe/konum izleyicileri ve harita/saldırı takipçileri (liveuamap, DeepStateUA, map.clashreport.com, frontwatch, warstrikes — kesin sınır: canlı konum takibi yazılmaz); tek günlük canlı blog sayfaları.

