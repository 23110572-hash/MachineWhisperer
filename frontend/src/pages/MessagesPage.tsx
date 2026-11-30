import { useState } from 'react'
import { Link } from 'react-router-dom'
import { Mail, MessageSquare, RefreshCw } from 'lucide-react'
import PageHeader from '../components/PageHeader'
import { fmtDateTime, postJSON } from '../api'
import { useLive } from '../live'

const STATUS_HELP: Record<string, string> = {
  sent: 'sent', queued: 'waiting to send', failed: 'failed, will retry', logged: 'saved only (channel not set up)',
}

export default function MessagesPage() {
  const { outbox, config, refresh } = useLive()
  const [filter, setFilter] = useState<'all' | 'email' | 'sms'>('all')
  const [busy, setBusy] = useState(false)
  const list = outbox.filter(m => filter === 'all' || m.channel === filter)

  const flush = async () => {
    setBusy(true)
    try { await postJSON('/api/outbox/flush') } finally { setBusy(false); refresh() }
  }

  return (
    <div className="page">
      <PageHeader title="Messages" subtitle="Every email and SMS the agents send to the owner and the technicians"
        right={<button className="btn" disabled={busy} onClick={flush}><RefreshCw size={15} /> Send queued now</button>} />

      <div className="row wrap" style={{ marginBottom: 14 }}>
        {(['all', 'email', 'sms'] as const).map(f => (
          <button key={f} className={filter === f ? 'pill pill-on' : 'pill'} onClick={() => setFilter(f)}>
            {f === 'all' ? `All (${outbox.length})` : f === 'email' ? 'Email' : 'SMS'}
          </button>
        ))}
        <span className="muted small" style={{ marginLeft: 'auto' }}>Email: {config?.email || '-'} · SMS: {config?.sms || '-'}</span>
      </div>

      {list.length === 0 ? (
        <div className="card empty">No messages yet. Alerts, fix reports and job requests appear here.</div>
      ) : (
        <div className="msg-list">
          {list.map(m => (
            <article key={m.id} className={`card msg ${m.status}`}>
              <div className="msg-head">
                <span className="inline">{m.channel === 'sms' ? <MessageSquare size={15} /> : <Mail size={15} />}
                  <b>{m.channel === 'sms' ? 'SMS' : 'Email'}</b> · {m.recipient}</span>
                <span className={`msg-status ${m.status}`}>{STATUS_HELP[m.status] || m.status}</span>
              </div>
              <div className="msg-subject">{m.subject}</div>
              <pre className="msg-body">{m.body}</pre>
              <div className="muted small">
                {fmtDateTime(m.created_at)} · case <Link to={`/cases/${m.case_id}`} className="link">{m.case_id}</Link>
                {m.error ? ` · ${m.error}` : ''}
              </div>
            </article>
          ))}
        </div>
      )}
    </div>
  )
}
