# Task Breakdown — Phase 1 PoC

> Sebelum mulai: baca `PRD.md`, `system_architecture.md`, `db_design.md`, `API_contract.md`, `rule.md` (lihat `rule.md` §0). Task di bawah diurutkan sesuai dependency, bukan prioritas.

## 1. Data Pipeline

- [x] `core/constants.py` — konstanta cost/comfort/accessibility per mode (`rule.md` §3), radius transfer (400m), kecepatan jalan kaki (5 km/h).
- [x] `data/graph_builder.py`:
  - [x] Parse `dataset/network_data_correct_bidirectional.json` → `Stop`, `Route` objects.
  - [x] Parse `dataset/traffic_30days/*.csv`, hitung rata-rata `travel_time_min` per `(corridor, from_stop, to_stop)`, normalisasi nama corridor (strip `"Angkot "` prefix).
  - [x] Parse `dataset/lrt/jadwal.csv` — durasi one-way rata-rata dialokasikan proporsional per jarak edge (bukan name-matching per stasiun, lihat `rule.md` §3).
  - [x] Gabungkan jadi `Edge` objects lengkap (`time_minutes`, `cost_rp`, `comfort_level`, `accessibility_level`, `mode`).
  - [x] Generate transfer edges (haversine ≤ 400m, lintas route berbeda) — `rule.md` §4.
  - [x] Unit test: fixture kecil (mis. 4 stop sintetis dari 2 corridor) memverifikasi transfer edge muncul benar & tidak muncul kalau > radius.
  - [x] Smoke-test terhadap dataset riil: 402 stop, 1516 edge (782 transit termasuk edge balik dari `add_missing_reverse_edges` + 734 transfer), build() < 1 detik.

## 2. Database Layer

- [x] `db/models.py` — `RouteModel`, `StopModel`, `EdgeModel`, `RecommendationHistoryModel` (sesuai `db_design.md`; `JSON` generik bukan `JSONB` — testable via SQLite, lihat `db_design.md` §1).
- [x] `db/loader.py` — baca dari DB → domain objects `core/`.
- [x] `data/seed.py` — idempotent seeder (cek `stops` kosong → jalankan `graph_builder` → bulk insert). Smoke-tested terhadap dataset riil penuh via SQLite.

## 3. Core Algorithm

- [x] `core/dijkstra.py` — `DijkstraRouteSearch` (`find_shortest_path`, `find_k_shortest_paths`) sesuai prompt §3. 14 test.
  - [x] Test: direct route, single transfer, multi-transfer, disconnected node (return None, no crash), self-loop (origin==destination), weight calculation manual-verify, isolated-stop-with-no-edges (bug ditemukan via code review, sudah fix).
- [x] `core/mnl.py` — `MultinomialLogitModel` (`calculate_utility`, `calculate_probabilities` dengan max-trick, `get_recommended_mode`) sesuai prompt §4. 9 test.
  - [x] Test: probabilitas sum = 1.0 ±0.001, range [0,1], sign consistency, validasi input (`ValueError` bukan `KeyError` mentah — `rule.md` §6).
  - [x] **2 bug spesifikasi ditemukan & diperbaiki**: normalisasi cost appendix salah (`rule.md` §5), dan formula MNL literal membuat model degenerate (tidak merespons input sama sekali) — diperbaiki dengan atribut per-moda.
- [x] `core/integration.py` — `TransportIntegrationSystem.get_recommendations()` (kombinasi scoring, ranking) sesuai prompt §5. 5 test.
  - [x] Test: no-route case, score = efficiency × confidence (verified via independent route.weight computation).

## 4. API

- [x] `api/main.py` — FastAPI app, startup hook load graph dari DB ke memory (lifespan).
- [x] Endpoint `GET /health`, `GET /routes`, `GET /stops`, `GET /recommendations` sesuai `API_contract.md`.
- [x] Simpan tiap request ke `recommendation_history`.
- [x] Integration test (`TestClient` + SQLite sementara, tanpa perlu Docker): golden-path + no-route (200, status:error) + invalid stop_id (400) + history persisted. 7 test.

## 5. CLI (demo offline, sesuai prompt asli)

- [x] `cli/main.py` — bangun graph langsung dari `graph_builder` (tanpa DB), jalankan 3 test query, cetak format sesuai prompt §7 "Display Format for Results". Diverifikasi jalan end-to-end terhadap dataset riil.
- [x] Tentukan 3 OD pair riil pengganti contoh fiktif prompt (`rule.md` §1), pola:
  1. Long-distance, multi-transfer: Feeder Koridor 3 → Teman Bus Koridor 2 (78.5 menit, 6 transfer).
  2. Mixed-mode dengan transfer: Feeder Koridor 1 → LRT Pasar Cinde (32.6 menit, 2 transfer, lewat transfer edge Asrama Haji).
  3. Short direct: 2 stop bertetangga di Feeder Koridor 1 (0.8 menit, 0 transfer).

## 6. Docker

- [x] `Dockerfile` (single image, dipakai `seeder` & `api` dengan command berbeda).
- [x] `docker-compose.yml` — service `postgres`, `seeder` (`depends_on: postgres healthy`), `api` (`depends_on: seeder completed_successfully`) — `system_architecture.md` §5. Sintaks divalidasi via `docker compose config`.
- [x] Verifikasi live: `docker compose up --build -d` dari nol → seeder isi 402 stop/1157 edge ke Postgres beneran → API langsung bisa dipanggil. `/health`, `/routes`, `/recommendations` (200 success, 200 no-route, 400 invalid stop) semua diverifikasi via `curl` terhadap container hidup.

## 7. Documentation & Validation

- [ ] README.md — cara jalanin (`docker compose up`, contoh `curl` ke `/recommendations`, cara jalanin CLI & test).
- [x] Jalankan seluruh test suite (`pytest`) — hijau semua sebelum dianggap selesai. **57/57 passed.**
- [x] Cross-check kriteria sukses di `PRD.md` §5: sistem jalan tanpa error di graph riil 402-node ✓, 3 test query representatif ✓, Dijkstra & MNL tervalidasi manual ✓, edge case tertangani ✓, latency `/recommendations` live ~12ms (target <500ms) ✓, `docker compose up` satu perintah dari nol ✓.

## 8. GUI

- [x] `core/integration.py` — `Recommendation.path` exposes the stop_id sequence for drawing routes.
- [x] `api/main.py` — CORS enabled; `GET /geocode` proxies Nominatim server-side, snaps to nearest stop.
- [x] `web/` — Leaflet map, stop markers, place-name search, route polylines + ranked results panel.
- [x] `docker-compose.yml` — `web` service (nginx) serving `web/` on `:8080`.
- [x] Live verification: `docker compose up --build` → GUI reachable at `http://localhost:8080`, search a real Palembang place name, click a stop, request a route, confirm polylines + results render.
