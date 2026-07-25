import pytest

from core.dijkstra import Edge, Route
from core.integration import TransportIntegrationSystem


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


def test_recommendations_ranked_by_descending_score():
    edges = [
        make_edge("A", "B", "LRT", 8),
        make_edge("B", "C", "LRT", 10),
    ]
    system = TransportIntegrationSystem(edges)

    recommendations = system.get_recommendations("A", "C", k=1)

    assert len(recommendations) == 1
    rec = recommendations[0]
    assert rec.ranking == 1
    assert rec.origin == "A"
    assert rec.destination == "C"
    assert rec.mode_sequence == ["LRT", "LRT"]
    assert rec.transfers == 0


def test_confidence_equals_max_probability():
    edges = [make_edge("A", "B", "LRT", 8)]
    system = TransportIntegrationSystem(edges)

    rec = system.get_recommendations("A", "B", k=1)[0]

    assert rec.confidence == max(rec.mode_probabilities.values())
    assert rec.recommended_mode == max(rec.mode_probabilities, key=rec.mode_probabilities.get)


def test_score_equals_efficiency_times_confidence():
    edges = [make_edge("A", "B", "LRT", 8)]
    system = TransportIntegrationSystem(edges)

    rec = system.get_recommendations("A", "B", k=1)[0]
    route = system.dijkstra.find_shortest_path("A", "B")
    expected_efficiency = 1.0 / (1.0 + route.weight)

    assert rec.score == pytest.approx(expected_efficiency * rec.confidence)


def test_no_route_returns_empty_list():
    edges = [
        make_edge("A", "B", "LRT", 8),
        make_edge("X", "Y", "LRT", 8),
    ]
    system = TransportIntegrationSystem(edges)

    recommendations = system.get_recommendations("A", "Y", k=3)

    assert recommendations == []


def test_recommendation_includes_stop_path():
    edges = [
        make_edge("A", "B", "LRT", 8),
        make_edge("B", "C", "LRT", 10),
    ]
    system = TransportIntegrationSystem(edges)

    rec = system.get_recommendations("A", "C", k=1)[0]

    assert rec.path == ["A", "B", "C"]


def test_k_shortest_paths_produce_multiple_ranked_recommendations():
    edges = [
        make_edge("A", "B", "LRT", 5, distance_km=1.0),
        make_edge("B", "D", "LRT", 5, distance_km=1.0),
        make_edge("A", "C", "Angkot", 6, distance_km=1.2),
        make_edge("C", "D", "LRT", 6, distance_km=1.2),
    ]
    system = TransportIntegrationSystem(edges)

    recommendations = system.get_recommendations("A", "D", k=3)

    assert len(recommendations) == 2
    assert [r.ranking for r in recommendations] == [1, 2]
    assert recommendations[0].score >= recommendations[1].score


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
