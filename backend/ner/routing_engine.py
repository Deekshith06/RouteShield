import asyncio
from collections import OrderedDict, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from threading import Lock
from math import isfinite
from time import perf_counter
from typing import TypedDict, cast

import asyncpg
import networkx as nx
import numpy as np
from pyproj import Geod, Transformer
from scipy.spatial import cKDTree
from shapely import from_wkb
from shapely.geometry import LineString
from shapely.errors import GEOSException

from .config import HUBS, RISK_ALERT
from .contracts import (Aversion, DistrictScore, Feature, FeatureCollection, LineGeometry,
                        Position, RouteLine, RouteRequest, RouteResponse)
from .ml_hazard_model import score

Point = tuple[float, float]
GEOD = Geod(ellps="WGS84")
METRIC = Transformer.from_crs("EPSG:4326",
    "+proj=aeqd +lat_0=25 +lon_0=93 +datum=WGS84 +units=m", always_xy=True)
ALPHA = {Aversion.LOW: 1.0, Aversion.BALANCED: 4.0, Aversion.MAXIMUM: 12.0}
UNKNOWN_PENALTY = 0.60
MAX_SPEED_MPS = 130 / 3.6
WEATHER_TTL = timedelta(hours=3)
SNAPSHOT_TTL = timedelta(seconds=120)
SNAP_LIMIT_M = 8000.0


class RouteUnavailable(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class Edge:
    id: int
    u: int
    v: int
    coords: list[Point]
    length: float
    speed: float
    slope: float | None
    saturation: float | None
    risk: float | None
    blocked: bool
    district: str | None
    district_id: str | None
    physical_key: str
    name: str | None
    ref: str | None

    @property
    def travel(self) -> float:
        return self.length * 3.6 / self.speed

    def feature(self, risk: float | None) -> Feature:
        return Feature(geometry=LineGeometry(coordinates=self.coords),
                       properties={"id": self.id, "risk": risk, "blocked": self.blocked,
                                   "name": self.name, "ref": self.ref})


@dataclass(slots=True)
class Snapshot:
    revision: int
    graph: nx.MultiDiGraph
    positions: dict[int, Point]
    edges: dict[int, Edge]
    nodes: list[int]
    index: cKDTree
    districts: list[DistrictScore]
    as_of: datetime
    valid_until: datetime
    components: dict[int, int]
    condensation: nx.DiGraph
    model_digests: frozenset[str]

    @property
    def generation(self) -> tuple[int, datetime]:
        return self.revision, self.as_of

    def candidates(self, point: Point, *, origin: bool | None = None) -> list[tuple[float, int]]:
        x, y = METRIC.transform(*point)
        if not (isfinite(x) and isfinite(y)):
            raise RouteUnavailable("Point cannot be projected into the study region")
        # A wide projected search allows local scale distortion. WGS84 enforces the final radius.
        indexes = self.index.query_ball_point((x, y), SNAP_LIMIT_M * 1.04)
        degree = self.graph.out_degree if origin is True else self.graph.in_degree
        results = []
        for index in indexes:
            node = self.nodes[index]
            if origin is not None and degree(node) == 0:
                continue
            distance = GEOD.inv(*point, *self.positions[node])[2]
            if distance <= SNAP_LIMIT_M:
                results.append((distance, node))
        return sorted(results)

    def snap(self, point: Point) -> int:
        candidates = self.candidates(point)
        if not candidates:
            raise RouteUnavailable("No imported routing node within 8 km of the requested point")
        return candidates[0][1]

    @staticmethod
    def endpoint(point: Position | str) -> Point:
        if isinstance(point, str):
            if point not in HUBS:
                raise RouteUnavailable(f"Unknown hub: {point}")
            return HUBS[point]
        return point.lon, point.lat

    def connected_pair(self, start: Point, finish: Point) -> tuple[int, int]:
        if start == finish:
            raise RouteUnavailable("Origin and destination must differ")
        origins = self.candidates(start, origin=True)
        destinations = self.candidates(finish, origin=False)
        if not origins or not destinations:
            raise RouteUnavailable("No passable routing node within 8 km of one of the endpoints")
        # Only the nearest two destinations in each SCC are needed because a
        # route must use two distinct nodes.
        destinations_by_component: dict[int, list[tuple[float, int]]] = defaultdict(list)
        for distance, node in destinations:
            options = destinations_by_component[self.components[node]]
            if len(options) < 2:
                options.append((distance, node))

        preferred: dict[int, list[tuple[float, int]]] = {}
        best: tuple[float, int, int] | None = None
        for from_distance, source in origins:
            if best is not None and from_distance > best[0]:
                break
            component = self.components[source]
            if component not in preferred:
                reachable = nx.descendants(self.condensation, component) | {component}
                preferred[component] = sorted(
                    candidate for destination in reachable
                    for candidate in destinations_by_component.get(destination, ())
                )[:2]
            for to_distance, target in preferred[component]:
                if source != target:
                    pair = (from_distance + to_distance, source, target)
                    if best is None or pair < best:
                        best = pair
                    break
        if best is None:
            raise RouteUnavailable("No passable route connects these points")
        return best[1], best[2]

    def path(self, origin: int, destination: int, alpha: float,
             risks: dict[int, float | None] | None = None) -> list[Edge]:
        def risk(edge: Edge) -> float | None:
            return risks[edge.id] if risks is not None else edge.risk

        def edge_cost(edge: Edge) -> float:
            value = risk(edge)
            return edge.travel * (1 + alpha * (value if value is not None else UNKNOWN_PENALTY) ** 2)

        def cheapest(parallel: dict[int, dict[str, Edge]]) -> Edge:
            return min((data["edge"] for data in parallel.values()),
                       key=lambda edge: (edge_cost(edge), edge.id))

        def weight(_u: int, _v: int, parallel: dict[int, dict[str, Edge]]) -> float:
            return edge_cost(cheapest(parallel))

        def heuristic(node: int, target: int) -> float:
            return GEOD.inv(*self.positions[node], *self.positions[target])[2] / MAX_SPEED_MPS

        try:
            path = nx.astar_path(self.graph, origin, destination, heuristic=heuristic, weight=weight)
        except (nx.NetworkXNoPath, nx.NodeNotFound) as exc:
            raise RouteUnavailable("No passable route connects these points") from exc
        return [cheapest(self.graph[u][v]) for u, v in zip(path, path[1:])]

def score_edges(model: dict, edges: Sequence[Edge], rain: float) -> dict[int, float | None]:
    soil = np.asarray([edge.saturation for edge in edges], dtype=float)
    estimated = score(model, soil, np.full(len(edges), rain))
    return {edge.id: float(value) if edge.risk is not None and np.isfinite(value) else None
            for edge, value in zip(edges, estimated, strict=True)}


# Snapshot identity, including its effective evaluation time, prevents a
# time-only expiry at a reused database revision from reusing an older result.
@dataclass(slots=True)
class ScenarioCache:
    snapshot: Snapshot = field(repr=False)
    lock: Lock = field(default_factory=Lock)
    values: OrderedDict[tuple[int, str, float], dict[int, float | None]] = field(default_factory=OrderedDict)

    def evaluate(self, snapshot_revision: int, model_sha256: str, rain: float,
                 model: dict) -> dict[int, float | None]:
        if snapshot_revision != self.snapshot.revision:
            raise ValueError("Scenario snapshot revision mismatch")
        key = (snapshot_revision, model_sha256, rain)
        with self.lock:
            if key not in self.values:
                self.values[key] = score_edges(model, list(self.snapshot.edges.values()), rain)
                if len(self.values) > 8:
                    self.values.popitem(last=False)
            self.values.move_to_end(key)
            return self.values[key]



def district_connectivity(snapshot: Snapshot) -> list[DistrictScore]:
    membership = snapshot.components
    hubs = set()
    for point in HUBS.values():
        try:
            hubs.add(membership[snapshot.snap(point)])
        except RouteUnavailable:
            continue
    grouped: dict[tuple[str, str], list[float]] = defaultdict(lambda: [0.0, 0.0])
    # Count each physical roadway once, while allowing either open directed edge.
    roads: dict[str, tuple[Edge, bool]] = {}
    for edge in snapshot.edges.values():
        reaches_hub = not edge.blocked and membership[edge.u] in hubs and membership[edge.u] == membership[edge.v]
        previous = roads.get(edge.physical_key)
        if previous is None or reaches_hub:
            roads[edge.physical_key] = (edge, reaches_hub)
    for edge, reachable in roads.values():
        if edge.district_id and edge.district:
            totals = grouped[edge.district_id, edge.district]
            totals[0] += edge.length
            totals[1] += edge.length if reachable else 0
    return sorted((DistrictScore(district_id=district_id, district=name, percent=round(100 * connected / length, 1),
                                 mapped_km=round(length / 1000, 1))
                   for (district_id, name), (length, connected) in grouped.items()),
                  key=lambda value: (value.percent, value.district, value.district_id))


class SnapshotRow(TypedDict):
    id: int
    source: int
    target: int
    length_m: float
    base_speed_kmh: float
    slope_deg: float | None
    soil_saturation_index: float | None
    risk_score: float | None
    blocked: bool
    single_lane: bool
    physical_key: str
    district: str | None
    district_id: str | None
    name: str | None
    highway_ref: str | None
    weather_at: datetime | None
    hazard_model_sha256: str | None
    geom_wkb: bytes


def build_snapshot(rows: Sequence[SnapshotRow], revision: int, as_of: datetime,
                   incident_expiry: datetime | None = None) -> Snapshot:
    if not rows:
        raise RouteUnavailable("The road network has not been imported")
    graph = nx.MultiDiGraph()
    positions: dict[int, Point] = {}
    edges: dict[int, Edge] = {}
    valid_until = min(as_of + SNAPSHOT_TTL, incident_expiry) if incident_expiry else as_of + SNAPSHOT_TTL
    model_digests: set[str] = set()
    for row in rows:
        try:
            shape = from_wkb(row["geom_wkb"])
        except (GEOSException, TypeError, ValueError) as exc:
            raise RouteUnavailable(f"Invalid WKB for road edge {row['id']}") from exc
        if not isinstance(shape, LineString) or shape.is_empty or shape.has_z:
            raise RouteUnavailable(f"Invalid 2D road geometry for edge {row['id']}")
        coords = [(float(x), float(y)) for x, y in shape.coords]
        if any(not (-180 <= x <= 180 and -90 <= y <= 90) for x, y in coords):
            raise RouteUnavailable(f"Invalid WGS84 coordinates for edge {row['id']}")
        endpoints = ((row["source"], coords[0]), (row["target"], coords[-1]))
        for node, point in endpoints:
            if positions.setdefault(node, point) != point:
                raise RouteUnavailable(f"Inconsistent coordinates for graph node {node}")
        endpoint_distance = GEOD.inv(*coords[0], *coords[-1])[2]
        length = row["length_m"]
        if not isfinite(length) or length <= 0 or length < endpoint_distance:
            raise RouteUnavailable(f"Geodesic length bound failed for graph edge {row['id']}")
        if not 0 < row["base_speed_kmh"] <= MAX_SPEED_MPS * 3.6:
            raise RouteUnavailable(f"Speed bound failed for graph edge {row['id']}")
        weather_at = row["weather_at"]
        expiry = weather_at + WEATHER_TTL if weather_at is not None else None
        fresh = expiry is not None and as_of < expiry
        if expiry is not None and fresh:
            valid_until = min(valid_until, expiry)
            digest = row["hazard_model_sha256"]
            if row["risk_score"] is not None and digest:
                model_digests.add(digest)
        edge = Edge(row["id"], row["source"], row["target"], coords, length,
                    row["base_speed_kmh"] / (2 if row["single_lane"] else 1), row["slope_deg"],
                    row["soil_saturation_index"] if fresh else None, row["risk_score"] if fresh else None,
                    row["blocked"], row["district"], row["district_id"], row["physical_key"],
                    row["name"], row["highway_ref"])
        graph.add_nodes_from((edge.u, edge.v))
        if not edge.blocked:
            graph.add_edge(edge.u, edge.v, key=edge.id, edge=edge)
        edges[edge.id] = edge
    nodes = list(positions)
    lon, lat = zip(*positions.values())
    index = cKDTree(np.column_stack(METRIC.transform(lon, lat)))
    condensation = nx.condensation(graph)
    snapshot = Snapshot(revision, graph, positions, edges, nodes, index, [], as_of, valid_until,
                        condensation.graph["mapping"], condensation, frozenset(model_digests))
    snapshot.districts = district_connectivity(snapshot)
    return snapshot


class GraphStore:
    def __init__(self, pool: asyncpg.Pool, model_digest: str | None = None) -> None:
        self.pool = pool
        self.model_digest = model_digest
        self.lock = asyncio.Lock()
        self.snapshot: Snapshot | None = None

    def reusable(self, revision: int, now: datetime) -> bool:
        return self.snapshot is not None and self.snapshot.revision == revision and now < self.snapshot.valid_until

    async def get(self) -> Snapshot:
        revision = await self.pool.fetchval("SELECT revision FROM graph_revision")
        if self.reusable(revision, datetime.now(UTC)):
            assert self.snapshot is not None
            return self.snapshot
        async with self.lock:
            for _ in range(3):
                async with self.pool.acquire() as conn:
                    async with conn.transaction(isolation="repeatable_read", readonly=True):
                        state = await conn.fetchrow("SELECT revision, transaction_timestamp() AS now FROM graph_revision")
                        revision, as_of = state["revision"], state["now"]
                        if self.reusable(revision, as_of):
                            assert self.snapshot is not None
                            return self.snapshot
                        incident_expiry = await conn.fetchval("""SELECT min(routing_valid_until) FROM incidents
                            WHERE NOT resolved AND verified AND NOT needs_road_review AND physical_key IS NOT NULL
                              AND routing_valid_until > transaction_timestamp()""")
                        rows = await conn.fetch("""SELECT id,source,target,length_m,base_speed_kmh,slope_deg,
                            CASE WHEN hazard_model_sha256=$1 THEN soil_saturation_index END AS soil_saturation_index,
                            CASE WHEN hazard_model_sha256=$1 THEN risk_score END AS risk_score,
                            blocked,single_lane,physical_key,district,district_id,
                            name,highway_ref,weather_at,hazard_model_sha256,ST_AsBinary(geom) AS geom_wkb
                            FROM effective_road_segments ORDER BY id""",self.model_digest)
                candidate = await asyncio.to_thread(build_snapshot, [cast(SnapshotRow, dict(row)) for row in rows], revision, as_of, incident_expiry)
                if datetime.now(UTC) < candidate.valid_until:
                    self.snapshot = candidate
                    return candidate
        raise SnapshotUpdating("Road graph changed or expired while it was being loaded")


class SnapshotUpdating(RuntimeError):
    pass



def compare(snapshot: Snapshot, request: RouteRequest,
            risks: dict[int, float | None] | None = None) -> RouteResponse:
    started = perf_counter()
    source, target = snapshot.connected_pair(snapshot.endpoint(request.origin), snapshot.endpoint(request.destination))
    scenario = request.simulation_rain_mm
    alpha = ALPHA[request.risk_aversion]
    fastest = snapshot.path(source, target, 0)
    detour = snapshot.path(source, target, alpha, risks)

    def risk(edge: Edge) -> float | None:
        return risks[edge.id] if risks is not None else edge.risk

    def summarize(edges: list[Edge], factor: float) -> RouteLine:
        known = [value for edge in edges if (value := risk(edge)) is not None]
        effective_risks = [value if (value := risk(edge)) is not None else UNKNOWN_PENALTY for edge in edges]
        weighted = sum(edge.travel * (1 + factor * value ** 2)
                       for edge, value in zip(edges, effective_risks, strict=True))
        return RouteLine(geojson=FeatureCollection(features=[edge.feature(risk(edge)) for edge in edges]),
                         distance_m=sum(edge.length for edge in edges), eta_sec=sum(edge.travel for edge in edges),
                         weighted_cost=weighted, unknown_risk_edges=len(edges) - len(known),
                         max_known_risk=max(known, default=None))

    detour_physical = {edge.physical_key for edge in detour}
    avoided = [edge.feature(value) for edge in fastest if edge.physical_key not in detour_physical
               and (value := risk(edge)) is not None and value >= RISK_ALERT]
    return RouteResponse(revision=snapshot.revision, fastest=summarize(fastest, 0),
                         detour=summarize(detour, alpha), avoided=FeatureCollection(features=avoided),
                         identical=[edge.id for edge in fastest] == [edge.id for edge in detour],
                         scenario_rain_mm=scenario, latency_ms=round((perf_counter() - started) * 1000, 2),
                         valid_until=snapshot.valid_until,
                         snapped_origin=Position(lon=snapshot.positions[source][0], lat=snapshot.positions[source][1]),
                         snapped_destination=Position(lon=snapshot.positions[target][0], lat=snapshot.positions[target][1]),
                         district_connectivity=snapshot.districts)
