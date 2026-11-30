import { useNavigate, useParams } from 'react-router-dom'
import { ChevronRight } from 'lucide-react'
import CaseCard from '../components/CaseCard'
import PageHeader from '../components/PageHeader'
import { LEVEL_STYLE, STATUS_TEXT, fmtDateTime } from '../api'
import { useLive } from '../live'

export default function CasesPage() {
  const { cases, refresh } = useLive()
  const { caseId } = useParams()
  const navigate = useNavigate()
  const open = cases.filter(c => c.status !== 'closed')
  const closed = cases.filter(c => c.status === 'closed')
  const selected = cases.find(c => c.id === caseId) || open[0] || closed[0]
  const lastStep = (c: any) => { const s = c.data?.steps || []; return s.length ? s[s.length - 1] : null }

  const bar = (c: any) => {
    const isOpen = c.status !== 'closed'
    const lvl = LEVEL_STYLE[c.level] || LEVEL_STYLE.NORMAL
    const st = lastStep(c)
    return (
      <button key={c.id} onClick={() => navigate(`/cases/${c.id}`)}
        className={`case-bar stacked ${isOpen ? 'open' : ''} ${selected?.id === c.id ? 'selected' : ''}`}
        style={{ borderLeftColor: isOpen ? lvl.fg : '#C9BBA8' }}>
        <div className="case-bar-top">
          <span className="case-level" style={{ background: isOpen ? lvl.bg : '#EFE8DE', color: isOpen ? lvl.fg : '#7A6A58' }}>{c.level}</span>
          <span className="case-title">{c.title || 'Diagnosing'}</span>
          <ChevronRight size={15} color="#C8956C" />
        </div>
        <div className="case-bar-bottom">
          <span className={`case-status ${c.status === 'waiting for owner' ? 'attention' : ''}`}>{STATUS_TEXT[c.status] || c.status}</span>
          <span className="case-step">{st ? `${st.agent}: ${st.title}` : ''}</span>
          <span className="case-time">{c.id} · {fmtDateTime(c.opened_at)}</span>
        </div>
      </button>
    )
  }

  return (
    <div className="page">
      <PageHeader title="Maintenance cases"
        subtitle="Every alert becomes a case. The agents diagnose it, try a safe fix, plan the repair and ask for your approval." />
      {cases.length === 0 ? (
        <div className="card empty">No cases yet. When a reading leaves its normal range, the agents open a case here.</div>
      ) : (
        <div className="cases-layout">
          <div className="cases-list">
            {open.length > 0 && <div className="label">Open ({open.length})</div>}
            {open.map(bar)}
            {closed.length > 0 && <div className="label" style={{ marginTop: 10 }}>Closed ({closed.length})</div>}
            {closed.map(bar)}
          </div>
          <div className="card case-detail">{selected && <CaseCard key={selected.id} c={selected} onChange={refresh} />}</div>
        </div>
      )}
    </div>
  )
}
