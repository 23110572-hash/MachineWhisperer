import { NavLink } from 'react-router-dom'
import { Bot, ClipboardList, Cpu, LayoutDashboard, Mail, Settings } from 'lucide-react'
import { LEVEL_STYLE } from '../api'
import { useLive } from '../live'

export default function Sidebar() {
  const { pkt, connected, config, cases, outbox } = useLive()
  const openCases = cases.filter(c => c.status !== 'closed')
  const needsOwner = openCases.some(c => c.status === 'waiting for owner')
  const level = pkt?.detection?.level || 'NORMAL'
  const ls = LEVEL_STYLE[level] || LEVEL_STYLE.NORMAL
  const edge = (pkt?.source || config?.sensor_source) === 'edge'
  const online = connected && pkt?.sensors_online

  const items = [
    { to: '/simulation', label: 'Simulation', icon: Cpu },
    { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
    { to: '/cases', label: 'Maintenance cases', icon: ClipboardList,
      badge: openCases.length || null, alert: needsOwner },
    { to: '/assistant', label: 'Assistant', icon: Bot },
    { to: '/messages', label: 'Messages', icon: Mail, badge: outbox.length || null },
    { to: '/settings', label: 'Settings', icon: Settings },
  ]

  return (
    <aside className="sidebar">
      <NavLink to="/simulation" className="brand" title="MachineWhisperer">
        <div className="brand-logo"><img src="/logo.png" alt="MachineWhisperer" /></div>
        <div className="brand-tag">Edge AI predictive maintenance</div>
        <div className="brand-sub">{config?.machine_name || 'Industrial Air Compressor'} · {config?.machine_id || 'AC-01'}</div>
      </NavLink>

      <nav className="nav">
        {items.map(({ to, label, icon: Icon, badge, alert }) => (
          <NavLink key={to} to={to} className={({ isActive }) => `nav-item${isActive ? ' active' : ''}`}>
            <Icon size={18} />
            <span>{label}</span>
            {badge ? <span className={`nav-badge${alert ? ' alert' : ''}`}>{badge}</span> : null}
          </NavLink>
        ))}
      </nav>

      <div className="side-foot">
        <div className="side-level" style={{ background: ls.bg, color: ls.fg }}>{ls.label}</div>
        <div className="side-row">
          <span className={`dot ${online ? 'on' : ''}`} />
          {!connected ? 'Backend offline' : online ? 'Sensors online' : 'Sensors offline'}
        </div>
        <div className="side-row muted">
          Source: {edge ? 'Raspberry Pi edge node' : 'Digital twin (simulated)'}
        </div>
      </div>
    </aside>
  )
}
