# Haberci — Yol Haritası

Her aşama sonunda: testler çalıştırılır, dokümanlar ve `PROJECT_STATUS.md` güncellenir.

| Phase | Kapsam | Sürüm | Çıktı / Kabul |
|---|---|---|---|
| 1 | Proje analizi, mimari | V1 | ARCHITECTURE, ROADMAP, TASKS, CLAUDE.md |
| 2 | Docker, PostgreSQL/PostGIS/pgvector, Redis, FastAPI, Alembic, tohum veri | V1 | `docker compose up` → `/api/v1/health/ready` yeşil; tüm tablolar migration ile; temel CRUD + testler |
| 3 | Veri toplama motoru: RSS, GDELT, resmî kaynaklar; kaynak yönetimi, zamanlama, retry, rate limit, robots.txt, hata kaydı | V1 | Gerçek belgeler `raw_documents`'a düşer; entegrasyon testi |
| 4 | Ollama provider, yapılandırılmış olay çıkarımı, Pydantic doğrulama, span izleme, çeviri/özet | V1 | Belge → doğrulanmış olay kaydı; YZ çıktı testleri |
| 5 | Embedding, dedup (URL/hash/SimHash/cosine), kümeleme, bağımsızlık, çelişki, doğrulama puanı, inceleme ekranı API | V1 | Aynı olay tek kayıt; açıklanabilir puan |
| 6 | React + MapLibre + Deck.gl dashboard, filtreler, olay ayrıntısı, zaman çizelgesi, TR/EN | V1 | Kabul kriterleri: harita, filtreler, kaynak linkleri |
| 7 | Ülke profilleri, ilişkiler, analiz ekranları | V1 | Veri kökeni her istatistikte görünür |
| 8 | RAG asistanı (hibrit arama, atıf), bilgi grafiği | V2 | Tıklanabilir kaynaklı cevaplar |
| 9 | Raporlama (PDF/DOCX/XLSX/CSV/JSON/GeoJSON/HTML), bildirimler | V2 | Zamanlanmış raporlar |
| 10 | Güvenlik sertleştirme, offline mod, veri paketleri, Prometheus/Grafana, performans | V3 | Offline'da dış bağlantı yok testi |
| 11 | Test kapsamı (E2E Playwright, performans), kullanıcı dokümantasyonu | V3 | CI yeşil |

## Öncelik matrisi

| Modül | Öncelik | Sürüm |
|---|---|---|
| Açık kaynak veri toplama | Çok yüksek | V1 |
| YZ sınıflandırma | Çok yüksek | V1 |
| PostgreSQL/PostGIS | Çok yüksek | V1 |
| Harita | Çok yüksek | V1 |
| Tekrar önleme | Çok yüksek | V1 |
| Kaynak doğrulama | Çok yüksek | V1 |
| Çok dilli analiz | Yüksek | V1 |
| Ülke profilleri, zaman çizelgesi | Yüksek | V1 |
| RAG asistanı, raporlama | Yüksek | V2 |
| Neo4j, Pulsar | Orta | V2 |
| 3D harita | Orta | V3 |
| Kapalı ağ, kurumsal yetki | Yüksek | V3 |

İlk sürümde zorunlu olmayanlar: OpenSearch, Neo4j, CesiumJS, Pulsar, MinIO, GeoServer.
