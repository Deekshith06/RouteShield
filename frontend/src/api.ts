import type { FeatureCollection, LineString, Point } from 'geojson'

export const hubs = {
  Guwahati: [91.7458, 26.1445], Shillong: [91.8933, 25.5788], Silchar: [92.7789, 24.8333],
  Dimapur: [93.7266, 25.9091], Kohima: [94.1086, 25.6751], Imphal: [93.9368, 24.8170],
  Aizawl: [92.7176, 23.7271],
} as const
export type Hub = keyof typeof hubs
export const hubNames = Object.keys(hubs) as Hub[]
export const bounds: [number, number, number, number] = [90.9, 23.2, 94.65, 26.65]
export type Position = { lon: number; lat: number }
export type Aversion = 'low' | 'balanced' | 'maximum_safety'
export type Hazard = 'landslide' | 'road_washout' | 'flash_flood' | 'road_subsidence'
export type Passability = 'blocked' | 'single_lane'
export type Properties = Record<string, string | number | boolean | null>
export type Features = FeatureCollection<LineString | Point, Properties>

export interface RouteLine {
  geojson: Features; distance_m: number; eta_sec: number
  weighted_cost: number; unknown_risk_edges: number; max_known_risk: number | null
}

export interface DistrictScore { district_id: string; district: string; percent: number; mapped_km: number }
export interface RouteResponse {
  revision: number; fastest: RouteLine; detour: RouteLine; avoided: Features
  identical: boolean; scenario_rain_mm: number | null; latency_ms: number
  valid_until: string; snapped_origin: Position; snapped_destination: Position
  district_connectivity: DistrictScore[]
}
export interface IncidentInput {
  id: string; position: Position; incident_type: Hazard; severity: number
  passability: Passability; reported_at: string
}
export interface Receipt { id: string; matched: boolean; verified: boolean; revision: number }
export interface Status {
  revision: number; geography_generation: number; edges: number; closed_edges: number
  elevated_edges: number; scored_edges: number; risk_alert: number; weather_at: string | null
  model_loaded: boolean; weather_fresh: boolean; scenario_available: boolean
  hubs: Record<string, [number, number]>
}
export interface Vehicle {
  id: string; code: string; position: Position
  cargo: 'Medical' | 'Fuel' | 'Food Grains'; status: 'moving' | 'waiting' | 'rerouting'
}
export interface Alert {
  id: string; code: string; edge_id: number; distance_m: number; blocked: boolean; time: string
}
export interface FleetFrame { simulated: true; revision: number; vehicles: Vehicle[]; alerts: Alert[] }

export interface RoadsResponse { truncated: boolean; revision: number; roads: Features }
export interface TileManifest { generation: number; bounds: [number, number, number, number]; urls: string[] }

type Validator<T> = (value: unknown) => value is T
const object = (value: unknown): value is Record<string, unknown> =>
  typeof value === 'object' && value !== null && !Array.isArray(value)
const text = (value: unknown): value is string => typeof value === 'string'
const number = (value: unknown): value is number => typeof value === 'number' && Number.isFinite(value)
const nonnegative = (value: unknown): value is number => number(value) && value >= 0
const integer = (value: unknown): value is number => nonnegative(value) && Number.isSafeInteger(value)
const boolean = (value: unknown): value is boolean => typeof value === 'boolean'
const stamp = (value: unknown): value is string => text(value) && Number.isFinite(Date.parse(value))
const nullable = <T>(value: unknown, validator: Validator<T>): value is T | null => value === null || validator(value)
const array = <T>(value: unknown, validator: Validator<T>): value is T[] =>
  Array.isArray(value) && value.every(validator)
const range = (value: unknown, min: number, max: number): value is number =>
  number(value) && value >= min && value <= max
const coordinates = (value: unknown): value is [number, number] =>
  Array.isArray(value) && value.length === 2 && range(value[0], -180, 180) && range(value[1], -90, 90)
const position = (value: unknown): value is Position =>
  object(value) && range(value.lon, -180, 180) && range(value.lat, -90, 90)
const uuid = (value: unknown): value is string =>
  text(value) && /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i.test(value)
const district = (value: unknown): value is DistrictScore => object(value) && text(value.district_id)
  && text(value.district) && range(value.percent, 0, 100) && nonnegative(value.mapped_km)
export const isDistricts = (value: unknown): value is DistrictScore[] => array(value, district)

export const isFeatures = (value: unknown): value is Features => object(value)
  && value.type === 'FeatureCollection' && Array.isArray(value.features) && value.features.every(
    (feature: unknown) => object(feature) && feature.type === 'Feature' && object(feature.geometry)
      && (feature.geometry.type === 'Point' ? coordinates(feature.geometry.coordinates)
        : feature.geometry.type === 'LineString' && array(feature.geometry.coordinates, coordinates)
          && feature.geometry.coordinates.length >= 2)
      && object(feature.properties)
      && Object.values(feature.properties).every(item => item === null || text(item) || boolean(item) || number(item)),
  )

const routeLine = (value: unknown): value is RouteLine => object(value) && isFeatures(value.geojson)
  && nonnegative(value.distance_m) && nonnegative(value.eta_sec) && nonnegative(value.weighted_cost)
  && integer(value.unknown_risk_edges) && nullable(value.max_known_risk, (risk): risk is number => range(risk, 0, 1))
export const isRoute = (value: unknown): value is RouteResponse => object(value) && integer(value.revision)
  && routeLine(value.fastest) && routeLine(value.detour) && isFeatures(value.avoided) && boolean(value.identical)
  && nullable(value.scenario_rain_mm, (rain): rain is number => range(rain, 0, 250)) && nonnegative(value.latency_ms)
  && stamp(value.valid_until) && position(value.snapped_origin) && position(value.snapped_destination)
  && isDistricts(value.district_connectivity)
export const isRoads = (value: unknown): value is RoadsResponse => object(value) && boolean(value.truncated)
  && integer(value.revision) && isFeatures(value.roads)
export const isStatus = (value: unknown): value is Status => object(value) && integer(value.revision)
  && integer(value.geography_generation) && integer(value.edges) && integer(value.closed_edges)
  && integer(value.elevated_edges) && integer(value.scored_edges) && range(value.risk_alert, 0, 1)
  && nullable(value.weather_at, stamp) && boolean(value.model_loaded) && boolean(value.weather_fresh)
  && boolean(value.scenario_available) && object(value.hubs) && Object.values(value.hubs).every(coordinates)
export const isReceipt = (value: unknown): value is Receipt => object(value) && uuid(value.id)
  && boolean(value.matched) && boolean(value.verified) && integer(value.revision)

const vehicle = (value: unknown): value is Vehicle => object(value) && uuid(value.id) && text(value.code)
  && (value.cargo === 'Medical' || value.cargo === 'Fuel' || value.cargo === 'Food Grains')
  && position(value.position) && (value.status === 'moving' || value.status === 'waiting' || value.status === 'rerouting')
const alert = (value: unknown): value is Alert => object(value) && text(value.id) && text(value.code)
  && integer(value.edge_id) && nonnegative(value.distance_m) && boolean(value.blocked) && stamp(value.time)
export const isFleetFrame = (value: unknown): value is FleetFrame => object(value) && value.simulated === true
  && integer(value.revision) && array(value.vehicles, vehicle) && array(value.alerts, alert)
export const isHeartbeat = (value: unknown): boolean => object(value) && value.type === 'heartbeat'
export const isTileManifest = (value: unknown): value is TileManifest => object(value)
  && integer(value.generation) && Array.isArray(value.bounds) && value.bounds.length === 4
  && coordinates(value.bounds.slice(0, 2)) && coordinates(value.bounds.slice(2))
  && value.bounds[0] < value.bounds[2] && value.bounds[1] < value.bounds[3]
  && array(value.urls, text) && value.urls.length > 0 && value.urls.length <= 10_000
  && new Set(value.urls).size === value.urls.length
  && value.urls.every(url => /^\/api\/v1\/tiles\/\d+\/\d+\/\d+\.pbf$/.test(url))

export async function readJson<T>(response: Response, validate: Validator<T>): Promise<T> {
  const value: unknown = await response.json()
  if (!validate(value)) throw new Error('The server returned an unexpected response.')
  return value
}

export async function api<T>(path: string, validate: Validator<T>, options?: RequestInit): Promise<T> {
  const response = await fetch(path, { credentials: 'same-origin', cache: 'no-store', ...options })
  if (!response.ok) {
    const body: unknown = await response.json().catch(() => null)
    const detail = object(body) && text(body.detail) ? body.detail : null
    throw new Error(detail ?? `Request failed (HTTP ${response.status}).`)
  }
  return readJson(response, validate)
}

export function requestRoute(origin: Hub, destination: Hub, risk_aversion: Aversion,
                             simulation_rain_mm: number | null, signal: AbortSignal) {
  return api('/api/v1/route', isRoute, {
    signal, method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ origin, destination, risk_aversion, simulation_rain_mm }),
  })
}
export const empty: Features = { type: 'FeatureCollection', features: [] }
