# Haberci — Mimari

> Durum: Phase 1 tasarımı. Uygulanan kısımlar `PROJECT_STATUS.md` içinde işaretlidir.
> Bu belge tasarımı anlatır; burada yazan her şey henüz kodlanmış değildir.

## 1. Gereksinim analizi (özet)

| Alan | Karar |
|---|---|
| Amaç | Kamuya açık, erişim izni olan kaynaklardan stratejik gelişmeleri toplamak, YZ ile yapılandırmak, haritada göstermek |
| Kullanıcı | Analist, araştırmacı, yönetici (RBAC) |
| Donanım hedefi | 32 GB RAM, 8 GB VRAM (geliştirme makinesi: 64 GB RAM, RTX 4060 8 GB) |
| Dil | Arayüz TR (varsayılan) + EN; içerik 15 dil |
| Çalışma profili | `online` / `offline` (kapalı ağ) |
| Veri ayrımı | Her belge ve olayda `data_origin` (`real`, `demo`, `manual`, `imported`). Demo veri varsayılan sorgularda **hariç**. |
| YZ güvenliği | LLM çıktısı Pydantic ile doğrulanır; kaynakta olmayan alan `null`; her çıkarım belge + karakter aralığı (span) ile izlenebilir; kaynak metin güvenilmeyen veri olarak işlenir. |

## 2. Üst düzey mimari

Yaklaşım: **modüler monolit + ayrı işçi süreçleri**. Tek Python kod tabanı (`backend/app`), modüller arası sınırlar
Clean Architecture katmanlarıyla korunur. Aynı imaj dört süreç olarak çalışır: `api`, `worker`, `worker-ai`, `beat`.
Bu, 8 GB VRAM'li tek makinede gereksiz servis yükü olmadan bağımsız ölçeklemeye izin verir (worker sayısı artırılabilir).

```mermaid
flowchart LR
  subgraph Client
    UI[React + MapLibre + Deck.gl]
  end
  subgraph Edge
    NGINX[Nginx]
  end
  subgraph Backend[backend imajı]
    API[FastAPI api<br/>REST + WebSocket]
    W[Celery worker<br/>queues: ingest, default]
    WA[Celery worker-ai<br/>queue: ai, concurrency 1]
    B[Celery beat<br/>zamanlayıcı]
  end
  subgraph Data
    PG[(PostgreSQL 16<br/>PostGIS + pgvector + FTS)]
    R[(Redis<br/>broker / cache / pubsub)]
  end
  subgraph AI
    OLL[Ollama<br/>qwen2.5:7b / qwen3:8b / bge-m3]
    EXT[OpenAI / Anthropic<br/>opsiyonel, online mod]
  end
  SRC[(Açık kaynaklar<br/>GDELT, RSS, resmî siteler)]

  UI --> NGINX --> API
  API <--> PG
  API <--> R
  B --> R --> W
  W <--> PG
  W --> SRC
  R --> WA
  WA <--> PG
  WA --> OLL
  WA -.-> EXT
  WA -- olay yayını --> R -- pubsub --> API -- WebSocket --> UI
```

### Süreçler / servisler (docker-compose)

| Servis | Profil | Görev |
|---|---|---|
| `db` | core | PostgreSQL 16 + PostGIS 3.5 + pgvector (custom image `infra/db/Dockerfile`) |
| `redis` | core | Celery broker, sonuç backend, cache, rate limit sayaçları, WebSocket pubsub |
| `api` | core | FastAPI (uvicorn). Alembic migration'ı başlangıçta çalıştırır |
| `worker` | core | Celery worker (ingest, default kuyrukları) |
| `worker-ai` | core | Celery worker, yalnız `ai` kuyruğu, concurrency `AI_CONCURRENCY` (vars. 1: tek GPU) — bkz. AI_PIPELINE.md |
| `beat` | core | Celery Beat — kaynak tarama zamanlaması DB'deki `sources.fetch_interval_minutes` değerinden okunur |
| `frontend` | ui | Vite build + Nginx, 127.0.0.1:8090, `/api` aynı origin proxy, CSP (Phase 6 ✅) |
| `ollama` | ollama | Opsiyonel container. Varsayılan: host'taki Ollama (`host.docker.internal:11434`) |
| `prometheus`, `grafana` | monitoring | Phase 10 |
| OpenSearch, Neo4j, MinIO, Pulsar, GeoServer | — | İlk sürümde **yok** (V2/V3, ihtiyaç doğunca) |

### Servis iletişimi

| Yol | Protokol | Not |
|---|---|---|
| UI → API | HTTPS REST (`/api/v1`) + WebSocket (`/api/v1/ws`) | JWT (access + refresh) |
| API → Worker | Celery görevi (Redis broker) | Manuel tarama tetikleme, yeniden işleme |
| Beat → Worker | Celery görevi | Periyodik tarama, rapor üretimi |
| Worker → API/UI | Redis pubsub `stratos:events` → API WS yayını | Yeni/ güncellenmiş olay bildirimi |
| Worker → LLM | HTTP (Ollama `/api/chat`, OpenAI-compatible) | Provider arayüzü arkasında |
| Worker → Kaynaklar | HTTP(S) — sadece `SafeHttpClient` | robots.txt, rate limit, SSRF koruması, offline modda kapalı |

## 3. Katmanlar (Clean Architecture)

```mermaid
flowchart TB
  API[api/  — FastAPI router, request/response şemaları]
  SVC[services/ — use case'ler: ingest, pipeline, dedup, verification]
  DOM[domain/ — enum'lar, değer nesneleri, saf kurallar: scoring, URL normalizasyonu, SimHash]
  PORTS[ports — Protocol arayüzleri: LLMProvider, Connector, Repository]
  INFRA[infrastructure/ — SQLAlchemy modelleri, repository impl., Ollama/OpenAI client, HTTP client]
  API --> SVC --> DOM
  SVC --> PORTS
  INFRA -. implements .-> PORTS
  INFRA --> DOM
```

Kural: `domain/` hiçbir framework import etmez. `services/` sadece port arayüzlerine bağımlıdır. Bağımlılık enjeksiyonu FastAPI `Depends` ve Celery görev fabrikaları üzerinden.

## 4. Dizin yapısı

```
osint/
├─ docker-compose.yml          # core servisler (+ profiller: ui, ollama, monitoring)
├─ .env.example
├─ infra/
│  ├─ db/Dockerfile            # postgis + pgvector
│  ├─ db/init/01-extensions.sql
│  └─ nginx/                   # Phase 6
├─ backend/
│  ├─ Dockerfile
│  ├─ pyproject.toml / requirements*.txt
│  ├─ alembic.ini, alembic/versions/
│  ├─ app/
│  │  ├─ main.py               # FastAPI app factory
│  │  ├─ core/                 # config, logging, security, i18n
│  │  ├─ domain/               # enums, saf iş kuralları
│  │  ├─ db/                   # engine, session, base
│  │  ├─ models/               # SQLAlchemy ORM (tablo başına modül grubu)
│  │  ├─ schemas/              # Pydantic API şemaları
│  │  ├─ api/v1/               # router'lar
│  │  ├─ services/             # use case'ler
│  │  ├─ connectors/           # GDELT, RSS, resmî kaynaklar (Phase 3)
│  │  ├─ ai/                   # provider'lar, promptlar, çıkarım şemaları (Phase 4)
│  │  └─ workers/              # celery_app, görevler
│  ├─ seeds/                   # kategori, ülke, kaynak tohum verileri
│  └─ tests/                   # unit / integration / api
├─ frontend/                   # Phase 6 (React + Vite)
└─ docs (kök .md dosyaları)
```

## 5. Veri tabanı ER diyagramı

Tam alan listesi: `DATABASE_SCHEMA.md`. Özet ilişkiler:

```mermaid
erDiagram
  users }o--o{ roles : user_roles
  roles }o--o{ permissions : role_permissions
  users ||--o| user_preferences : has
  users ||--o{ saved_filters : owns
  users ||--o{ notifications : receives
  users ||--o{ reports : creates
  users ||--o{ audit_logs : performs

  regions ||--o{ countries : contains
  countries ||--o{ organizations : based_in

  categories ||--o{ subcategories : has
  sources ||--o{ source_fetch_logs : logs
  sources ||--o{ raw_documents : produces
  raw_documents ||--o| processed_documents : processed_into
  processed_documents ||--o{ translations : has
  processed_documents ||--o{ ai_processing_logs : traced_by

  categories ||--o{ events : classifies
  subcategories ||--o{ events : classifies
  events ||--o{ event_sources : cited_by
  processed_documents ||--o{ event_sources : supports
  events ||--o{ event_countries : involves
  countries ||--o{ event_countries : ""
  events ||--o{ event_organizations : involves
  organizations ||--o{ event_organizations : ""
  events ||--o{ event_locations : located_at
  events ||--o{ event_relationships : from_to
  events ||--o{ event_claims : asserts
  processed_documents ||--o{ event_claims : evidence_span
  events ||--o| event_embeddings : embedded
  events ||--o{ verification_records : verified_by
  events ||--o{ contradictions : has
  event_claims ||--o{ contradictions : claim_a_b
  ai_models ||--o{ ai_processing_logs : used_by
  geo_admin_areas ||--o{ event_locations : admin1_admin2
  geo_admin_areas ||--o{ geo_admin_areas : parent
  geo_admin_areas ||--o{ geo_admin_area_names : aka
  geo_places ||--o{ geo_place_names : aka
  geo_admin_areas ||--o{ geo_places : contains
```

Gazeteci (referans veri, veri paketine girmez): `geo_admin_areas` (geoBoundaries CGAZ ADM1/ADM2, MULTIPOLYGON + `label_point`),
`geo_admin_area_names` (GeoNames il/ilçe adları, iki yönlü çoğunlukla bağlı), `geo_places` (GeoNames cities500, nokta),
`geo_place_names` (tüm adlar normalize). `event_locations`: `role`, `geocode_status`, `geocode_note`, `admin1_id`, `admin2_id`,
`precision` ∈ unknown/global/region/country/admin1/admin2/city/point. Kuvvet konumu (`force_position`) hiç yazılmaz.

Veri kökeni zinciri (lineage): `sources → raw_documents → processed_documents → (event_claims, event_sources) → events`.
Her `event_claims` satırı `processed_document_id + span_start + span_end + quote` taşır → her çıkarım metin bölümüne izlenebilir.

İndeksler: `event_locations.geom` GiST; `events.search_tsv` / `processed_documents.search_tsv` GIN (`simple` + `turkish`/`english` konfig.);
`event_embeddings.embedding` HNSW (`vector_cosine_ops`); `raw_documents.url_normalized`, `content_hash` unique; `simhash` btree.

## 6. API endpoint listesi (v1)

Tümü `/api/v1` altında. Liste endpoint'leri: `?page&page_size&sort&order` + modül filtreleri. OpenAPI: `/docs`, `/openapi.json`.

| Modül | Endpoint'ler | Phase |
|---|---|---|
| health | `GET /health` (liveness), `GET /health/ready` (db, redis, ollama, migration) | 2 |
| auth | `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me` | 2 (temel) / 10 |
| users | CRUD, rol atama | 10 |
| categories | `GET /categories` (ağaç), `POST/PATCH /categories/{id}`, `POST/PATCH /categories/{id}/subcategories`, aktif/pasif | 2 |
| countries | `GET /countries`, `GET /countries/{iso2}`, `GET /countries/{iso2}/profile`, `GET /countries/compare` | 2 / 7 |
| organizations | `GET /organizations`, `GET /organizations/{id}` | 5 |
| sources | `GET/POST /sources`, `PATCH /sources/{id}`, `POST /sources/{id}/fetch`, `GET /sources/{id}/logs` | 2 / 3 |
| documents | `GET /documents`, `GET /documents/{id}` (orijinal, çeviri, özet), `POST /documents/upload` | 3 |
| events | `GET /events` (tarih, kategori, ülke, kaynak, doğrulama, durum, bbox, demo filtresi), `GET /events/{id}`, `PATCH /events/{id}` (inceleme), `GET /events/{id}/verification`, `POST /events/{id}/merge`, `POST /events/{id}/split`, `POST /events/{id}/recompute`, `GET /events/{id}/history` | 2 / 5 ✅ |
| search | `GET /search?q=` (FTS + vektör hibrit) | 5 / 8 |
| map | `GET /map/boundaries.geojson` (Natural Earth, ETag), `GET /map/countries` (ülke toplamları), `GET /map/relations` (birlikte geçme), `GET /stats/timeline`, `GET /stats/kpi`; hepsi `EventFilters` ile; son N gün çatışmaları harita katmanında gizli. `GET /map/locations` (olay yeri noktaları = yerleşim koordinatı), `GET /map/areas?level=1\|2` (il/ilçe yoğunluğu) | 6 ✅ / konum A1 ✅ |
| safety | `GET /safety/danger`, `GET /safety/search`, `GET /safety/areas/{id}`, `/safety/watch-zones` CRUD — il/ilçe düzeyi; kuvvet konumu ve yakın tarihli çatışma noktası yok | A2 ✅ |
| analysis | `GET /countries/{iso2}/profile`, `GET /relations/{a}/{b}`, `GET /stats/countries`, `GET /stats/overview` (hepsi `provenance` döner), `POST /countries/indicators/refresh` | 7 ✅ |
| assistant | `GET /search` (hibrit pasaj araması), `POST /assistant/queries` (202, asenkron), `GET /assistant/queries[/{id}]` | 8 ✅ |
| graph | `GET /graph?center=country:XX|org:<id>|event:<id>`, `GET /organizations?q=` | 8 ✅ |
| reports | `POST/GET /reports`, `GET /reports/{id}/download?format=`, `/report-schedules` CRUD — içerik donmuş anlık görüntü, biçimler indirmede üretilir | 9 ✅ |
| notifications | `/notifications`, `/saved-filters` CRUD (abonelik), `GET /notifications/channels` (yalnız in_app) | 9 ✅ |
| timeline | `GET /timeline?bucket=day|week|month` | 7 |
| relationships | `GET /relationships?country=`, ülke-ülke ilişki matrisi | 7 |
| analytics | dağılımlar, karşılaştırmalar, KPI | 7 |
| verification | `GET /verification/queue`, `GET /verification/candidates`, `POST /verification/candidates/{id}/accept\|reject`, `PATCH /contradictions/{id}`; inceleme onayı `PATCH /events/{id}`; ayrıntı: VERIFICATION.md | 5 ✅ |
| contradictions | `GET /contradictions`, `PATCH /contradictions/{id}` | 5 |
| ai | `GET/PATCH /ai/providers`, `POST /ai/assistant/chat`, `GET /ai/logs`, değerlendirme veri seti | 4 / 8 |
| reports | `POST /reports`, `GET /reports/{id}/export?format=` | 9 |
| notifications | abonelikler, liste, okundu | 9 |
| settings | `GET/PATCH /settings` (dedup eşikleri, mod, vb.) | 2 / 5 |
| ws | `WS /ws` (olay akışı) | 6 |

## 7. YZ veri işleme pipeline'ı

```mermaid
flowchart LR
  A[Connector<br/>RSS / GDELT / REST] --> B[raw_documents<br/>url normalize + hash]
  B --> C{Tekrar mı?<br/>URL / content hash}
  C -- evet --> X[atla + log]
  C -- hayır --> D[Temizle<br/>HTML → metin]
  D --> E[Dil tespiti]
  E --> F[Kapsam/ilgililik<br/>LLM sınıflandırma]
  F -- ilgisiz --> Y[processed: irrelevant]
  F -- ilgili --> G[Yapılandırılmış çıkarım<br/>LLM JSON → Pydantic]
  G --> H[Span doğrulama<br/>alıntı metinde var mı?]
  H --> I[Varlık normalizasyonu<br/>ülke ISO, kurum sözlüğü]
  I --> J[Embedding<br/>bge-m3]
  J --> K[Olay eşleştirme<br/>SimHash + cosine + tarih + ülke + kategori]
  K -- mevcut olay --> L[event_sources ekle]
  K -- yeni --> M[events oluştur]
  L & M --> N[Bağımsızlık + çelişki analizi]
  N --> O[Doğrulama puanı<br/>açıklanabilir kriterler]
  O --> P[TR/EN özet + çeviri]
  P --> Q[Redis pubsub → WS → harita]
```

Halüsinasyon kontrolleri:
1. LLM'e sabit sistem promptu; kaynak metin `<document>` sınırları içinde **veri** olarak verilir, içindeki talimatlar yok sayılır. Araç çağırma yetkisi yok.
2. Çıktı Pydantic şemasıyla doğrulanır; geçersizse hata mesajıyla en fazla N (varsayılan 2) kez yeniden denenir, sonra `failed` olarak loglanır.
3. Her alan için `evidence` (kaynak alıntısı) zorunlu; alıntı normalize edilmiş kaynak metinde bulunamazsa alan `null` yapılır ve `ai_processing_logs` içine `unsupported` olarak yazılır.
4. Ülke adları ISO-3166 sözlüğüyle eşlenir; eşlenemeyen ad kayda alınmaz (serbest metin olarak saklanır).
5. Tarih: `event_date` sadece metinde açık tarih/ifade varsa; aksi halde `null` (yayın tarihi ayrı alanda).

## 8. Frontend sayfa ve bileşen mimarisi (Phase 6+)

```
src/
├─ app/            # router, providers (QueryClient, i18n, theme)
├─ pages/          # 24 sayfa — her biri lazy route
├─ features/
│  ├─ map/         # MapView (MapLibre), DeckLayers (Arc, Heatmap, Scatter/Cluster), Legend, LayerManager
│  ├─ filters/     # FilterPanel, DateRange, CategoryTree, CountrySelect, VerificationFilter  (Zustand store)
│  ├─ events/      # EventList, EventDetail, SourceList, VerificationBadge, ScoreBreakdown
│  ├─ timeline/    # TimelineChart (ECharts), brush → filtre store
│  ├─ kpi/         # KpiBar
│  ├─ countries/   # CountryProfile, CompareView
│  ├─ admin/       # Sources, Categories, AI models, Settings, Users
│  └─ assistant/   # Chat, CitationLink
├─ shared/         # ui (shadcn), api client (TanStack Query hooks), i18n (tr, en)
```

Phase 6 uygulaması: MapLibre 6 (Deck.gl eklenmedi), altlık = kendi sınır verimiz (dış karo/font yok → offline + gizlilik), ECharts zaman çizelgesi, Tailwind 4 (shadcn yerine sade bileşenler). Erişim belirteci bellekte, yenileme belirteci sessionStorage'da.
Senkronizasyon: tek Zustand `filterStore` → TanStack Query anahtarları → harita, liste, zaman çizelgesi aynı filtreyi okur.
Dashboard: `react-resizable-panels` ile sol / harita (~%60) / sağ / alt paneller.

Sayfalar: Dashboard, Küresel Harita, Savunma Anlaşmaları, Askerî Tatbikatlar, Savunma Sanayii, Tarihsel Çatışma, Diplomatik Gelişmeler,
Ülke Profilleri, Ülkeler Arası İlişkiler, Haber Merkezi, Zaman Çizelgesi, Kaynak Yönetimi, Doğrulama Merkezi, Çelişkili Haberler,
YZ Asistanı, Bilgi Grafiği, Analiz ve İstatistik, Rapor Merkezi, Bildirim Merkezi, Arşiv, YZ Model Yönetimi, Sistem Sağlığı,
Kullanıcı ve Yetki Yönetimi, Sistem Ayarları. Kategori sayfaları aynı `CategoryPage` bileşeninin parametreli örnekleridir.

## 9. Bağımlılıklar ve sürümler

Gerçek kurulu sürümler `backend/requirements.lock.txt` içinde sabitlenir.

| Katman | Paket | Hedef |
|---|---|---|
| Runtime | Python | 3.12 |
| API | fastapi, uvicorn[standard], pydantic 2, pydantic-settings | güncel kararlı |
| DB | SQLAlchemy 2.0, psycopg 3, alembic, geoalchemy2, pgvector | güncel kararlı |
| Kuyruk | celery 5, redis | güncel kararlı |
| HTTP | httpx | güncel kararlı |
| Ingest | feedparser, trafilatura, langdetect/lingua | Phase 3 |
| YZ | ollama HTTP API (httpx), openai/anthropic SDK (opsiyonel) | Phase 4 |
| Auth | pyjwt, argon2-cffi | Phase 2/10 |
| Test | pytest, pytest-asyncio, httpx | — |
| DB imajı | postgis/postgis:16-3.5 + postgresql-16-pgvector | — |
| Redis | redis:7-alpine | — |
| Frontend | react 18/19, vite, typescript, tailwind, shadcn/ui, @tanstack/react-query, zustand, maplibre-gl, deck.gl, echarts, lucide-react, i18next | Phase 6 |
| LLM | qwen2.5:7b (Q4_K_M, varsayılan), qwen3:8b, llama3.1:8b (fallback) | host'ta kurulu |
| Embedding | bge-m3 (Ollama, 1024 boyut) | `ollama pull bge-m3` gerekli |

## 10. MVP kapsamı (V1 kabul kriterleri)

Dahil: Docker Compose; PostGIS bağlantısı; GDELT + RSS bağlayıcısı; gerçek belge toplama; Ollama ile sınıflandırma ve yapılandırılmış olay;
ülke/bölge seviyesinde harita; kaynak bağlantıları; tekrar birleştirme; tarih + kategori filtreleri; TR arayüz; demo/gerçek ayrımı; temel testler.

Hariç (V1 sonrası): RAG asistanı, otomatik raporlama, Neo4j bilgi grafiği, Pulsar, 3D harita, tam kapalı ağ paketleri, kurumsal yetkilendirme.

## 11. Çalışma profilleri

`STRATOS_MODE=online|offline`. Offline'da `SafeHttpClient` dış ağ isteklerini reddeder (sadece allowlist: yerel Ollama, yerel tile sunucusu),
harici LLM provider'ları devre dışı, beat tarama görevleri kapalı; veri `data packages` (imzalı/hash'li arşiv) ile içe aktarılır (Phase 10).
