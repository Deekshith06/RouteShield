// Run with Node 22+ from the project root: node --experimental-strip-types --test backend/tests/route_evidence.test.mjs
import { test } from 'node:test'
import assert from 'node:assert/strict'
import { routeEvidence, canStartNavigation, needsRoadReview, checkDetail } from '../../frontend/src/routeEvidence.ts'

const dryRoute = {
  source:'regional', km:91.74,
  conditions:{mappedRoads:null, liveWaysChecked:0, liveWaysTotal:46, weatherSamples:[],roadReports:null},
  truckCoverage:{heightTaggedKm:0,weightTaggedKm:0}
}
const ready = {scheduleValid:true,refreshing:false,offline:false,scenario:false,previewed:true,acknowledged:true}
const revise = changes => ({...dryRoute,conditions:{...dryRoute.conditions,...changes}})
test('Shillong to Sutnga missing checks are unknown, not road restrictions or clearance',()=>{
  const e=routeEvidence(dryRoute)
  assert.equal(e.roadReview,false)
  assert.equal(e.weather,0)
  assert.equal(e.roadChecked,0)
  assert.equal(e.roadTotal,46)
  assert.deepEqual(e.gaps,['weather','road access','field reports','truck clearance'])
})
test('complete sampled evidence never bypasses preview and acknowledgment',()=>{
  const r={...revise({mappedRoads:[],liveWaysChecked:46,weatherSamples:[.1,.3,.5,.7,.9].map(at=>({at})),roadReports:[]}),truckCoverage:{heightTaggedKm:91.74,weightTaggedKm:91.74}}
  assert.equal(routeEvidence(r,{heightM:4,weightT:20}).provisional,false)
  assert.equal(canStartNavigation(r,{...ready,acknowledged:false}),false)
  assert.equal(canStartNavigation(r,{...ready,previewed:false}),false)
  assert.equal(canStartNavigation(r,ready),true)
})
test('verified, mapped, prior restrictions and scenarios block GPS even after acknowledgment',()=>{
  for(const c of [{mappedRoads:['NH6']},{priorRoadRestrictions:[{wayId:1}]},{roadReports:['landslide · blocked']}]) {
    assert.equal(needsRoadReview(revise(c)),true)
    assert.equal(canStartNavigation(revise(c),ready),false)
  }
  for(const options of [{scenario:true},{offline:true},{refreshing:true},{scheduleValid:false}])assert.equal(canStartNavigation(dryRoute,{...ready,...options}),false)
  assert.equal(canStartNavigation({...dryRoute,scenarioExcluded:true},ready),false)
  assert.equal(canStartNavigation(dryRoute,ready),true)
})
test('partial coverage, duplicate checkpoints and an online-only zero denominator remain unknown',()=>{
  const r=revise({mappedRoads:[],liveWaysChecked:2,weatherSamples:[.1,.1,.5].map(at=>({at})),roadReports:[]})
  const e=routeEvidence(r)
  assert.equal(e.weather,2)
  assert.equal(e.accessComplete,false)
  assert.equal(routeEvidence(revise({mappedRoads:[],liveWaysTotal:0,liveWaysChecked:0})).accessComplete,false)
})
test('provider detail uses safe text and ignores raw or unexpected provider messages',()=>{
  assert.match(checkDetail('unavailable','timeout'),/timed out/)
  assert.match(checkDetail('offline'),/offline/)
  assert.equal(checkDetail('unavailable','unexpected raw provider text'),'')
})
test('pending and recently expired local reports hold GPS without becoming official confirmations',()=>{
  for(const state of ['pending','expired']){
    const r=revise({localClosureReview:true,localClosureAlerts:[{wayId:42,state}]})
    assert.equal(needsRoadReview(r),true)
    assert.equal(canStartNavigation(r,ready),false)
    assert.equal(routeEvidence(r).fieldAvailable,false)
  }
  assert.equal(needsRoadReview(revise({localClosureReview:true,localClosureExclusions:1,localClosureAlerts:[]})),false)
})
test('conditional truck restrictions hold GPS and a complete map snapshot is still not clearance',()=>{
  const r={...dryRoute,truckCoverage:{requiresReviewKm:0.2,heightTaggedKm:91.74,weightTaggedKm:91.74,status:'not_verified'}}
  assert.equal(canStartNavigation(r,ready),false)
  assert.ok(routeEvidence(r,{heightM:4,weightT:20}).gaps.includes('truck clearance'))
})
test('partial or stale fallback does not inflate complete weather checkpoint evidence',()=>{
  const r=revise({forecastPartialPoints:3,forecastStalePoints:2,weatherSamples:[]})
  assert.equal(routeEvidence(r).weather,0)
  assert.ok(routeEvidence(r).gaps.includes('weather'))
})
