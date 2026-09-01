# API Contract — FastAPI Service

Base URL (local Docker): `http://localhost:8000`

## `GET /health`

Liveness check.

**200**
```json
{"status": "ok"}
```

## `GET /routes`

List all corridors (for clients to know what modes/routes exist).

**200**
```json
[
  {"id": 1, "name": "Feeder Koridor 1", "mode": "Angkot"},
  {"id": 11, "name": "LRT Sumsel", "mode": "LRT"}
]
```

## `GET /stops`

List stops, for clients to pick valid `origin`/`destination`.

**Query params:** `route` (optional, filter by route name), `mode` (optional, `LRT`|`Angkot`|`BRT`)

**200**
```json
[
  {
    "stop_id": "Feeder_Koridor_1_1",
    "name": "Talang Kelapa ATS (Up Point)",
    "route": "Feeder Koridor 1",
    "mode": "Angkot",
    "lat": -2.94493176,
    "lon": 104.6871163
  }
]
```

## `GET /geocode`

Proxies OSM Nominatim server-side and snaps the top result to the nearest real stop — used by the GUI's place-name search (`web/app.js`). Clients never call Nominatim directly.

**Note:** this stack is intended for localhost-only demo use. `/geocode` proxies unrated requests to the public Nominatim API — do not expose this endpoint on a public interface without adding rate limiting, or Nominatim may block this server's IP per their usage policy.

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

**External service note:** each leg's `geometry` is fetched server-side from OSRM's public demo server (`router.project-osrm.org`) — same PoC/demo-only caveat as Nominatim (free, keyless, rate-limited; do not expose this endpoint publicly without adding rate limiting). A failed/slow OSRM request never fails the request — the affected leg's `geometry` is `null` and clients should fall back to drawing a straight line between `from_lat`/`from_lon` and `to_lat`/`to_lon` for that leg.

## `GET /recommendations`

Core endpoint — wraps `TransportIntegrationSystem.get_recommendations()`.

**Query params:**

| Param | Type | Required | Default | Notes |
|---|---|---|---|---|
| `origin` | string | yes | — | must be a valid `stop_id` |
| `destination` | string | yes | — | must be a valid `stop_id` |
| `k` | int | no | 3 | number of alternative routes |
| `w_time` | float | no | 1.5 | Dijkstra weight — time |
| `w_cost` | float | no | 0.5 | Dijkstra weight — cost |
| `w_transfer` | float | no | 1.0 | Dijkstra weight — transfer penalty |
| `w_comfort` | float | no | 0.0 | Dijkstra weight — comfort bonus (subtracted from weight; higher `comfort_level` edges become more attractive) |
| `w_accessibility` | float | no | 0.0 | Dijkstra weight — accessibility bonus (subtracted from weight; higher `accessibility_level` edges become more attractive) |
| `origin_lat` | float | no | — | real picked origin coordinate (from a `/geocode/suggest` pick); with `origin_lon`, adds Walking access edges from this point to every stop within `ACCESS_EGRESS_RADIUS_METERS`, so Dijkstra can choose the best boarding stop rather than always the single nearest one |
| `origin_lon` | float | no | — | see `origin_lat` |
| `destination_lat` | float | no | — | real picked destination coordinate; with `destination_lon`, adds Walking egress edges from every nearby stop to this point (same multi-candidate mechanism as `origin_lat`) |
| `destination_lon` | float | no | — | see `destination_lat` |

Customizable weights map to 6 GUI-facing presets (Tercepat, Termurah, Transfer Paling Sedikit, Seimbang, Paling Nyaman, Ramah Difabel — see `web/app.js`'s `WEIGHT_PRESETS`), extending beyond prompt §3's original "time-conscious / budget-conscious / accessibility-focused" 3-parameter concept with two additional first-class dimensions (`w_comfort`/`w_accessibility`) — see `docs/rule.md` §5 for why. Defaults and the cost-normalization divisor were retuned 2026-07-27 (`docs/rule.md` §3) so the 6 presets actually diverge from each other instead of converging on the same route.

**200 — success** (route(s) found)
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

**200 — no route found** (valid stop IDs, but disconnected in the graph)
```json
{
  "status": "error",
  "message": "No routes available between origin and destination",
  "recommendations": []
}
```
Kept as HTTP 200 deliberately: the request itself was well-formed, "no path exists" is a legitimate business outcome, not a client error (matches prompt §5 Case 1 response shape exactly).

**400 — invalid stop id**
```json
{"detail": "Unknown stop_id: 'not_a_real_stop'"}
```
(FastAPI's standard validation-error shape — this *is* a client error: they asked for a stop that doesn't exist.)

**422** — missing/malformed query params (FastAPI default, e.g. `k` not an int).

## Notes

- Every successful `/recommendations` call (both `status: success` and `status: error`) is persisted to `recommendation_history` (see `db_design.md`) — origin, destination, k, weights, and the full response body.
- No auth in Phase 1 (see `system_architecture.md` §7 Non-Goals).
- `mode_probabilities` always has exactly 3 keys (`LRT`, `Angkot`, `Kendaraan_Pribadi`) regardless of which real transit modes the route actually used — this is inherited from the fixed 3-alternative MNL choice set in the original research spec (see `rule.md` §4).
