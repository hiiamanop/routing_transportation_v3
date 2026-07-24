# Design: Route Fare Accuracy, Per-Leg Itinerary, and OSM Autocomplete Search

**Date**: 2026-07-24
**Status**: Approved

## Purpose

Three related fixes to the route-search GUI (`web/`) and its backend (`core/`, `api/`), found while dogfooding the GUI built in the prior two plans on this branch:

1. **Fare calculation bug**: `total_cost` currently sums a mode's flat `cost_rp` once per stop-to-stop hop instead of once per ride, inflating a real query to Rp268.000. Fix: charge each mode's flat cost once per contiguous ride (leg), not per hop — matching how Trans Musi/BRT flat fares actually work.
2. **Opaque route breakdown**: the GUI only ever showed mode-level chips (`BRT → Walking → BRT`), hiding which corridor (e.g. "Teman Bus Koridor 1" vs "Koridor 3") each BRT leg actually is. Fix: expose a proper per-leg itinerary (route/corridor name, from/to stop, duration) from the backend and render it as a Google-Maps-style step list.
3. **Search UX**: origin/destination search currently requires typing a full query and clicking a button, which returns exactly one nearest-stop match with no visibility into what was matched. Fix: live-typing autocomplete against OSM (Nominatim), letting the user pick from multiple real place suggestions.

## Non-goals

- **MNL model is untouched.** `docs/rule.md` §5 locks the beta parameters and the `Kendaraan_Pribadi` cost=0 rule as frozen research inputs ("β tidak diubah... jangan re-estimasi"). The near-100% `Kendaraan_Pribadi` recommendation this produces is an accepted property of the approved model, not a bug — only its GUI presentation changes (an explanatory caption), never the calculation.
- **No road-snapped polylines.** We still only have stop lat/lon, not street geometry. "Google-Maps-style" here means visual treatment (casing, rounded joins, per-leg coloring, transfer icons) applied to straight segments between real stop coordinates — not routing through actual streets.
- **`find_k_shortest_paths`'s remove-and-repeat algorithm is unchanged.** Only the cost accumulated *during* a search, and the leg list built *after* a route is found, change.
- **Click-to-pick-on-map is removed, not replaced.** Per your answer, autocomplete becomes the only way to set origin/destination; the old marker-click `selectStop` interaction and the "coba klik langsung di peta" fallback message are deleted, not migrated.
- **No new geocoding provider.** Still Nominatim, still proxied server-side with the existing `User-Agent` + caching pattern.

## Architecture

```
core/dijkstra.py    Leg dataclass; _search charges cost_rp once per leg (not per
                     hop) for both the priority-queue weight and the reported
                     total_cost; Route gains legs: List[Leg], built by grouping
                     the final path/modes by contiguous mode-run and looking up
                     each edge's `route` name from the graph.
core/integration.py Recommendation gains legs: List[Leg] (passthrough from Route).
api/main.py          /recommendations response includes legs per route.
                     New GET /geocode/suggest?q=  -> up to 5 raw Nominatim
                     candidates (name + lat/lon), no nearest-stop resolution.
                     New GET /geocode/resolve?lat=&lon= -> nearest-stop lookup
                     only (reuses existing _nearest_stop), no Nominatim call.
web/index.html       Remove #origin-search/#destination-search buttons; inputs
                     get a suggestion-dropdown container each.
web/app.js           Debounced live suggestions, resolve-on-pick, per-leg
                     polylines + transfer icons, per-leg itinerary rendering,
                     Kendaraan_Pribadi caption. loadStops() keeps fetching
                     /stops (needed for names/coords) but stops plotting
                     circle markers.
web/style.css        Suggestion dropdown styling, transfer-icon marker style,
                     route casing style.
```

## Components

### `core/dijkstra.py`

New dataclass:

```python
@dataclass
class Leg:
    mode: str
    route: str          # corridor name, e.g. "Teman Bus Koridor 1"; "Transfer" for Walking
    from_stop: str
    to_stop: str
    distance_km: float
    time_minutes: float
    cost_rp: float
```

`Route` gains `legs: List[Leg]`.

**Cost fix** (in `_search`'s edge-relaxation loop): a route change always passes through a generated Walking transfer edge (`build_transfer_edges` only connects stops of *different* routes), so a contiguous run in `modes` already corresponds to exactly one route — the same boundary check `_count_transfers` uses (`modes[-1] != edge.mode`, or `modes` empty) tells us whether this edge starts a new leg. Reuse that check to compute `added_cost`:

```python
is_new_leg = not modes or modes[-1] != edge.mode
added_cost = edge.cost_rp if is_new_leg else 0
```

`added_cost` replaces `edge.cost_rp` both in the `calculate_weight(...)` call (so the search itself optimizes on the corrected cost, not the inflated per-hop figure) and in the `total_cost` accumulator. This is the minimal fix: it touches only the cost term, not time/transfer handling.

**Leg construction**: after a route is found (in `_search`'s success branch, using the final `path`/`modes`), walk `path`/`modes` in one pass, grouping consecutive same-mode indices into a leg. For each group, look up the actual `Edge` for each hop via `graph[from_stop]` (matching `to_stop` and `mode`) to read its `.route`, sum `.distance_km`/`.time_minutes`, and use the mode's flat `cost_rp` once. `Route.total_cost` becomes `sum(leg.cost_rp for leg in legs)` (equal to the accumulator above, kept as a single source of truth via the same accumulation, not recomputed twice).

### `core/integration.py`

`Recommendation.legs: List[Leg]` — straight passthrough from `route.legs`, no MNL involvement (legs are a Dijkstra-side concept).

### `api/main.py`

- `/recommendations`: each item in `recommendations[]` gains a `legs` array (mode, route, from_stop id + resolved name, to_stop id + resolved name, distance_km, time_minutes, cost_rp).
- `GET /geocode/suggest?q=`: calls Nominatim (`limit=5`, same `User-Agent`, same `, Palembang, Indonesia` suffix, same `@lru_cache` pattern keyed on the raw query) and returns `[{"display_name": ..., "lat": ..., "lon": ...}, ...]` — no nearest-stop resolution here, kept cheap since it fires on every keystroke (debounced).
- `GET /geocode/resolve?lat=&lon=`: calls `_nearest_stop` directly on the given coordinates (no Nominatim round-trip — the frontend already has lat/lon from the chosen suggestion). Same response shape as the current `/geocode`.
- Existing `GET /geocode?q=` stays as-is (still used nowhere by the new frontend, but not removed — no reason to break a working endpoint other tooling might hit; harmless to keep).

### `web/index.html`

- Remove `#origin-search` / `#destination-search` buttons and the "Cari Asal"/"Cari Tujuan" row.
- Add an empty `<div id="origin-suggestions">` / `<div id="destination-suggestions">` absolutely positioned under each input (populated/hidden dynamically by JS; `liquid-glass` dropdown styling).

### `web/app.js`

- `debounce(fn, delay)` helper (small, no dependency).
- `fetchSuggestions(query)` → `GET /geocode/suggest`, renders a list into the relevant dropdown; clicking an item calls `GET /geocode/resolve?lat=&lon=` with that suggestion's coordinates, sets `originId`/`destinationId`, fills the input with the resolved stop's name, closes the dropdown.
- Input `keyup` listeners (debounced ~400ms, skip if query < 3 chars) replace the old click-triggered `geocode()` / the `origin-search`/`destination-search` button listeners, which are deleted.
- `loadStops()` keeps the `fetch("/stops")` call and keeps populating `stopsById` (still needed for names/coordinates), but drops the `L.circleMarker(...).addTo(map)` / tooltip / click-handler lines — no markers plotted.
- `selectStop(stopId)` (the marker-click handler) is deleted — no longer reachable since markers are gone.
- `drawRoute` is replaced by a per-leg renderer: for each leg, draw a polyline between its from/to stop coordinates (colored by `MODE_COLORS`, walking legs thin/dashed), plus a small `L.divIcon` mode marker at each leg boundary; origin gets an "A" pin, destination gets a "B" pin (both via `L.divIcon`, styled maroon/secondary to match the palette).
- `renderResults` gains a per-leg itinerary block per card (route/corridor name for transit legs, "Jalan kaki X menit" for walking legs, chevron-separated as before but now one row per leg instead of one chip per deduped mode).
- Static caption added under the existing "Moda direkomendasikan" line: e.g. *"Berdasarkan model pilihan moda (bukan rekomendasi rute transit)"* — always shown, not conditional.

### `web/style.css`

- `.suggestion-dropdown` / `.suggestion-item` (liquid-glass list, hover state) for the autocomplete.
- `.transfer-icon` (small circular divIcon wrapper, mode-colored background, white icon) for map transfer markers.
- Leg polyline casing: a thin darker/white outline behind the colored line (two stacked `L.polyline`s per leg, or a single line with `weight`+`opacity` tuned — implementation detail decided during implementation, not load-bearing for the spec).

## Data Flow

**Autocomplete**: keystroke → debounce 400ms → `GET /geocode/suggest?q=` → dropdown list → click → `GET /geocode/resolve?lat=&lon=` → `originId`/`destinationId` set, input filled, dropdown closes.

**Route search**: unchanged trigger (`GET /recommendations?origin=&destination=&k=3`), but each recommendation now carries `legs[]`. `searchRoute()` draws one polyline set per leg (not one per whole route) and calls the new itinerary renderer.

## Error Handling

Extends the existing 4-case table (`docs/superpowers/specs/2026-07-24-route-search-gui-design.md`):

| Case | Trigger | UI behavior |
|---|---|---|
| No suggestions | `/geocode/suggest` returns `[]` | Dropdown shows "Tidak ada saran, coba kata kunci lain." (inside the dropdown, not the main `#message` banner) |
| Suggest service down | `/geocode/suggest` non-2xx | Dropdown closes silently; no banner spam on every keystroke — a transient debounce failure isn't worth interrupting typing |
| Resolve failure | `/geocode/resolve` non-2xx | Reuse existing "Layanan pencarian tempat sedang bermasalah" `#message` banner |
| No route found / origin=destination unset | unchanged | unchanged (existing 2 messages) |

## Testing

- `tests/core/test_dijkstra.py`: new tests — (a) riding 3+ hops on the same route charges the mode's flat cost exactly once, not per-hop; (b) a path crossing two different same-mode routes (via a Walking transfer) charges the flat cost twice; (c) `Route.legs` groups correctly and each leg's `route` name matches the corridor actually ridden; (d) `total_cost == sum(leg.cost_rp for leg in legs)`.
- `tests/core/test_integration.py`: `Recommendation.legs` passthrough test.
- `tests/api/test_geocode.py`: new tests for `/geocode/suggest` (multiple mocked Nominatim results → list response; empty results → `[]`) and `/geocode/resolve` (mocked stops fixture → nearest stop; no Nominatim call made — assert the mock wasn't invoked).
- `tests/api/test_main.py`: `/recommendations` response includes `legs` with expected shape for a known fixture OD pair.
- Frontend: manual smoke test only (existing project convention, no JS test framework) — verify autocomplete dropdown, empty map, per-leg polylines + transfer icons, itinerary breakdown, and the Kendaraan_Pribadi caption via the live Docker stack.

## Docs to update

- `docs/rule.md` §3: add a clarifying line that `cost_rp` is charged once per leg (contiguous ride on one mode/route), not per graph hop — this is a new decision that changes an existing assumption, so per `docs/rule.md` §0's own governance rule it must be updated in the same commit as the code change.
- `docs/API_contract.md`: document `/geocode/suggest`, `/geocode/resolve`, and the `legs` field added to `/recommendations` responses.
- `docs/superpowers/specs/2026-07-24-route-search-gui-design.md`: not modified (historical record of the original design); this spec supersedes its cost/route-display assumptions going forward.
