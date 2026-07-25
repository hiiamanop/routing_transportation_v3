import pytest
from sqlalchemy.orm import Session

from db.models import RecommendationHistoryModel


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
