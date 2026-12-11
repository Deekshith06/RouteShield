import {useCallback,useEffect,useMemo,useRef,useState} from 'react'

type XY=[number,number]
function offset(a:XY,b:XY):XY {
  return [(b[0]-a[0])*111200*Math.cos((a[1]+b[1])*Math.PI/360),(b[1]-a[1])*111200]
}
type Progress={remaining:XY[];metres:number;position:XY;arrived:boolean}

export default function useJourneyLocation(line:XY[]|undefined){
  const [tracking,setTracking]=useState(false),[status,setStatus]=useState('')
  const [progress,setProgress]=useState<Progress|null>(null)
  const [position,setPosition]=useState<XY|null>(null)
  const watch=useRef<number|null>(null)
  const offRouteFix=useRef<{xy:XY;time:number}|null>(null)
  const cumulative=useMemo(()=>{
    const d=[0]
    if(line)for(let i=1;i<line.length;i++)d.push(d[i-1]+Math.hypot(...offset(line[i-1],line[i])))
    return d
  },[line])
  useEffect(()=>{offRouteFix.current=null;setTracking(false);setStatus('');setProgress(null);setPosition(null)},[line])
  useEffect(()=>{
    if(!tracking||!line)return
    let alive=true,last=-1,time=0
    const total=cumulative[cumulative.length-1]
    function onFix(fix:GeolocationPosition){
      if(!alive||!line)return
      const {longitude,latitude,accuracy}=fix.coords
      offRouteFix.current=null
      if(!Number.isFinite(accuracy)||accuracy>80||Date.now()-fix.timestamp>30000){setStatus('Waiting for a more accurate, recent GPS fix.');return}
      const xy:XY=[longitude,latitude];setPosition(xy)
      let nearest=Infinity,segment=0,along=0,snap:XY=xy
      for(let i=0;i<line.length-1;i++){
        const a=line[i],b=line[i+1]
        const [dx,dy]=offset(a,b),[x,y]=offset(a,xy)
        const t=Math.max(0,Math.min(1,(x*dx+y*dy)/Math.max(.001,dx*dx+dy*dy)))
        const d=cumulative[i]+t*(cumulative[i+1]-cumulative[i])
        if(last>=0&&(d<last-80||d>last+150+55*Math.max(0,fix.timestamp-time)/1000))continue
        const dist=Math.hypot(x-dx*t,y-dy*t)
        if(dist<nearest){nearest=dist;along=d;segment=i;snap=[a[0]+(b[0]-a[0])*t,a[1]+(b[1]-a[1])*t]}
      }
      if(nearest>Math.max(35,accuracy*1.5)){offRouteFix.current={xy,time:fix.timestamp};setStatus('Off the selected route · progress paused.');return}
      if(along<last){setStatus('Following the route');return}
      last=along;time=fix.timestamp
      const arrived=total-along<=25 && Math.hypot(...offset(xy,line[line.length-1]))<=35
      setProgress({position:snap,remaining:arrived?[]:[snap,...line.slice(segment+1)],metres:Math.max(0,total-along),arrived})
      setStatus(arrived?'Arrived at destination':'Following the route')
      if(arrived)setTracking(false)
    }
    const gps=navigator.geolocation
    if(!gps){setStatus('Location is unavailable. Use localhost or HTTPS on a device with location enabled.');setTracking(false);return}
    watch.current=gps.watchPosition(onFix,e=>{
      if(!alive)return
      setStatus(e.code===1?'Location permission denied. Enable it to start navigation.':'GPS unavailable · waiting for a location fix.')
      if(e.code===1)setTracking(false)
    },{enableHighAccuracy:true,timeout:15000,maximumAge:0})
    return ()=>{alive=false;if(watch.current!==null)gps.clearWatch(watch.current);watch.current=null}
  },[tracking,line,cumulative])
  const stop=useCallback(()=>{
    offRouteFix.current=null
    setPosition(null);setProgress(null);setStatus('Journey stopped');setTracking(false)
  },[])
  function toggle(){
    offRouteFix.current=null
    setPosition(null);setProgress(null);setStatus(tracking?'Journey stopped':'Waiting for GPS…');setTracking(!tracking)
  }
  function recentOffRouteFix(){
    const fix=offRouteFix.current
    if(fix&&Date.now()-fix.time<=30000)return fix.xy
    setStatus('Waiting for a recent GPS fix before rerouting.')
    return null
  }
  return {tracking,status,position,progress,toggle,stop,recentOffRouteFix}
}
