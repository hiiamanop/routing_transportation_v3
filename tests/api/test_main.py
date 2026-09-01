import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from api.main import _access_egress_edges
from core.dijkstra import Edge
from core.models import Stop
from data.seed import seed
from db.models import Base, RecommendationHistoryModel


@pytest.fixture(autouse=True)
def _no_real_osrm_calls(monkeypatch):
    """Prevent real network calls to OSRM in test_main.py tests by default.
    Individual tests can override this by calling monkeypatch.setattr again."""
    import api.main
    monkeypatch.setattr(api.main, "_osrm_geometry", lambda *args, **kwargs: None)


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


def test_recommendations_includes_legs(client, monkeypatch):
    test_client, _ = client
    import api.main

    monkeypatch.setattr(api.main, "_osrm_geometry", lambda *args, **kwargs: None)

    response = test_client.get(
        "/recommendations",
        params={"origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1},
    )

    assert response.status_code == 200
    legs = response.json()["recommendations"][0]["legs"]
    assert legs == [
        {
            "mode": "Angkot",
            "route": "Feeder Koridor 1",
            "from_stop": "Feeder_Koridor_1_1",
            "to_stop": "Feeder_Koridor_1_2",
            "distance_km": 1.0,
            "time_minutes": 5.0,
            "cost_rp": 5000,
            "from_lat": -2.9,
            "from_lon": 104.7,
            "to_lat": -2.91,
            "to_lon": 104.7,
            "geometry": None,
        }
    ]


def test_recommendations_accepts_comfort_accessibility_weights(client):
    test_client, _ = client
    response = test_client.get(
        "/recommendations",
        params={
            "origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1,
            "w_comfort": 2.0, "w_accessibility": 1.5,
        },
    )

    assert response.status_code == 200
    assert response.json()["status"] == "success"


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
        row = session.query(RecommendationHistoryModel).one()
        assert row.response["recommendations"][0]["legs"], "persisted response should include the legs field"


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


def test_recommendations_with_origin_point_adds_access_leg(client):
    test_client, _ = client
    response = test_client.get(
        "/recommendations",
        params={
            "origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1,
            "origin_lat": -2.905, "origin_lon": 104.705,
        },
    )

    assert response.status_code == 200
    legs = response.json()["recommendations"][0]["legs"]
    assert legs[0]["mode"] == "Walking"
    assert legs[0]["route"] == "Access"
    assert legs[0]["from_stop"] == "origin"


def test_recommendations_with_destination_point_adds_egress_leg(client):
    test_client, _ = client
    response = test_client.get(
        "/recommendations",
        params={
            "origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1,
            "destination_lat": -2.915, "destination_lon": 104.705,
        },
    )

    assert response.status_code == 200
    legs = response.json()["recommendations"][0]["legs"]
    assert legs[-1]["mode"] == "Walking"
    assert legs[-1]["route"] == "Egress"
    assert legs[-1]["to_stop"] == "destination"


def test_access_egress_edges_includes_all_stops_within_radius():
    stop_by_id = {
        "Near": Stop(stop_id="Near", name="Near", lat=-2.900, lon=104.700, mode="Angkot", route="Feeder Koridor 1"),
        "AlsoNear": Stop(
            stop_id="AlsoNear", name="AlsoNear", lat=-2.9005, lon=104.7005, mode="Angkot", route="Feeder Koridor 2"
        ),
        "Far": Stop(stop_id="Far", name="Far", lat=-3.5, lon=105.5, mode="LRT", route="LRT Sumsel"),
    }

    edges = _access_egress_edges(-2.900, 104.700, stop_by_id, "Near", "origin", is_access=True, radius_km=0.5)

    to_stops = {e.to_stop for e in edges}
    assert to_stops == {"Near", "AlsoNear"}


def test_access_egress_edges_always_includes_resolved_stop_even_outside_radius():
    stop_by_id = {"Far": Stop(stop_id="Far", name="Far", lat=-3.5, lon=105.5, mode="LRT", route="LRT Sumsel")}

    edges = _access_egress_edges(-2.900, 104.700, stop_by_id, "Far", "origin", is_access=True, radius_km=0.5)

    assert len(edges) == 1
    assert edges[0].to_stop == "Far"


def test_access_egress_edges_egress_direction_points_into_synthetic_node():
    stop_by_id = {
        "Near": Stop(stop_id="Near", name="Near", lat=-2.900, lon=104.700, mode="Angkot", route="Feeder Koridor 1")
    }

    edges = _access_egress_edges(-2.900, 104.700, stop_by_id, "Near", "destination", is_access=False, radius_km=0.5)

    assert edges[0].from_stop == "Near"
    assert edges[0].to_stop == "destination"


def test_recommendations_alights_early_and_walks_instead_of_riding_to_resolved_stop(tmp_path, monkeypatch):
    """Regression test for the reported bug: destination is a short walk from
    an intermediate stop on the corridor being ridden, but the resolved
    `destination` stop_id is at the far end of that corridor. With only a
    single fixed egress leg, the old behavior rides the whole corridor then
    walks a long way back. With multi-candidate egress edges, Dijkstra should
    get off at the intermediate stop instead."""
    db_path = tmp_path / "test.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    engine = create_engine(f"sqlite:///{db_path}")
    Base.metadata.create_all(engine)

    stops = [
        Stop(stop_id="A1", name="A1", lat=-2.900, lon=104.700, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="A2", name="A2", lat=-2.910, lon=104.700, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="A3", name="A3", lat=-2.920, lon=104.700, mode="Angkot", route="Feeder Koridor 1"),
        Stop(stop_id="A4", name="A4", lat=-2.930, lon=104.700, mode="Angkot", route="Feeder Koridor 1"),
    ]
    hops = [("A1", "A2"), ("A2", "A3"), ("A3", "A4")]
    edges = [
        Edge(
            from_stop=a, to_stop=b, mode="Angkot", route="Feeder Koridor 1",
            distance_km=1.112, time_minutes=10.0, cost_rp=5000, comfort_level=2.5, accessibility_level=2.8,
        )
        for a, b in hops
    ]
    with Session(engine) as session:
        seed(session, stops, edges)

    import api.main
    monkeypatch.setattr(api.main, "_osrm_geometry", lambda *args, **kwargs: None)

    from fastapi.testclient import TestClient
    from api.main import app

    with TestClient(app) as test_client:
        response = test_client.get(
            "/recommendations",
            params={
                "origin": "A1", "destination": "A4", "k": 1,
                # ~55m south of A2, ~2.2km from A4
                "destination_lat": -2.9105, "destination_lon": 104.700,
            },
        )

    assert response.status_code == 200
    rec = response.json()["recommendations"][0]
    assert rec["legs"][-2]["to_stop"] == "A2"  # alighted at A2, not A4
    assert rec["total_time"] < 20  # A1->A2 ride (10min) + short walk, not the 30min+ ride-to-A4 detour
