"""Combines Dijkstra route search with MNL mode-choice prediction."""

from dataclasses import dataclass, replace
from typing import Dict, Iterable, List, Optional

from core.constants import (
    KENDARAAN_PRIBADI_ACCESSIBILITY,
    KENDARAAN_PRIBADI_BASE_DISTANCE_KM,
    KENDARAAN_PRIBADI_BASE_FARE_RP,
    KENDARAAN_PRIBADI_COMFORT,
    KENDARAAN_PRIBADI_PER_KM_RP,
    KENDARAAN_PRIBADI_SPEED_KMH,
)
from core.dijkstra import DijkstraRouteSearch, Edge, Leg, Route, _count_transfers
from core.mnl import MultinomialLogitModel


@dataclass
class Recommendation:
    """Final ranked output combining a Dijkstra route with MNL mode-choice."""

    ranking: int
    route_id: str
    origin: str
    destination: str
    path: List[str]
    total_time: float
    total_cost: float
    transfers: int
    mode_sequence: List[str]
    legs: List[Leg]
    comfort_level: float
    accessibility: float
    recommended_mode: str
    mode_probabilities: Dict[str, float]
    confidence: float
    score: float


def _with_access_egress_legs(
    route: Route,
    origin_walk_distance_km: float,
    origin_walk_time_minutes: float,
    destination_walk_distance_km: float,
    destination_walk_time_minutes: float,
) -> Route:
    """Prepend/append Walking legs for the real origin/destination point ->
    nearest-stop distance, so total_time/transfers/mode_sequence reflect
    the door-to-door trip, not just the transit segment — see docs/rule.md
    §4 for why these count as ordinary transfers, no special-casing."""
    if not origin_walk_time_minutes and not destination_walk_time_minutes:
        return route

    legs = list(route.legs)
    mode_sequence = list(route.mode_sequence)
    total_time = route.total_time

    if origin_walk_time_minutes:
        legs.insert(
            0,
            Leg(
                mode="Walking", route="Access", from_stop="origin", to_stop=route.path[0],
                distance_km=origin_walk_distance_km, time_minutes=origin_walk_time_minutes, cost_rp=0,
            ),
        )
        mode_sequence.insert(0, "Walking")
        total_time += origin_walk_time_minutes

    if destination_walk_time_minutes:
        legs.append(
            Leg(
                mode="Walking", route="Egress", from_stop=route.path[-1], to_stop="destination",
                distance_km=destination_walk_distance_km, time_minutes=destination_walk_time_minutes, cost_rp=0,
            ),
        )
        mode_sequence.append("Walking")
        total_time += destination_walk_time_minutes

    return replace(
        route,
        legs=legs,
        mode_sequence=mode_sequence,
        total_time=total_time,
        transfers=_count_transfers(mode_sequence),
    )


class TransportIntegrationSystem:
    """Orchestrates DijkstraRouteSearch + MultinomialLogitModel (prompt §5)."""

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

    def get_recommendations(
        self, origin: str, destination: str, k: int = 3,
        origin_walk_distance_km: float = 0, origin_walk_time_minutes: float = 0,
        destination_walk_distance_km: float = 0, destination_walk_time_minutes: float = 0,
    ) -> List[Recommendation]:
        routes = self.dijkstra.find_k_shortest_paths(origin, destination, k)
        routes = [
            _with_access_egress_legs(
                route, origin_walk_distance_km, origin_walk_time_minutes,
                destination_walk_distance_km, destination_walk_time_minutes,
            )
            for route in routes
        ]

        scored = []
        for route in routes:
            probabilities = self.mnl.calculate_probabilities(self._attributes_by_mode(route))
            recommended_mode = self.mnl.get_recommended_mode(probabilities)
            confidence = probabilities[recommended_mode]
            efficiency = 1.0 / (1.0 + route.weight)
            score = efficiency * confidence
            scored.append((score, route, probabilities, recommended_mode, confidence))

        scored.sort(key=lambda item: item[0], reverse=True)

        return [
            Recommendation(
                ranking=rank,
                route_id=f"R{rank}",
                origin=origin,
                destination=destination,
                path=route.path,
                total_time=route.total_time,
                total_cost=route.total_cost,
                transfers=route.transfers,
                mode_sequence=route.mode_sequence,
                legs=route.legs,
                comfort_level=route.comfort_level,
                accessibility=route.accessibility,
                recommended_mode=recommended_mode,
                mode_probabilities=probabilities,
                confidence=confidence,
                score=score,
            )
            for rank, (score, route, probabilities, recommended_mode, confidence) in enumerate(
                scored, start=1
            )
        ]

    @staticmethod
    def _attributes_by_mode(route: Route) -> Dict[str, Dict[str, float]]:
        """Per-mode MNL inputs — see docs/rule.md §5 for why LRT/Angkot share
        the realized route's attributes while Kendaraan_Pribadi gets its own
        distance-based estimate (GoRide-tariff cost, not fabricated)."""
        transit_attrs = {
            "time": route.total_time,
            "cost": route.total_cost,
            "comfort": route.comfort_level,
            "accessibility": route.accessibility,
            "transfers": route.transfers,
        }
        pribadi_distance_km = route.total_distance_km
        if pribadi_distance_km <= KENDARAAN_PRIBADI_BASE_DISTANCE_KM:
            pribadi_cost = KENDARAAN_PRIBADI_BASE_FARE_RP
        else:
            pribadi_cost = KENDARAAN_PRIBADI_BASE_FARE_RP + (
                pribadi_distance_km - KENDARAAN_PRIBADI_BASE_DISTANCE_KM
            ) * KENDARAAN_PRIBADI_PER_KM_RP
        pribadi_attrs = {
            "time": pribadi_distance_km / KENDARAAN_PRIBADI_SPEED_KMH * 60,
            "cost": pribadi_cost,
            "comfort": KENDARAAN_PRIBADI_COMFORT,
            "accessibility": KENDARAAN_PRIBADI_ACCESSIBILITY,
            "transfers": 0,
        }
        return {
            "LRT": transit_attrs,
            "Angkot": transit_attrs,
            "Kendaraan_Pribadi": pribadi_attrs,
        }
