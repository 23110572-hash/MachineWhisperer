import { createContext, useCallback, useContext, useEffect, useRef, useState, type ReactNode } from 'react'
import { API_BASE, WS_URL, getJSON, isNum } from './api'

const round = (v: any) => (isNum(v) ? Math.round(v) : null)
const keep = (v: any) => (isNum(v) ? v : null)

const MAX_POINTS = 180

// null where a real sensor did not report, so the chart shows a gap instead of a false zero
export type Point = {
  t: number; vibration: number | null; pressure: number | null; voltage: number | null; rpm: number | null
  oil: number | null; discharge: number | null; current: number | null; health: number | null
}

type Live = {
  pkt: any | null
  series: Point[]
  connected: boolean
  everConnected: boolean
  config: any | null
  cases: any[]
  outbox: any[]
  refresh: () => void
}

const LiveContext = createContext<Live | null>(null)

// One WebSocket for the whole app, so every page shows the same live packet and the
// chart history survives switching pages.
export function LiveProvider({ children }: { children: ReactNode }) {
  const [pkt, setPkt] = useState<any>(null)
  const [series, setSeries] = useState<Point[]>([])
  const [connected, setConnected] = useState(false)
  const [everConnected, setEverConnected] = useState(false)
  const [config, setConfig] = useState<any>(null)
  const [cases, setCases] = useState<any[]>([])
  const [outbox, setOutbox] = useState<any[]>([])
  const caseKey = useRef('')

  const refresh = useCallback(() => {
    getJSON('/api/cases?limit=50').then(setCases).catch(() => {})
    getJSON('/api/outbox?limit=100').then(setOutbox).catch(() => {})
  }, [])

  useEffect(() => {
    let ws: WebSocket | null = null
    let stop = false
    let retry: number | undefined
    const loadStatus = () => getJSON('/api/status').then(s => setConfig(s.config)).catch(() => {})
    loadStatus()
    refresh()
    const poll = window.setInterval(refresh, 5000)

    const connect = () => {
      if (!API_BASE) return          // VITE_API_URL missing: the banner explains it
      ws = new WebSocket(WS_URL)
      ws.onopen = () => { setConnected(true); setEverConnected(true); loadStatus(); refresh() }
      ws.onclose = () => { setConnected(false); if (!stop) retry = window.setTimeout(connect, 2500) }
      ws.onerror = () => ws?.close()
      ws.onmessage = e => {
        const p = JSON.parse(e.data)
        setPkt(p)
        const r = p.reading
        if (r && p.sensors_online) {
          setSeries(s => [...s, {
            t: p.t, vibration: keep(r.vibration_mm_s), pressure: keep(r.pressure_bar), voltage: round(r.voltage_avg),
            rpm: round(r.rpm), oil: keep(r.oil_temp_c), discharge: keep(r.discharge_temp_c),
            current: round(r.current_avg), health: keep(p.rul?.health_pct),
          }].slice(-MAX_POINTS))
        }
        const key = (p.open_cases || []).map((c: any) => `${c?.id}:${c?.status}:${(c?.data?.steps || []).length}`).join('|')
        if (key !== caseKey.current) { caseKey.current = key; refresh() }
      }
    }
    connect()
    return () => { stop = true; window.clearTimeout(retry); window.clearInterval(poll); ws?.close() }
  }, [refresh])

  return (
    <LiveContext.Provider value={{ pkt, series, connected, everConnected, config, cases, outbox, refresh }}>
      {children}
    </LiveContext.Provider>
  )
}

export function useLive() {
  const v = useContext(LiveContext)
  if (!v) throw new Error('useLive outside LiveProvider')
  return v
}
