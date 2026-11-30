import { useState } from 'react'
import { AlertCircle, Bot, CheckCircle2, ChevronRight, Clock, Hand, ShoppingCart, UserCheck, Wrench } from 'lucide-react'
import { STATUS_TEXT, fmtDateTime, inr, postJSON } from '../api'

const NODE_LABEL: Record<string, string> = {
  supervisor: 'Supervisor', diagnosis: 'Diagnosis', self_fix: 'Self-fix', verify: 'Verify', rollback: 'Rollback',
  planner: 'Planner', parts: 'Parts', notifier: 'Notify', notify_fyi: 'Notify', owner_approval: 'Owner approval',
  execute: 'Execute', technician: 'Technician', repair: 'Repair', close: 'Close',
}
const PENDING_NODE: Record<string, string> = {
  verify: 'verify', owner_approval: 'owner_approval', technician_reply: 'technician', repair_done: 'repair',
}
const KIND_COLOR: Record<string, string> = {
  trigger: '#D35400', diagnosis: '#8B6F5E', action: '#C8956C', success: '#2D6A4F', warning: '#C9622F',
  error: '#C0392B', plan: '#8B6F5E', parts: '#C8956C', notify: '#8B6F5E', human: '#2C2416', close: '#2D6A4F', info: '#C8956C',
}

export default function CaseCard({ c, onChange }: { c: any; onChange: () => void }) {
  const d = c.data || {}
  const pending = d.pending
  const steps: any[] = d.steps || []
  const [choice, setChoice] = useState<Record<string, boolean>>({})
  const [notes, setNotes] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')

  // path through the LangGraph graph, built from the nodes this case has visited
  const path: string[] = []
  steps.forEach(s => { if (path[path.length - 1] !== s.node) path.push(s.node) })
  const waitingAt = pending ? PENDING_NODE[pending.type] : null
  if (waitingAt && path[path.length - 1] !== waitingAt) path.push(waitingAt)

  const act = async (fn: () => Promise<any>) => {
    setBusy(true); setErr('')
    try { await fn(); onChange() } catch (e: any) { setErr(e.message) } finally { setBusy(false) }
  }
  const closed = c.status === 'closed'
  const levelCls = c.level === 'ACTION' ? 'sev-1' : c.level === 'WARNING' ? 'sev-2' : 'sev-3'
  const decide = (all?: boolean) => Object.fromEntries(pending.items.map((it: any) =>
    [it.id, all === false ? false : choice[it.id] ?? it.recommended]))

  return (
    <div className="case-card">
      <div className="wo-header">
        <div>
          <h3 className="wo-type">{c.title || 'Diagnosing…'}</h3>
          <div className="muted small">Case {c.id} · {STATUS_TEXT[c.status] || c.status} · opened {fmtDateTime(c.opened_at)}</div>
        </div>
        <span className={`wo-severity ${levelCls}`}>{c.level}</span>
      </div>

      {d.explanation && <p className="wo-explanation">{d.explanation}</p>}
      {d.error && <div className="error-banner">The agent workflow stopped: {d.error}</div>}

      {path.length > 0 && (
        <div className="graph-path">
          {path.map((n, i) => {
            const last = i === path.length - 1
            const waiting = last && waitingAt === n
            return (
              <span key={i} className="graph-step">
                <span className={`graph-node ${waiting ? 'waiting' : last && closed ? 'done' : ''}`}>{NODE_LABEL[n] || n}</span>
                {!last && <ChevronRight size={13} color="#C8956C" />}
              </span>
            )
          })}
        </div>
      )}

      {pending?.type === 'verify' && (
        <div className="wo-action-box">
          <span className="wo-action-label">Checking the fix</span>
          <div className="wo-action-text inline">
            <Clock size={14} color="#C8956C" /> {pending.action}. Watching {String(pending.verify_key).replaceAll('_', ' ')} for {pending.seconds} s (was {pending.value_before}).
          </div>
        </div>
      )}

      {pending?.type === 'owner_approval' && (
        <div className="wo-action-box solid attention-box">
          <span className="wo-action-label"><Hand size={11} /> Your approval is needed</span>
          {pending.items.map((it: any) => (
            <label key={it.id} className="approve-item">
              <input type="checkbox" checked={choice[it.id] ?? it.recommended}
                onChange={e => setChoice({ ...choice, [it.id]: e.target.checked })} />
              <span>
                <span className="wo-action-text">{it.label}</span>
                <span className="muted small block">{it.detail}</span>
              </span>
            </label>
          ))}
          <div className="row">
            <button disabled={busy} className="btn primary"
              onClick={() => act(() => postJSON(`/api/cases/${c.id}/approve`, { decisions: decide(), by: 'owner app' }))}>
              Approve selected
            </button>
            <button disabled={busy} className="btn"
              onClick={() => act(() => postJSON(`/api/cases/${c.id}/approve`, { decisions: decide(false), by: 'owner app' }))}>
              Reject all
            </button>
          </div>
        </div>
      )}

      {pending?.type === 'technician_reply' && (
        <div className="wo-action-box solid">
          <span className="wo-action-label">Job request sent to {pending.technician.name}</span>
          <div className="wo-action-text inline">
            <UserCheck size={14} color="#C8956C" /> {pending.technician.phone || pending.technician.email}. Technician, please answer here.
          </div>
          <input className="input" placeholder="Arrival time, for example today 4 pm" value={notes} maxLength={100}
            onChange={e => setNotes(e.target.value)} />
          <div className="row">
            <button disabled={busy} className="btn primary" onClick={() => act(() => postJSON(`/api/cases/${c.id}/technician-reply`,
              { accepted: true, eta: notes }).then(() => setNotes('')))}>I accept the job</button>
            <button disabled={busy} className="btn" onClick={() => act(() => postJSON(`/api/cases/${c.id}/technician-reply`,
              { accepted: false, reason: notes || 'Declined by the technician' }).then(() => setNotes('')))}>I cannot come</button>
          </div>
        </div>
      )}

      {pending?.type === 'repair_done' && (
        <div className="wo-action-box solid">
          <span className="wo-action-label">Technician on the way: {pending.technician?.name}</span>
          <input className="input" placeholder="Repair notes (what was done)" value={notes} maxLength={1000}
            onChange={e => setNotes(e.target.value)} />
          <div className="row">
            <button disabled={busy} className="btn primary"
              onClick={() => act(() => postJSON(`/api/cases/${c.id}/repair-done`, { notes, by: pending.technician?.name || 'technician' }))}>
              Mark repair done
            </button>
          </div>
        </div>
      )}
      {err && <div className="error-text">{err}</div>}

      {d.plan && (
        <div className="wo-workflow">
          <span className="wo-action-label"><Wrench size={11} /> {d.plan.advice}</span>
          <div className="workflow-steps">
            {d.plan.steps.map((s: string, i: number) => (
              <div key={i} className="workflow-step">
                <div className="step-connector"><div className="step-dot" />{i < d.plan.steps.length - 1 && <div className="step-line" />}</div>
                <div className="step-content">{s}</div>
              </div>
            ))}
          </div>
          {d.parts?.part && (
            <div className="parts-line">
              <ShoppingCart size={13} color="#C8956C" />
              <strong>{d.parts.part.name}</strong>
              {(d.parts.quotes || []).slice(0, 3).map((q: any, i: number) => (
                <span key={i}>· {q.url ? <a href={q.url} target="_blank" rel="noreferrer">{q.seller}</a> : q.seller} {q.price_inr ? inr(q.price_inr) : ''}</span>
              ))}
              <span className="muted block">{d.parts.note}</span>
            </div>
          )}
        </div>
      )}

      <details open={!closed}>
        <summary className="timeline-summary"><Bot size={13} /> Agent timeline ({steps.length} steps)</summary>
        <div className="timeline">
          {steps.map((s, i) => (
            <div key={i} className="timeline-item" style={{ borderLeftColor: KIND_COLOR[s.kind] || '#C8956C' }}>
              <span className="timeline-time">{new Date(s.t * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' })}</span>
              <div>
                <div className="timeline-title"><span className="accent">{s.agent}</span> · {s.title}</div>
                {s.detail && <div className="timeline-detail">{s.detail}</div>}
              </div>
            </div>
          ))}
        </div>
      </details>

      <div className="wo-footer">
        <span className="inline">
          {closed ? <CheckCircle2 size={14} color="#2D6A4F" /> : <AlertCircle size={14} color="#C8956C" />}
          {closed ? `Closed: ${d.outcome || ''}` : 'Open'}
        </span>
        <span>{c.closed_at ? `closed ${fmtDateTime(c.closed_at)}` : ''}</span>
      </div>
    </div>
  )
}
