from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Position(Contract):
    lon: float = Field(ge=-180, le=180)
    lat: float = Field(ge=-90, le=90)


class Aversion(StrEnum):
    LOW = "low"
    BALANCED = "balanced"
    MAXIMUM = "maximum_safety"


class RouteRequest(Contract):
    origin: str | Position
    destination: str | Position
    risk_aversion: Aversion = Aversion.BALANCED
    simulation_rain_mm: float | None = Field(default=None, ge=0, le=250)


Longitude = Annotated[float, Field(ge=-180, le=180, strict=True)]
Latitude = Annotated[float, Field(ge=-90, le=90, strict=True)]
Coordinate = tuple[Longitude, Latitude]


class PointGeometry(Contract):
    type: Literal["Point"] = "Point"
    coordinates: Coordinate


class LineGeometry(Contract):
    type: Literal["LineString"] = "LineString"
    coordinates: list[Coordinate] = Field(min_length=2)


Geometry = Annotated[PointGeometry | LineGeometry, Field(discriminator="type")]


class Feature(Contract):
    type: Literal["Feature"] = "Feature"
    geometry: Geometry
    properties: dict[str, str | int | float | bool | None]


class FeatureCollection(Contract):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[Feature]


class RouteLine(Contract):
    geojson: FeatureCollection
    distance_m: float
    eta_sec: float
    weighted_cost: float
    unknown_risk_edges: int
    max_known_risk: float | None


class RouteResponse(Contract):
    revision: int
    fastest: RouteLine
    detour: RouteLine
    avoided: FeatureCollection
    identical: bool
    scenario_rain_mm: float | None
    latency_ms: float
    valid_until: AwareDatetime
    snapped_origin: Position
    snapped_destination: Position
    district_connectivity: list["DistrictScore"]


class DistrictScore(Contract):
    district_id: str
    district: str
    percent: float
    mapped_km: float


class IncidentInput(Contract):
    id: UUID
    position: Position
    incident_type: Literal["landslide", "flash_flood", "road_washout", "road_subsidence"]
    severity: Annotated[int, Field(ge=1, le=5, strict=True)]
    passability: Literal["blocked", "single_lane"]
    reported_at: AwareDatetime


class IncidentReceipt(Contract):
    id: UUID
    matched: bool
    verified: bool
    revision: int


class RoadViewport(Contract):
    truncated: bool
    revision: int
    roads: FeatureCollection


class NetworkStatus(Contract):
    revision: int
    geography_generation: int
    edges: int
    closed_edges: int
    elevated_edges: int
    scored_edges: int
    risk_alert: float
    weather_at: AwareDatetime | None
    weather_fresh: bool
    model_loaded: bool
    scenario_available: bool
    hubs: dict[str, Coordinate]


class OfflineTileManifest(Contract):
    generation: int
    bounds: tuple[float, float, float, float]
    urls: list[str]


class VehicleState(Contract):
    id: UUID
    code: str
    cargo: Literal["Medical", "Fuel", "Food Grains"]
    position: Position
    status: Literal["moving", "rerouting", "waiting"]


class Alert(Contract):
    id: str
    code: str
    edge_id: int
    distance_m: int
    blocked: bool
    time: datetime


class FleetFrame(Contract):
    simulated: Literal[True] = True
    revision: int
    vehicles: list[VehicleState]
    alerts: list[Alert]
