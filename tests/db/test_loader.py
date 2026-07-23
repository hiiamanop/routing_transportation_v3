import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from db.loader import load_graph
from db.models import Base, EdgeModel, RouteModel, StopModel


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def test_load_graph_returns_stop_and_edge_domain_objects(session):
    route = RouteModel(name="Feeder Koridor 1", mode="Angkot")
    session.add(route)
    session.flush()

    stop_a = StopModel(external_stop_id="Feeder_Koridor_1_1", name="A", route_id=route.id, lat=-2.9, lon=104.7)
    stop_b = StopModel(external_stop_id="Feeder_Koridor_1_2", name="B", route_id=route.id, lat=-2.91, lon=104.7)
    session.add_all([stop_a, stop_b])
    session.flush()

    edge = EdgeModel(
        from_stop_id=stop_a.id,
        to_stop_id=stop_b.id,
        edge_type="transit",
        route_id=route.id,
        mode="Angkot",
        distance_km=1.0,
        time_minutes=5.0,
        cost_rp=5000,
        comfort_level=2.5,
        accessibility_level=2.8,
    )
    session.add(edge)
    session.commit()

    stops, edges = load_graph(session)

    assert len(stops) == 2
    assert {s.stop_id for s in stops} == {"Feeder_Koridor_1_1", "Feeder_Koridor_1_2"}
    assert all(s.mode == "Angkot" and s.route == "Feeder Koridor 1" for s in stops)

    assert len(edges) == 1
    assert edges[0].from_stop == "Feeder_Koridor_1_1"
    assert edges[0].to_stop == "Feeder_Koridor_1_2"
    assert edges[0].time_minutes == 5.0


def test_load_graph_handles_transfer_edges_with_no_route(session):
    stop_a = StopModel(external_stop_id="A", name="A", route_id=None, lat=0, lon=0)
    stop_b = StopModel(external_stop_id="B", name="B", route_id=None, lat=0, lon=0)
    session.add_all([stop_a, stop_b])
    session.flush()

    edge = EdgeModel(
        from_stop_id=stop_a.id,
        to_stop_id=stop_b.id,
        edge_type="transfer",
        route_id=None,
        mode="Walking",
        distance_km=0.1,
        time_minutes=1.2,
        cost_rp=0,
        comfort_level=3.0,
        accessibility_level=3.0,
    )
    session.add(edge)
    session.commit()

    stops, edges = load_graph(session)

    assert edges[0].route == "Transfer"
    assert edges[0].mode == "Walking"
