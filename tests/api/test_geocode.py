import httpx

import api.main


def test_geocode_returns_nearest_stop(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(api.main, "_geocode_via_nominatim", lambda query: {"lat": "-2.9", "lon": "104.7"})

    response = test_client.get("/geocode", params={"q": "Talang Kelapa"})

    assert response.status_code == 200
    body = response.json()
    assert body["stop_id"] == "Feeder_Koridor_1_1"
    assert body["distance_km"] == 0.0


def test_geocode_no_match_returns_null_stop_id(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(api.main, "_geocode_via_nominatim", lambda query: None)

    response = test_client.get("/geocode", params={"q": "nonexistent place xyzzy"})

    assert response.status_code == 200
    assert response.json() == {"stop_id": None}


def test_geocode_upstream_failure_returns_502(client, monkeypatch):
    test_client, _ = client

    def boom(query):
        raise httpx.HTTPError("boom")

    monkeypatch.setattr(api.main, "_geocode_via_nominatim", boom)

    response = test_client.get("/geocode", params={"q": "Talang Kelapa"})

    assert response.status_code == 502


def test_geocode_malformed_response_returns_502(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(api.main, "_geocode_via_nominatim", lambda query: {"unexpected": "shape"})

    response = test_client.get("/geocode", params={"q": "Talang Kelapa"})

    assert response.status_code == 502


def test_geocode_suggest_returns_multiple_candidates(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(
        api.main,
        "_geocode_suggestions_via_nominatim",
        lambda query: [
            {"display_name": "Talang Kelapa, Palembang", "lat": "-2.9", "lon": "104.7"},
            {"display_name": "Talang Kelapa ATS, Palembang", "lat": "-2.91", "lon": "104.71"},
        ],
    )

    response = test_client.get("/geocode/suggest", params={"q": "Talang Kelapa"})

    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    assert body[0] == {"display_name": "Talang Kelapa, Palembang", "lat": -2.9, "lon": 104.7}


def test_geocode_suggest_no_match_returns_empty_list(client, monkeypatch):
    test_client, _ = client
    monkeypatch.setattr(api.main, "_geocode_suggestions_via_nominatim", lambda query: [])

    response = test_client.get("/geocode/suggest", params={"q": "nonexistent place xyzzy"})

    assert response.status_code == 200
    assert response.json() == []


def test_geocode_suggest_upstream_failure_returns_502(client, monkeypatch):
    test_client, _ = client

    def boom(query):
        raise httpx.HTTPError("boom")

    monkeypatch.setattr(api.main, "_geocode_suggestions_via_nominatim", boom)

    response = test_client.get("/geocode/suggest", params={"q": "Talang Kelapa"})

    assert response.status_code == 502


def test_geocode_resolve_returns_nearest_stop_without_calling_nominatim(client, monkeypatch):
    test_client, _ = client
    calls = []
    monkeypatch.setattr(
        api.main,
        "_geocode_suggestions_via_nominatim",
        lambda query: calls.append(query) or [],
    )

    response = test_client.get("/geocode/resolve", params={"lat": -2.9, "lon": 104.7})

    assert response.status_code == 200
    body = response.json()
    assert body["stop_id"] == "Feeder_Koridor_1_1"
    assert body["distance_km"] == 0.0
    assert calls == []
