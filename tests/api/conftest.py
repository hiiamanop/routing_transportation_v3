import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.dijkstra import Edge
from core.models import Stop
from data.seed import seed
from db.models import Base


@pytest.fixture(autouse=True)
def clear_geometry_cache():
    """Clear the OSRM geometry cache before each test."""
    import api.main
    api.main._osrm_geometry.cache_clear()
    yield
    api.main._osrm_geometry.cache_clear()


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

    from fastapi.testclient import TestClient
    from api.main import app

    with TestClient(app) as test_client:
        yield test_client, engine
