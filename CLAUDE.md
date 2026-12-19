# CLAUDE.md — Haberci çalışma kuralları

Yeni oturumda önce oku: `PROJECT_STATUS.md` → `TASKS.md` → `ARCHITECTURE.md` (+ ilgili: `SOURCE_INTEGRATION.md`, `AI_PIPELINE.md`, `VERIFICATION.md`, `OPERATIONS.md`).

## Proje
Haberci: kamuya açık kaynaklardan stratejik gelişmeleri toplayan, YZ ile yapılandıran, haritada gösteren analiz platformu.
Backend `backend/` (FastAPI, SQLAlchemy 2, Alembic, Celery), DB PostgreSQL16+PostGIS+pgvector, Redis, LLM: host'taki Ollama.



## Komutlar (Windows, repo kökü `D:\osint`)
```powershell
docker compose up -d --build            # db, redis, api, worker, worker-ai, beat
docker compose ps
curl http://localhost:8000/api/v1/health/ready
docker compose exec api alembic upgrade head
docker compose exec api python -m seeds.run   # kategori + ülke tohumları (idempotent)
docker compose --profile monitoring up -d     # + Prometheus :9091, Grafana :3001
docker compose exec api python -m app.cli security-check
docker compose exec api python -m app.cli datapack export|import /datapacks/x.tar.gz [--dry-run]

# yerel test (backend/.venv, py -3.12)
cd backend; .\.venv\Scripts\python -m pytest -q
# DB testleri docker db'yi kullanır: TEST_DATABASE_URL (.env.example)

# frontend (Node 24): http://127.0.0.1:8090 (compose) | dev: npm run dev → :5173, /api → :8010
cd frontend; npm ci; npm test; npm run build
cd frontend; npm run e2e                        # Playwright, çalışan yığına karşı (salt okuma)
py -3.12 scripts\e2e_stack.py                    # ayrı stratos-e2e yığını + yazan akış E2E (canlıya yazmaz)
powershell -ExecutionPolicy Bypass -File scripts\ci.ps1 [-Audit] [-SkipE2E]
```

## Kod kuralları
- Katmanlar: `domain` (saf) ← `services` ← `api`; `models`/infra port arayüzlerini uygular. `domain` framework import etmez.
- Yeni tablo → `app/models` + Alembic revision (autogenerate sonrası elle gözden geçir) + `DATABASE_SCHEMA.md`.
- Yeni endpoint → `app/api/v1/<modul>.py`, `router.py`'ye ekle, integration testi; yeni sayfa → `frontend/e2e` testi; yavaş olabilecek uç → `backend/perf/bench.py` bütçesi.
- E2E canlı veriye yazmaz; kimlik bilgisi koda yazılmaz (`E2E_EMAIL`/`E2E_PASSWORD` veya `.env`).
- Enum değerleri `app/domain/enums.py` tek kaynak.
- UI metinleri i18n anahtarlı; varsayılan `tr`.
- Her aşama sonunda: testler, `TASKS.md`, `PROJECT_STATUS.md`, `CHANGELOG.md` güncelle.
- Dış HTTP yalnız `app/ingest/http.py::SafeHttpClient`; LLM yalnız `app/ai/providers.py` üzerinden.
- Otomatik eşleştirme insan kararını (split_from / related) asla ezmez; eşik değişikliğinde canlı örneklerle gerekçe yaz (VERIFICATION.md).
- Frontend: dış origin'e istek yok (karo, font, CDN eklenmez; CSP bunu zorlar). Dış linkler yalnız `shared/url.ts::safeHref` ile. Kaynak metni HTML olarak basılmaz.
- Prompt/şema değişikliğinde `app/ai/schemas.py::PROMPT_VERSION` artır.
- Bot filtrelerini/erişim kontrollerini aşma (UA/TLS taklidi yok).
- Yeni açık (auth'suz) uç ekleme; katalog okumaları `CatalogReader`, diğerleri izin ister. Offline'da süreç içi ağ koruması (`app/core/netguard.py`) aktif — yeni iç servis adı gerekiyorsa `OFFLINE_ALLOWED_HOSTS`.
- Veri paketi tablo listesi `app/services/datapack.py::TABLES`; yeni tablo kişisel veri içeriyorsa listeye ekleme.
- Türkçe metin dosyalarını PowerShell Add-Content/Set-Content ile yazma (kodlama bozuluyor); Edit/Write veya Python kullan.
