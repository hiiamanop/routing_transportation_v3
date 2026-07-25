# Functional Route Preference Tabs Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the GUI's 4 non-functional filter tabs (Tercepat/Scenic/Eco-friendly/Accessible) with 6 real weight-preset tabs (Tercepat, Termurah, Transfer Paling Sedikit, Seimbang, Paling Nyaman, Ramah Difabel), fixing the current mislabeling where "Tercepat" doesn't actually optimize for speed (transfer penalty dominates the weight function), and adding two new first-class Dijkstra weight dimensions (`w_comfort`, `w_accessibility`) so the comfort/accessibility-focused presets genuinely search for those attributes rather than just relabeling the existing 3 parameters.

**Architecture:** `core/dijkstra.py`'s `calculate_weight` and `DijkstraRouteSearch` gain `comfort_level`/`accessibility_level` (per-edge) and `w_comfort`/`w_accessibility` (search-level) — subtracted from weight so higher comfort/accessibility makes an edge more attractive. `core/integration.py` and `api/main.py` thread these two new params straight through, same pattern as the existing 3 weight params. `web/index.html`/`web/app.js` replace the tab row with 6 real, clickable presets that set query params on `/recommendations`.

**Tech Stack:** Python 3, FastAPI, pytest, vanilla JS (unchanged stack).

## Global Constraints

- MNL model (beta parameters, `Kendaraan_Pribadi` cost formula, 3-alternative choice set) is untouched — this plan only touches the Dijkstra weight function.
- Deliberate divergence from the original research prompt §3, which locks the weight function to exactly 3 parameters (`w_time`, `w_cost`, `w_transfer`). `w_comfort`/`w_accessibility` are new, real Dijkstra search inputs — must be documented in `docs/rule.md` as a deliberate decision, not silently added.
- All new weight params (`w_comfort`, `w_accessibility`) default to `0.0` at every layer — zero comfort/accessibility weighting must leave the weight formula numerically identical to the pre-this-plan calculation (regression requirement, not just a nice-to-have).
- No "reliability"/"keandalan" weight — no such data exists in this dataset; out of scope.
- Weight presets (exact values, verified against real data for all 6 — Tercepat/Transfer Paling Sedikit during design; Nyaman/Difabel revised 2026-07-25 after Task 1's implementation surfaced a route-quality bug in the original values, see Task 1's fix history):

| Preset key | Label | w_time | w_cost | w_transfer | w_comfort | w_accessibility |
|---|---|---|---|---|---|---|
| `tercepat` | Tercepat | 1.0 | 0.1 | 0.1 | 0 | 0 |
| `termurah` | Termurah | 0.1 | 2.0 | 0.5 | 0 | 0 |
| `transfer_sedikit` | Transfer Paling Sedikit | 1.0 | 0.5 | 5.0 | 0 | 0 |
| `seimbang` | Seimbang (default) | 1.0 | 0.5 | 1.0 | 0 | 0 |
| `nyaman` | Paling Nyaman | 0.5 | 0.2 | 2.0 | 0.4 | 0 |
| `difabel` | Ramah Difabel | 0.5 | 0.2 | 2.0 | 0 | 0.4 |

`w_transfer=2.0` and `w_comfort`/`w_accessibility=0.4` for the last two presets are deliberately chosen so `w_transfer > max_comfort_level(4.5) × w_comfort` (2.0 > 1.8) — this guarantees an extra transfer never pays for itself purely via the comfort/accessibility bonus (comfort/accessibility can only break ties between otherwise-similar routes, never justify collecting transfers). The original values (`w_transfer=0.5, w_comfort=2.0`) violated this and produced routes with dozens of unnecessary transfers on the real 402-stop network — confirmed both before and after the per-leg-charging fix (Task 1).

---

### Task 1: Add comfort/accessibility weighting to `core/dijkstra.py`

**Files:**
- Modify: `core/dijkstra.py`
- Modify: `tests/core/test_dijkstra.py`
- Modify: `docs/rule.md`

**Interfaces:**
- Consumes: nothing new.
- Produces: `calculate_weight(time_minutes, cost_rp, transfers, comfort_level=0, accessibility_level=0, w_time=1.0, w_cost=0.5, w_transfer=5.0, w_comfort=0.0, w_accessibility=0.0)`; `DijkstraRouteSearch.__init__(edges, w_time=1.0, w_cost=0.5, w_transfer=5.0, w_comfort=0.0, w_accessibility=0.0, stop_ids=None)`. Consumed by Task 2 (`core/integration.py`).

- [ ] **Step 1: Write the failing tests**

In `tests/core/test_dijkstra.py`, update `make_edge` (currently fixed `comfort_level=4.5, accessibility_level=4.5`) to accept them as optional params:

```python
def make_edge(from_stop, to_stop, mode, time_minutes, cost_rp=3000, route="R", comfort_level=4.5, accessibility_level=4.5):
    return Edge(
        from_stop=from_stop,
        to_stop=to_stop,
        mode=mode,
        route=route,
        distance_km=1.0,
        time_minutes=time_minutes,
        cost_rp=cost_rp,
        comfort_level=comfort_level,
        accessibility_level=accessibility_level,
    )
```

Update the import line (currently `from core.dijkstra import DijkstraRouteSearch, Edge, Leg`) to also import `calculate_weight`:

```python
from core.dijkstra import DijkstraRouteSearch, Edge, Leg, calculate_weight
```

Add these tests (anywhere after the existing tests):

```python
def test_calculate_weight_comfort_and_accessibility_reduce_weight():
    base = calculate_weight(10, 1000, 0)
    with_comfort = calculate_weight(10, 1000, 0, comfort_level=4.0, w_comfort=1.0)
    with_accessibility = calculate_weight(10, 1000, 0, accessibility_level=4.0, w_accessibility=1.0)

    assert with_comfort == pytest.approx(base - 4.0)
    assert with_accessibility == pytest.approx(base - 4.0)


def test_calculate_weight_zero_comfort_accessibility_matches_original_formula():
    """Regression guard: default comfort_level/accessibility_level/w_comfort/
    w_accessibility must leave the formula identical to the pre-existing
    time+cost+transfer-only calculation — same figure as
    test_weight_matches_manual_calculation."""
    weight = calculate_weight(18, 3000, 0, w_time=1.0, w_cost=0.5, w_transfer=5.0)

    assert weight == pytest.approx(1.80, abs=0.01)


def test_prefers_higher_comfort_path_when_w_comfort_set():
    edges = [
        make_edge("A", "B", "LRT", 5, cost_rp=1000, comfort_level=2.0),
        make_edge("B", "D", "LRT", 5, cost_rp=1000, comfort_level=2.0),
        make_edge("A", "C", "Angkot", 12, cost_rp=1000, comfort_level=5.0),
        make_edge("C", "D", "Angkot", 12, cost_rp=1000, comfort_level=5.0),
    ]
    search = DijkstraRouteSearch(edges, w_comfort=2.0)

    route = search.find_shortest_path("A", "D")

    # A->C->D is longer (24min vs 10min) but much more comfortable (5.0 vs
    # 2.0 per edge); w_comfort=2.0 is enough for the comfort bonus to
    # outweigh the extra travel time.
    assert route.path == ["A", "C", "D"]


def test_w_comfort_defaults_to_zero_and_does_not_change_existing_behavior():
    edges = [
        make_edge("A", "B", "LRT", 5, cost_rp=1000, comfort_level=2.0),
        make_edge("B", "D", "LRT", 5, cost_rp=1000, comfort_level=2.0),
        make_edge("A", "C", "Angkot", 12, cost_rp=1000, comfort_level=5.0),
        make_edge("C", "D", "Angkot", 12, cost_rp=1000, comfort_level=5.0),
    ]
    search = DijkstraRouteSearch(edges)  # no w_comfort given, defaults to 0

    route = search.find_shortest_path("A", "D")

    # Without w_comfort, the shorter A->B->D path wins on time alone,
    # regardless of the comfort_level difference.
    assert route.path == ["A", "B", "D"]
```

- [ ] **Step 2: Run tests to verify they fail**

Run: `pytest tests/core/test_dijkstra.py -v`
Expected: the 4 new tests FAIL — `test_calculate_weight_comfort_and_accessibility_reduce_weight` and `test_calculate_weight_zero_comfort_accessibility_matches_original_formula` FAIL with `TypeError: calculate_weight() got an unexpected keyword argument 'comfort_level'`; `test_prefers_higher_comfort_path_when_w_comfort_set` FAILS with `TypeError: DijkstraRouteSearch.__init__() got an unexpected keyword argument 'w_comfort'`; `test_w_comfort_defaults_to_zero_and_does_not_change_existing_behavior` currently PASSES already (it's a regression guard against the old behavior via the *current* code path — confirm it stays green after your changes too, not just before).

- [ ] **Step 3: Implement comfort/accessibility weighting**

In `core/dijkstra.py`, replace `calculate_weight` (currently lines 53-64):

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
    lowers weight (more attractive edge) — see docs/rule.md §5 for why
    this deliberately adds two dimensions beyond the original 3-parameter
    weight spec."""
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

Update `DijkstraRouteSearch.__init__` (currently lines 110-131):

```python
    def __init__(
        self,
        edges: List[Edge],
        w_time: float = 1.0,
        w_cost: float = 0.5,
        w_transfer: float = 5.0,
        w_comfort: float = 0.0,
        w_accessibility: float = 0.0,
        stop_ids: Optional[Iterable[str]] = None,
    ):
        """`stop_ids`, if given, are all known stops in the network — not
        just ones that appear in `edges`. Without it, a stop with zero edges
        (e.g. isolated in a small fixture) is indistinguishable from an
        unknown/invalid stop_id and incorrectly raises ValueError instead of
        being treated as unreachable (returns None)."""
        self.w_time = w_time
        self.w_cost = w_cost
        self.w_transfer = w_transfer
        self.w_comfort = w_comfort
        self.w_accessibility = w_accessibility
        self.graph: Dict[str, List[Edge]] = {}
        for edge in edges:
            self.graph.setdefault(edge.from_stop, []).append(edge)
            self.graph.setdefault(edge.to_stop, [])
        for stop_id in stop_ids or []:
            self.graph.setdefault(stop_id, [])
```

Update the `calculate_weight(...)` call inside `_search`'s edge-relaxation loop (currently lines 221-228):

```python
                edge_weight = calculate_weight(
                    edge.time_minutes,
                    added_cost,
                    added_transfer,
                    edge.comfort_level,
                    edge.accessibility_level,
                    self.w_time,
                    self.w_cost,
                    self.w_transfer,
                    self.w_comfort,
                    self.w_accessibility,
                )
```

(Comfort/accessibility are applied on every edge, unconditionally — unlike `added_cost`, which is leg-boundary-gated — since comfort/accessibility are experienced continuously throughout a ride, not charged once at boarding.)

- [ ] **Step 4: Run tests to verify they pass**

Run: `pytest tests/core/test_dijkstra.py -v`
Expected: all tests PASS.

- [ ] **Step 5: Run the full core test suite to check for regressions**

Run: `pytest tests/core/ -v`
Expected: all PASS.

- [ ] **Step 6: Update `docs/rule.md` §5**

In `docs/rule.md`, add a new bullet at the end of §5 (MNL Model Rules), after the existing `Konstanta ini ada di core/constants.py...` line:

```markdown
- **`w_comfort`/`w_accessibility` sebagai dimensi weight baru (keputusan 2026-07-25)**: `core/dijkstra.py::calculate_weight` menambah 2 parameter baru di luar 3 parameter asli prompt §3 (`w_time`/`w_cost`/`w_transfer`) — sengaja menyimpang dari kunci "3 parameter tetap" prompt asli, karena preset "accessibility-focused" via kombinasi 3 parameter lama tidak benar-benar mengoptimalkan `comfort_level`/`accessibility_level` riil (cuma proxy lemah). Ditemukan lewat investigasi: bobot default (`w_transfer=5.0`) membuat pencarian didominasi penghindaran transfer, bukan waktu tempuh — rute 71 menit/2-transfer bisa menang atas rute 40 menit/5-transfer karena normalisasi waktu (`/60`) membuat tiap transfer setara ±1 jam waktu tempuh dalam satuan weight, terlepas dari nilai `w_transfer` yang wajar. `comfort_level`/`accessibility_level` dikurangkan dari weight per-edge (bukan per-leg seperti cost) karena dialami terus-menerus sepanjang perjalanan, bukan sekali saat naik. Default `w_comfort=0, w_accessibility=0` di semua layer — wajib menghasilkan weight identik dengan formula lama saat 0 (lihat `test_calculate_weight_zero_comfort_accessibility_matches_original_formula`).
```

- [ ] **Step 7: Commit**

```bash
git add core/dijkstra.py tests/core/test_dijkstra.py docs/rule.md
git commit -m "$(cat <<'EOF'
feat: add comfort/accessibility as first-class Dijkstra weight dimensions

calculate_weight and DijkstraRouteSearch gain w_comfort/w_accessibility
(default 0, backward compatible), subtracted from weight per-edge so
higher comfort/accessibility makes a path more attractive. Deliberately
diverges from the original 3-parameter (w_time/w_cost/w_transfer) weight
spec — documented in docs/rule.md §5, motivated by an empirical finding
that the default weights are dominated by transfer-avoidance rather than
time, discovered while investigating a user-reported detour route.
EOF
)"
```

---

### Task 2: Thread `w_comfort`/`w_accessibility` through `core/integration.py`

**Files:**
- Modify: `core/integration.py`
- Modify: `tests/core/test_integration.py`

**Interfaces:**
- Consumes: `DijkstraRouteSearch`'s `w_comfort`/`w_accessibility` params from Task 1.
- Produces: `TransportIntegrationSystem.__init__(edges, w_time=1.0, w_cost=0.5, w_transfer=5.0, w_comfort=0.0, w_accessibility=0.0, beta=None, stop_ids=None)`. Consumed by Task 3 (`api/main.py`).

- [ ] **Step 1: Write the failing test**

In `tests/core/test_integration.py`, update `make_edge` (currently fixed `comfort_level=4.5, accessibility_level=4.5`) to accept them as optional params:

```python
def make_edge(from_stop, to_stop, mode, time_minutes, cost_rp=3000, distance_km=1.0, route="R", comfort_level=4.5, accessibility_level=4.5):
    return Edge(
        from_stop=from_stop,
        to_stop=to_stop,
        mode=mode,
        route=route,
        distance_km=distance_km,
        time_minutes=time_minutes,
        cost_rp=cost_rp,
        comfort_level=comfort_level,
        accessibility_level=accessibility_level,
    )
```

Add this test (after the existing tests):

```python
def test_w_comfort_passed_through_to_dijkstra_search():
    edges = [
        make_edge("A", "B", "LRT", 5, cost_rp=1000, comfort_level=2.0),
        make_edge("B", "D", "LRT", 5, cost_rp=1000, comfort_level=2.0),
        make_edge("A", "C", "Angkot", 12, cost_rp=1000, comfort_level=5.0),
        make_edge("C", "D", "Angkot", 12, cost_rp=1000, comfort_level=5.0),
    ]
    system = TransportIntegrationSystem(edges, w_comfort=2.0)

    rec = system.get_recommendations("A", "D", k=1)[0]

    assert rec.path == ["A", "C", "D"]
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/core/test_integration.py::test_w_comfort_passed_through_to_dijkstra_search -v`
Expected: FAIL with `TypeError: TransportIntegrationSystem.__init__() got an unexpected keyword argument 'w_comfort'`

- [ ] **Step 3: Thread the params through**

In `core/integration.py`, update `TransportIntegrationSystem.__init__` (currently lines 91-101):

```python
    def __init__(
        self,
        edges: List[Edge],
        w_time: float = 1.0,
        w_cost: float = 0.5,
        w_transfer: float = 5.0,
        w_comfort: float = 0.0,
        w_accessibility: float = 0.0,
        beta: Optional[Dict[str, float]] = None,
        stop_ids: Optional[Iterable[str]] = None,
    ):
        self.dijkstra = DijkstraRouteSearch(
            edges, w_time, w_cost, w_transfer, w_comfort, w_accessibility, stop_ids=stop_ids
        )
        self.mnl = MultinomialLogitModel(beta)
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/core/test_integration.py -v`
Expected: all PASS.

- [ ] **Step 5: Run the full core test suite to check for regressions**

Run: `pytest tests/core/ -v`
Expected: all PASS.

- [ ] **Step 6: Commit**

```bash
git add core/integration.py tests/core/test_integration.py
git commit -m "feat: thread w_comfort/w_accessibility through TransportIntegrationSystem"
```

---

### Task 3: Expose `w_comfort`/`w_accessibility` on `/recommendations`

**Files:**
- Modify: `api/main.py`
- Modify: `tests/api/test_main.py`
- Modify: `docs/API_contract.md`
- Modify: `docs/db_design.md`

**Interfaces:**
- Consumes: `TransportIntegrationSystem`'s `w_comfort`/`w_accessibility` params from Task 2.
- Produces: `/recommendations` accepts `w_comfort`, `w_accessibility` (optional floats, default `0.0`). Consumed by Task 4 (`web/app.js`).

- [ ] **Step 1: Write the failing test**

Add to `tests/api/test_main.py` (after `test_recommendations_includes_legs`):

```python
def test_recommendations_accepts_comfort_accessibility_weights(client):
    test_client, _ = client
    response = test_client.get(
        "/recommendations",
        params={
            "origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1,
            "w_comfort": 2.0, "w_accessibility": 1.5,
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "success"
```

- [ ] **Step 2: Run test to verify it fails**

Run: `pytest tests/api/test_main.py::test_recommendations_accepts_comfort_accessibility_weights -v`
Expected: FastAPI silently drops undeclared query params rather than erroring, so this specific assertion won't hard-fail before Step 3 — the real RED/GREEN signal here is weaker than usual. Confirm the gap by inspecting the code before Step 3: `w_comfort`/`w_accessibility` aren't declared params yet, so they're silently ignored and never reach `TransportIntegrationSystem`. Note this explicitly in your report rather than forcing an artificial failure — Step 3's diff (the params now declared and forwarded) is the real verification.

- [ ] **Step 3: Wire the new query params**

In `api/main.py`, update the `/recommendations` handler signature (currently lines 238-251):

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
    w_comfort: float = 0.0,
    w_accessibility: float = 0.0,
    origin_lat: Optional[float] = None,
    origin_lon: Optional[float] = None,
    destination_lat: Optional[float] = None,
    destination_lon: Optional[float] = None,
):
```

Update the `TransportIntegrationSystem(...)` construction (currently lines 272-275):

```python
    edges: list[Edge] = request.app.state.edges
    system = TransportIntegrationSystem(
        edges, w_time=w_time, w_cost=w_cost, w_transfer=w_transfer,
        w_comfort=w_comfort, w_accessibility=w_accessibility, stop_ids=stop_by_id.keys()
    )
```

- [ ] **Step 4: Run test to verify it passes**

Run: `pytest tests/api/test_main.py -v`
Expected: all PASS.

- [ ] **Step 5: Run the full API test suite to check for regressions**

Run: `pytest tests/api/ -v`
Expected: all PASS.

- [ ] **Step 6: Update `docs/API_contract.md`**

Add 2 rows to the `/recommendations` query params table, after the existing `w_transfer` row (before the `origin_lat` row):

```markdown
| `w_comfort` | float | no | 0.0 | Dijkstra weight — comfort bonus (subtracted from weight; higher `comfort_level` edges become more attractive) |
| `w_accessibility` | float | no | 0.0 | Dijkstra weight — accessibility bonus (subtracted from weight; higher `accessibility_level` edges become more attractive) |
```

Update the note directly below the table (currently `Customizable weights map directly to the "time-conscious / budget-conscious / accessibility-focused" presets described in prompt §3...`) to:

```markdown
Customizable weights map to 6 GUI-facing presets (Tercepat, Termurah, Transfer Paling Sedikit, Seimbang, Paling Nyaman, Ramah Difabel — see `web/app.js`'s `WEIGHT_PRESETS`), extending beyond prompt §3's original "time-conscious / budget-conscious / accessibility-focused" 3-parameter concept with two additional first-class dimensions (`w_comfort`/`w_accessibility`) — see `docs/rule.md` §5 for why.
```

- [ ] **Step 7: Update `docs/db_design.md`**

In `docs/db_design.md`, update the `weights` column row in the `recommendation_history` table (currently `| \`weights\` | json | \`{w_time, w_cost, w_transfer}\` used for this request |`):

```markdown
| `weights` | json | `{w_time, w_cost, w_transfer, w_comfort, w_accessibility}` used for this request |
```

Note: `_persist_history` in `api/main.py` currently only stores `{w_time, w_cost, w_transfer}` in the `weights` JSON column (it doesn't yet receive `w_comfort`/`w_accessibility` as params) — this doc update describes the target shape; leave `_persist_history`'s actual signature/body unchanged in this task (out of scope — `recommendation_history` logging completeness is not part of this plan's goal, and changing it isn't needed for the GUI feature to work). Add a one-line code comment in `api/main.py` directly above the `_persist_history(...)` call in the `/recommendations` handler noting this is a known gap:

```python
    # TODO(known gap, not in scope for this change): _persist_history only
    # logs w_time/w_cost/w_transfer, not the newer w_comfort/w_accessibility.
    try:
        _persist_history(request.app.state, origin, destination, k, w_time, w_cost, w_transfer, body)
```

- [ ] **Step 8: Commit**

```bash
git add api/main.py tests/api/test_main.py docs/API_contract.md docs/db_design.md
git commit -m "$(cat <<'EOF'
feat: expose w_comfort/w_accessibility on /recommendations

New optional query params, default 0.0 (backward compatible), forwarded
to TransportIntegrationSystem. Docs updated (API_contract.md query
param table, db_design.md weights JSON shape) — noted recommendation_history
persistence doesn't yet log these two new weights (out of scope for
this change, flagged with a code comment for a future pass).
EOF
)"
```

---

### Task 4: Replace the 4 placeholder tabs with 6 functional weight presets

**Files:**
- Modify: `web/index.html`
- Modify: `web/app.js`

**Interfaces:**
- Consumes: `/recommendations`'s `w_comfort`/`w_accessibility` params from Task 3 (plus the existing `w_time`/`w_cost`/`w_transfer`).
- Produces: nothing consumed elsewhere — final, user-facing task. No automated tests (documented project convention — no JS test framework); verified in Task 5's manual smoke test.

- [ ] **Step 1: Replace the tab row in `web/index.html`**

Replace the filter-tab row (currently lines 148-153):

```html
      <div class="flex border-b border-white/20 bg-white/5 overflow-x-auto no-scrollbar">
        <button data-preset="tercepat" class="preset-tab flex-1 py-4 px-4 font-label-md text-sm text-on-surface-variant whitespace-nowrap">Tercepat</button>
        <button data-preset="termurah" class="preset-tab flex-1 py-4 px-4 font-label-md text-sm text-on-surface-variant whitespace-nowrap">Termurah</button>
        <button data-preset="transfer_sedikit" class="preset-tab flex-1 py-4 px-4 font-label-md text-sm text-on-surface-variant whitespace-nowrap">Transfer Paling Sedikit</button>
        <button data-preset="seimbang" class="preset-tab flex-1 py-4 px-4 font-label-md text-sm text-secondary border-b-2 border-secondary bg-white/20 whitespace-nowrap">Seimbang</button>
        <button data-preset="nyaman" class="preset-tab flex-1 py-4 px-4 font-label-md text-sm text-on-surface-variant whitespace-nowrap">Paling Nyaman</button>
        <button data-preset="difabel" class="preset-tab flex-1 py-4 px-4 font-label-md text-sm text-on-surface-variant whitespace-nowrap">Ramah Difabel</button>
      </div>
```

(All 6 buttons are enabled — no `disabled`/`opacity-40`/`cursor-not-allowed`/`title="Segera hadir"` attributes, since all 6 are now functional. "Seimbang" carries the active-tab styling classes by default, matching what "Tercepat" had before.)

- [ ] **Step 2: Add the weight-preset table and active-preset state to `web/app.js`**

Add near the top of `web/app.js`, after the existing constants block (after the `const SUGGEST_DEBOUNCE_MS = 400;` line):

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

Add `activePreset` to the state block (currently `let stopsById = {}; ... let suggestionRequestId = { origin: 0, destination: 0 };`):

```javascript
let stopsById = {};
let originId = null;
let destinationId = null;
let originPoint = null;
let destinationPoint = null;
let routeLayers = [];
let lastRecommendations = [];
let suggestionRequestId = { origin: 0, destination: 0 };
let activePreset = "seimbang";
```

- [ ] **Step 3: Add the tab-switching function and wire up click listeners**

Add this function anywhere after `resetTrip` (its natural neighbor — both are trip-state-affecting UI handlers):

```javascript
function setActivePreset(preset) {
  activePreset = preset;
  document.querySelectorAll(".preset-tab").forEach((tab) => {
    const isActive = tab.dataset.preset === preset;
    tab.classList.toggle("text-secondary", isActive);
    tab.classList.toggle("border-b-2", isActive);
    tab.classList.toggle("border-secondary", isActive);
    tab.classList.toggle("bg-white/20", isActive);
    tab.classList.toggle("text-on-surface-variant", !isActive);
  });
  if (originId && destinationId) {
    searchRoute();
  }
}
```

At the bottom of the file, in the event-listener section, add (alongside the existing `document.getElementById("search-route").addEventListener(...)` etc. lines):

```javascript
document.querySelectorAll(".preset-tab").forEach((tab) => {
  tab.addEventListener("click", () => setActivePreset(tab.dataset.preset));
});
```

- [ ] **Step 4: Send the active preset's weights in `searchRoute`**

Update `searchRoute`'s URL construction (currently the `let url = ...` line):

```javascript
  const weights = WEIGHT_PRESETS[activePreset];
  let url = `${API_BASE}/recommendations?origin=${encodeURIComponent(originId)}&destination=${encodeURIComponent(destinationId)}&k=3&w_time=${weights.w_time}&w_cost=${weights.w_cost}&w_transfer=${weights.w_transfer}&w_comfort=${weights.w_comfort}&w_accessibility=${weights.w_accessibility}`;
```

(This replaces only the `let url = ...` line — the rest of `searchRoute`, including the `if (originPoint) { url += ... }` block right after it, is unchanged.)

- [ ] **Step 5: Verify no stale references remain**

Run: `grep -n "Scenic\|Eco-friendly\|Accessible\"" web/index.html`
Expected: no output (old placeholder tab labels fully removed).

Run: `grep -c 'data-preset="tercepat"\|data-preset="termurah"\|data-preset="transfer_sedikit"\|data-preset="seimbang"\|data-preset="nyaman"\|data-preset="difabel"' web/index.html`
Expected: `6` (all 6 preset buttons present).

- [ ] **Step 6: Commit**

```bash
git add web/index.html web/app.js
git commit -m "$(cat <<'EOF'
feat: replace placeholder filter tabs with 6 functional weight presets

Tercepat, Termurah, Transfer Paling Sedikit, Seimbang, Paling Nyaman,
and Ramah Difabel are now real, clickable presets that set
w_time/w_cost/w_transfer/w_comfort/w_accessibility on /recommendations.
"Seimbang" is the new default. Switching tabs after a trip is already
set re-runs the search immediately. Fixes the prior "Tercepat" tab,
which used the old default weights (transfer-dominated, not actually
speed-optimized) under a misleading label.
EOF
)"
```

---

### Task 5: Full verification

**Files:** none (verification only)

- [ ] **Step 1: Run the full backend test suite**

Run: `pytest -v`
Expected: all tests PASS.

- [ ] **Step 2: Start the Docker stack**

Run: `docker compose up -d --build`
Expected: `api` and `web` containers running.

- [ ] **Step 3: Verify the Tercepat fix against the live stack, using the exact pathological OD pair found during investigation**

```bash
curl -s "http://localhost:8000/recommendations?origin=Feeder_Koridor_1_17&destination=Teman_Bus_Koridor_2_1&k=1&w_time=1.0&w_cost=0.5&w_transfer=5.0" -o /tmp/transfer_sedikit.json
curl -s "http://localhost:8000/recommendations?origin=Feeder_Koridor_1_17&destination=Teman_Bus_Koridor_2_1&k=1&w_time=1.0&w_cost=0.1&w_transfer=0.1" -o /tmp/tercepat.json
python3 -c "
import json
for label, path in [('Transfer Paling Sedikit', '/tmp/transfer_sedikit.json'), ('Tercepat', '/tmp/tercepat.json')]:
    d = json.load(open(path))
    rec = d['recommendations'][0]
    print(f'{label}: total_time={rec[\"total_time\"]:.1f}min transfers={rec[\"transfers\"]}')
"
```

Expected: "Transfer Paling Sedikit" shows ~71min/2 transfers (today's old default behavior, preserved under its new honest label); "Tercepat" shows ~40min/5 transfers (the genuinely faster route, now correctly surfaced).

- [ ] **Step 4: Manual GUI smoke test**

Open `http://localhost:8080` (via the `run` skill, or `open http://localhost:8080` on macOS if browser automation is unavailable — report explicitly which method was used). Verify:
- All 6 tabs are visible, clickable, and none show "Segera hadir"/disabled styling.
- "Seimbang" is active by default on page load.
- Set an origin/destination, search — switching tabs updates the map/results without needing to click "Cari Rute" again.
- Clicking "Tercepat" vs "Transfer Paling Sedikit" for the same OD pair visibly produces different routes/times when the underlying data supports it (e.g. the pathological pair from Step 3, if searchable via the GUI's autocomplete).

- [ ] **Step 5: Tear down**

Run: `docker compose down`
