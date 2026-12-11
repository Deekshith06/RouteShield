import { useEffect, useState, type ReactNode } from 'react'
import Map, { Layer, MapProvider, NavigationControl, Source, useMap } from 'react-map-gl/maplibre'
import type { ExpressionSpecification, StyleSpecification } from 'maplibre-gl'
import { bounds, type Features, type TileManifest } from './api'

export function corridorStyle(extent: TileManifest["bounds"]): StyleSpecification {
  return {
  version: 8,
  sources: {
    corridors: { type: 'vector', tiles: [`${location.origin}/api/v1/tiles/{z}/{x}/{y}.pbf`],
      minzoom: 6, maxzoom: 10, bounds: extent, attribution: '© OpenStreetMap contributors' },
  },
  layers: [
    { id: 'background', type: 'background', paint: { 'background-color': '#0c1522' } },
    { id: 'corridors', type: 'line', source: 'corridors', 'source-layer': 'roads',
      paint: { 'line-color': '#68819a', 'line-opacity': 0.65, 'line-width': [
        'interpolate', ['linear'], ['zoom'], 6, 0.6, 10, 1.6, 14, 2.7,
      ] } },
  ],
}
}
const localStyle = corridorStyle(bounds)
const carto = 'https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json'
const riskColor = (threshold: number): ExpressionSpecification => ['case',
  ['==', ['get', 'blocked'], true], '#ef4444', ['==', ['get', 'risk'], null], '#64748b',
  ['>=', ['coalesce', ['get', 'risk'], 0], threshold], '#f59e0b', '#10b981']

function FitRoute({ fastest, detour }: { fastest: Features; detour: Features }) {
  const { operations } = useMap()
  useEffect(() => {
    let west = Infinity, south = Infinity, east = -Infinity, north = -Infinity
    for (const collection of [fastest, detour]) {
      for (const feature of collection.features) {
        if (feature.geometry.type !== 'LineString') continue
        for (const [lon, lat] of feature.geometry.coordinates) {
          west = Math.min(west, lon); east = Math.max(east, lon)
          south = Math.min(south, lat); north = Math.max(north, lat)
        }
      }
    }
    if (operations && Number.isFinite(west)) operations.fitBounds([[west, south], [east, north]],
      { padding: 52, maxZoom: 11, duration: 650 })
  }, [operations, fastest, detour])
  return null
}

function isMapStyle(value: unknown): value is StyleSpecification {
  return typeof value === 'object' && value !== null && 'version' in value && value.version === 8
    && 'sources' in value && typeof value.sources === 'object' && value.sources !== null
    && 'layers' in value && Array.isArray(value.layers)
}

export function OperationsMap({ roads, fastest, detour, avoided, incidents, terrain, riskAlert,
    onTerrainActive, onViewport, children }:
  { roads: Features; fastest: Features; detour: Features; avoided: Features; incidents: Features
    terrain: boolean; riskAlert: number; onTerrainActive: (active: boolean) => void
    onViewport: (bounds: [number, number, number, number]) => void; children: ReactNode }) {
  const [remoteStyle, setRemoteStyle] = useState<StyleSpecification | null>(null)
  useEffect(() => {
    let current: AbortController | null = null
    const refresh = () => {
      current?.abort()
      const request = new AbortController()
      current = request
      void fetch(carto, { signal: request.signal, credentials: 'omit' }).then(async response => {
        if (!response.ok) throw new Error('Remote basemap unavailable')
        const data: unknown = await response.json()
        if (!isMapStyle(data)) throw new Error('Unexpected remote basemap style')
        if (request.signal.aborted || current !== request || !navigator.onLine) return
        setRemoteStyle({
          ...data,
          sources: { ...data.sources, 'terrain-dem': {
            type: 'raster-dem', encoding: 'terrarium', tileSize: 256, maxzoom: 13,
            tiles: ['https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{z}/{x}/{y}.png'],
            attribution: 'Terrain © Mapzen/AWS',
          } },
        })
      }).catch(() => { if (!request.signal.aborted && current === request) setRemoteStyle(null) })
    }
    const fallback = () => { current?.abort(); current = null; setRemoteStyle(null) }
    if (navigator.onLine) refresh()
    window.addEventListener('online', refresh)
    window.addEventListener('offline', fallback)
    return () => {
      current?.abort()
      window.removeEventListener('online', refresh)
      window.removeEventListener('offline', fallback)
    }
  }, [])
  const terrainActive = terrain && remoteStyle !== null
  useEffect(() => {
    onTerrainActive(terrainActive)
    return () => onTerrainActive(false)
  }, [terrainActive, onTerrainActive])
  const style = remoteStyle ?? localStyle
  const [pulse, setPulse] = useState(0)
  useEffect(() => {
    if (matchMedia('(prefers-reduced-motion: reduce)').matches) return
    const timer = setInterval(() => setPulse(current => (current + 1) % 20), 90)
    return () => clearInterval(timer)
  }, [])
  return <MapProvider>
    <Map id="operations" initialViewState={{ longitude: 92.56, latitude: 25.05, zoom: 6.55 }}
      minZoom={5} maxZoom={16} mapStyle={style} dragRotate={terrainActive} pitchWithRotate={terrainActive}
      terrain={terrainActive ? { source: 'terrain-dem', exaggeration: 1.25 } : undefined}
      onLoad={event => { const b = event.target.getBounds(); onViewport([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()]) }}
      onMoveEnd={event => { const b = event.target.getBounds(); onViewport([b.getWest(), b.getSouth(), b.getEast(), b.getNorth()]) }}>
      <NavigationControl position="bottom-left" />
      {terrain && remoteStyle !== null && <Layer id="hillshade" source="terrain-dem" type="hillshade"
        beforeId={remoteStyle.layers.find(layer => layer.type === 'line')?.id}
        paint={{ 'hillshade-exaggeration': 0.3 }}/>}
      <Source id="road-risk" type="geojson" data={roads}>
        <Layer id="road-risk-line" type="line" paint={{ 'line-color': riskColor(riskAlert),
          'line-opacity': 0.74, 'line-width': ['interpolate', ['linear'], ['zoom'], 5, 0.75, 11, 2.7] }}/>
      </Source>
      <Source id="standard-route" type="geojson" data={fastest}>
        <Layer id="standard-glow" type="line" layout={{ 'line-join': 'round' }}
          paint={{ 'line-color': '#799eff', 'line-width': 9, 'line-opacity': 0.25, 'line-blur': 3 }}/>
        <Layer id="standard-line" type="line" paint={{ 'line-color': '#8aaaff', 'line-width': 3 }}/>
      </Source>
      <Source id="detour-route" type="geojson" data={detour}>
        <Layer id="detour-glow" type="line" paint={{ 'line-color': '#26e5b3', 'line-width': 10,
          'line-opacity': 0.2 + 0.15 * Math.sin(pulse * Math.PI / 10), 'line-blur': 4 }}/>
        <Layer id="detour-line" type="line" paint={{ 'line-color': '#32e6bb', 'line-width': 3,
          'line-dasharray': [2, 1.25] }}/>
      </Source>
      <Source id="avoided" type="geojson" data={avoided}>
        <Layer id="avoided-line" type="line" paint={{ 'line-color': '#fbbf24', 'line-width': 5,
          'line-dasharray': [1, 1] }}/>
      </Source>
      <Source id="incidents" type="geojson" data={incidents}>
        <Layer id="incident-pulse" type="circle" paint={{ 'circle-color': '#ef4444',
          'circle-radius': 7 + pulse * 0.36, 'circle-opacity': 0.38 - pulse * 0.015 }}/>
        <Layer id="incident-core" type="circle" paint={{
          'circle-color': ['case', ['==', ['get', 'passability'], 'blocked'], '#ef4444', '#f59e0b'],
          'circle-radius': 4, 'circle-stroke-color': '#fee2e2', 'circle-stroke-width': 1,
        }}/>
      </Source>
      {children}
      <FitRoute fastest={fastest} detour={detour}/>
    </Map>
  </MapProvider>
}
