import pytest

from core.dijkstra import DijkstraRouteSearch, Edge


def make_edge(from_stop, to_stop, mode, time_minutes, cost_rp=3000, route="R"):
    return Edge(
        from_stop=from_stop,
        to_stop=to_stop,
        mode=mode,
        route=route,
        distance_km=1.0,
        time_minutes=time_minutes,
        cost_rp=cost_rp,
        comfort_level=4.5,
        accessibility_level=4.5,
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
    assert route.total_cost == 6000
    assert route.transfers == 0
    assert route.mode_sequence == ["LRT", "LRT"]
    assert route.total_distance_km == pytest.approx(2.0)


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
    """Prompt appendix Example 1: Alid -> Ampera -> Kertapati."""
    edges = [
        make_edge("Alid", "Ampera", "LRT", 8, cost_rp=3000),
        make_edge("Ampera", "Kertapati", "LRT", 10, cost_rp=3000),
    ]
    search = DijkstraRouteSearch(edges)

    route = search.find_shortest_path("Alid", "Kertapati")

    assert route.weight == pytest.approx(3.30, abs=0.01)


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
