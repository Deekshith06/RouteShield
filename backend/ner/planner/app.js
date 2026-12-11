const el = id => document.getElementById(id)
const make = (tag, text) => {
  const element = document.createElement(tag)
  if (text !== undefined) element.textContent = text
  return element
}
const form = el('plan')
const query = new URLSearchParams(location.search)
const minutes = n => {
  const rounded = Math.round(n)
  return rounded >= 60 ? Math.floor(rounded / 60) + 'h ' + rounded % 60 + 'm' : rounded + 'm'
}
const blank = { weather: 0, toll: 0, stop: 0, chance: 0, hold: 0, qualifies: false, closed: false }
const example = [
  { ...blank, name: 'Rain corridor', drive: 480, weather: 480 },
  { ...blank, name: 'Inspection corridor', drive: 540, hold: 4320, chance: 20 },
]
const fields = {drive:'Moving time (min)', weather:'Weather hold (min)', toll:'Toll queue (min)',
  stop:'Planned stop (min)', hold:'Inspection duration (min)', chance:'Inspection chance (%)'}
const checks = {qualifies:'Inspection counts as qualifying rest', closed:'Route closed'}
let routes = example
let snapshot = null
const driveParam = name => {
  const value = Number(query.get(name))
  return Number.isInteger(value) && value > 0 && value <= 10080 ? value : null
}
const onlineMap=query.get('from')==='wide'
if (query.get('from') === 'map' || onlineMap) {
  el('map-link').hidden = false
  el('map-link').href = onlineMap ? '/map' : '/dispatch'
  el('map-link').textContent = onlineMap ? 'Delivery map ↗' : 'Shillong map ↗'
  const first = driveParam('fastest'), second = driveParam('detour')
  if (first) {
    routes = [{ ...blank, name:'Fastest path', drive:first }]
    if (onlineMap) routes[0].name='Driving route 1'
    if (second) routes.push({ ...blank, name:onlineMap?'Driving route 2':'Risk-weighted detour', drive:second })
    snapshot = routes.map((route, index) => {
      const key = index === 0 ? 'fastest' : 'detour'
      const read = (suffix, max) => {
        const value = query.get(key + suffix)
        if (value === null || value.trim() === '') return null
        const n = Number(value)
        return Number.isFinite(n) && n >= 0 && n <= max ? n : null
      }
      return {name:route.name, initial_drive_min:route.drive, distance_km:read('_km',100000),
        peak_model_score:read('_risk',1), unscored_edges:read('_unscored',1e8)}
    })
    el('source').textContent = (query.get('corridor') || 'Map snapshot') + ' · initialized from map · editable assumptions'
  }
}
for (const [index, route] of routes.entries()) {
  const card = make('section')
  card.className = 'candidate'
  card.append(make('h2', route.name))
  if (snapshot) {
    const data = snapshot[index]
    const context = [
      data.distance_km === null ? null : data.distance_km + ' km',
      data.peak_model_score === null ? 'Peak hazard score unavailable' : 'Peak model score ' + data.peak_model_score,
      data.unscored_edges === null ? null : data.unscored_edges + ' unscored edges'
    ].filter(Boolean)
    card.append(make('p', context.join(' · ')))
  }
  const grid = make('div')
  grid.className = 'inputs'
  card.append(grid)
  for (const [key, labelText] of Object.entries({...fields, ...checks})) {
    const label = make('label', labelText)
    const input = make('input')
    input.name = index + '-' + key
    if (key in checks) {
      input.type = 'checkbox'
      input.defaultChecked = route[key]
      label.className = 'check'
      label.prepend(input)
      card.append(label)
    } else {
      input.type = 'number'
      input.min = key === 'drive' ? 1 : 0
      input.max = key === 'chance' ? 100 : 10080
      input.step = key === 'chance' ? 'any' : '1'
      input.required = true
      input.defaultValue = route[key]
      label.append(input)
      grid.append(label)
    }
  }
  el('candidates').append(card)
}
const durationInputs = Array.from(form.querySelectorAll('input[type=number]')).filter(input=>
  ['deadline','limit','rest'].includes(input.name)||/-(drive|weather|toll|stop|hold)$/.test(input.name))
function durationValue(text) {
  const clock=text.trim().match(/^(\d+):([0-5]\d)$/)
  const units=text.trim().match(/^(?:(\d+)\s*h(?:ours?|rs?)?)?\s*(?:(\d+)\s*m(?:in(?:ute)?s?)?)?$/i)
  return clock?Number(clock[1])*60+Number(clock[2]):units&&text.trim()?Number(units[1]||0)*60+Number(units[2]||0):NaN
}
for(const input of durationInputs){
  const total=Number(input.defaultValue),low=Number(input.min),high=Number(input.max)
  input.type='text'
  input.defaultValue=Math.floor(total/60)+':'+String(total%60).padStart(2,'0')
  input.value=input.defaultValue
  input.placeholder='2:00 or 2h 15m'
  const caption=input.parentElement.firstChild
  caption.textContent=caption.textContent.replace('(min)','(hours:minutes)')
  input.addEventListener('input',()=>{
    const n=durationValue(input.value)
    input.setCustomValidity(n>=low&&n<=high?'':'Enter a duration like 2:00 or 2h 15m within the allowed range.')
  })
}
form.addEventListener('reset',()=>durationInputs.forEach(input=>input.setCustomValidity('')))
function readForm() {
  const data = new FormData(form)
  for (const input of durationInputs) data.set(input.name,String(durationValue(input.value)))
  const settings = Object.fromEntries(['crew','deadline','limit','rest','beta'].map(k => [k, Number(data.get(k))]))
  return {...settings, routes:routes.map(({name}, i) => ({
    name, ...Object.fromEntries(Object.keys(fields).map(k => [k, Number(data.get(i + '-' + k))])),
    ...Object.fromEntries(Object.keys(checks).map(k => [k, data.has(i + '-' + k)]))
  }))}
}
function show(output, request) {
  const box = el('results')
  box.replaceChildren()
  const winners = output.recommended
  const title = !winners.length ? 'All routes are closed' : winners.length > 1 ?
    'Equal score · ' + winners.join(' and ') : 'Selected route · ' + winners[0]
  box.append(make('h2', title))
  if (winners.length) box.append(make('p', 'Selection uses mean elapsed time plus ' + request.beta +
    ' × mean lateness against a deadline of ' + minutes(request.deadline) + ' after departure.'))
  const table = make('table'), header = table.createTHead().insertRow()
  for (const label of ['Candidate','Mean elapsed','90th percentile','On time','Mean late','Score (min)']) header.append(make('th',label))
  const body = table.createTBody()
  for (const route of output.routes) {
    const row = body.insertRow()
    row.append(make('th',route.name))
    if (route.closed) {
      const cell = row.insertCell()
      cell.colSpan = 5
      cell.textContent = 'Closed · excluded'
    } else {
      for (const value of [minutes(route.mean),minutes(route.p90),(100*route.on_time).toFixed(1)+'%',
        minutes(route.late),route.score.toFixed(1)]) row.insertCell().textContent = value
    }
  }
  const scroll = make('div')
  scroll.className = 'scroll'
  scroll.append(table)
  box.append(scroll)
  for (const route of output.routes.filter(x => !x.closed)) {
    for (const outcome of route.outcomes) {
      const details = make('details')
      details.append(make('summary', route.name + ' · ' + (outcome.inspection ? 'inspection' : 'no inspection') +
        ' · ' + (100*outcome.probability).toFixed(1) + '% · ' + minutes(outcome.elapsed)))
      const list = make('ol')
      for (const event of outcome.timeline) list.append(make('li', minutes(event.start) + ' – ' + minutes(event.end) +
        ' · ' + event.kind + (event.driver ? ' · driver ' + event.driver : '')))
      details.append(list)
      box.append(details)
    }
  }
  const save = make('button','Download scenario and results')
  save.className = 'secondary'
  save.onclick = () => {
    const url = URL.createObjectURL(new Blob([JSON.stringify({schema_version:1, source:el('source').textContent,
      map_snapshot:snapshot, inputs:request, results:output},null,2)],{type:'application/json'}))
    const link = make('a')
    link.href = url
    link.download = 'routeshield-scenario.json'
    link.click()
    setTimeout(() => URL.revokeObjectURL(url),1000)
  }
  box.append(save)
  box.hidden = false
  return title
}
let pending
function invalidate() {
  pending?.abort()
  el('results').hidden = true
  el('compare').disabled = false
  el('status').textContent = 'Settings changed. Compare again to update the results.'
}
async function compare() {
  pending?.abort()
  const controller = new AbortController()
  pending = controller
  const request = readForm()
  el('compare').disabled = true
  el('results').hidden = true
  el('status').textContent = 'Comparing journeys…'
  const timer = setTimeout(() => controller.abort('timeout'),10000)
  try {
    const response = await fetch('/api/v1/journeys/compare',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify(request),signal:controller.signal})
    const data = await response.json()
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Check the scenario settings.')
    if (!controller.signal.aborted) el('status').textContent = show(data, request)
  } catch (error) {
    if (!controller.signal.aborted || controller.signal.reason === 'timeout')
      el('status').textContent = 'Comparison unavailable. Check the planner service and try again. ' + (error.message || '')
  } finally {
    clearTimeout(timer)
    if (pending === controller) el('compare').disabled = false
  }
}
form.addEventListener('input',invalidate)
form.addEventListener('submit',event => {event.preventDefault(); void compare()})
el('reset-scenario').onclick = () => { form.reset(); void compare() }
void compare()
