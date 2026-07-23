import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.dijkstra import Edge
from core.models import Stop
from data.seed import seed
from db.models import Base, RecommendationHistoryModel


@pytest.fixture
def client(tmp_path, monkeypatch):
    db_path = tmp_path / "test.db"
    database_url = f"sqlite:///{db_path}"
    monkeypatch.setenv("DATABASE_URL", database_url)

    engine = create_engine(database_url)
    Base.metadata.create_all(engine)

    stops = [
        Stop(stop_id="Feeder_Koridor_1_1", name="A", lat=-2.9, lon=104.7, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="Feeder_Koridor_1_2", name="B", lat=-2.91, lon=104.7, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="LRT_Sumsel_1", name="C", lat=-3.5, lon=105.5, mode="LRT", route="LRT Sumsel"),
    ]
    edges = [
        Edge(
            from_stop="Feeder_Koridor_1_1",
            to_stop="Feeder_Koridor_1_2",
            mode="Angkot",
            route="Feeder Koridor 1",
            distance_km=1.0,
            time_minutes=5.0,
            cost_rp=5000,
            comfort_level=2.5,
            accessibility_level=2.8,
        )
    ]
    with Session(engine) as session:
        seed(session, stops, edges)

    from api.main import app

    with TestClient(app) as test_client:
        yield test_client, engine


def test_health(client):
    test_client, _ = client
    response = test_client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_cors_header_present_for_cross_origin_request(client):
    test_client, _ = client
    response = test_client.get("/health", headers={"Origin": "http://localhost:8080"})

    assert response.headers.get("access-control-allow-origin") == "*"


def test_list_routes(client):
    test_client, _ = client
    response = test_client.get("/routes")

    assert response.status_code == 200
    names = {r["name"] for r in response.json()}
    assert names == {"Feeder Koridor 1", "LRT Sumsel"}


def test_list_stops_filtered_by_route(client):
    test_client, _ = client
    response = test_client.get("/stops", params={"route": "Feeder Koridor 1"})

    assert response.status_code == 200
    stop_ids = {s["stop_id"] for s in response.json()}
    assert stop_ids == {"Feeder_Koridor_1_1", "Feeder_Koridor_1_2"}


def test_recommendations_success(client):
    test_client, _ = client
    response = test_client.get(
        "/recommendations",
        params={"origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "success"
    assert len(body["recommendations"]) == 1
    assert body["recommendations"][0]["ranking"] == 1


def test_recommendations_no_route_returns_200_with_error_status(client):
    test_client, _ = client
    response = test_client.get(
        "/recommendations",
        params={"origin": "Feeder_Koridor_1_1", "destination": "LRT_Sumsel_1", "k": 3},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "error"
    assert body["recommendations"] == []


def test_recommendations_invalid_stop_returns_400(client):
    test_client, _ = client
    response = test_client.get(
        "/recommendations",
        params={"origin": "not_a_real_stop", "destination": "Feeder_Koridor_1_2"},
    )

    assert response.status_code == 400


def test_recommendation_persisted_to_history(client):
    test_client, engine = client
    test_client.get(
        "/recommendations",
        params={"origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1},
    )

    with Session(engine) as session:
        assert session.query(RecommendationHistoryModel).count() == 1


def test_recommendations_still_returns_200_when_history_persist_fails(client, monkeypatch):
    test_client, _ = client
    import api.main

    def _boom(*args, **kwargs):
        raise RuntimeError("db write failed")

    monkeypatch.setattr(api.main, "_persist_history", _boom)

    response = test_client.get(
        "/recommendations",
        params={"origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1},
    )

    assert response.status_code == 200
    assert response.json()["status"] == "success"
