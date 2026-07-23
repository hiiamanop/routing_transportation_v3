"""Shared domain types used across core/, data/, db/, api/."""

from dataclasses import dataclass


@dataclass
class Stop:
    """A transit stop/station."""

    stop_id: str
    name: str
    lat: float
    lon: float
    mode: str
    route: str
