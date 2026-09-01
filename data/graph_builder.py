"""Builds the in-memory graph (Stop/Edge lists) from dataset/.

See docs/rule.md §1-§4 for the data-source decisions this module encodes.
"""

import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

from core.constants import MODE_ATTRIBUTES, ROUTE_PREFIX_TO_MODE, TRANSFER_RADIUS_METERS, WALKING_SPEED_KMH
from core.dijkstra import Edge
from core.models import Stop

EARTH_RADIUS_KM = 6371.0
_ANGKOT_TRAFFIC_PREFIX = "Angkot "
_METERS_PER_KM = 1000.0

DATASET_DIR = Path(__file__).resolve().parent.parent / "dataset"
NETWORK_JSON = DATASET_DIR / "network_data_correct_bidirectional.json"
LRT_JADWAL_CSV = DATASET_DIR / "lrt" / "jadwal.csv"
TRAFFIC_CSVS = sorted((DATASET_DIR / "traffic_30days").glob("*_30days.csv"))


def normalize_corridor_name(corridor: str) -> str:
    """Traffic CSVs prefix Feeder corridors with "Angkot "; the network JSON
    doesn't. Teman Bus corridors already match as-is."""
    if corridor.startswith(_ANGKOT_TRAFFIC_PREFIX):
        return corridor[len(_ANGKOT_TRAFFIC_PREFIX) :]
    return corridor


def load_traffic_times(csv_paths: List[Path]) -> Dict[Tuple[str, int, int], float]:
    """Average travel_time_min per (route, from_seq, to_seq) across all rows
    (all 30 days, all traffic conditions) in the given traffic_30days CSVs."""
    sums: Dict[Tuple[str, int, int], float] = defaultdict(float)
    counts: Dict[Tuple[str, int, int], int] = defaultdict(int)

    for path in csv_paths:
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                key = (
                    normalize_corridor_name(row["corridor"]),
                    int(row["from_stop"]),
                    int(row["to_stop"]),
                )
                sums[key] += float(row["travel_time_min"])
                counts[key] += 1

    return {key: sums[key] / counts[key] for key in sums}


def route_average_pace_min_per_km(csv_paths: List[Path]) -> Dict[str, float]:
    """Average minutes-per-km per route, for edges with no direct segment
    match in load_traffic_times (e.g. the reverse direction of a corridor
    that the raw traffic log only recorded one-way for)."""
    time_sums: Dict[str, float] = defaultdict(float)
    distance_sums: Dict[str, float] = defaultdict(float)

    for path in csv_paths:
        with open(path, newline="") as f:
            for row in csv.DictReader(f):
                route = normalize_corridor_name(row["corridor"])
                time_sums[route] += float(row["travel_time_min"])
                distance_sums[route] += float(row["distance_km"])

    return {route: time_sums[route] / distance_sums[route] for route in time_sums}


def _wib_time_to_minutes(value: str) -> float:
    """"06.00 WIB" -> 360.0 (minutes since midnight)."""
    hh, mm = value.replace("WIB", "").strip().split(".")
    return int(hh) * 60 + int(mm)


def parse_lrt_schedule_duration_minutes(jadwal_path: Path) -> float:
    """Average one-way LRT trip duration (minutes), averaged across both
    direction blocks in lrt/jadwal.csv. Used to derive an implied average
    speed instead of fragile per-station name matching — docs/rule.md §3."""
    blocks: List[List[List[str]]] = []
    current: List[List[str]] = []

    with open(jadwal_path, newline="") as f:
        for line in f:
            parts = [p.strip() for p in line.rstrip("\n").split(",")]
            is_stop_row = len(parts) >= 3 and parts[1] and parts[2]
            if is_stop_row:
                current.append(parts)
            elif current:
                blocks.append(current)
                current = []
        if current:
            blocks.append(current)

    durations = [
        _wib_time_to_minutes(block[-1][1]) - _wib_time_to_minutes(block[0][1]) for block in blocks
    ]
    return sum(durations) / len(durations)


def mode_for_route(route_name: str) -> str:
    for prefix, mode in ROUTE_PREFIX_TO_MODE.items():
        if route_name.startswith(prefix):
            return mode
    raise ValueError(f"Unknown route name (no matching mode prefix): {route_name!r}")


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lambda = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lambda / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def load_network_json(path: Path) -> Tuple[List[Stop], List[dict]]:
    """Load nodes/edges from network_data_correct_bidirectional.json.
    `edges[].distance` is in METERS — converted to km here."""
    data = json.loads(Path(path).read_text())

    stops: List[Stop] = []
    stop_id_by_node_id: Dict[int, str] = {}
    for node in data["nodes"]:
        stop = Stop(
            stop_id=node["stop_id"],
            name=node["name"],
            lat=node["lat"],
            lon=node["lon"],
            mode=mode_for_route(node["route"]),
            route=node["route"],
        )
        stops.append(stop)
        stop_id_by_node_id[node["id"]] = node["stop_id"]

    raw_edges = [
        {
            "from_stop_id": stop_id_by_node_id[edge["from"]],
            "to_stop_id": stop_id_by_node_id[edge["to"]],
            "route": edge["route"],
            "distance_km": edge["distance"] / _METERS_PER_KM,
        }
        for edge in data["edges"]
    ]

    return stops, raw_edges


def _stop_sequence(stop_id: str) -> int:
    """"Feeder_Koridor_1_23" -> 23."""
    return int(stop_id.rsplit("_", 1)[1])


def add_missing_reverse_edges(raw_edges: List[dict]) -> List[dict]:
    """The source dataset only records a "pulang" (return) direction for
    Feeder Koridor 5 and LRT Sumsel — every other corridor is a single
    one-way chain (stop 1 -> stop N) with no way back. Real angkot/BRT
    corridors run both ways on the same road, so for any route with zero
    reciprocal edges, mirror every edge to synthesize the return trip.
    Reverse edges get no traffic-time match in build_transit_edges (the
    traffic CSVs are one-way too), so they fall back to that route's
    average pace-per-km — the same fallback already used for Koridor 5's
    real reverse edges that traffic didn't cover."""
    by_route: Dict[str, List[dict]] = defaultdict(list)
    for edge in raw_edges:
        by_route[edge["route"]].append(edge)

    reverse_edges: List[dict] = []
    for route_edges in by_route.values():
        pairs = {(e["from_stop_id"], e["to_stop_id"]) for e in route_edges}
        if any((b, a) in pairs for a, b in pairs):
            continue  # already bidirectional in the source data
        for edge in route_edges:
            reverse_edges.append(
                {
                    "from_stop_id": edge["to_stop_id"],
                    "to_stop_id": edge["from_stop_id"],
                    "route": edge["route"],
                    "distance_km": edge["distance_km"],
                }
            )

    return raw_edges + reverse_edges


def build_transit_edges(
    raw_edges: List[dict],
    traffic_times: Dict[Tuple[str, int, int], float],
    route_pace: Dict[str, float],
    lrt_avg_speed_kmh: float,
) -> List[Edge]:
    """Fill time_minutes/cost_rp/comfort_level/accessibility_level for each
    raw transit edge — docs/rule.md §3."""
    edges: List[Edge] = []

    for raw in raw_edges:
        mode = mode_for_route(raw["route"])
        attrs = MODE_ATTRIBUTES[mode]

        if mode == "LRT":
            time_minutes = raw["distance_km"] / lrt_avg_speed_kmh * 60
        else:
            key = (raw["route"], _stop_sequence(raw["from_stop_id"]), _stop_sequence(raw["to_stop_id"]))
            time_minutes = traffic_times.get(key)
            if time_minutes is None:
                time_minutes = raw["distance_km"] * route_pace[raw["route"]]

        edges.append(
            Edge(
                from_stop=raw["from_stop_id"],
                to_stop=raw["to_stop_id"],
                mode=mode,
                route=raw["route"],
                distance_km=raw["distance_km"],
                time_minutes=time_minutes,
                cost_rp=attrs["cost_rp"],
                comfort_level=attrs["comfort_level"],
                accessibility_level=attrs["accessibility_level"],
            )
        )

    return edges


def build() -> Tuple[List[Stop], List[Edge]]:
    """Full pipeline: dataset/ -> (stops, edges) ready for DijkstraRouteSearch."""
    stops, raw_edges = load_network_json(NETWORK_JSON)
    raw_edges = add_missing_reverse_edges(raw_edges)
    traffic_times = load_traffic_times(TRAFFIC_CSVS)
    route_pace = route_average_pace_min_per_km(TRAFFIC_CSVS)

    lrt_distance_km = sum(
        raw["distance_km"] for raw in raw_edges if mode_for_route(raw["route"]) == "LRT"
    ) / 2  # bidirectional: one-way distance is half the sum of both directions
    lrt_duration_minutes = parse_lrt_schedule_duration_minutes(LRT_JADWAL_CSV)
    lrt_avg_speed_kmh = lrt_distance_km / (lrt_duration_minutes / 60)

    transit_edges = build_transit_edges(raw_edges, traffic_times, route_pace, lrt_avg_speed_kmh)
    transfer_edges = build_transfer_edges(stops)

    return stops, transit_edges + transfer_edges


def build_transfer_edges(stops: List[Stop], radius_m: float = TRANSFER_RADIUS_METERS) -> List[Edge]:
    """Auto-generate bidirectional walking edges between stops on different
    routes within `radius_m` of each other (docs/rule.md §4)."""
    attrs = MODE_ATTRIBUTES["Walking"]
    edges: List[Edge] = []

    for i, a in enumerate(stops):
        for b in stops[i + 1 :]:
            if a.route == b.route:
                continue
            distance_km = haversine_km(a.lat, a.lon, b.lat, b.lon)
            if distance_km * 1000 > radius_m:
                continue
            time_minutes = distance_km / WALKING_SPEED_KMH * 60
            for from_stop, to_stop in ((a, b), (b, a)):
                edges.append(
                    Edge(
                        from_stop=from_stop.stop_id,
                        to_stop=to_stop.stop_id,
                        mode="Walking",
                        route="Transfer",
                        distance_km=distance_km,
                        time_minutes=time_minutes,
                        cost_rp=attrs["cost_rp"],
                        comfort_level=attrs["comfort_level"],
                        accessibility_level=attrs["accessibility_level"],
                    )
                )

    return edges
