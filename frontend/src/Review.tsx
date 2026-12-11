import {useEffect,useState} from 'react'
import {ClipboardCheck} from 'lucide-react'
import './home.css'

type Report={id:string;incident_type:string;severity:number;passability:string;verified:boolean;matched:boolean;needs_road_review:boolean}
type Feature={geometry:{coordinates:[number,number]};properties:Report}

export default function Review(){
  const [token,setToken]=useState(''),[reports,setReports]=useState<Feature[]>([])
  const [version,setVersion]=useState(0),[busy,setBusy]=useState(false),[loading,setLoading]=useState(true)
  const [error,setError]=useState(''),[notice,setNotice]=useState('')
  const [loadError,setLoadError]=useState('')
  useEffect(()=>{
    const c=new AbortController();setLoading(true);setLoadError('')
    fetch('/api/v1/incidents',{signal:c.signal,cache:'no-store'}).then(r=>{
      if(!r.ok)throw Error('Reports could not load. Start the full local project and try again.')
      return r.json()
    }).then(data=>{if(!c.signal.aborted){if(!Array.isArray(data.features))throw Error('Unexpected reports response.');setReports(data.features)}})
      .catch(e=>{if(!c.signal.aborted)setLoadError(e instanceof Error?e.message:'Reports unavailable.')})
      .finally(()=>{if(!c.signal.aborted)setLoading(false)})
    return()=>c.abort()
  },[version])
  async function act(report:Report,action:'verify'|'resolve'){
    if(!token.trim()||busy)return
    setBusy(true);setError('');setNotice('')
    try{
      const response=await fetch('/api/v1/incidents/'+encodeURIComponent(report.id),{method:'PATCH',headers:{'Content-Type':'application/json','X-Review-Token':token.trim()},body:JSON.stringify({action})})
      if(response.status===403)throw Error('The local review token was rejected.')
      if(!response.ok)throw Error('Could not update the report. Refresh the list and check the server.')
      const receipt=await response.json()
      if(action==='verify'&&!receipt.verified)throw Error('This report did not meet the road-match requirements for verification.')
      setNotice(action==='verify'?'Road report verified. The routing service will recheck affected routes.':'Report resolved and removed from active reports.')
      setVersion(v=>v+1)
    }catch(e){setError(e instanceof Error?e.message:'Update failed.')}
    finally{setBusy(false)}
  }
  return <div className="rs-home"><header className="masthead"><a className="brand" href="/"><ClipboardCheck/> RouteShield NER</a><nav aria-label="Review navigation"><a href="/field-report">Field reports</a><a href="/operations">Operations</a></nav></header><main className="rs-review">
    <div><h1>Review road reports</h1><p>Only verify an incident after confirming its evidence and location. Reports without a unique road match cannot change routing.</p></div>
    <fieldset><legend>Local reviewer</legend><label>Review token<input type="password" autoComplete="off" spellCheck={false} value={token} onChange={e=>setToken(e.target.value)}/></label><button type="button" onClick={()=>setVersion(v=>v+1)}>Refresh reports</button></fieldset>
    {loading&&<p role="status">Loading reports…</p>}{loadError&&<p role="alert">{loadError}</p>}{error&&<p role="alert">{error}</p>}{notice&&<p role="status">{notice}</p>}
    {!loading&&!loadError&&!reports.length&&<p>No active field reports. Use Field reports to submit one.</p>}
    {!loadError&&reports.map(({geometry,properties:r})=><article key={r.id}><h2>{r.incident_type.replaceAll('_',' ')}</h2><p>Severity {r.severity}/5 · {r.passability.replaceAll('_',' ')} · {geometry.coordinates[1].toFixed(5)}, {geometry.coordinates[0].toFixed(5)}</p>
      <p>{r.verified?'Verified on record':r.needs_road_review?'Needs a unique road match':'Pending review'}</p><div>
        <button type="button" disabled={busy||!token.trim()||r.needs_road_review||!r.matched} onClick={()=>void act(r,'verify')}>{r.verified?'Renew verification':'Verify report'}</button>
        <button type="button" disabled={busy||!token.trim()} onClick={()=>{if(window.confirm('Resolve this report and remove it from active routing?'))void act(r,'resolve')}}>Resolve report</button>
      </div></article>)}
  </main></div>
}
