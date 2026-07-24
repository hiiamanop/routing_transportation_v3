import httpx

import api.main


class _FakeOsrmResponse:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        pass

    def json(self):
        return self._body


def test_osrm_geometry_flips_lon_lat_to_lat_lon(monkeypatch):
    fake_body = {
        "code": "Ok",
        "routes": [{"geometry": {"coordinates": [[104.7, -2.9], [104.71, -2.91]]}}],
    }
    monkeypatch.setattr(api.main.httpx, "get", lambda *args, **kwargs: _FakeOsrmResponse(fake_body))

    result = api.main._osrm_geometry(-2.9, 104.7, -2.91, 104.71, "foot")

    assert result == [[-2.9, 104.7], [-2.91, 104.71]]


def test_osrm_geometry_returns_none_on_http_error(monkeypatch):
    def boom(*args, **kwargs):
        raise httpx.HTTPError("boom")

    monkeypatch.setattr(api.main.httpx, "get", boom)

    result = api.main._osrm_geometry(-2.9, 104.7, -2.91, 104.71, "foot")

    assert result is None


def test_osrm_geometry_returns_none_on_non_ok_code(monkeypatch):
    monkeypatch.setattr(
        api.main.httpx, "get", lambda *args, **kwargs: _FakeOsrmResponse({"code": "NoRoute"})
    )

    result = api.main._osrm_geometry(-2.9, 104.7, -2.91, 104.71, "foot")

    assert result is None


def test_osrm_geometry_returns_none_on_invalid_json(monkeypatch):
    class _BadJsonResponse:
        def raise_for_status(self):
            pass

        def json(self):
            raise ValueError("Expecting value: line 1 column 1 (char 0)")

    monkeypatch.setattr(api.main.httpx, "get", lambda *args, **kwargs: _BadJsonResponse())

    result = api.main._osrm_geometry(-2.9, 104.7, -2.91, 104.71, "foot")

    assert result is None


def test_recommendations_leg_includes_road_geometry_from_osrm(client, monkeypatch):
    test_client, _ = client
    calls = []

    def fake_osrm(from_lat, from_lon, to_lat, to_lon, profile):
        calls.append(profile)
        return [[from_lat, from_lon], [to_lat, to_lon]]

    monkeypatch.setattr(api.main, "_osrm_geometry", fake_osrm)

    response = test_client.get(
        "/recommendations",
        params={"origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1},
    )

    assert response.status_code == 200
    leg = response.json()["recommendations"][0]["legs"][0]
    assert leg["geometry"] == [[-2.9, 104.7], [-2.91, 104.7]]
    assert calls == ["driving"]  # Angkot leg -> driving profile


def test_recommendations_osrm_failure_falls_back_to_null_geometry(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(api.main, "_osrm_geometry", lambda *a, **k: None)

    response = test_client.get(
        "/recommendations",
        params={"origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1},
    )

    assert response.status_code == 200
    assert response.json()["recommendations"][0]["legs"][0]["geometry"] is None


def test_recommendations_walking_leg_uses_foot_profile(client, monkeypatch):
    test_client, _ = client
    calls = []
    monkeypatch.setattr(
        api.main, "_osrm_geometry",
        lambda from_lat, from_lon, to_lat, to_lon, profile: calls.append(profile) or None,
    )

    response = test_client.get(
        "/recommendations",
        params={
            "origin": "Feeder_Koridor_1_1", "destination": "Feeder_Koridor_1_2", "k": 1,
            "origin_lat": -2.905, "origin_lon": 104.705,
        },
    )

    assert response.status_code == 200
    assert calls[0] == "foot"  # access leg (Walking) -> foot profile
