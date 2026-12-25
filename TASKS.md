# TASKS

Durum: `[x]` bitti + doğrulandı · `[~]` kod yazıldı, doğrulanmadı · `[ ]` yapılmadı

## Phase 1 — Analiz ve mimari
- [x] Ortam incelemesi (Python 3.12.10, Node 24, Docker 29, Ollama: qwen2.5:7b, qwen3:8b, llama3.1:8b; RTX 4060 8 GB)
- [x] ARCHITECTURE.md (mimari, ER, API listesi, pipeline, frontend, bağımlılıklar, MVP)
- [x] ROADMAP.md, CLAUDE.md, TASKS.md, PROJECT_STATUS.md

## Phase 2 — Altyapı
- [x] `infra/db` imajı: pgvector/pg16 + PostGIS 3 (PostGIS 3.7.0, pgvector 1.0.0 doğrulandı)
- [x] docker-compose: db, redis, api, worker, beat (+ `ollama` profili); host portları 55432/56379/8010
- [x] `.env.example`, `.env` (dev secret'ları üretildi), `.gitignore`
- [x] Config (pydantic-settings), online/offline mod bayrağı
- [x] SQLAlchemy modelleri: istenen 31 tablo + `user_roles`, `role_permissions`
- [x] Alembic `0001_initial_schema`: eklentiler, GiST, GIN (FTS + trigram), HNSW; `alembic upgrade` ana DB'de başarılı, `alembic check` temiz
- [x] Tohum verisi (15 kategori + 27 alt kategori, 250 ülke CLDR, roller/izinler, sistem ayarları, YZ modelleri, dev admin) — idempotent doğrulandı
- [x] API: health (liveness/readiness: db, eklentiler, migration, redis, worker heartbeat, ollama), auth (login/refresh/logout/me), categories (CRUD + pasifleştirme), countries, sources (CRUD + kimlik bilgisi kontrolü + loglar), events (filtreler, pagination, sıralama, demo hariç, bbox, FTS, inceleme, geçmiş), settings
- [x] Celery app + beat heartbeat görevi (kod)
- [x] Unit testler (11/11 geçti), ruff temiz
- [x] Entegrasyon testleri 9/9 (toplam 20/20); login'de EmailStr .local/.test reddetme hatası bulundu ve düzeltildi
- [x] `docker compose up -d --build` tam yığın; `/health/ready` = ok; api/worker/beat tek imaj (`stratos-backend:dev`)
- [ ] DATABASE_SCHEMA.md ayrıntılandırma (şu an özet)

## Phase 3 — Veri toplama ✅
- [x] `SafeHttpClient`: SSRF (her yönlendirme adımı), offline engeli, robots.txt cache, Redis rate limit, retry/backoff + Retry-After, 10 MB sınırı
- [x] Connector arayüzü + registry; `rss`, `gdelt_events` (MD5 bütünlük kontrolü), `gdelt_doc`
- [x] URL normalizasyonu + content hash → `raw_documents` (URL tekrarı atlanır, metin kopyası işaretlenir)
- [x] Beat `dispatch_due` (DB periyodu) + `fetch_source` (kuyruk işareti + kaynak kilidi)
- [x] `POST /sources/{id}/fetch`, `GET /documents`, `GET /documents/{id}`
- [x] 21 kaynak tohumu; 8 aktif kaynak gerçek veriyle otomatik çekildi (ilk turda 215 belge)
- [x] Testler 53/53 (SSRF, robots, retry, boyut, parser'lar, ingest dedup, API); ruff temiz
- [x] SOURCE_INTEGRATION.md
- [x] `bge-m3` indirildi (1024 boyut, TR↔EN cos 0.82)
- [x] Manuel belge yükleme (`POST /documents/upload`, `documents:upload`; PDF/DOCX/TXT/HTML, tür sihirli baytlardan, 10 MB, zip/PDF bombası sınırları, makrolu DOCX ve şifreli/metinsiz PDF reddi, yalnız çıkarılan metin saklanır, `data_origin='manual'`) — 2026-12-17. OCR yok.
- [ ] Web connector'ları (NATO, EEAS, MSB, SSB, IISS) — izinli scraping, site bazlı
- [ ] ReliefWeb API v2 / ACLED connector'ları (anahtar gerektiğinde)

## Phase 4 — YZ motoru ✅
- [x] HTML temizleme, dil tespiti (langdetect + feed dili)
- [x] Provider katmanı: Ollama (yapılandırılmış çıktı), OpenAI, OpenAI-uyumlu, Anthropic; offline korumaları; günlük limit; yedek model zinciri
- [x] Enjeksiyona dayanıklı prompt (rastgele sınır), JSON schema kısıtlı çıktı (tüm alanlar zorunlu, taksonomi enum)
- [x] Pydantic doğrulama + hata geri bildirimli tekrar + yedek model
- [x] Kanıt span doğrulaması (ülke/kurum/yer/tarih/iddia), desteklenmeyenler null + log
- [x] Ülke normalizasyonu (CLDR + takma ad + milliyet), olay tarihi ≠ yayın tarihi, yıl çıkarımı işaretli
- [x] Üretilmiş başlık/özet kontrolü (ad/sayı/yazı sistemi), çeviri varlık koruma kontrolü
- [x] Olay kaydı + event_sources/claims/countries/orgs/locations + doğrulama kaydı + bge-m3 embedding
- [x] worker-ai (concurrency 1) + beat dispatch_pending; canlıda gerçek olaylar üretiliyor
- [x] YZ API: modeller, tetikleme, loglar, istatistik, belge analizi (orijinal/çeviri/özet ayrı)
- [x] Testler 84/84; AI_PIPELINE.md
- [ ] Etiketli değerlendirme seti + precision/recall/F1 ölçümü (Phase 11 etiketleme arayüzü)
- [ ] hf_local sağlayıcısı; OpenAI/Anthropic gerçek anahtarla deneme
- [ ] Tam metin çekme (izinli kaynaklarda) — RSS özetleri kısa

## Phase 5 — Eşleştirme ve doğrulama ✅
- [x] SimHash (64 bit) + pipeline'da hesaplama; eski belgeler için doldurma
- [x] Olay eşleştirme: pgvector aday + çok-özellikli karar (cosine bantları, ülke, kategori, tarih penceresi, sayı/kısaltma çapası, SimHash); canlı veriyle kalibre
- [x] Birleştirme (kaynak/iddia/yer taşıma, ülke/kurum iddialardan yeniden kurulur), ayırma, aday ilişkileri; insan ayırma/reddi otomatik eşleştirmede korunur
- [x] Bağımsızlık grupları (aynı kaynak, parent_agency, ajans dateline/atfı, birebir kopya, SimHash)
- [x] Çelişki tespiti (olay tarihi, rakamlar) yalnız farklı gruplar arası; çözüm/reddetme
- [x] Açıklanabilir değerlendirme puanı (kriter dökümü, olasılık değil) + statü + verification_records
- [x] Doğrulama Merkezi API'si: kuyruk, adaylar (kabul/ret), olay doğrulama dökümü, merge/split/recompute, çelişki güncelleme; audit
- [x] match_backfill görevi (beat 10 dk, ai kuyruğu); migration 0003; VERIFICATION.md; testler 98/98
- [ ] Etiketli olay çiftleriyle eşik precision/recall ölçümü (Phase 11)
- [ ] Kaynak güvenilirlik puanlarının (sources.reliability_score) gerekçeli atanması
- [ ] Olay statüsü çelişkisi (statü kanıtlı iddia olarak çıkarılmıyor)

## Phase 6 — Arayüz (harita, panel, doğrulama ekranları) ✅
- [x] Natural Earth 1:50m ülke sınırları + etiket noktası (kamu malı, sha256 kontrollü tohum); 237/250 ülke
- [x] API: `/map/boundaries.geojson` (ETag), `/map/countries`, `/map/relations`, `/stats/timeline`, `/stats/kpi`, `/events/{id}/evidence`
- [x] Harita katmanlarında son N gün çatışma olayları gizlenir (`map.conflict_delay_days`, listelerde görünür)
- [x] bbox filtresi ülke sınırıyla (olaya koordinat üretilmez)
- [x] Güvenlik: `/events*` uçları `events:read` ister (Phase 2'den kalan açık kapatıldı)
- [x] React 19 + Vite 8 + TS + Tailwind 4 + TanStack Query + Zustand + MapLibre 6 + ECharts + i18next (TR varsayılan / EN)
- [x] Gösterge paneli: KPI, filtreler (tarih, kategori, ülke, doğrulama, arama, demo), harita (koroplet + ülke baloncukları + ülke bağlantıları), zaman çizelgesi (fırça → tarih filtresi), olay listesi; tek filtre deposu
- [x] Olay ayrıntısı: orijinal / çeviri (YZ) / YZ özeti etiketli; puan kriter dökümü (olasılık değil, yerelleştirilmiş); kaynaklar + bağımsızlık; birebir kanıt alıntıları; çelişki çözümü; ayırma; onay/ret; geçmiş
- [x] Doğrulama Merkezi (kuyruk, aday kabul/ret), Kaynaklar sayfası
- [x] Nginx konteyneri (127.0.0.1:8090), aynı origin /api proxy, sıkı CSP, dış karo/font yok (offline çalışır)
- [x] Testler: backend 102/102, frontend vitest 8/8, tsc temiz; başsız Chrome ile TR/EN ekran kontrolü, konsol hatasız
- [ ] Deck.gl katmanları (ısı haritası, gelişmiş yaylar) — MapLibre ile yetinildi, gerekirse sonra
- [ ] Kategori sayfaları, ülke profili, karşılaştırma (Phase 7)
- [ ] E2E Playwright testleri (Phase 11)

## Phase 7 — Ülke profilleri, ilişkiler, analiz ✅
- [x] `countries.iso3` Natural Earth'ten dolduruldu (237 ülke; XK→XKX)
- [x] Dış göstergeler: Dünya Bankası WDI API (anahtarsız, CC BY 4.0) → `countries.profile.indicators`; nüfus, GSYH, askerî harcama (USD, GSYH %), silahlı kuvvet personeli (ulusal toplam), silah ihracat/ithalat (SIPRI TIV). Her değerde yıl, özgün kaynak kuruluşu, lisans, URL, çekilme zamanı
- [x] `SafeHttpClient` üzerinden; robots.txt 5xx → yasak sayılır (RFC 9309), gösterge başına hata izolasyonu; beat günlük, offline modda atlanır; `POST /countries/indicators/refresh` (settings:write)
- [x] API: `GET /countries/{iso2}/profile`, `GET /relations/{a}/{b}`, `GET /stats/countries`, `GET /stats/overview`; hepsi `events:read`, panel filtreleriyle; her yanıtta `provenance` (veri kümesi, kayıt sayısı, demo dahil mi, etkin kaynak, zaman, kapsam uyarısı)
- [x] Arayüz: Analiz (veri kalitesi, ülke sıralaması, kategori × doğrulama matrisi, kaynak katkısı, olay durumu), Ülke profili, İkili ilişki/karşılaştırma; olay sayfası ve filtre çiplerinden profil bağlantısı; TR/EN
- [x] "Birlikte geçme ≠ ittifak/düşmanlık" ve "haber hacmi ≠ gerçek sıklık" uyarıları her ilgili ekranda
- [x] Testler: backend 106/106 (profil, demo hariç tutma, ilişki, sıralama, yetki, gösterge ayrıştırma + hata izolasyonu), frontend 8/8, build; başsız Chrome TR/EN konsol hatasız
- [ ] Ülkeler arası ilişki grafiği (ağ görünümü) → Phase 8 bilgi grafiğiyle
- [ ] Zaman içinde gösterge serileri (şu an yalnız en son yıl)

## Phase 8 — RAG asistanı ve bilgi grafiği ✅
- [x] `document_chunks` (pgvector bge-m3 + 'simple' tam metin, HNSW + GIN) ve `assistant_queries` (denetim kaydı) — Alembic 0004
- [x] Parçalama: ~900 karakter, cümle sınırı, 150 örtüşme; yalnız olaya bağlı kaynak belgeler; olay bağlantısı sorgu anında event_sources'tan (birleştirme/ayırma sonrası bayat bağ yok)
- [x] Hibrit arama: vektör + tam metin (önek eşleşmesi) → RRF; belge başına ≤2 parça; demo varsayılan hariç; embedding yoksa yalnız kelime araması (yanıtta `modes`)
- [x] `GET /search` (YZ'siz pasaj araması), `POST/GET /assistant/queries` (asenkron, `assistant` kuyruğu AI worker'da önce), kullanıcı başına 2 bekleyen soru sınırı, sorular yalnız sahibine görünür, `assistant:use` izni (seed mevcut rollere ekler)
- [x] Yanıt güvenliği: parçalar rastgele sınır içinde veri olarak verilir, LLM aracı yok, Pydantic şeması + 1 onarım denemesi; her cümle: geçerli atıf + kaynakta birebir alıntı + cümledeki her sayı alıntıda olmalı; geçmeyen cümleler ayrı `rejected` listesinde gösterilmez; hedefleme/konum/kişi takibi soruları reddedilir (prompt)
- [x] Bilgi grafiği: `GET /graph` (genel: en sık 40 ülke/kuruluş + birlikte geçme; merkezli: ülke/kuruluş/olay), `GET /organizations?q=`; yalnız kayıtlı ilişkiler, çıkarım yok
- [x] Arayüz: Asistan (yanıt + atıf → kaynak parçası, alıntı göster, reddedilen cümleler, geçmiş, YZ'siz pasaj araması), Bilgi Grafiği (ECharts force, tıklayınca merkezle/olaya git); TR/EN
- [x] Canlı: 182 parça; TR soru → EN+TR kaynaklardan 3 doğrulanmış cümle, 2 cümle reddedildi (sayı alıntıda yok), ~11 sn; prompt-injection + birlik konumu sorusu → "yetersiz"
- [x] Testler: backend 115/115 (parçalama, RRF, cümle denetimi, sınır, hibrit arama, demo hariç, yetki/sahiplik/429, grafik), frontend 8/8
- [ ] Cümle anlamı doğrulaması (NLI / ikinci model) — şu an yalnız alıntı + sayı denetimi; arayüz bunu açıkça söylüyor
- [ ] Çok turlu sohbet (şu an tek soru-yanıt)

## Phase 9 — Raporlama ve bildirimler ✅
- [x] Rapor = oluşturma anındaki donmuş anlık görüntü (`reports.content`): özet, kategori/ülke dağılımı, doğrulama durumu, en yüksek puanlı 200 olay + kaynakları, okuma notları (puan olasılık değildir, kapsam yanlılığı, tek kaynak, YZ metni, ülke seviyesi konum); demo varsayılan hariç ve etiketli
- [x] Türler: günlük / haftalık / aylık / ülke / özel tarih aralığı; dönem yayın tarihine göre; panel filtreleri isteğe bağlı
- [x] 7 biçim, indirme anında aynı içerikten: PDF (reportlab + DejaVu, Türkçe karakter), DOCX, XLSX (çok sayfa), CSV (UTF-8 BOM), JSON, GeoJSON (yalnız ülke gösterim noktası, `location_precision=country`), HTML (kaçışlı, scriptsiz, CSP sandbox)
- [x] Güvenlik: CSV/XLSX formül enjeksiyonu nötrleştirme, yalnız http(s) bağlantı, HTML indirmede `sandbox` CSP, raporlar yalnız sahibine açık, `reports:write` izni
- [x] Zamanlanmış raporlar (`report_schedules`, Alembic 0005): günlük/haftalık/aylık, kesinti sonrası birikme yok, silme yalnız zamanlamayı siler
- [x] Kayıtlı filtreler + abonelik (`saved_filters.last_notified_at`): 5 dk'da bir yeni eşleşen olaylar için uygulama içi bildirim; e-posta/webhook yapılandırılmadı → API reddeder (veri dışarı gönderilmez)
- [x] Bildirim zili (okunmamış sayısı, okundu işaretleme), Raporlar sayfası, filtre panelinde kayıtlı filtreler; TR/EN
- [x] Canlı: haftalık rapor 144 olay, 7 biçim indirildi (PDF 136 KB, Türkçe karakterler doğru)
- [x] Testler: backend 121/121, frontend 8/8
- [ ] E-posta / webhook kanalı (SMTP/hedef yapılandırması + kullanıcı onayı gerektirir)
- [ ] Rapor arşivleme/silme arayüzü

## Phase 10 — Güvenlik sertleştirme, offline mod, veri paketleri, izleme, performans ✅
- [x] Katalog okumaları için giriş zorunlu (`AUTH_REQUIRED_FOR_READ`, varsayılan açık); tüm uçlar tarandı — yalnız `/health*`, `/auth/login|refresh`, `/settings/public` açık
- [x] Giriş deneme sınırı (Redis, e-posta + IP; 429/Retry-After; Redis yoksa açık kalır + uyarı)
- [x] Gövde boyutu sınırı, API güvenlik başlıkları, üretim yapılandırma denetimi (başlatmada + `app.cli security-check`), üretim/offline'da `/docs` kapalı
- [x] nginx XFF ezme + uvicorn yalnız özel ağ proxy'sine güvenir
- [x] Offline ağ koruması (audit hook) API + worker; kabul testi (tüm connector'lar, robots, WDI istemcisi, dış LLM'ler → hiçbir genel bağlantı denemesi yok); canlı imajda doğrulandı
- [x] Veri paketleri (dışa/içe aktarma, kuru çalıştırma, sha256 + revizyon + opsiyonel HMAC; tar üyeleri adla açılmaz; yerel kazanır; demo hariç); canlı: 3.5 MB paket, kuru içe aktarma 1.5 sn
- [x] Prometheus `/metrics` + Prometheus/Grafana compose profili, pano + uyarı kuralları; canlı hedef `up`
- [x] Performans: 100k sentetik (demo) olayla ölçüm (`stratos_perf` DB); tüm uçlar p50 < 250 ms; `/graph` SQL'e taşındı
- [x] Testler: backend 150/150, frontend 8/8
- [ ] Çok örnekli (multi-host) kurulumda throttle/metrics için ortak yapılandırma; TLS sonlandırma (ters proxy) — kurulum ortamına bağlı
- [ ] Artımlı (`--since`) veri paketi; paket içe aktarma için arayüz
- [ ] Bağımlılık zafiyet taraması (pip-audit / npm audit) CI'da — Phase 11
- [ ] Gerçek ağ izolasyonu (Docker `internal` ağ / güvenlik duvarı) kurulum belgesinde tarif edildi, compose'da zorlanmıyor

## Phase 11 — Test kapsamı, performans, CI, kullanıcı dokümantasyonu ✅
- [x] Playwright E2E (`frontend/e2e`, 16 test, sistem Chrome): giriş/hatalı giriş/çıkış/yenileme, auth'suz derin bağlantı, API anonim okuma reddi + CSP, panel (KPI, harita, zaman çizelgesi, liste), olay ayrıntısı, kategori filtresi, TR/EN, 7 sayfa, veri kökeni. Her testte: konsol hatası, başka origin'e istek, 5xx → test düşer (negatif testle doğrulandı). Boş veritabanında olay testleri atlanır.
- [x] Performans testi: `backend/perf/bench.py` (16 uç, bütçeli, çıkış kodu) + `backend/perf/seed_events.sql` (ayrı DB, demo etiketli)
- [x] CI: `.github/workflows/ci.yml` (backend+DB, frontend, E2E offline yığın + perf, audit) — çalıştırılmadı; doğrulanan yol `scripts/ci.ps1` (9/9 yeşil)
- [x] Bağımlılık taraması: pip-audit + npm audit → zafiyet yok (2026-12-17)
- [x] Kullanıcı kılavuzu (TR): docs/KULLANIM_KILAVUZU.md
- [x] Yazan akışlar için E2E (9 test): belge yükleme (+ yinelenen/desteklenmeyen), rapor oluşturma + JSON/PDF indirme, kayıtlı filtre + abonelik + silme, aday kabul/ret, çelişki yok say/yeniden aç, olay ayırma, görüntüleyici yetki sınırı, kullanıcı oluşturma + parola değiştirme. Yalnız ayrı yığında: `py -3.12 scripts/e2e_stack.py` (proje `stratos-e2e`, DB `stratos_e2e`, çevrimdışı, portlar 8190/8110/55532/56479, `.env.e2e`). Canlı yığında atlanır, 8090'a karşı reddedilir. Toplam 27/27 (2026-12-17).
- [x] Haber görselleri (beslemedeki görsel; robots/hız sınırı; WebP'ye yeniden kodlanır, kendi origin'imizden, künyeli) + harita altlığı/WebGL uyarısı — 2026-12-17. AA için makale sayfasından `og:image` eklendi (kullanıcı onayıyla); RAND sayfaları 403 → yapılmadı. Açık: BBC'nin 240 px küçük resmi; AA görsel kullanım koşullarının hukuki gözden geçirmesi.
- [x] Kullanıcı listesindeki haber siteleri: 70 etkin RSS kaynağı, 35 pasif (403/robots/besleme yok), sosyal medya/Telegram/canlı harita izleyicileri eklenmedi; genel beslemeler için anahtar kelime ön filtresi — 2026-12-17. Açık: ön filtre recall ölçümü; Yunanca/Bulgarca çıkarım kalitesi ölçülmedi; YZ kuyruk takibi.
- [x] Kullanıcı yönetimi: `/users`, `/roles`, `PATCH /users/{id}`, `POST /users/{id}/password` (`users:admin`), `POST /auth/password` (kendi parolası); parola politikası (≥12, e-posta/yaygın değil); kendini/son yöneticiyi kilitleme koruması; rol değişikliği/devre dışı/parola sıfırlama oturumları kapatır; denetim kaydı. Arayüz: Kullanıcılar + Hesabım sayfaları. Silme yok (devre dışı bırakma).
- [x] Videolu haberler — 2026-12-17: `document_videos` (Alembic `0007`), RSS tespiti (media:content/enclosure/media:player/YouTube-Vimeo-`<video>` gömme/adres tahmini) + sayfa `og:video`; `has_video` filtresi (liste, harita, zaman çizelgesi, KPI, kayıtlı filtre, rapor); olay sayfasında kaynağında izleme bağlantısı (gömme yok); çatışma/insani kriz görselleri varsayılan bulanık (Hesabım'dan kapatılır). Canlı: 20 videolu haber. Testler: unit 14, integration 5, E2E (canlı 1 + yazma 1).
- [~] DVIDS connector (`dvids_video`, ABD DoD kamu videosu) + yayından kaldırılan varlık denetimi (`recheck_dvids`) + URL'deki anahtarın log/hata maskelemesi — birim/entegrasyon testli, **gerçek anahtarla denenmedi** (`DVIDS_API_KEY` bekleniyor — kullanıcı sonra ekleyecek; eklenince: `docker compose up -d` → Kaynaklar'da `dvids_video` etkinleştir → ilk çekim + log'da anahtar sızıntısı kontrolü)
- [x] Kuyruk sayfası (yalnız yönetici): özet, süzgeçli liste (durum/kaynak/videolu/arama), yaklaşık sıra, **Öne al** (`priority` Celery kuyruğu) — 2026-12-17. Testler: integration 6, vitest i18n anahtar denetimi, E2E canlı (sayfa + salt okuma) ve yığında (görüntüleyici göremez). Öne alma canlıda tarayıcıdan denenmedi.
- [~] Videoyu kendi sayfamızda izleme — 2026-12-17: tıkla-oynat YouTube-nocookie/Vimeo iframe (sandbox, CSP `frame-src` yalnız bu iki host) + kamu malı DVIDS videolarının yerel kopyası (Alembic `0008`, disk bütçesi, `media` belirteciyle aynı origin'den `<video>`). Testler: backend 228/228, vitest 10/10, canlı E2E 19, E2E yığını 31/31. **Canlıda tarayıcıyla denenmedi**: YouTube/Vimeo videolu 42 haber henüz YZ kuyruğunda (olaya bağlı değil); DVIDS yerel kopyası anahtar bekliyor.
- [ ] YouTube Data API v3 connector'ı (resmî kanallar; anahtar gerekir) — kanal RSS'i robots.txt ile yasak
- [ ] Elle video yükleme + yerel Whisper transkripsiyonu (isteğe bağlı)
- [ ] GitHub Actions'ın gerçekten çalıştırılması (depo + uzak)
- [ ] İngilizce kullanıcı kılavuzu; ekran görüntülü sürüm
- [ ] Görsel regresyon / erişilebilirlik (axe) testleri

## Konumlandırma — Aşama 1 (2026-12-17)
- [x] CLAUDE.md "Kesin sınırlar": olay yeri konumlanır; kuvvet konumu / çıkış koordinatı / tesis koordinatı yazılmaz; iddia edilen çıkış yalnız ülke/il
- [x] Gazeteci tabloları (`geo_admin_areas`, `geo_places`, `geo_place_names`), Alembic `0009_geocoding`; `event_locations` rol/durum/not/il/ilçe; hassasiyet `admin2`, `point`
- [x] geoBoundaries CGAZ ADM1/ADM2 indirildi (SafeHttpClient) ve canlıya yüklendi (3.224 il, 48.978 ilçe)
- [x] Kural tabanlı çözümleyici (`domain/geocode.py`) + servis + boru hattı + beat + CLI; çıkarım `extract-v4` (konum rolü)
- [x] API: olay konumları (yakın tarihli çatışmada nokta gizli), `/map/locations`, `/map/areas`; arayüz: il/ilçe katmanı, şehir noktaları (kümeli), olay sayfasında konum paneli
- [x] Testler: unit 14, integration 9, E2E (harita katmanları), perf bütçeleri
- [x] GeoNames cities500 + admin kodları yüklendi (237.836 yerleşim, 1,13 M ad); 100 olaydaki konumlar: 56 çözüldü, 30 gazetecide yok, 28 ülke, 8 şehir altı, 2 belirsiz
- [x] Canlı inceleme düzeltmeleri: askerî tesis adları (Fort/Camp/…üssü) en fazla ilçe, koordinatsız; aynı adlı küçük kasabalar varken tekil il/ilçe; ad içindeki yön kelimesi (West Bengal); IL/PS ve ülkesiz tartışmalı alanlar; `geo_admin_areas.parent_id` indeksi (0010)
- [x] İl/ilçe takma adları (`geo_admin_area_names`, Alembic 0011, `geodata aliases`): GeoNames adları iki yönlü çoğunlukla bağlanır (18.189 ad; Sardinia→Sardegna, Sicily→Sicilia; İtalya makro bölgelerine ad verilmez). Türkçe exonimler ("Sardunya") yok: GeoNames alternateNames gerekir
- [ ] Bilinen veri sınırı: CGAZ Rusya ADM2'de Moskova noktası "Naro-Fominsky" poligonuna düşüyor
- [ ] Mevcut olayların `extract-v4` ile yeniden çıkarımı (eski konumların rolü yok)
- [x] Kurum LLM API'si (`openai_compatible`, `qwen3.8-27b`) varsayılan çıkarım modeli; yerel yedek, 429/503'te yedeğe geçiş
- [ ] Yunanistan/Bulgaristan yerlerinin Türkçe adları (GeoNames alternateNames: Dimetoka, Kumçiftliği)
- [ ] Belirsiz adlar için LLM'in yalnız aday listesinden seçmesi; çözülemeyenlerin ölçümü
- [x] Aşama 2a (2026-12-17): Güvenlik sayfası `/safety` — il/ilçe bazında güvenlikle ilgili olay yoğunluğu (çatışma, insani kriz, tatbikat; son 7/30/90 gün), yer arama (önek, takma adlar), seyahat kontrolü (7/30/90 gün sayıları, son olaylar, komşu alanlar), izleme bölgeleri (il/ilçe ya da gazetecideki yer + 1–200 km; beat 5 dk → uygulama içi bildirim). Alembic 0012 (`watch_zones`, `watch_zone_hits`, önek indeksleri). Yakın tarihli çatışma eşleşmesi yalnız ilçe poligonuyla; koordinat hiçbir yanıtta yok
- [x] Aşama 2c (2026-12-25): izleme bölgeleri güvenlik haritasında (sınır/çember, tıklayınca oraya git); seyahat kontrolünde YZ bölge özeti (`area-sum-v2`, Alembic 0030 `area_summaries`, kaynaklı cümleler, hüküm/tavsiye/uydurma sayı elenir)
- [ ] YZ bölge özetinin canlı örneklerle kalite ölçümü (kaç cümle atılıyor, kalanlar kanıtı doğru özetliyor mu)
- [x] Aşama 2b: PMTiles dünya altlığı z0–8 (566 MB, OSM 2026-12-17) + Noto fontlar + dark sprite, nginx `/basemap/`, Türkçe/İngilizce etiketler; gösterge paneli ve Güvenlik haritası; dış istek yok (E2E doğrular)
- [x] Aşama 3a (2026-12-18): görsellerden konum önerisi — yerel Qwen2.5-VL (Ollama) yazı okur + yer ADI önerir (koordinat alanı yok), içerik elemesi (asker/askerî araç-gemi-uçak/hava savunması/atış-fırlatma → reddedilir, yer bilgisi saklanmaz; askerî tesis → en fazla ilçe), "görünen yazı" kanıtı transkripsiyonla doğrulanır, adlar gazetecide çözülür, analist onayıyla `event_site` konumu (`geocoder=media_geo+analyst`, otomatik konumlandırma ezmez). Alembic 0013, olay sayfasında panel, E2E
- [x] EXIF analizi (2026-12-18): çekim zamanı / kamera / yazılım özeti, tarih tutarlılığı, GPS → yalnız ilçe önerisi (eleme sonrası). Mevcut görsellerde EXIF yok (önceden silinmişti); yalnız yeni indirilenler
- [ ] Video meta verisi (ffprobe creation_time / konum etiketi) — yerel video gelince, aynı kurallarla
- [x] Analist görsel ekleme (2026-12-18): olaya bağlı yükleme, aynı eleme + onay akışı, GPS yalnız eleme sonrası ilçe
- [x] OSV-5M ülke ipucu (2026-12-18): pickle → safetensors (`weights_only=True`, `--network none`), yalnız hücre sınıflandırıcısı (regresyon başlığı yok), ayrı `osv5m` konteyneri (profil `geoml`, iç ağ, port yok), hücre → ülke tablosu (11.357/11.399 hücre, 165 ülke), Alembic 0016 `country_hints`, arayüzde "olasılık değil" uyarısıyla. Canlı 8 görsel: tabela/bayrak/resmî bina 3/3 doğru, haber fotoğraflarında zayıf (tren TR→PL)
- [ ] Aşama 3b kalan: video kareleri (ffmpeg, yalnız yerel videolar — şu an yerel video yok; DVIDS anahtarı bekleniyor). ShadowFinder ✅, OSV-5M ✅
- [ ] Görsel öneri kalitesinin canlı örneklerle ölçülmesi (doğru / yanlış / reddedilen oranı) — açık set ölçümü sürüyor (`python -m evals.media_geo`, OSV-5M test, n=200); haber görselleriyle ayrıca gerekli
- [x] Yönetici kapasite göstergesi (2026-12-18): `/queue/capacity` + Kuyruk sayfası paneli, token ve maliyet
- [ ] `cost.compare_prices` liste fiyatları elle güncellenir (2026-12-18 tarihli); fiyat değişince ayarı güncelle
- [ ] Maliyet ayarları: `cost.gpu_watts`, `cost.kwh_price` yöneticiden bekleniyor (Ayarlar sayfası yok; `PATCH /settings/{key}`). Ayarlar için yönetici arayüzü
- [ ] Kapasite bulgusu: `qwen2.5vl:7b` %100 CPU'da (8 GB VRAM'i qwen3:8b + bge-m3 dolduruyor) → görsel analiz 60–260 sn. Seçenek: OLLAMA_MAX_LOADED_MODELS / sırayla yükleme / daha küçük görsel model
- [ ] Kapasite bulgusu: kuyruk büyürken işçi meşguliyeti düşük görünüyor — bir saatlik temiz ölçümle dağıtıcıyı (`dispatch_pending`, kuyruk işaretleri) incele
- [x] Görünen yazı sorunu (2026-12-18): model okuyordu; asıl sorun başlığı `visible_text`'e kopyalaması → istem `media-geo-v3` + başlık yankısı süzgeci; canlı yeniden denemede yankı yok
- [x] ShadowFinder benzeri gölge denetimi (2026-12-18): `domain/sun.py` + `POST /media-geo/{id}/shadow-check` + olay sayfası formu; koordinat/bant yok, saklanmaz; canlıda tren fotoğrafında denendi (Konya/İstanbul uyumlu)

- [x] Açık tema, "Son dakika" bandı, lejant haritanın altında (2026-12-18)
- [x] Görünen ad STRATOS → Haberci (2026-12-19); canlıda, tüm testler geçti
- [x] Görsel konum önerilerinde şehir noktası (gazetteer) ve kamera GPS'inden tam çekim noktası (enlem/boylam) (2026-12-21)
- [x] "Görselden Konum" sayfası: olaysız yükleme, GPS → MGRS, ayrı harita, olaya bağlama, 7 gün saklama (2026-12-21)
- [x] Uydu görüntüsünden konum: şehir çevresinde Sentinel-2, bütün dünyada EarthLoc (2026-12-21)
- [ ] Uydu aramasının doğruluğunu gerçek haber görselleriyle ölç (başka uydu, yazı/ok eklenmiş, eğik çekim)
- [x] `media-geo-v4` görsel istemi: testler uyarlandı; canlıda gerçek fotoğrafta bitti (262 token, 171 sn)
- [ ] 17–19 Aralık olaylarını geriye dönük eşleştir (kuru çalıştırma: 702 olayda 29 otomatik birleştirme, 865 aday; onay bekliyor). Aday sayısı yüksek: eşik 0,62 yeniden değerlendirilmeli
- [x] `process_document(force=True)`: çeviri çakışması giderildi, aynı olay güncelleniyor (2026-12-19)
- [x] Yeniden işlemede ilgisiz çıkan haberin tek kaynaklı olayı gizleniyor (2026-12-19)
- [x] Belge yükleme testi düzeltmeleri: haberle eşleşme, HTML menüsü, tekrar eden özet, yer rolü, kaynak tanıma (2026-12-19)
- [x] Haritada kırmızı "YENİ" rozeti: son 24 saatte gelen olaylar, yer noktası ve ülke (2026-12-19); canlıda
- [x] Çıkarım şeması küçültme (`extract-v6`) + modelsiz haberlerin toplu sonuçlanması (2026-12-19)
- [x] Kuyrukta ülke önceliği + yönetici paneli (2026-12-19)
- [x] Ön filtre: Rusça terimler, Türkçe boşluklar; yanlış dil etiketi (2026-12-19)
- [x] Anlamsal ilgi filtresi `rel-v1` (2026-12-19)
- [x] İlgi filtresi `rel-v2`: Mavi Vatan / Ege / Kıbrıs konuları (2026-12-19)
- [ ] İlgi filtresi: yanlış elenen/geçenleri `evals/relevance/labels.jsonl`e ekleyip yeniden eğit; yeni dil eklenince ölç
- [x] Filtreden önce oluşmuş ilgisiz olaylar gizlendi (puan < 0,2; geri alınabilir) (2026-12-19)
- [x] Türkçe başlıklar ayrı çeviri adımında; mevcut başlıklar yenilendi (2026-12-19)
- [x] Ülkeler arası ilişki kaydı ve konu gruplama (2026-12-19)
- [x] Geçmiş kayıtlar (DCAD, ABD satış bildirimleri), örüntüler, kategorilerde tümünü seç (2026-12-19)
- [x] Tatbikat veri setleri (JME, Rusya) ve yüklenen belgelerden örüntü (2026-12-19)
- [x] Ülke çifti YZ değerlendirmesi (2026-12-19)
- [x] Bilgi grafiği yeniden tasarlandı: konu → olay → taraf, iki taraf, dönem (2026-12-19)
- [ ] Otomatik konum önerisi: kod hazır ve testli, GPU desteği gelince `celery_app.py` içindeki yorum satırını aç
- [ ] YZ değerlendirmelerini 3 ay sonra gerçekleşenle karşılaştırma (isabet ölçümü)
- [ ] SIPRI: yazılı izin sonrası
- [ ] İlişki örüntüleri: geçmiş veri (SIPRI vb., önce kullanım koşulları), eğilim hesabı, analist onaylı değerlendirme notu
- [ ] Türkçe özetlerin kalitesini ölç (hâlâ analizle birlikte yazılıyor)
- [ ] Arapça kaynak eklenirse: ülke adları + konu terimleri (bitişik öneklerle)
- [ ] Ülke önceliği: "en çok etkileşilen" listesini veri birikince gözden geçir
- [ ] Kuyruk hâlâ çok yavaş eriyor: karışık kuyrukta ~200, yalnız öncelikli (uzun çıktılı) haberlerde ~100 haber/saat işleniyor, YZ gerektiren ~170–190/saat geliyor, 3.871 bekliyor. GPU dolu. Seçenek: başlığında stratejik terim geçenlere öncelik / daha güçlü GPU / barındırılan API
- [ ] qwen3:8b adli haberleri (uyuşturucu, kaçak tütün) hâlâ "ilgili" sayabiliyor; etiketli örnekle ölçülmeli

## Phase 4+
ROADMAP.md'ye bakın.
