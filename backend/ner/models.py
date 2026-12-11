"""ORM mappings for queries. Apply the SQL schema and migrations for DDL."""

from datetime import datetime
from uuid import UUID

from geoalchemy2 import Geometry
from geoalchemy2.elements import WKBElement
from sqlalchemy import BigInteger, Boolean, DateTime, Float, Identity, Integer, LargeBinary, SmallInteger, Text, false, func
from sqlalchemy.dialects.postgresql import ARRAY, DOUBLE_PRECISION, JSONB, REAL
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class RoadSegment(Base):
    __tablename__ = "road_segments"
    id: Mapped[int] = mapped_column(BigInteger, Identity(always=True), primary_key=True)
    osm_id: Mapped[list[int]] = mapped_column(ARRAY(BigInteger))
    source: Mapped[int] = mapped_column(BigInteger)
    target: Mapped[int] = mapped_column(BigInteger)
    edge_key: Mapped[int] = mapped_column(Integer)
    physical_key: Mapped[str] = mapped_column(Text)
    name: Mapped[str | None] = mapped_column(Text)
    highway_type: Mapped[str] = mapped_column(Text)
    highway_ref: Mapped[str | None] = mapped_column(Text)
    district_id: Mapped[str | None] = mapped_column(Text)
    geom: Mapped[WKBElement] = mapped_column(Geometry("LINESTRING", srid=4326))
    length_m: Mapped[float] = mapped_column(Float)
    slope_deg: Mapped[float | None] = mapped_column(REAL)
    elevation_m: Mapped[float | None] = mapped_column(REAL)
    terrain_coverage: Mapped[float] = mapped_column(REAL, server_default="0")
    base_speed_kmh: Mapped[float] = mapped_column(Float)
    rainfall_mm_24h: Mapped[float | None] = mapped_column(Float)
    forecast_mm_24h: Mapped[float | None] = mapped_column(Float)
    soil_saturation_index: Mapped[float | None] = mapped_column(Float)
    risk_score: Mapped[float | None] = mapped_column(DOUBLE_PRECISION)
    weather_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    hazard_model_sha256: Mapped[str | None] = mapped_column(Text)
    weather_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_blocked: Mapped[bool] = mapped_column(Boolean, server_default=false())


class Incident(Base):
    __tablename__ = "incidents"
    id: Mapped[UUID] = mapped_column(primary_key=True)
    geom: Mapped[WKBElement] = mapped_column(Geometry("POINT", srid=4326))
    physical_key: Mapped[str | None] = mapped_column(Text)
    incident_type: Mapped[str] = mapped_column(Text)
    severity: Mapped[int] = mapped_column(SmallInteger)
    passability: Mapped[str] = mapped_column(Text)
    reported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    verified: Mapped[bool] = mapped_column(Boolean, server_default=false())
    resolved: Mapped[bool] = mapped_column(Boolean, server_default=false())
    routing_valid_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    needs_road_review: Mapped[bool] = mapped_column(Boolean, server_default=false())
    photo: Mapped[bytes | None] = mapped_column(LargeBinary)
    payload_hash: Mapped[str] = mapped_column(Text)


class FleetVehicle(Base):
    __tablename__ = "fleet_vehicles"
    id: Mapped[UUID] = mapped_column(primary_key=True)
    vehicle_code: Mapped[str] = mapped_column(Text, unique=True)
    cargo_type: Mapped[str] = mapped_column(Text)
    current_geom: Mapped[WKBElement] = mapped_column(Geometry("POINT", srid=4326))
    status: Mapped[str] = mapped_column(Text)
    assigned_route: Mapped[dict[str, object]] = mapped_column(JSONB)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
