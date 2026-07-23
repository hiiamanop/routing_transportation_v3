# Design: Route-Search GUI

**Date**: 2026-07-24
**Status**: Approved

## Purpose

Add a browser-based map GUI on top of the existing FastAPI PoC (Dijkstra + MNL, 402 real Palembang stops) so a user can pick an origin and destination on a map — or type a place name — and see ranked route recommendations drawn on the map, without touching `curl`. Read `docs/rule.md` §0 before implementing (governance: re-read all docs/ before starting any task).

## Non-goals

- No new routing/MNL logic — this is a presentation layer over the existing `/recommendations`, `/stops`, `/routes` endpoints.
- No user accounts, no saved trips, no offline map tiles.
- No JS build tooling (React/Vite) — plain HTML/CSS/JS only.
- No client-side calls to Nominatim — all OSM geocoding goes through a backend proxy.

## Architecture

A new static frontend (`web/`) served by its own `nginx:alpine` Docker service, calling the existing `api` service over HTTP from the browser. One new backend endpoint (`GET /geocode`) is added to `api/main.py` to proxy OSM Nominatim search server-side and snap results to a real stop_id.

```
Browser (Leaflet + OSM tiles)
   │  GET /stops, /routes                (existing)
   │  GET /geocode?q=...                 (new, proxied to Nominatim)
   │  GET /recommendations?origin=&dest= (existing)
   ▼
web (nginx:alpine, static files)  ── talks to ──▶  api (FastAPI, existing + /geocode)
                                                        │
                                                        ▼ httpx
                                              nominatim.openstreetmap.org
```

## Components

### `web/` (new)

- `web/index.html` — page shell: Leaflet map div, origin/destination search inputs, results side panel.
- `web/app.js` — vanilla JS:
  - Init Leaflet map centered on Palembang (`-2.9761, 104.7754`), OSM tile layer as basemap.
  - `GET /stops` on load → plot all 402 stops as markers, colored by mode (LRT/Angkot/Teman Bus), clickable to set as origin/destination.
  - Search inputs call `GET /geocode?q=...`; result sets origin/destination to the returned `stop_id` and pans/highlights that marker.
  - "Cari Rute" button calls `GET /recommendations?origin=&destination=&k=3`, draws each returned route's stop-to-stop path as a polyline (ranked routes get distinct colors), and renders a side-panel list: time, cost, transfers, MNL mode probabilities per recommendation.
  - Inline error states: no geocode match, no route found, `/geocode` proxy failure — shown as a dismissible message in the side panel, never a blank screen or uncaught JS error.
- `web/style.css` — minimal layout (map fills viewport, side panel overlay).

No JS framework, no bundler — served as-is by nginx.

### `api/main.py` (modified)

New endpoint:

```python
@app.get("/geocode")
def geocode(request: Request, q: str):
    ...
```

- Calls `https://nominatim.openstreetmap.org/search` via `httpx`, params `{"q": f"{q}, Palembang, Indonesia", "format": "json", "limit": 1}`, with a `User-Agent` header identifying this PoC (required by Nominatim's usage policy — anonymous/default User-Agents get blocked).
- On a result: compute haversine distance from the geocoded lat/lon to every stop in `request.app.state.stops`, return the nearest one as `{"stop_id": ..., "name": ..., "distance_km": ...}`.
- On no result from Nominatim: `200` with `{"stop_id": null}` (not an error — "place not found" is an expected, common case, not a server fault).
- On Nominatim request failure/timeout: `502` with a clear `detail` message.

The haversine helper (`data/graph_builder.haversine_km`) is reused as-is (already public, already unit-tested) — imported into `api/main.py`, not duplicated.

### `docker-compose.yml` (modified)

New `web` service:

```yaml
web:
  image: nginx:alpine
  volumes:
    - ./web:/usr/share/nginx/html:ro
  ports:
    - "8080:80"
  depends_on:
    - api
```

`api`'s CORS: since the browser now calls `api` from `http://localhost:8080` (a different origin than `http://localhost:8000`), `api/main.py` needs `CORSMiddleware` allowing `http://localhost:8080` (and `*` is acceptable for this PoC — no auth/cookies involved).

## Data Flow (happy path)

1. Page loads → `GET /stops` → markers plotted.
2. User types "Pasar 16 Ilir" in origin box → `GET /geocode?q=Pasar+16+Ilir` → nearest stop_id resolved, marker highlighted.
3. User clicks a destination marker directly (no geocoding needed — already a stop_id).
4. User clicks "Cari Rute" → `GET /recommendations?origin=X&destination=Y&k=3` (existing, unchanged) → response drawn as up to 3 colored polylines + ranked side-panel cards.

## Error Handling

| Case | Behavior |
|---|---|
| Geocode: no match | `200 {"stop_id": null}`, frontend shows "Tempat tidak ditemukan, coba klik langsung di peta." |
| Geocode: Nominatim timeout/down | `502`, frontend shows "Layanan pencarian tempat sedang bermasalah, coba klik langsung di peta." |
| Recommendations: no route (existing) | Unchanged — `200 {"status": "error", ...}`, frontend shows "Tidak ada rute tersedia." |
| Recommendations: invalid stop_id (existing) | Unchanged — `400`, shouldn't happen via GUI since origin/destination always come from `/stops` or `/geocode`, but frontend still handles it defensively. |

## Testing

- `tests/api/test_geocode.py`: stub the `httpx` call (`monkeypatch` on the client/function used inside `geocode()`, no real network in tests) with fixture Nominatim JSON responses; assert nearest-stop snapping against known fixture stop coordinates (reuse the same 3-stop fixture pattern already in `tests/api/test_main.py`); cover no-match and upstream-failure cases.
- `web/`: no JS test framework (YAGNI for a PoC) — manual smoke test via the `run` skill after implementation: load the page, search a real place, click a stop, request a route, confirm polylines + side panel render.
- Existing 58 tests must stay green; this is additive only.

## Docs to update

- `docs/API_contract.md` — add `GET /geocode` spec.
- `docs/system_architecture.md` — add `web` service to the component/Docker diagram.
- `docs/task.md` — add a new `## 8. GUI` section with checklist items.
- `README.md` — add GUI access instructions (`http://localhost:8080` after `docker compose up`).
