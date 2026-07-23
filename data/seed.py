"""Idempotent DB seeder — entry point for the `seeder` Docker service.

docs/db_design.md §2: if `stops` is non-empty, skip (safe to re-run).
"""

import os
from typing import List

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.dijkstra import Edge
from core.models import Stop
from data.graph_builder import build
from db.models import Base, EdgeModel, RouteModel, StopModel


def seed(session: Session, stops: List[Stop], edges: List[Edge]) -> bool:
    """Returns True if seeding happened, False if the DB was already seeded."""
    if session.query(StopModel).first() is not None:
        return False

    route_mode_by_name = {stop.route: stop.mode for stop in stops}
    route_rows = {name: RouteModel(name=name, mode=mode) for name, mode in route_mode_by_name.items()}
    session.add_all(route_rows.values())
    session.flush()

    stop_rows = {}
    for stop in stops:
        row = StopModel(
            external_stop_id=stop.stop_id,
            name=stop.name,
            route_id=route_rows[stop.route].id,
            lat=stop.lat,
            lon=stop.lon,
        )
        session.add(row)
        stop_rows[stop.stop_id] = row
    session.flush()

    for edge in edges:
        is_transfer = edge.route == "Transfer"
        session.add(
            EdgeModel(
                from_stop_id=stop_rows[edge.from_stop].id,
                to_stop_id=stop_rows[edge.to_stop].id,
                edge_type="transfer" if is_transfer else "transit",
                route_id=None if is_transfer else route_rows[edge.route].id,
                mode=edge.mode,
                distance_km=edge.distance_km,
                time_minutes=edge.time_minutes,
                cost_rp=edge.cost_rp,
                comfort_level=edge.comfort_level,
                accessibility_level=edge.accessibility_level,
            )
        )

    session.commit()
    return True


def main() -> None:
    database_url = os.environ["DATABASE_URL"]
    engine = create_engine(database_url)
    Base.metadata.create_all(engine)

    stops, edges = build()
    with Session(engine) as session:
        if seed(session, stops, edges):
            print(f"Seeded {len(stops)} stops, {len(edges)} edges.")
        else:
            print("Database already seeded, skipping.")


if __name__ == "__main__":
    main()
