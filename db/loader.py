"""Reads the seeded Postgres graph into core/ domain objects."""

from typing import List, Tuple

from sqlalchemy.orm import Session

from core.dijkstra import Edge
from core.models import Stop
from db.models import EdgeModel, RouteModel, StopModel


def load_graph(session: Session) -> Tuple[List[Stop], List[Edge]]:
    routes_by_id = {route.id: route for route in session.query(RouteModel).all()}

    stops: List[Stop] = []
    external_id_by_pk = {}
    for row in session.query(StopModel).all():
        route = routes_by_id.get(row.route_id)
        stops.append(
            Stop(
                stop_id=row.external_stop_id,
                name=row.name,
                lat=row.lat,
                lon=row.lon,
                mode=route.mode if route else "Walking",
                route=route.name if route else "",
            )
        )
        external_id_by_pk[row.id] = row.external_stop_id

    edges: List[Edge] = [
        Edge(
            from_stop=external_id_by_pk[row.from_stop_id],
            to_stop=external_id_by_pk[row.to_stop_id],
            mode=row.mode,
            route=routes_by_id[row.route_id].name if row.route_id else "Transfer",
            distance_km=row.distance_km,
            time_minutes=row.time_minutes,
            cost_rp=row.cost_rp,
            comfort_level=row.comfort_level,
            accessibility_level=row.accessibility_level,
        )
        for row in session.query(EdgeModel).all()
    ]

    return stops, edges
