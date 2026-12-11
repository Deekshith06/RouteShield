import { useEffect, useState } from 'react'
import { liveQuery } from 'dexie'
import { actualMinutes, exportTripCsv, finishTrip, pairedErrors, startTrip, tripTable, type Baseline, type Prediction, type TripRecord } from './tripEvidence'
import './trip-ledger.css'

function errorText(error: unknown) {
  return error instanceof Error ? error.message : 'Browser storage is unavailable.'
}

function time(value: number) {
  return new Date(value).toLocaleString(undefined, {dateStyle:'medium',timeStyle:'short'})
}

function localInput(value: number) {
  const date = new Date(value)
  return new Date(value - date.getTimezoneOffset() * 60000).toISOString().slice(0,19)
}

export function RecordDeparture({prediction}: {prediction: Prediction | null}) {
  const [status, setStatus] = useState('')
  const [saving, setSaving] = useState(false)
  async function save() {
    if (!prediction || saving) return
    setSaving(true)
    try {
      const id = await startTrip(prediction)
      setStatus('Trip ' + id + ' started. Open Trip records on this browser to enter the actual arrival.')
    } catch (error) { setStatus(errorText(error)) }
    finally { setSaving(false) }
  }
  return <details className="trip-details evidence-entry"><summary>Record an actual trip</summary>
    <p>At departure, save both time estimates for the selected route. Use this with the driver's agreement. This browser stores times, distance and planning settings. Names, addresses and GPS traces are excluded.</p>
    <button type="button" disabled={!prediction || saving} onClick={save}>Record departure now</button>
    {status && <p role="status">{status} <a href="#trip-records">Trip records</a></p>}
  </details>
}

function FinishRecord({trip}: {trip: TripRecord}) {
  const [arrival,setArrival] = useState('')
  const [followed,setFollowed] = useState('')
  const [error,setError] = useState('')
  const [pending,setPending] = useState(false)
  return <form onSubmit={async event => {
    event.preventDefault()
    if (pending || !followed) return
    setPending(true);setError('')
    try { await finishTrip(trip.id, new Date(arrival).getTime(), followed === 'yes') }
    catch (failure) { setError(errorText(failure)) }
    finally { setPending(false) }
  }}>
    <label>Actual arrival in local time<input type="datetime-local" step="1" required value={arrival}
      min={localInput(trip.departed)} onChange={e => setArrival(e.target.value)}/></label>
    <button type="button" onClick={() => setArrival(localInput(Date.now()))}>Use current time</button>
    <label>Did the driver follow the saved route?<select required value={followed} onChange={e => setFollowed(e.target.value)}>
      <option value="">Choose an answer</option><option value="yes">Yes</option><option value="no">No or unknown</option></select></label>
    <button type="submit" disabled={pending}>Save actual arrival</button>
    {error && <p role="alert">{error}</p>}
  </form>
}

function SavedRecord({trip}: {trip: TripRecord}) {
  const [confirm, setConfirm] = useState(false)
  const [error, setError] = useState('')
  const actual = actualMinutes(trip)
  return <details className="field-record" open={trip.state === 'underway' || undefined}>
    <summary>Trip {trip.id} · {trip.state === 'underway' ? 'Underway' : 'Finished'} · {time(trip.departed)}</summary>
    <p>{trip.distanceKm.toFixed(1)} km · {trip.baseline} {trip.baselineMinutes} min · RouteShield {trip.forecastMinutes} min</p>
    {trip.state === 'underway' ? <FinishRecord trip={trip}/> : <p>Actual journey {actual?.toFixed(1)} min · Arrived {time(trip.arrived!)}.
      {trip.followedPlan ? ' Included in paired errors.' : ' Route changed or unknown. Excluded from paired errors.'}</p>}
    {confirm ? <><span>Delete this trip from this browser?</span>
      <button type="button" onClick={async () => {
        try { await tripTable.delete(trip.id) } catch(failure) { setError(errorText(failure)) }
      }}>Delete trip</button><button type="button" onClick={() => setConfirm(false)}>Keep trip</button></>
      : <button type="button" onClick={() => setConfirm(true)}>Remove record</button>}
    {error && <p role="alert">{error}</p>}
  </details>
}

export default function TripLedger() {
  const [records,setRecords] = useState<TripRecord[] | null>(null)
  const [error,setError] = useState('')
  useEffect(() => {
    const subscription = liveQuery(() => tripTable.orderBy('departed').reverse().toArray()).subscribe({
      next: setRecords, error: e => setError(errorText(e))
    })
    return () => subscription.unsubscribe()
  }, [])
  function download() {
    if (!records?.length) return
    const url = URL.createObjectURL(new Blob([exportTripCsv(records)], {type:'text/csv;charset=utf-8'}))
    const anchor = document.createElement('a')
    anchor.href = url; anchor.download = 'routeshield-observed-trips.csv'
    document.body.appendChild(anchor); anchor.click(); anchor.remove()
    window.setTimeout(() => URL.revokeObjectURL(url), 30000)
  }
  return <details id="trip-records" className="wide-results trip-details evidence-entry">
    <summary>Trip records{records?.length ? ' · ' + records.length : ''}</summary>
    {error ? <p role="alert">Trip records unavailable. {error}</p> : !records ? <p>Opening local records…</p> : !records.length
      ? <p>At departure, use “Record an actual trip” in the journey results. Return here to enter the arrival on the same browser.</p>
      : <><button type="button" onClick={download}>Export trip CSV</button>
        {(['OSRM car','Regional road-time estimate'] as Baseline[]).map(baseline => {
          const summary = pairedErrors(records, baseline)
          return summary && <p key={baseline}><strong>Mean absolute error · {summary.count} {summary.count === 1 ? 'trip' : 'trips'}</strong><br/>
            RouteShield {summary.forecast.toFixed(1)} min · {baseline} {summary.baseline.toFixed(1)} min</p>
        })}
        {records.map(trip => <SavedRecord key={trip.id} trip={trip}/>)}</>}
  </details>
}
