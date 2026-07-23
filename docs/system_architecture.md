# System Architecture — Palembang Multimodal Transport PoC

## 1. Overview

```
                     ┌─────────────────────────────┐
                     │  dataset/ (CSV/JSON, source) │
                     └──────────────┬──────────────┘
                                    │ read once
                                    ▼
                     ┌─────────────────────────────┐
                     │   seeder (run-once job)      │
                     │   data/graph_builder.py      │
                     │   data/seed.py                │
                     └──────────────┬──────────────┘
                                    │ writes
                                    ▼
                     ┌─────────────────────────────┐
                     │   Postgres                    │
                     │   stops / routes / edges /    │
                     │   recommendation_history       │
                     └──────────────┬──────────────┘
                                    │ reads at startup (snapshot into memory)
                                    ▼
┌───────────┐        ┌─────────────────────────────┐
│  CLI       │──────▶│   core/ (pure Python)         │
│ cli/main.py│        │   dijkstra.py / mnl.py /      │
└───────────┘        │   integration.py              │
                     └──────────────┬──────────────┘
                                    │ used by
                                    ▼
                     ┌─────────────────────────────┐
                     │   api/main.py (FastAPI)       │
                     │   GET /stops /routes           │
                     │   GET /recommendations         │
                     │   GET /geocode                 │
                     └──────────────┬──────────────┘
                                    │ CORS + REST
                                    ▼
                     ┌─────────────────────────────┐
                     │   web/ (nginx, static files)  │
                     │   Leaflet + OSM basemap       │
                     └─────────────────────────────┘
```

`core/` has zero dependency on FastAPI/SQLAlchemy — it only knows about `Stop`, `Edge`, `Route`, `Recommendation` dataclasses. Both `cli/main.py` and `api/main.py` build a graph and call into `core/`. This keeps the algorithm testable in isolation (matches prompt §12 requirement: unit tests without DB/Docker).

## 2. Components

| Component | Responsibility | Depends on |
|---|---|---|
| `data/graph_builder.py` | Parse `dataset/`: build stops/edges from `network_data_correct_bidirectional.json`, compute `time_minutes` from `traffic_30days/` (Feeder, Teman Bus) and `lrt/jadwal.csv` (LRT), assign `cost_rp`/`comfort_level`/`accessibility_level` constants per mode, generate transfer edges by geo-distance. | dataset files only |
| `data/seed.py` | Idempotent: if `stops` table empty, run `graph_builder` and bulk-insert into Postgres. Entry point for the `seeder` container. | `graph_builder`, DB |
| `core/dijkstra.py` | `DijkstraRouteSearch`: `build_graph`, `find_shortest_path`, `find_k_shortest_paths`, weight function (prompt §3). | none (pure Python) |
| `core/mnl.py` | `MultinomialLogitModel`: `calculate_utility`, `calculate_probabilities` (softmax w/ max-trick), `get_recommended_mode` (prompt §4). | none |
| `core/integration.py` | `TransportIntegrationSystem.get_recommendations()`: orchestrates Dijkstra + MNL + combined scoring (prompt §5). | `dijkstra.py`, `mnl.py` |
| `db/models.py` | SQLAlchemy models: `Route`, `Stop`, `Edge`, `RecommendationHistory`. | Postgres |
| `db/loader.py` | Reads DB rows → in-memory `Stop`/`Edge` objects consumed by `core/`. Used by the API at startup. | `db/models.py` |
| `api/main.py` | FastAPI app. Loads graph from DB once at startup (module-level singleton), exposes endpoints, writes to `recommendation_history` per request. | `db/loader.py`, `core/integration.py` |
| `cli/main.py` | Runs the 3 test queries directly against `core/` (reads DB or, for a fully offline demo, calls `graph_builder` directly) — mirrors the original PoC spec's `main.py`. | `core/integration.py`, `data/graph_builder.py` |
| `web/` | Static Leaflet GUI: map of all stops, place-name search (via `/geocode`), draws `/recommendations` results as polylines. No build step. | `nginx:alpine`, calls `api/main.py` over CORS |

## 3. Data Flow

1. **Seed (once, manual):** operator runs `docker compose run --rm seeder`. `graph_builder` parses dataset → `seed.py` writes to Postgres.
2. **API startup:** `api/main.py` loads all stops/edges from Postgres into memory (small graph, ~400 nodes/~500 edges — trivial to hold in RAM), builds one `TransportIntegrationSystem` instance, reused across requests.
3. **Request:** client calls `GET /recommendations?origin=...&destination=...&k=3`. API validates stop IDs exist, calls `TransportIntegrationSystem.get_recommendations()`, persists the response row to `recommendation_history`, returns JSON.
4. **CLI demo:** `python -m cli.main` runs independently of the API/DB for quick algorithm verification (builds graph directly from dataset via `graph_builder`, no Postgres needed) — this preserves the "offline system" demo mode described in the original prompt.

## 4. Tech Stack

- Python 3.11 (project targets 3.8+ per prompt; 3.11 chosen for the Docker image — no 3.8-only feature is used, so this is a safe pin)
- FastAPI + Uvicorn (API)
- SQLAlchemy 2.x (DB layer, no ORM magic beyond simple models)
- Postgres 16 (via Docker)
- pytest (testing)
- Docker + Docker Compose

## 5. Docker Layout (Opsi B — seeder terpisah)

Single `Dockerfile`, three `docker-compose.yml` services differing only by command:

```yaml
services:
  postgres:
    image: postgres:16
    environment: [POSTGRES_DB, POSTGRES_USER, POSTGRES_PASSWORD]
    healthcheck: pg_isready
    volumes: [pgdata:/var/lib/postgresql/data]

  seeder:
    build: .
    command: python -m data.seed
    depends_on:
      postgres: {condition: service_healthy}
    volumes: ["./dataset:/app/dataset:ro"]
    restart: "no"

  api:
    build: .
    command: uvicorn api.main:app --host 0.0.0.0 --port 8000
    depends_on:
      postgres: {condition: service_healthy}
      seeder: {condition: service_completed_successfully}
    ports: ["8000:8000"]

  web:
    image: nginx:alpine
    volumes: ["./web:/usr/share/nginx/html:ro"]
    ports: ["8080:80"]
    depends_on: [api]
```

Operator flow: `docker compose up postgres seeder` (waits for seeder to finish) → `docker compose up api`. Or simply `docker compose up` since `api`'s `depends_on: seeder: service_completed_successfully` makes Compose run the seeder first automatically on a single `up`.

## 6. Testing Strategy

- **Unit (no DB/Docker):** `core/dijkstra.py`, `core/mnl.py`, `core/integration.py` — covers prompt §7 test cases (direct route, single transfer, multi-transfer, disconnected nodes, self-loop, weight calculation, probability sum).
- **Data pipeline tests:** `data/graph_builder.py` — verify transfer-edge generation with synthetic coordinates, verify traffic-time averaging with a small fixture CSV.
- **Integration (needs Docker):** spin up Postgres via `docker compose`, run `seed.py`, hit API endpoints with `httpx`/`TestClient`, verify `recommendation_history` rows are written.

## 7. Non-Goals (explicitly not built)

- No real-time data ingestion.
- No horizontal scaling / load balancing config — single API instance is enough for a PoC demo.
- No auth layer.
