import Dexie, { type EntityTable } from 'dexie'

export type Baseline = 'OSRM car' | 'Regional road-time estimate'
export type Prediction = {
  planCreated: number
  baseline: Baseline
  baselineMinutes: number
  forecastMinutes: number
  distanceKm: number
  drivers: number
  drivingLimit: number
  restMinutes: number
  stopMinutes: number
  weatherMinutes: number
  weatherPoints: number
  weatherChecked: string
}

export type TripRecord = Prediction & {
  id: number
  departed: number
  state: 'underway' | 'finished'
  arrived?: number
  followedPlan?: boolean
}

class EvidenceDB extends Dexie {
  trips!: EntityTable<TripRecord, 'id'>
  constructor() {
    super('routeshield-voluntary-trips')
    this.version(1).stores({trips: '++id, state, departed'})
  }
}

const evidenceDB = new EvidenceDB()
export const tripTable = evidenceDB.trips

export async function startTrip(prediction: Prediction) {
  if (![prediction.forecastMinutes, prediction.baselineMinutes].every(n => Number.isFinite(n) && n > 0)) {
    throw new Error('Both estimates must be available to record a departure.')
  }
  return evidenceDB.transaction('rw', tripTable, async () => {
    if (await tripTable.where('state').equals('underway').count()) {
      throw new Error('Finish the open trip in Trip records before recording another departure.')
    }
    return tripTable.add({...prediction, departed: Date.now(), state: 'underway'})
  })
}

export async function finishTrip(id: number, arrived: number, followedPlan: boolean) {
  return evidenceDB.transaction('rw', tripTable, async () => {
    const trip = await tripTable.get(id)
    if (!trip || trip.state !== 'underway') throw new Error('This trip is no longer open.')
    if (!Number.isFinite(arrived) || arrived <= trip.departed || arrived > Date.now()) {
      throw new Error('Enter an actual arrival after departure and no later than now.')
    }
    await tripTable.update(id, {arrived, followedPlan, state:'finished'})
  })
}

export function actualMinutes(trip: TripRecord) {
  return trip.arrived !== undefined ? (trip.arrived - trip.departed) / 60000 : null
}

export function pairedErrors(records: TripRecord[], baseline: Baseline) {
  const pairs = records.filter(t => t.baseline === baseline && t.state === 'finished' && t.followedPlan && t.arrived !== undefined)
  if (!pairs.length) return null
  let forecastError = 0, baselineError = 0
  for (const trip of pairs) {
    const actual = actualMinutes(trip)!
    forecastError += Math.abs(actual - trip.forecastMinutes)
    baselineError += Math.abs(actual - trip.baselineMinutes)
  }
  return {count: pairs.length, forecast: forecastError / pairs.length, baseline: baselineError / pairs.length}
}

export function exportTripCsv(records: TripRecord[]) {
  const fields = ['trip_id','status','plan_created_utc','departed_utc','arrived_utc','followed_route','distance_km','baseline_source','baseline_min','routeshield_min',
    'actual_min','baseline_absolute_error_min','routeshield_absolute_error_min','drivers','driving_limit_min','rest_min',
    'planned_stops_min','weather_allowance_min','forecast_checkpoints','weather_checked']
  const rows = records.map(t => {
    const actual = actualMinutes(t)
    const comparable = actual !== null && t.followedPlan
    return [t.id,t.state,new Date(t.planCreated).toISOString(),new Date(t.departed).toISOString(),t.arrived !== undefined ? new Date(t.arrived).toISOString() : '',
      t.followedPlan ?? '',t.distanceKm,t.baseline,t.baselineMinutes,t.forecastMinutes,actual?.toFixed(2) ?? '',
      comparable ? Math.abs(actual - t.baselineMinutes).toFixed(2) : '',comparable ? Math.abs(actual - t.forecastMinutes).toFixed(2) : '',
      t.drivers,t.drivingLimit,t.restMinutes,t.stopMinutes,t.weatherMinutes,t.weatherPoints,t.weatherChecked]
  })
  return [fields,...rows].map(row => row.map(value => '"' + String(value).replaceAll('"','""') + '"').join(',')).join('\r\n') + '\r\n'
}
