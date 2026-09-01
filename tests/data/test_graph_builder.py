import json

import pytest

from core.models import Stop
from data.graph_builder import (
    add_missing_reverse_edges,
    build_transfer_edges,
    haversine_km,
    load_network_json,
    load_traffic_times,
    mode_for_route,
    normalize_corridor_name,
    parse_lrt_schedule_duration_minutes,
    route_average_pace_min_per_km,
)


def test_mode_for_route_feeder():
    assert mode_for_route("Feeder Koridor 1") == "Angkot"


def test_mode_for_route_teman_bus():
    assert mode_for_route("Teman Bus Koridor 5") == "BRT"


def test_mode_for_route_lrt():
    assert mode_for_route("LRT Sumsel") == "LRT"


def test_mode_for_route_unknown_raises():
    with pytest.raises(ValueError):
        mode_for_route("Unknown Route")


def test_haversine_km_same_point_is_zero():
    assert haversine_km(-2.9, 104.7, -2.9, 104.7) == pytest.approx(0.0)


def test_haversine_km_known_distance():
    # Roughly 1 degree of latitude ~= 111.19 km
    assert haversine_km(0.0, 0.0, 1.0, 0.0) == pytest.approx(111.19, abs=0.5)


def test_transfer_edges_generated_within_radius():
    stops = [
        Stop(stop_id="A1", name="A1", lat=-2.9000, lon=104.7000, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="B1", name="B1", lat=-2.9020, lon=104.7000, mode="LRT", route="LRT Sumsel"),
    ]
    # ~222m apart (0.002 deg latitude) -> within default 400m radius

    edges = build_transfer_edges(stops, radius_m=400)

    pairs = {(e.from_stop, e.to_stop) for e in edges}
    assert ("A1", "B1") in pairs
    assert ("B1", "A1") in pairs


def test_transfer_edges_not_generated_beyond_radius():
    stops = [
        Stop(stop_id="A1", name="A1", lat=-2.9000, lon=104.7000, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="B1", name="B1", lat=-3.0000, lon=104.7000, mode="LRT", route="LRT Sumsel"),
    ]
    # ~11km apart -> well beyond 400m radius

    edges = build_transfer_edges(stops, radius_m=400)

    assert edges == []


def test_normalize_corridor_name_strips_angkot_prefix():
    assert normalize_corridor_name("Angkot Feeder Koridor 1") == "Feeder Koridor 1"


def test_normalize_corridor_name_leaves_teman_bus_unchanged():
    assert normalize_corridor_name("Teman Bus Koridor 2") == "Teman Bus Koridor 2"


def test_load_traffic_times_averages_across_rows(tmp_path):
    csv_content = (
        "corridor,date,day_of_week,departure_time,arrival_time,from_stop,to_stop,"
        "from_name,to_name,from_coord,to_coord,distance_km,travel_time_min,"
        "effective_speed_kmh,traffic_condition,cumulative_time_min\n"
        "Angkot Feeder Koridor 1,2025-09-29,Monday,06:00:00,06:01:02,1,2,A,B,\"x\",\"y\",0.3,1.0,18.0,Heavy,1.0\n"
        "Angkot Feeder Koridor 1,2025-09-30,Tuesday,06:00:00,06:01:20,1,2,A,B,\"x\",\"y\",0.3,2.0,9.0,Heavy,2.0\n"
    )
    csv_file = tmp_path / "Angkot_Feeder_Koridor_1_30days.csv"
    csv_file.write_text(csv_content)

    times = load_traffic_times([csv_file])

    assert times[("Feeder Koridor 1", 1, 2)] == pytest.approx(1.5)


def test_load_network_json_converts_meters_to_km_and_assigns_mode(tmp_path):
    payload = {
        "nodes": [
            {"id": 0, "stop_id": "Feeder_Koridor_1_1", "name": "A", "lat": -2.9, "lon": 104.7, "route": "Feeder Koridor 1"},
            {"id": 1, "stop_id": "Feeder_Koridor_1_2", "name": "B", "lat": -2.91, "lon": 104.7, "route": "Feeder Koridor 1"},
        ],
        "edges": [
            {"from": 0, "to": 1, "route": "Feeder Koridor 1", "distance": 500.0},
        ],
        "routes": ["Feeder Koridor 1"],
    }
    json_file = tmp_path / "network.json"
    json_file.write_text(json.dumps(payload))

    stops, raw_edges = load_network_json(json_file)

    assert len(stops) == 2
    assert stops[0].mode == "Angkot"
    assert len(raw_edges) == 1
    assert raw_edges[0]["from_stop_id"] == "Feeder_Koridor_1_1"
    assert raw_edges[0]["to_stop_id"] == "Feeder_Koridor_1_2"
    assert raw_edges[0]["distance_km"] == pytest.approx(0.5)


def test_route_average_pace_min_per_km(tmp_path):
    csv_content = (
        "corridor,date,day_of_week,departure_time,arrival_time,from_stop,to_stop,"
        "from_name,to_name,from_coord,to_coord,distance_km,travel_time_min,"
        "effective_speed_kmh,traffic_condition,cumulative_time_min\n"
        "Angkot Feeder Koridor 1,2025-09-29,Monday,06:00:00,06:01:02,1,2,A,B,\"x\",\"y\",1.0,2.0,30.0,Heavy,2.0\n"
        "Angkot Feeder Koridor 1,2025-09-29,Monday,06:01:02,06:03:02,2,3,B,C,\"x\",\"y\",2.0,2.0,60.0,Heavy,4.0\n"
    )
    csv_file = tmp_path / "Angkot_Feeder_Koridor_1_30days.csv"
    csv_file.write_text(csv_content)

    pace = route_average_pace_min_per_km([csv_file])

    # total time 4.0 min over total distance 3.0 km = 1.333 min/km
    assert pace["Feeder Koridor 1"] == pytest.approx(4.0 / 3.0)


def test_parse_lrt_schedule_duration_averages_both_directions(tmp_path):
    csv_content = (
        "Perjalanan dari Bandara ke DJKA (2 Pemberhentian),,\n"
        "Bandara,06.00 WIB,19.55 WIB\n"
        "DJKA,06.48 WIB,20.43 WIB\n"
        ",,\n"
        ",,\n"
        "Perjalanan dari DJKA ke Bandara SMB II,,\n"
        "DJKA,05.06 WIB,19.01 WIB\n"
        "Bandara,05.55 WIB,19.50 WIB\n"
    )
    csv_file = tmp_path / "jadwal.csv"
    csv_file.write_text(csv_content)

    duration = parse_lrt_schedule_duration_minutes(csv_file)

    # (48 + 49) / 2 = 48.5
    assert duration == pytest.approx(48.5)


def test_add_missing_reverse_edges_mirrors_one_way_route():
    raw_edges = [
        {"from_stop_id": "Feeder_Koridor_1_1", "to_stop_id": "Feeder_Koridor_1_2", "route": "Feeder Koridor 1", "distance_km": 0.5},
        {"from_stop_id": "Feeder_Koridor_1_2", "to_stop_id": "Feeder_Koridor_1_3", "route": "Feeder Koridor 1", "distance_km": 0.7},
    ]

    result = add_missing_reverse_edges(raw_edges)

    pairs = {(e["from_stop_id"], e["to_stop_id"]) for e in result}
    assert len(result) == 4
    assert ("Feeder_Koridor_1_2", "Feeder_Koridor_1_1") in pairs
    assert ("Feeder_Koridor_1_3", "Feeder_Koridor_1_2") in pairs


def test_add_missing_reverse_edges_leaves_already_bidirectional_route_untouched():
    raw_edges = [
        {"from_stop_id": "Feeder_Koridor_5_1", "to_stop_id": "Feeder_Koridor_5_2", "route": "Feeder Koridor 5", "distance_km": 0.5},
        {"from_stop_id": "Feeder_Koridor_5_2", "to_stop_id": "Feeder_Koridor_5_1", "route": "Feeder Koridor 5", "distance_km": 0.5},
    ]

    result = add_missing_reverse_edges(raw_edges)

    assert result == raw_edges


def test_transfer_edges_not_generated_within_same_route():
    stops = [
        Stop(stop_id="A1", name="A1", lat=-2.9000, lon=104.7000, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="A2", name="A2", lat=-2.9001, lon=104.7000, mode="Angkot", route="Feeder Koridor 1"),
    ]
    # Same route already has its own sequential edge; no transfer edge needed

    edges = build_transfer_edges(stops, radius_m=400)

    assert edges == []
