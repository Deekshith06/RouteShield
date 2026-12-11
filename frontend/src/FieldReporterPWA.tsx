import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from 'react'
import { ArrowLeft, Camera, Check, CloudUpload, Crosshair, Download, LocateFixed, MapPin, Mountain, TriangleAlert, Wifi, WifiOff } from 'lucide-react'
import { useLiveQuery } from 'dexie-react-hooks'
import Map, { Marker, NavigationControl } from 'react-map-gl/maplibre'
import { bounds, type Hazard, type Passability } from './api'
import { checkTiles, db, downloadTiles, enqueue, flushReports, type MapPack } from './db'
import { corridorStyle } from './MapCanvas'
import { Button, Card, cn, MapBoundary } from './ui'

const hazards: Record<Hazard, string> = {
  landslide: 'Landslide', road_washout: 'Road or bridge washout',
  flash_flood: 'Flash flood', road_subsidence: 'Road subsidence',
}
const passabilities: Record<Passability, string> = {
  blocked: 'Completely blocked', single_lane: 'Single lane only',
}
const formPoint = (lon: string, lat: string) => lon.trim() && lat.trim() &&
  Number.isFinite(Number(lon)) && Number.isFinite(Number(lat))
  ? { lon: Number(lon), lat: Number(lat) } : null

async function compressPhoto(file: File): Promise<Blob> {
  if (file.size > 30_000_000) throw new Error('Choose an image smaller than 30 MB.')
  const url = URL.createObjectURL(file)
  try {
    const image = new Image()
    image.src = url
    await image.decode()
    const canvas = document.createElement('canvas')
    const scale = Math.min(1, 1200 / Math.max(image.naturalWidth, image.naturalHeight))
    canvas.width = Math.max(1, Math.round(image.naturalWidth * scale))
    canvas.height = Math.max(1, Math.round(image.naturalHeight * scale))
    const context = canvas.getContext('2d')
    if (!context) throw new Error('Photo processing is unavailable on this device.')
    context.fillStyle = 'white'
    context.fillRect(0, 0, canvas.width, canvas.height)
    context.drawImage(image, 0, 0, canvas.width, canvas.height)
    for (const quality of [0.82, 0.65, 0.46]) {
      const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, 'image/jpeg', quality))
      if (blob && blob.size <= 900_000) return blob
    }
    throw new Error('The photograph could not be compressed below 900 KB.')
  } finally {
    URL.revokeObjectURL(url)
  }
}

export default function FieldReporterPWA() {
  const [online, setOnline] = useState(navigator.onLine)
  const [lon, setLon] = useState('')
  const [lat, setLat] = useState('')
  const [accuracy, setAccuracy] = useState<number | null>(null)
  const [hazard, setHazard] = useState<Hazard>('landslide')
  const [severity, setSeverity] = useState(3)
  const [passability, setPassability] = useState<Passability>('blocked')
  const [photo, setPhoto] = useState<Blob | null>(null)
  const [photoName, setPhotoName] = useState('')
  const [photoBusy, setPhotoBusy] = useState(false)
  const [saving, setSaving] = useState(false)
  const [pack, setPack] = useState<MapPack>()
  const mapReady = Boolean(pack)
  const fieldBounds = pack?.bounds ?? bounds
  const fieldStyle = useMemo(() => corridorStyle(fieldBounds), [fieldBounds])
  const fileInput = useRef<HTMLInputElement>(null)
  const locationRequest = useRef(0)
  const savingRequest = useRef(false)
  const [download, setDownload] = useState<{ done: number; total: number } | null>(null)
  const [notice, setNotice] = useState('')
  const [error, setError] = useState('')
  const [locating, setLocating] = useState(false)
  const [retrying, setRetrying] = useState(false)
  const [editId, setEditId] = useState<string | null>(null)
  const records = useLiveQuery(() => db.reports.orderBy('createdAt').reverse().toArray(), [], [])
  const pending = records.filter(report => report.state === 'pending').length
  const current = formPoint(lon, lat)

  useEffect(() => {
    const connection = () => setOnline(navigator.onLine)
    window.addEventListener('online', connection)
    window.addEventListener('offline', connection)
    let mounted = true
    void checkTiles().then(pack => { if (mounted) setPack(pack) })
      .catch(() => { if (mounted) setPack(undefined) })
    return () => {
      mounted = false
      window.removeEventListener('online', connection)
      window.removeEventListener('offline', connection)
    }
  }, [])

  const gps = useCallback(() => {
    setError('')
    if (!navigator.geolocation) { setError('GPS is unavailable. Tap a map location or enter coordinates.'); return }
    const request = ++locationRequest.current
    setLocating(true)
    navigator.geolocation.getCurrentPosition(position => {
      if (request !== locationRequest.current) return
      setLon(position.coords.longitude.toFixed(6))
      setLat(position.coords.latitude.toFixed(6))
      setAccuracy(Math.round(position.coords.accuracy))
      setLocating(false)
    }, () => {
      if (request !== locationRequest.current) return
      setError('GPS could not get a fix. Tap the map to place a pin or enter coordinates.')
      setLocating(false)
    }, { enableHighAccuracy: true, maximumAge: 15_000, timeout: 12_000 })
  }, [])

  useEffect(() => {
    const request = locationRequest.current
    let mounted = true
    void navigator.permissions?.query({ name: 'geolocation' }).then(permission => {
      if (mounted && request === locationRequest.current && permission.state === 'granted') gps()
    }).catch(() => {})
    return () => { mounted = false; ++locationRequest.current }
  }, [gps])

  const manualPoint = (nextLon: string, nextLat: string) => {
    ++locationRequest.current
    setLocating(false)
    setLon(nextLon)
    setLat(nextLat)
    setAccuracy(null)
  }

  const clearPhoto = () => {
    setPhoto(null)
    setPhotoName('')
    if (fileInput.current) fileInput.current.value = ''
  }

  async function cacheMap() {
    setError('')
    setDownload({ done: 0, total: 0 })
    try {
      setPack(await downloadTiles((done, total) => setDownload({ done, total })))
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'The offline map could not be saved.')
    } finally { setDownload(null) }
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (savingRequest.current || photoBusy) return
    setError('')
    setNotice('')
    if (!current || current.lon < fieldBounds[0] || current.lon > fieldBounds[2] ||
        current.lat < fieldBounds[1] || current.lat > fieldBounds[3]) {
      setError('Place a pin within the mapped North Eastern Region corridor area.')
      return
    }
    savingRequest.current = true
    setSaving(true)
    try {
      await enqueue({ id: crypto.randomUUID(), position: current, incident_type: hazard,
        severity, passability, reported_at: new Date().toISOString() }, photo, editId ?? undefined)
      clearPhoto()
      setEditId(null)
      setNotice('Report saved on this device. Open the outbox to check delivery.')
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : 'The device could not save this report.')
    } finally { savingRequest.current = false; setSaving(false) }
  }

  async function retry() {
    setRetrying(true)
    setError('')
    try { if (!await flushReports(true)) setError('Reports are still pending. Check your connection and server sign-in.') }
    catch { setError('The outbox is temporarily unavailable.') }
    finally { setRetrying(false) }
  }

  return <div className="field-page">
    <header className="masthead field-header">
      <a className="brand" href="/"><span className="brand-icon"><Mountain size={24}/></span><span>
        <strong>RouteShield NER</strong><small>FIELD OPERATIONS</small></span></a>
      <Button asChild><a href="/operations" aria-label="Back to operations"><ArrowLeft size={16}/><span className="hidden sm:inline">Operations</span></a></Button>
    </header>
    <main className="field-layout">
      <div className="field-title"><div><h1>Report a road incident</h1>
        <p>Record the location and the current passability.</p></div>
        <span className={cn('connectivity', online ? 'online' : 'offline')}>
          {online ? <Wifi size={16}/> : <WifiOff size={16}/>} {online ? 'Online' : 'Offline'}
        </span>
      </div>
      <div className="field-grid">
        <form onSubmit={submit} className="field-form">
          <Card className="module field-module">
            <h2><MapPin size={19}/> Incident location</h2>
            <div className="field-actions">
              <Button type="button" onClick={gps} disabled={locating}><LocateFixed size={16}/>{locating ? 'Locating…' : 'Use GPS'}</Button>
              <Button type="button" disabled={!online || download !== null} onClick={() => void cacheMap()}>
                <Download size={16}/>{download ? `${download.done}/${download.total || '…'} tiles` : mapReady ? 'Refresh offline map' : 'Download offline map'}
              </Button>
            </div>
            <div className="pin-map">
              <MapBoundary fallback={<p className="p-5 text-sm text-slate-300">The map could not open. Use GPS or enter coordinates.</p>}>
              <Map reuseMaps initialViewState={{ longitude: 92.56, latitude: 25.05, zoom: 6.2 }}
                mapStyle={fieldStyle} minZoom={6} maxZoom={15}
                onClick={event => manualPoint(event.lngLat.lng.toFixed(6), event.lngLat.lat.toFixed(6))}>
                <NavigationControl position="bottom-right" showCompass={false}/>
                {current && Math.abs(current.lon) <= 180 && Math.abs(current.lat) <= 90 &&
                  <Marker longitude={current.lon} latitude={current.lat} anchor="bottom"><MapPin size={30} className="text-elevated"/></Marker>}
              </Map>
              <span className="pin-hint"><Crosshair size={13}/> Tap the map to place a pin</span>
              </MapBoundary>
            </div>
            <p className="quiet">{mapReady ? 'Corridor tiles saved on this device.' :
              'Download corridor tiles while online to use the map in the field.'}
              {accuracy !== null ? ` GPS accuracy ±${accuracy} m.` : ''}</p>
            <div className="coordinate-row">
              <label>Latitude<input inputMode="decimal" type="number" step="any" value={lat}
                onChange={event => manualPoint(lon, event.target.value)}/></label>
              <label>Longitude<input inputMode="decimal" type="number" step="any" value={lon}
                onChange={event => manualPoint(event.target.value, lat)}/></label>
            </div>
          </Card>
          <Card className="module field-module">
            <h2><TriangleAlert size={19}/> Hazard and passability</h2>
            <label>Hazard type<select value={hazard} onChange={event => setHazard(event.target.value as Hazard)}>
              {Object.entries(hazards).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
            </select></label>
            <fieldset className="severity"><legend>Severity</legend>
              <div>{[1, 2, 3, 4, 5].map(level =>
                <Button key={level} type="button" aria-pressed={severity === level} aria-label={`Severity ${level}`}
                  className={cn(severity === level && 'severity-selected')}
                  onClick={() => setSeverity(level)}>{level}</Button>)}</div>
            </fieldset>
            <label>Road passability<select value={passability} onChange={event => setPassability(event.target.value as Passability)}>
              {Object.entries(passabilities).map(([key, name]) => <option key={key} value={key}>{name}</option>)}
            </select></label>
            <label className="photo-label"><Camera size={18}/> Add a photo <small>(optional)</small>
              <input ref={fileInput} type="file" accept="image/*" capture="environment"
                disabled={photoBusy} onChange={event => {
                  const file = event.target.files?.[0]
                  if (!file) return
                  setPhotoBusy(true)
                  setError('')
                  void compressPhoto(file).then(blob => { setPhoto(blob); setPhotoName(file.name) })
                    .catch(() => { clearPhoto(); setError('The new photograph could not be attached. Choose a file again.') })
                    .finally(() => setPhotoBusy(false))
                }}/>
            </label>
            {photo && <div className="image-ready"><span><Check size={15}/>{photoName || 'Recovered photo'}</span>
              <Button type="button" onClick={clearPhoto}>Remove</Button></div>}
          </Card>
          {error && <p role="alert" className="field-message error">{error}</p>}
          {notice && <p role="status" className="field-message">{notice}</p>}
          <Button className="submit-report" disabled={saving || photoBusy} type="submit">
            <CloudUpload size={19}/>{saving ? 'Saving…' : editId ? 'Save corrected report' : 'Save incident report'}
          </Button>
        </form>

        <aside className="field-outbox">
          <Card className="module field-module">
            <h2><CloudUpload size={19}/> Report outbox <span className="queue-count">{pending}</span></h2>
            <Button type="button" disabled={!online || pending === 0 || retrying} onClick={() => void retry()}>
              {retrying ? 'Syncing…' : 'Sync pending reports'}
            </Button>
            {!records.length && <p className="quiet">Reports saved on this device appear here.</p>}
            <ul className="outbox-list">
              {records.map(record => <li key={record.id}>
                <strong>{hazards[record.input.incident_type]}</strong>
                <span className={cn('queue-state', record.state)}>{record.state === 'pending' ? 'Pending Sync' :
                  record.state === 'failed' ? 'Needs attention' : record.matched ? 'Synced' : 'Synced · no road match'}</span>
                <small>{new Date(record.createdAt).toLocaleString('en-IN', { timeZone: 'Asia/Kolkata' })} IST</small>
                {record.error && <p>{record.error}</p>}
                {record.state === 'failed' && <Button type="button" disabled={photoBusy || saving} onClick={() => {
                  setEditId(record.id); manualPoint(String(record.input.position.lon), String(record.input.position.lat))
                  setHazard(record.input.incident_type); setSeverity(record.input.severity)
                  setPassability(record.input.passability); clearPhoto(); setPhoto(record.photo)
                  window.scrollTo({ top: 0, behavior: 'smooth' })
                }}>Edit report</Button>}
              </li>)}
            </ul>
          </Card>
        </aside>
      </div>
    </main>
  </div>
}
