# Sistem Informasi Integrasi Antar Moda Transportasi Palembang (Phase 1 PoC)

Lihat `docs/` untuk dokumen lengkap: `PRD.md`, `system_architecture.md`, `db_design.md`, `API_contract.md`, `rule.md`, `task.md`.

## Menjalankan via Docker (cara utama)

```bash
docker compose up --build
```

Perintah ini otomatis: start Postgres → jalankan seeder (parse `dataset/`, isi DB, sekali jalan) → start API di `http://localhost:8000`. Idempotent — aman dijalankan ulang (seeder skip kalau DB sudah terisi).

Contoh panggilan API:

```bash
curl http://localhost:8000/health
curl http://localhost:8000/routes
curl "http://localhost:8000/stops?route=Feeder%20Koridor%201"
curl "http://localhost:8000/recommendations?origin=Feeder_Koridor_1_1&destination=LRT_Sumsel_9&k=3"
```

Buka GUI peta pencarian rute di browser: `http://localhost:8080`

Matikan & bersihkan:

```bash
docker compose down -v
```

## Menjalankan tanpa Docker (dev lokal)

```bash
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

**Demo CLI offline** (3 test query, tanpa DB sama sekali):

```bash
python -m cli.main
```

**Test suite** (juga tanpa DB/Docker — semua pakai SQLite in-memory atau fixture):

```bash
pytest tests/ -v
```

**Jalankan API lokal** (butuh Postgres — bisa pakai `docker compose up postgres` saja lalu jalankan seeder & API di host):

```bash
export DATABASE_URL=postgresql+psycopg2://transport:transport@localhost:5432/transport
python -m data.seed
uvicorn api.main:app --reload
```

## Struktur

```
core/       algoritma murni (Dijkstra, MNL, integration) — tanpa dependency DB/API
data/       pipeline dataset/ -> graph, dan seeder DB
db/         skema SQLAlchemy + loader
api/        FastAPI service
cli/        demo offline (prompt asli §7)
tests/      cermin struktur di atas
```
