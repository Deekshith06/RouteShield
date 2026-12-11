import type {DrivingRoute} from './JourneyResult'

export type TruckProfile = {heightM?:number;weightT?:number}
export const FORECAST_CHECKPOINTS = 5

export function needsRoadReview(route:DrivingRoute) {
  const c=route.conditions
  return !!c.mappedRoads?.length || !!c.priorRoadRestrictions?.length ||
    !!c.localClosureAlerts?.length || (route.truckCoverage?.requiresReviewKm ?? 0)>0 ||
    !!c.roadReports?.some(r=>r.endsWith(' · blocked'))
}

export function routeEvidence(route:DrivingRoute,vehicle:TruckProfile={}) {
  const c=route.conditions
  // Only distinct valid sampled locations can contribute to the coverage count.
  const weather = new Set(c.weatherSamples.map(s=>s.at).filter(at=>[.1,.3,.5,.7,.9].includes(at))).size
  const roadTotal = c.liveWaysTotal ?? 0
  const roadChecked = Math.min(roadTotal, c.liveWaysChecked ?? 0)
  const accessComplete = c.mappedRoads != null && roadTotal>0 && roadChecked===roadTotal
  const fieldAvailable = c.roadReports != null
  const {heightTaggedKm=0,weightTaggedKm=0} = route.truckCoverage ?? {}
  // Distances are rounded in the API; never interpret a rounded zero as complete coverage.
  const completeHeight = route.km>0 && heightTaggedKm>=route.km && !!vehicle.heightM
  const completeWeight = route.km>0 && weightTaggedKm>=route.km && !!vehicle.weightT
  const roadReview = needsRoadReview(route)
  const gaps:string[]=[]
  if(weather<FORECAST_CHECKPOINTS)gaps.push('weather')
  if(!accessComplete)gaps.push('road access')
  if(!fieldAvailable)gaps.push('field reports')
  if(route.truckCoverage?.status==='not_verified'||!completeHeight||!completeWeight)gaps.push('truck clearance')
  return {weather,roadTotal,roadChecked,accessComplete,fieldAvailable,heightTaggedKm,weightTaggedKm,
    completeHeight,completeWeight,roadReview,gaps,provisional:gaps.length>0}
}

// Text, rather than raw provider messages, keeps API details and technical noise out of the UI.
const detailLabels:Record<string,string>={
  offline:'Disabled in this offline session.',
  backoff:'The service is temporarily paused after a failure. Try again shortly.',
  rate_limited:'The data provider is limiting requests. Try again shortly.',
  provider_error:'The data provider did not respond successfully.',
  timeout:'The data request timed out.',
  network_error:'The data provider could not be reached.',
  invalid_response:'The provider response could not be matched to the requested locations.',
  missing_passage_forecast:'Forecast data did not cover all expected passage times.',
  missing_fresh_data:'The provider did not return enough recent observations.',
}
export function checkDetail(status?:string,detail?:string){
  if(detail&&Object.hasOwn(detailLabels,detail))return detailLabels[detail]
  if(status==='offline')return detailLabels.offline
  if(status==='unsupported')return 'Not available for this route.'
  return ''
}

export function canStartNavigation(route:DrivingRoute|undefined, {
  scheduleValid,refreshing,offline,scenario,previewed,acknowledged,
}:{scheduleValid:boolean;refreshing:boolean;offline:boolean;scenario:boolean;previewed:boolean;acknowledged:boolean}) {
  return !!route && scheduleValid && !refreshing && !offline && !scenario && !route.scenarioExcluded &&
    !needsRoadReview(route) && previewed && acknowledged
}
