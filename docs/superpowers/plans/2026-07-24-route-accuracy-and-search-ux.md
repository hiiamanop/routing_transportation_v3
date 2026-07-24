# Route Fare Accuracy, Per-Leg Itinerary, and OSM Autocomplete Search Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the fare-calculation bug (cost summed per stop-hop instead of once per ride), expose a real per-leg itinerary (route/corridor names, not just mode chips) from the backend, and replace click-driven single-match geocoding with a live OSM autocomplete search — then update the GUI's map to render per-leg polylines with transfer markers instead of 402 static stop markers.

**Architecture:** `core/dijkstra.py` gains a `Leg` dataclass and groups the found path into legs (charging each mode's flat cost once per leg, not once per hop) — this is the single source-of-truth fix that both corrects `total_cost` and feeds the itinerary UI. `core/integration.py` and `api/main.py` pass `legs` straight through to the JSON response. Two new endpoints (`/geocode/suggest`, `/geocode/resolve`) split the old single geocode call into a cheap "list candidates" step and a "resolve to nearest stop" step, enabling live-typing search. `web/app.js` is rewritten to consume `legs` for map rendering and itinerary display, and to drive the new autocomplete endpoints.

**Tech Stack:** Python 3, FastAPI, pytest, vanilla JS, Leaflet.js 1.9.4, Tailwind CDN (unchanged from existing stack).

## Global Constraints

- MNL model (beta parameters, `Kendaraan_Pribadi` cost=0 rule, 3-alternative choice set) is **never modified** — only its GUI presentation gains a static caption. Source: `docs/rule.md` §5.
- No road-snapped polylines — legs render as straight lines between real stop coordinates only; "Google-Maps-style" means visual treatment (casing, rounded joins, per-leg coloring, transfer icons), not street-level routing.
- Click-to-pick-on-map is removed entirely, not replaced — autocomplete is the only way to set origin/destination.
- Nominatim stays proxied server-side only (existing `User-Agent` + `@lru_cache` pattern) — the browser never calls Nominatim directly.
- No JS build tooling — Tailwind via CDN `<script>` stays as-is.
- Brand name "Trans Musi" and the existing Stitch-based visual design (`liquid-glass`, `etched-input`, `maroon-gradient`, color palette) are unchanged — this plan only touches search/map/route-display behavior, not the overall visual language.
- Cost accumulation methodology deliberately diverges from the original thesis prompt's appendix §15 Example 1 worked answer (Rp6.000 = 2×Rp3.000 per-hop for the Alid→Ampera→Kertapati example) — this is a documented, deliberate decision (see Task 1), not an oversight.

---

### Task 1: Fix fare calculation and add per-leg breakdown to `core/dijkstra.py`

**Files:**
- Modify: `core/dijkstra.py`
- Modify: `tests/core/test_dijkstra.py`
- Modify: `docs/rule.md`

**Interfaces:**
- Consumes: nothing new (self-contained within `core/dijkstra.py`)
- Produces: `Leg` dataclass (`mode: str, route: str, from_stop: str, to_stop: str, distance_km: float, time_minutes: float, cost_rp: float`); `Route.legs: List[Leg]`. Both are imported by Task 2 (`core/integration.py`) as `from core.dijkstra import Leg`.

- [ ] **Step 1: Write/update the failing tests**

Replace the two assertions in `tests/core/test_dijkstra.py` that assume per-hop cost summing, and add new tests for the leg-based flat-fare model. First, update the import line at the top of the file:

```python
from core.dijkstra import DijkstraRouteSearch, Edge, Leg
```

Replace `test_direct_route_no_transfer` (currently asserts `total_cost == 6000`):

```python
def test_direct_route_no_transfer():
    edges = [
        make_edge("A", "B", "LRT", 8),
        make_edge("B", "C", "LRT", 10),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("A", "C")

    assert route.path == ["A", "B", "C"]
    assert route.total_time == 18
    assert route.total_cost == 3000
    assert route.transfers == 0
    assert route.mode_sequence == ["LRT", "LRT"]
    assert route.total_distance_km == pytest.approx(2.0)
    assert route.legs == [
        Leg(mode="LRT", route="R", from_stop="A", to_stop="C", distance_km=2.0, time_minutes=18, cost_rp=3000)
    ]
```

Replace `test_weight_matches_manual_calculation` (currently asserts `weight == pytest.approx(3.30, ...)`):

```python
def test_weight_matches_manual_calculation():
    """Prompt appendix Example 1: Alid -> Ampera -> Kertapati. Cost is now
    charged once per leg (flat fare), not once per hop — see docs/rule.md
    §3 for why this deliberately diverges from the appendix's per-hop
    total of Rp6000. Both edges here are one continuous LRT leg, so the
    flat fare (Rp3000) applies once: time_norm=18/60=0.3*1.0=0.3,
    cost_norm=3000/1000=3.0*0.5=1.5, weight=0.3+1.5=1.8."""
    edges = [
        make_edge("Alid", "Ampera", "LRT", 8, cost_rp=3000),
        make_edge("Ampera", "Kertapati", "LRT", 10, cost_rp=3000),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("Alid", "Kertapati")

    assert route.weight == pytest.approx(1.80, abs=0.01)
```

Add three new tests (anywhere after the existing tests, before end of file):

```python
def test_cost_charged_once_per_leg_not_per_hop():
    edges = [
        make_edge("A", "B", "LRT", 5, cost_rp=3000),
        make_edge("B", "C", "LRT", 5, cost_rp=3000),
        make_edge("C", "D", "LRT", 5, cost_rp=3000),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("A", "D")

    assert route.total_cost == 3000
    assert len(route.legs) == 1
    assert route.legs[0].cost_rp == 3000


def test_cost_charged_again_after_route_change_via_walking_transfer():
    edges = [
        make_edge("A", "B", "BRT", 5, cost_rp=4000, route="Teman Bus Koridor 1"),
        make_edge("B", "C", "Walking", 3, cost_rp=0, route="Transfer"),
        make_edge("C", "D", "BRT", 5, cost_rp=4000, route="Teman Bus Koridor 3"),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("A", "D")

    assert route.total_cost == 8000
    assert [leg.route for leg in route.legs] == ["Teman Bus Koridor 1", "Transfer", "Teman Bus Koridor 3"]
    assert [leg.cost_rp for leg in route.legs] == [4000, 0, 4000]


def test_legs_match_stop_boundaries_and_sum_to_total_cost():
    edges = [
        make_edge("A", "B", "Angkot", 6, cost_rp=5000, route="Feeder Koridor 1"),
        make_edge("B", "C", "LRT", 8, cost_rp=3000, route="LRT Sumsel"),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("A", "C")

    assert route.legs == [
        Leg(mode="Angkot", route="Feeder Koridor 1", from_stop="A", to_stop="B", distance_km=1.0, time_minutes=6, cost_rp=5000),
        Leg(mode="LRT", route="LRT Sumsel", from_stop="B", to_stop="C", distance_km=1.0, time_minutes=8, cost_rp=3000),
    ]
    assert route.total_cost == sum(leg.cost_rp for leg in route.legs)
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/core/test_dijkstra.py -v`
Expected: `test_direct_route_no_transfer` and `test_weight_matches_manual_calculation` FAIL on the updated assertions (old code still sums per-hop); the 3 new tests FAIL with `AttributeError: 'Route' object has no attribute 'legs'` (or `ImportError: cannot import name 'Leg'` on the updated import line).

- [ ] **Step 3: Implement the `Leg` dataclass and leg-grouping helpers**

In `core/dijkstra.py`, insert a new `Leg` dataclass immediately before the `Route` dataclass (i.e. between the existing `Edge` dataclass and `Route` dataclass, replacing lines 22-35 which currently contain just the `Route` dataclass):

```python
@dataclass
class Leg:
    """A single contiguous ride on one mode/route — see docs/rule.md §3 for
    why cost is charged once per leg (boarding), not once per hop."""

    mode: str
    route: str
    from_stop: str
    to_stop: str
    distance_km: float
    time_minutes: float
    cost_rp: float


@dataclass
class Route:
    """A complete journey from origin to destination."""

    path: List[str]
    mode_sequence: List[str]
    total_time: float
    total_cost: float
    total_distance_km: float
    transfers: int
    comfort_level: float
    accessibility: float
    weight: float
    legs: List[Leg]
```

Add two module-level helper functions after `_count_transfers` (after line 55):

```python
def _find_edge(graph: Dict[str, List[Edge]], from_stop: str, to_stop: str, mode: str) -> Edge:
    for edge in graph[from_stop]:
        if edge.to_stop == to_stop and edge.mode == mode:
            return edge
    raise ValueError(f"No edge found for {from_stop!r} -> {to_stop!r} via {mode!r}")


def _build_legs(path: List[str], modes: List[str], graph: Dict[str, List[Edge]]) -> List[Leg]:
    """Group the hop-by-hop path/modes into per-leg summaries — one leg per
    contiguous run of the same mode. A route change always crosses a
    generated Walking transfer edge (build_transfer_edges only connects
    stops of different routes), so a mode-run boundary is always also a
    route boundary — no ambiguity between "same mode, different corridor"
    and "actual transfer"."""
    legs: List[Leg] = []
    start = 0
    for i in range(1, len(modes) + 1):
        if i == len(modes) or modes[i] != modes[start]:
            leg_edges = [_find_edge(graph, path[j], path[j + 1], modes[j]) for j in range(start, i)]
            legs.append(
                Leg(
                    mode=modes[start],
                    route=leg_edges[0].route,
                    from_stop=path[start],
                    to_stop=path[i],
                    distance_km=sum(e.distance_km for e in leg_edges),
                    time_minutes=sum(e.time_minutes for e in leg_edges),
                    cost_rp=leg_edges[0].cost_rp,
                )
            )
            start = i
    return legs
```

- [ ] **Step 4: Fix the cost accumulation and wire up leg-building in `_search`**

In `core/dijkstra.py`'s `_search` method, update the self-loop return (add `legs=[]`):

```python
        if origin == destination:
            return Route(
                path=[origin],
                mode_sequence=[],
                total_time=0,
                total_cost=0,
                total_distance_km=0,
                transfers=0,
                comfort_level=0,
                accessibility=0,
                weight=0,
                legs=[],
            )
```

Update the destination-reached success branch to build legs:

```python
            if node == destination:
                segments = len(modes)
                return Route(
                    path=path,
                    mode_sequence=modes,
                    total_time=total_time,
                    total_cost=total_cost,
                    total_distance_km=total_distance,
                    transfers=_count_transfers(modes),
                    comfort_level=comfort_sum / segments if segments else 0,
                    accessibility=access_sum / segments if segments else 0,
                    weight=weight,
                    legs=_build_legs(path, modes, graph),
                )
```

Update the edge-relaxation loop to charge `cost_rp` once per leg instead of once per hop, for both the search weight and the reported total:

```python
            for edge in graph.get(node, []):
                if edge.to_stop in visited:
                    continue
                new_modes = modes + [edge.mode]
                added_transfer = _count_transfers(new_modes) - _count_transfers(modes)
                is_new_leg = not modes or modes[-1] != edge.mode
                added_cost = edge.cost_rp if is_new_leg else 0
                edge_weight = calculate_weight(
                    edge.time_minutes,
                    added_cost,
                    added_transfer,
                    self.w_time,
                    self.w_cost,
                    self.w_transfer,
                )
                heapq.heappush(
                    priority_queue,
                    (
                        weight + edge_weight,
                        edge.to_stop,
                        path + [edge.to_stop],
                        new_modes,
                        total_time + edge.time_minutes,
                        total_cost + added_cost,
                        total_distance + edge.distance_km,
                        comfort_sum + edge.comfort_level,
                        access_sum + edge.accessibility_level,
                    ),
                )
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/core/test_dijkstra.py -v`
Expected: all tests PASS, including the 2 updated and 3 new ones.

- [ ] **Step 6: Run the full core test suite to check for regressions**

Run: `pytest tests/core/ -v`
Expected: all PASS (this also exercises `tests/core/test_integration.py`, `tests/core/test_mnl.py` — none of them assert specific cost totals from multi-hop same-mode routes, so no other breakage is expected, but confirm).

- [ ] **Step 7: Update `docs/rule.md` §3 to document the new cost methodology**

In `docs/rule.md`, add a new bullet immediately after the existing `cost_rp`/`comfort_level`/`accessibility_level` bullet in §3 (after the line `- Walking/transfer: cost 0, comfort 3.0, accessibility 3.0 (netral, asumsi PoC — bukan dari riset manapun)`):

```markdown
- **Akumulasi `cost_rp` per rute (keputusan 2026-07-24)**: biaya dikenakan **sekali per leg** (satu kali naik, berlaku sampai turun/ganti moda — sesuai tarif flat Trans Musi/BRT riil), **bukan** dijumlah per-hop antar-stop. Ini sengaja menyimpang dari contoh appendix §15 asli (Alid→Ampera→Kertapati, Rp6000 = 2×Rp3000 per-hop) — appendix itu pakai jaringan fiktif 12-node (lihat §1) dan menghitung cost per-hop, yang menghasilkan biaya tidak realistis pada jaringan riil 402-stop (mis. Rp268.000 untuk satu rute BRT panjang dengan banyak stop perantara). Implementasi: `core/dijkstra.py::_search` men-charge `edge.cost_rp` hanya saat `modes[-1] != edge.mode` (awal leg baru, termasuk hop pertama). `test_weight_matches_manual_calculation` di `tests/core/test_dijkstra.py` sudah diupdate untuk mencerminkan metodologi baru ini (weight 1.80, bukan 3.30), bukan lagi mereplikasi angka appendix literal.
```

- [ ] **Step 8: Commit**

```bash
git add core/dijkstra.py tests/core/test_dijkstra.py docs/rule.md
git commit -m "$(cat <<'EOF'
fix: charge fare once per leg instead of once per stop-hop

total_cost was summing a mode's flat cost_rp on every stop-to-stop hop,
inflating long same-corridor rides (e.g. Rp268.000 for one BRT trip).
Fare is now charged once per contiguous leg (boarding), matching real
flat-fare transit pricing. Route also gains a legs: List[Leg] field
(mode, route/corridor name, from/to stop, distance, time, cost per leg)
for the upcoming itinerary UI. Deliberately diverges from the original
thesis prompt's appendix Example 1 worked answer — documented in
docs/rule.md §3.
EOF
)"
```

---

### Task 2: Pass `legs` through `core/integration.py`

**Files:**
- Modify: `core/integration.py`
- Modify: `tests/core/test_integration.py`

**Interfaces:**
- Consumes: `Leg` from Task 1 (`from core.dijkstra import ... Leg`); `Route.legs` from Task 1.
- Produces: `Recommendation.legs: List[Leg]`, consumed by Task 3 (`api/main.py`'s `vars(rec)` serialization) and Task 4 (frontend, via the `/recommendations` JSON response).

- [ ] **Step 1: Write the failing test**

Add to `tests/core/test_integration.py` (after the existing tests):

```python
def test_recommendation_includes_legs():
    edges = [
        make_edge("A", "B", "LRT", 8),
        make_edge("B", "C", "LRT", 10),
    ]
    system = TransportIntegrationSystem(edges)

    rec = system.get_recommendations("A", "C", k=1)[0]

    assert len(rec.legs) == 1
    assert rec.legs[0].mode == "LRT"
    assert rec.legs[0].from_stop == "A"
    assert rec.legs[0].to_stop == "C"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/core/test_integration.py::test_recommendation_includes_legs -v`
Expected: FAIL with `AttributeError: 'Recommendation' object has no attribute 'legs'`

- [ ] **Step 3: Add `legs` to the `Recommendation` dataclass and constructor call**

In `core/integration.py`, update the import line:

```python
from core.dijkstra import DijkstraRouteSearch, Edge, Leg, Route
```

Update the `Recommendation` dataclass (add `legs: List[Leg]` after `mode_sequence`):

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
    legs: List[Leg]
    comfort_level: float
    accessibility: float
    recommended_mode: str
    mode_probabilities: Dict[str, float]
    confidence: float
    score: float
```

Update the `Recommendation(...)` construction inside `get_recommendations` to pass `legs=route.legs,` (add it right after the existing `mode_sequence=route.mode_sequence,` line):

```python
        return [
            Recommendation(
                ranking=rank,
                route_id=f"R{rank}",
                origin=origin,
                destination=destination,
                path=route.path,
                total_time=route.total_time,
                total_cost=route.total_cost,
                transfers=route.transfers,
                mode_sequence=route.mode_sequence,
                legs=route.legs,
                comfort_level=route.comfort_level,
                accessibility=route.accessibility,
                recommended_mode=recommended_mode,
                mode_probabilities=probabilities,
                confidence=confidence,
                score=score,
            )
            for rank, (score, route, probabilities, recommended_mode, confidence) in enumerate(
                scored, start=1
            )
        ]
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/core/test_integration.py -v`
Expected: all PASS.

- [ ] **Step 5: Commit**

```bash
git add core/integration.py tests/core/test_integration.py
git commit -m "feat: pass per-leg itinerary through to Recommendation"
```

---

### Task 3: Add `/geocode/suggest` and `/geocode/resolve` endpoints

**Files:**
- Modify: `api/main.py`
- Modify: `tests/api/test_geocode.py`
- Modify: `tests/api/test_main.py`
- Modify: `docs/API_contract.md`

**Interfaces:**
- Consumes: `Recommendation.legs` from Task 2 (already flows automatically into `/recommendations`'s `vars(rec)` response — no code change needed there beyond a verifying test); existing `_nearest_stop` and `NOMINATIM_URL`/`NOMINATIM_USER_AGENT` from `api/main.py`.
- Produces: `GET /geocode/suggest?q=` → `List[{"display_name": str, "lat": float, "lon": float}]`; `GET /geocode/resolve?lat=&lon=` → `{"stop_id": str, "name": str, "distance_km": float}`. Both consumed by Task 4 (`web/app.js`).

- [ ] **Step 1: Write the failing tests**

Add to `tests/api/test_geocode.py` (after the existing 4 tests):

```python
def test_geocode_suggest_returns_multiple_candidates(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(
        api.main,
        "_geocode_suggestions_via_nominatim",
        lambda query: [
            {"display_name": "Talang Kelapa, Palembang", "lat": "-2.9", "lon": "104.7"},
            {"display_name": "Talang Kelapa ATS, Palembang", "lat": "-2.91", "lon": "104.71"},
        ],
    )

    response = test_client.get("/geocode/suggest", params={"q": "Talang Kelapa"})

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    assert body[0] == {"display_name": "Talang Kelapa, Palembang", "lat": -2.9, "lon": 104.7}


def test_geocode_suggest_no_match_returns_empty_list(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(api.main, "_geocode_suggestions_via_nominatim", lambda query: [])

    response = test_client.get("/geocode/suggest", params={"q": "nonexistent place xyzzy"})

    assert response.status_code == 200
    assert response.json() == []


def test_geocode_suggest_upstream_failure_returns_502(client, monkeypatch):
    test_client, _ = client

    def boom(query):
        raise httpx.HTTPError("boom")

    monkeypatch.setattr(api.main, "_geocode_suggestions_via_nominatim", boom)

    response = test_client.get("/geocode/suggest", params={"q": "Talang Kelapa"})

    assert response.status_code == 502


def test_geocode_resolve_returns_nearest_stop_without_calling_nominatim(client, monkeypatch):
    test_client, _ = client
    calls = []
    monkeypatch.setattr(
        api.main,
        "_geocode_suggestions_via_nominatim",
        lambda query: calls.append(query) or [],
    )

    response = test_client.get("/geocode/resolve", params={"lat": -2.9, "lon": 104.7})

    assert response.status_code == 200
    body = response.json()
    assert body["stop_id"] == "Feeder_Koridor_1_1"
    assert body["distance_km"] == 0.0
    assert calls == []
```

Add to `tests/api/test_main.py` (after `test_recommendations_success`):

```python
def test_recommendations_includes_legs(client):
    test_client, _ = client
    response = test_client.get(
        "/recommendations",
        params={"origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1},
    )

    assert response.status_code == 200
    legs = response.json()["recommendations"][0]["legs"]
    assert legs == [
        {
            "mode": "Angkot",
            "route": "Feeder Koridor 1",
            "from_stop": "Feeder_Koridor_1_1",
            "to_stop": "Feeder_Koridor_1_2",
            "distance_km": 1.0,
            "time_minutes": 5.0,
            "cost_rp": 5000,
        }
    ]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/api/test_geocode.py tests/api/test_main.py -v`
Expected: the 4 new `test_geocode_suggest*`/`test_geocode_resolve*` tests FAIL with `AttributeError: module 'api.main' has no attribute '_geocode_suggestions_via_nominatim'` (or a 404 from the FastAPI test client for the unregistered routes); `test_recommendations_includes_legs` FAILS with `KeyError: 'legs'`.

- [ ] **Step 3: Implement the two new endpoints**

In `api/main.py`, add a constant and a new Nominatim helper function immediately after the existing `_geocode_via_nominatim` function (after line 39):

```python
NOMINATIM_SUGGEST_LIMIT = 5


@lru_cache(maxsize=512)
def _geocode_suggestions_via_nominatim(query: str) -> list:
    """Look up up to NOMINATIM_SUGGEST_LIMIT candidate places via OSM
    Nominatim, for a live search-as-you-type dropdown."""
    response = httpx.get(
        NOMINATIM_URL,
        params={
            "q": f"{query}, Palembang, Indonesia",
            "format": "json",
            "limit": NOMINATIM_SUGGEST_LIMIT,
        },
        headers={"User-Agent": NOMINATIM_USER_AGENT},
        timeout=5.0,
    )
    response.raise_for_status()
    return response.json()
```

Add the two new route handlers immediately after the existing `/geocode` route handler (after line 127, before `@app.get("/recommendations")`):

```python
@app.get("/geocode/suggest")
def geocode_suggest(q: str):
    """Return up to 5 raw place candidates from OSM Nominatim, for a live
    search-as-you-type dropdown. No nearest-stop resolution here — kept
    cheap since this fires on every debounced keystroke."""
    try:
        results = _geocode_suggestions_via_nominatim(q)
        return [
            {"display_name": result["display_name"], "lat": float(result["lat"]), "lon": float(result["lon"])}
            for result in results
        ]
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise HTTPException(status_code=502, detail="Geocoding service unavailable")


@app.get("/geocode/resolve")
def geocode_resolve(request: Request, lat: float, lon: float):
    """Resolve a chosen lat/lon (from a /geocode/suggest pick) to the
    nearest transit stop. No Nominatim call — the frontend already has
    coordinates from the suggestion the user clicked."""
    nearest = _nearest_stop(lat, lon, request.app.state.stops)
    return {
        "stop_id": nearest.stop_id,
        "name": nearest.name,
        "distance_km": round(haversine_km(lat, lon, nearest.lat, nearest.lon), 3),
    }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/api/ -v`
Expected: all PASS, including the pre-existing `/geocode` tests (unaffected) and the new `/geocode/suggest`, `/geocode/resolve`, and `test_recommendations_includes_legs` tests.

- [ ] **Step 5: Update `docs/API_contract.md`**

Insert two new subsections immediately after the existing `## GET /geocode` section (after line 67, before `## GET /recommendations`):

```markdown
## `GET /geocode/suggest`

Returns raw place candidates from OSM Nominatim for a live search-as-you-type dropdown (`web/app.js`, debounced ~400ms client-side). No nearest-stop resolution — that happens in `/geocode/resolve` once the user picks a suggestion.

**Query params:** `q` (required, free-text place name)

**200 — candidates found**
```json
[
  {"display_name": "Talang Kelapa, Palembang, Indonesia", "lat": -2.9, "lon": 104.7},
  {"display_name": "Talang Kelapa ATS, Palembang, Indonesia", "lat": -2.91, "lon": 104.71}
]
```

**200 — no candidates**
```json
[]
```

**502 — Nominatim unreachable/timeout**
```json
{"detail": "Geocoding service unavailable"}
```

## `GET /geocode/resolve`

Resolves a chosen lat/lon (from a `/geocode/suggest` pick) to the nearest real transit stop. No Nominatim call — coordinates already came from the client's chosen suggestion.

**Query params:** `lat` (required, float), `lon` (required, float)

**200**
```json
{"stop_id": "LRT_Sumsel_5", "name": "Stasiun LRT Pasar 16 Ilir", "distance_km": 0.042}
```

**422** — missing/malformed `lat`/`lon` (FastAPI default validation error).
```

Update the `## GET /recommendations` section's example `200 — success` response body (the block starting at the current line 87) to include the new `legs` field on the example recommendation — replace the existing JSON example with:

```json
{
  "status": "success",
  "origin": "Feeder_Koridor_1_1",
  "destination": "LRT_Sumsel_9",
  "recommendations": [
    {
      "ranking": 1,
      "route_id": "R1",
      "origin": "Feeder_Koridor_1_1",
      "destination": "LRT_Sumsel_9",
      "total_time": 42.3,
      "total_cost": 8000,
      "transfers": 1,
      "mode_sequence": ["Angkot", "LRT"],
      "legs": [
        {
          "mode": "Angkot",
          "route": "Feeder Koridor 1",
          "from_stop": "Feeder_Koridor_1_1",
          "to_stop": "Feeder_Koridor_1_8",
          "distance_km": 3.1,
          "time_minutes": 14.0,
          "cost_rp": 5000
        },
        {
          "mode": "LRT",
          "route": "LRT Sumsel",
          "from_stop": "LRT_Sumsel_2",
          "to_stop": "LRT_Sumsel_9",
          "distance_km": 6.4,
          "time_minutes": 28.3,
          "cost_rp": 3000
        }
      ],
      "comfort_level": 3.4,
      "accessibility": 3.5,
      "recommended_mode": "LRT",
      "mode_probabilities": {
        "LRT": 0.52,
        "Angkot": 0.11,
        "Kendaraan_Pribadi": 0.37
      },
      "confidence": 0.52,
      "score": 0.14
    }
  ]
}
```

- [ ] **Step 6: Commit**

```bash
git add api/main.py tests/api/test_geocode.py tests/api/test_main.py docs/API_contract.md
git commit -m "feat: add /geocode/suggest and /geocode/resolve endpoints for live autocomplete"
```

---

### Task 4: Rewrite the GUI for autocomplete search and per-leg map rendering

**Files:**
- Modify: `web/index.html`
- Modify: `web/style.css`
- Modify: `web/app.js`

**Interfaces:**
- Consumes: `GET /stops`, `GET /geocode/suggest`, `GET /geocode/resolve`, `GET /recommendations` (with `legs[]` per recommendation) from Tasks 1-3.
- Produces: nothing consumed elsewhere — this is the final, user-facing task.

These three files are tightly coupled (element IDs referenced from JS, CSS classes referenced from HTML/JS) and are done as one task, matching the coupling already established in the prior GUI-restyle plan on this branch — a reviewer could not meaningfully approve one without the other two.

- [ ] **Step 1: Update `web/index.html` — remove search buttons, add suggestion dropdowns**

Replace the origin/destination input block (currently lines 132-148) with:

```html
        <div class="relative flex flex-col gap-4">
          <div class="relative">
            <span class="absolute left-4 top-1/2 -translate-y-1/2 material-symbols-outlined text-secondary/60">radio_button_checked</span>
            <input id="origin-input" class="w-full pl-12 pr-4 py-4 etched-input rounded-xl font-body-md text-on-surface focus:outline-none transition-all" placeholder="Titik Asal" type="text" autocomplete="off" />
            <div id="origin-suggestions" class="hidden absolute left-0 right-0 top-full mt-1 z-30 liquid-glass bg-white/90 rounded-xl border border-white/40 shadow-xl overflow-hidden custom-scrollbar max-h-60 overflow-y-auto"></div>
          </div>
          <div class="relative">
            <span class="absolute left-4 top-1/2 -translate-y-1/2 material-symbols-outlined text-secondary">location_on</span>
            <input id="destination-input" class="w-full pl-12 pr-4 py-4 etched-input rounded-xl font-body-md text-on-surface focus:outline-none transition-all" placeholder="Titik Tujuan" type="text" autocomplete="off" />
            <div id="destination-suggestions" class="hidden absolute left-0 right-0 top-full mt-1 z-30 liquid-glass bg-white/90 rounded-xl border border-white/40 shadow-xl overflow-hidden custom-scrollbar max-h-60 overflow-y-auto"></div>
          </div>
          <button id="swap-stops" class="absolute right-3 top-1/2 -translate-y-1/2 p-2 bg-white/60 hover:bg-white rounded-full transition-colors border border-white shadow-sm">
            <span class="material-symbols-outlined text-on-surface-variant">swap_vert</span>
          </button>
        </div>
```

This removes the old `<div class="flex gap-2 mt-4">` row containing `#origin-search`/`#destination-search` buttons entirely (do not keep it — the search now fires automatically while typing).

- [ ] **Step 2: Update `web/style.css` — add dropdown, transfer-icon, and route-pin styles**

Append to the end of `web/style.css`:

```css
.suggestion-item {
  padding: 0.75rem 1rem;
  cursor: pointer;
  font-size: 0.875rem;
  color: #1c1b1b;
  border-bottom: 1px solid rgba(0, 0, 0, 0.05);
}
.suggestion-item:last-child {
  border-bottom: none;
}
.suggestion-item:hover {
  background: rgba(139, 0, 0, 0.08);
}
.suggestion-empty {
  padding: 0.75rem 1rem;
  font-size: 0.8rem;
  color: #6b7280;
}

.transfer-icon {
  width: 24px;
  height: 24px;
  border-radius: 9999px;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.3);
  border: 2px solid #fff;
}

.route-pin {
  width: 28px;
  height: 28px;
  border-radius: 50% 50% 50% 0;
  transform: rotate(-45deg);
  display: flex;
  align-items: center;
  justify-content: center;
  color: #fff;
  font-size: 13px;
  font-weight: 700;
  box-shadow: 0 2px 6px rgba(0, 0, 0, 0.35);
}
.route-pin span {
  transform: rotate(45deg);
}

.route-leg-row {
  display: flex;
  align-items: center;
  gap: 0.5rem;
  font-size: 0.8rem;
  color: #444748;
}
```

- [ ] **Step 3: Replace `web/app.js` in full**

Replace the entire contents of `web/app.js` with:

```javascript
const API_BASE = "http://localhost:8000";
const PALEMBANG_CENTER = [-2.9761, 104.7754];

const MODE_COLORS = { LRT: "#2563eb", Angkot: "#16a34a", BRT: "#ea580c", Walking: "#6b7280" };
const MODE_ICONS = { LRT: "train", Angkot: "directions_bus", BRT: "directions_bus", Walking: "directions_walk" };
const ACTIVE_WEIGHT = 6;
const INACTIVE_WEIGHT = 2;
const INACTIVE_OPACITY = 0.35;
const MIN_QUERY_LENGTH = 3;
const SUGGEST_DEBOUNCE_MS = 400;

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

function debounce(fn, delay) {
  let timer = null;
  return (...args) => {
    clearTimeout(timer);
    timer = setTimeout(() => fn(...args), delay);
  };
}

const map = L.map("map", { zoomControl: false }).setView(PALEMBANG_CENTER, 12);
L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
  attribution: "&copy; OpenStreetMap contributors",
  maxZoom: 19,
}).addTo(map);

let stopsById = {};
let originId = null;
let destinationId = null;
let routeLayers = [];
let lastRecommendations = [];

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
  });
}

function swapOriginDestination() {
  const originInput = document.getElementById("origin-input");
  const destinationInput = document.getElementById("destination-input");
  [originId, destinationId] = [destinationId, originId];
  [originInput.value, destinationInput.value] = [destinationInput.value, originInput.value];
}

function resetTrip() {
  originId = null;
  destinationId = null;
  document.getElementById("origin-input").value = "";
  document.getElementById("destination-input").value = "";
  document.getElementById("origin-suggestions").classList.add("hidden");
  document.getElementById("destination-suggestions").classList.add("hidden");
  clearMessage();
  clearRoutes();
}

async function fetchSuggestions(query, targetField) {
  const dropdown = document.getElementById(`${targetField}-suggestions`);
  if (query.length < MIN_QUERY_LENGTH) {
    dropdown.classList.add("hidden");
    dropdown.innerHTML = "";
    return;
  }
  let response;
  try {
    response = await fetch(`${API_BASE}/geocode/suggest?q=${encodeURIComponent(query)}`);
  } catch {
    dropdown.classList.add("hidden");
    dropdown.innerHTML = "";
    return;
  }
  if (!response.ok) {
    // Transient debounce failure isn't worth interrupting typing with a
    // banner — close silently, distinct from a real empty-results response.
    dropdown.classList.add("hidden");
    dropdown.innerHTML = "";
    return;
  }
  const results = await response.json();
  renderSuggestions(results, targetField);
}

function renderSuggestions(results, targetField) {
  const dropdown = document.getElementById(`${targetField}-suggestions`);
  dropdown.innerHTML = "";
  if (results.length === 0) {
    dropdown.innerHTML = '<div class="suggestion-empty">Tidak ada saran, coba kata kunci lain.</div>';
    dropdown.classList.remove("hidden");
    return;
  }
  results.forEach((place) => {
    const item = document.createElement("div");
    item.className = "suggestion-item";
    item.textContent = place.display_name;
    item.addEventListener("click", () => selectSuggestion(place, targetField));
    dropdown.appendChild(item);
  });
  dropdown.classList.remove("hidden");
}

async function selectSuggestion(place, targetField) {
  clearMessage();
  const dropdown = document.getElementById(`${targetField}-suggestions`);
  dropdown.classList.add("hidden");
  dropdown.innerHTML = "";

  const response = await fetch(`${API_BASE}/geocode/resolve?lat=${place.lat}&lon=${place.lon}`);
  if (!response.ok) {
    showMessage("Layanan pencarian tempat sedang bermasalah, coba lagi.");
    return;
  }
  const result = await response.json();
  const stop = stopsById[result.stop_id];
  const input = document.getElementById(`${targetField}-input`);
  input.value = stop.name;
  if (targetField === "origin") {
    originId = result.stop_id;
  } else {
    destinationId = result.stop_id;
  }
  map.panTo([stop.lat, stop.lon]);
}

function clearRoutes() {
  routeLayers.forEach((layer) => map.removeLayer(layer));
  routeLayers = [];
  document.getElementById("results").innerHTML = "";
  document.getElementById("stat-card").classList.add("hidden");
  lastRecommendations = [];
}

function drawLegPolyline(leg, isActive) {
  const from = stopsById[leg.from_stop];
  const to = stopsById[leg.to_stop];
  const color = MODE_COLORS[leg.mode] || "#6b7280";
  const polyline = L.polyline(
    [
      [from.lat, from.lon],
      [to.lat, to.lon],
    ],
    {
      color,
      weight: isActive ? ACTIVE_WEIGHT : INACTIVE_WEIGHT,
      opacity: isActive ? 1 : INACTIVE_OPACITY,
      dashArray: leg.mode === "Walking" ? "4 8" : null,
      lineCap: "round",
      lineJoin: "round",
    }
  ).addTo(map);
  routeLayers.push(polyline);
}

function drawTransferIcon(stopId, mode) {
  const stop = stopsById[stopId];
  const color = MODE_COLORS[mode] || "#6b7280";
  const icon = L.divIcon({
    className: "",
    html: `<div class="transfer-icon" style="background:${color}"><span class="material-symbols-outlined" style="font-size:14px;">${MODE_ICONS[mode] || "commute"}</span></div>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
  });
  routeLayers.push(L.marker([stop.lat, stop.lon], { icon }).addTo(map));
}

function drawRoutePin(stopId, label, color) {
  const stop = stopsById[stopId];
  const icon = L.divIcon({
    className: "",
    html: `<div class="route-pin" style="background:${color}"><span>${label}</span></div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 28],
  });
  routeLayers.push(L.marker([stop.lat, stop.lon], { icon }).addTo(map));
}

function drawRoute(rec, isActive) {
  rec.legs.forEach((leg) => drawLegPolyline(leg, isActive));
  if (!isActive) return;
  drawRoutePin(rec.path[0], "A", "#16a34a");
  drawRoutePin(rec.path[rec.path.length - 1], "B", "#8B0000");
  for (let i = 1; i < rec.legs.length; i++) {
    drawTransferIcon(rec.legs[i].from_stop, rec.legs[i].mode);
  }
}

function describeLeg(leg) {
  if (leg.mode === "Walking") {
    return `Jalan kaki ${leg.time_minutes.toFixed(0)} menit`;
  }
  return `${escapeHtml(leg.route)} (${leg.time_minutes.toFixed(0)} menit)`;
}

function renderStatCard(rec) {
  const statCard = document.getElementById("stat-card");
  statCard.innerHTML = `
    <div class="text-center">
      <p class="text-[10px] text-white/70 mb-1 uppercase tracking-wider">Waktu Total</p>
      <p class="text-xl leading-none">${rec.total_time.toFixed(1)}<span class="text-sm ml-1 opacity-80">menit</span></p>
    </div>
    <div class="w-px bg-white/20 self-stretch"></div>
    <div class="text-center">
      <p class="text-[10px] text-white/70 mb-1 uppercase tracking-wider">Biaya</p>
      <p class="text-xl leading-none">Rp${rec.total_cost.toLocaleString("id-ID")}</p>
    </div>
    <div class="w-px bg-white/20 self-stretch"></div>
    <div class="text-center">
      <p class="text-[10px] text-white/70 mb-1 uppercase tracking-wider">Transfer</p>
      <p class="text-xl leading-none">${rec.transfers}</p>
    </div>
  `;
  statCard.classList.remove("hidden");
}

function setActiveRoute(index) {
  routeLayers.forEach((layer) => map.removeLayer(layer));
  routeLayers = [];
  lastRecommendations.forEach((rec, i) => drawRoute(rec, i === index));
  document.querySelectorAll(".route-card").forEach((card, i) => {
    card.classList.toggle("route-card-active", i === index);
  });
  renderStatCard(lastRecommendations[index]);
}

function renderResults(recommendations) {
  const container = document.getElementById("results");
  container.innerHTML = "";
  recommendations.forEach((rec, index) => {
    const card = document.createElement("div");
    card.className =
      "route-card liquid-glass bg-white/20 p-5 rounded-xl border border-white/20 hover:bg-white/40 transition-all cursor-pointer" +
      (index === 0 ? " route-card-active" : "");
    const legRows = rec.legs
      .map(
        (leg) => `
          <div class="route-leg-row">
            <span class="material-symbols-outlined text-xs" style="color:${MODE_COLORS[leg.mode] || "#6b7280"}">${MODE_ICONS[leg.mode] || "commute"}</span>
            <span>${describeLeg(leg)}</span>
          </div>`
      )
      .join("");
    card.innerHTML = `
      <div class="flex justify-between items-start mb-4">
        <div>
          ${index === 0 ? '<span class="bg-secondary text-on-primary px-2 py-1 rounded-sm text-[10px] font-bold tracking-tight mr-2">REKOMENDASI</span>' : ""}
          <h3 class="text-lg font-semibold text-on-surface mt-1">${rec.total_time.toFixed(1)} menit</h3>
        </div>
      </div>
      <div class="flex flex-col gap-1">${legRows}</div>
      <p class="mt-4 text-sm text-on-surface-variant">
        Moda direkomendasikan: <strong>${escapeHtml(rec.recommended_mode)}</strong> (${(rec.confidence * 100).toFixed(0)}%)
      </p>
      <p class="mt-1 text-xs text-on-surface-variant/70">Berdasarkan model pilihan moda (bukan rekomendasi rute transit).</p>
    `;
    card.addEventListener("click", () => setActiveRoute(index));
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
  if (!response.ok) {
    showMessage("Terjadi kesalahan saat mencari rute, coba lagi.");
    return;
  }
  const body = await response.json();

  if (body.status !== "success" || body.recommendations.length === 0) {
    showMessage("Tidak ada rute tersedia.");
    return;
  }

  lastRecommendations = body.recommendations;
  body.recommendations.forEach((rec, index) => drawRoute(rec, index === 0));
  renderResults(body.recommendations);
  renderStatCard(body.recommendations[0]);
}

const debouncedOriginSearch = debounce((value) => fetchSuggestions(value, "origin"), SUGGEST_DEBOUNCE_MS);
const debouncedDestinationSearch = debounce((value) => fetchSuggestions(value, "destination"), SUGGEST_DEBOUNCE_MS);

document.getElementById("origin-input").addEventListener("input", (e) => debouncedOriginSearch(e.target.value.trim()));
document.getElementById("destination-input").addEventListener("input", (e) => debouncedDestinationSearch(e.target.value.trim()));

document.addEventListener("click", (e) => {
  if (!e.target.closest("#origin-input") && !e.target.closest("#origin-suggestions")) {
    document.getElementById("origin-suggestions").classList.add("hidden");
  }
  if (!e.target.closest("#destination-input") && !e.target.closest("#destination-suggestions")) {
    document.getElementById("destination-suggestions").classList.add("hidden");
  }
});

document.getElementById("search-route").addEventListener("click", searchRoute);
document.getElementById("swap-stops").addEventListener("click", swapOriginDestination);
document.getElementById("reset-trip").addEventListener("click", resetTrip);
document.getElementById("zoom-in").addEventListener("click", () => map.zoomIn());
document.getElementById("zoom-out").addEventListener("click", () => map.zoomOut());

loadStops();
```

- [ ] **Step 4: Verify no stale references remain**

Run: `grep -n "origin-search\|destination-search\|selectStop\|markerColor\|dedupModeSequence\|circleMarker" web/app.js web/index.html`
Expected: no output (all removed).

- [ ] **Step 5: Commit**

```bash
git add web/index.html web/style.css web/app.js
git commit -m "$(cat <<'EOF'
feat: live OSM autocomplete search and per-leg route rendering

Replaces click-triggered single-match geocoding with a debounced
search-as-you-type dropdown against /geocode/suggest, resolved via
/geocode/resolve on pick. Map no longer plots all 402 stop markers;
routes render as one polyline per leg (mode-colored, casing-style)
with A/B pins and mode-icon transfer markers, plus a per-leg itinerary
in each result card instead of mode-only chips. Adds a static caption
clarifying the recommended-mode line is a mode-choice model output,
not a route suggestion.
EOF
)"
```

---

### Task 5: Full verification

**Files:** none (verification only)

- [ ] **Step 1: Run the full backend test suite**

Run: `pytest -v`
Expected: all tests PASS (core, api, db, data suites combined).

- [ ] **Step 2: Start the Docker stack**

Run: `docker compose up -d --build`
Expected: `api` and `web` containers start; `docker compose ps` shows both `running`/`healthy`.

- [ ] **Step 3: Manual smoke test**

Open `http://localhost:8080` (via the `run` skill, or `open http://localhost:8080` on macOS if browser automation is unavailable in this environment — report explicitly which method was used). Verify:
- Map loads with **no stop markers** — just the basemap.
- Typing 3+ characters into "Titik Asal" shows a dropdown of real place suggestions within ~1s of the last keystroke; clicking one fills the input and pans the map.
- Repeat for "Titik Tujuan".
- Click "Cari Rute": result cards show a per-leg breakdown (route/corridor names, e.g. "Feeder Koridor 1 (6 menit)", not just "BRT"), map shows an A pin, a B pin, colored polylines per leg, and small mode icons at transfer points (if the route has any transfers).
- Clicking a non-active result card re-renders the map to that route's legs/pins/icons and updates the bottom stat card.
- The "Moda direkomendasikan" line is followed by the new caption ("Berdasarkan model pilihan moda...").
- Query a real long-distance OD pair (e.g. two stops far apart on the same BRT corridor) and confirm `Biaya` in the stat card is a small flat-looking number (thousands of Rp), not inflated into the hundreds of thousands.

- [ ] **Step 4: Tear down**

Run: `docker compose down`
