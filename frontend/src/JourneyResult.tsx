import {useEffect, useMemo, useState} from 'react'
import DurationField from './DurationField'
import {RecordDeparture} from './TripLedger'
import {type Prediction} from './tripEvidence'
import {FORECAST_CHECKPOINTS,checkDetail,needsRoadReview,routeEvidence,type TruckProfile} from './routeEvidence'
import './route-evidence.css'

type LimitedWeatherPoint={at:number;rain:number;snow:number|null;gust:number|null;passageAt?:string}
export type DrivingRoute = {
  source?:string; baselineLabel?:string; scenarioExcluded?:boolean;weatherAlternative?:boolean
  km:number; drive:number; rawDrive:number; geometry:[number,number][]; via:string
  conditions:{localClosureAlerts?:{wayId:number;roadLabel:string;state:'pending'|'expired';reportedAt:string;expiresAt:string|null}[];localClosureReview?:boolean;localClosureExclusions?:number;forecastStalePoints?:number;forecastPartialPoints?:number;forecastPartialSamples?:LimitedWeatherPoint[];forecastStaleSamples?:LimitedWeatherPoint[];forecastSources?:{provider:string;dataset?:string;retrievedAt:string;issuedAt?:string;expiresAt:string;freshness:'fresh'|'stale'}[];forecastStatus?:string;forecastDetail?:string;roadAccessStatus?:string;roadAccessDetail?:string;checkpoints?:[number,number][];landslideCovered?:number;landslideChecks?:{at:number;rank:number}[];checked:string;weatherMinutes:number;weatherSamples:{at:number;rain:number;snow:number;gust:number;factor:number;passageAt?:string}[];quakeAlerts:string[];quakeChecked:boolean;coverage:number;peak:number|null;hazardDate:string;
    liveWaysChecked?:number;liveWaysTotal?:number;priorRoadRestrictions?:{wayId:number;label:string;observedAt:string}[];mappedRoads:string[]|null;roadReports:string[]|null; history:{regionalCoverage:number;nearbyReports?:{id:string;date:string;title:string;km:number;distance:number}[];events:{kind:string;km:number;rate:number;years:number;start:number;end:number}[];rain:{km:number;rainy:number;days:number;rate:number}|null;month:number}}
  truckCoverage?:{heightTaggedKm:number;weightTaggedKm:number;heightUnknownKm?:number;weightUnknownKm?:number;
    minMappedHeightM?:number|null;minMappedGrossWeightT?:number|null;requiresReviewKm?:number;mappedLowHeightUnknownWayIds?:number[];
    status?:'not_verified';source?:'offline_osm_snapshot';sourceSnapshots?:{file:string;snapshotAt?:string|null}[]}
  steps:{text:string;metres:number;wayId?:number}[]
}
type Estimate = {name:string;mean:number;late:number}
type Comparison = {routes:Estimate[];recommended:string[]}
export type RouteHold = {routes:DrivingRoute[];target:number;minutes:string}
function duration(minutes:number){
  const hours=Math.floor(minutes/60), rest=minutes%60
  return hours ? hours+'h'+(rest?' '+rest+'m':'') : rest+' min'
}

export function useJourneySettings(){
  const [crew,setCrew]=useState('1'), [limit,setLimit]=useState('420'), [rest,setRest]=useState('60')
  const [deadline,setDeadline]=useState(''), [stop,setStop]=useState('0')
  return {crew,setCrew,limit,setLimit,rest,setRest,deadline,setDeadline,stop,setStop}
}

export default function JourneyResult({routes,active,select,settings,refreshing,hold,setHold,vehicle}:{routes:DrivingRoute[];active:number;select:(i:number)=>void;settings:ReturnType<typeof useJourneySettings>;refreshing:boolean;hold:RouteHold|null;setHold:(value:RouteHold)=>void;vehicle:TruckProfile}){
  const {crew,setCrew,limit,setLimit,rest,setRest,deadline,setDeadline,stop,setStop}=settings
  const [base,setResult]=useState<Comparison|null>(null),[error,setError]=useState('')
  const target=hold?.routes===routes?hold.target:-1
  const scenario=target>=0 && hold?.minutes!=='' && Number.isInteger(Number(hold?.minutes)) && Number(hold?.minutes)>0
  const holdMinutes=scenario?Number(hold!.minutes):0
  const invalidHold=target>=0&&hold?.minutes==='invalid'
  const eligible=(r:DrivingRoute)=>!needsRoadReview(r)
  const [retry,setRetry]=useState(0)
  const [departure,setDeparture]=useState(()=>Date.now())
  useEffect(()=>setDeparture(Date.now()),[routes])
  useEffect(()=>{
    const c=new AbortController()
    setError('');setResult(null)
    const valid=(v:string,min:number,max:number)=>v.trim()!==''&&Number.isInteger(Number(v))&&Number(v)>=min&&Number(v)<=max
    if(!valid(limit,30,1440)||!valid(rest,5,1440)||!valid(stop,0,10080)||(deadline!==''&&!valid(deadline,1,43200))){
      setError('Check the hours and minutes in Trip settings.');return
    }
    const payload={crew:Number(crew),limit:Number(limit),rest:Number(rest),deadline:Number(deadline)||43200,beta:deadline?1:0,
      routes:routes.map((r,i)=>({name:'Route '+(i+1),drive:r.drive+r.conditions.weatherMinutes,closed:false,qualifies:false,weather:0,toll:0,chance:0,hold:0,stop:Number(stop)}))}
    const timer=setTimeout(async()=>{
      try{
        const response=await fetch('/api/v1/journeys/compare',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload),signal:c.signal})
        const data=await response.json()
        if(!response.ok)throw Error(typeof data.detail==='string'?data.detail:'Journey estimate unavailable.')
        if(!c.signal.aborted){
          setResult(data as Comparison)
        }
      }catch(e){if(!c.signal.aborted)setError(e instanceof Error?e.message:'Journey service unavailable.')}
    },150)
    return ()=>{clearTimeout(timer);c.abort()}
  },[crew,limit,rest,deadline,stop,routes,select,retry])
  const result=useMemo(()=>{
    if(!base || base.routes.length!==routes.length)return null
    const adjusted=base.routes.map((estimate,i)=>{
      if(i!==target || !scenario)return estimate
      const mean=estimate.mean+holdMinutes
      return {...estimate,mean,late:deadline?Math.max(0,mean-Number(deadline)):0}
    })
    const usable=adjusted.filter((_,i)=>eligible(routes[i]))
    const cost=(r:Estimate)=>r.mean+(deadline?r.late:0)
    const best=Math.min(...usable.map(cost))
    return {routes:adjusted,recommended:usable.filter(r=>cost(r)===best).map(r=>r.name)}
  },[base,routes,target,scenario,holdMinutes,deadline])
  useEffect(()=>{
    if(result?.recommended.length)select(result.routes.findIndex(r=>result.recommended.includes(r.name)))
  },[result,select])
  const route=routes[active], estimate=result?.routes[active]
  const alternatives=base?.routes.filter((_,i)=>i!==target && eligible(routes[i]))
  const other=alternatives?.reduce<Estimate|undefined>((best,r)=>!best||r.mean<best.mean?r:best,undefined)
  const margin=target>=0 && other && base?.routes[target]?other.mean-base.routes[target].mean:null
  const c=route.conditions, evidence=routeEvidence(route,vehicle)
  const truck=route.truckCoverage
  const regional=route.source==='regional'
  const baseline=regional?'Regional road-time estimate':'OSRM car'
  const prediction:Prediction|null=estimate&&!refreshing&&!needsRoadReview(route)&&!route.scenarioExcluded&&!scenario&&!invalidHold?{
    planCreated:departure,baseline,baselineMinutes:route.rawDrive,forecastMinutes:estimate.mean,distanceKm:route.km,
    drivers:Number(crew),drivingLimit:Number(limit),restMinutes:Number(rest),stopMinutes:Number(stop),
    weatherMinutes:c.weatherMinutes,weatherPoints:c.weatherSamples.length,weatherChecked:c.checked
  }:null
  const hasWeather = evidence.weather > 0 || !!c.forecastPartialPoints
  const estimateLabel = scenario || route.scenarioExcluded ? 'Scenario arrival estimate' : !hasWeather ? (Number(stop)>0 || (estimate && estimate.mean>route.drive) ? 'Arrival estimate without weather' : 'Drive-only arrival estimate') : 'Modeled arrival estimate'
  const winnerLabel = scenario || routes.some(r=>r.scenarioExcluded) ? 'Best in this scenario' : deadline?'Best modeled deadline fit':'Fastest modeled route'
  const arrival=estimate?new Intl.DateTimeFormat(undefined,{weekday:'short',hour:'numeric',minute:'2-digit',timeZoneName:'short'}).format(departure+estimate.mean*60000):''
  return <section className="wide-results">
    <h2>Your journey</h2>
    {result&&!result.recommended.length&&<p role="status"><strong>No eligible route among the checked candidates.</strong> A road restriction needs review before departure.</p>}
    {refreshing&&<p role="status">Updating route conditions for these settings.</p>}
    <div aria-live="polite">{estimate?<><strong className="trip-time">{duration(estimate.mean)}</strong>
      <p>{evidence.roadReview?'Estimated arrival if access is confirmed':estimateLabel} around {arrival} · {route.km.toFixed(1)} km</p>
      <p className="model-note">{duration(route.drive)} freight driving · {hasWeather?duration(c.weatherMinutes)+(c.forecastPartialPoints?' partial forecast allowance':' forecast allowance'):'weather allowance unavailable'} · {duration(estimate.mean-route.drive-c.weatherMinutes-Number(stop)-(active===target?holdMinutes:0))} crew rest · {duration(Number(stop))} planned stops
      {active===target&&scenario&&(' · '+duration(holdMinutes)+' assumed hold')}
      {deadline&&(' · '+(estimate.late?duration(estimate.late)+' beyond deadline':'Within deadline'))}</p></>:<p>{error||'Calculating journey time…'}</p>}</div>
    <div className="route-evidence" aria-label="Evidence for this estimate">
      <strong>{evidence.roadReview?'Road restriction needs review':evidence.provisional?'Live conditions unverified':'Planning evidence only · not road clearance'}</strong>
      <dl>
      <div><dt>Weather</dt><dd>{evidence.weather}/{FORECAST_CHECKPOINTS} forecast checkpoints. {evidence.weather<FORECAST_CHECKPOINTS?'No delay allowance where no current data was found.':'Weather delay is modeled.'} {checkDetail(c.forecastStatus,c.forecastDetail)}</dd></div>
      {(!!c.forecastSources?.length||!!c.forecastPartialPoints||!!c.forecastStalePoints)&&<div><dt>Forecast provenance</dt><dd>
        {!!c.forecastPartialPoints&&<p>{c.forecastPartialPoints} checkpoint(s) with partial forecast data. Fresh fallback rain can add modeled delay. Snow and gust coverage may still be missing.</p>}
        {!!c.forecastStalePoints&&<p>{c.forecastStalePoints} stale checkpoint(s), not used for delay.</p>}
        {c.forecastSources?.map((s,i)=><p key={s.provider+i}>{s.provider==='open-meteo'?<a href="https://open-meteo.com/" target="_blank" rel="noreferrer">Open-Meteo</a>:s.provider==='met-norway'?<a href="https://api.met.no/weatherapi/locationforecast/2.0/documentation" target="_blank" rel="noreferrer">MET Norway</a>:s.provider}{s.dataset?' · '+s.dataset:''} · {s.freshness} · retrieved {new Date(s.retrievedAt).toLocaleString()}{s.issuedAt?' · issued '+new Date(s.issuedAt).toLocaleString():''} · expires {new Date(s.expiresAt).toLocaleString()}</p>)}
      </dd></div>}
      <div><dt>Road access</dt><dd>{evidence.roadTotal
        ?`${evidence.roadChecked}/${evidence.roadTotal} mapped road sections checked. Temporary closures are not verified.`
        :'No whole-route access check. Temporary closures are not verified.'} {checkDetail(c.roadAccessStatus,c.roadAccessDetail)}</dd></div>
      <div><dt>Field reports</dt><dd>{c.localClosureReview?<><a href="/local-closures">Local closure desk</a>: {c.localClosureExclusions??0} confirmed active exclusion(s) across this workspace, not a count for this route. Other closures are unknown.</>:!evidence.fieldAvailable?'Verified field-report feed unavailable in this session.':
        c.roadReports?.length?`${c.roadReports.length} verified ${c.roadReports.length===1?'report matches':'reports match'} this route.`:'No verified report matched the checked road geometry.'}</dd></div>
      {!!c.localClosureAlerts?.length&&<div><dt>Local closure reports need review</dt><dd>
        <p>GPS is held for this route. A pending or expired report is not an official closure notice or clearance.</p>
        <ul>{c.localClosureAlerts.map((a,i)=><li key={a.wayId+':'+i}><strong>{a.roadLabel} (Way {a.wayId})</strong> · {a.state==='pending'?'Pending review':'Confirmation expired'} · reported {new Date(a.reportedAt).toLocaleString()}{a.expiresAt?' · expired '+new Date(a.expiresAt).toLocaleString():''}</li>)}</ul>
      </dd></div>}
      <div><dt>Truck clearance</dt><dd>{truck?<>
        <p>Mapped limits: height on {evidence.heightTaggedKm} km, weight on {evidence.weightTaggedKm} km of {route.km.toFixed(1)} km.
          {truck.heightUnknownKm!=null&&truck.weightUnknownKm!=null&&' Unknown: height on '+truck.heightUnknownKm+' km, weight on '+truck.weightUnknownKm+' km.'}</p>
        {(truck.minMappedHeightM!=null||truck.minMappedGrossWeightT!=null)&&<p>Lowest mapped limits: {truck.minMappedHeightM!=null?truck.minMappedHeightM+' m height':'height unavailable'} · {truck.minMappedGrossWeightT!=null?truck.minMappedGrossWeightT+' t gross weight':'gross weight unavailable'}.</p>}
        {!!truck.mappedLowHeightUnknownWayIds?.length&&<p>Low clearance is mapped on {truck.mappedLowHeightUnknownWayIds.length} road section(s), but the exact height is unknown.</p>}
        {!!truck.requiresReviewKm&&<p><strong>{truck.requiresReviewKm} km with conditional restrictions need review.</strong> GPS is held for this route.</p>}
        {truck.source==='offline_osm_snapshot'&&<p>Source: offline OpenStreetMap road snapshot{[...new Set(truck.sourceSnapshots?.map(s=>s.snapshotAt?.slice(0,10)||'date unavailable'))].map(d=>' · '+d).join('')}.</p>}
      </>:'Mapped truck-limit coverage unavailable.'}{(!vehicle.heightM||!vehicle.weightT)&&' Truck height or weight not set.'} Verify clearance independently; missing map tags do not mean unrestricted access.</dd></div></dl>
    </div>
    {error&&<button onClick={()=>setRetry(retry+1)}>Retry estimate</button>}
    {routes.map((r,i)=><button key={i} type="button" className="wide-result" aria-pressed={active===i} onClick={()=>select(i)}>
      <strong>{needsRoadReview(r)?'Check restriction · ':result?.recommended.includes('Route '+(i+1))?winnerLabel+' · ':''}Route {i+1}</strong>
      <span>{result?duration(result.routes[i].mean):r.km.toFixed(1)+' km'}</span>
      {!needsRoadReview(r)&&routeEvidence(r,vehicle).provisional&&<small>Live conditions unverified</small>}</button>)}
    {route.via&&<p>Via {route.via}</p>}
    {route.weatherAlternative&&<p className="model-note">Additional path found by applying forecast slowdowns to sampled roads.</p>}
    <p className="model-note">{route.baselineLabel||baseline+' baseline'} {duration(route.rawDrive)}. {regional?'The regional estimate uses mapped road classes and assumed speeds.':'Freight planning assumes a 60 km/h ceiling and slower travel through bends.'} Actual speeds and traffic may differ.</p>
    <section className="decision-note"><h3>What affects this journey?</h3>
      <dl><dt>Arrival time</dt><dd>{c.weatherSamples.length}/5 forecast checkpoints fully assessed. {c.weatherSamples.length<5?'The ETA excludes weather delays on unchecked sections.':'The weather allowance uses modeled slowdowns.'}</dd>
      <dt>Route selection</dt><dd>{needsRoadReview(route)?'A matched restriction or nearby verified blockage holds this route for review.':routes.length===1?'The routing service returned one candidate.':'Eligible routes are ranked by journey time and your deadline setting.'}</dd>
      {routes.some(r=>r.conditions.weatherSamples.length<5)&&<><dt>Incomplete forecasts</dt><dd>The comparison is provisional. Routes may have different forecast coverage; missing delay can make a route appear quicker.</dd></>}
      <dt>Hazard warnings</dt><dd>Historical records show past exposure, not present conditions. The recent earthquake feed is a separate check. Neither adds minutes to the ETA.</dd></dl></section>
    <div className="history-panel"><h3>Historical exposure along this route</h3>
      {c.history.events.length>0?<p>Areas on this route have recorded {c.history.events.slice(0,3).map(e=>e.kind.toLowerCase()).join(', ')}. Check local advisories before entering affected stretches.</p>:<p>Historical catalogs have limited or no matched reports for these cells.</p>}
      {c.history.rain?<p>Near km {c.history.rain.km}, daily rain reached 10 mm on {c.history.rain.rainy} of {c.history.rain.days} archived days for this calendar month (2015–2025).</p>:<p>Seasonal rain history is unavailable within 35 km of the sampled route.</p>}
      <details><summary>Regional disaster history</summary><p>One-degree cells, sampled at most 5 km apart · {c.history.regionalCoverage}% of samples in the modeled region. Report years indicate regional exposure; a truck delay needs separate evidence.</p>
      <ul>{c.history.events.map(e=><li key={e.kind}>{e.kind} · near km {e.km} · recorded in {e.years} years during {e.start}–{e.end}</li>)}</ul></details>
      {!!c.history.nearbyReports?.length&&<details><summary>Nearby NASA landslide records</summary><ul>{c.history.nearbyReports.map(r=><li key={r.id}><b>{r.date}</b> · {r.title}<br/>Catalog #{r.id} · {r.distance.toFixed(1)} km from the sampled road near km {r.km}</li>)}</ul></details>}
    </div>
    <div className="history-panel"><h3>Live access and earthquake checks</h3>
      <p><b>Road restrictions</b> · {c.mappedRoads==null?'Current OSM access lookup unavailable.':c.mappedRoads.length?'Mapped access requires review on '+c.mappedRoads.join(', '):regional?'No access ban found on the roads checked.':'No matching restriction near the five checkpoints.'}
      {c.liveWaysTotal!==undefined&&` Current access tags checked on ${c.liveWaysChecked} of ${c.liveWaysTotal} mapped road sections.`}</p>
      {!!c.priorRoadRestrictions?.length&&<div><strong>Previously reported access restrictions</strong>
        <p>These roads need a fresh access check before departure.</p>
        <ul>{c.priorRoadRestrictions.map(r=><li key={r.wayId}>{r.label} · OSM way {r.wayId} · last observation {new Date(r.observedAt).toLocaleString()}</li>)}</ul></div>}
      <p>{c.localClosureReview?'This planner checks its own closure desk, not a public closure feed.':c.roadReports==null?'Verified field-report feed unavailable in this session.':c.roadReports.length?'Verified field reports on matching road segments: '+c.roadReports.join(', '):'No current report matched the checked road geometry.'} Check with the road authority for temporary closures.</p></div>
    <p>{c.quakeChecked?(c.quakeAlerts.length?c.quakeAlerts.join(' · '):'No M4.5+ earthquake in the weekly USGS feed within 50 km.'):'Earthquake feed unavailable.'} Road closures and pass opening times are unverified.</p>
    <p className="model-note"><strong>Landslide report model</strong> · {c.landslideChecks?.length?c.landslideChecks.map(s=>Math.round(s.at*100)+'% along route: rainfall exposure percentile '+s.rank).join(' · '):c.landslideCovered?'Rainfall history unavailable for the covered checkpoints.':'No checkpoint in the 12 fitted cells.'} <a href="/project">Training evidence ↗</a></p>
    <details className="trip-details"><summary>Weather and landslide evidence</summary><p>Forecast hours use the crew schedule and a planned stop at the midpoint. Weather slowdowns and hypothetical holds can shift actual passage. Checked {c.checked}.</p>
      <ul>{c.weatherSamples.map(s=><li key={s.at}>{Math.round(s.at*100)}% along route · {s.rain} mm/h precipitation · {s.snow} cm/h snow · gusts {s.gust} km/h · {Math.round(s.factor*100)}% planning allowance for this fifth</li>)}</ul>
      {!!c.forecastPartialSamples?.length&&<><h4>Fresh partial forecasts</h4><ul>{c.forecastPartialSamples.map(s=><li key={s.at}>Near km {Math.round(s.at*route.km)} · {s.rain} mm/h precipitation · {s.snow==null?'snow unavailable':s.snow+' cm/h snow'} · {s.gust==null?'gusts unavailable':s.gust+' km/h gusts'}</li>)}</ul></>}
      {!!c.forecastStaleSamples?.length&&<><h4>Last saved forecasts (not current or used in the estimate)</h4><ul>{c.forecastStaleSamples.map(s=><li key={s.at}>Near km {Math.round(s.at*route.km)} · {s.rain} mm/h precipitation{s.passageAt?' · forecast for '+new Date(s.passageAt).toLocaleString():''}</li>)}</ul></>}
      <p>NASA LHASA archive {c.hazardDate} · {c.coverage}% of route covered{c.peak!==null?' · peak score '+c.peak:''}. Historical exposure only. Local floods, landslides and closures can fall outside these feeds.</p></details>
    <details className="trip-details"><summary>Directions · {route.steps.length} steps</summary><ol>{route.steps.map((s,i)=><li key={i}>{s.text} {s.metres>0&&<small>· {s.metres<1000?s.metres+' m':(s.metres/1000).toFixed(1)+' km'}</small>}</li>)}</ol></details>
    <details className="trip-details"><summary>Trip settings · {crew} {crew==='1'?'driver':'drivers'}</summary>
      <label>Drivers<select value={crew} onChange={e=>setCrew(e.target.value)}><option value="1">1 driver</option><option value="2">2 alternating drivers</option></select></label>
      {([{label:'Driving limit per driver',value:limit,set:setLimit,min:30,max:1440},{label:'Qualifying rest',value:rest,set:setRest,min:5,max:1440},
        {label:'Planned stop time',value:stop,set:setStop,min:0,max:10080},{label:'Optional deadline after departure',value:deadline,set:setDeadline,min:1,max:43200}]).map(f=><DurationField key={f.label} {...f} onChange={f.set}/>)}
    </details>
    <details className="trip-details"><summary>Compare a possible hold{scenario?' · scenario active':''}</summary>
      <p>Add a possible delay to one route. This assumption adds waiting time and gives the crew no rest credit.</p>
      <label>Route with the possible hold<select value={target} onChange={e=>setHold({routes,target:Number(e.target.value),minutes:'0'})}>
        <option value={-1}>No assumed hold</option>
        {routes.map((r,i)=><option key={i} value={i} disabled={!eligible(r)}>Route {i+1}</option>)}</select></label>
      {target>=0&&<><DurationField label="Assumed waiting time" value={hold!.minutes} min={0} max={10080}
        onChange={minutes=>setHold({routes,target,minutes})}/>
        <p aria-live="polite">{margin===null?'A crossover needs another eligible route.':margin<0?
          `Route ${target+1} is already ${duration(-margin)} slower than ${other!.name} before the hold.`:
          margin===0?`Both routes tie before the hold. Any additional wait makes ${other!.name} quicker.`:
          `At ${duration(margin)} of waiting, Route ${target+1} and ${other!.name} tie. A longer wait makes ${other!.name} quicker.`}</p></>}
      {scenario&&<p>The displayed comparison uses your assumption. Clear the hold to record a real departure.</p>}
      {invalidHold&&<p role="alert">Enter the possible wait in hours and minutes to apply it.</p>}
    </details>
    <RecordDeparture prediction={prediction}/>
    <p className="model-note">Departure at search time. Forecast allowances are experimental. Verify truck clearance, current restrictions and mountain pass status before dispatch.</p>
  </section>
}
