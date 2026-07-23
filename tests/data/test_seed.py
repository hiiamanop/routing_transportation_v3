import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.dijkstra import Edge
from core.models import Stop
from data.seed import seed
from db.models import Base, EdgeModel, RouteModel, StopModel


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def sample_graph():
    stops = [
        Stop(stop_id="Feeder_Koridor_1_1", name="A", lat=-2.9, lon=104.7, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="LRT_Sumsel_1", name="B", lat=-2.95, lon=104.72, mode="LRT", route="LRT Sumsel"),
    ]
    edges = [
        Edge(
            from_stop="Feeder_Koridor_1_1",
            to_stop="LRT_Sumsel_1",
            mode="Walking",
            route="Transfer",
            distance_km=0.2,
            time_minutes=2.4,
            cost_rp=0,
            comfort_level=3.0,
            accessibility_level=3.0,
        )
    ]
    return stops, edges


def test_seed_populates_empty_database(session):
    stops, edges = sample_graph()

    seeded = seed(session, stops, edges)

    assert seeded is True
    assert session.query(RouteModel).count() == 2
    assert session.query(StopModel).count() == 2
    assert session.query(EdgeModel).count() == 1


def test_seed_transfer_edge_has_no_route(session):
    stops, edges = sample_graph()

    seed(session, stops, edges)

    edge_row = session.query(EdgeModel).one()
    assert edge_row.edge_type == "transfer"
    assert edge_row.route_id is None


def test_seed_is_idempotent(session):
    stops, edges = sample_graph()
    seed(session, stops, edges)

    seeded_again = seed(session, stops, edges)

    assert seeded_again is False
    assert session.query(StopModel).count() == 2
