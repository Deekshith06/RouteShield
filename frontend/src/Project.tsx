import {useEffect,useState} from 'react'
import {ArrowUpRight,Mountain} from 'lucide-react'
import './dispatch.css'

type Study={train_days:number;test_days:number;test_events:number;brier:number;baseline_brier:number;
  landslide:{train:number;test:number;train_reports:number;test_reports:number;brier:number;seasonal_brier:number;yearly:Record<string,number>};
  experiment:{corridor_days:number;exposure_fallback_corridors:number;methods:Record<string,{elapsed:number;late:number;on_time:number}>}}
export default function Project(){
  const [study,setStudy]=useState<Study|null>(null),[failed,fail]=useState(false)
  useEffect(()=>{const c=new AbortController();fetch('/api/v1/research',{signal:c.signal}).then(r=>{
    if(!r.ok)throw Error();return r.json()}).then(setStudy).catch(()=>{if(!c.signal.aborted)fail(true)});return ()=>c.abort()},[])
  return <div className="dispatch project"><header className="masthead"><a className="brand" href="/"><span className="brand-icon"><Mountain/></span><strong>RouteShield NER</strong></a><a href="/map">Open workspace ↗</a></header>
  <main><section className="project-hero"><div><small>ROUTESHIELD · RESEARCH</small><h1>Rainfall and<br/>landslide reports.</h1>
  <p>Explore the public records behind the route warnings and see how the models performed on later years.</p>
  <a className="project-cta" href="/map">Open route planner <ArrowUpRight size={17}/></a></div>
  <figure className="record-figure"><figcaption>Days with a cataloged landslide, summed across 12 grid cells</figcaption>
    {study&&<div className="record-chart">{Object.entries(study.landslide.yearly).map(([year,count])=><div key={year}>
      <b>{count}</b><span style={{height:(105*count/Math.max(1,...Object.values(study.landslide.yearly)))+'px',background:year>='2015'?'#e1b967':'#78c9ae'}}/><small>{year.slice(2)}</small></div>)}</div>}
    <small>2007–2014 training · 2015–2016 held-out evaluation</small></figure></section>
  {study&&<section className="study evidence-study"><h2>Was a landslide reported in the grid cell?</h2>
    <p>NASA catalog dates and coordinates were matched to preceding ERA5 rainfall. A zero means no catalog entry for that cell-day. Catalog reporting is incomplete.</p>
    <div className="evidence-counts"><div><strong>{study.landslide.train.toLocaleString()}</strong>training cell-days · {study.landslide.train_reports} positive</div>
    <div><strong>{study.landslide.test.toLocaleString()}</strong>held-out cell-days · {study.landslide.test_reports} positive</div></div>
    <p>Brier score {study.landslide.brier.toFixed(7)} · monthly-frequency baseline {study.landslide.seasonal_brier.toFixed(7)}. The difference is small. Performance on new locations and actual closure durations remains unmeasured.</p>
    <a href="https://data.nasa.gov/dataset/global-landslide-catalog-export">NASA landslide catalog ↗</a> · <a href="/assets/observed-training.zip" download>Download records and evaluation splits ↓</a>
  </section>}
  <section className="project-columns"><article><small>ROAD NETWORK</small><h2>Regional freight routes</h2><p>The main map searches downloaded roads across Northeast India and the Siliguri connector. Enter truck dimensions to apply available mapped limits. The planner can exclude a restricted road and search for a detour. The separate Shillong study uses twelve fixed trips.</p><a href="https://download.geofabrik.de/asia/india/north-eastern-zone.html">Regional OpenStreetMap data ↗</a></article>
  <article><small>02 / HAZARD</small><h2>Exposure along a route</h2><p>Each road segment samples the NASA raster at its midpoint. Valid hazard scores are multiplied by segment length. The workspace reports the resulting score-km and coverage.</p><a href="https://github.com/nasa/LHASA">NASA LHASA methodology ↗</a></article>
  <article><small>FIELD EVALUATION</small><h2>Time on the road</h2><p>The route planner records a departure estimate on request. After arrival, enter the observed time on the same device. Completed trips on the planned route contribute paired errors in minutes, grouped by their baseline.</p><a href="/map#trip-records">Open local trip records ↗</a></article></section>
  <section className="study"><small>RESEARCH RESULTS</small><h2>Rainfall model and route decisions</h2>
  {study?<><p>Logistic regression estimates the chance of ≥10 mm precipitation at the Shillong ERA5 grid cell using seasonality and the preceding seven days. Training used {study.train_days.toLocaleString()} days through 2022. The chronological test covers {study.test_days.toLocaleString()} days in 2023–2025, including {study.test_events} threshold events.</p>
  <p><strong>{study.brier.toFixed(4)} model Brier score</strong> · {study.baseline_brier.toFixed(4)} for training-period monthly event frequencies. Lower scores indicate better probability predictions.</p>
  <div className="dispatch-table"><table><caption>Scenario evaluation · {study.experiment.corridor_days.toLocaleString()} corridor-days</caption><thead><tr><th>Route selector</th><th>Mean elapsed</th><th>Mean lateness</th><th>On time</th></tr></thead>
  <tbody>{Object.entries(study.experiment.methods).map(([k,v])=><tr key={k}><th>{k}</th><td>{v.elapsed.toFixed(2)} min</td><td>{v.late.toFixed(2)} min</td><td>{(100*v.on_time).toFixed(1)}%</td></tr>)}</tbody></table></div>
  <p>Each selector faces the same held-out wet/dry days. The scenario gives Route A a 15-minute wet-day hold and Route B a 5% chance of a 120-minute inspection. The deadline is 30 minutes. Reported times average over the assumed inspections. Field ETA accuracy requires observed trips.</p>
  <p>The exposure baseline uses the upper bound on {study.experiment.exposure_fallback_corridors} corridors with incomplete coverage. Each missing segment receives the maximum score of one for that calculation. All twelve trips share a regional weather series.</p>
  <a href="https://open-meteo.com/en/docs/historical-weather-api">ERA5 via Open-Meteo · weather data source ↗</a></>:<p role="status">{failed?'Research results could not load. Reload to retry.':'Loading research results…'}</p>}</section></main></div>
}
