# Design: Functional Route Preference Tabs (Weight Presets)

**Date**: 2026-07-25
**Status**: Approved (implementation note below — two points were revised during Task 1's execution; this doc has been updated to match the final shipped state, see `docs/rule.md` §5 for the full investigation trail)

**Implementation note (2026-07-25):** two details in this design changed after Task 1 surfaced a real problem via a live sanity check against the full 402-stop dataset (not caught by the small test fixtures used during design):
1. Comfort/accessibility are charged once per **leg** (matching `cost_rp`), not per-edge as originally designed — per-edge charging created an unbounded incentive to add hops (a real query returned a 106-hop route).
2. The "Paling Nyaman"/"Ramah Difabel" preset values below are the **revised** ones (`w_transfer=2.0, w_comfort/w_accessibility=0.4`), not the originally-designed `w_transfer=0.5, w_comfort/w_accessibility=2.0` — the original values let an extra transfer "pay for itself" via the comfort bonus even under per-leg charging. Revised so `w_transfer > max_comfort_level(4.5) × w_comfort`, guaranteeing a transfer can never be bought by comfort alone.

This doc's table and prose below reflect the corrected, shipped state.

## Purpose

While investigating a user-reported "weird detour" route, found that the default Dijkstra weights (`w_time=1.0, w_cost=0.5, w_transfer=5.0`) make the search dominated by transfer-avoidance, not speed — confirmed empirically: a route taking 71 minutes with 2 transfers scores *lower weight* (better) than a genuinely faster 40-minute, 5-transfer alternative, because the time normalization (`/60`) makes each transfer worth roughly "1 hour of travel time" in weight units regardless of `w_transfer`'s value in any reasonable range. This means the GUI's current "Tercepat" (fastest) tab is mislabeled — it doesn't actually optimize for speed.

The GUI already has 4 tab slots ("Tercepat" / "Scenic" / "Eco-friendly" / "Accessible"), 3 of which are non-functional placeholders (per the original GUI spec, since the backend only had one weight scheme). Since `/recommendations` already accepts customizable `w_time`/`w_cost`/`w_transfer` (per the original research prompt §3's "time-conscious / budget-conscious / accessibility-focused" concept), this work replaces the 4 placeholder tabs with 6 real, functional weight presets meaningful to Indonesian public-transit riders, and fixes the "Tercepat" mislabeling as part of the same change.

## Non-goals

- MNL model (beta parameters, `Kendaraan_Pribadi` cost formula, 3-alternative choice set) is untouched — this work only touches the Dijkstra weight function, not mode-choice scoring.
- `find_k_shortest_paths`'s remove-and-repeat algorithm structure is unchanged — only the per-edge weight calculation gains two new optional terms.
- No changes to fare (`cost_rp` accumulation), access/egress leg logic, or OSRM road-geometry rendering — all untouched, this is purely about which path Dijkstra considers "cheapest" for a given user preference.
- Comfort/accessibility already exist as reported fields (`Route.comfort_level`/`.accessibility`, averaged per-edge) — this work makes them *also* first-class Dijkstra search inputs, not just post-hoc averages; the averaging/reporting behavior itself is unchanged.
- No "reliability"/"keandalan" weight — checked, no such concept or data exists anywhere in this codebase or dataset (no on-time-performance/delay data), unlike comfort/accessibility which are real prompt §3 constants. Adding one now would mean fabricating a number, which this project has consistently avoided (e.g. the earlier GoRide-based replacement of a guessed `Kendaraan_Pribadi` cost). Out of scope unless a real data source is found later.

## Decisions carried from brainstorming

- **Deliberate divergence from the original research prompt §3**, which locks the weight function to exactly 3 parameters (`w_time`, `w_cost`, `w_transfer`) and treats "accessibility-focused" as achievable via those 3 alone. This work adds two new first-class weight dimensions (`w_comfort`, `w_accessibility`) so "Paling Nyaman"/"Ramah Difabel" genuinely optimize for `comfort_level`/`accessibility_level` data already present on every edge, rather than being a weaker proxy built from time/cost/transfer alone. Documented in `docs/rule.md`, same pattern as the earlier appendix-cost divergence.
- 6 tabs, replacing the current 4: **Tercepat, Termurah, Transfer Paling Sedikit, Seimbang, Paling Nyaman, Ramah Difabel**. "Seimbang" is the new default (shown active on page load), replacing "Tercepat" as default — "Transfer Paling Sedikit" preserves today's actual default-weight behavior, just honestly labeled.
- Weight presets (verified against real data for the two speed-sensitive ones):

| Preset | w_time | w_cost | w_transfer | w_comfort | w_accessibility |
|---|---|---|---|---|---|
| Tercepat | 1.0 | 0.1 | 0.1 | 0 | 0 |
| Termurah | 0.1 | 2.0 | 0.5 | 0 | 0 |
| Transfer Paling Sedikit | 1.0 | 0.5 | 5.0 | 0 | 0 |
| Seimbang (default) | 1.0 | 0.5 | 1.0 | 0 | 0 |
| Paling Nyaman | 0.5 | 0.2 | 2.0 | 0.4 | 0 |
| Ramah Difabel | 0.5 | 0.2 | 2.0 | 0 | 0.4 |

## Architecture

```
core/dijkstra.py     calculate_weight() gains comfort_level, accessibility_level,
                      w_comfort, w_accessibility params — subtracted from the
                      weight (higher comfort/accessibility -> lower weight ->
                      more attractive edge), applied once per leg (matching
                      cost — see Implementation note above; per-edge was tried
                      first and produced unbounded, pathological routes).
                      DijkstraRouteSearch.__init__
                      gains w_comfort/w_accessibility (default 0 each,
                      preserving current behavior); _search's edge-relaxation
                      loop passes edge.comfort_level/edge.accessibility_level
                      and self.w_comfort/self.w_accessibility into
                      calculate_weight.

core/integration.py  TransportIntegrationSystem.__init__ gains w_comfort/
                      w_accessibility (default 0), passed through to
                      DijkstraRouteSearch. No other change.

api/main.py           /recommendations gains w_comfort, w_accessibility query
                      params (default 0.0 — fully backward compatible),
                      passed to TransportIntegrationSystem.

web/index.html        Tab row expands from 4 to 6 buttons with the new labels;
                      "Seimbang" rendered active by default instead of
                      "Tercepat". Row already has overflow-x-auto (no-scrollbar)
                      from the existing Stitch layout, so 6 tabs fit without a
                      structural change to the container.

web/app.js             New WEIGHT_PRESETS constant (the 6-row table above).
                      Clicking a tab sets an `activePreset` variable and
                      restyles the clicked tab active/others inactive (same
                      visual pattern already used for route-card selection);
                      searchRoute() appends the active preset's 5 weight
                      params to the /recommendations URL. Switching tabs after
                      a search re-runs the search automatically if origin/
                      destination are already set (so the result updates
                      immediately, not just on next manual "Cari Rute" click).
```

## Components

### `core/dijkstra.py`

`calculate_weight` (currently 6 params) becomes:

```python
def calculate_weight(
    time_minutes: float,
    cost_rp: float,
    transfers: int,
    comfort_level: float = 0,
    accessibility_level: float = 0,
    w_time: float = 1.0,
    w_cost: float = 0.5,
    w_transfer: float = 5.0,
    w_comfort: float = 0.0,
    w_accessibility: float = 0.0,
) -> float:
    """Dijkstra weight: time (hours) + cost (thousands of Rp) + transfer
    penalty - comfort/accessibility bonus. Higher comfort/accessibility
    lowers weight (more attractive), scaled the same way transfers are
    (raw units — a comfort_level difference of ~2 between modes is
    comparable in magnitude to one transfer at w_transfer=1.0, verified
    during design)."""
    time_norm = time_minutes / 60
    cost_norm = cost_rp / 1000
    return (
        time_norm * w_time
        + cost_norm * w_cost
        + transfers * w_transfer
        - comfort_level * w_comfort
        - accessibility_level * w_accessibility
    )
```

`DijkstraRouteSearch.__init__` gains `w_comfort: float = 0, w_accessibility: float = 0`, stored as `self.w_comfort`/`self.w_accessibility`.

In `_search`'s edge-relaxation loop, the `calculate_weight(...)` call passes `added_comfort`/`added_accessibility` — leg-boundary-gated by the same `is_new_leg` check as `added_cost` (see Implementation note above) — and `self.w_comfort, self.w_accessibility`. `_search` was also rewritten from Dijkstra to Bellman-Ford during Task 1, since negative edge weights (from the comfort/accessibility bonus) break the correctness of the original visited-set Dijkstra — full detail in `docs/rule.md` §5.

### `core/integration.py`

`TransportIntegrationSystem.__init__` gains `w_comfort: float = 0, w_accessibility: float = 0`, passed straight into the `DijkstraRouteSearch(...)` constructor call alongside the existing `w_time`/`w_cost`/`w_transfer`.

### `api/main.py`

`/recommendations` gains `w_comfort: float = 0.0, w_accessibility: float = 0.0` query params, passed into the `TransportIntegrationSystem(...)` constructor call alongside the existing weight params.

### `web/index.html`

Replace the 4-button filter-tab row (currently "Tercepat" active + 3 disabled placeholders) with 6 buttons: Tercepat, Termurah, Transfer Paling Sedikit, Seimbang, Paling Nyaman, Ramah Difabel — all enabled (`disabled`/`opacity-40`/`title="Segera hadir"` removed, since all 6 are now functional). "Seimbang" gets the active-tab styling by default (`text-secondary border-b-2 border-secondary bg-white/20`) instead of "Tercepat".

### `web/app.js`

```javascript
const WEIGHT_PRESETS = {
  tercepat: { w_time: 1.0, w_cost: 0.1, w_transfer: 0.1, w_comfort: 0, w_accessibility: 0 },
  termurah: { w_time: 0.1, w_cost: 2.0, w_transfer: 0.5, w_comfort: 0, w_accessibility: 0 },
  transfer_sedikit: { w_time: 1.0, w_cost: 0.5, w_transfer: 5.0, w_comfort: 0, w_accessibility: 0 },
  seimbang: { w_time: 1.0, w_cost: 0.5, w_transfer: 1.0, w_comfort: 0, w_accessibility: 0 },
  nyaman: { w_time: 0.5, w_cost: 0.2, w_transfer: 2.0, w_comfort: 0.4, w_accessibility: 0 },
  difabel: { w_time: 0.5, w_cost: 0.2, w_transfer: 2.0, w_comfort: 0, w_accessibility: 0.4 },
};
```

New state: `let activePreset = "seimbang";`. Tab click handler sets `activePreset`, toggles the active-tab CSS classes across all 6 buttons, and — if `originId`/`destinationId` are already set — re-runs `searchRoute()` immediately so switching tabs updates results without requiring a second "Cari Rute" click.

`searchRoute()`'s URL construction appends `&w_time=...&w_cost=...&w_transfer=...&w_comfort=...&w_accessibility=...` from `WEIGHT_PRESETS[activePreset]`.

## Data Flow

Tab click → `activePreset` updated, tab styling updated → if a trip is already set, `searchRoute()` re-fires with the new preset's weights → `/recommendations?...&w_time=&w_cost=&w_transfer=&w_comfort=&w_accessibility=` → `TransportIntegrationSystem` → `DijkstraRouteSearch` search now genuinely optimizes for the selected preference → results re-render as usual (no changes to result-card/map-rendering code — same response shape, just different path chosen).

## Error Handling

No new error cases — `w_comfort`/`w_accessibility` are optional floats with the same FastAPI validation behavior as the existing 3 weight params (422 on malformed value, defaults to 0 when omitted).

## Testing

- `tests/core/test_dijkstra.py`: `calculate_weight` unit tests — comfort/accessibility reduce weight proportionally to their value × the respective w_ param; zero comfort/accessibility (default) leaves weight identical to the pre-this-change formula (regression guard for the existing `test_weight_matches_manual_calculation`, which must keep passing unmodified since it doesn't pass these new params). `DijkstraRouteSearch`-level test: with `w_comfort` high enough, a higher-comfort-but-longer path is preferred over a lower-comfort-but-shorter one (mirrors the existing `test_prefers_lower_weight_over_fewer_hops` pattern).
- `tests/core/test_integration.py`: `TransportIntegrationSystem` passes `w_comfort`/`w_accessibility` through to the underlying search (a fixture with a clear comfort/accessibility difference between two paths, confirm the high-comfort one wins when `w_comfort` is set).
- `tests/api/test_main.py`: `/recommendations` accepts `w_comfort`/`w_accessibility` query params; omitting them preserves current behavior (existing tests without these params must keep passing unmodified).
- Frontend: manual smoke test (existing convention) — confirm all 6 tabs are clickable/enabled, confirm switching tabs re-runs search and changes results (verify against the specific pathological OD pair found during investigation: Feeder_Koridor_1_17 → Teman_Bus_Koridor_2_1 should show a ~71min/2-transfer route under "Transfer Paling Sedikit" but a ~40min/5-transfer route under "Tercepat").

## Docs to update

- `docs/rule.md` §5 (or a new bullet near it): document the deliberate divergence from prompt §3's 3-parameter weight lock — `w_comfort`/`w_accessibility` are new, real Dijkstra search inputs, not a proxy built from the original 3 parameters. Include the empirical finding (transfer penalty dominates time in the default weights) as the motivating evidence.
- `docs/API_contract.md`: add `w_comfort`/`w_accessibility` rows to the `/recommendations` query params table.
- `docs/db_design.md`: update the `weights` JSON column description (currently `{w_time, w_cost, w_transfer}`) to include `w_comfort`/`w_accessibility`.
