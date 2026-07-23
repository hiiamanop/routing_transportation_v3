import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from db.models import Base, EdgeModel, RecommendationHistoryModel, RouteModel, StopModel


@pytest.fixture
def session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as s:
        yield s


def test_route_stop_edge_round_trip(session):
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

    loaded = session.query(EdgeModel).one()
    assert loaded.from_stop_id == stop_a.id
    assert loaded.mode == "Angkot"
    assert loaded.route_id == route.id


def test_transfer_edge_has_nullable_route_id(session):
    stop_a = StopModel(external_stop_id="A", name="A", route_id=None, lat=0, lon=0)
    session.add(stop_a)
    session.flush()
    stop_b = StopModel(external_stop_id="B", name="B", route_id=None, lat=0, lon=0)
    session.add(stop_b)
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

    loaded = session.query(EdgeModel).filter_by(edge_type="transfer").one()
    assert loaded.route_id is None


def test_recommendation_history_stores_json_payload(session):
    stop_a = StopModel(external_stop_id="A", name="A", route_id=None, lat=0, lon=0)
    stop_b = StopModel(external_stop_id="B", name="B", route_id=None, lat=0, lon=0)
    session.add_all([stop_a, stop_b])
    session.flush()

    history = RecommendationHistoryModel(
        origin_stop_id=stop_a.id,
        destination_stop_id=stop_b.id,
        k=3,
        weights={"w_time": 1.0, "w_cost": 0.5, "w_transfer": 5.0},
        response={"status": "success", "recommendations": []},
    )
    session.add(history)
    session.commit()

    loaded = session.query(RecommendationHistoryModel).one()
    assert loaded.weights == {"w_time": 1.0, "w_cost": 0.5, "w_transfer": 5.0}
    assert loaded.response["status"] == "success"
    assert loaded.requested_at is not None
