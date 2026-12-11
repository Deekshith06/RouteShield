import { StrictMode, useEffect } from 'react'
import { createRoot } from 'react-dom/client'
import { registerSW } from 'virtual:pwa-register'
import '@fontsource/inter/latin-400.css'
import '@fontsource/inter/latin-500.css'
import '@fontsource/inter/latin-600.css'
import '@fontsource/inter/latin-700.css'
import '@fontsource/jetbrains-mono/latin-500.css'
import 'maplibre-gl/dist/maplibre-gl.css'
import './styles.css'
import Dashboard from './Dashboard'
import Dispatch from './Dispatch'
import Project from './Project'
import WideMap from './WideMap'
import FieldReporterPWA from './FieldReporterPWA'
import Home from './Home'
import Review from './Review'
import LocalClosures from './LocalClosures'
import { startForegroundSync } from './db'

const path = location.pathname.replace(/\/$/, '')
const dispatch = ['', '/dispatch','/project','/map'].includes(path)
if (!dispatch) registerSW({ immediate: true, onRegisterError: console.warn })

function App() {
  useEffect(() => { if (!dispatch) return startForegroundSync() }, [])
  if(path==='')return <Home/>
  if(path==='/map')return <WideMap/>
  if(path==='/project')return <Project/>
  if(path==='/dispatch')return <Dispatch/>
  if(path==='/field-report')return <FieldReporterPWA/>
  if(path==='/review')return <Review/>
  if(path==='/local-closures')return <LocalClosures/>
  if(path==='/operations')return <Dashboard/>
  return <main className="rs-review"><h1>Page not found</h1><a href="/">Return to RouteShield</a></main>
}

createRoot(document.getElementById('root')!).render(<StrictMode><App/></StrictMode>)
