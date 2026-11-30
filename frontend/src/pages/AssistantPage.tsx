import ChatPanel from '../components/ChatPanel'
import PageHeader from '../components/PageHeader'
import { LEVEL_STYLE, STATUS_TEXT, fx } from '../api'
import { useLive } from '../live'

export default function AssistantPage() {
  const { pkt, cases, config } = useLive()
  const r = pkt?.reading
  const level = pkt?.detection?.level || 'NORMAL'
  const ls = LEVEL_STYLE[level] || LEVEL_STYLE.NORMAL
  const rul = pkt?.rul
  const open = cases.filter(c => c.status !== 'closed')
  const llm = pkt?.llm

  return (
    <div className="page assistant-page">
      <PageHeader title="Assistant" subtitle="Voice and text assistant for the owner and the technician, in English, Hindi or Kannada" />
      <div className="assistant-layout">
        <section className="card chat-card"><ChatPanel /></section>
        <aside className="assistant-side">
          <div className="card">
            <h4>What the assistant knows now</h4>
            <div className="fact"><span>Alert level</span><b style={{ color: ls.fg }}>{ls.label}</b></div>
            <div className="fact"><span>Machine health</span><b>{rul?.health_pct != null ? `${Math.round(rul.health_pct)} %` : '-'}</b></div>
            <div className="fact"><span>Remaining life</span><b>{rul?.calendar ? `until ${rul.calendar.until_text}` : '-'}</b></div>
            <div className="fact"><span>Vibration</span><b>{r ? `${fx(r.vibration_mm_s, 2)} mm/s` : '-'}</b></div>
            <div className="fact"><span>Discharge temp.</span><b>{r ? `${fx(r.discharge_temp_c, 0)} °C` : '-'}</b></div>
            <div className="fact"><span>Open cases</span><b>{open.length}</b></div>
            {open.slice(0, 3).map(c => (
              <div key={c.id} className="fact small"><span>{c.id}</span><b>{c.title} · {STATUS_TEXT[c.status] || c.status}</b></div>
            ))}
          </div>
          <div className="card">
            <h4>Language model</h4>
            <p className="help">{config?.llm || 'not configured'}{llm ? ` · ${llm.online ? 'online' : 'offline'}` : ''}</p>
            {llm?.last_error && !llm.online && <p className="help warn">{llm.last_error}</p>}
            <p className="help">Approvals are never taken from chat. A misheard voice command cannot stop the machine or spend money.</p>
          </div>
        </aside>
      </div>
    </div>
  )
}
