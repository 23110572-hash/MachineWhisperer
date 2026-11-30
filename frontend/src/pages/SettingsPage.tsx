import { useEffect, useState } from 'react'
import { Pencil, Server, Trash2, UserPlus, Wrench } from 'lucide-react'
import PageHeader from '../components/PageHeader'
import { API_BASE, getJSON, sendJSON } from '../api'
import { useLive } from '../live'

type Tech = { id: number; name: string; phone: string; email: string; skills: string[] }
const EMPTY = { name: '', phone: '', email: '', skills: ['mechanic'] as string[] }
const SKILLS = [{ id: 'mechanic', label: 'Mechanic' }, { id: 'electrician', label: 'Electrician' }]
const ACTION_LABEL: Record<string, string> = {
  booster_fan: 'Run the booster cooling fan', aux_oil_pump: 'Start the auxiliary oil pump', main_fan: 'Switch the main fan on',
  lower_pressure: 'Lower the pressure setpoint', reduce_speed: 'Bring the drive speed down',
}

function Technicians() {
  const [list, setList] = useState<Tech[]>([])
  const [form, setForm] = useState(EMPTY)
  const [editId, setEditId] = useState<number | null>(null)
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)

  const load = () => getJSON<Tech[]>('/api/settings/technicians').then(setList).catch(() => setError('Cannot reach the backend.'))
  useEffect(() => { load() }, [])

  const toggleSkill = (s: string) =>
    setForm(f => ({ ...f, skills: f.skills.includes(s) ? f.skills.filter(x => x !== s) : [...f.skills, s] }))

  const save = async () => {
    setSaving(true); setError('')
    try {
      if (editId) await sendJSON('PUT', `/api/settings/technicians/${editId}`, form)
      else await sendJSON('POST', '/api/settings/technicians', form)
      setForm(EMPTY); setEditId(null); load()
    } catch (e: any) { setError(e.message) } finally { setSaving(false) }
  }

  const remove = async (t: Tech) => {
    if (!confirm(`Remove ${t.name} from the technician list?`)) return
    try { await sendJSON('DELETE', `/api/settings/technicians/${t.id}`) } catch (e: any) { setError(e.message) }
    if (editId === t.id) { setEditId(null); setForm(EMPTY) }
    load()
  }

  const edit = (t: Tech) => { setEditId(t.id); setForm({ name: t.name, phone: t.phone, email: t.email, skills: t.skills }); setError('') }

  return (
    <section className="card">
      <h4 className="inline"><Wrench size={14} /> Technicians</h4>
      <p className="help">The first technician in the list receives every alert and is asked first for a repair job.
        If they cannot come, the agent asks the next one.</p>

      {list.length === 0 ? (
        <div className="empty">No technician saved yet. Add your technician below.</div>
      ) : (
        <div className="tech-list">
          {list.map((t, i) => (
            <div key={t.id} className="tech-row">
              <div style={{ minWidth: 0 }}>
                <div className="tech-name">{t.name} {i === 0 && <span className="tag-first">First contact</span>}</div>
                <div className="muted small">
                  {[t.phone, t.email].filter(Boolean).join(' · ')} · {t.skills.map(s => SKILLS.find(x => x.id === s)?.label).join(', ')}
                </div>
              </div>
              <div className="row">
                <button className="icon-btn" onClick={() => edit(t)} title="Edit"><Pencil size={16} /></button>
                <button className="icon-btn" onClick={() => remove(t)} title="Remove"><Trash2 size={16} /></button>
              </div>
            </div>
          ))}
        </div>
      )}

      <div className="settings-form">
        <div className="label">{editId ? 'Edit technician' : 'Add a technician'}</div>
        <label className="field"><span>Name</span>
          <input className="input" value={form.name} maxLength={120} onChange={e => setForm({ ...form, name: e.target.value })} /></label>
        <div className="two-col">
          <label className="field"><span>Phone</span>
            <input className="input" value={form.phone} placeholder="+91" maxLength={40} onChange={e => setForm({ ...form, phone: e.target.value })} /></label>
          <label className="field"><span>Email</span>
            <input className="input" value={form.email} maxLength={200} onChange={e => setForm({ ...form, email: e.target.value })} /></label>
        </div>
        <div className="field"><span>Skills</span>
          <div className="row">
            {SKILLS.map(s => (
              <button key={s.id} type="button" onClick={() => toggleSkill(s.id)}
                className={form.skills.includes(s.id) ? 'pill pill-on' : 'pill'}>{s.label}</button>
            ))}
          </div>
        </div>
        {error && <div className="error-text">{error}</div>}
        <div className="row">
          <button className="btn primary" disabled={saving} onClick={save}><UserPlus size={15} /> {editId ? 'Save changes' : 'Add technician'}</button>
          {editId && <button className="btn" onClick={() => { setEditId(null); setForm(EMPTY); setError('') }}>Cancel</button>}
        </div>
      </div>
    </section>
  )
}

export default function SettingsPage() {
  const { config, pkt } = useLive()
  const rows: [string, string][] = config ? [
    ['Machine', `${config.machine_name} (${config.machine_id})${config.machine_location ? `, ${config.machine_location}` : ''}`],
    ['Sensor source', config.sensor_source === 'edge' ? 'Raspberry Pi edge node' : 'Digital twin inside the backend'],
    ['Owner', `${config.owner_name} · language ${config.owner_language}`],
    ['Working hours', `${config.work_hours} (${config.timezone})`],
    ['Database', config.database],
    ['Language model', config.llm],
    ['Spare part search', config.parts_search],
    ['Email', config.email],
    ['SMS', config.sms],
    ['Fix check time', `${config.verify_seconds} s`],
    ['Technician reply wait', `${config.technician_reply_timeout_min} min`],
    ['Backend', API_BASE],
  ] : []

  return (
    <div className="page">
      <PageHeader title="Settings" subtitle="Technicians the agents may call, and how this system is set up" />
      <div className="settings-layout">
        <Technicians />
        <div className="settings-side">
          <section className="card">
            <h4 className="inline"><Server size={14} /> System</h4>
            {rows.length === 0 ? <div className="empty">Waiting for the backend…</div> : rows.map(([k, v]) => (
              <div key={k} className="fact"><span>{k}</span><b>{v}</b></div>
            ))}
            {pkt?.llm?.last_error && !pkt.llm.online && <p className="help warn">Language model: {pkt.llm.last_error}</p>}
          </section>
          <section className="card">
            <h4>Actions the agent may take on its own</h4>
            <p className="help">Anything not on this list always waits for the owner. Starting and stopping the machine,
              buying parts and booking a technician always need your approval.</p>
            <ul className="plain-list">
              {(config?.self_fix_allowed || []).map((a: string) => <li key={a}>{ACTION_LABEL[a] || a}</li>)}
            </ul>
            <p className="help">These values come from the backend environment (.env locally, Environment on Render).</p>
          </section>
        </div>
      </div>
    </div>
  )
}
