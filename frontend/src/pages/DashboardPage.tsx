import { Link } from 'react-router-dom'
import { AlertCircle, CheckCircle2, ChevronRight, Cpu } from 'lucide-react'
import ChartCard from '../components/ChartCard'
import PageHeader from '../components/PageHeader'
import { LEVEL_STYLE, STATUS_TEXT, fx, isNum } from '../api'
import { useLive } from '../live'

const healthColor = (h: number | null | undefined) =>
  h === null || h === undefined ? '#C8956C' : h > 70 ? '#2D6A4F' : h > 40 ? '#B48400' : '#C0392B'

export default function DashboardPage() {
  const { pkt, series, cases } = useLive()
  const r = pkt?.reading
  const det = pkt?.detection
  const rul = pkt?.rul
  const level = det?.level || 'NORMAL'
  const ls = LEVEL_STYLE[level] || LEVEL_STYLE.NORMAL
  const alarm = level === 'WARNING' || level === 'ACTION'
  const findings: any[] = det?.findings || []
  const has = (...rules: string[]) => findings.some(f => rules.includes(f.rule))
  const health = rul?.health_pct
  const openCases = cases.filter(c => c.status !== 'closed')

  const subtitle = !pkt?.sensors_online ? 'Cannot reach the compressor sensors. Detection resumes when the link is back.'
    : findings.length ? findings.slice(0, 3).map(f => `${f.title} ${f.value}${f.unit ? ' ' + f.unit : ''}`).join(' · ')
      : r?.mode === 'STOPPED' ? 'The compressor is stopped.'
        : r?.mode === 'TRIPPED' ? `The compressor tripped: ${r.trip_reason || ''}.`
          : 'All readings are within their limits and the trained model sees a healthy machine. Agents are watching.'

  const kpis = r ? [
    { label: 'Oil', value: `${fx(r.oil_temp_c)} °C`, bad: has('oil_temp') },
    { label: 'Discharge', value: `${fx(r.discharge_temp_c)} °C`, bad: has('discharge_temp') },
    { label: 'Winding', value: `${fx(r.winding_temp_c)} °C`, bad: has('winding_temp') },
    { label: 'Motor current', value: `${fx(r.current_avg, 0)} A`, bad: has('current', 'overload_relay') },
    { label: 'ISO 20816 zone', value: det?.vibration_zone || '-', bad: has('vibration') },
    { label: 'Kurtosis', value: fx(r.kurtosis, 2), bad: has('kurtosis') },
    { label: 'Duty', value: `${fx(r.duty_pct, 0)} %`, bad: has('duty') },
    { label: 'Mode', value: String(r.mode || '-').toLowerCase(), bad: r.mode === 'TRIPPED' },
  ] : []
  const rounded = (v: any) => (isNum(v) ? Math.round(v) : undefined)
  const shown = (v: any) => (isNum(v) ? v : undefined)

  return (
    <div className="page">
      <PageHeader title="Dashboard" subtitle="Machine health, remaining useful life and live sensor trends"
        right={<Link to="/simulation" className="btn"><Cpu size={15} /> Open the digital twin</Link>} />

      <section className="status-card" style={{ borderLeftColor: ls.fg }}>
        <div className="status-main">
          <div className="status-icon" style={{ background: ls.bg, color: ls.fg }}>
            {alarm ? <AlertCircle size={22} strokeWidth={2.5} /> : <CheckCircle2 size={22} strokeWidth={2.5} />}
          </div>
          <div style={{ minWidth: 0 }}>
            <h2 className="status-title">{ls.label}</h2>
            <p className="status-sub">{subtitle}</p>
            {det?.quality?.length > 0 && <p className="status-sub warn">Sensor check: {det.quality.join(', ')}</p>}
          </div>
        </div>
        <div className="rul-box">
          <span className="label">Remaining useful life</span>
          <div className="rul-value">
            {rul?.calendar
              ? <><b>{rul.calendar.years}</b><span> years </span><b>{rul.calendar.months}</b><span> months </span><b>{rul.calendar.days}</b><span> days</span></>
              : <span className="rul-wait">{rul?.text || 'Waiting for data'}</span>}
          </div>
          {health !== null && health !== undefined && (
            <div className="health">
              <div className="health-row">
                <span>{rul?.calendar ? `Until ${rul.calendar.until_text} · ${rul.rul_hours.toLocaleString('en-IN')} running h · ` : ''}Machine health</span>
                <b style={{ color: healthColor(health) }}>{Math.round(health)}%</b>
              </div>
              <div className="bar"><div style={{ width: `${health}%`, background: healthColor(health) }} /></div>
            </div>
          )}
        </div>
      </section>

      {kpis.length > 0 && (
        <section className="kpi-strip">
          {kpis.map(k => (
            <div key={k.label} className={`kpi ${k.bad ? 'bad' : ''}`}>
              <span className="label">{k.label}</span>
              <b>{k.value}</b>
            </div>
          ))}
        </section>
      )}

      <section className="charts-grid">
        <ChartCard title="Vibration" unit="mm/s" data={series} dataKey="vibration" color="#C8956C" limit={4.5}
          value={shown(r?.vibration_mm_s)} alarm={has('vibration', 'kurtosis', 'envelope')} />
        <ChartCard title="Pressure" unit="bar" data={series} dataKey="pressure" color="#8B6F5E" limit={9.8}
          value={shown(r?.pressure_bar)} alarm={has('pressure')} />
        <ChartCard title="Voltage" unit="V" data={series} dataKey="voltage" color="#4F6D8F"
          value={rounded(r?.voltage_avg)} alarm={has('voltage_dev', 'voltage_imbalance')} />
        <ChartCard title="Rotation" unit="rpm" data={series} dataKey="rpm" color="#D4A373" limit={1950}
          value={rounded(r?.rpm)} alarm={has('speed')} />
        <ChartCard title="Discharge temperature" unit="°C" data={series} dataKey="discharge" color="#C0392B" limit={100}
          value={shown(r?.discharge_temp_c)} alarm={has('discharge_temp')} />
        <ChartCard title="Machine health (LSTM)" unit="%" data={series} dataKey="health" color="#2D6A4F" limit={60}
          value={health ?? undefined} alarm={has('model_health')} />
      </section>

      <section className="card">
        <div className="card-head">
          <h4>Open maintenance cases</h4>
          <Link to="/cases" className="link">All cases <ChevronRight size={14} /></Link>
        </div>
        {openCases.length === 0 ? (
          <div className="empty">No open problem. When a reading leaves its normal range, the agents open a case here.</div>
        ) : (
          <div className="case-list">
            {openCases.map(c => {
              const lvl = LEVEL_STYLE[c.level] || LEVEL_STYLE.NORMAL
              return (
                <Link key={c.id} to={`/cases/${c.id}`} className="case-bar open" style={{ borderLeftColor: lvl.fg }}>
                  <span className="case-level" style={{ background: lvl.bg, color: lvl.fg }}>{c.level}</span>
                  <span className="case-title">{c.title || 'Diagnosing'}</span>
                  <span className={`case-status ${c.status === 'waiting for owner' ? 'attention' : ''}`}>{STATUS_TEXT[c.status] || c.status}</span>
                  <ChevronRight size={16} color="#C8956C" />
                </Link>
              )
            })}
          </div>
        )}
      </section>
    </div>
  )
}
