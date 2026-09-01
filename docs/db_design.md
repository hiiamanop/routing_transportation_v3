# DB Design — Postgres Schema

Postgres is used as (1) persistent store for the graph built by the seeder, and (2) log of API requests (`recommendation_history`). It is **not** queried per-Dijkstra-step — the API loads the whole graph into memory once at startup and runs Dijkstra/MNL in Python, exactly like the original PoC spec assumes. This keeps the schema simple: no need for recursive CTEs or graph extensions.

## 1. Tables

### `routes`
One row per corridor (11 rows: 8 Feeder, 2 Teman Bus, 1 LRT).

| Column | Type | Notes |
|---|---|---|
| `id` | serial PK | |
| `name` | text unique | e.g. `"Feeder Koridor 1"`, `"LRT Sumsel"` |
| `mode` | text (`LRT` \| `Angkot` \| `BRT`) | derived from name prefix (see `rule.md` §2) |

### `stops`
One row per node (402 rows from dataset + none added — transfer edges connect existing stops, they don't add new stops).

| Column | Type | Notes |
|---|---|---|
| `id` | serial PK | internal id |
| `external_stop_id` | text unique | original `stop_id` from dataset, e.g. `"Feeder_Koridor_1_1"` |
| `name` | text | e.g. `"Talang Kelapa ATS (Up Point)"` |
| `route_id` | FK → `routes.id` | |
| `lat` | double precision | |
| `lon` | double precision | |

### `edges`
Transit edges from dataset (423 rows in `network_data_correct_bidirectional.json`, expanded to 782 by `data/graph_builder.py::add_missing_reverse_edges` — see `rule.md` §1) + generated transfer edges.

| Column | Type | Notes |
|---|---|---|
| `id` | serial PK | |
| `from_stop_id` | FK → `stops.id` | |
| `to_stop_id` | FK → `stops.id` | |
| `edge_type` | text (`transit` \| `transfer`) | `transfer` = auto-generated walking edge |
| `route_id` | FK → `routes.id`, nullable | null for `transfer` edges (not tied to one corridor) |
| `mode` | text | `LRT` / `Angkot` / `BRT` / `Walking` |
| `distance_km` | double precision | |
| `time_minutes` | double precision | from `traffic_30days`/`jadwal.csv` average (transit) or walking-speed estimate (transfer) |
| `cost_rp` | double precision | constant per mode (0 for `Walking`) |
| `comfort_level` | double precision | constant per mode (1–5) |
| `accessibility_level` | double precision | constant per mode (1–5) |

Index: `(from_stop_id)`, `(to_stop_id)` — used only by the seeder/loader to reconstruct the adjacency list, not by request-time queries.

### `recommendation_history`
Append-only log, one row per API request.

| Column | Type | Notes |
|---|---|---|
| `id` | bigserial PK | |
| `origin_stop_id` | FK → `stops.id` | |
| `destination_stop_id` | FK → `stops.id` | |
| `k` | int | requested number of alternatives |
| `weights` | json | `{w_time, w_cost, w_transfer}` used for this request — `w_comfort`/`w_accessibility` are accepted by `/recommendations` but not yet logged here (see `api/main.py` TODO above the `_persist_history` call) |
| `response` | json | full list of `Recommendation` objects returned (see `API_contract.md`) |
| `requested_at` | timestamptz default now() | |

`response` is stored as a single JSON blob rather than normalized child tables — deliberate PoC simplification (ponytail: one JSON column now, normalize into a `recommendation_items` table only if per-recommendation querying/analytics becomes a real need in Phase 2). Generic `sqlalchemy.JSON` (not `JSONB`) is used deliberately so `db/models.py` can be unit-tested against an in-memory SQLite engine without a live Postgres/Docker — swap to `postgresql.JSONB` in Phase 2 if indexed JSON queries are needed.

## 2. Seeding

`data/seed.py`:
1. `SELECT count(*) FROM stops` — if > 0, exit (idempotent, safe to re-run the `seeder` container).
2. Otherwise: call `graph_builder.build()` → get lists of `Stop`/`Edge`/`Route` domain objects.
3. Bulk-insert `routes`, then `stops`, then `edges` in a single transaction.

No migration framework (Alembic) for Phase 1 — schema is created via `Base.metadata.create_all()` on seeder startup. Add Alembic in Phase 2 once the schema needs to evolve under real data.

## 3. Why Postgres (not SQLite)

Docker Compose already runs a `postgres` service for the seeder/API split (Opsi B), and Phase 2's design (prompt §9) already targets PostgreSQL + PostGIS for `recommendation_history`/`user_feedback`. Using Postgres now avoids a storage-engine migration later. PostGIS itself is not enabled in Phase 1 (no spatial queries at request time — see §1 note), can be added in Phase 2 if proximity queries move server-side.
