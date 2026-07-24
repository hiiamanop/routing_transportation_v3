# Realistic Private-Vehicle Fare, Door-to-Door Walking Legs, and Road-Snapped Route Geometry Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace `Kendaraan_Pribadi`'s hardcoded zero cost with a GoRide-tariff-based estimate, add real access/egress walking legs so the trip reflects the user's actual picked point (not the snapped stop), and render route polylines snapped to real road geometry via OSRM instead of straight lines between stops.

**Architecture:** `core/constants.py` gains GoRide tariff constants; `core/integration.py`'s MNL cost formula and `get_recommendations` (new optional walk-distance/time params, merged into each route's legs before MNL scoring) do the door-to-door math — `core/dijkstra.py` is untouched. `api/main.py` computes the real walk distances via haversine from new optional lat/lon query params, and enriches every leg in the JSON response with resolved coordinates and OSRM-fetched road geometry (a new proxy, mirroring the existing Nominatim proxy pattern). `web/app.js` sends the picked coordinates and renders using the enriched per-leg data instead of `stopsById` lookups.

**Tech Stack:** Python 3, FastAPI, pytest, vanilla JS, Leaflet.js 1.9.4, OSRM public demo server (`router.project-osrm.org`, no API key).

## Global Constraints

- MNL beta parameters and the 3-alternative choice set remain frozen (`docs/rule.md` §5) — only the `Kendaraan_Pribadi` cost **input** changes, never the model coefficients.
- `Kendaraan_Pribadi`'s distance/time basis stays `route.total_distance_km` (unchanged) — access/egress walking legs apply only to the transit alternatives (`LRT`/`Angkot` MNL attributes), not to `Kendaraan_Pribadi`.
- `Route.path` stays a stop-id list — access/egress legs are not woven into it. `core/dijkstra.py` and `core/integration.py` gain no dependency on `Stop`/lat-lon data; only `api/main.py` (which already does haversine work) touches coordinates.
- Access/egress walking legs count toward `transfers` exactly like any other mode boundary (via the existing `_count_transfers` helper, no special-casing) — confirmed decision, not an oversight.
- LRT legs get road-snapped via OSRM's "driving" profile too (not left as straight lines), despite trains not literally following roads — confirmed decision, for visual consistency.
- OSRM's public demo server is free/keyless/rate-limited, PoC-only — same usage caveat as Nominatim. A failed/slow OSRM call must never fail the whole `/recommendations` request; the affected leg's `geometry` is `null` and the frontend falls back to a straight line for that leg only.
- GoRide Zona I tariff uses the **lower bound** of the published range: base fare Rp8.000 for distance ≤4km, then Rp2.000/km for distance beyond 4km (confirmed decision).

---

### Task 1: GoRide-based `Kendaraan_Pribadi` cost formula

**Files:**
- Modify: `core/constants.py`
- Modify: `core/integration.py`
- Modify: `tests/core/test_integration.py`
- Modify: `docs/rule.md`

**Interfaces:**
- Consumes: nothing new.
- Produces: `KENDARAAN_PRIBADI_BASE_FARE_RP`, `KENDARAAN_PRIBADI_BASE_DISTANCE_KM`, `KENDARAAN_PRIBADI_PER_KM_RP` constants (used only within this task — Task 2 doesn't touch cost).

- [ ] **Step 1: Write the failing tests**

Add to `tests/core/test_integration.py`'s import line (currently `from core.dijkstra import Edge`), add `Route`:

```python
from core.dijkstra import Edge, Route
```

Add these tests (anywhere after the existing tests):

```python
def _make_route(total_distance_km):
    return Route(
        path=["A", "B"],
        mode_sequence=["LRT"],
        total_time=10,
        total_cost=3000,
        total_distance_km=total_distance_km,
        transfers=0,
        comfort_level=4.5,
        accessibility=4.5,
        weight=1.0,
        legs=[],
    )


def test_kendaraan_pribadi_cost_flat_within_base_distance():
    attrs = TransportIntegrationSystem._attributes_by_mode(_make_route(total_distance_km=3.0))

    assert attrs["Kendaraan_Pribadi"]["cost"] == 8000


def test_kendaraan_pribadi_cost_flat_exactly_at_base_distance():
    attrs = TransportIntegrationSystem._attributes_by_mode(_make_route(total_distance_km=4.0))

    assert attrs["Kendaraan_Pribadi"]["cost"] == 8000


def test_kendaraan_pribadi_cost_scales_beyond_base_distance():
    attrs = TransportIntegrationSystem._attributes_by_mode(_make_route(total_distance_km=10.0))

    assert attrs["Kendaraan_Pribadi"]["cost"] == 20000  # 8000 + (10-4)*2000
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/core/test_integration.py -v`
Expected: the 3 new tests FAIL with `AssertionError` (current code always produces `cost == 0`).

- [ ] **Step 3: Add the GoRide tariff constants**

In `core/constants.py`, replace lines 22-27 (the `Kendaraan Pribadi` comment block and its 3 constants) with:

```python
# Kendaraan Pribadi (private car) MNL alternative — not in the transit
# network at all. Speed is a PoC assumption (user-approved: 25 km/h).
# Cost estimated via GoRide (ride-hailing) Zona I tariff — lower bound of
# the published range, not a fabricated number — see docs/rule.md §5.
KENDARAAN_PRIBADI_SPEED_KMH = 25
KENDARAAN_PRIBADI_COMFORT = 4.5
KENDARAAN_PRIBADI_ACCESSIBILITY = 5.0
KENDARAAN_PRIBADI_BASE_FARE_RP = 8000
KENDARAAN_PRIBADI_BASE_DISTANCE_KM = 4
KENDARAAN_PRIBADI_PER_KM_RP = 2000
```

- [ ] **Step 4: Implement the cost formula**

In `core/integration.py`, update the import block (currently lines 6-10):

```python
from core.constants import (
    KENDARAAN_PRIBADI_ACCESSIBILITY,
    KENDARAAN_PRIBADI_BASE_DISTANCE_KM,
    KENDARAAN_PRIBADI_BASE_FARE_RP,
    KENDARAAN_PRIBADI_COMFORT,
    KENDARAAN_PRIBADI_PER_KM_RP,
    KENDARAAN_PRIBADI_SPEED_KMH,
)
```

Replace `_attributes_by_mode` (currently lines 90-113):

```python
    @staticmethod
    def _attributes_by_mode(route: Route) -> Dict[str, Dict[str, float]]:
        """Per-mode MNL inputs — see docs/rule.md §5 for why LRT/Angkot share
        the realized route's attributes while Kendaraan_Pribadi gets its own
        distance-based estimate (GoRide-tariff cost, not fabricated)."""
        transit_attrs = {
            "time": route.total_time,
            "cost": route.total_cost,
            "comfort": route.comfort_level,
            "accessibility": route.accessibility,
            "transfers": route.transfers,
        }
        pribadi_distance_km = route.total_distance_km
        if pribadi_distance_km <= KENDARAAN_PRIBADI_BASE_DISTANCE_KM:
            pribadi_cost = KENDARAAN_PRIBADI_BASE_FARE_RP
        else:
            pribadi_cost = KENDARAAN_PRIBADI_BASE_FARE_RP + (
                pribadi_distance_km - KENDARAAN_PRIBADI_BASE_DISTANCE_KM
            ) * KENDARAAN_PRIBADI_PER_KM_RP
        pribadi_attrs = {
            "time": pribadi_distance_km / KENDARAAN_PRIBADI_SPEED_KMH * 60,
            "cost": pribadi_cost,
            "comfort": KENDARAAN_PRIBADI_COMFORT,
            "accessibility": KENDARAAN_PRIBADI_ACCESSIBILITY,
            "transfers": 0,
        }
        return {
            "LRT": transit_attrs,
            "Angkot": transit_attrs,
            "Kendaraan_Pribadi": pribadi_attrs,
        }
```

- [ ] **Step 5: Run tests to verify they pass**

Run: `pytest tests/core/test_integration.py -v`
Expected: all PASS.

- [ ] **Step 6: Run the full core test suite to check for regressions**

Run: `pytest tests/core/ -v`
Expected: all PASS (this changes MNL utility inputs, so `Kendaraan_Pribadi`'s probability share will shift in any existing test that inspects `mode_probabilities`, but no existing test asserts an exact `Kendaraan_Pribadi` probability value — confirm this holds).

- [ ] **Step 7: Update `docs/rule.md` §5**

In `docs/rule.md`, replace the `Kendaraan_Pribadi` bullet and the constants bullet directly after it (currently the two lines):

```markdown
  - `Kendaraan_Pribadi`: `time = distance_km_total / 25 (km/h) * 60`, **`cost = 0`** (bukan ditebak — user eksplisit minta jangan asal-asalan soal biaya kendaraan pribadi, jadi term biaya di-nolkan, bukan diisi angka fiktif), `comfort = 4.5`, `accessibility = 5.0` (dari appendix §15 prompt), `transfers = 0` (mobil pribadi tidak pernah transfer).
  - Konstanta ini ada di `core/constants.py` (`KENDARAAN_PRIBADI_SPEED_KMH = 25`, dst).
```

with:

```markdown
  - `Kendaraan_Pribadi`: `time = distance_km_total / 25 (km/h) * 60`, **`cost`** = estimasi tarif GoRide (ojek online) Zona I (keputusan 2026-07-24, menggantikan `cost = 0` sebelumnya): flat `Rp8.000` untuk jarak ≤4km, lalu `Rp8.000 + (distance_km - 4) * Rp2.000` untuk jarak di atas 4km — batas bawah rentang tarif resmi Zona I (Sumatra), bukan angka ditebak. `comfort = 4.5`, `accessibility = 5.0` (dari appendix §15 prompt), `transfers = 0` (mobil pribadi tidak pernah transfer).
  - Konstanta ini ada di `core/constants.py` (`KENDARAAN_PRIBADI_SPEED_KMH = 25`, `KENDARAAN_PRIBADI_BASE_FARE_RP = 8000`, `KENDARAAN_PRIBADI_BASE_DISTANCE_KM = 4`, `KENDARAAN_PRIBADI_PER_KM_RP = 2000`).
```

- [ ] **Step 8: Commit**

```bash
git add core/constants.py core/integration.py tests/core/test_integration.py docs/rule.md
git commit -m "$(cat <<'EOF'
feat: replace Kendaraan_Pribadi cost=0 with GoRide Zona I tariff estimate

The MNL model's private-vehicle cost was hardcoded to 0. Replaced with a
distance-based estimate using GoRide's published Zona I (Sumatra) tariff
lower bound: flat Rp8.000 for the first 4km, then Rp2.000/km beyond —
a real, defensible number instead of an arbitrary zero. MNL beta
parameters and choice set are untouched (docs/rule.md §5).
EOF
)"
```

---

### Task 2: Access/egress walking legs in `core/integration.py`

**Files:**
- Modify: `core/integration.py`
- Modify: `tests/core/test_integration.py`
- Modify: `docs/rule.md`

**Interfaces:**
- Consumes: `Leg`, `Route`, `_count_transfers` from `core/dijkstra.py` (the latter is a module-private helper reused across sibling modules in the same `core` package — existing project convention, not a new pattern).
- Produces: `TransportIntegrationSystem.get_recommendations(origin, destination, k=3, origin_walk_distance_km=0, origin_walk_time_minutes=0, destination_walk_distance_km=0, destination_walk_time_minutes=0)` — the 4 new params, all defaulting to `0` (backward compatible). Consumed by Task 3 (`api/main.py`).

- [ ] **Step 1: Write the failing tests**

Add to `tests/core/test_integration.py` (after the Task 1 tests):

```python
def test_access_leg_prepended_and_included_in_total_time_and_transfers():
    edges = [make_edge("A", "B", "LRT", 8)]
    system = TransportIntegrationSystem(edges)

    rec = system.get_recommendations(
        "A", "B", k=1, origin_walk_distance_km=0.5, origin_walk_time_minutes=6,
    )[0]

    assert rec.legs[0].mode == "Walking"
    assert rec.legs[0].route == "Access"
    assert rec.legs[0].from_stop == "origin"
    assert rec.legs[0].to_stop == "A"
    assert rec.legs[0].cost_rp == 0
    assert rec.total_time == pytest.approx(8 + 6)
    assert rec.transfers == 1  # Walking -> LRT


def test_egress_leg_appended_and_included_in_total_time_and_transfers():
    edges = [make_edge("A", "B", "LRT", 8)]
    system = TransportIntegrationSystem(edges)

    rec = system.get_recommendations(
        "A", "B", k=1, destination_walk_distance_km=0.3, destination_walk_time_minutes=4,
    )[0]

    assert rec.legs[-1].mode == "Walking"
    assert rec.legs[-1].route == "Egress"
    assert rec.legs[-1].from_stop == "B"
    assert rec.legs[-1].to_stop == "destination"
    assert rec.total_time == pytest.approx(8 + 4)
    assert rec.transfers == 1  # LRT -> Walking


def test_no_walk_params_produces_no_access_egress_legs():
    edges = [make_edge("A", "B", "LRT", 8)]
    system = TransportIntegrationSystem(edges)

    rec = system.get_recommendations("A", "B", k=1)[0]

    assert len(rec.legs) == 1
    assert rec.legs[0].mode == "LRT"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/core/test_integration.py -v`
Expected: the first 2 new tests FAIL with `TypeError: get_recommendations() got an unexpected keyword argument 'origin_walk_distance_km'`; the third PASSES already (matches current behavior — confirms backward compatibility is the baseline, not a new requirement to build).

- [ ] **Step 3: Implement the access/egress leg merging**

In `core/integration.py`, update the import line for `core.dijkstra` (currently `from core.dijkstra import DijkstraRouteSearch, Edge, Leg, Route`):

```python
from core.dijkstra import DijkstraRouteSearch, Edge, Leg, Route, _count_transfers
```

Add `from dataclasses import dataclass, replace` (currently `from dataclasses import dataclass` — add `replace`).

Add a new module-level function, placed after the `Recommendation` dataclass and before `TransportIntegrationSystem`:

```python
def _with_access_egress_legs(
    route: Route,
    origin_walk_distance_km: float,
    origin_walk_time_minutes: float,
    destination_walk_distance_km: float,
    destination_walk_time_minutes: float,
) -> Route:
    """Prepend/append Walking legs for the real origin/destination point ->
    nearest-stop distance, so total_time/transfers/mode_sequence reflect
    the door-to-door trip, not just the transit segment — see docs/rule.md
    §4 for why these count as ordinary transfers, no special-casing."""
    if not origin_walk_time_minutes and not destination_walk_time_minutes:
        return route

    legs = list(route.legs)
    mode_sequence = list(route.mode_sequence)
    total_time = route.total_time

    if origin_walk_time_minutes:
        legs.insert(
            0,
            Leg(
                mode="Walking", route="Access", from_stop="origin", to_stop=route.path[0],
                distance_km=origin_walk_distance_km, time_minutes=origin_walk_time_minutes, cost_rp=0,
            ),
        )
        mode_sequence.insert(0, "Walking")
        total_time += origin_walk_time_minutes

    if destination_walk_time_minutes:
        legs.append(
            Leg(
                mode="Walking", route="Egress", from_stop=route.path[-1], to_stop="destination",
                distance_km=destination_walk_distance_km, time_minutes=destination_walk_time_minutes, cost_rp=0,
            ),
        )
        mode_sequence.append("Walking")
        total_time += destination_walk_time_minutes

    return replace(
        route,
        legs=legs,
        mode_sequence=mode_sequence,
        total_time=total_time,
        transfers=_count_transfers(mode_sequence),
    )
```

Update `get_recommendations` (currently lines 52-88):

```python
    def get_recommendations(
        self, origin: str, destination: str, k: int = 3,
        origin_walk_distance_km: float = 0, origin_walk_time_minutes: float = 0,
        destination_walk_distance_km: float = 0, destination_walk_time_minutes: float = 0,
    ) -> List[Recommendation]:
        routes = self.dijkstra.find_k_shortest_paths(origin, destination, k)
        routes = [
            _with_access_egress_legs(
                route, origin_walk_distance_km, origin_walk_time_minutes,
                destination_walk_distance_km, destination_walk_time_minutes,
            )
            for route in routes
        ]

        scored = []
        for route in routes:
            probabilities = self.mnl.calculate_probabilities(self._attributes_by_mode(route))
            recommended_mode = self.mnl.get_recommended_mode(probabilities)
            confidence = probabilities[recommended_mode]
            efficiency = 1.0 / (1.0 + route.weight)
            score = efficiency * confidence
            scored.append((score, route, probabilities, recommended_mode, confidence))

        scored.sort(key=lambda item: item[0], reverse=True)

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

(Only the `routes = [...]` extension step is new; the rest of the method body is unchanged from its current form — it already operates on `route` from the extended list.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/core/test_integration.py -v`
Expected: all PASS.

- [ ] **Step 5: Run the full core test suite to check for regressions**

Run: `pytest tests/core/ -v`
Expected: all PASS.

- [ ] **Step 6: Update `docs/rule.md` §4**

In `docs/rule.md`, add a new bullet at the end of §4 (Transfer Edge Generation), after the existing "Radius 400m adalah default..." bullet:

```markdown
- **Access/egress walking legs (keputusan 2026-07-24)**: leg jalan kaki dari titik asal/tujuan ASLI user (bukan halte terdekat) ke halte pertama/terakhir **bukan** bagian dari graph Dijkstra — dibangun terpisah di `core/integration.py::_with_access_egress_legs` dari jarak/waktu yang dihitung `api/main.py` (haversine ke stop terdekat, kecepatan `WALKING_SPEED_KMH` yang sama dengan transfer edge). Leg ini dihitung sebagai transfer biasa di `transfers` (lewat `_count_transfers` yang sama, tanpa pengecualian) — keputusan eksplisit, bukan oversight.
```

- [ ] **Step 7: Commit**

```bash
git add core/integration.py tests/core/test_integration.py docs/rule.md
git commit -m "$(cat <<'EOF'
feat: add access/egress walking legs for the real origin/destination point

get_recommendations() now accepts optional origin/destination walk
distance and time, and prepends/appends a Walking leg for each before
MNL scoring — so total_time, transfers, and mode-choice probabilities
reflect the real door-to-door trip from where the user actually is,
not just the transit segment starting at the nearest stop. Access/egress
legs count toward transfers like any other mode boundary (docs/rule.md
§4). Defaults to 0 (no legs added) for full backward compatibility.
EOF
)"
```

---

### Task 3: Wire real coordinates into `/recommendations`

**Files:**
- Modify: `api/main.py`
- Modify: `tests/api/test_main.py`
- Modify: `docs/API_contract.md`

**Interfaces:**
- Consumes: `TransportIntegrationSystem.get_recommendations`'s 4 new params from Task 2; `WALKING_SPEED_KMH` from `core/constants.py` (already exists); `haversine_km` (already imported in `api/main.py`).
- Produces: `/recommendations` accepts `origin_lat`, `origin_lon`, `destination_lat`, `destination_lon` (all optional floats). Consumed by Task 4 (geometry enrichment needs these same points) and Task 5 (frontend sends them).

- [ ] **Step 1: Write the failing tests**

Add to `tests/api/test_main.py` (after `test_recommendations_includes_legs`):

```python
def test_recommendations_with_origin_point_adds_access_leg(client):
    test_client, _ = client
    response = test_client.get(
        "/recommendations",
        params={
            "origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1,
            "origin_lat": -2.905, "origin_lon": 104.705,
        },
    )

    assert response.status_code == 200
    legs = response.json()["recommendations"][0]["legs"]
    assert legs[0]["mode"] == "Walking"
    assert legs[0]["route"] == "Access"
    assert legs[0]["from_stop"] == "origin"


def test_recommendations_with_destination_point_adds_egress_leg(client):
    test_client, _ = client
    response = test_client.get(
        "/recommendations",
        params={
            "origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1,
            "destination_lat": -2.915, "destination_lon": 104.705,
        },
    )

    assert response.status_code == 200
    legs = response.json()["recommendations"][0]["legs"]
    assert legs[-1]["mode"] == "Walking"
    assert legs[-1]["route"] == "Egress"
    assert legs[-1]["to_stop"] == "destination"
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/api/test_main.py -v`
Expected: the 2 new tests FAIL — `/recommendations` currently ignores unknown query params (FastAPI drops them silently since they're not declared), so no access/egress leg is added and `legs[0]["mode"]` is `"Angkot"` instead of `"Walking"`.

- [ ] **Step 3: Wire the new query params**

In `api/main.py`, update the import line (currently `from core.dijkstra import Edge`):

```python
from core.constants import WALKING_SPEED_KMH
from core.dijkstra import Edge
```

Update the `/recommendations` handler signature and body (currently lines 180-200):

```python
@app.get("/recommendations")
def get_recommendations(
    request: Request,
    origin: str,
    destination: str,
    k: int = 3,
    w_time: float = 1.0,
    w_cost: float = 0.5,
    w_transfer: float = 5.0,
    origin_lat: Optional[float] = None,
    origin_lon: Optional[float] = None,
    destination_lat: Optional[float] = None,
    destination_lon: Optional[float] = None,
):
    stop_by_id = request.app.state.stop_by_id
    if origin not in stop_by_id:
        raise HTTPException(status_code=400, detail=f"Unknown stop_id: {origin!r}")
    if destination not in stop_by_id:
        raise HTTPException(status_code=400, detail=f"Unknown stop_id: {destination!r}")

    origin_walk_distance_km = origin_walk_time_minutes = 0.0
    if origin_lat is not None and origin_lon is not None:
        origin_stop = stop_by_id[origin]
        origin_walk_distance_km = haversine_km(origin_lat, origin_lon, origin_stop.lat, origin_stop.lon)
        origin_walk_time_minutes = origin_walk_distance_km / WALKING_SPEED_KMH * 60

    destination_walk_distance_km = destination_walk_time_minutes = 0.0
    if destination_lat is not None and destination_lon is not None:
        destination_stop = stop_by_id[destination]
        destination_walk_distance_km = haversine_km(
            destination_lat, destination_lon, destination_stop.lat, destination_stop.lon
        )
        destination_walk_time_minutes = destination_walk_distance_km / WALKING_SPEED_KMH * 60

    edges: list[Edge] = request.app.state.edges
    system = TransportIntegrationSystem(
        edges, w_time=w_time, w_cost=w_cost, w_transfer=w_transfer, stop_ids=stop_by_id.keys()
    )
    recommendations = system.get_recommendations(
        origin, destination, k=k,
        origin_walk_distance_km=origin_walk_distance_km,
        origin_walk_time_minutes=origin_walk_time_minutes,
        destination_walk_distance_km=destination_walk_distance_km,
        destination_walk_time_minutes=destination_walk_time_minutes,
    )
```

(The rest of the function — building `body`, calling `_persist_history`, returning — is unchanged in this task; Task 4 modifies the `body` construction.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/api/test_main.py -v`
Expected: all PASS.

- [ ] **Step 5: Run the full API test suite to check for regressions**

Run: `pytest tests/api/ -v`
Expected: all PASS.

- [ ] **Step 6: Update `docs/API_contract.md`**

In `docs/API_contract.md`, add 4 rows to the `/recommendations` query params table (currently ending with the `w_transfer` row):

```markdown
| `origin_lat` | float | no | — | real picked origin coordinate (from a `/geocode/suggest` pick); with `origin_lon`, adds a Walking access leg from this point to the `origin` stop |
| `origin_lon` | float | no | — | see `origin_lat` |
| `destination_lat` | float | no | — | real picked destination coordinate; with `destination_lon`, adds a Walking egress leg from the `destination` stop to this point |
| `destination_lon` | float | no | — | see `destination_lat` |
```

- [ ] **Step 7: Commit**

```bash
git add api/main.py tests/api/test_main.py docs/API_contract.md
git commit -m "$(cat <<'EOF'
feat: accept real origin/destination coordinates in /recommendations

New optional origin_lat/origin_lon/destination_lat/destination_lon
query params. When given, the API computes the walking distance/time
from that real point to the resolved stop (haversine, same
WALKING_SPEED_KMH as transfer edges) and passes it into
TransportIntegrationSystem.get_recommendations, which adds the
access/egress leg. Omitting them preserves the old snap-to-stop-only
behavior.
EOF
)"
```

---

### Task 4: Road-snapped geometry via OSRM

**Files:**
- Modify: `api/main.py`
- Modify: `tests/api/test_main.py`
- Create: `tests/api/test_geometry.py`
- Modify: `docs/API_contract.md`

**Interfaces:**
- Consumes: `origin_lat`/`origin_lon`/`destination_lat`/`destination_lon` from Task 3; `stop_by_id` (already in `api/main.py`).
- Produces: every leg in `/recommendations`'s JSON response gains `from_lat`, `from_lon`, `to_lat`, `to_lon`, `geometry` (list of `[lat, lon]` or `null`). Consumed by Task 5 (`web/app.js`).

- [ ] **Step 1: Write the failing tests**

Create `tests/api/test_geometry.py`:

```python
import httpx

import api.main


class _FakeOsrmResponse:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self._body


def test_osrm_geometry_flips_lon_lat_to_lat_lon(monkeypatch):
    fake_body = {
        "code": "Ok",
        "routes": [{"geometry": {"coordinates": [[104.7, -2.9], [104.71, -2.91]]}}],
    }
    monkeypatch.setattr(api.main.httpx, "get", lambda *args, **kwargs: _FakeOsrmResponse(fake_body))

    result = api.main._osrm_geometry(-2.9, 104.7, -2.91, 104.71, "foot")

    assert result == [[-2.9, 104.7], [-2.91, 104.71]]


def test_osrm_geometry_returns_none_on_http_error(monkeypatch):
    def boom(*args, **kwargs):
        raise httpx.HTTPError("boom")

    monkeypatch.setattr(api.main.httpx, "get", boom)

    result = api.main._osrm_geometry(-2.9, 104.7, -2.91, 104.71, "foot")

    assert result is None


def test_osrm_geometry_returns_none_on_non_ok_code(monkeypatch):
    monkeypatch.setattr(
        api.main.httpx, "get", lambda *args, **kwargs: _FakeOsrmResponse({"code": "NoRoute"})
    )

    result = api.main._osrm_geometry(-2.9, 104.7, -2.91, 104.71, "foot")

    assert result is None


def test_recommendations_leg_includes_road_geometry_from_osrm(client, monkeypatch):
    test_client, _ = client
    calls = []

    def fake_osrm(from_lat, from_lon, to_lat, to_lon, profile):
        calls.append(profile)
        return [[from_lat, from_lon], [to_lat, to_lon]]

    monkeypatch.setattr(api.main, "_osrm_geometry", fake_osrm)

    response = test_client.get(
        "/recommendations",
        params={"origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1},
    )

    assert response.status_code == 200
    leg = response.json()["recommendations"][0]["legs"][0]
    assert leg["geometry"] == [[-2.9, 104.7], [-2.91, 104.7]]
    assert calls == ["driving"]  # Angkot leg -> driving profile


def test_recommendations_osrm_failure_falls_back_to_null_geometry(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(api.main, "_osrm_geometry", lambda *a, **k: None)

    response = test_client.get(
        "/recommendations",
        params={"origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1},
    )

    assert response.status_code == 200
    assert response.json()["recommendations"][0]["legs"][0]["geometry"] is None


def test_recommendations_walking_leg_uses_foot_profile(client, monkeypatch):
    test_client, _ = client
    calls = []
    monkeypatch.setattr(
        api.main, "_osrm_geometry",
        lambda from_lat, from_lon, to_lat, to_lon, profile: calls.append(profile) or None,
    )

    response = test_client.get(
        "/recommendations",
        params={
            "origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1,
            "origin_lat": -2.905, "origin_lon": 104.705,
        },
    )

    assert response.status_code == 200
    assert calls[0] == "foot"  # access leg (Walking) -> foot profile
```

Update `tests/api/test_main.py`'s `test_recommendations_includes_legs` (currently asserting the bare 7-field leg shape) to mock geometry and expect the enriched shape:

```python
def test_recommendations_includes_legs(client, monkeypatch):
    test_client, _ = client
    import api.main

    monkeypatch.setattr(api.main, "_osrm_geometry", lambda *args, **kwargs: None)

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
            "from_lat": -2.9,
            "from_lon": 104.7,
            "to_lat": -2.91,
            "to_lon": 104.7,
            "geometry": None,
        }
    ]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/api/test_geometry.py tests/api/test_main.py -v`
Expected: `test_geometry.py`'s tests FAIL with `AttributeError: module 'api.main' has no attribute '_osrm_geometry'`; `test_recommendations_includes_legs` FAILS on the dict equality (missing the new keys).

- [ ] **Step 3: Implement OSRM geometry fetching and leg enrichment**

In `api/main.py`, add after the existing `_geocode_suggestions_via_nominatim` function (before `def _nearest_stop`):

```python
OSRM_BASE_URL = "https://router.project-osrm.org/route/v1"


@lru_cache(maxsize=1024)
def _osrm_geometry(from_lat: float, from_lon: float, to_lat: float, to_lon: float, profile: str) -> Optional[list]:
    """Fetch a road-snapped path from the public OSRM demo server. Returns a
    list of [lat, lon] pairs, or None if the request fails — this is a
    visual enhancement, not a data-correctness requirement, so callers must
    fall back to a straight line rather than propagate the failure."""
    try:
        response = httpx.get(
            f"{OSRM_BASE_URL}/{profile}/{from_lon},{from_lat};{to_lon},{to_lat}",
            params={"overview": "full", "geometries": "geojson"},
            timeout=3.0,
        )
        response.raise_for_status()
        body = response.json()
        if body.get("code") != "Ok":
            return None
        coordinates = body["routes"][0]["geometry"]["coordinates"]
        return [[lat, lon] for lon, lat in coordinates]  # GeoJSON is [lon, lat]; flip for Leaflet
    except (httpx.HTTPError, KeyError, IndexError, TypeError):
        return None


def _leg_profile(mode: str) -> str:
    return "foot" if mode == "Walking" else "driving"


def _enrich_leg(leg, stop_by_id, origin_point, destination_point) -> dict:
    """Resolve a Leg's endpoint coordinates (real stop, or the request's
    origin/destination point for synthetic access/egress endpoints) and
    attach a road-snapped geometry."""

    def _coords(stop_id):
        if stop_id == "origin" and origin_point is not None:
            return origin_point
        if stop_id == "destination" and destination_point is not None:
            return destination_point
        stop = stop_by_id[stop_id]
        return (stop.lat, stop.lon)

    from_lat, from_lon = _coords(leg.from_stop)
    to_lat, to_lon = _coords(leg.to_stop)
    geometry = _osrm_geometry(from_lat, from_lon, to_lat, to_lon, _leg_profile(leg.mode))

    return {
        **vars(leg),
        "from_lat": from_lat, "from_lon": from_lon,
        "to_lat": to_lat, "to_lon": to_lon,
        "geometry": geometry,
    }
```

Update the `/recommendations` handler's response-building (currently the `if recommendations:` block):

```python
    origin_point = (origin_lat, origin_lon) if origin_lat is not None and origin_lon is not None else None
    destination_point = (
        (destination_lat, destination_lon)
        if destination_lat is not None and destination_lon is not None
        else None
    )

    if recommendations:
        recommendations_json = []
        for rec in recommendations:
            rec_dict = vars(rec).copy()
            rec_dict["legs"] = [
                _enrich_leg(leg, stop_by_id, origin_point, destination_point) for leg in rec.legs
            ]
            recommendations_json.append(rec_dict)
        body = {
            "status": "success",
            "origin": origin,
            "destination": destination,
            "recommendations": recommendations_json,
        }
    else:
        body = {
            "status": "error",
            "message": "No routes available between origin and destination",
            "recommendations": [],
        }
```

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/api/test_geometry.py tests/api/test_main.py -v`
Expected: all PASS.

- [ ] **Step 5: Run the full API test suite to check for regressions**

Run: `pytest tests/api/ -v`
Expected: all PASS.

- [ ] **Step 6: Update `docs/API_contract.md`**

Replace the `/recommendations` example's `legs` array (currently 2 entries with just `mode`/`route`/`from_stop`/`to_stop`/`distance_km`/`time_minutes`/`cost_rp`) with the enriched shape:

```json
      "legs": [
        {
          "mode": "Angkot",
          "route": "Feeder Koridor 1",
          "from_stop": "Feeder_Koridor_1_1",
          "to_stop": "Feeder_Koridor_1_8",
          "distance_km": 3.1,
          "time_minutes": 14.0,
          "cost_rp": 5000,
          "from_lat": -2.9449,
          "from_lon": 104.6871,
          "to_lat": -2.9502,
          "to_lon": 104.6933,
          "geometry": [[-2.9449, 104.6871], [-2.9465, 104.6890], [-2.9502, 104.6933]]
        },
        {
          "mode": "LRT",
          "route": "LRT Sumsel",
          "from_stop": "LRT_Sumsel_2",
          "to_stop": "LRT_Sumsel_9",
          "distance_km": 6.4,
          "time_minutes": 28.3,
          "cost_rp": 3000,
          "from_lat": -2.9510,
          "from_lon": 104.7601,
          "to_lat": -2.9812,
          "to_lon": 104.7755,
          "geometry": null
        }
      ],
```

Add a note directly below the existing `/geocode` Nominatim usage-policy note (same section pattern), as a new subsection right before `## GET /recommendations`:

```markdown
**External service note:** each leg's `geometry` is fetched server-side from OSRM's public demo server (`router.project-osrm.org`) — same PoC/demo-only caveat as Nominatim (free, keyless, rate-limited; do not expose this endpoint publicly without adding rate limiting). A failed/slow OSRM request never fails the request — the affected leg's `geometry` is `null` and clients should fall back to drawing a straight line between `from_lat`/`from_lon` and `to_lat`/`to_lon` for that leg.
```

- [ ] **Step 7: Commit**

```bash
git add api/main.py tests/api/test_geometry.py tests/api/test_main.py docs/API_contract.md
git commit -m "$(cat <<'EOF'
feat: enrich recommendation legs with coordinates and OSRM road geometry

Every leg in /recommendations now carries from_lat/from_lon/to_lat/to_lon
(resolved from the real stop, or the request's origin/destination point
for synthetic access/egress legs) and a road-snapped geometry fetched
from OSRM's public demo server — "foot" profile for Walking legs,
"driving" for every transit mode including LRT. OSRM failures degrade
gracefully to a null geometry rather than failing the request.
EOF
)"
```

---

### Task 5: Frontend — real coordinates and road-snapped rendering

**Files:**
- Modify: `web/app.js`

**Interfaces:**
- Consumes: `place.lat`/`place.lon` from `/geocode/suggest` results (already available in `selectSuggestion`); the enriched leg shape (`from_lat`/`from_lon`/`to_lat`/`to_lon`/`geometry`) from Task 4's `/recommendations` response.
- Produces: nothing consumed elsewhere — final, user-facing task. No automated tests (documented project convention — `web/` has no JS test framework); verified in Task 6's manual smoke test.

- [ ] **Step 1: Add origin/destination point state**

In `web/app.js`, update the state block (currently lines 32-37):

```javascript
let stopsById = {};
let originId = null;
let destinationId = null;
let originPoint = null;
let destinationPoint = null;
let routeLayers = [];
let lastRecommendations = [];
let suggestionRequestId = { origin: 0, destination: 0 };
```

- [ ] **Step 2: Keep the real picked point in `selectSuggestion`**

Update `selectSuggestion` (currently lines 124-145) — add the two `Point` assignments alongside the existing `Id` assignments:

```javascript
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
    originPoint = { lat: place.lat, lon: place.lon };
  } else {
    destinationId = result.stop_id;
    destinationPoint = { lat: place.lat, lon: place.lon };
  }
  map.panTo([stop.lat, stop.lon]);
}
```

- [ ] **Step 3: Swap and reset the new state alongside the existing state**

Update `swapOriginDestination` (currently lines 57-62):

```javascript
function swapOriginDestination() {
  const originInput = document.getElementById("origin-input");
  const destinationInput = document.getElementById("destination-input");
  [originId, destinationId] = [destinationId, originId];
  [originPoint, destinationPoint] = [destinationPoint, originPoint];
  [originInput.value, destinationInput.value] = [destinationInput.value, originInput.value];
}
```

Update `resetTrip` (currently lines 64-73):

```javascript
function resetTrip() {
  originId = null;
  destinationId = null;
  originPoint = null;
  destinationPoint = null;
  document.getElementById("origin-input").value = "";
  document.getElementById("destination-input").value = "";
  document.getElementById("origin-suggestions").classList.add("hidden");
  document.getElementById("destination-suggestions").classList.add("hidden");
  clearMessage();
  clearRoutes();
}
```

- [ ] **Step 4: Send the real coordinates on search**

Update `searchRoute` (currently lines 282-307) — replace the `url` construction:

```javascript
async function searchRoute() {
  clearMessage();
  if (!originId || !destinationId) {
    showMessage("Pilih titik asal dan tujuan terlebih dahulu.");
    return;
  }
  clearRoutes();

  let url = `${API_BASE}/recommendations?origin=${encodeURIComponent(originId)}&destination=${encodeURIComponent(destinationId)}&k=3`;
  if (originPoint) {
    url += `&origin_lat=${originPoint.lat}&origin_lon=${originPoint.lon}`;
  }
  if (destinationPoint) {
    url += `&destination_lat=${destinationPoint.lat}&destination_lon=${destinationPoint.lon}`;
  }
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
```

- [ ] **Step 5: Render using the API's enriched coordinates instead of `stopsById` lookups**

Replace `drawLegPolyline`, `drawTransferIcon`, `drawRoutePin`, and `drawRoute` (currently lines 155-207) with:

```javascript
function drawLegPolyline(leg, isActive) {
  const latlngs =
    leg.geometry && leg.geometry.length > 0
      ? leg.geometry
      : [
          [leg.from_lat, leg.from_lon],
          [leg.to_lat, leg.to_lon],
        ];
  const color = MODE_COLORS[leg.mode] || "#6b7280";
  const polyline = L.polyline(latlngs, {
    color,
    weight: isActive ? ACTIVE_WEIGHT : INACTIVE_WEIGHT,
    opacity: isActive ? 1 : INACTIVE_OPACITY,
    dashArray: leg.mode === "Walking" ? "4 8" : null,
    lineCap: "round",
    lineJoin: "round",
  }).addTo(map);
  routeLayers.push(polyline);
}

function drawTransferIcon(lat, lon, mode) {
  const color = MODE_COLORS[mode] || "#6b7280";
  const icon = L.divIcon({
    className: "",
    html: `<div class="transfer-icon" style="background:${color}"><span class="material-symbols-outlined" style="font-size:14px;">${MODE_ICONS[mode] || "commute"}</span></div>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
  });
  routeLayers.push(L.marker([lat, lon], { icon }).addTo(map));
}

function drawRoutePin(lat, lon, label, color) {
  const icon = L.divIcon({
    className: "",
    html: `<div class="route-pin" style="background:${color}"><span>${label}</span></div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 28],
  });
  routeLayers.push(L.marker([lat, lon], { icon }).addTo(map));
}

function drawRoute(rec, isActive) {
  rec.legs.forEach((leg) => drawLegPolyline(leg, isActive));
  if (!isActive) return;
  const firstLeg = rec.legs[0];
  const lastLeg = rec.legs[rec.legs.length - 1];
  drawRoutePin(firstLeg.from_lat, firstLeg.from_lon, "A", "#16a34a");
  drawRoutePin(lastLeg.to_lat, lastLeg.to_lon, "B", "#8B0000");
  for (let i = 1; i < rec.legs.length; i++) {
    drawTransferIcon(rec.legs[i].from_lat, rec.legs[i].from_lon, rec.legs[i].mode);
  }
}
```

This removes `web/app.js`'s dependency on `stopsById` for map-drawing entirely — the API now supplies every coordinate a leg needs directly, so `drawRoute`'s A/B pins naturally land on the real picked point (when `originPoint`/`destinationPoint` were sent and an access/egress leg exists) or the nearest stop (when they weren't) without the frontend needing to branch on which case it is. `stopsById` remains in use elsewhere (`selectSuggestion`'s `stop.name` lookup, `loadStops`).

- [ ] **Step 6: Verify no stale references remain**

Run: `grep -n "stopsById\[leg\.\|stopsById\[stopId\]\|stopsById\[rec\.path" web/app.js`
Expected: no output (confirms `drawLegPolyline`/`drawTransferIcon`/`drawRoutePin`/`drawRoute` no longer reach into `stopsById`).

- [ ] **Step 7: Commit**

```bash
git add web/app.js
git commit -m "$(cat <<'EOF'
feat: send real picked coordinates and render road-snapped route geometry

selectSuggestion keeps the picked place's lat/lon (originPoint/
destinationPoint) alongside the resolved stop id, and searchRoute sends
them to /recommendations so the backend can add access/egress walking
legs. Map rendering now uses each leg's API-supplied coordinates and
road-snapped geometry directly instead of looking stops up by id — A/B
pins land on the real picked point when available, polylines follow
real roads instead of cutting straight lines between stops.
EOF
)"
```

---

### Task 6: Full verification

**Files:** none (verification only)

- [ ] **Step 1: Run the full backend test suite**

Run: `pytest -v`
Expected: all tests PASS.

- [ ] **Step 2: Start the Docker stack**

Run: `docker compose up -d --build`
Expected: `api` and `web` containers running.

- [ ] **Step 3: Verify the fare and access-leg fix against the live stack**

```bash
curl -s "http://localhost:8000/geocode/suggest?q=Talang" -o /tmp/suggest.json
python3 -c "import json; d=json.load(open('/tmp/suggest.json')); print(d[0])"
```

Pick the first result's `lat`/`lon`, then:

```bash
curl -s "http://localhost:8000/recommendations?origin=Feeder_Koridor_1_1&destination=Teman_Bus_Koridor_2_45&k=1&origin_lat=<lat>&origin_lon=<lon>" -o /tmp/rec.json
python3 -c "
import json
d = json.load(open('/tmp/rec.json'))
rec = d['recommendations'][0]
print('total_time:', rec['total_time'])
print('kendaraan_pribadi prob:', rec['mode_probabilities']['Kendaraan_Pribadi'])
for leg in rec['legs']:
    print(leg['mode'], leg['route'], leg.get('geometry') is not None, leg['cost_rp'])
"
```

Expected: the first leg is `mode=Walking, route=Access`; at least one non-Walking leg has a non-null `geometry` (a list of multiple `[lat, lon]` points, not just 2 — confirms OSRM actually returned a road path, not a passthrough).

- [ ] **Step 4: Manual GUI smoke test**

Open `http://localhost:8080` (via the `run` skill, or `open http://localhost:8080` on macOS if browser automation is unavailable — report explicitly which method was used). Verify:
- Search an origin/destination, request a route.
- The "A" pin sits at the searched location (not snapped onto a halte), with a short walking segment connecting it to the first real stop.
- Route lines visibly bend along streets instead of cutting straight through blocks/buildings.
- The stat card's "Biaya" for `Kendaraan_Pribadi`-recommended results is no longer 0 (check via the mode-probabilities line, or temporarily inspect the network response) — should be a GoRide-like figure (thousands to tens of thousands of Rp depending on distance).

- [ ] **Step 5: Tear down**

Run: `docker compose down`
