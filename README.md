# Haberci — AI-Powered Global Strategic Analysis Platform

Kamuya açık ve erişim izni olan kaynaklardan stratejik gelişmeleri toplayan, yerel LLM ile yapılandıran ve haritada gösteren analiz platformu.

> Durum: erken geliştirme (Phase 2). Gerçek durum için `PROJECT_STATUS.md`.

## Hızlı başlangıç
```powershell
copy .env.example .env      # şifre ve JWT_SECRET değerlerini değiştirin
docker compose up -d --build
curl http://localhost:8010/api/v1/health/ready
# OpenAPI: http://localhost:8010/docs
# Web arayüzü: http://127.0.0.1:8090  (kullanıcı: BOOTSTRAP_ADMIN_EMAIL / parola .env içinde)
```
LLM: host'ta Ollama (`OLLAMA_BASE_URL=http://host.docker.internal:11434`), varsayılan `qwen2.5:7b`; embedding için `ollama pull bge-m3`.

## Yerel geliştirme / test
```powershell
cd backend
py -3.12 -m venv .venv; .\.venv\Scripts\pip install -r requirements-dev.txt
docker compose up -d db redis
.\.venv\Scripts\alembic upgrade head
.\.venv\Scripts\python -m seeds.run
.\.venv\Scripts\python -m pytest -q          # unit + integration (stratos_test DB)
.\.venv\Scripts\ruff check app seeds tests
```

## E2E, performans, CI
```powershell
docker compose up -d --build                       # E2E çalışan yığına karşı koşar
cd frontend; npm ci; npm run e2e                   # Playwright, sistemdeki Chrome (indirme yok)
py -3.12 backend\perf\bench.py                     # uç gecikme bütçeleri
powershell -ExecutionPolicy Bypass -File scripts\ci.ps1 [-Audit]   # hepsi + bağımlılık taraması
```
E2E/benchmark kimlik bilgisi: `E2E_EMAIL` / `E2E_PASSWORD`, yoksa `.env` içindeki `BOOTSTRAP_ADMIN_*`.

## Dokümanlar
**Kullanıcı:** docs/KULLANIM_KILAVUZU.md · **İşletim:** OPERATIONS.md · ARCHITECTURE.md · ROADMAP.md · TASKS.md · PROJECT_STATUS.md · CLAUDE.md · CHANGELOG.md
