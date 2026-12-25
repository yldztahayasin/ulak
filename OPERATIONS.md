# Haberci — İşletim (Phase 10)

Güvenlik ayarları, çevrimdışı çalışma, veri paketleri, izleme ve performans ölçümü.

## 1. Üretim öncesi denetim

```powershell
docker compose exec api python -m app.cli security-check   # sorun varsa çıkış kodu 1
```

`STRATOS_ENV=production` iken API şu durumlarda **başlamaz**:

| Kontrol | Gerekçe |
|---|---|
| `JWT_SECRET` boş / `change-me` / 32 karakterden kısa | Token sahteciliği |
| `CORS_ORIGINS` içinde `*` | Her sitenin API'yi çağırabilmesi |
| `BOOTSTRAP_ADMIN_PASSWORD` dolu ama < 12 karakter | Zayıf ilk yönetici |
| `AUTH_REQUIRED_FOR_READ=false` | Katalog/sınır verisi anonim okunur |
| `DATABASE_URL` içinde `change-me` | Örnek parola |

Üretimde ve çevrimdışı modda `/docs` ve `/openapi.json` kapalıdır (Swagger UI bir CDN'den yüklenir).

## 2. API sertleştirme

- **Kimlik doğrulama:** açık uçlar yalnız `/health`, `/health/ready`, `/auth/login`, `/auth/refresh`, `/settings/public`. Diğer her şey giriş + izin ister.
- **Giriş sınırı:** aynı e-posta için 15 dakikada 10, aynı istemci IP'si için 50 başarısız deneme → `429` + `Retry-After`. Doğru parola da bu süre boyunca bekler. Başarılı giriş e-posta sayacını sıfırlar. Sayaçlar Redis'te (`stratos:login_fail:*`, e-posta/IP SHA-256 özeti — açık metin tutulmaz). Redis erişilemezse sınır devre dışı kalır ve uyarı loglanır (Argon2 her denemeyi yine yavaşlatır).
- **İstemci IP'si:** nginx `X-Forwarded-For`'u gerçek bağlantı adresiyle ezer; uvicorn bu başlığa yalnız özel ağ adreslerinden (compose ağı) güvenir. API portu (8010) yalnız `127.0.0.1`'e bağlıdır.
- **Gövde sınırı:** `MAX_REQUEST_BODY_BYTES` (2 MB). Uzunluğu belirtilmemiş parçalı gövde → `411`.
- **Belge yükleme:** `/documents/upload` için sınır `UPLOAD_MAX_BYTES` (10 MB; nginx bu uçta `client_max_body_size 11m`). Tür sihirli baytlardan; DOCX'te üye sayısı/açılmış boyut/sıkıştırma oranı sınırı, makro reddi; PDF'te sayfa sınırı, şifreli/metinsiz PDF reddi. Özgün dosya saklanmaz.
- **Kullanıcılar:** parola politikası ≥12 karakter (e-posta/yaygın parola değil). Rol değişikliği, devre dışı bırakma, parola değişikliği `token_version`'ı artırır → o kullanıcının tüm oturumları düşer. Son etkin yönetici kaldırılamaz.
- **Başlıklar:** `Content-Security-Policy: default-src 'none'`, `X-Frame-Options: DENY`, `nosniff`, `Referrer-Policy: no-referrer`, `CORP: same-origin`, `/api/*` için `Cache-Control: no-store`.

## 3. Çevrimdışı mod (`STRATOS_MODE=offline`)

İki katman:

1. **Kod yolu:** `SafeHttpClient` her isteği reddeder (`OfflineModeError`); OpenAI/Anthropic/uzak OpenAI-uyumlu sağlayıcılar oluşturulamaz; WDI ve ingest görevleri atlanır.
2. **Süreç içi ağ koruması** (`app/core/netguard.py`): API ve Celery süreçlerinde Python audit hook. Genel IP'ye her bağlantı ve yapılandırılmamış her ad için DNS sorgusu `OfflineNetworkBlocked` ile reddedilir. Unutulmuş bir kod yolu veya üçüncü taraf kütüphane de dışarı çıkamaz.

İzin verilenler: loopback, özel / link-local adresler, Unix soketleri ve şu ad listesinin DNS çözümü: `DATABASE_URL`, `REDIS_URL`, `OLLAMA_BASE_URL`, `OPENAI_COMPATIBLE_BASE_URL` ana bilgisayar adları, `localhost`, `OFFLINE_ALLOWED_HOSTS`.

Kabul testi: `tests/unit/test_hardening.py::test_offline_acceptance_no_external_connection`. Bu test tüm connector'ları, robots.txt'yi, WDI istemcisini, çevrimiçi ayarlı bir HTTP istemcisini ve dış LLM'leri çalıştırır, ardından **hiçbir genel adrese bağlantı denemesi olmadığını** doğrular.

Canlı doğrulama (2026-12-17, gerçek imaj):
```
dns example.com -> blocked     connect 1.1.1.1 -> blocked     urlopen bbc -> blocked
SafeHttpClient   -> OfflineModeError     redis/Ollama/DB -> erişilebilir
```

**Sınırlar:** Koruma uygulama sürecindedir; ağ seviyesinde izolasyon değildir. Kapalı ağ kurulumunda ayrıca güvenlik duvarı ile çıkış trafiği engellenmelidir (veya Docker `internal: true` ağı + konteynerde Ollama, `--profile ollama`). Özel IP aralıkları (LAN) açıktır. Arayüz zaten dış origin'e istek yapmaz (CSP). Grafana/Prometheus Python dışıdır; ayarları için bkz. §5.

## 4. Veri paketleri

Toplanan veriyi bir kurulumdan diğerine (ör. kapalı ağa) taşımak için.

```powershell
# dışa aktarma (repo kökündeki ./datapacks klasörü konteynerde /datapacks)
docker compose exec api python -m app.cli datapack export /datapacks/stratos-2026-12-17.tar.gz
# içe aktarma: önce kuru çalıştırma (hiçbir şey yazılmaz, sayılar raporlanır)
docker compose exec api python -m app.cli datapack import /datapacks/stratos-2026-12-17.tar.gz --dry-run
docker compose exec api python -m app.cli datapack import /datapacks/stratos-2026-12-17.tar.gz
```
Git Bash'te yol dönüşümünü kapatın: `MSYS_NO_PATHCONV=1`.

**İçerik:** bölgeler, ülkeler, kategoriler, kuruluşlar, kaynaklar, ham/işlenmiş belgeler, çeviriler, parçalar (embedding dahil), olaylar ve kanıt/doğrulama kayıtları (embedding dahil — hedefte yeniden hesaplama gerekmez). **Hiç dahil edilmez:** kullanıcılar, roller, denetim kaydı, raporlar, kayıtlı filtreler, bildirimler, asistan soruları, ayarlar, YZ ve çekim logları. Bu tablolara işaret eden kolonlar `NULL` yazılır. Demo kayıtlar ve onlara bağlı her şey varsayılan olarak hariç (`--include-demo`).

**Bütünlük:** `manifest.json` her dosyanın satır sayısı ve SHA-256'sı, Alembic revizyonu. `DATAPACK_SIGNING_KEY` iki tarafta aynı değere ayarlanırsa paket HMAC-SHA256 ile imzalanır ve içe aktarma imzasız paketi reddeder. Arşiv güvenilmeyen girdidir: yalnız beklenen üye adları okunur, dosyalar üye adıyla açılmaz, boyutlar sınırlıdır, tüm denetimler SQL'den önce yapılır.

**İçe aktarma kuralları ("yerel kazanır"):**
- Paket aynı şema revizyonundan olmalı; farklıysa reddedilir.
- Satırlar doğal anahtarla (kaynak slug, normalize URL, kategori slug, …) veya UUID ile yerel kayıtlarla eşlenir; eşleşen yerel kayıt **değişmez**.
- Yerelde var olan bir olayın kanıtı, kaynakları ve insan inceleme kararları korunur: olayın alt kayıtları yalnız olay yeniyse eklenir.
- Tamsayı kimlikler yeniden üretilir, yabancı anahtarlar eşlenir; hedefi olmayan referans `NULL` (zorunluysa satır atlanır).
- Eklenen gerçek kayıtlar `data_origin='imported'` olur (demo demo kalır) — köken görünür.
- Tek işlem; hata olursa hiçbir şey yazılmaz. Her içe aktarma denetim kaydına (`datapack.import`) yazılır.

**Sınırlar:** yalnız tam paket (artımlı `--since` yok); yerelde var olan ülke kaydı güncellenmez (göstergeler dahil); kuruluşlar UUID ile eşlenir, iki kurulumda bağımsız oluşmuş aynı adlı kuruluş iki kayıt olur; arayüz yok (CLI).

Canlı ölçüm: 160 olay / 836 belge → 3.5 MB paket; aynı veritabanına kuru içe aktarma 1.5 sn (tümü "mevcut" eşleşti, olay alt kayıtları korundu).

## 5. İzleme (Prometheus + Grafana)

```powershell
# .env: GRAFANA_ADMIN_PASSWORD=<rastgele>  (yoksa Grafana başlamaz)
docker compose --profile monitoring up -d
```
- Prometheus: http://127.0.0.1:9091 · Grafana: http://127.0.0.1:3001 (pano: *Haberci — Genel durum*)
- `/metrics` (API, port 8000 compose içinde): `METRICS_TOKEN` boşsa yalnız loopback/özel adreslerden; doluysa `Authorization: Bearer <token>` (Prometheus için `infra/monitoring/prometheus.yml` içindeki `authorization` bloğu). nginx `/metrics`'i dışarı açmaz.
- Metrikler: `stratos_http_requests_total{method,route,status}`, `stratos_http_request_duration_seconds`, `stratos_login_failures_total{reason}`, ve kazıma anında DB/Redis'ten okunan `stratos_events`, `stratos_raw_documents`, `stratos_sources`, `stratos_source_seconds_since_success`, `stratos_ai_calls_last_hour`, `stratos_ai_latency_ms_avg_last_hour`, `stratos_review_queue`, `stratos_celery_queue_length`, `stratos_metrics_collector_up`. Etiketlerde yalnız rota şablonu ve enum değerleri var — olay metni, kullanıcı, URL yok.
- Uyarı kuralları (`infra/monitoring/alerts.yml`): API kapalı, metrik kaynağı okunamıyor, kaynak 6 saattir başarısız, YZ kuyruğu > 200, 5xx, 15 dk'da > 50 başarısız giriş. Alertmanager yapılandırılmadı (bildirim dışarı gönderilmez); uyarılar Prometheus arayüzünde görünür.
- Grafana: anonim giriş, kayıt, kullanım istatistiği, güncelleme/haber denetimi, harici anlık görüntü, eklenti yönetimi ve açılışta eklenti indirme kapalı.
- Sınır: HTTP sayaçları API süreci başınadır (tek uvicorn süreci varsayılır).

## 6. Performans

Ölçüm: ayrı `stratos_perf` veritabanında 100.000 sentetik olay (`data_origin='demo'`), ~150.000 olay-ülke bağı; yerel uvicorn → Docker PostgreSQL; her uç 5 ölçüm medyanı (`include_demo=true`).

| Uç | p50 |
|---|---|
| `/events` (sayfa 1 / sayfa 500 / `q=` / ülke) | 50–86 ms |
| `/map/countries` | 249 ms |
| `/map/relations` | 148 ms |
| `/stats/timeline` · `/stats/kpi` | 94 · 118 ms |
| `/stats/overview` · `/stats/countries` | 188 · 228 ms |
| `/countries/TR/profile` · `/relations/TR/US` | 46 · 24 ms |
| `/graph` (genel görünüm) | **680 → 248 ms** (sayım SQL'e taşındı) |
| `/verification/queue` | 60 ms |

Gerçek veriyle (160 olay) tüm uçlar < 30 ms. Bu ölçüm olay tablosu ölçeğini test eder; belge/parça/embedding hacmi (asistan araması) ayrı ölçülmedi.

## 7. Yazan akışlar için E2E yığını

Canlı yığına yazan test çalıştırılmaz. Ayrı, atılabilir yığın:

```powershell
py -3.12 scripts\e2e_stack.py            # kur/güncelle + fikstür + tüm E2E (okuma + yazma)
py -3.12 scripts\e2e_stack.py --no-tests # yalnız yığın + fikstür
py -3.12 scripts\e2e_stack.py --stop     # konteynerleri durdur (veri hacmi kalır)
```

- Compose projesi `stratos-e2e`: ayrı konteynerler ve hacimler, `STRATOS_MODE=offline`, DB `stratos_e2e`, portlar UI 8190 / API 8110 / DB 55532 / Redis 56479. Yalnız db, redis, api, frontend (worker/beat yok: tarama yapılmaz).
- Gizli değerler ilk çalıştırmada üretilip `.env.e2e`'ye yazılır (git'e girmez). Compose bunu `STRATOS_ENV_FILE=.env.e2e` ile kullanır.
- Fikstürler `backend/tests/e2e_seed.py`: gerçek boru hattı + sahte (betikli) LLM, `.test` alan adlı kaynaklar; adı `_e2e` ile bitmeyen veritabanını reddeder. Her çalıştırma yeni bir senaryo seti ekler.
- `write.spec.ts` yalnız `E2E_WRITE=1` + fikstür dosyası varken çalışır ve 8090 portuna karşı çalışmayı reddeder.

## 8. Gazeteci (konumlandırma verisi)

Konumlar yalnız yerel gazeteciden gelir; dış geocoding servisi yoktur. Dosyalar `./geodata` (konteynerde `/geodata`).

| Dosya | Kaynak | Nasıl gelir |
|---|---|---|
| `geoBoundariesCGAZ_ADM1.geojson`, `..._ADM2.geojson` (~350 + ~525 MB) | geoBoundaries CGAZ, CC BY 4.0 | `docker compose exec api python -m app.cli geodata fetch-boundaries` (SafeHttpClient, robots.txt izin veriyor) |
| `cities500.zip`, `admin1CodesASCII.txt`, `admin2Codes.txt` | GeoNames, CC BY 4.0 | **Elle** tarayıcıdan: download.geonames.org robots.txt tüm botları yasaklıyor (`Disallow: /`); Haberci bunları indirmez |

```powershell
docker compose exec api python -m app.cli geodata import --boundaries-only   # yalnız il/ilçe (GeoNames gelmeden)
docker compose exec api python -m app.cli geodata import --replace           # hepsi; ardından tüm konumlar yeniden çözülür
docker compose exec api python -m app.cli geodata geocode [--all]            # bekleyen (veya tüm) konumları çöz
docker compose exec api python -m app.cli geodata aliases                     # il/ilçe takma adlarını yeniden kur (import bunu zaten yapar)
```
- Beat `geo-geocode-pending` (10 dk) gazeteci yüklenmeden önce oluşmuş konumları çözer. Yeni olaylar boru hattında çözülür.
- Canlı yükleme (2026-12-17): 3.224 il + 48.978 ilçe + 237.836 yerleşim (1,13 M ad), `--replace` ~2 dk. Gazeteci veri paketlerine girmez (yeniden yüklenebilir referans veri).
- Künye zorunlu (CC BY): haritada ve olay sayfasında gösteriliyor.

## 9. Altlık harita (Protomaps / OpenStreetMap)

Dosyalar `./basemap` (frontend konteynerinde salt okunur `/srv/basemap`, nginx `/basemap/world.pmtiles` ve `/basemap/assets/`; başka yol 404). Yoksa haritalar yalnız sınırları gösterir.

| Dosya | Kaynak | Lisans |
|---|---|---|
| `world.pmtiles` (z0–8, ~566 MB) | build.protomaps.com günlük build, `pmtiles extract` ile | OpenStreetMap ODbL (künye haritada) |
| `assets/fonts/*` (Noto Sans), `assets/sprites/light*` (kullanılan; `dark*` eski, duruyor) | github.com/protomaps/basemaps-assets `sprites/v4` | OFL (fontlar), BSD-3 |

Kurulum / güncelleme (2026-12-17: build `20261217`, pmtiles CLI v1.31.2, SHA256 GitHub özetiyle doğrulandı; araç `./tools/pmtiles`, git dışı):
```powershell
tools\pmtiles\pmtiles.exe extract https://build.protomaps.com/<YYYYMMDD>.pmtiles basemap\world.pmtiles --maxzoom=8 --dry-run   # boyut
tools\pmtiles\pmtiles.exe extract https://build.protomaps.com/<YYYYMMDD>.pmtiles basemap\world.pmtiles --maxzoom=8
```
- Build listesi: `https://build-metadata.protomaps.dev/builds.json`. robots.txt kısıtı yok (2026-12-17 kontrol edildi).
- Bu tek seferlik operatör indirmesidir; uygulama çalışırken dışarıya istek atmaz (SafeHttpClient kuralı uygulama içi istekler içindir).
- Stil: `@protomaps/basemaps` 5.7.2 `dark` (tile sürümü 4.x ile uyumlu), dil arayüz diline göre (tr/en). Bizim katmanlar altlık etiketlerinin altına çizilir.
- Daha yüksek zoom (şehir içi) isteğe bağlı: z10 ≈ birkaç GB; bölge sınırlı (`--bbox`) çıkarım tercih edilir.

## 10. OSV-5M ülke ipucu (isteğe bağlı, profil `geoml`)
Model: OSV-5M baseline (MIT, arXiv 2404.18873) — CLIP ViT-L/14 (LAION DataComp, MIT) + 11.399 quadtree hücresi sınıflandırıcısı. Ülke doğruluğu ~%68 (yayımlanan değer).

Kurulum (bir kez):
```powershell
docker compose exec api python -m app.cli osv5m fetch          # ./geomodels/osv5m (SafeHttpClient; sha256 -> SOURCES.json)
docker compose --profile geoml build osv5m
# pickle -> safetensors, AĞSIZ ve tek kullanımlık konteynerde:
# (docker compose run --network none desteklemiyor -> düz docker run)
docker run --rm --network none --user 10001 -v ${PWD}/geomodels/osv5m:/work stratos-osv5m:dev `
  python convert.py /work/raw/pytorch_model.bin /work/serve/clip_config.json /work/serve/osv5m_cells.safetensors
docker compose exec api python -m app.cli osv5m cells          # hücre -> ülke tablosu (geoBoundaries gerekli)
# .env: OSV5M_URL=http://osv5m:8000
docker compose --profile geoml up -d osv5m; docker compose up -d api worker-ai
```
Güvenlik kararları:
- Ağırlıklar yalnız pickle (`pytorch_model.bin`) olarak yayımlanmış. Dönüştürme `torch.load(weights_only=True)` (kısıtlı unpickler: yalnız tensör/temel tipler; başka bir nesne varsa yükleme hata verir) ile, `--network none` konteynerde bir kez yapılır. Servis yalnız safetensors yükler; `raw/` servise bağlanmaz (silinmedi).
- Regresyon başlığı (hücre içinde nokta inceltme) dönüştürülmez, hiç hesaplanmaz. Servis hücre koordinatı bilmez; yalnız hücre indeksi + skor döndürür. Backend hücreleri `cell_country.json` ile ülkeye toplar; dışarıya yalnız ülke çıkar, nokta saklanmaz/dönmez.
- `osv5m` yalnız `geoml` iç ağında (`internal: true`: dışarı rota yok), host portu yok, salt okunur dosya sistemi, root olmayan kullanıcı, `HF_HUB_OFFLINE=1`.
- Reddedilen (kuvvet/atış) fotoğraflar servise hiç gönderilmez.
- `OSV5M_URL` boşsa ya da servis kapalıysa analiz ipucusuz tamamlanır.

## 11. Yedek ve sürüm geçmişi
- `backup` servisi: son yedek 24 saatten eskiyse (açılışta da) `pg_dump` alır, içeriğini denetler, `.env` içindeki `BACKUP_DIR`'e yazar. Klasör veritabanından **farklı fiziksel diskte** olmalı (canlı: `C:/HaberciYedek`; DB D: diskinde). Son 14 yedek tutulur (`BACKUP_KEEP`); eskiler yalnız yeni yedek doğrulandıktan sonra silinir.
- Git geçmişi de aynı klasöre kopyalanır: `haberci-git.tar.gz`.
- Yedekte **olmayanlar**: `.env` (şifreler, ayrı ve güvenli saklanmalı), `geodata/`, `basemap/`, `geomodels/` (yeniden indirilebilir), `mediadata` hacmi (yerel videolar; 2026-12-19'da boş).
- Durum: `docker compose ps backup` (en yeni yedek 26 saatten eskiyse `unhealthy`). Elle yedek: `docker compose exec backup bash /backup.sh once`.
- Geri yükleme (önce boş bir veritabanında deneyin; `--clean` mevcut tabloların yerine yazar):
```powershell
docker compose stop api worker worker-ai beat
docker compose exec backup sh -c 'PGPASSWORD=$POSTGRES_PASSWORD pg_restore -h db -U $POSTGRES_USER -d $POSTGRES_DB --clean --if-exists --no-owner -j 4 /backups/haberci-<zaman>.dump'
docker compose up -d
```
- Git: yerel depo `main`; `.env*`, `datapacks/`, `geodata/`, `basemap/`, `geomodels/` dışarıda. Uzak depo özel kalmalı: `evals/relevance/labels.jsonl` yayıncı metni, `docker-compose.yml` kampüs iç adresi içerir.

## 12. Geçmiş kayıtlar (`history_records`)
- DCAD: `docker compose exec api python -m app.cli history dcad`. Correlates of War koşulları: ticari olmayan kullanım, atıf, dosyayı dağıtma yok; bu yüzden dosya depoya, tablo veri paketine girmez.
- ABD bildirimleri: `docker compose exec api python -m app.cli history us-sales --from-year 2010`. Dakikada 10 istek; HTTP 429 gelirse durur, aynı komut kaldığı yerden sürer. Günlük görev yalnız son 45 güne bakar.
- Tatbikatlar: `docker compose exec api python -m app.cli history exercises` (dosyalar `histdata/tatbikat/` altında). "Multinational Military Exercises 1980–2010" aynı yılları yeniden saydığı için alınmaz.
- Harvard Dataverse'teki tatbikat verileri (CC0/CC BY) otomatik indirilmez: site `robots.txt` isteğini bot doğrulamasıyla karşılıyor. İndirme tarayıcıdan, elle.
- SIPRI: yazılı izin gelmeden veri alınmaz (ticari olmayan kullanımda sınır veri setinin %10'u). İzin yazısı taslağı: `docs/sipri-izin-yazisi.md`.

## 13. Uydu görüntüsünden konum (isteğe bağlı, profil `satloc`)
Kurulum (bir kez; yaklaşık 15 GB indirme, 1,3 GB dizin):
```powershell
docker volume create haberci_earthloc_raw; docker volume create haberci_earthloc_index
# model + 2021 arşivi (yalnız rsync ile yayımlanıyor)
docker run --rm -v haberci_earthloc_raw:/data alpine:3.20 sh -c 'apk add -q rsync; mkdir -p /data/database; B=rsync://vandaldata.polito.it/sf_xl/EarthLoc/data; rsync -t $B/best_trained_model.pt /data/ && rsync -rt $B/database/2021_09 $B/database/2021_10 $B/database/2021_11 /data/database/'
# dizin: ekran kartında yaklaşık 15 dakika (işlemcide saatler); durursa aynı komut kaldığı yerden sürer
docker build --build-arg TORCH_INDEX=https://download.pytorch.org/whl/cu126 -t haberci-satloc:index infra/satloc
docker run --rm --user 0 -v haberci_earthloc_index:/index alpine:3.20 chown 10001 /index
docker run --rm --gpus all --network none --shm-size 2g -v haberci_earthloc_raw:/raw:ro -v haberci_earthloc_index:/index haberci-satloc:index python index.py /raw /index
# .env: SATLOC_URL=http://satloc:8000
docker compose --profile satloc up -d --build satloc; docker compose up -d api worker
```
- `satloc` yalnız `geoml` iç ağında, dışarı çıkışı ve host portu yok, salt okunur. Sentinel-2 görüntüsünü `worker` indirir (`SafeHttpClient`; Copernicus verisi, AWS açık veri kaydı, anahtarsız). 300 MB'lık dosyanın yalnız bölgeyi kapsayan parçaları iner (yaklaşık 30 MB). `satscenes` hacminde son 20 bölge tutulur.
- Bir arama işlemcide yaklaşık 1-3 dakika sürer; aynı bölgedeki sonraki arama daha kısadır.
- Ağırlık dosyası `torch.load(weights_only=True)` ile açılır. SHA-256 (2026-12-21): `1a285ee3a44bbe5eca954e7d6a2e744b9a50eedf6de687d6e3b66c5c52a405b6`.
- Atıf: "Contains modified Copernicus Sentinel data" (sayfada yazar). EarthLoc kodu MIT; arşiv görüntülerinin lisansı depoda **yazmıyor**, ticari kullanımdan önce netleştirilmeli.
