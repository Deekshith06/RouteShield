import {useEffect,useState} from 'react'

function display(value:string){
  if(!value || !Number.isFinite(Number(value)))return ''
  const n=Number(value)
  return Math.floor(n/60)+':'+String(n%60).padStart(2,'0')
}
export default function DurationField({label,value,min,max,onChange}:{label:string;value:string;min:number;max:number;onChange:(value:string)=>void}){
  const [draft,setDraft]=useState(()=>display(value))
  const [focused,setFocused]=useState(false)
  useEffect(()=>{if(!focused && value!=='invalid')setDraft(display(value))},[value,focused])
  function edit(text:string){
    setDraft(text)
    if(!text.trim()){onChange('');return}
    const clock=text.trim().match(/^(\d+):([0-5]\d)$/)
    const units=text.trim().match(/^(?:(\d+)\s*h(?:ours?|rs?)?)?\s*(?:(\d+)\s*m(?:in(?:ute)?s?)?)?$/i)
    const n=clock?+clock[1]*60+(+clock[2]):units?Number(units[1]||0)*60+Number(units[2]||0):NaN
    onChange(Number.isInteger(n)&&n>=min&&n<=max?String(n):'invalid')
  }
  return <label>{label}<input type="text" value={draft} aria-invalid={value==='invalid'} placeholder="2:00 or 2h 15m"
    onFocus={()=>setFocused(true)} onBlur={()=>setFocused(false)} onChange={e=>edit(e.target.value)}/><small>Hours:minutes · {display(String(min))}–{display(String(max))}</small></label>
}
