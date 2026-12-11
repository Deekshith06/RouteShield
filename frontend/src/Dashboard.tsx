import { useEffect, useState } from 'react'
import { Activity, ArrowDownUp, ArrowRight, CloudRain, Crosshair, Layers3, MapPin, Mountain, Radio, Shield, Truck, TriangleAlert } from 'lucide-react'
import { Marker } from 'react-map-gl/maplibre'
import { api, bounds, empty, hubNames, hubs, isDistricts, isFeatures, isRoads, isStatus, requestRoute,
  type Aversion, type DistrictScore, type Features, type Hub, type RoadsResponse, type RouteResponse, type Status } from './api'
import { OperationsMap } from './MapCanvas'
import { useTelematics } from './useTelematics'
import { Button, Card, cn, MapBoundary } from './ui'

const duration = (seconds: number) => {
  const minutes = Math.round(seconds / 60)
  return minutes >= 60 ? `${Math.floor(minutes / 60)}h ${minutes % 60}m` : `${minutes}m`
}

export default function Dashboard() {
  const [origin, setOrigin] = useState<Hub>('Guwahati')
  const [destination, setDestination] = useState<Hub>('Imphal')
  const [aversion, setAversion] = useState<Aversion>('balanced')
  const [scenario, setScenario] = useState(false)
  const [rain, setRain] = useState(110)
  const [terrain, setTerrain] = useState(false)
  const [terrainActive, setTerrainActive] = useState(false)
  const [viewport, setViewport] = useState<[number, number, number, number]>([90.9, 23.2, 94.65, 26.65])
  const [status, setStatus] = useState<Status | null>(null)
  const [routeResult, setRouteResult] = useState<{key: string; data: RouteResponse} | null>(null)
  const [roadResult, setRoadResult] = useState<{key: string; data: RoadsResponse} | null>(null)
  const [incidents, setIncidents] = useState<Features>(empty)
  const [districts, setDistricts] = useState<DistrictScore[]>([])
  const [connectionError, setConnectionError] = useState('')
  const [routeFailure, setRouteFailure] = useState<{key: string; message: string} | null>(null)
  const [roadFailure, setRoadFailure] = useState<{key: string; message: string} | null>(null)
  const [poll, setPoll] = useState(0)
  const [expiry, setExpiry] = useState(0)
  const [fleetEnabled,setFleetEnabled]=useState<boolean|null>(null)
  useEffect(()=>{
    const c=new AbortController()
    fetch('/api/v1/capabilities',{signal:c.signal,cache:'no-store'}).then(r=>{if(!r.ok)throw Error();return r.json()})
      .then(info=>{if(!c.signal.aborted)setFleetEnabled(info.fleetSimulation===true)})
      .catch(()=>{if(!c.signal.aborted)setFleetEnabled(false)})
    return()=>c.abort()
  },[])
  const fleet = useTelematics(fleetEnabled===true)
  const revision = Math.max(status?.revision ?? 0, fleet.frame?.revision ?? 0)
  const geography = status?.geography_generation ?? -1
  const scenarioAvailable = status?.scenario_available === true
  const scenarioRain = scenario && scenarioAvailable ? rain : null
  const ready = Boolean(status?.edges)

  useEffect(() => {
    const controller = new AbortController()
    let timer = 0
    const load = async () => {
      const request = new AbortController()
      const cancel = () => request.abort()
      controller.signal.addEventListener('abort', cancel, { once: true })
      const deadline = window.setTimeout(cancel, 9000)
      try {
        const state = await api('/api/v1/status', isStatus, { signal: request.signal })
        if (controller.signal.aborted || request.signal.aborted) return
        setStatus(state)
        setConnectionError('')
        setPoll(value => value + 1)
      } catch (error) {
        if (!controller.signal.aborted) {
          setConnectionError(error instanceof Error ? error.message : 'API unavailable')
          setStatus(null)
        }
      } finally {
        clearTimeout(deadline)
        controller.signal.removeEventListener('abort', cancel)
        if (!controller.signal.aborted) timer = window.setTimeout(() => void load(), 12_000)
      }
    }
    void load()
    return () => { controller.abort(); clearTimeout(timer) }
  }, [])

  const routeKey = JSON.stringify([origin, destination, aversion, scenarioRain, geography, revision, expiry])
  const route = ready && routeResult?.key === routeKey && routeResult.data.revision >= revision
    && Date.parse(routeResult.data.valid_until) > Date.now() ? routeResult.data : null
  const routeError = ready && routeFailure?.key === routeKey ? routeFailure.message : ''
  const calculating = ready && !route && !routeError

  useEffect(() => {
    if (!route) return
    const remaining = Math.max(0, Date.parse(route.valid_until) - Date.now())
    const timer = window.setTimeout(() => setExpiry(value => value + 1), remaining)
    return () => clearTimeout(timer)
  }, [route])

  useEffect(() => {
    if (!ready) return
    const controller = new AbortController()
    setRouteResult(null)
    setRouteFailure(null)
    const deadline = window.setTimeout(() => {
      setRouteFailure({ key: routeKey, message: 'Route calculation timed out.' })
      controller.abort()
    }, 60_000)
    const timer = window.setTimeout(() => {
      void requestRoute(origin, destination, aversion, scenarioRain, controller.signal)
        .then(data => {
          if (controller.signal.aborted) return
          if (data.revision < revision || Date.parse(data.valid_until) <= Date.now()) {
            setExpiry(value => value + 1)
            return
          }
          setRouteResult({ key: routeKey, data })
        })
        .catch((error: unknown) => {
          if (!controller.signal.aborted) setRouteFailure({ key: routeKey,
            message: error instanceof Error ? error.message : 'Route calculation failed' })
        })
        .finally(() => clearTimeout(deadline))
    }, scenarioRain === null ? 100 : 400)
    return () => { controller.abort(); clearTimeout(timer); clearTimeout(deadline) }
  }, [origin, destination, aversion, scenarioRain, revision, ready, routeKey])

  const roadKey = JSON.stringify([viewport, scenarioRain, geography, revision, expiry])
  const visibleRoads = ready && roadResult?.key === roadKey && roadResult.data.revision >= revision
    ? roadResult.data : null
  const roadError = ready && roadFailure?.key === roadKey ? roadFailure.message : ''
  useEffect(() => {
    if (!ready) return
    const controller = new AbortController()
    const [west, south, east, north] = viewport
    const clipped = [Math.max(west, bounds[0]), Math.max(south, bounds[1]),
      Math.min(east, bounds[2]), Math.min(north, bounds[3])]
    if (clipped[0] >= clipped[2] || clipped[1] >= clipped[3]) return
    const query = new URLSearchParams({ west: String(clipped[0]), south: String(clipped[1]),
      east: String(clipped[2]), north: String(clipped[3]) })
    if (scenarioRain !== null) query.set('rain', String(scenarioRain))
    const timer = window.setTimeout(() => {
      void api(`/api/v1/roads?${query}`, isRoads, { signal: controller.signal })
        .then(data => {
          if (controller.signal.aborted || data.revision < revision) return
          setRoadResult({ key: roadKey, data })
          setRoadFailure(null)
        })
        .catch((error: unknown) => {
          if (controller.signal.aborted) return
          setRoadResult(null)
          setRoadFailure({key: roadKey, message: error instanceof Error ? error.message : 'Road risk unavailable.'})
        })
    }, 350)
    return () => { controller.abort(); clearTimeout(timer) }
  }, [viewport, revision, ready, poll, scenarioRain, roadKey])

  useEffect(() => {
    if (!ready) { setIncidents(empty); setDistricts([]); return }
    const controller = new AbortController()
    void api('/api/v1/incidents', isFeatures, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setIncidents(data) })
      .catch(() => { if (!controller.signal.aborted) setIncidents(empty) })
    void api('/api/v1/district-connectivity', isDistricts, { signal: controller.signal })
      .then(data => { if (!controller.signal.aborted) setDistricts(data) })
      .catch(() => { if (!controller.signal.aborted) setDistricts([]) })
    return () => controller.abort()
  }, [ready, revision, geography, expiry, poll])

  const delay = route ? route.detour.eta_sec - route.fastest.eta_sec : null
  const plannerQuery = new URLSearchParams({from: 'map'})
  if (route && route.fastest.eta_sec > 0) {
    plannerQuery.set('corridor', origin + ' → ' + destination + ' · revision ' + route.revision)
    for (const key of ['fastest', 'detour'] as const) {
      if (key === 'detour' && route.identical) continue
      const line = route[key]
      plannerQuery.set(key, String(Math.max(1, Math.round(line.eta_sec / 60))))
      plannerQuery.set(key + '_km', (line.distance_m / 1000).toFixed(1))
      if (line.max_known_risk !== null) plannerQuery.set(key + '_risk', line.max_known_risk.toFixed(3))
      plannerQuery.set(key + '_unscored', String(line.unknown_risk_edges))
    }
  }

  return <div className="ops">
    <header className="masthead">
      <a className="brand" href="/"><span className="brand-icon"><Mountain size={24}/></span><span>
        <strong>RouteShield NER</strong><small>NETWORK OPERATIONS</small></span></a>
      <div className="header-status">
        <span className={cn('status-dot', fleet.status === 'live' && 'bg-safe')}/>
        <span>{fleet.status === 'live' ? 'Simulator connected' : fleetEnabled===false ? 'Simulation off' : fleetEnabled ? 'Awaiting simulator' : 'Checking simulator'}</span>
        <span className="header-divider"/>
        <span className="hidden md:inline">{status?.weather_fresh ? 'Weather current' : 'Weather unavailable or stale'}</span>
      </div>
      <Button asChild className="field-link"><a href="/field-report"><MapPin size={16}/> Field reporting <ArrowRight size={14}/></a></Button>
    </header>

    <main className="ops-grid">
      <aside className="left-rail">
        <Card className="module">
          <h1><Crosshair size={18}/> Mission control</h1>
          <label htmlFor="origin">Origin hub</label>
          <select id="origin" value={origin} onChange={event => setOrigin(event.target.value as Hub)}>
            {hubNames.map(name => <option key={name} disabled={name === destination}>{name}</option>)}
          </select>
          <button type="button" className="swap" aria-label="Swap origin and destination"
            onClick={() => { setDestination(origin); setOrigin(destination) }}><ArrowDownUp size={15}/></button>
          <label htmlFor="destination">Destination hub</label>
          <select id="destination" value={destination} onChange={event => setDestination(event.target.value as Hub)}>
            {hubNames.map(name => <option key={name} disabled={name === origin}>{name}</option>)}
          </select>
          <fieldset className="risk-control">
            <legend><Shield size={14}/> Risk aversion</legend>
            <div>{([{ id: 'low', title: 'Low' }, { id: 'balanced', title: 'Balanced' },
                { id: 'maximum_safety', title: 'High' }] as const).map(item =>
              <button key={item.id} className={cn(aversion === item.id && 'selected')} aria-pressed={aversion === item.id}
                onClick={() => setAversion(item.id)}>{item.title}</button>)}</div>
          </fieldset>
        </Card>

        <Card className="module">
          <h2><CloudRain size={18}/> Monsoon scenario</h2>
          <label className="checkbox-row">
            <input type="checkbox" checked={scenario && scenarioAvailable} disabled={!scenarioAvailable}
              onChange={event => setScenario(event.target.checked)}/> Simulate rainfall
          </label>
          {!scenarioAvailable&&<p className="module-caption">Needs fresh weather in the model’s coverage. Run the local weather refresh to enable it.</p>}
          <div className="range-value"><label htmlFor="rain">Rain over 24 hours</label><output htmlFor="rain">{rain} mm</output></div>
          <input id="rain" className="rain-slider" type="range" min="0" max="250" value={rain} disabled={scenarioRain === null}
            onChange={event => setRain(Number(event.target.value))}/>
          <div className="range-extents"><span>0 mm</span><span>250 mm</span></div>
        </Card>

        <Card className="module">
          <h2><Layers3 size={17}/> Route comparison</h2>
          <Button className="mb-3" asChild><a href={'/planner/?' + plannerQuery.toString()}>
            {route ? 'Plan this delivery' : 'Try the example planner'} <ArrowRight size={14}/></a></Button>
          <div aria-live="polite">
            {calculating && <p className="text-sm text-slate-400">Calculating routes…</p>}
            {routeError && <p className="text-sm text-amber-300">{routeError}</p>}
            {!ready && <p className="text-sm text-slate-400">{connectionError || 'Awaiting the real road-network import.'}</p>}
            {route && !calculating && <>
              {([{ key: 'fastest', title: 'Standard fastest', color: '#8aaaff' },
                { key: 'detour', title: 'Risk-weighted detour', color: '#32e6bb' }] as const).map(item => {
                const value = route[item.key]
                return <div key={item.key} className="route-row"><span><i style={{ background: item.color }}/>{item.title}</span>
                  <strong>{duration(value.eta_sec)}</strong><small>{(value.distance_m / 1000).toFixed(1)} km
                    {value.unknown_risk_edges > 0 && ` · ${value.unknown_risk_edges} unscored edges`}</small></div>
              })}
              <p className="route-foot">{route.identical ? 'Both calculations selected the same route.' :
                `${route.avoided.features.length} high-risk segments bypassed.`}</p>
            </>}
          </div>
        </Card>
      </aside>

      <section className="map-area" aria-label="North Eastern Region operations map">
        <MapBoundary fallback={<p className="mt-24 p-5 text-sm text-slate-300">The map could not open on this device.</p>}>
        <OperationsMap roads={visibleRoads?.roads ?? empty} fastest={route?.fastest.geojson ?? empty} detour={route?.detour.geojson ?? empty}
          avoided={route?.avoided ?? empty} incidents={incidents} terrain={terrain} riskAlert={status?.risk_alert ?? 0.70}
          onTerrainActive={setTerrainActive} onViewport={setViewport}>
          {hubNames.map(name => <Marker key={name} longitude={hubs[name][0]} latitude={hubs[name][1]} anchor="left">
            <span className={cn('hub-tag', (name === origin || name === destination) && 'hub-selected')}><i/>{name}</span>
          </Marker>)}
          {fleet.frame?.vehicles.map(vehicle => <Marker key={vehicle.id} longitude={vehicle.position.lon}
            latitude={vehicle.position.lat} style={{ zIndex: 5 }}>
            <button title={`${vehicle.code} · ${vehicle.cargo} · ${vehicle.status}`}
              aria-label={`${vehicle.code} ${vehicle.cargo} ${vehicle.status}`}
              className={cn('truck-pin', vehicle.status === 'waiting' && 'truck-waiting')}><Truck size={12}/></button>
          </Marker>)}
        </OperationsMap>
        </MapBoundary>
        <div className="map-head">
          <div className="map-title"><span>NORTH EAST INDIA</span><strong>Corridor network</strong></div>
          <Button type="button" aria-pressed={terrain} onClick={() => setTerrain(current => !current)}>
            <Mountain size={16}/> {terrainActive ? 'Terrain on' : terrain ? 'Terrain requested' : 'Terrain'}
          </Button>
        </div>
        {visibleRoads?.truncated && <p className="map-notice" role="status">Risk layer is limited to 14,000 roads. Zoom in for more detail.</p>}
        {roadError && <p className="map-notice" role="status">{roadError}</p>}
        <div className="map-legend">
          <span><i className="bg-safe"/> Lower model risk</span>
          <span><i className="bg-elevated"/> Elevated risk</span>
          <span><i className="bg-blocked"/> Closed</span>
          <span><i className="bg-slate-500"/> Unscored</span>
        </div>
      </section>

      <aside className="right-rail">
        <Card className="module">
          <h2><Activity size={18}/> Network telemetry</h2>
          <dl className="metrics">
            <div><dt>Active fleet <small>SIMULATED</small></dt><dd>{fleet.status === 'live' ? fleet.frame?.vehicles.length ?? '—' : '—'}</dd></div>
            <div><dt>Closed road edges</dt><dd>{status?.closed_edges.toLocaleString() ?? '—'}</dd></div>
            <div><dt>Elevated-risk edges</dt><dd>{status?.elevated_edges.toLocaleString() ?? '—'}</dd></div>
            <div><dt>Scored road edges</dt><dd>{status ? `${status.scored_edges.toLocaleString()} / ${status.edges.toLocaleString()}` : '—'}</dd></div>
            <div><dt>Route detour delay</dt><dd>{delay === null ? '—' : `+${duration(Math.max(0, delay))}`}</dd></div>
          </dl>
        </Card>

        <Card className="module">
          <h2><Layers3 size={17}/> District connectivity</h2>
          <p className="module-caption">Share of mapped road length with two-way hub access</p>
          <div className="district-list">
            {districts.map(district =>
              <div key={district.district_id} className="district" title={`${district.mapped_km} mapped km`}>
                <div><span>{district.district}</span><strong>{district.percent}%</strong></div>
                <meter min={0} max={100} value={district.percent} aria-label={district.district}/>
              </div>)}
            {!districts.length && <p className="quiet">District connectivity is currently unavailable.</p>}
          </div>
        </Card>
        <Card className="module alert-panel">
          <h2><Radio size={17}/> Geofence alerts</h2>
          <div className="alert-list">
            {fleet.frame?.alerts.map(alert => <div key={alert.id} className="alert-row">
              <TriangleAlert size={16} className={alert.blocked ? 'text-blocked' : 'text-elevated'}/>
              <div><strong>{alert.code}</strong><span>{alert.blocked ? 'Road closure' : 'Elevated risk'} · {(alert.distance_m / 1000).toFixed(2)} km</span>
                <time dateTime={alert.time}>{new Date(alert.time).toLocaleTimeString('en-IN', { timeZone: 'Asia/Kolkata' })} IST</time>
              </div></div>)}
            {!fleet.frame?.alerts.length && <p className="quiet">No geofence alerts received.</p>}
          </div>
        </Card>
      </aside>
    </main>
  </div>
}
