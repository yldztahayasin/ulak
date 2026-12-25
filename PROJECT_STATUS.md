# PROJECT_STATUS

Son güncelleme: 2026-12-25 · Aktif aşama: **Phase 11 tamamlandı — ROADMAP'teki 11 aşama bitti.** Açık işler: TASKS.md'deki işaretsiz maddeler

Projenin adı 2026-12-19'da STRATOS'tan **Haberci**'ye değişti; teknik kimlikler (`stratos` compose projesi, DB, `STRATOS_*`) aynı kaldı.

## Çalışan / doğrulanan
| Bileşen | Durum | Kanıt |
|---|---|---|
| Docker Compose yığını (db, redis, api, worker, worker-ai, beat, frontend) | ✅ | `docker compose up -d --build`, tümü Up/healthy |
| DB: PostgreSQL 16 + PostGIS 3.7.0 + pgvector 1.0.0 | ✅ | `/health/ready` |
| Alembic `0001_initial_schema` (31 tablo + 2 ilişki tablosu, GiST/GIN/HNSW/trigram) | ✅ | api başlangıcında `upgrade head`; `alembic check` temiz |
| Tohum verisi: 15 kategori + 27 alt kategori, 250 ülke (CLDR TR/EN), 4 rol, 9 izin, 8 ayar, 3 YZ modeli, admin | ✅ | seed log; ikinci çalıştırmada 0 yeni kayıt (idempotent) |
| Readiness: db, redis, worker heartbeat (beat→broker→worker), Ollama | ✅ | `GET /api/v1/health/ready` → `ok` |
| Auth (login/refresh/logout/me), RBAC | ✅ | canlı smoke test + entegrasyon testi |
| Kategoriler, ülkeler, kaynaklar, olaylar (filtreler, demo hariç, bbox, FTS), ayarlar | ✅ | entegrasyon testleri |
| Veri toplama: 8 aktif kaynak (GDELT Events, Defense News, Breaking Defense, BBC, AA EN/TR, US DoD, RAND) | ✅ | beat → worker otomatik çekim; ilk tur 215 gerçek belge |
| SafeHttpClient (SSRF, robots, rate limit, retry, offline) | ✅ | unit testler |
| URL tekrar engeli | ✅ | AA ikinci çekim: 30/30 duplicate |
| bge-m3 embedding | ✅ | readiness `embedding_model_available=true` |
| YZ pipeline (qwen3:8b → yedek qwen2.5:7b, Ollama yapılandırılmış çıktı) | ✅ | canlı: ilk 11 çağrı geçerli JSON, ort. 12 sn; gerçek olaylar oluştu |
| Kanıt span'leri, kaynak dışı bilgi süzgeci, özet kontrolü | ✅ | unit + integration testler; canlı denemede uydurma adlar/tarihler atıldı |
| Olay eşleştirme / birleştirme / ayırma, bağımsızlık, çelişki, açıklanabilir puan | ✅ | canlı backfill: 59 olay eşleşti; 2 hatalı otomatik birleştirme tespit edildi → kural sıkılaştırıldı, API ile ayrıldı |
| Doğrulama Merkezi API'si (kuyruk, adaylar, merge/split, çelişki) | ✅ | integration testli; arayüzü Phase 6+ |
| Web arayüzü http://127.0.0.1:8090 (panel, harita, olay ayrıntısı, Doğrulama Merkezi, kaynaklar; TR/EN) | ✅ | başsız Chrome ile TR/EN ekran görüntüsü, konsol hatasız |
| Harita: ülke seviyesi (Natural Earth), dış karo yok, çatışma gecikmesi | ✅ | integration testli |
| Analiz, ülke profili, ikili ilişki ekranları; her istatistikte veri kökeni | ✅ | integration testli, ekran kontrolü |
| Ulusal göstergeler (Dünya Bankası WDI, CC BY 4.0; özgün kaynak SIPRI/BM/IISS) | ✅ 125–215 ülke | canlı çekildi 2026-12-17 |
| YZ asistanı (hibrit arama + atıflı, alıntı/sayı denetimli yanıt) | ✅ | canlı soru + injection denemesi, integration testli |
| Bilgi grafiği (ülke / kuruluş / olay); adım adım açılan harita, iki taraf, dönem | ✅ | unit + integration + E2E, ekran kontrolü |
| Güvenlik sayfası: izleme bölgeleri haritada; YZ bölge özeti (`area-sum-v2`, kaynaklı cümleler, hüküm/tavsiye elenir) | ✅ 2026-12-25 | unit + integration; canlı Ankara/Kiev, 0 cümle elendi |
| Ana sayfa haritası katman paneli + tam ekran; olay listesinde haber/olay tarihi ayrı | ✅ 2026-12-25 | dashboard E2E 11/11 |
| Ön yüz yerel ağdan (`UI_BIND_ADDR`, :8092), `scripts/start.ps1` (oturum açılışında) | ⚠️ 2026-12-25 | güvenlik duvarı kuralı script'ten eklenemedi; yönetici elle eklemeli |
| Raporlar (7 biçim), zamanlanmış raporlar, kayıtlı filtre aboneliği, uygulama içi bildirim | ✅ | integration testli, canlı rapor |
| Güvenlik sertleştirme: okuma auth'u, giriş sınırı, gövde sınırı, başlıklar, üretim denetimi | ✅ | unit + integration testli; canlı: katalog auth'suz 401 |
| Offline ağ koruması (audit hook, API + worker) | ✅ | kabul testi + canlı imajda: DNS/genel IP reddedildi, db/redis/Ollama erişilebilir |
| Veri paketleri (CLI dışa/içe aktarma) | ✅ | integration testli (gidiş-dönüş, kurcalama, imza, demo hariç); canlı 3.5 MB paket |
| Prometheus `/metrics` + Grafana (profil `monitoring`) | ✅ | canlı: hedef `up`, pano hazır, http://127.0.0.1:3001 |
| Performans (100k sentetik olay) | ✅ p50 < 250 ms | `stratos_perf` DB'de ölçüm (OPERATIONS.md) |
| Manuel belge yükleme (PDF/DOCX/TXT/HTML) | ✅ | unit (15) + integration (4) + E2E; canlı: anonim 401, PDF kılığında PNG 422, 12 MB 413. OCR yok |
| Kullanıcı yönetimi (API + Kullanıcılar/Hesabım sayfaları) | ✅ | integration (6) + E2E |
| Haber görselleri (besleme görseli, yeniden kodlanmış, aynı origin) | ✅ kısmi | unit + integration + E2E; canlı 152 olayda görsel (AA dahil, sayfa `og:image`); RAND sayfaları 403, GDELT görsel yok; DoD 403, Defense News görsel sunucusu robots yasağı |
| Videolu haberler (bağlantı + meta veri; gömme/indirme yok), `has_video` filtresi, hassas görsel bulanıklaştırma | ✅ | unit 14 + integration 5 + E2E; canlı ilk tur 77 RSS → 20 videolu haber (11 YouTube/Vimeo gömme). Türk beslemeleri videoyu belirtmiyor |
| Videoyu sayfamızda izleme (tıkla-oynat YouTube/Vimeo, DVIDS yerel kopya) | ⚠️ kod + test, **canlı tarayıcıda denenmedi** | unit + integration + vitest; migration 0008 canlıda; CSP canlıda. Videolu haberler henüz YZ kuyruğunda (3.039 bekleyen belge); DVIDS anahtar bekliyor |
| Kapasite göstergesi + token/maliyet (yalnız yönetici) | ✅ | unit 6 + integration 1 + E2E; elektrik maliyeti ayar girilene kadar boş; canlı 199 ms. GPU yüzdesi donanımdan değil, model çağrı süresinden tahmin |
| Kuyrukta ülke önceliği (yönetici ayarlar) | ✅ | unit 19 + integration 3 + E2E (okuma + yazma); yalnız işleme sırası, önem/doğruluk puanı değil |
| Kuyruk sayfası (yalnız yönetici, öne alma) | ✅ | integration 6 + E2E; canlı sayfa E2E ile açıldı, worker-ai `priority` kuyruğunu dinliyor. Öne alma canlıda tarayıcıdan basılmadı |
| Kurum LLM API'si (`qwen3.8-27b`, kampüs ağı) | ⚠️ kısmi | Canlıda varsayılan; yedek yerel model. 20 haberde daha çok yer buldu ama daha yavaş; elle etiketli setle ölçülmedi. Sabit IP gerekiyor (kampüs DNS'i eksik) |
| Konumlandırma Aşama 1 (il/ilçe sınırları, kural tabanlı çözümleyici, rol sınırları, harita katmanları) | ⚠️ kısmi | geoBoundaries + GeoNames canlıda; 100 olaydaki konumlar: 57 çözüldü, 29 gazetecide yok (su alanı, kurum, yazım farkı), 28 ülke, 8 şehir altı, 2 belirsiz; il/ilçe takma adları (18.189). Eksik: eski olayların rol bilgisi, Türkçe exonimler |
| Güvenlik sayfası (olay yoğunluğu, seyahat kontrolü, izleme bölgeleri) | ✅ | Sayılar bildirilen olaylardır, olasılık değildir (sayfada yazıyor). Kategori YZ'den geldiği için gürültülü olabilir. Altlık harita (OSM, z0–8, kendi sunucumuzdan) ✅ |
| Uydu görüntüsünden konum (`satloc`) | ⚠️ kısmi | Canlıda (2026-12-21). Bölge ve dünya araması denemelerde çalıştı; haber görsellerindeki doğruluk ölçülmedi |
| Görsellerden konum önerisi (Aşama 3a) + gölge denetimi (3b) | ⚠️ kısmi | Canlıda çalışıyor (`media-geo-v3`; `media-geo-v4` istemi 2026-12-19'da dağıtıldı, bir gerçek görselde bitti; başlık yankısı süzülüyor). Fotoğraf kanıtlı şehir önerilerinde gazetteer noktası gösterilir. Olaysız yükleme sayfası `/image-geo` (migration `0028`). Gölge denetimi canlıda denendi (koordinatsız). OSV-5M ülke ipucu canlıda (isteğe bağlı `geoml` profili, ~1 sn/görsel CPU; haber fotoğraflarında zayıf). Kalite oranı ölçülmedi (etiketli örnek yok); görsel model gecikmesi 65–260 sn. Video kareleri yok |
| DVIDS video connector + kaldırılan varlık denetimi | ⚠️ kod + test, **canlı denenmedi** | `DVIDS_API_KEY` yok → kaynak `missing_credentials` |
| Kullanıcı listesindeki haber siteleri (70 RSS + ön filtre) | ✅ | 70/70 ilk çekim başarılı, 1.810 haber; YZ kuyruğu birkaç saatte erir. EL/BG çıkarım kalitesi ölçülmedi |
| Testler | ✅ backend 340/340, frontend 13/13, E2E canlı 27/27 (+17 yazma atlandı), E2E yığını 43/43 (+1 atlandı) — 2026-12-19 | `pytest -q`, `npm test`, `npm run e2e`, `py -3.12 scripts/e2e_stack.py` |
| Haritada "YENİ" rozeti (son 24 saatte gelen olay; çatışma gecikmesi geçerli) | ✅ | integration testi, E2E, canlı ekran görüntüsü (2026-12-19) |
| Performans bütçeleri (`backend/perf/bench.py`) | ✅ canlı + 100k olay | p50 en kötü 252 ms (`/graph`), bütçe 800 ms |
| Yerel CI (`scripts/ci.ps1 -Audit`) | ✅ 9/9 | lint, testler, build, E2E, perf, pip-audit + npm audit: zafiyet yok |
| GitHub Actions (`.github/workflows/ci.yml`) | ⚠️ yazıldı, **hiç çalıştırılmadı** | GitHub'a gönderildi (2026-12-19); ilk çalışmanın sonucu bakılmadı |
| Kullanıcı kılavuzu (docs/KULLANIM_KILAVUZU.md) | ✅ TR | arayüz etiketleri koddan doğrulandı |
| Lint | ✅ | `ruff check` |

## Bilgiler
- Host portları: DB `55432`, Redis `56379`, API `8010` (5432/5433/8000/8080 başka uygulamalarda).
- Dev admin: `admin@haberci.local`, şifre `.env` → `BOOTSTRAP_ADMIN_PASSWORD` (sadece ilk kullanıcı yoksa oluşturulur).
- OpenAPI: http://localhost:8010/docs

## Henüz yok
Çalışmış bir uzak CI (workflow hazır); YouTube API connector'ı ve video transkripsiyonu; İngilizce kullanıcı kılavuzu; taranmış PDF için OCR; e-posta ile parola sıfırlama (yalnız yönetici sıfırlar). Eşleştirme muhafazakâr: farklı dillerdeki aynı olay çiftleri çoğunlukla otomatik birleşmez, inceleme adayı olur. Demo veri üretilmedi.

## Bilinen kısıtlar / kararlar
- YZ değerlendirmesi (ülke çifti, `assess-v3`): beklentilerin isabeti ölçülmedi; gerekçenin mantığı ve dayandığı kaydın doğruluğu denetlenmez; iddiaya dayalı gelişmeyi bazen olgu gibi yazar.
- Ülke geometrisi/merkezi/bölge eşlemesi yok (sadece adlar); Phase 6'da Natural Earth (public domain).
- Pasif/anahtar bekleyen kaynakların nedenleri: SOURCE_INTEGRATION.md.
- Rapor/bildirim sınırları: yalnız uygulama içi bildirim (e-posta/webhook yok); rapor silme arayüzü yok; rapor listesi en yüksek puanlı 200 olayla sınırlı.
- Asistan sınırları: cümle anlamı otomatik doğrulanmaz (yalnız atıf + birebir alıntı + sayılar); qwen3:8b Türkçesi zayıf yerlerde (ör. "peacekeeper" çevirisi); yanıt ~10–15 sn, AI kuyruğu dolu iken daha uzun; tek tur.
- Analiz sınırları: sayılar toplanan haber hacmidir (8 etkin kaynak, ağırlıklı TR/EN) — gerçek sıklık değil; göstergeler yalnız en son yıl; api.worldbank.org robots.txt zaman zaman 5xx veriyor → o gün çekim yapılmaz.
- Arayüz sınırları: harita yalnız ülke seviyesi (yer adları koordinatlandırılmadı); 13 küçük toprak için sınır yok; canlı yığında E2E yalnız okuma yapar; yazan akışlar ayrı `stratos-e2e` yığınında (sahte LLM'li boru hattıyla üretilmiş `.test` alan adlı fikstürler) test edilir. `scripts/ci.ps1` ve GitHub workflow yazma E2E'sini henüz çalıştırmaz.
- Doğrulama sınırları (VERIFICATION.md): eşikler küçük örnekle ayarlandı; kaynak güvenilirlik puanı atanmadı (kriter 0, "değerlendirilmedi"); statü çelişkisi yok.
- YZ sınırları (AI_PIPELINE.md): Türkçe çeviri terim hataları; ilgililik kararı sınır vakalarda tutarsız (ör. ekonomi haberleri); RSS özetleri kısa olduğundan kanıt az; precision/recall henüz ölçülmedi (etiketli veri yok).
- UN News container'dan 404 (host'tan 200): CDN filtresi şüphesi, aşılmadı.
- GDELT DOC API 429 verdi; GDELT Events export kullanılıyor.
- Ticari haber kaynakları: sadece başlık+özet+link; üretim öncesi kullanım koşulları gözden geçirilmeli.
- Kaynak kimlik bilgisi kontrolü `os.environ` okur (Docker'da `.env` env olarak gelir).
- Phase 10 sınırları (OPERATIONS.md): offline koruması süreç içi (audit hook) — ağ seviyesinde izolasyon (güvenlik duvarı / Docker internal ağ) kurulumda ayrıca yapılmalı; özel IP aralıkları offline'da açık. Giriş sınırı Redis yoksa devre dışı kalır (uyarı loglanır). Veri paketi yalnız tam paket (artımlı yok), yalnız aynı Alembic revizyonu; yerelde var olan olay/ülke kaydı güncellenmez (ör. göstergeler); kuruluşlar UUID ile eşlenir (farklı kurulumlarda aynı ad iki kayıt olabilir). Metrikler tek API süreci içindir (çok işçili uvicorn'da HTTP sayaçları süreç başına).
- Grafana ilk açılışta (ayar eklenmeden önce) grafana.com'dan 2 eklenti indirdi (`grafana-metricsdrilldown-app`, `grafana-lokiexplore-app`); şimdi `GF_PLUGINS_PREINSTALL_DISABLED=true`. İndirilenler `grafanadata` volume'unda duruyor (silinmedi).
- `stratos_perf` veritabanı (100k sentetik demo olay, yalnız performans ölçümü) duruyor; silinmedi.
- Prettier (yapılandırmasız) `App.tsx`, `Login.tsx`, `hooks.ts` dosyalarını 80 sütuna göre yeniden biçimlendirdi (işlev aynı).
- Eski build'den kalan `stratos-api/worker/beat` imajları duruyor (artık tek `stratos-backend:dev` imajı kullanılıyor); silinmedi.
