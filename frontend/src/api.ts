// Address of the FastAPI backend. On Vercel set VITE_API_URL to the Render URL.
// Locally it falls back to port 8000 on the same host.
const configured = (import.meta.env.VITE_API_URL as string | undefined)?.trim()
export const API_BASE = (configured || `${window.location.protocol}//${window.location.hostname || 'localhost'}:8000`).replace(/\/+$/, '')
export const WS_URL = `${API_BASE.replace(/^http/, 'ws')}/ws`

async function parse(r: Response) {
  const j = await r.json().catch(() => ({}))
  if (!r.ok) {
    const d = (j as any).detail
    throw new Error(typeof d === 'string' ? d : Array.isArray(d) ? d.map((x: any) => x.msg).join('; ') : `${r.status}`)
  }
  return j
}

export async function getJSON<T = any>(path: string): Promise<T> {
  return parse(await fetch(`${API_BASE}${path}`))
}

export async function sendJSON<T = any>(method: 'POST' | 'PUT' | 'DELETE', path: string, body?: unknown): Promise<T> {
  return parse(await fetch(`${API_BASE}${path}`, {
    method, headers: { 'Content-Type': 'application/json' }, body: body === undefined ? undefined : JSON.stringify(body),
  }))
}

export const postJSON = <T = any>(path: string, body: unknown = {}) => sendJSON<T>('POST', path, body)

export const LEVEL_STYLE: Record<string, { fg: string; bg: string; label: string }> = {
  NORMAL: { fg: '#2D6A4F', bg: '#E8F3EC', label: 'All systems normal' },
  WATCH: { fg: '#92700C', bg: '#FFFBE8', label: 'Watching a change' },
  WARNING: { fg: '#B48400', bg: '#FFF6DD', label: 'Warning' },
  ACTION: { fg: '#C0392B', bg: '#FDECEA', label: 'Action needed' },
}

export const STATUS_TEXT: Record<string, string> = {
  'verifying fix': 'Checking the fix', 'waiting for owner': 'Needs your approval',
  'waiting for technician': 'Waiting for technician', 'repair in progress': 'Repair in progress',
  closed: 'Closed', opening: 'Opening', error: 'Error', diagnosing: 'Diagnosing',
}

export const fmtTime = (unix: number) =>
  new Date(unix * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })

export const fmtDateTime = (iso?: string | null) =>
  iso ? new Date(iso).toLocaleString([], { day: '2-digit', month: 'short', hour: '2-digit', minute: '2-digit' }) : ''

export const inr = (v: any) => (typeof v === 'number' ? `₹${v.toLocaleString('en-IN')}` : '')

// A real sensor can drop out. The edge node then leaves its field out, so format defensively.
export const isNum = (v: any): v is number => typeof v === 'number' && Number.isFinite(v)
export const fx = (v: any, digits = 1) => (isNum(v) ? v.toFixed(digits) : '–')
export const num = (v: any, fallback = 0) => (isNum(v) ? v : fallback)
