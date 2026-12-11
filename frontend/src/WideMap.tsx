import {useEffect,useRef,useState} from 'react'
import Map, {Layer,Marker,NavigationControl,Popup,Source,type MapRef} from 'react-map-gl/maplibre'
import {setWorkerUrl,type StyleSpecification} from 'maplibre-gl'
import workerUrl from 'maplibre-gl/dist/maplibre-gl-worker.mjs?worker&url'
import {Mountain} from 'lucide-react'
import {MapBoundary} from './ui'
import JourneyResult, {type DrivingRoute,type RouteHold,useJourneySettings} from './JourneyResult'
import {canStartNavigation,routeEvidence,type TruckProfile} from './routeEvidence'
import TripLedger from './TripLedger'
import useJourneyLocation from './useJourneyLocation'
import './atlas.css'
import './wide.css'

setWorkerUrl(workerUrl)
const regionalStyle:StyleSpecification={version:8,sources:{highways:{type:'geojson',data:'/assets/regional-highways.geojson'}},
  layers:[{id:'land',type:'background',paint:{'background-color':'#efece2'}},
    {id:'highways',type:'line',source:'highways',paint:{'line-color':'#b7ab91','line-width':['interpolate',['linear'],['zoom'],5,.65,11,2.5]}}]}
const offlineDemo=document.querySelector('meta[name="routeshield-demo"]')?.getAttribute('content')==='offline'
type XY=[number,number]
type Place={label:string;xy:XY;source:string;kind:string}
async function closureRevision():Promise<string>{
  const response=await fetch('/api/v1/local-closures/status',{cache:'no-store',signal:AbortSignal.timeout(5000)})
  if(!response.ok)throw Error('Local closure status unavailable')
  const status=await response.json()
  if(typeof status.revision!=='string')throw Error('Unexpected local closure status')
  return status.revision
}
type Trip={routes:DrivingRoute[];snapped:{xy:XY;metres:number}[];engine?:string;routingNote?:string;localClosureRevision?:string}
type Vehicle=TruckProfile
type Avoidance={id:number;label:string;originalKm:number;originalMinutes:number}

function VehicleForm({apply}:{apply:(v:Vehicle)=>void}){
  const [height,setHeight]=useState(''),[weight,setWeight]=useState('')
  return <details className="trip-details"><summary>Truck height and weight</summary>
    <form onSubmit={e=>{e.preventDefault();apply({heightM:height?Number(height):undefined,weightT:weight?Number(weight):undefined})}}>
      <label>Overall height (metres)<input type="number" min="0.01" max="12" step="0.01" value={height} placeholder="Unknown" onChange={e=>setHeight(e.target.value)}/></label>
      <label>Loaded gross weight (tonnes)<input type="number" min="0.01" max="250" step="0.01" value={weight} placeholder="Unknown" onChange={e=>setWeight(e.target.value)}/></label>
      <button className="map-action">Apply vehicle settings</button></form>
    <p className="model-note">Known mapped limits are checked throughout regional routes. Untagged stretches need independent clearance checks.</p>
  </details>
}

function ClosureScenario({route,apply}:{route:DrivingRoute;apply:(v:Avoidance)=>void}){
  const options=route.steps.filter((s,i,all)=>s.wayId&&all.findIndex(r=>r.wayId===s.wayId)===i)
  const [id,choose]=useState('')
  if(!options.length)return null
  return <details className="trip-details"><summary>Test a road closure</summary>
    <p className="model-note">Exclude one mapped road section for this search. This exercise creates no live incident report.</p>
    <label>Road section<select value={id} onChange={e=>choose(e.target.value)}><option value="">Choose a section</option>
      {options.map(s=><option key={s.wayId} value={s.wayId}>{s.text} · OSM {s.wayId}</option>)}</select></label>
    <button className="map-action" disabled={!id} onClick={()=>{
      const s=options.find(s=>s.wayId===Number(id))
      if(s?.wayId)apply({id:s.wayId,label:s.text,originalKm:route.km,originalMinutes:route.drive})
    }}>Find a detour</button>{id&&route.conditions.localClosureReview&&<> <a className="map-action" href={'/local-closures?wayId='+encodeURIComponent(id)}>Report an actual closure</a></>}</details>
}
function ForecastPoints({route}:{route:DrivingRoute}){
  const [selected,setSelected]=useState<number|null>(null)
  const data=route.conditions
  return <>{data.checkpoints?.map(([longitude,latitude],i)=>{
    const at=(2*i+1)/10
    const sample=data.weatherSamples.find(s=>s.at===at)
    return <Marker key={i} longitude={longitude} latitude={latitude}><button type="button"
      className={'forecast-pin '+(!sample?'missing':sample.factor?'allowance':'')}
      aria-label={'Weather at '+Math.round(at*100)+'% of the route'} aria-pressed={selected===i}
      onClick={e=>{e.stopPropagation();setSelected(selected===i?null:i)}}>{i+1}</button></Marker>
  })}
  {selected!==null&&data.checkpoints?.[selected]&&(()=>{
    const [longitude,latitude]=data.checkpoints[selected],at=(2*selected+1)/10
    const s=data.weatherSamples.find(sample=>sample.at===at)
    return <Popup longitude={longitude} latitude={latitude} offset={16} closeOnClick={false} onClose={()=>setSelected(null)}>
      <strong>Weather near km {Math.round(route.km*at)}</strong>
      {s?<p>{s.passageAt&&<>Estimated passage {new Date(s.passageAt).toLocaleString()}<br/></>}{s.rain} mm/h precipitation · {s.snow} cm/h snowfall · gusts {s.gust} km/h.<br/>{Math.round(s.factor*100)}% modeled time allowance for this section.</p>
        :<p>Forecast unavailable for this checkpoint. Its weather delay is unknown.</p>}</Popup>
  })()}</>
}
async function api<T>(path:string,body:unknown,signal:AbortSignal):Promise<T>{
  const r=await fetch('/api/v1/map/'+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal})
  const data=await r.json()
  if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'Could not complete the map lookup.')
  return data
}
function coordLabel([x,y]:XY){return y.toFixed(5)+', '+x.toFixed(5)}
function PlaceField({title,value,choose,clear,pin,active}:{title:string;value:Place|null;choose:(p:Place)=>void;clear:()=>void;pin:()=>void;active:boolean}){
  const [text,setText]=useState(''),[matches,setMatches]=useState<Place[]>([]),[status,setStatus]=useState('')
  const pending=useRef<AbortController|null>(null)
  useEffect(()=>{if(value){pending.current?.abort();setText(value.label);setMatches([]);setStatus('')}},[value])
  useEffect(()=>()=>pending.current?.abort(),[])
  async function search(){
    pending.current?.abort()
    const c=new AbortController();pending.current=c
    setMatches([])
    const match=text.trim().match(/^([+-]?\d+(?:\.\d+)?)\s*,\s*([+-]?\d+(?:\.\d+)?)$/)
    if(match){
      const xy:XY=[Number(match[2]),Number(match[1])]
      if(Math.abs(xy[0])>180||Math.abs(xy[1])>85){setStatus('Invalid coordinates. Use latitude, longitude.');return}
      choose({label:coordLabel(xy),xy,kind:'pin',source:'Coordinates'});return
    }
    setStatus('Searching…')
    try{
      const r=await api<{matches:Place[];notice:string}>('places',{q:text},c.signal)
      if(!c.signal.aborted){setMatches(r.matches);setStatus([r.notice,r.matches.length?'Choose the matching location.':'No matches. Add a district or drop a pin.'].filter(Boolean).join(' '))}
    }catch(e){if(!c.signal.aborted)setStatus(e instanceof Error?e.message:'Place search unavailable.')}
  }
  return <section className="place-field"><form onSubmit={e=>{e.preventDefault();void search()}}>
    <label>{title}<input value={text} required minLength={2} maxLength={160} placeholder="Town, address, landmark or coordinates"
      onChange={e=>{pending.current?.abort();setText(e.target.value);clear();setMatches([]);setStatus('')}}/></label>
    <button>Search</button></form>
    <div className="place-meta"><button type="button" aria-pressed={active} onClick={pin}>{active?'Cancel pin':'Pick on map'}</button>
    {value&&<small>{coordLabel(value.xy)}</small>}</div>
    <p role="status">{status}</p>
    {matches.length>0&&<ul>{matches.map((p,i)=><li key={i}><button onClick={()=>choose(p)}><strong>{p.label}</strong><small>{p.kind} · {p.source} · {coordLabel(p.xy)}</small></button></li>)}</ul>}
  </section>
}

export default function WideMap(){
  const [start,setStart]=useState<Place|null>(null),[end,setEnd]=useState<Place|null>(null)
  const [pin,setPin]=useState(''),[trip,setTrip]=useState<Trip|null>(null),[message,setMessage]=useState(''),[busy,setBusy]=useState(false)
  const [tilesFailed,setTilesFailed]=useState(false),[ready,setReady]=useState(false)
  const [localStyle,setLocalStyle]=useState(offlineDemo)
  const [active,setActive]=useState(0)
  const [hold,setHold]=useState<RouteHold|null>(null)
  const [preview,setPreview]=useState<{route:DrivingRoute;settings:string;ack:boolean}|null>(null)
  const settings=useJourneySettings()
  const {crew,limit,rest,stop}=settings
  const [vehicle,setVehicle]=useState<Vehicle>({})
  const [avoid,setAvoid]=useState<Avoidance|null>(null)
  const pending=useRef<AbortController|null>(null),map=useRef<MapRef>(null)
  const location=useJourneyLocation(trip?.routes[active]?.geometry)
  const route=trip?.routes[active]
  const evidence=route?routeEvidence(route,vehicle):null
  const scenarioHold=!!trip&&hold?.routes===trip.routes&&hold.target>=0&&hold.minutes!=='0'
  const scenarioActive=!!avoid||!!route?.scenarioExcluded||scenarioHold
  const scheduleValid=crew!=='' && [limit,rest,stop].every((v,i)=>{
    const n=Number(v),[min,max]=[[30,1440],[5,1440],[0,10080]][i]
    return v.trim()!==''&&Number.isInteger(n)&&n>=min&&n<=max
  })
  const reviewSettings=JSON.stringify([crew,limit,rest,stop,settings.deadline,vehicle,avoid])
  const currentPreview=!!route&&preview?.route===route&&preview.settings===reviewSettings
  const deadlineValid=settings.deadline===''||(Number.isInteger(Number(settings.deadline))&&Number(settings.deadline)>=1&&Number(settings.deadline)<=43200)
  useEffect(()=>setPreview(null),[route,reviewSettings])
  const navigationOptions={scheduleValid:scheduleValid&&deadlineValid,refreshing:busy||!!message,offline:offlineDemo,scenario:scenarioActive}
  const mayNavigate=canStartNavigation(route,{...navigationOptions,previewed:true,acknowledged:true})
  const [checkingClosure,setCheckingClosure]=useState(false)
  const [closureNotice,setClosureNotice]=useState('')
  const gateSequence=useRef(0)
  const navigationRevision=useRef<string|undefined>(undefined)
  useEffect(()=>()=>{
    gateSequence.current++
  },[route,preview,reviewSettings,busy,message])
  async function startNavigation(){
    if(checkingClosure||location.tracking||!canStartNavigation(route,{...navigationOptions,previewed:currentPreview,acknowledged:!!preview?.ack}))return
    const sequence=++gateSequence.current
    const revision=trip?.localClosureRevision
    if(typeof revision==='string'||route?.conditions.localClosureReview){
      setCheckingClosure(true)
      try{
        const current=await closureRevision()
        if(sequence!==gateSequence.current)return
        if(!revision||current!==revision){
          setPreview(null)
          setMessage('Local closure records changed or could not be matched. Refresh the route and review it again before starting GPS.')
          return
        }
      }catch{
        if(sequence===gateSequence.current){
          setPreview(null)
          setMessage('Local closure status could not be checked. Refresh the route and review it again before starting GPS.')
        }
        return
      }finally{setCheckingClosure(false)}
    }
    navigationRevision.current=revision
    setClosureNotice('')
    setPreview(null)
    location.toggle()
  }
  const stopTracking=location.stop
  useEffect(()=>{
    const revision=navigationRevision.current
    if(!location.tracking||typeof revision!=='string')return
    let active=true
    let interval:number|undefined
    async function check(){
      try{
        const current=await closureRevision()
        if(!active)return
        if(current!==revision){
          stopTracking()
          setMessage('Local closure records changed during navigation. GPS was stopped. Refresh and review the route before restarting.')
          return
        }
        setClosureNotice('')
      }catch{
        if(active)setClosureNotice('Local closure check is temporarily unavailable. The route is not verified against current closure records.')
      }
      if(active)interval=window.setTimeout(()=>void check(),30000)
    }
    interval=window.setTimeout(()=>void check(),30000)
    return()=>{active=false;window.clearTimeout(interval);setClosureNotice('')}
  },[location.tracking,stopTracking])

  useEffect(()=>{
    if(ready&&location.tracking&&location.progress&&location.position)
      map.current?.easeTo({center:location.position,zoom:Math.max(map.current.getZoom(),14),duration:300})
  },[ready,location.position,location.progress,location.tracking])
  const reset=()=>{pending.current?.abort();setTrip(null);setBusy(false);setMessage('');setActive(0);setPreview(null);setHold(null)}
  function setPoint(which:string,p:Place|null){reset();setAvoid(null);(which==='Origin'?setStart:setEnd)(p);setPin('')}
  useEffect(()=>()=>pending.current?.abort(),[])
  useEffect(()=>{
    if(!ready)return
    const pts:XY[]=trip?.routes.flatMap(r=>r.geometry)??[start?.xy,end?.xy].filter((p):p is XY=>!!p)
    if(!pts.length)return
    if(pts.length===1){map.current?.flyTo({center:pts[0],zoom:11,duration:400});return}
    const b=pts.reduce(([w,s,e,n],[x,y])=>[Math.min(w,x),Math.min(s,y),Math.max(e,x),Math.max(n,y)],[180,85,-180,-85])
    map.current?.fitBounds([[b[0],b[1]],[b[2],b[3]]],{padding:55,maxZoom:15,duration:400})
  },[start,end,trip,ready])
  const [attempt,setAttempt]=useState(0)
  useEffect(()=>{
    if(!start||!end)return
    if(!scheduleValid){setBusy(false);return}
    setBusy(true);setMessage('')
    const c=new AbortController();pending.current=c
    const timer=window.setTimeout(()=>{void api<Trip>('routes',{from:start.xy,to:end.xy,vehicle,
      schedule:{crew:Number(crew),limit:Number(limit),rest:Number(rest),stop:Number(stop)},avoidWays:avoid?[avoid.id]:[]},c.signal)
      .then(result=>{if(!c.signal.aborted){setActive(0);setTrip(result)}})
      .catch(e=>{if(!c.signal.aborted)setMessage(e instanceof Error?e.message:'Route service unavailable.')})
      .finally(()=>{if(!c.signal.aborted)setBusy(false)})},350)
    return ()=>{window.clearTimeout(timer);c.abort()}
  },[start,end,attempt,vehicle,avoid,crew,limit,rest,stop,scheduleValid])
  const pilotLink=start&&end&&[start,end].every(({xy:[x,y]})=>x>=91.855&&x<=91.925&&y>=25.552&&y<=25.601)
    ?'/dispatch?'+new URLSearchParams({from:coordLabel(start.xy),to:coordLabel(end.xy)}):null
  return <div className="dispatch navigator wide"><header className="masthead"><a className="brand" href="/"><span className="brand-icon"><Mountain/></span>
    <span><strong>RouteShield NER</strong><small>DELIVERY PLANNING</small></span></a><nav><a href="/dispatch">Offline Shillong</a><a href="/project">Research ↗</a></nav></header>
    <main><div className="dispatch-intro"><div><small>ROUTE ATLAS &nbsp; / &nbsp; PLACE SEARCH</small><h1>Find a delivery route</h1></div></div>
    <div className="wide-grid"><aside><div className="wide-inputs">{(['Origin','Destination'] as const).map(k=><PlaceField key={k} title={k} value={k==='Origin'?start:end}
      choose={p=>setPoint(k,p)} clear={()=>setPoint(k,null)} active={pin===k} pin={()=>setPin(pin===k?'':k)}/>)}
      {offlineDemo&&<section className="scenario-note"><strong>Offline faculty demo</strong>
        <p>Uses bundled roads, place names and historical evidence. Live weather, earthquake and road-access lookups are off.</p>
        <button type="button" className="map-action" onClick={()=>{
          setPoint('Origin',{label:'Guwahati · demo entrance',xy:[91.75394,26.180598],kind:'pin',source:'Demo'})
          setPoint('Destination',{label:'Shillong · demo entrance',xy:[91.883,25.578],kind:'pin',source:'Demo'})
        }}>Load Guwahati → Shillong</button></section>}
      <VehicleForm apply={v=>{reset();setVehicle(v);setAvoid(null)}}/>
      {(vehicle.heightM||vehicle.weightT)&&<p className="model-note">Applied truck settings · {vehicle.heightM?vehicle.heightM+' m':'height unknown'} · {vehicle.weightT?vehicle.weightT+' t':'weight unknown'}</p>}
      {busy&&<p role="status">Finding routes and checking conditions…</p>}
      <p className="model-note">{offlineDemo?'Routes and place searches stay on this computer. Routing is limited to the downloaded Northeast and Siliguri road network.':'Northeast routes use the downloaded roads. Online address search uses Photon. Outside regional coverage, the directions service receives the endpoints. Forecast and restriction checks use points along the route.'}</p></div>
      {avoid&&<section className="scenario-note"><strong>Closure scenario</strong><p>{avoid.label} · OSM {avoid.id} excluded.</p>
        {trip&&<p>Original {avoid.originalKm} km / {avoid.originalMinutes} min driving. Detour {trip.routes[active].km} km / {trip.routes[active].drive} min driving.</p>}
        <button className="map-action" onClick={()=>{reset();setAvoid(null)}}>Restore original search</button></section>}
      {message&&<div className="dispatch-error" role="alert">{message}<button className="wide-submit" onClick={()=>setAttempt(n=>n+1)}>Retry route</button></div>}
      {trip&&route&&evidence&&<><p className="routing-source">{trip.routingNote}</p>
      {location.tracking?<button type="button" className="wide-submit" onClick={location.toggle}>End journey</button>:
        <button type="button" className="wide-submit" onClick={()=>setPreview({route,settings:reviewSettings,ack:false})}>Preview Route {active+1}</button>}
      {currentPreview&&<section className="journey-preview" aria-label="Route preview before navigation">
        <strong>Route {active+1} preview · {route.km.toFixed(1)} km</strong>
        <p>Preview does not request your location. GPS navigation follows the selected route; it does not verify that it is safe or open.</p>
        {evidence.roadReview&&<p><strong>Navigation blocked:</strong> a mapped restriction or local or verified report on this route needs review.</p>}
        {scenarioActive&&<p><strong>Scenario only.</strong> Clear the assumed hold or simulated closure before starting navigation.</p>}
        {offlineDemo&&<p>GPS navigation is disabled in the offline faculty demo.</p>}
        {(!scheduleValid||!deadlineValid||busy||!!message)&&<p>Finish updating the route and resolve any errors before starting navigation.</p>}
        {mayNavigate&&<>
          {evidence.provisional&&<p>Still unverified: {evidence.gaps.join(', ')}.</p>}
          <label><input type="checkbox" checked={!!preview?.ack}
            onChange={e=>{const ack=e.currentTarget.checked;setPreview(p=>p?{...p,ack}:p)}}/> I understand this is an estimate. I’ll verify current road access and truck clearance independently before travel.</label>
          <button type="button" className="map-action" disabled={!preview?.ack||checkingClosure} onClick={()=>void startNavigation()}>{checkingClosure?'Checking local closures…':'Start GPS navigation'}</button>
        </>}
        <button type="button" className="map-action" onClick={()=>setPreview(null)}>Close preview</button>
      </section>}
      {!offlineDemo&&!location.tracking&&<button type="button" className="map-action" disabled={busy||!scheduleValid}
        onClick={()=>{setPreview(null);setAttempt(n=>n+1)}}>{busy?'Checking conditions…':'Refresh live checks'}</button>}
      {closureNotice&&<p role="status" className="scenario-note">{closureNotice}</p>}
      <p role="status" className="nav-status">{location.status}{location.progress&&!location.progress.arrived?' · '+(location.progress.metres/1000).toFixed(1)+' km remaining':''}</p>
      {location.status.startsWith('Off the selected route')&&location.position&&<button className="map-action" onClick={()=>{
        const fix=location.recentOffRouteFix()
        if(fix)setPoint('Origin',{label:'Current GPS position',xy:fix,source:'Device',kind:'GPS'})
      }}>Find a route from my location</button>}
      <JourneyResult routes={trip.routes} active={active} select={setActive} settings={settings} refreshing={busy||!!message} hold={hold} setHold={setHold} vehicle={vehicle}/>
      <p className="model-note">Road snap distance · origin {trip.snapped[0].metres} m · destination {trip.snapped[1].metres} m.</p>
      {trip.engine==='regional'&&!avoid&&<ClosureScenario key={active} route={trip.routes[active]} apply={v=>{reset();setAvoid(v)}}/>}</>}
      {pilotLink&&<a className="wide-submit" href={pilotLink}>Run Shillong hazard comparison →</a>}
      <TripLedger/>
    </aside><div><section className="wide-canvas"><MapBoundary fallback={<p className="map-warning">Map graphics are unavailable on this device. Search or enter coordinates to calculate a route.</p>}>
      <Map ref={map} initialViewState={{longitude:92.1,latitude:25.9,zoom:6}} mapStyle={localStyle?regionalStyle:"https://tiles.openfreemap.org/styles/liberty"}
        cursor={pin?'crosshair':'grab'} onLoad={()=>setReady(true)} onError={()=>{
          setTilesFailed(true)
          if(!localStyle&&!map.current?.getStyle()?.layers?.length)setLocalStyle(true)
        }}
        onClick={e=>{if(pin){const xy:XY=[e.lngLat.lng,e.lngLat.lat];setPoint(pin,{xy,label:coordLabel(xy),kind:'pin',source:'Map'})}}}>
        <NavigationControl position="top-right"/>
        {trip&&!pin&&!location.tracking&&!location.progress?.arrived&&<ForecastPoints key={active} route={trip.routes[active]}/>}
        {trip?.routes.map((r,i)=>((location.tracking||location.progress?.arrived)&&i!==active)||location.progress?.arrived?null:<Source key={i} id={'route-'+i} type="geojson" data={{type:'Feature',properties:{},geometry:{type:'LineString',coordinates:i===active&&location.progress?location.progress.remaining:r.geometry}}}>
          <Layer id={'line-'+i} type="line" paint={{'line-color':i===active?'#3956bb':'#198674','line-width':i===active?6:3,'line-opacity':.83}}/></Source>)}
        {[start,end].map((p,i)=>p&&<Marker key={i} longitude={p.xy[0]} latitude={p.xy[1]}><span className="wide-pin">{i?'B':'A'}</span></Marker>)}
        {location.position&&<Marker longitude={location.position[0]} latitude={location.position[1]}><span className="gps-dot" aria-label="Current location"/></Marker>}
      </Map></MapBoundary>{pin&&<div className="pin-prompt">Click the map to set the {pin.toLowerCase()}.</div>}</section>
      <div className="basemap-switch">{!offlineDemo&&<button type="button" aria-pressed={localStyle} onClick={()=>{setLocalStyle(!localStyle);setTilesFailed(false)}}>{localStyle?'Use online street map':'Use offline highway map'}</button>}
      {localStyle?<small>Downloaded primary roads and highways · Northeast and Siliguri corridor</small>:tilesFailed&&<small>Some online map tiles could not load.</small>}</div>
      {trip&&!pin&&!location.tracking&&!location.progress?.arrived&&<p className="map-key">Select a numbered checkpoint to see forecast conditions along this route.</p>}
      <footer>Map: OpenFreeMap · OpenMapTiles · <a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors</a> · <a href="https://www.openstreetmap.org/fixthemap">Fix the map</a><br/>
        Place index: <a href="https://www.geonames.org/">GeoNames</a> · CC BY 4.0. Coverage varies by location.</footer>
    </div></div></main></div>
}
