# Route-Search GUI Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a Leaflet + OSM map GUI that lets a user pick an origin/destination (by clicking a stop marker or typing a place name resolved via a backend `/geocode` proxy) and see ranked route recommendations drawn on the map.

**Architecture:** A new static `web/` frontend (vanilla HTML/CSS/JS, no build step) served by a new `nginx:alpine` Docker service, calling the existing `api` service. `api/main.py` gains CORS support and a new `GET /geocode` endpoint that proxies OSM Nominatim server-side and snaps results to the nearest real stop. `core/integration.py`'s `Recommendation` gains a `path` field (list of stop_ids) so the frontend can draw each route as a polyline — this wasn't in the original API contract and is a prerequisite discovered while planning, not scope creep: without it the frontend has no way to draw a route.

**Tech Stack:** Leaflet.js 1.9.4 (CDN), OpenStreetMap tiles, OSM Nominatim (geocoding), `httpx` (already a dependency, used server-side), `nginx:alpine` (new Docker service), FastAPI `CORSMiddleware`.

## Global Constraints

- Read `docs/rule.md` §0 before starting: docs in `docs/` are the source of truth, update them in the same commit as the code that changes their assumptions.
- Existing 58 tests must stay green throughout — this work is additive, never regress prior behavior.
- No JS build tooling (React/Vite/webpack) — plain HTML/CSS/JS only, per approved spec.
- No client-side calls to Nominatim — all geocoding goes through the backend `/geocode` proxy (Nominatim usage policy + avoids CORS/rate-limit issues from many browser origins).
- Nominatim requests must set a descriptive `User-Agent` header (Nominatim blocks default/anonymous User-Agents) — do not include any personal email address in source code.
- Reuse `data/graph_builder.haversine_km` for distance calculations — do not duplicate the haversine formula.
- `CORSMiddleware` with `allow_origins=["*"]` is acceptable for this PoC (no auth/cookies involved).
- Every new non-trivial function needs a test that fails if the logic breaks (`docs/rule.md` §7) — strict TDD (red → green) for every step below.
- Spec reference: `docs/superpowers/specs/2026-07-24-route-search-gui-design.md`.

---

### Task 1: Expose route path on `Recommendation`

**Files:**
- Modify: `core/integration.py`
- Test: `tests/core/test_integration.py`

**Interfaces:**
- Consumes: `Route.path: List[str]` (already exists, `core/dijkstra.py:27`).
- Produces: `Recommendation.path: List[str]` — the ordered stop_ids from origin to destination. Task 4 (frontend) uses this field via the `/recommendations` JSON response (`vars(rec)` in `api/main.py` already serializes all dataclass fields, no API layer change needed).

- [ ] **Step 1: Write the failing test**

Add to `tests/core/test_integration.py`:

```python
def test_recommendation_includes_stop_path():
    edges = [
        make_edge("A", "B", "LRT", 8),
        make_edge("B", "C", "LRT", 10),
    ]
    system = TransportIntegrationSystem(edges)

    rec = system.get_recommendations("A", "C", k=1)[0]

    assert rec.path == ["A", "B", "C"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/core/test_integration.py::test_recommendation_includes_stop_path -v`
Expected: FAIL with `AttributeError: 'Recommendation' object has no attribute 'path'`

- [ ] **Step 3: Add the field and wire it through**

In `core/integration.py`, add `path: List[str]` to the `Recommendation` dataclass (after `destination`, before `total_time` — matches the order fields are set below):

```python
@dataclass
class Recommendation:
    """Final ranked output combining a Dijkstra route with MNL mode-choice."""

    ranking: int
    route_id: str
    origin: str
    destination: str
    path: List[str]
    total_time: float
    total_cost: float
    transfers: int
    mode_sequence: List[str]
    comfort_level: float
    accessibility: float
    recommended_mode: str
    mode_probabilities: Dict[str, float]
    confidence: float
    score: float
```

In `get_recommendations`, add `path=route.path,` to the `Recommendation(...)` construction (after `destination=destination,`):

```python
            Recommendation(
                ranking=rank,
                route_id=f"R{rank}",
                origin=origin,
                destination=destination,
                path=route.path,
                total_time=route.total_time,
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/core/test_integration.py -v`
Expected: all tests PASS (including the new one)

- [ ] **Step 5: Run the full suite to confirm no regression**

Run: `python -m pytest tests/ -v`
Expected: 59 passed (58 existing + 1 new)

- [ ] **Step 6: Commit**

```bash
git add core/integration.py tests/core/test_integration.py
git commit -m "feat: expose stop path on Recommendation for GUI polylines"
```

---

### Task 2: Add CORS support to the API

**Files:**
- Modify: `api/main.py`
- Test: `tests/api/test_main.py`

**Interfaces:**
- Produces: every response from `api/main.py` includes `Access-Control-Allow-Origin: *` when the request has an `Origin` header. Task 4's `web/app.js` relies on this to call the API cross-origin from `http://localhost:8080`.

- [ ] **Step 1: Write the failing test**

Add to `tests/api/test_main.py`:

```python
def test_cors_header_present_for_cross_origin_request(client):
    test_client, _ = client
    response = test_client.get("/health", headers={"Origin": "http://localhost:8080"})

    assert response.headers.get("access-control-allow-origin") == "*"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `python -m pytest tests/api/test_main.py::test_cors_header_present_for_cross_origin_request -v`
Expected: FAIL — `assert None == "*"` (no CORS header present)

- [ ] **Step 3: Add CORSMiddleware**

In `api/main.py`, add the import next to the other `fastapi` import and register the middleware right after `app = FastAPI(...)`:

```python
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
```

```python
app = FastAPI(title="Palembang Multimodal Transport PoC", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `python -m pytest tests/api/test_main.py -v`
Expected: all tests PASS

- [ ] **Step 5: Commit**

```bash
git add api/main.py tests/api/test_main.py
git commit -m "feat: add CORS support so the GUI can call the API cross-origin"
```

---

### Task 3: Extract shared API test fixture into `conftest.py`

**Files:**
- Create: `tests/api/conftest.py`
- Modify: `tests/api/test_main.py`

**Interfaces:**
- Produces: a pytest fixture `client(tmp_path, monkeypatch)` yielding `(test_client, engine)`, auto-discovered by pytest for every test file in `tests/api/` (no import needed). Task 5's `tests/api/test_geocode.py` consumes this fixture.

This task is a pure refactor (move code, no behavior change) needed before Task 5 can reuse the fixture without duplicating it (`docs/rule.md` §6: no duplicated logic).

- [ ] **Step 1: Create `tests/api/conftest.py`**

```python
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.dijkstra import Edge
from core.models import Stop
from data.seed import seed
from db.models import Base


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    database_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", database_url)

    engine = create_engine(database_url)
    Base.metadata.create_all(engine)

    stops = [
        Stop(stop_id="Feeder_Koridor_1_1", name="A", lat=-2.9, lon=104.7, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="Feeder_Koridor_1_2", name="B", lat=-2.91, lon=104.7, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="LRT_Sumsel_1", name="C", lat=-3.5, lon=105.5, mode="LRT", route="LRT Sumsel"),
    ]
    edges = [
        Edge(
            from_stop="Feeder_Koridor_1_1",
            to_stop="Feeder_Koridor_1_2",
            mode="Angkot",
            route="Feeder Koridor 1",
            distance_km=1.0,
            time_minutes=5.0,
            cost_rp=5000,
            comfort_level=2.5,
            accessibility_level=2.8,
        )
    ]
    with Session(engine) as session:
        seed(session, stops, edges)

    from fastapi.testclient import TestClient
    from api.main import app

    with TestClient(app) as test_client:
        yield test_client, engine
```

- [ ] **Step 2: Remove the now-duplicated fixture and unused imports from `tests/api/test_main.py`**

Replace the top of `tests/api/test_main.py` (everything from the top through the end of the `client` fixture, i.e. current lines 1-46) with:

```python
from sqlalchemy.orm import Session

from db.models import RecommendationHistoryModel
```

Leave every `def test_...` function below unchanged — pytest picks up the `client` fixture from `conftest.py` automatically since it's in the same directory.

- [ ] **Step 3: Run the full API test suite to confirm the refactor didn't break anything**

Run: `python -m pytest tests/api/ -v`
Expected: all tests PASS (same count as before this task)

- [ ] **Step 4: Commit**

```bash
git add tests/api/conftest.py tests/api/test_main.py
git commit -m "refactor: extract shared API test fixture into conftest.py"
```

---

### Task 4: Add `GET /geocode` endpoint

**Files:**
- Modify: `api/main.py`
- Test: `tests/api/test_geocode.py` (new)

**Interfaces:**
- Consumes: `data/graph_builder.haversine_km(lat1, lon1, lat2, lon2) -> float` (existing, `data/graph_builder.py:110`); `request.app.state.stops: List[Stop]` (existing, set in `lifespan`).
- Produces: `GET /geocode?q=<text>` → `200 {"stop_id": str, "name": str, "distance_km": float}` on match, `200 {"stop_id": null}` on no match, `502 {"detail": str}` on upstream failure. Also produces `_geocode_via_nominatim(query: str) -> Optional[dict]` as a module-level function in `api/main.py`, monkeypatchable by tests. Task 6's `web/app.js` calls this endpoint.

- [ ] **Step 1: Write the failing tests**

Create `tests/api/test_geocode.py`:

```python
import httpx

import api.main


def test_geocode_returns_nearest_stop(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(api.main, "_geocode_via_nominatim", lambda query: {"lat": "-2.9", "lon": "104.7"})

    response = test_client.get("/geocode", params={"q": "Talang Kelapa"})

    assert response.status_code == 200
    body = response.json()
    assert body["stop_id"] == "Feeder_Koridor_1_1"
    assert body["distance_km"] == 0.0


def test_geocode_no_match_returns_null_stop_id(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(api.main, "_geocode_via_nominatim", lambda query: None)

    response = test_client.get("/geocode", params={"q": "nonexistent place xyzzy"})

    assert response.status_code == 200
    assert response.json() == {"stop_id": None}


def test_geocode_upstream_failure_returns_502(client, monkeypatch):
    test_client, _ = client

    def boom(query):
        raise httpx.HTTPError("boom")

    monkeypatch.setattr(api.main, "_geocode_via_nominatim", boom)

    response = test_client.get("/geocode", params={"q": "Talang Kelapa"})

    assert response.status_code == 502
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/api/test_geocode.py -v`
Expected: FAIL — `404` (no `/geocode` route exists yet) on all three, and `AttributeError: module 'api.main' has no attribute '_geocode_via_nominatim'` on the monkeypatch calls.

- [ ] **Step 3: Implement the endpoint**

In `api/main.py`, add imports (extend the existing `typing` import, add `httpx`, add the `Stop`/`haversine_km` imports):

```python
import logging
import os
from contextlib import asynccontextmanager
from typing import List, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.dijkstra import Edge
from core.integration import TransportIntegrationSystem
from core.models import Stop
from data.graph_builder import haversine_km
from db.loader import load_graph
from db.models import RecommendationHistoryModel, RouteModel, StopModel
```

Add constants and helper functions after `logger = logging.getLogger(__name__)`:

```python
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_USER_AGENT = "PalembangTransportPoC/1.0 (TKT-3 research PoC, Universitas Sriwijaya)"


def _geocode_via_nominatim(query: str) -> Optional[dict]:
    response = httpx.get(
        NOMINATIM_URL,
        params={"q": f"{query}, Palembang, Indonesia", "format": "json", "limit": 1},
        headers={"User-Agent": NOMINATIM_USER_AGENT},
        timeout=5.0,
    )
    response.raise_for_status()
    results = response.json()
    return results[0] if results else None


def _nearest_stop(lat: float, lon: float, stops: List[Stop]) -> Stop:
    return min(stops, key=lambda stop: haversine_km(lat, lon, stop.lat, stop.lon))
```

Add the endpoint after `list_stops`:

```python
@app.get("/geocode")
def geocode(request: Request, q: str):
    try:
        result = _geocode_via_nominatim(q)
    except httpx.HTTPError:
        raise HTTPException(status_code=502, detail="Geocoding service unavailable")

    if result is None:
        return {"stop_id": None}

    lat, lon = float(result["lat"]), float(result["lon"])
    nearest = _nearest_stop(lat, lon, request.app.state.stops)

    return {
        "stop_id": nearest.stop_id,
        "name": nearest.name,
        "distance_km": round(haversine_km(lat, lon, nearest.lat, nearest.lon), 3),
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/api/test_geocode.py -v`
Expected: all 3 PASS

- [ ] **Step 5: Run the full suite to confirm no regression**

Run: `python -m pytest tests/ -v`
Expected: 63 passed (59 from Task 1 + 1 CORS test + 3 geocode tests)

- [ ] **Step 6: Commit**

```bash
git add api/main.py tests/api/test_geocode.py
git commit -m "feat: add GET /geocode endpoint proxying OSM Nominatim"
```

---

### Task 5: Build the `web/` static frontend

**Files:**
- Create: `web/index.html`
- Create: `web/style.css`
- Create: `web/app.js`

**Interfaces:**
- Consumes: `GET /stops` → `[{stop_id, name, route, mode, lat, lon}]` (existing); `GET /geocode?q=` → `{stop_id, name, distance_km}` or `{stop_id: null}` (Task 4); `GET /recommendations?origin=&destination=&k=` → `{status, recommendations: [{ranking, path, mode_sequence, total_time, total_cost, transfers, recommended_mode, confidence, ...}]}` (existing + Task 1's `path` field).
- Produces: a page at `web/index.html` served by the `web` Docker service (Task 6), hardcoded to call the API at `http://localhost:8000` (single-host PoC deployment — no env var indirection needed).

No automated test for this task (no JS test framework, per the approved spec — YAGNI for a PoC). Verified via the live Docker check in Task 7.

- [ ] **Step 1: Write `web/index.html`**

```html
<!DOCTYPE html>
<html lang="id">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Peta Rute Transportasi Palembang</title>
  <link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css" />
  <link rel="stylesheet" href="style.css" />
</head>
<body>
  <div id="map"></div>
  <div id="panel">
    <h1>Cari Rute</h1>
    <div class="field">
      <input id="origin-input" type="text" placeholder="Titik asal (atau klik di peta)" />
      <button id="origin-search">Cari</button>
    </div>
    <div class="field">
      <input id="destination-input" type="text" placeholder="Titik tujuan (atau klik di peta)" />
      <button id="destination-search">Cari</button>
    </div>
    <button id="search-route" class="primary">Cari Rute</button>
    <div id="message" class="hidden"></div>
    <div id="results"></div>
  </div>
  <script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
  <script src="app.js"></script>
</body>
</html>
```

- [ ] **Step 2: Write `web/style.css`**

```css
* {
  box-sizing: border-box;
  font-family: system-ui, sans-serif;
}

html, body {
  margin: 0;
  height: 100%;
}

#map {
  position: absolute;
  inset: 0;
}

#panel {
  position: absolute;
  top: 12px;
  left: 12px;
  z-index: 1000;
  width: 320px;
  max-height: calc(100% - 24px);
  overflow-y: auto;
  background: white;
  border-radius: 8px;
  box-shadow: 0 2px 8px rgba(0, 0, 0, 0.2);
  padding: 16px;
}

#panel h1 {
  font-size: 18px;
  margin: 0 0 12px;
}

.field {
  display: flex;
  gap: 6px;
  margin-bottom: 8px;
}

.field input {
  flex: 1;
  padding: 6px;
}

button {
  padding: 6px 10px;
  cursor: pointer;
}

button.primary {
  width: 100%;
  background: #2563eb;
  color: white;
  border: none;
  border-radius: 4px;
  padding: 8px;
  margin-bottom: 12px;
}

#message {
  background: #fef2f2;
  color: #991b1b;
  padding: 8px;
  border-radius: 4px;
  margin-bottom: 12px;
}

#message.hidden {
  display: none;
}

.result-card {
  border-left: 4px solid #999;
  padding: 8px 10px;
  margin-bottom: 8px;
  background: #f8fafc;
  font-size: 13px;
}
```

- [ ] **Step 3: Write `web/app.js`**

```js
// ponytail: API_BASE hardcoded for single-host PoC deployment (web:8080 -> api:8000);
// add an env-driven config if this ever needs to run against multiple API hosts.
const API_BASE = "http://localhost:8000";
const PALEMBANG_CENTER = [-2.9761, 104.7754];

const MODE_COLORS = { LRT: "#2563eb", Angkot: "#16a34a", BRT: "#ea580c" };
const ROUTE_COLORS = ["#dc2626", "#7c3aed", "#0891b2"];

const map = L.map("map").setView(PALEMBANG_CENTER, 12);
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  attribution: "&copy; OpenStreetMap contributors",
  maxZoom: 19,
}).addTo(map);

let stopsById = {};
let originId = null;
let destinationId = null;
let routeLayers = [];

function markerColor(mode) {
  return MODE_COLORS[mode] || "#6b7280";
}

function showMessage(text) {
  const el = document.getElementById("message");
  el.textContent = text;
  el.classList.remove("hidden");
}

function clearMessage() {
  document.getElementById("message").classList.add("hidden");
}

async function loadStops() {
  const response = await fetch(`${API_BASE}/stops`);
  const stops = await response.json();
  stops.forEach((stop) => {
    stopsById[stop.stop_id] = stop;
    const marker = L.circleMarker([stop.lat, stop.lon], {
      radius: 5,
      color: markerColor(stop.mode),
      fillColor: markerColor(stop.mode),
      fillOpacity: 0.8,
    }).addTo(map);
    marker.bindTooltip(`${stop.name} (${stop.mode})`);
    marker.on("click", () => selectStop(stop.stop_id));
  });
}

function selectStop(stopId) {
  if (!originId || (originId && destinationId)) {
    originId = stopId;
    destinationId = null;
    document.getElementById("origin-input").value = stopsById[stopId].name;
    document.getElementById("destination-input").value = "";
  } else {
    destinationId = stopId;
    document.getElementById("destination-input").value = stopsById[stopId].name;
  }
}

async function geocode(query, targetField) {
  clearMessage();
  const response = await fetch(`${API_BASE}/geocode?q=${encodeURIComponent(query)}`);
  if (!response.ok) {
    showMessage("Layanan pencarian tempat sedang bermasalah, coba klik langsung di peta.");
    return;
  }
  const result = await response.json();
  if (!result.stop_id) {
    showMessage("Tempat tidak ditemukan, coba klik langsung di peta.");
    return;
  }
  if (targetField === "origin") {
    originId = result.stop_id;
  } else {
    destinationId = result.stop_id;
  }
  const stop = stopsById[result.stop_id];
  map.panTo([stop.lat, stop.lon]);
}

function clearRoutes() {
  routeLayers.forEach((layer) => map.removeLayer(layer));
  routeLayers = [];
  document.getElementById("results").innerHTML = "";
}

function drawRoute(path, color) {
  const latlngs = path.map((stopId) => {
    const stop = stopsById[stopId];
    return [stop.lat, stop.lon];
  });
  const polyline = L.polyline(latlngs, { color, weight: 4 }).addTo(map);
  routeLayers.push(polyline);
}

function renderResults(recommendations) {
  const container = document.getElementById("results");
  container.innerHTML = "";
  recommendations.forEach((rec, index) => {
    const card = document.createElement("div");
    card.className = "result-card";
    card.style.borderLeftColor = ROUTE_COLORS[index % ROUTE_COLORS.length];
    card.innerHTML = `
      <strong>Rute #${rec.ranking}</strong> (${rec.mode_sequence.join(" &rarr; ")})<br>
      Waktu: ${rec.total_time.toFixed(1)} menit &middot;
      Biaya: Rp${rec.total_cost.toLocaleString("id-ID")} &middot;
      Transfer: ${rec.transfers}<br>
      Moda direkomendasikan: ${rec.recommended_mode} (${(rec.confidence * 100).toFixed(0)}%)
    `;
    container.appendChild(card);
  });
}

async function searchRoute() {
  clearMessage();
  if (!originId || !destinationId) {
    showMessage("Pilih titik asal dan tujuan terlebih dahulu.");
    return;
  }
  clearRoutes();

  const url = `${API_BASE}/recommendations?origin=${encodeURIComponent(originId)}&destination=${encodeURIComponent(destinationId)}&k=3`;
  const response = await fetch(url);
  const body = await response.json();

  if (body.status !== "success" || body.recommendations.length === 0) {
    showMessage("Tidak ada rute tersedia.");
    return;
  }

  body.recommendations.forEach((rec, index) => {
    drawRoute(rec.path, ROUTE_COLORS[index % ROUTE_COLORS.length]);
  });
  renderResults(body.recommendations);
}

document.getElementById("origin-search").addEventListener("click", () => {
  const query = document.getElementById("origin-input").value.trim();
  if (query) geocode(query, "origin");
});
document.getElementById("destination-search").addEventListener("click", () => {
  const query = document.getElementById("destination-input").value.trim();
  if (query) geocode(query, "destination");
});
document.getElementById("search-route").addEventListener("click", searchRoute);

loadStops();
```

- [ ] **Step 4: Commit**

```bash
git add web/index.html web/style.css web/app.js
git commit -m "feat: add Leaflet-based route-search GUI"
```

---

### Task 6: Add the `web` Docker service

**Files:**
- Modify: `docker-compose.yml`

**Interfaces:**
- Consumes: `web/` (Task 5's static files).
- Produces: the GUI reachable at `http://localhost:8080` when the stack is up.

- [ ] **Step 1: Add the `web` service**

In `docker-compose.yml`, add a new `web` service after `api`:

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

- [ ] **Step 2: Validate the compose file syntax**

Run: `docker compose config`
Expected: prints the merged config with no errors, including the new `web` service.

- [ ] **Step 3: Commit**

```bash
git add docker-compose.yml
git commit -m "feat: serve the GUI via a new nginx web Docker service"
```

---

### Task 7: Live verification and docs

**Files:**
- Modify: `docs/API_contract.md`
- Modify: `docs/system_architecture.md`
- Modify: `docs/task.md`
- Modify: `README.md`

**Interfaces:** none (documentation + end-to-end verification only).

- [ ] **Step 1: Document `GET /geocode` in `docs/API_contract.md`**

Add a new section after the existing `## GET /stops` section (before `## GET /recommendations`):

```markdown
## `GET /geocode`

Proxies OSM Nominatim server-side and snaps the top result to the nearest real stop — used by the GUI's place-name search (`web/app.js`). Clients never call Nominatim directly.

**Query params:** `q` (required, free-text place name, e.g. `"Pasar 16 Ilir"`)

**200 — match found**
```json
{"stop_id": "LRT_Sumsel_5", "name": "Stasiun LRT Pasar 16 Ilir", "distance_km": 0.042}
```

**200 — no match**
```json
{"stop_id": null}
```

**502 — Nominatim unreachable/timeout**
```json
{"detail": "Geocoding service unavailable"}
```
```

- [ ] **Step 2: Update `docs/system_architecture.md`**

In the `## 1. Overview` diagram, add a `web` box and its edge to `api/main.py`:

```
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

In `## 2. Components`, add a row:

```markdown
| `web/` | Static Leaflet GUI: map of all stops, place-name search (via `/geocode`), draws `/recommendations` results as polylines. No build step. | `nginx:alpine`, calls `api/main.py` over CORS |
```

In `## 5. Docker Layout`, add the `web` service to the `docker-compose.yml` example block (append after the `api` service, matching the exact YAML from Task 6 Step 1).

- [ ] **Step 3: Add a GUI checklist section to `docs/task.md`**

Append after the existing `## 7. Documentation & Validation` section:

```markdown
## 8. GUI

- [ ] `core/integration.py` — `Recommendation.path` exposes the stop_id sequence for drawing routes.
- [ ] `api/main.py` — CORS enabled; `GET /geocode` proxies Nominatim server-side, snaps to nearest stop.
- [ ] `web/` — Leaflet map, stop markers, place-name search, route polylines + ranked results panel.
- [ ] `docker-compose.yml` — `web` service (nginx) serving `web/` on `:8080`.
- [ ] Live verification: `docker compose up --build` → GUI reachable at `http://localhost:8080`, search a real Palembang place name, click a stop, request a route, confirm polylines + results render.
```

- [ ] **Step 4: Add GUI instructions to `README.md`**

In the `## Menjalankan via Docker (cara utama)` section, after the existing `curl` examples block, add:

```markdown
Buka GUI peta pencarian rute di browser: `http://localhost:8080`
```

- [ ] **Step 5: Rebuild and verify the full stack live**

Run: `docker compose up --build -d`
Expected: `postgres`, `seeder` (exits 0), `api`, `web` all start; `docker compose ps` shows `api` and `web` as `Up`.

Run: `curl -s http://localhost:8000/health`
Expected: `{"status":"ok"}`

Run: `curl -s "http://localhost:8000/geocode?q=Pasar%2016%20Ilir"`
Expected: `200` with a `stop_id` from the real dataset (or `{"stop_id": null}` if Nominatim has no match for that query — either is acceptable, confirms the endpoint doesn't error).

Run: `curl -sI -H "Origin: http://localhost:8080" http://localhost:8000/health | grep -i access-control-allow-origin`
Expected: `access-control-allow-origin: *`

Run: `curl -sI http://localhost:8080/`
Expected: `HTTP/1.1 200 OK` (nginx serving `web/index.html`)

- [ ] **Step 6: Run the full test suite one final time**

Run: `python -m pytest tests/ -v`
Expected: 63 passed

- [ ] **Step 7: Commit the docs**

```bash
git add docs/API_contract.md docs/system_architecture.md docs/task.md README.md
git commit -m "docs: document the route-search GUI and /geocode endpoint"
```
