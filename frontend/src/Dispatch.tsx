import { useEffect, useRef, useState } from 'react'
import { ArrowUpRight, ChevronRight, Clock3, Layers3, Minus, Mountain, Plus, RotateCcw, Truck } from 'lucide-react'
import { Button, Card } from './ui'
import DurationField from './DurationField'
import './dispatch.css'
import './atlas.css'

type Candidate = {name:string; km:number; drive:number; d:string; exposure:number; exposure_upper:number; coverage:number}
type Pilot = {origin:string; destination:string; query?:{origin:string;destination:string}; start:number[]; end:number[]; routes:Candidate[]}
type Atlas = {snapshot:string; roads:{major:string; local:string}; labels:{name:string;xy:number[]}[]}
type Leg = {kind:string; start:number; end:number; driver:number|null}
type Outcome = {inspection:boolean; wet_hold:boolean; probability:number; elapsed:number; timeline:Leg[]}
type Result = {name:string; closed:boolean; on_time:number; mean:number; late:number; outcomes:Outcome[]}
type Comparison = {recommended:string[]; routes:Result[]; rain_probability:number|null}
type Delay = {weather:number; toll:number; stop:number; hold:number; chance:number; qualifies:boolean; closed:boolean}
const initialDelays = ():Delay[] => [0,1].map(()=>({weather:0,toll:0,stop:0,
  hold:0,chance:0,qualifies:false,closed:false}))
const colors = ['#4d57c8','#00816f']
const fmt = (n:number) => new Intl.NumberFormat('en-IN',{maximumFractionDigits:1}).format(n)
const delayFields = [['weather','Weather hold (min)'],['toll','Toll queue (min)'],['stop','Planned stop (min)'],
  ['hold','Inspection hold (min)'],['chance','Inspection chance (%)']] as const

function RouteMap({atlas,pilot,selected,setSelected,winners,pin,onPin}:{atlas:Atlas;pilot:Pilot;selected:number;
  setSelected:(i:number)=>void;winners:string[];pin:string;onPin:(s:string)=>void}) {
  const [zoom,setZoom] = useState(1)
  const [offset,setOffset]=useState([0,0])
  const drag=useRef<{x:number;y:number;dx:number;dy:number;scale:number}|null>(null)
  const values=pilot.routes.flatMap(r=>r.d.slice(1).split(' ').map(s=>s.split(',').map(Number)))
  const xs=values.map(p=>p[0]),ys=values.map(p=>p[1])
  const overview=!!pin||!xs.length
  const cx=overview?420:(Math.min(...xs)+Math.max(...xs))/2, cy=overview?325:(Math.min(...ys)+Math.max(...ys))/2
  const width=overview?940:Math.max(190,(Math.max(...xs)-Math.min(...xs))*1.35,(Math.max(...ys)-Math.min(...ys))*2)/zoom
  const height=width*.72
  return <Card className="dispatch-map">
    <div className="map-caption"><strong>Shillong road network</strong><span>Meghalaya, India</span></div>
    <div className="map-tools"><button type="button" aria-label="Zoom in" disabled={zoom>=2} onClick={()=>setZoom(z=>Math.min(2,z+.25))}><Plus size={16}/></button>
      <button type="button" aria-label="Zoom out" disabled={zoom<=.5} onClick={()=>setZoom(z=>Math.max(.5,z-.25))}><Minus size={16}/></button>
      <button type="button" aria-label="Fit routes" onClick={()=>{setZoom(1);setOffset([0,0])}}><RotateCcw size={14}/></button></div>
    <svg viewBox={[cx-width/2+(pin?0:offset[0]),cy-height/2+(pin?0:offset[1]),width,height].join(' ')} role="img" aria-label={'Road map from '+pilot.origin+' to '+pilot.destination}
      style={{cursor:pin?'crosshair':'grab',touchAction:'none'}}
      onPointerDown={e=>{if(!pin&&e.button===0)drag.current={x:e.clientX,y:e.clientY,dx:offset[0],dy:offset[1],scale:e.currentTarget.getScreenCTM()?.a||1}}}
      onPointerMove={e=>{const d=drag.current;if(!d||pin||!e.buttons)return;if(Math.abs(e.clientX-d.x)+Math.abs(e.clientY-d.y)>4){
        e.currentTarget.setPointerCapture(e.pointerId);setOffset([d.dx-(e.clientX-d.x)/d.scale,d.dy-(e.clientY-d.y)/d.scale])}}}
      onPointerUp={()=>{drag.current=null}} onPointerCancel={()=>{drag.current=null}}
      onClick={e=>{if(!pin)return;const svg=e.currentTarget, matrix=svg.getScreenCTM();if(!matrix)return;
        const p=new DOMPoint(e.clientX,e.clientY).matrixTransform(matrix.inverse());onPin((25.601-p.y*.07*.902/840).toFixed(6)+', '+(91.855+p.x*.07/840).toFixed(6))}}>
      <g fill="none" strokeLinecap="round" strokeLinejoin="round"><path d={atlas.roads.local} stroke="#b5bcae" strokeWidth=".9"/>
        <path d={atlas.roads.major} stroke="#bf986d" strokeWidth="1.6"/>
        {pilot.routes.map((_,i)=>i).sort((a,b)=>Number(a===selected)-Number(b===selected)).map(i=><g key={i}><path d={pilot.routes[i].d} stroke="#f9f6e9" strokeWidth="6"/>
          <path d={pilot.routes[i].d} stroke={colors[i]} strokeDasharray={i?'4 2':undefined} strokeWidth={i===selected?3.5:2.2}/>
          <path d={pilot.routes[i].d} stroke="transparent" strokeWidth="8" onClick={()=>{if(!pin)setSelected(i)}} style={{cursor:pin?'crosshair':'pointer'}}/></g>)}</g>
      {atlas.labels.filter((l,i)=>i%4===0&&l.name!==pilot.origin&&l.name!==pilot.destination).map(l=><text key={l.name} x={l.xy[0]} y={l.xy[1]} fontSize={width*.015} fill="#5a6359" stroke="#edf0df" strokeWidth="1.4" paintOrder="stroke">{l.name}</text>)}
      {(pilot.routes.length?[pilot.start,pilot.end]:[]).map(([x,y],i)=><g key={i} transform={`translate(${x} ${y})`}>
        <circle r="4" fill="#101d30" stroke="white" strokeWidth="1.6"/><text y="-8" fill="#fff" stroke="#111f31" strokeWidth="2.8" paintOrder="stroke"
          textAnchor="middle" fontSize="6" fontWeight="700">{i?pilot.destination:pilot.origin}</text></g>)}
    </svg>
    <div className="map-key">{pilot.routes.map((r,i)=><button key={r.name} aria-pressed={selected===i} onClick={()=>setSelected(i)}>
      <i style={{background:colors[i]}}/>{r.name}{winners.includes(r.name)?' ✓':''}</button>)}</div>
    <p className="attribution"><a href="https://www.openstreetmap.org/copyright">© OpenStreetMap contributors · ODbL</a></p>
  </Card>
}

function Numeric({label,value,onChange,min=0,max=10080}:{label:string;value:number;onChange:(n:number)=>void;min?:number;max?:number}){
  if(label.endsWith(' (min)'))return <DurationField label={label.slice(0,-6)} value={Number.isFinite(value)?String(value):'invalid'}
    min={min} max={max} onChange={v=>onChange(v===''?NaN:Number(v))}/>
  return <label>{label}<input type="number" min={min} max={max} required step="1" value={Number.isFinite(value)?value:''}
    onChange={e=>onChange(e.currentTarget.valueAsNumber)}/></label>
}

export default function Dispatch(){
  const [atlas,setAtlas]=useState<Atlas|null>(null), [gis,setGis]=useState(false)
  const [selected,setSelected]=useState(0),[pin,setPin]=useState('')
  const params=new URLSearchParams(location.search)
  const [origin,setOrigin]=useState(params.get('from')||'GS Road'),[destination,setDestination]=useState(params.get('to')||'Laitumkhrah Main Road')
  const [search,setSearch]=useState({origin,destination}),[places,setPlaces]=useState<string[]>([])
  const [pilot,setPilot]=useState<Pilot|null>(null),[routeError,setRouteError]=useState('')
  const [delays,setDelays]=useState(initialDelays), [crew,setCrew]=useState(1), [deadline,setDeadline]=useState(30)
  const [limit,setLimit]=useState(420),[rest,setRest]=useState(60),[beta,setBeta]=useState(1)
  const [replay,setReplay]=useState(false),[date,setDate]=useState('2025-06-01'),[weight,setWeight]=useState(0)
  const [predictionDay,setPredictionDay]=useState(new Date().toLocaleDateString('en-CA')),[rainHistory,setRainHistory]=useState('')
  const [answer,setAnswer]=useState<{key:string;data:Comparison}|null>(null)
  const [error,setError]=useState(''),[retry,setRetry]=useState(0)
  useEffect(()=>{const ctrl=new AbortController();setPilot(null);setRouteError('')
    fetch('/api/v1/directions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(search),signal:ctrl.signal})
      .then(async r=>{const v=await r.json();if(!r.ok)throw Error(v.detail||'Route unavailable');if(!ctrl.signal.aborted){setPilot(v);setSelected(0);setDelays(initialDelays())}})
      .catch(err=>{if(!ctrl.signal.aborted)setRouteError(err.message)});return ()=>ctrl.abort()},[search,retry])
  useEffect(()=>{const ctrl=new AbortController();fetch('/api/v1/places',{signal:ctrl.signal}).then(r=>r.json()).then(setPlaces)
    .catch(()=>{});return ()=>ctrl.abort()},[retry])
  const patch=(changes:Partial<Delay>)=>setDelays(old=>old.map((d,i)=>i===selected?{...d,...changes}:d))
  useEffect(()=>{
    const ctrl=new AbortController()
    setError('')
    fetch('/api/v1/dispatch/map',{signal:ctrl.signal}).then(async r=>{
      if(!r.ok)throw Error('Road snapshot unavailable.')
      const data:Atlas=await r.json()
      if(!data.labels?.length || !data.roads?.major)throw Error('Invalid road snapshot.')
      if(!ctrl.signal.aborted){setAtlas(data);setGis(r.headers.get('x-routeshield-gis')==='available')}
    }).catch(()=>{if(!ctrl.signal.aborted)setError('Could not load the Shillong map. Check the local service.')})
    return ()=>ctrl.abort()
  },[retry])
  const key=pilot?JSON.stringify({crew,deadline,limit,rest,beta,endpoints:pilot.query,hazard_weight:weight,
    weather_date:replay?(date==='custom'?predictionDay:date):null,
    ...(replay&&date==='custom'?{rain_history:rainHistory.trim().split(/[ ,]+/).map(v=>v===''?null:Number(v))}:{}),
    routes:pilot.routes.map((r,i)=>({name:r.name,drive:r.drive,...delays[i]}))}):''
  useEffect(()=>{
    if(!key)return
    const ctrl=new AbortController()
    setError('')
    const timer=setTimeout(async()=>{
      try{
        const r=await fetch('/api/v1/journeys/compare',{method:'POST',headers:{'Content-Type':'application/json'},body:key,signal:ctrl.signal})
        const data=await r.json()
        if(!r.ok)throw Error(typeof data.detail==='string'?data.detail:'Check the scenario inputs.')
        if(!ctrl.signal.aborted)setAnswer({key,data})
      }catch(err){if(!ctrl.signal.aborted)setError(err instanceof Error?err.message:'Comparison unavailable.')}
    },160)
    return ()=>{clearTimeout(timer);ctrl.abort()}
  },[key,retry])
  const data=answer?.key===key?answer.data:null
  const result=data?.routes[selected]
  const reset=()=>{setDelays(initialDelays());setCrew(1);setDeadline(30);setLimit(420);setRest(60);setBeta(1);setWeight(0);setReplay(false);setDate('2025-06-01');setSelected(0)}
  const save=()=>{
    const url=URL.createObjectURL(new Blob([JSON.stringify({corridor:pilot?.origin+' → '+pilot?.destination,
      osm:atlas?.snapshot,lhasa:'2026-11-04',inputs:JSON.parse(key),results:data},null,2)],{type:'application/json'}))
    const a=document.createElement('a');a.href=url;a.download='routeshield-run.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000)
  }
  return <div className="dispatch navigator"><header className="masthead"><a className="brand" href="/"><span className="brand-icon"><Mountain/></span>
    <span><strong>RouteShield NER</strong><small>DELIVERY PLANNING</small></span></a><nav>{gis&&<a href="/operations">Operations map ↗</a>}
    <a href="/map">Search wider map ↗</a><a href="/project">Project & research</a><a href="/planner/?from=map">Custom scenario <ArrowUpRight size={15}/></a></nav></header>
    <main><div className="dispatch-intro"><div><small>FIELD ATLAS &nbsp; / &nbsp; MEGHALAYA</small><h1>Shillong route desk</h1></div><a href="/project">Network notes ↗</a></div>
      <form className="location-search" onSubmit={e=>{e.preventDefault();setPin('');setSearch({origin,destination})}}>
      <datalist id="mapped-roads">{places.map(n=><option key={n} value={n}/>)}</datalist>
      {[['From',origin,setOrigin],['To',destination,setDestination]].map(([title,value,setter])=><label key={String(title)}>{String(title)}
        <input required list="mapped-roads" placeholder="Road name or lat, lon" value={String(value)} onChange={e=>(setter as (s:string)=>void)(e.target.value)}/></label>)}
      <button type="button" aria-label="Swap locations" onClick={()=>{setOrigin(destination);setDestination(origin)}}>⇄</button>
      <button className="find-route">Find routes →</button></form>
      <div className="pick-tools">{['From','To'].map(t=><button disabled={!atlas} key={t} aria-pressed={pin===t} onClick={()=>setPin(pin===t?'':t)}>{pin===t?'Cancel pin':('Pin '+t.toLowerCase())}</button>)}
        <span>{pin?'Click the map to set this point, then choose Find routes.':'Search a mapped street or enter latitude, longitude within Shillong.'}</span></div>
      {routeError&&<p role="alert" className="dispatch-error">{routeError}</p>}
      {!pilot&&atlas&&<RouteMap atlas={atlas} pilot={{origin:'Shillong',destination:'',routes:[],start:[],end:[]}} selected={0} setSelected={()=>{}} winners={[]} pin={pin} onPin={s=>{(pin==='From'?setOrigin:setDestination)(s);setPin('')}}/>}
      {error&&<p className="dispatch-error" role="alert">{error} <button onClick={()=>setRetry(n=>n+1)}>Retry</button></p>}
      {!pilot||!atlas?<p role="status">{!error&&!routeError&&'Calculating the route…'}</p>:<>
      <div className="dispatch-layout"><aside><Card className="dispatch-panel"><h2><Truck/> Trip settings</h2>
        <p className="model-note">{pilot.origin} → {pilot.destination}</p>
        <div className="input-pair"><label>Driver crew<select value={crew} onChange={e=>setCrew(+e.target.value)}><option value={1}>1 driver</option><option value={2}>2 drivers</option></select></label>
          <Numeric label="Deadline (min)" value={deadline} min={1} max={43200} onChange={setDeadline}/></div>
        <details><summary>Driver & deadline policy</summary><Numeric label="Driving limit (min)" value={limit} onChange={setLimit} min={30} max={1440}/>
          <Numeric label="Rest duration (min)" value={rest} onChange={setRest} min={5} max={1440}/>
          <Numeric label="Lateness weight" value={beta} onChange={setBeta} max={10}/></details>
        </Card><Card className="dispatch-panel"><h2>Weather & exposure</h2>
        <label className="toggle"><input type="checkbox" checked={replay} onChange={e=>setReplay(e.target.checked)}/>Use trained rainfall model</label>
        {replay&&<><label>Rain model<select value={date==='custom'?'custom':date==='archive-next-day'?'full':'test'} onChange={e=>setDate(e.target.value==='custom'?'custom':e.target.value==='full'?'archive-next-day':'2025-06-01')}><option value="test">Historical evaluation</option><option value="custom">Predict from recent rainfall</option><option value="full">Full-data fit · archive example</option></select></label>
        {date==='custom'?<><label>Trip date<input type="date" min="2026-01-01" value={predictionDay} onChange={e=>setPredictionDay(e.target.value)}/></label>
          <label>Prior seven daily totals (mm, oldest first)<input placeholder="Enter seven comma-separated values" value={rainHistory} onChange={e=>setRainHistory(e.target.value)}/></label></>:
          date!=='archive-next-day'&&<label>Historical replay date<input type="date" min="2023-01-01" max="2025-12-31" value={date} onChange={e=>setDate(e.target.value)}/></label>}
        <p className="model-note">Chance of ≥10 mm precipitation: {data?.rain_probability!=null?fmt(100*data.rain_probability)+'%':'…'}. A wet day triggers the weather hold you enter.</p></>}
        <Numeric label="Exposure weight (min per score-km)" value={weight} onChange={setWeight} max={10000}/>
        <p className="model-note">The score adds weighted exposure to mean elapsed time and weighted lateness. NASA exposure uses the fixed 4 Nov 2026 snapshot for every replay date.</p></Card>
        <Card className="dispatch-panel"><h2><Layers3/> Route assumptions</h2><div className="route-tabs">{pilot.routes.map((r,i)=>
          <button key={r.name} aria-pressed={selected===i} onClick={()=>setSelected(i)}>{r.name}</button>)}</div>
        <div className="input-pair">{delayFields.map(([field,label])=><Numeric key={field} label={label} value={delays[selected][field]}
          onChange={v=>patch({[field]:v})} max={field==='chance'?100:10080}/>)}</div>
        <label className="toggle"><input type="checkbox" checked={delays[selected].qualifies} onChange={e=>patch({qualifies:e.target.checked})}/>Inspection counts as rest</label>
        <label className="toggle"><input type="checkbox" checked={delays[selected].closed} onChange={e=>patch({closed:e.target.checked})}/>Route closed</label>
        <Button onClick={reset}><RotateCcw size={13}/> Reset assumptions</Button></Card></aside>
      <div className="dispatch-content"><RouteMap key={pilot.origin+pilot.destination} atlas={atlas} pilot={pilot} selected={selected} setSelected={setSelected} winners={data?.recommended??[]}
      pin={pin} onPin={s=>{(pin==='From'?setOrigin:setDestination)(s);setPin('')}}/>
      <Card className="dispatch-panel"><div className="result-heading"><div><h2><Clock3/> Delivery comparison</h2><p aria-live="polite">{data?
        data.recommended.length===0?'All routes are closed.':data.recommended.length>1?'Both routes have an equal score.':
        'Recommended under these assumptions · '+data.recommended[0]:error?'Check the scenario settings.':'Comparing journeys…'}</p></div></div>
        <div className="dispatch-table"><table><thead><tr>{['Candidate','Distance','Moving time','Mean elapsed','On time','Exposure¹'].map(s=><th key={s}>{s}</th>)}</tr></thead>
        <tbody>{pilot.routes.map((r,i)=><tr key={r.name}><th><button aria-pressed={selected===i} onClick={()=>setSelected(i)}><i style={{background:colors[i]}}/>{r.name}<ChevronRight size={12}/></button></th>
          <td>{fmt(r.km)} km</td><td>{r.drive} min</td><td>{data?.routes[i].closed?'Closed':data?fmt(data.routes[i].mean)+' min':'—'}</td>
          <td>{data&&!data.routes[i].closed?fmt(data.routes[i].on_time*100)+'%':'—'}</td><td>{r.exposure.toFixed(3)}–{r.exposure_upper.toFixed(3)} · {fmt(100*r.coverage)}%</td></tr>)}</tbody></table></div>
        <p className="model-note">¹ Exposure range in score-km and raster coverage. Missing lengths receive scores of zero and one for the lower and upper bounds. Weighting uses the upper bound.</p>
        <Button disabled={!data} onClick={save}>Download run</Button>
        {result&&!result.closed&&<details key={result.name}><summary>Journey timeline · {result.name}</summary>{result.outcomes.map(o=><div key={String(o.inspection)+o.wet_hold} className="time-group">
          <strong>{o.inspection?'With inspection':'Without inspection'} · {o.wet_hold?'weather hold':'no weather hold'} · {fmt(o.probability*100)}% of scenarios</strong><ol>{o.timeline.map((l,i)=>
            <li key={i}><time>{fmt(l.start)}–{fmt(l.end)} min</time>{l.kind}{l.driver?' · driver '+l.driver:''}</li>)}</ol></div>)}</details>}
      </Card></div></div>
      <footer>Road snapshot {atlas.snapshot.slice(0,10)} · Routes calculated on the local directed network. Moving times use road-class speed assumptions. Delays and rest rules are editable.</footer>
      </>}</main></div>
}
