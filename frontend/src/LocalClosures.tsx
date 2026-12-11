import {useEffect,useState,type FormEvent} from 'react'
import {ClipboardCheck} from 'lucide-react'
import './home.css'
import './local-closures.css'

type Report={id:number;wayId:number;roadLabel:string;note:string;source:string;reportSource?:string;resolvedAt?:string|null;state:'pending'|'confirmed'|'expired'|'resolved';reportedAt:string;reviewedAt:string|null;expiresAt:string|null}
type Action={action:'report';wayId:number;note:string;source:string}|{action:'confirm';id:number;hours:number;source:string}|{action:'resolve';id:number}
const endpoint='/api/v1/local-closures'
const labels={pending:'Pending review',confirmed:'Confirmed locally',expired:'Expired',resolved:'Resolved'}
const time=(iso:string)=>new Date(iso).toLocaleString()

export default function LocalClosures(){
  const [reports,setReports]=useState<Report[]>([])
  const [token,setToken]=useState('')
  const [version,refresh]=useState(0)
  const [loading,setLoading]=useState(true),[busy,setBusy]=useState(false)
  const [error,setError]=useState(''),[status,setStatus]=useState('')
  useEffect(()=>{
    const c=new AbortController()
    setLoading(true);setToken('')
    void fetch(endpoint,{cache:'no-store',signal:c.signal}).then(async response=>{
      if(!response.ok)throw Error('Local closure review is unavailable. Start the standalone planner and try again.')
      const data=await response.json()
      if(!Array.isArray(data.reports)||typeof data.writeToken!=='string')throw Error('The local server returned an unexpected response.')
      if(!c.signal.aborted){setReports(data.reports);setToken(data.writeToken)}
    }).catch(e=>{if(!c.signal.aborted)setError(e instanceof Error?e.message:'The local closure desk could not load.')})
      .finally(()=>{if(!c.signal.aborted)setLoading(false)})
    return()=>c.abort()
  },[version])
  async function send(action:Action){
    if(busy||!token)return false
    setBusy(true);setStatus('');setError('')
    try{
      const result=await fetch(endpoint,{method:'POST',headers:{'Content-Type':'application/json','X-RouteShield-Local-Token':token},body:JSON.stringify(action)})
      const data=await result.json().catch(()=>null)
      if(!result.ok||!data?.report)throw Error(typeof data?.detail==='string'?data.detail:typeof data?.error==='string'?data.error:'The report was not updated. Refresh and try again.')
      setStatus(action.action==='report'?'Report saved as pending. Routing has not changed.':action.action==='confirm'?'Confirmed locally. Recalculate your route to apply the exclusion.':'Report resolved locally. Recalculate your route to use the current exclusions.')
      refresh(v=>v+1)
      return true
    }catch(e){setError(e instanceof Error?e.message:'The update failed.');return false}
    finally{setBusy(false)}
  }
  async function report(e:FormEvent<HTMLFormElement>){
    e.preventDefault()
    const form=e.currentTarget,f=new FormData(form)
    if(await send({action:'report',wayId:Number(f.get('wayId')),note:String(f.get('note')).trim(),source:String(f.get('source')).trim()}))form.reset()
  }
  const disabled=busy||loading||!token
  return <div className="rs-home"><header className="masthead"><a className="brand" href="/"><ClipboardCheck/> RouteShield NER</a><nav aria-label="Closure desk navigation"><a href="/map">Route planner</a><a href="/project">Research</a></nav></header>
    <main className="rs-review closure-desk"><section className="desk-top"><small className="desk-tag">ROUTE ATLAS / LOCAL OPERATIONS</small><h1>Road closure desk</h1><p>Record a restriction and confirm it only after checking the road and source. Confirmed reports temporarily exclude the recorded road from this workspace’s routing. A pending report never changes routing.</p><p>This is a local reviewer record, not an official road notice or clearance. Unreported roads are not verified open.</p></section>
      <form onSubmit={report}><fieldset disabled={disabled} className="desk-form"><legend>Submit a closure for review</legend><div className="desk-fields"><label>Road way ID<input name="wayId" type="number" min={1} step={1} required defaultValue={new URLSearchParams(window.location.search).get('wayId')??''}/></label><label>Report source<input name="source" required minLength={3} maxLength={180} placeholder="Where did you get the information?"/></label></div>
        <small>Use a road way ID from the planner’s directions or closure selector.</small><label>What was reported?<textarea name="note" required minLength={3} rows={3} maxLength={500}/></label><div><button type="submit">Save pending report</button></div></fieldset></form>
      <section className="desk-list" aria-labelledby="closure-records"><div className="desk-nav"><h2 id="closure-records">Closure records</h2><button type="button" disabled={busy||loading} onClick={()=>{setError('');refresh(v=>v+1)}}>Refresh</button></div>
      {loading&&<p role="status">Loading closure records…</p>}{status&&<p role="status">{status}</p>}{error&&<p role="alert">{error}</p>}
      {!loading&&!error&&!reports.length&&<p>No closure records. This does not establish that any road is open.</p>}
      {reports.map(r=><article key={r.id}><span className="desk-state">{labels[r.state]}</span><h3>{r.roadLabel} · Way {r.wayId}</h3><p>{r.note}</p>
        <p>Report source: {r.reportSource??r.source}{r.reviewedAt?' · Confirmation source: '+r.source:''} · Reported {time(r.reportedAt)}{r.reviewedAt?' · Reviewed '+time(r.reviewedAt):''}{r.expiresAt?' · Exclusion expiry '+time(r.expiresAt):''}{r.resolvedAt?' · Resolved '+time(r.resolvedAt):''}</p>
        {(r.state==='pending'||r.state==='expired')&&<form onSubmit={e=>{e.preventDefault();const data=new FormData(e.currentTarget);void send({action:'confirm',id:r.id,hours:Number(data.get('hours')),source:String(data.get('source')).trim()})}}>
          <fieldset disabled={disabled} className="desk-actions"><legend>{r.state==='expired'?'Reconfirm only after checking a current source':'Confirm this closure locally'}</legend><label>Confirmation source<input name="source" required minLength={3} maxLength={180}/></label><label>Exclude for (hours)<input name="hours" type="number" defaultValue={12} min={1} max={72} step={1} required/></label><button type="submit">Confirm closure</button></fieldset></form>}
        {(r.state==='pending'||r.state==='confirmed')&&<button type="button" disabled={disabled} onClick={()=>{if(window.confirm('Resolve this record locally? It will no longer be active in this log. Resolution does not establish that the road is safely open.'))void send({action:'resolve',id:r.id})}}>Resolve record</button>}
      </article>)}</section>
    </main></div>
}
