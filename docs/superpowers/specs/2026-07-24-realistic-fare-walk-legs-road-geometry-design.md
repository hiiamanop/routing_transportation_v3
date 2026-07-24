# Design: Realistic Private-Vehicle Fare, Door-to-Door Walking Legs, and Road-Snapped Route Geometry

**Date**: 2026-07-24
**Status**: Approved

## Purpose

Three related refinements found while using the live GUI:

1. **`Kendaraan_Pribadi` cost is currently hardcoded to 0.** Replace it with a distance-based estimate using GoRide's published Zona I (Sumatra) tariff structure, so the MNL mode-choice comparison uses a real, defensible number instead of an artificial zero.
2. **Origin/destination search silently snaps the user's picked point to the nearest stop**, treating "where you actually are" as if it were the stop itself — losing the walk between them. Instead, keep the real picked point as the true origin/destination and add explicit walking legs from/to the nearest stop, so total time, cost, and the transfer count reflect the real door-to-door trip (confirmed: access/egress walks count as ordinary transfers via the existing `_count_transfers` logic, no special-casing).
3. **Route polylines are straight lines between stop coordinates**, not the actual road path. Snap each leg's line to real road geometry via a routing engine: "foot" profile for Walking legs, "driving" profile for every transit mode including LRT (confirmed: LRT gets road-snapped too, for visual consistency, despite trains not literally following roads).

## Non-goals

- MNL beta parameters and the 3-alternative choice set remain frozen (`docs/rule.md` §5, unchanged) — only the `Kendaraan_Pribadi` **cost input** changes, not the model's coefficients.
- `Kendaraan_Pribadi`'s distance/time basis stays `route.total_distance_km` (the transit path's distance, an existing approximation) — not extended to include the walking-access legs, since a private car doesn't need to walk to a bus stop. Only the transit alternatives' `total_time`/`transfers` gain the access/egress legs.
- `Route.path` (the stop-id list used internally by Dijkstra) is unchanged — access/egress legs are not woven into it. The API response layer, not the core algorithm, carries the real origin/destination coordinates.
- `core/dijkstra.py` and `core/integration.py` gain **no new dependency on `Stop`/lat-lon data** — they keep operating on plain distances/times/stop-ids handed to them, preserving the existing layering (pure graph/MNL math vs. `api/main.py`'s "real world" glue, which already does haversine and external-service work).
- OSRM's public demo server (`router.project-osrm.org`) is a free, keyless, rate-limited public service — same usage-policy caveat as Nominatim (PoC/demo use only, not for production traffic). If it's slow or down, we fall back to a straight line per leg rather than failing the whole recommendation — consistent with the existing geocode error-handling philosophy.
- No new UI controls — this is entirely a data-accuracy and rendering-fidelity change; existing GUI interactions (autocomplete, result cards, stat card) are unchanged in *shape*, just fed better data.

## Architecture

```
core/constants.py     GoRide Zona I tariff constants:
                       KENDARAAN_PRIBADI_BASE_FARE_RP = 8000
                       KENDARAAN_PRIBADI_BASE_DISTANCE_KM = 4
                       KENDARAAN_PRIBADI_PER_KM_RP = 2000

core/integration.py    _attributes_by_mode's Kendaraan_Pribadi cost formula:
                       flat KENDARAAN_PRIBADI_BASE_FARE_RP for distance <= 4km,
                       plus KENDARAAN_PRIBADI_PER_KM_RP per km beyond that.
                       get_recommendations() gains 4 new optional float params
                       (origin_walk_distance_km, origin_walk_time_minutes,
                       destination_walk_distance_km, destination_walk_time_minutes,
                       all default 0) — when non-zero, a Walking leg is
                       prepended/appended to each route's legs BEFORE MNL
                       scoring, and mode_sequence/total_time/transfers are
                       recomputed from the extended leg list so MNL sees the
                       real door-to-door attributes.

api/main.py            /recommendations gains optional origin_lat, origin_lon,
                       destination_lat, destination_lon query params (floats).
                       When given, the handler computes
                       origin_walk_distance_km/time_minutes via haversine_km
                       between that point and the origin stop's coordinates
                       (WALKING_SPEED_KMH, already in core/constants.py) —
                       same for destination — and passes them into
                       system.get_recommendations(...).
                       New: per-leg road geometry enrichment. Before returning
                       the response, each leg (including the new access/egress
                       Walking legs) gets its endpoint coordinates resolved
                       (stop_by_id lookup for real stops; the request's
                       origin_lat/lon or destination_lat/lon for the synthetic
                       "origin"/"destination" endpoints) and a road-snapped
                       geometry fetched from OSRM — "foot" profile for Walking
                       legs, "driving" for every other mode. This enrichment
                       produces plain dicts (not raw Leg instances) with the
                       extra from_lat/from_lon/to_lat/to_lon/geometry fields;
                       core dataclasses (Leg, Route, Recommendation) are not
                       changed to carry coordinates — that stays an API-layer
                       concern.

web/app.js             selectSuggestion() keeps the picked place's lat/lon in
                       new originPoint/destinationPoint state (alongside the
                       existing originId/destinationId) and sends them as the
                       new query params on /recommendations. drawLegPolyline
                       uses leg.geometry (array of [lat, lon]) when present,
                       falling back to a straight line between leg.from_lat/
                       from_lon and leg.to_lat/to_lon otherwise. A/B pins move
                       to the real origin/destination coordinates (from
                       originPoint/destinationPoint) instead of the nearest
                       stop's coordinates.
```

## Components

### `core/constants.py`

```python
# GoRide (ride-hailing) Zona I (Sumatra/Jawa luar Jabodetabek/Bali) tariff —
# used as a realistic, non-fabricated Kendaraan_Pribadi cost estimate.
# Lower bound of the published range (2026-07-24 decision, docs/rule.md §5).
KENDARAAN_PRIBADI_BASE_FARE_RP = 8000
KENDARAAN_PRIBADI_BASE_DISTANCE_KM = 4
KENDARAAN_PRIBADI_PER_KM_RP = 2000
```

### `core/integration.py`

`_attributes_by_mode`'s `pribadi_attrs["cost"]` becomes:

```python
distance_km = route.total_distance_km
if distance_km <= KENDARAAN_PRIBADI_BASE_DISTANCE_KM:
    pribadi_cost = KENDARAAN_PRIBADI_BASE_FARE_RP
else:
    pribadi_cost = KENDARAAN_PRIBADI_BASE_FARE_RP + (
        distance_km - KENDARAAN_PRIBADI_BASE_DISTANCE_KM
    ) * KENDARAAN_PRIBADI_PER_KM_RP
```

`get_recommendations` signature grows:

```python
def get_recommendations(
    self, origin: str, destination: str, k: int = 3,
    origin_walk_distance_km: float = 0, origin_walk_time_minutes: float = 0,
    destination_walk_distance_km: float = 0, destination_walk_time_minutes: float = 0,
) -> List[Recommendation]:
```

Each found `route` is extended (new helper, e.g. `_with_access_egress_legs`) before MNL scoring:
- If `origin_walk_time_minutes > 0`: prepend `Leg(mode="Walking", route="Access", from_stop="origin", to_stop=route.path[0], distance_km=origin_walk_distance_km, time_minutes=origin_walk_time_minutes, cost_rp=0)` to `legs`, prepend `"Walking"` to `mode_sequence`.
- If `destination_walk_time_minutes > 0`: append the mirrored egress leg (`from_stop=route.path[-1], to_stop="destination"`), append `"Walking"` to `mode_sequence`.
- `total_time += origin_walk_time_minutes + destination_walk_time_minutes`.
- `transfers = _count_transfers(new_mode_sequence)` (reuse the existing helper from `core/dijkstra.py`, already imported or import it).
- `total_cost`, `comfort_level`, `accessibility` unaffected (walking legs cost 0 and aren't folded into the existing comfort/accessibility averaging — that averaging is over Dijkstra edges, not legs, and stays untouched).
- `path` unaffected (stays the stop-id list Dijkstra produced).

This extended route is what both MNL scoring (`_attributes_by_mode`) and the final `Recommendation` construction use — so `Recommendation.total_time`, `.transfers`, `.legs`, and `.mode_sequence` all reflect the door-to-door trip, and `Recommendation.recommended_mode`/`.confidence` are computed against those real attributes too.

### `api/main.py`

`/recommendations` signature gains:

```python
def get_recommendations(
    request: Request, origin: str, destination: str, k: int = 3,
    w_time: float = 1.0, w_cost: float = 0.5, w_transfer: float = 5.0,
    origin_lat: Optional[float] = None, origin_lon: Optional[float] = None,
    destination_lat: Optional[float] = None, destination_lon: Optional[float] = None,
):
```

Before calling `system.get_recommendations`, if `origin_lat`/`origin_lon` are both given, compute:

```python
origin_stop = stop_by_id[origin]
origin_walk_distance_km = haversine_km(origin_lat, origin_lon, origin_stop.lat, origin_stop.lon)
origin_walk_time_minutes = origin_walk_distance_km / WALKING_SPEED_KMH * 60
```

(mirrored for destination; `WALKING_SPEED_KMH` imported from `core/constants.py`, `haversine_km` already imported from `data/graph_builder.py`). Pass these into `system.get_recommendations(...)`; default to 0 when the lat/lon params are omitted (backward compatible — old behavior if a caller doesn't send them).

**Road geometry enrichment** — new helper:

```python
OSRM_BASE_URL = "https://router.project-osrm.org/route/v1"

@lru_cache(maxsize=1024)
def _osrm_geometry(from_lat: float, from_lon: float, to_lat: float, to_lon: float, profile: str) -> Optional[list]:
    """Fetch a road-snapped path from the public OSRM demo server. Returns a
    list of [lat, lon] pairs, or None if the request fails — callers must
    fall back to a straight line, never raise past this point (this is a
    visual enhancement, not a data-correctness requirement, unlike geocoding)."""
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

In the `/recommendations` handler, when building `body["recommendations"]`, replace the plain `vars(rec)` per recommendation with a version whose `legs` are built via `_enrich_leg`:

```python
origin_point = (origin_lat, origin_lon) if origin_lat is not None and origin_lon is not None else None
destination_point = (destination_lat, destination_lon) if destination_lat is not None and destination_lon is not None else None

recommendations_json = []
for rec in recommendations:
    rec_dict = vars(rec).copy()
    rec_dict["legs"] = [_enrich_leg(leg, stop_by_id, origin_point, destination_point) for leg in rec.legs]
    recommendations_json.append(rec_dict)
```

(`_persist_history`'s `jsonable_encoder` call already handles this shape fine — it's now plain dicts all the way down, even easier to serialize than before.)

### `web/app.js`

- New state: `let originPoint = null; let destinationPoint = null;` (each `{lat, lon}` or `null`).
- `selectSuggestion(place, targetField)`: in addition to setting `originId`/`destinationId`, set `originPoint`/`destinationPoint = { lat: place.lat, lon: place.lon }`.
- `resetTrip()`: also reset `originPoint`/`destinationPoint` to `null`.
- `searchRoute()`: append `&origin_lat=...&origin_lon=...&destination_lat=...&destination_lon=...` to the `/recommendations` URL when `originPoint`/`destinationPoint` are set.
- `drawLegPolyline(leg, isActive)`: use `leg.geometry` (array of `[lat, lon]`) as the polyline's latlngs when present and non-empty; otherwise fall back to the existing 2-point straight line using `leg.from_lat/from_lon`/`leg.to_lat/to_lon` (no more `stopsById` lookup needed for polyline endpoints — the API now supplies coordinates directly).
- `drawRoute(rec, isActive)`: A/B pins use `originPoint`/`destinationPoint` (when set) instead of `stopsById[rec.path[0]]`/`stopsById[rec.path[rec.path.length-1]]`, so the pin sits at the real picked location, not the snapped stop.
- `describeLeg(leg)`: unchanged (still "Jalan kaki X menit" for any Walking leg, including the new access/egress ones — no new copy needed, YAGNI).

## Data Flow

`/geocode/suggest` → user picks → frontend keeps `{lat, lon}` in `originPoint`/`destinationPoint` **and** calls `/geocode/resolve` to get the nearest `stop_id` (still required — Dijkstra needs a graph node to start/end at) → `searchRoute()` calls `/recommendations?origin=<stop_id>&origin_lat=&origin_lon=&destination=...&destination_lat=&destination_lon=...` → backend computes the transit route, prepends/appends access/egress Walking legs using the real points, re-derives `total_time`/`transfers`/`mode_sequence` from the extended leg list, scores MNL against those real attributes, then enriches every leg (including the new ones) with coordinates + OSRM road geometry → single JSON response → frontend draws it all.

## Error Handling

Extends the existing table:

| Case | Trigger | Behavior |
|---|---|---|
| OSRM unreachable/slow/malformed response | `_osrm_geometry` catches `httpx.HTTPError`/`KeyError`/`IndexError`/`TypeError` | Returns `None`; that leg's `geometry` is `null` in the response; frontend draws a straight line for that leg only — rest of the route renders normally, no error banner (this is a rendering nicety, not a data-correctness failure) |
| `origin_lat`/`origin_lon` given but malformed (non-float) | FastAPI query validation | 422, existing default behavior, unchanged |
| Only one of `origin_lat`/`origin_lon` given (partial pair) | N/A | Treated as "not given" (`origin_point = None` requires both) — no access leg added, existing snap-to-stop-only behavior for that endpoint |

## Testing

- `tests/core/test_integration.py`: Kendaraan_Pribadi cost formula — distance ≤ 4km → flat Rp8.000; distance > 4km → Rp8.000 + (distance-4)×Rp2.000. Access/egress leg tests: `get_recommendations` with non-zero `origin_walk_time_minutes` prepends a Walking leg and increases `total_time`/`transfers` correctly; zero (default) params produce no access legs (backward compatible, matches current test expectations unchanged).
- `tests/api/test_main.py`: `/recommendations` with `origin_lat`/`origin_lon`/`destination_lat`/`destination_lon` returns legs with `from_lat`/`from_lon`/`to_lat`/`to_lon`/`geometry` keys; omitting them still returns a valid response (backward compatible) with no access/egress legs; a mocked-failing OSRM call still returns 200 with `geometry: null` on the affected leg (never a 502 — this must not be able to fail the whole request).
- Frontend: manual smoke test (existing convention) — confirm A/B pins sit at the picked location (not the stop), confirm walking legs to/from the pin appear in the itinerary, confirm route lines visibly follow streets rather than cutting straight through blocks.

## Docs to update

- `docs/rule.md` §5: document the new `Kendaraan_Pribadi` cost formula (GoRide Zona I lower-bound, replacing the old "cost = 0" rule) and why (2026-07-24 decision, real published tariff instead of an arbitrary zero).
- `docs/rule.md` §4 (transfer edge generation) or a new bullet near it: document that access/egress walking legs are now a first-class concept in `Recommendation.legs`, generated outside the Dijkstra graph (not graph edges), and that they count toward `transfers` like any other mode boundary — a deliberate 2026-07-24 decision, not an oversight.
- `docs/API_contract.md`: document the 4 new optional `/recommendations` query params, the enriched leg shape (`from_lat`/`from_lon`/`to_lat`/`to_lon`/`geometry`), and the new external dependency (OSRM public demo server) alongside the existing Nominatim note.
- `docs/system_architecture.md`: if it lists external services (Nominatim), add OSRM there too.
