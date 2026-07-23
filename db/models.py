"""SQLAlchemy schema — see docs/db_design.md for the table rationale."""

from datetime import datetime
from typing import Optional

from sqlalchemy import JSON, DateTime, Float, ForeignKey, Integer, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class RouteModel(Base):
    __tablename__ = "routes"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True)
    mode: Mapped[str] = mapped_column(String)


class StopModel(Base):
    __tablename__ = "stops"

    id: Mapped[int] = mapped_column(primary_key=True)
    external_stop_id: Mapped[str] = mapped_column(String, unique=True)
    name: Mapped[str] = mapped_column(String)
    route_id: Mapped[Optional[int]] = mapped_column(ForeignKey("routes.id"), nullable=True)
    lat: Mapped[float] = mapped_column(Float)
    lon: Mapped[float] = mapped_column(Float)


class EdgeModel(Base):
    __tablename__ = "edges"

    id: Mapped[int] = mapped_column(primary_key=True)
    from_stop_id: Mapped[int] = mapped_column(ForeignKey("stops.id"))
    to_stop_id: Mapped[int] = mapped_column(ForeignKey("stops.id"))
    edge_type: Mapped[str] = mapped_column(String)  # "transit" | "transfer"
    route_id: Mapped[Optional[int]] = mapped_column(ForeignKey("routes.id"), nullable=True)
    mode: Mapped[str] = mapped_column(String)
    distance_km: Mapped[float] = mapped_column(Float)
    time_minutes: Mapped[float] = mapped_column(Float)
    cost_rp: Mapped[float] = mapped_column(Float)
    comfort_level: Mapped[float] = mapped_column(Float)
    accessibility_level: Mapped[float] = mapped_column(Float)


class RecommendationHistoryModel(Base):
    __tablename__ = "recommendation_history"

    id: Mapped[int] = mapped_column(primary_key=True)
    origin_stop_id: Mapped[int] = mapped_column(ForeignKey("stops.id"))
    destination_stop_id: Mapped[int] = mapped_column(ForeignKey("stops.id"))
    k: Mapped[int] = mapped_column(Integer)
    weights: Mapped[dict] = mapped_column(JSON)
    response: Mapped[dict] = mapped_column(JSON)
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
