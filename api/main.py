"""FastAPI service wrapping TransportIntegrationSystem — see docs/API_contract.md."""

import logging
import os
from contextlib import asynccontextmanager
from functools import lru_cache
from typing import Dict, List, Optional

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.encoders import jsonable_encoder
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from core.constants import ACCESS_EGRESS_RADIUS_METERS, MODE_ATTRIBUTES, WALKING_SPEED_KMH
from core.dijkstra import Edge
from core.integration import TransportIntegrationSystem
from core.models import Stop
from data.graph_builder import haversine_km
from db.loader import load_graph
from db.models import RecommendationHistoryModel, RouteModel, StopModel

logger = logging.getLogger(__name__)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_USER_AGENT = "PalembangTransportPoC/1.0 (TKT-3 research PoC, Universitas Sriwijaya)"


@lru_cache(maxsize=512)
def _geocode_via_nominatim(query: str) -> Optional[dict]:
    """Look up a free-text place name via OSM Nominatim, returning the top match or None."""
    response = httpx.get(
        NOMINATIM_URL,
        params={"q": f"{query}, Palembang, Indonesia", "format": "json", "limit": 1},
        headers={"User-Agent": NOMINATIM_USER_AGENT},
        timeout=5.0,
    )
    response.raise_for_status()
    results = response.json()
    return results[0] if results else None


NOMINATIM_SUGGEST_LIMIT = 5


@lru_cache(maxsize=512)
def _geocode_suggestions_via_nominatim(query: str) -> list:
    """Look up up to NOMINATIM_SUGGEST_LIMIT candidate places via OSM
    Nominatim, for a live search-as-you-type dropdown."""
    response = httpx.get(
        NOMINATIM_URL,
        params={
            "q": f"{query}, Palembang, Indonesia",
            "format": "json",
            "limit": NOMINATIM_SUGGEST_LIMIT,
        },
        headers={"User-Agent": NOMINATIM_USER_AGENT},
        timeout=5.0,
    )
    response.raise_for_status()
    return response.json()


OSRM_BASE_URL = "https://router.project-osrm.org/route/v1"


# ponytail: failures are cached too — a transient OSRM blip degrades that
# leg to a straight line until process restart or cache eviction; add a
# negative-cache skip (don't cache None) if stale failures become a problem.
@lru_cache(maxsize=1024)
def _osrm_geometry(from_lat: float, from_lon: float, to_lat: float, to_lon: float, profile: str) -> Optional[list]:
    """Fetch a road-snapped path from the public OSRM demo server. Returns a
    list of [lat, lon] pairs, or None if the request fails — this is a
    visual enhancement, not a data-correctness requirement, so callers must
    fall back to a straight line rather than propagate the failure."""
    try:
        response = httpx.get(
            f"{OSRM_BASE_URL}/{profile}/{from_lon},{from_lat};{to_lon},{to_lat}",
            params={"overview": "full", "geometries": "geojson"},
            timeout=3.0,
        )
        response.raise_for_status()
        body = response.json()
        if body.get("code") != "Ok":
            return None
        coordinates = body["routes"][0]["geometry"]["coordinates"]
        return [[lat, lon] for lon, lat in coordinates]  # GeoJSON is [lon, lat]; flip for Leaflet
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError):
        return None


def _leg_profile(mode: str) -> str:
    return "foot" if mode == "Walking" else "driving"


def _enrich_leg(leg, stop_by_id, origin_point, destination_point) -> dict:
    """Resolve a Leg's endpoint coordinates (real stop, or the request's
    origin/destination point for synthetic access/egress endpoints) and
    attach a road-snapped geometry."""

    def _coords(stop_id):
        if stop_id == "origin" and origin_point is not None:
            return origin_point
        if stop_id == "destination" and destination_point is not None:
            return destination_point
        stop = stop_by_id[stop_id]
        return (stop.lat, stop.lon)

    from_lat, from_lon = _coords(leg.from_stop)
    to_lat, to_lon = _coords(leg.to_stop)
    geometry = _osrm_geometry(from_lat, from_lon, to_lat, to_lon, _leg_profile(leg.mode))

    return {
        **vars(leg),
        "from_lat": from_lat, "from_lon": from_lon,
        "to_lat": to_lat, "to_lon": to_lon,
        "geometry": geometry,
    }


def _nearest_stop(lat: float, lon: float, stops: List[Stop]) -> Stop:
    """Return the stop with the smallest haversine distance to (lat, lon)."""
    return min(stops, key=lambda stop: haversine_km(lat, lon, stop.lat, stop.lon))


def _access_egress_edges(
    point_lat: float,
    point_lon: float,
    stop_by_id: Dict[str, Stop],
    resolved_stop_id: str,
    node_id: str,
    is_access: bool,
    radius_km: float = ACCESS_EGRESS_RADIUS_METERS / 1000,
) -> List[Edge]:
    """Walking edges between a synthetic node ("origin"/"destination") and
    every real stop within radius_km — not just the single globally-nearest
    one — so Dijkstra can trade off riding further vs. alighting early and
    walking the rest (docs/rule.md §4). Always includes resolved_stop_id
    even if it falls outside radius_km, so a request never has fewer
    candidates than the old single-nearest-stop behavior."""
    attrs = MODE_ATTRIBUTES["Walking"]
    candidates = {
        stop_id: stop
        for stop_id, stop in stop_by_id.items()
        if haversine_km(point_lat, point_lon, stop.lat, stop.lon) <= radius_km
    }
    candidates.setdefault(resolved_stop_id, stop_by_id[resolved_stop_id])

    edges = []
    for stop in candidates.values():
        distance_km = haversine_km(point_lat, point_lon, stop.lat, stop.lon)
        time_minutes = distance_km / WALKING_SPEED_KMH * 60
        from_stop, to_stop = (node_id, stop.stop_id) if is_access else (stop.stop_id, node_id)
        edges.append(
            Edge(
                from_stop=from_stop,
                to_stop=to_stop,
                mode="Walking",
                route="Access" if is_access else "Egress",
                distance_km=distance_km,
                time_minutes=time_minutes,
                cost_rp=attrs["cost_rp"],
                comfort_level=attrs["comfort_level"],
                accessibility_level=attrs["accessibility_level"],
            )
        )
    return edges


@asynccontextmanager
async def lifespan(app: FastAPI):
    engine = create_engine(os.environ["DATABASE_URL"])
    with Session(engine) as session:
        stops, edges = load_graph(session)
        stop_pk_by_external_id = {
            row.external_stop_id: row.id for row in session.query(StopModel).all()
        }

    app.state.engine = engine
    app.state.stops = stops
    app.state.edges = edges
    app.state.stop_by_id = {stop.stop_id: stop for stop in stops}
    app.state.stop_pk_by_external_id = stop_pk_by_external_id

    yield


app = FastAPI(title="Palembang Multimodal Transport PoC", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/routes")
def list_routes(request: Request):
    with Session(request.app.state.engine) as session:
        return [
            {"id": route.id, "name": route.name, "mode": route.mode}
            for route in session.query(RouteModel).all()
        ]


@app.get("/stops")
def list_stops(request: Request, route: Optional[str] = None, mode: Optional[str] = None):
    stops = request.app.state.stops
    if route is not None:
        stops = [stop for stop in stops if stop.route == route]
    if mode is not None:
        stops = [stop for stop in stops if stop.mode == mode]

    return [
        {
            "stop_id": stop.stop_id,
            "name": stop.name,
            "route": stop.route,
            "mode": stop.mode,
            "lat": stop.lat,
            "lon": stop.lon,
        }
        for stop in stops
    ]


@app.get("/geocode")
def geocode(request: Request, q: str):
    """Resolve a free-text place name to the nearest transit stop via OSM Nominatim."""
    try:
        result = _geocode_via_nominatim(q)
        if result is None:
            return {"stop_id": None}
        lat, lon = float(result["lat"]), float(result["lon"])
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise HTTPException(status_code=502, detail="Geocoding service unavailable")

    nearest = _nearest_stop(lat, lon, request.app.state.stops)

    return {
        "stop_id": nearest.stop_id,
        "name": nearest.name,
        "distance_km": round(haversine_km(lat, lon, nearest.lat, nearest.lon), 3),
    }


@app.get("/geocode/suggest")
def geocode_suggest(q: str):
    """Return up to 5 raw place candidates from OSM Nominatim, for a live
    search-as-you-type dropdown. No nearest-stop resolution here — kept
    cheap since this fires on every debounced keystroke."""
    try:
        results = _geocode_suggestions_via_nominatim(q)
        return [
            {"display_name": result["display_name"], "lat": float(result["lat"]), "lon": float(result["lon"])}
            for result in results
        ]
    except (httpx.HTTPError, KeyError, ValueError, TypeError):
        raise HTTPException(status_code=502, detail="Geocoding service unavailable")


@app.get("/geocode/resolve")
def geocode_resolve(request: Request, lat: float, lon: float):
    """Resolve a chosen lat/lon (from a /geocode/suggest pick) to the
    nearest transit stop. No Nominatim call — the frontend already has
    coordinates from the suggestion the user clicked."""
    nearest = _nearest_stop(lat, lon, request.app.state.stops)
    return {
        "stop_id": nearest.stop_id,
        "name": nearest.name,
        "distance_km": round(haversine_km(lat, lon, nearest.lat, nearest.lon), 3),
    }


@app.get("/recommendations")
def get_recommendations(
    request: Request,
    origin: str,
    destination: str,
    k: int = 3,
    w_time: float = 1.5,
    w_cost: float = 0.5,
    w_transfer: float = 1.0,
    w_comfort: float = 0.0,
    w_accessibility: float = 0.0,
    origin_lat: Optional[float] = None,
    origin_lon: Optional[float] = None,
    destination_lat: Optional[float] = None,
    destination_lon: Optional[float] = None,
):
    stop_by_id = request.app.state.stop_by_id
    if origin not in stop_by_id:
        raise HTTPException(status_code=400, detail=f"Unknown stop_id: {origin!r}")
    if destination not in stop_by_id:
        raise HTTPException(status_code=400, detail=f"Unknown stop_id: {destination!r}")

    edges: List[Edge] = list(request.app.state.edges)

    search_origin = origin
    if origin_lat is not None and origin_lon is not None:
        search_origin = "origin"
        edges += _access_egress_edges(origin_lat, origin_lon, stop_by_id, origin, "origin", is_access=True)

    search_destination = destination
    if destination_lat is not None and destination_lon is not None:
        search_destination = "destination"
        edges += _access_egress_edges(
            destination_lat, destination_lon, stop_by_id, destination, "destination", is_access=False
        )

    system = TransportIntegrationSystem(
        edges, w_time=w_time, w_cost=w_cost, w_transfer=w_transfer,
        w_comfort=w_comfort, w_accessibility=w_accessibility, stop_ids=stop_by_id.keys()
    )
    recommendations = system.get_recommendations(search_origin, search_destination, k=k)
    for rec in recommendations:
        # search_origin/search_destination may be the synthetic "origin"/
        # "destination" node ids — the API always reports the real requested
        # stop_ids back to the client, not the internal search node.
        rec.origin = origin
        rec.destination = destination

    origin_point = (origin_lat, origin_lon) if origin_lat is not None and origin_lon is not None else None
    destination_point = (
        (destination_lat, destination_lon)
        if destination_lat is not None and destination_lon is not None
        else None
    )

    if recommendations:
        recommendations_json = []
        for rec in recommendations:
            rec_dict = vars(rec).copy()
            rec_dict["legs"] = [
                _enrich_leg(leg, stop_by_id, origin_point, destination_point) for leg in rec.legs
            ]
            recommendations_json.append(rec_dict)
        body = {
            "status": "success",
            "origin": origin,
            "destination": destination,
            "recommendations": recommendations_json,
        }
    else:
        body = {
            "status": "error",
            "message": "No routes available between origin and destination",
            "recommendations": [],
        }

    # TODO(known gap, not in scope for this change): _persist_history only
    # logs w_time/w_cost/w_transfer, not the newer w_comfort/w_accessibility.
    try:
        _persist_history(request.app.state, origin, destination, k, w_time, w_cost, w_transfer, body)
    except Exception:
        # History logging is a side-effect, not the primary deliverable — a
        # DB write failure here must not turn an already-computed, valid
        # recommendation into a 500 for the client.
        logger.exception("Failed to persist recommendation_history")

    return body


def _persist_history(
    state,
    origin: str,
    destination: str,
    k: int,
    w_time: float,
    w_cost: float,
    w_transfer: float,
    response: dict,
) -> None:
    stop_pk_by_external_id = state.stop_pk_by_external_id
    with Session(state.engine) as session:
        session.add(
            RecommendationHistoryModel(
                origin_stop_id=stop_pk_by_external_id[origin],
                destination_stop_id=stop_pk_by_external_id[destination],
                k=k,
                weights={"w_time": w_time, "w_cost": w_cost, "w_transfer": w_transfer},
                response=jsonable_encoder(response),
            )
        )
        session.commit()
