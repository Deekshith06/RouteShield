import {useEffect,useState} from 'react'
import {ArrowRight,ArrowUpRight,BookOpen,ClipboardCheck,Flag,Map,Mountain,Radio,Route} from 'lucide-react'
import './home.css'

type Capabilities={mode:'full'|'planner'|'demo';fieldReports:boolean;onlineLookups:boolean;localClosureReview?:boolean}
const research = [
  {tag:'Coverage',value:'8 states',detail:'Northeast road network and the Siliguri connector'},
  {tag:'Rainfall evaluation',value:'1,096 days',detail:'Time-held-out Shillong ERA5 data'},
  {tag:'Landslide evaluation',value:'23 reports',detail:'Positive cell-days across 8,772 held-out cell-days'},
]

export default function Home(){
  const [cap,setCap]=useState<Capabilities|null>(null)
  const [failed,setFailed]=useState(false)
  useEffect(()=>{
    const c=new AbortController()
    fetch('/api/v1/capabilities',{signal:c.signal,cache:'no-store'}).then(r=>{
      if(!r.ok)throw Error('Status unavailable')
      return r.json()
    }).then(data=>{if(!c.signal.aborted)setCap(data)}).catch(()=>{if(!c.signal.aborted)setFailed(true)})
    return()=>c.abort()
  },[])
  const workspaces=[
    {name:'Route planner',desc:'Find real road routes, compare crew and rest schedules, and test a closure.',url:'/map',icon:Route,required:false},
    {name:'Research and data',desc:'Inspect the datasets, held-out model results, and what the evidence can support.',url:'/project',icon:BookOpen,required:false},
    {name:'Shillong route desk',desc:'Explore the independent Shillong study and replay historical rainfall cases.',url:'/dispatch',icon:Map,required:false},
    {name:'Network operations',desc:'Compare routes against the imported PostGIS road network and inspect field reports.',url:'/operations',icon:Radio,required:true},
    {name:'Field reporting',desc:'Record a location and incident, queue it locally, and sync to the same server.',url:'/field-report',icon:Flag,required:true},
    {name:'Report review',desc:'Review road-matched reports before they can change routing. A review token is required.',url:'/review',icon:ClipboardCheck,required:true},
    ...(cap?.localClosureReview?[{name:'Road closure desk',desc:'Report, confirm, and resolve local closures with a source and expiry.',url:'/local-closures',icon:ClipboardCheck,required:false}]:[]),
  ]
  return <div className="rs-home"><header className="masthead"><a className="brand" href="/"><span className="brand-icon"><Mountain/></span><span><strong>RouteShield NER</strong><small>NORTHEAST INDIA · CAPSTONE</small></span></a><nav aria-label="Main navigation"><a href="/map">Route planner</a><a href="/project">Research</a></nav></header>
    <main><section className="rs-hero"><div><p className="rs-eyebrow">REGIONAL FREIGHT ATLAS</p><h1>Plan the road<br/>through <em>Northeast India.</em></h1><p className="rs-lede">Compare real road routes, see what changes a delivery decision, and separate historical hazard evidence from current road conditions.</p>
      <div className="rs-actions"><a href="/map">Open route planner <ArrowRight size={17}/></a><a href="/project">Explore the research</a></div>
      <p className="rs-mode" role="status">{failed?'Server status unavailable':cap?.mode==='full'?'Full local project · field reporting enabled':cap?.mode==='demo'?'Offline faculty demo · live providers off':cap?.mode==='planner'?'Standalone planner · local models and roads':'Checking local server…'}</p></div>
      <figure className="rs-atlas"><figcaption><span>01 / CORRIDOR ATLAS</span><span>ASSAM + MEGHALAYA</span></figcaption><img src="/assets/corridor-atlas.svg" alt="Bundled highway network around Guwahati and Shillong"/><div>Regional highway network <span>REFERENCE MAP</span></div></figure></section><div className="rs-evidence" aria-label="Research at a glance">{research.map(m=><div key={m.tag}><small>{m.tag}</small><strong>{m.value}</strong><span>{m.detail}</span></div>)}</div>
      <section className="rs-workspaces" aria-labelledby="workspaces"><h2 id="workspaces">Project workspaces</h2><div className="rs-cards">{workspaces.map(({name,desc,url,icon:Icon,required})=><article key={url}><div className="rs-card-icon"><Icon aria-hidden="true" size={20}/></div><h3>{name}</h3><p>{desc}</p>{!required||cap?.fieldReports?<a href={url}>Open {name.toLowerCase()} <ArrowUpRight size={15}/></a>:<span>Requires Start Full Project</span>}</article>)}</div></section>
      <footer>Academic planning tool. Travel times are modeled; check closures, weather and vehicle clearance independently before dispatch.</footer></main></div>
}
