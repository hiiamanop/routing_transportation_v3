"""Dijkstra shortest-path search over a multimodal transit graph."""

from dataclasses import dataclass
from typing import Dict, Iterable, List, Optional


@dataclass
class Edge:
    """A directed connection between two stops."""

    from_stop: str
    to_stop: str
    mode: str
    route: str
    distance_km: float
    time_minutes: float
    cost_rp: float
    comfort_level: float
    accessibility_level: float


@dataclass
class Leg:
    """A single contiguous ride on one mode/route — see docs/rule.md §3 for
    why cost is charged once per leg (boarding), not once per hop."""

    mode: str
    route: str
    from_stop: str
    to_stop: str
    distance_km: float
    time_minutes: float
    cost_rp: float


@dataclass
class Route:
    """A complete journey from origin to destination."""

    path: List[str]
    mode_sequence: List[str]
    total_time: float
    total_cost: float
    total_distance_km: float
    transfers: int
    comfort_level: float
    accessibility: float
    weight: float
    legs: List[Leg]


def calculate_weight(
    time_minutes: float,
    cost_rp: float,
    transfers: int,
    comfort_level: float = 0,
    accessibility_level: float = 0,
    w_time: float = 1.5,
    w_cost: float = 0.5,
    w_transfer: float = 1.0,
    w_comfort: float = 0.0,
    w_accessibility: float = 0.0,
) -> float:
    """Dijkstra weight: time (hours) + cost (thousands of average-fare
    units, cost_rp/4000) + transfer penalty - comfort/accessibility bonus.
    Higher comfort/accessibility lowers weight (more attractive edge) —
    see docs/rule.md §5 for why this deliberately adds two dimensions
    beyond the original 3-parameter weight spec, and §3 for why the cost
    divisor is 4000 (avg single-leg fare) and w_time/w_transfer defaults
    were retuned from 1.0/5.0 (2026-07-27 decision, see §3)."""
    time_norm = time_minutes / 60
    cost_norm = cost_rp / 4000
    return (
        time_norm * w_time
        + cost_norm * w_cost
        + transfers * w_transfer
        - comfort_level * w_comfort
        - accessibility_level * w_accessibility
    )


def _count_transfers(mode_sequence: List[str]) -> int:
    if len(mode_sequence) < 2:
        return 0
    return sum(1 for a, b in zip(mode_sequence, mode_sequence[1:]) if a != b)


def _find_edge(graph: Dict[str, List[Edge]], from_stop: str, to_stop: str, mode: str) -> Edge:
    for edge in graph[from_stop]:
        if edge.to_stop == to_stop and edge.mode == mode:
            return edge
    raise ValueError(f"No edge found for {from_stop!r} -> {to_stop!r} via {mode!r}")


def _build_legs(path: List[str], modes: List[str], graph: Dict[str, List[Edge]]) -> List[Leg]:
    """Group the hop-by-hop path/modes into per-leg summaries — one leg per
    contiguous run of the same mode. A route change always crosses a
    generated Walking transfer edge (build_transfer_edges only connects
    stops of different routes), so a mode-run boundary is always also a
    route boundary — no ambiguity between "same mode, different corridor"
    and "actual transfer"."""
    legs: List[Leg] = []
    start = 0
    for i in range(1, len(modes) + 1):
        if i == len(modes) or modes[i] != modes[start]:
            leg_edges = [_find_edge(graph, path[j], path[j + 1], modes[j]) for j in range(start, i)]
            legs.append(
                Leg(
                    mode=modes[start],
                    route=leg_edges[0].route,
                    from_stop=path[start],
                    to_stop=path[i],
                    distance_km=sum(e.distance_km for e in leg_edges),
                    time_minutes=sum(e.time_minutes for e in leg_edges),
                    cost_rp=leg_edges[0].cost_rp,
                )
            )
            start = i
    return legs


class DijkstraRouteSearch:
    """Finds optimal routes over a graph built from a list of Edge objects."""

    def __init__(
        self,
        edges: List[Edge],
        w_time: float = 1.5,
        w_cost: float = 0.5,
        w_transfer: float = 1.0,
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

    def find_shortest_path(self, origin: str, destination: str) -> Optional[Route]:
        """Cheapest route by `calculate_weight` (time+cost+transfer penalty).
        Returns None if origin and destination are disconnected. Raises
        ValueError if either stop is not in the graph."""
        return self._search(self.graph, origin, destination)

    def find_k_shortest_paths(self, origin: str, destination: str, k: int = 3) -> List[Route]:
        """PoC k-shortest-paths: find the best route, remove its edges, repeat."""
        working_graph = {node: list(node_edges) for node, node_edges in self.graph.items()}
        routes: List[Route] = []

        for _ in range(k):
            route = self._search(working_graph, origin, destination)
            if route is None:
                break
            routes.append(route)
            if len(route.path) < 2:
                # self-loop (origin == destination): no edges to remove, so
                # searching again would just return the same route forever.
                break
            for a, b in zip(route.path, route.path[1:]):
                working_graph[a] = [e for e in working_graph[a] if e.to_stop != b]

        return routes

    def _search(self, graph: Dict[str, List[Edge]], origin: str, destination: str) -> Optional[Route]:
        if origin not in graph:
            raise ValueError(f"Unknown origin stop: {origin!r}")
        if destination not in graph:
            raise ValueError(f"Unknown destination stop: {destination!r}")

        if origin == destination:
            return Route(
                path=[origin],
                mode_sequence=[],
                total_time=0,
                total_cost=0,
                total_distance_km=0,
                transfers=0,
                comfort_level=0,
                accessibility=0,
                weight=0,
                legs=[],
            )

        # state: (weight, path, modes, total_time, total_cost, total_distance, comfort_sum, access_sum)
        best: Dict[str, tuple] = {origin: (0.0, [origin], [], 0.0, 0.0, 0.0, 0.0, 0.0)}

        # Bellman-Ford, not a visited-set Dijkstra: comfort/accessibility
        # bonuses can make edge_weight negative, which breaks Dijkstra's
        # early-finalization correctness guarantee (a node finalized via a
        # suboptimal path is never reconsidered even if a later
        # negative-weight edge would improve it). Bellman-Ford relaxes all
        # edges up to len(graph)-1 times, which stays correct under
        # negative weights (short of an actual negative cycle).
        node_count = len(graph)
        for _ in range(max(node_count - 1, 1)):
            updated = False
            for node, state in list(best.items()):
                weight, path, modes, total_time, total_cost, total_distance, comfort_sum, access_sum = state
                for edge in graph.get(node, []):
                    if edge.to_stop in path:
                        continue  # never revisit a stop within the same path
                    new_modes = modes + [edge.mode]
                    added_transfer = _count_transfers(new_modes) - _count_transfers(modes)
                    is_new_leg = not modes or modes[-1] != edge.mode
                    added_cost = edge.cost_rp if is_new_leg else 0
                    added_comfort = edge.comfort_level if is_new_leg else 0
                    added_accessibility = edge.accessibility_level if is_new_leg else 0
                    edge_weight = calculate_weight(
                        edge.time_minutes,
                        added_cost,
                        added_transfer,
                        added_comfort,
                        added_accessibility,
                        self.w_time,
                        self.w_cost,
                        self.w_transfer,
                        self.w_comfort,
                        self.w_accessibility,
                    )
                    new_weight = weight + edge_weight
                    existing = best.get(edge.to_stop)
                    if existing is None or new_weight < existing[0]:
                        best[edge.to_stop] = (
                            new_weight,
                            path + [edge.to_stop],
                            new_modes,
                            total_time + edge.time_minutes,
                            total_cost + added_cost,
                            total_distance + edge.distance_km,
                            comfort_sum + edge.comfort_level,
                            access_sum + edge.accessibility_level,
                        )
                        updated = True
            if not updated:
                break

        if destination not in best:
            return None

        weight, path, modes, total_time, total_cost, total_distance, comfort_sum, access_sum = best[destination]
        segments = len(modes)
        return Route(
            path=path,
            mode_sequence=modes,
            total_time=total_time,
            total_cost=total_cost,
            total_distance_km=total_distance,
            transfers=_count_transfers(modes),
            comfort_level=comfort_sum / segments if segments else 0,
            accessibility=access_sum / segments if segments else 0,
            weight=weight,
            legs=_build_legs(path, modes, graph),
        )
