import pytest

from core.dijkstra import DijkstraRouteSearch, Edge, Leg, calculate_weight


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


def test_single_transfer_counted():
    edges = [
        make_edge("A", "B", "Angkot", 12),
        make_edge("B", "C", "LRT", 8),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("A", "C")

    assert route.mode_sequence == ["Angkot", "LRT"]
    assert route.transfers == 1


def test_multi_transfer_counted():
    edges = [
        make_edge("A", "B", "Angkot", 5),
        make_edge("B", "C", "LRT", 5),
        make_edge("C", "D", "BRT", 5),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("A", "D")

    assert route.mode_sequence == ["Angkot", "LRT", "BRT"]
    assert route.transfers == 2


def test_disconnected_nodes_return_none():
    edges = [
        make_edge("A", "B", "LRT", 8),
        make_edge("X", "Y", "LRT", 8),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("A", "Y")

    assert route is None


def test_isolated_stop_with_no_edges_returns_none_not_value_error():
    """A stop that legitimately exists in the network but has zero edges
    (e.g. an unreachable terminal in a small fixture) must be treated as
    'no path found', not as an unknown/invalid stop_id."""
    edges = [make_edge("A", "B", "LRT", 8)]
    search = DijkstraRouteSearch(edges, stop_ids=["A", "B", "Isolated"])

    route = search.find_shortest_path("A", "Isolated")

    assert route is None


def test_self_loop_returns_empty_path():
    edges = [make_edge("A", "B", "LRT", 8)]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("A", "A")

    assert route.path == ["A"]
    assert route.total_time == 0
    assert route.transfers == 0


def test_unknown_origin_raises_value_error():
    edges = [make_edge("A", "B", "LRT", 8)]
    search = DijkstraRouteSearch(edges)

    with pytest.raises(ValueError):
        search.find_shortest_path("Z", "B")


def test_unknown_destination_raises_value_error():
    edges = [make_edge("A", "B", "LRT", 8)]
    search = DijkstraRouteSearch(edges)

    with pytest.raises(ValueError):
        search.find_shortest_path("A", "Z")


def test_weight_matches_manual_calculation():
    """Prompt appendix Example 1: Alid -> Ampera -> Kertapati. Cost is
    charged once per leg (flat fare), not once per hop — see docs/rule.md
    §3 for why this deliberately diverges from the appendix's per-hop
    total of Rp6000. Both edges here are one continuous LRT leg, so the
    flat fare (Rp3000) applies once: time_norm=18/60=0.3*1.5=0.45,
    cost_norm=3000/4000=0.75*0.5=0.375, weight=0.45+0.375=0.825 (default
    w_time=1.5/w_transfer=1.0 and cost divisor 4000 — retuned 2026-07-27,
    docs/rule.md §3, so the 6 GUI weight presets actually diverge from
    each other instead of all converging on the same route)."""
    edges = [
        make_edge("Alid", "Ampera", "LRT", 8, cost_rp=3000),
        make_edge("Ampera", "Kertapati", "LRT", 10, cost_rp=3000),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("Alid", "Kertapati")

    assert route.weight == pytest.approx(0.825, abs=0.001)


def test_prefers_lower_weight_over_fewer_hops():
    edges = [
        make_edge("A", "B", "LRT", 5, cost_rp=1000),
        make_edge("B", "D", "LRT", 5, cost_rp=1000),
        make_edge("A", "C", "Angkot", 5, cost_rp=1000),
        make_edge("C", "D", "LRT", 5, cost_rp=1000),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("A", "D")

    # A->B->D stays on one mode (no transfer penalty); A->C->D forces a
    # transfer even though both have the same hop count and edge costs.
    assert route.path == ["A", "B", "D"]
    assert route.transfers == 0


def test_k_shortest_paths_returns_distinct_routes_best_first():
    edges = [
        make_edge("A", "B", "LRT", 5, cost_rp=1000),
        make_edge("B", "D", "LRT", 5, cost_rp=1000),
        make_edge("A", "C", "Angkot", 6, cost_rp=1000),
        make_edge("C", "D", "LRT", 6, cost_rp=1000),
    ]
    search = DijkstraRouteSearch(edges)

    routes = search.find_k_shortest_paths("A", "D", k=3)

    assert [r.path for r in routes] == [["A", "B", "D"], ["A", "C", "D"]]
    assert routes[0].weight <= routes[1].weight


def test_k_shortest_paths_stops_when_no_more_routes_exist():
    edges = [
        make_edge("A", "B", "LRT", 5),
        make_edge("B", "D", "LRT", 5),
    ]
    search = DijkstraRouteSearch(edges)

    routes = search.find_k_shortest_paths("A", "D", k=3)

    assert len(routes) == 1


def test_k_shortest_paths_self_loop_returns_single_route_not_k_duplicates():
    edges = [make_edge("A", "B", "LRT", 8)]
    search = DijkstraRouteSearch(edges)

    routes = search.find_k_shortest_paths("A", "A", k=3)

    assert len(routes) == 1
    assert routes[0].path == ["A"]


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
    test_weight_matches_manual_calculation. Relies on calculate_weight's
    own defaults rather than hardcoding them again here."""
    weight = calculate_weight(18, 3000, 0)

    assert weight == pytest.approx(0.825, abs=0.001)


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


def test_negative_weight_from_comfort_finds_true_shortest_path():
    """Regression test for the Dijkstra-with-negative-weights correctness
    bug: comfort/accessibility bonuses can make edge weights negative,
    which breaks the old visited-set Dijkstra (a node finalized via an
    early suboptimal path is never reconsidered even if a later,
    much-cheaper path through a negative-weight edge would improve it).
    This graph is a minimal counterexample: A->B->C direct (weight 2.0)
    looks cheapest to a naive Dijkstra, but A->D->B->C (weight -4.0, via
    a strongly negative D->B edge from a large comfort bonus) is the true
    shortest path. D->B uses a different mode ("Angkot") from its LRT
    neighbors so it forms its own leg -- comfort/accessibility are charged
    once per leg (see docs/rule.md section 5), and this edge's
    comfort_level=11 must land on a leg boundary to take effect."""
    edges = [
        Edge(from_stop="A", to_stop="B", mode="LRT", route="R", distance_km=1.0,
             time_minutes=60, cost_rp=0, comfort_level=0, accessibility_level=0),
        Edge(from_stop="B", to_stop="C", mode="LRT", route="R", distance_km=1.0,
             time_minutes=60, cost_rp=0, comfort_level=0, accessibility_level=0),
        Edge(from_stop="A", to_stop="D", mode="LRT", route="R", distance_km=1.0,
             time_minutes=300, cost_rp=0, comfort_level=0, accessibility_level=0),
        Edge(from_stop="D", to_stop="B", mode="Angkot", route="R", distance_km=1.0,
             time_minutes=60, cost_rp=0, comfort_level=11, accessibility_level=0),
    ]
    search = DijkstraRouteSearch(edges, w_time=1.0, w_cost=0, w_transfer=0, w_comfort=1.0)

    route = search.find_shortest_path("A", "C")

    assert route.path == ["A", "D", "B", "C"]
    assert route.weight == pytest.approx(-4.0, abs=0.01)


def test_comfort_charged_once_per_leg_not_per_interior_hop():
    """Regression guard distinguishing per-leg from per-edge comfort
    charging: all 3 edges are the same mode (one contiguous leg), but
    only the FIRST edge's comfort_level should count toward weight —
    the interior edge's high comfort_level must be ignored, exactly
    like cost_rp already only charges once per leg."""
    edges = [
        make_edge("A", "B", "LRT", 5, comfort_level=1.0),
        make_edge("B", "C", "LRT", 5, comfort_level=10.0),  # interior hop, must be ignored
        make_edge("C", "D", "LRT", 5, comfort_level=1.0),
    ]
    search = DijkstraRouteSearch(edges, w_time=1.0, w_cost=0, w_transfer=0, w_comfort=1.0)

    route = search.find_shortest_path("A", "D")

    # time_norm = 15/60 = 0.25; comfort charged once (leg-start edge A->B,
    # comfort_level=1.0) = -1.0*1.0. If the interior B->C edge's comfort
    # (10.0) were wrongly also charged, weight would be far more negative.
    assert route.weight == pytest.approx(-0.75, abs=0.01)
