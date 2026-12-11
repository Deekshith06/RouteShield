import asyncio
import logging
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime
from time import monotonic
from itertools import combinations
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid5

import asyncpg
from shapely.geometry import LineString, Point
from shapely.strtree import STRtree

from .config import HUBS, RISK_ALERT
from .contracts import Alert, FleetFrame, Position, VehicleState
from .routing_engine import ALPHA, METRIC, Aversion, Edge, GraphStore, RouteUnavailable, Snapshot

LOG = logging.getLogger(__name__)
CARGOS: tuple[Literal["Medical", "Fuel", "Food Grains"], ...] = ("Medical", "Fuel", "Food Grains")
DEPOTS = ("Guwahati", "Shillong", "Dimapur", "Imphal", "Silchar", "Kohima", "Aizawl")


@dataclass(slots=True)
class Truck:
    id: UUID
    code: str
    cargo: Literal["Medical", "Fuel", "Food Grains"]
    node: int
    target: int
    home: int
    away: int
    route: deque[int] = field(default_factory=deque)
    current: Edge | None = None
    progress: float = 0.0
    plan_generation: tuple[int, datetime] | None = None
    last_state: VehicleState | None = None
    refresh_plan: bool = False
    nearby: dict[str, bool] = field(default_factory=dict)
    retry_at: float = 0.0


class Simulator:
    def __init__(self, store: GraphStore, pool: asyncpg.Pool) -> None:
        self.store = store
        self.pool = pool
        self.frame: FleetFrame | None = None
        self.subscribers: set[asyncio.Queue[FleetFrame]] = set()
        self.trucks: list[Truck] = []
        self.snapshot: Snapshot | None = None
        self.hazards: list[Edge] = []
        self.index = STRtree([])
        self.alerts: deque[Alert] = deque(maxlen=60)
        self.hub_pairs: list[tuple[int, int]] = []

    @staticmethod
    def pairs(snapshot: Snapshot) -> list[tuple[int, int]]:
        nearby = [{snapshot.components[node]: (distance, node)
                   for distance, node in reversed(snapshot.candidates(HUBS[name], origin=True))}
                  for name in DEPOTS]
        pairs: list[tuple[int, int]] = []
        for start, finish in combinations(nearby, 2):
            matches = [(start[key][0] + finish[key][0], start[key][1], finish[key][1])
                       for key in start.keys() & finish.keys() if start[key][1] != finish[key][1]]
            if matches:
                _, a, b = min(matches)
                pairs.append((a, b))
        return pairs

    def update(self, snapshot: Snapshot, elapsed: float) -> FleetFrame:
        if self.snapshot is not snapshot:
            self.snapshot = snapshot
            self.hub_pairs = self.pairs(snapshot)
            distinct: dict[str, Edge] = {}
            for edge in snapshot.edges.values():
                if edge.blocked or edge.risk is not None and edge.risk >= RISK_ALERT:
                    previous = distinct.get(edge.physical_key)

                    def priority(value: Edge) -> tuple[bool, float, int]:
                        return value.blocked, value.risk if value.risk is not None else -1.0, -value.id

                    if previous is None or priority(edge) > priority(previous):
                        distinct[edge.physical_key] = edge
            self.hazards = list(distinct.values())
            self.index = STRtree([LineString([METRIC.transform(*p) for p in edge.coords])
                                  for edge in self.hazards])
            for truck in self.trucks:
                truck.refresh_plan = True
                truck.route.clear()
                truck.retry_at = 0
        new_fleet = not self.trucks
        if new_fleet:
            if not self.hub_pairs:
                raise RouteUnavailable("The simulator requires a bidirectionally connected pair of hubs")
            for i in range(25):
                a, b = self.hub_pairs[i % len(self.hub_pairs)]
                code = f"NER-{i + 1:02}"
                truck = Truck(uuid5(NAMESPACE_URL, f"ner-logistics/simulated/{code}"),
                              code, CARGOS[i % len(CARGOS)], a, b, a, b)
                lon, lat = snapshot.positions[a]
                truck.last_state = VehicleState(id=truck.id, code=code, cargo=truck.cargo,
                    status="waiting", position=Position(lon=lon, lat=lat))
                self.trucks.append(truck)

        states = []
        for i, truck in enumerate(self.trucks):
            try:
                state = self.advance(snapshot, truck, elapsed + (i * 28.0 if new_fleet else 0))
            except Exception:
                LOG.exception("Fleet recovery paused for %s", truck.code)
                state = truck.last_state
                if state is None:
                    lon, lat = HUBS[DEPOTS[i % len(DEPOTS)]]
                    state = VehicleState(id=truck.id, code=truck.code, cargo=truck.cargo,
                        status="waiting", position=Position(lon=lon, lat=lat))
                state = state.model_copy(update={"status": "waiting"})
            truck.last_state = state
            states.append(state)
        return FleetFrame(revision=snapshot.revision, vehicles=states, alerts=list(self.alerts))

    def advance(self, snapshot: Snapshot, truck: Truck, elapsed: float) -> VehicleState:
        now = monotonic()
        rerouting = truck.refresh_plan
        if any(node not in snapshot.positions for node in (truck.node, truck.home, truck.away, truck.target)):
            if truck.last_state is None or not self.hub_pairs:
                raise RouteUnavailable("No replacement depot available")
            last = truck.last_state.position
            candidates = snapshot.candidates((last.lon, last.lat), origin=True)
            for _, node in candidates:
                destinations = [end for start, end in self.hub_pairs
                                if snapshot.components[start] == snapshot.components[node] and end != node]
                if destinations:
                    truck.node = truck.home = node
                    truck.away = truck.target = destinations[0]
                    truck.current = None
                    truck.progress = 0
                    truck.route.clear()
                    break
            else:
                raise RouteUnavailable("Vehicle cannot be relinked to a live depot")
        while elapsed > 0:
            if truck.current:
                edge = snapshot.edges.get(truck.current.id)
                if edge is None or edge.physical_key != truck.current.physical_key:
                    old_position = self.position(snapshot, truck)
                    truck.node = snapshot.snap((old_position.x, old_position.y))
                    truck.current = None
                    truck.progress = 0
                    truck.route.clear()
                    continue
                if edge.blocked:
                    break
                remaining = (1 - truck.progress) * edge.travel
                if elapsed < remaining:
                    truck.progress += elapsed / edge.travel
                    break
                elapsed -= remaining
                truck.node = edge.v
                truck.current = None
                truck.progress = 0
            if truck.node == truck.target:
                truck.target = truck.away if truck.target == truck.home else truck.home
                truck.route.clear()
                if truck.target == truck.node:
                    break
            if truck.plan_generation != snapshot.generation or not truck.route:
                if truck.plan_generation == snapshot.generation and truck.retry_at > now:
                    break
                truck.plan_generation = snapshot.generation
                truck.refresh_plan = False
                try:
                    truck.route = deque(edge.id for edge in snapshot.path(truck.node, truck.target,
                                                                        ALPHA[Aversion.BALANCED]))
                    truck.retry_at = 0
                except RouteUnavailable:
                    truck.retry_at = now + 30
                    truck.route.clear()
                    break
            if truck.route:
                truck.current = snapshot.edges[truck.route.popleft()]

        position = self.position(snapshot, truck)
        point = Point(METRIC.transform(position.x, position.y))
        hits = self.index.query(point, predicate="dwithin", distance=5000)
        active: dict[str, bool] = {}
        for index in hits:
            edge = self.hazards[int(index)]
            active[edge.physical_key] = edge.blocked
            previous = truck.nearby.get(edge.physical_key)
            if previous is None or (not previous and edge.blocked):
                distance = self.index.geometries[int(index)].distance(point)
                timestamp = datetime.now(UTC)
                self.alerts.appendleft(Alert(id=f"{truck.code}/{edge.id}/{timestamp.isoformat()}",
                    code=truck.code, edge_id=edge.id, distance_m=round(distance), blocked=edge.blocked, time=timestamp))
        truck.nearby = active
        current = snapshot.edges.get(truck.current.id) if truck.current else None
        status = "waiting" if current is None or current.blocked else "rerouting" if rerouting else "moving"
        return VehicleState(id=truck.id, code=truck.code, cargo=truck.cargo, status=status,
                            position=Position(lon=position.x, lat=position.y))

    @staticmethod
    def position(snapshot: Snapshot, truck: Truck) -> Point:
        if truck.current is not None:
            return LineString(truck.current.coords).interpolate(truck.progress, normalized=True)
        return Point(snapshot.positions[truck.node])

    async def run(self) -> None:
        previous = monotonic()
        while True:
            try:
                snapshot = await self.store.get()
                tick = monotonic()
                frame = await asyncio.to_thread(self.update, snapshot, min(tick - previous, 10))
                previous = tick
                records = [(vehicle.id, vehicle.code, vehicle.cargo, vehicle.position.lon, vehicle.position.lat,
                            vehicle.status, {"target": truck.target, "remaining_edge_ids": list(truck.route),
                            "current_edge": truck.current.id if truck.current else None, "simulated": True})
                           for vehicle, truck in zip(frame.vehicles, self.trucks, strict=True)]
                async with self.pool.acquire() as conn:
                    await conn.executemany("""
                        INSERT INTO fleet_vehicles(id,vehicle_code,cargo_type,current_geom,status,assigned_route)
                        VALUES($1,$2,$3,ST_SetSRID(ST_MakePoint($4,$5),4326),$6,$7)
                        ON CONFLICT(id) DO UPDATE SET current_geom=excluded.current_geom,
                            status=excluded.status,assigned_route=excluded.assigned_route,updated_at=now()
                    """, records)
                self.frame = frame
                for queue in self.subscribers:
                    if queue.full():
                        queue.get_nowait()
                    queue.put_nowait(frame)
            except RouteUnavailable as exc:
                self.frame = None
                LOG.warning("Fleet is waiting for a routing graph: %s", exc)
            except Exception:
                self.frame = None
                LOG.exception("Fleet tick failed")
            await asyncio.sleep(2)
