import { memo, useEffect, useRef, useState } from 'react'
import { Link } from 'react-router-dom'
import { Play, RotateCcw, Square } from 'lucide-react'
import machineSvg from '../assets/machine.svg?raw'
import PageHeader from '../components/PageHeader'
import { LEVEL_STYLE, fx, isNum, num, postJSON } from '../api'
import { useLive } from '../live'

const RUNNING = ['LOADED', 'UNLOADED', 'STARTING']
const ZONE_WORD: Record<string, string> = { A: 'Good', B: 'Acceptable', C: 'Alarm', D: 'Danger' }

// The drawing is static SVG from our own assets. It is inserted once and then only its
// attributes are changed, so React never re-creates it.
const MachineDrawing = memo(function MachineDrawing() {
  return <div id="machine" className="machine-drawing" dangerouslySetInnerHTML={{ __html: machineSvg }} />
})

// With the digital twin the backend sends the full twin reading. With a Raspberry Pi it sends only
// what the sensors measure, so the drawing mirrors the real machine with neutral defaults.
function twinView(pkt: any) {
  if (pkt?.twin) return pkt.twin
  const r = pkt?.reading
  if (!r) return null
  const phases = (v: any, d: number) => (Array.isArray(v) && v.length === 3 && v.every(isNum) ? v : [d, d, d])
  return {
    ...r, mode: r.mode || 'STOPPED', volt: num(r.voltage_avg, 380), vibration_zone: pkt.detection?.vibration_zone || 'A',
    rpm: num(r.rpm), pressure_bar: num(r.pressure_bar), vibration_mm_s: num(r.vibration_mm_s),
    oil_temp_c: num(r.oil_temp_c, 70), discharge_temp_c: num(r.discharge_temp_c, 80), winding_temp_c: num(r.winding_temp_c, 70),
    overload_relay_pct: num(r.overload_relay_pct), inlet_dp_mbar: num(r.inlet_dp_mbar),
    cooler_heat_kw: num(r.cooler_heat_kw), demand_m3min: num(r.flow_m3min, 1),
    faults: { cooler_fouling: 0, filter_clog: 0, oil_low: 0, main_fan_failure: 0 },
    environment: { supply_voltage: num(r.voltage_avg, 380), unbalance_mm_s: 0 },
    actuators: { main_fan: true, booster_fan_pct: 0, aux_oil_pump: false, unload_pressure_bar: 7.5, speed_rpm: 1460,
      ...(r.actuators || {}) },
    controller_warnings: r.controller_warnings || [], current_a: phases(r.current_a, 0),
    voltage_v: phases(r.voltage_v, 380),
  }
}

// ------------------------------------------------------------------ drawing updates (ported from the twin UI)
const $ = (id: string) => document.getElementById(id)
const clamp01 = (x: number) => Math.max(0, Math.min(1, x))
const mix = (c1: string, c2: string, k: number) => {
  const p = (c: string) => [1, 3, 5].map(i => parseInt(c.slice(i, i + 2), 16))
  const a = p(c1), b = p(c2)
  return '#' + a.map((v, i) => Math.round(v + (b[i] - v) * k).toString(16).padStart(2, '0')).join('')
}
const ramp = (k: number, cold: string, warm: string, hot: string) => k < 0.5 ? mix(cold, warm, k * 2) : mix(warm, hot, (k - 0.5) * 2)
const setAttr = (id: string, name: string, value: string) => { const el = $(id); if (el) el.setAttribute(name, value) }
const setOpacity = (id: string, v: number) => { const el = $(id) as HTMLElement | null; if (el) el.style.opacity = String(v) }

type Fx = { shake: number; rpm: number; pressureK: number }

function paint(d: any, fx: Fx) {
  if (!$('needle')) return
  const a = d.actuators, f = d.faults || {}
  const tag = (id: string, text: string, alarm: number) => {
    const el = $(id); if (!el) return
    el.textContent = text
    ;(el as unknown as SVGElement).style.fill = alarm === 2 ? '#FCA5A5' : alarm === 1 ? '#FCD34D' : '#7CF5C4'
  }
  const maxAmp = Math.max(...d.current_a)
  tag('t-motor', `${d.rpm.toFixed(0)} rpm  ${maxAmp.toFixed(0)} A`, d.rpm > 2400 || d.overload_relay_pct > 70 ? 2 : d.rpm > 1800 ? 1 : 0)
  tag('t-dis', `Disch ${d.discharge_temp_c.toFixed(0)} °C`, d.discharge_temp_c > 105 ? 2 : d.discharge_temp_c > 95 ? 1 : 0)
  tag('t-oil', `Oil ${d.oil_temp_c.toFixed(0)} °C`, d.oil_temp_c > 90 ? 2 : d.oil_temp_c > 82 ? 1 : 0)
  tag('t-cool', `Cooling ${(d.cooler_heat_kw ?? 0).toFixed(1)} kW`, 0)
  tag('t-filter', `ΔP ${(d.inlet_dp_mbar ?? 0).toFixed(0)} mbar`, d.inlet_dp_mbar > 60 ? 1 : 0)
  tag('t-press', `${d.pressure_bar.toFixed(2)} bar`, d.pressure_bar > 9 ? 2 : 0)
  setAttr('needle', 'transform', `rotate(${-120 + Math.min(d.pressure_bar, 10) / 10 * 240} 1110 236)`)
  setAttr('dirt', 'opacity', ((f.cooler_fouling || 0) * 0.55).toFixed(2))
  setAttr('filter', 'opacity', (1 - 0.35 * (f.filter_clog || 0)).toFixed(2))
  const oilH = 41 * (1 - 0.75 * (f.oil_low || 0))
  setAttr('oil-level', 'height', oilH.toFixed(1)); setAttr('oil-level', 'y', (341 - oilH).toFixed(1))
  setAttr('aux-pump', 'fill', a.aux_oil_pump ? '#E85D1A' : '#6B7280')
  const mode = $('panel-mode')
  if (mode) { mode.textContent = d.mode; (mode as unknown as SVGElement).style.fill = d.mode === 'TRIPPED' ? '#FCA5A5' : '#7CF5C4' }
  const press = $('panel-press'); if (press) press.textContent = `${d.pressure_bar.toFixed(1)} bar`
  const running = RUNNING.includes(d.mode)
  setAttr('lamp-run', 'fill', running ? '#22C55E' : '#1F3D2A')
  setAttr('lamp-warn', 'fill', d.controller_warnings.length ? '#FACC15' : '#4A3B10')
  setAttr('lamp-trip', 'fill', d.mode === 'TRIPPED' ? '#EF4444' : '#4A1414')
  setOpacity('shaft', d.rpm > 50 ? 0.9 : 0)
  const loaded = d.mode === 'LOADED'
  ;['air1', 'air2', 'air3'].forEach(id => setOpacity(id, loaded ? 0.9 : 0.08))
  setOpacity('air4', (d.demand_m3min ?? 0) > 0.05 ? 0.9 : 0.1)
  setOpacity('oil', d.rpm > 100 ? 0.9 : 0.1)

  // colours react to the physics: motor heat, pressure glow, supply voltage and vibration zone
  const amps = maxAmp / 68
  const motorK = clamp01(Math.max((d.rpm - 1600) / 1300, (amps - 1.05) / 0.9, (d.winding_temp_c - 95) / 55, (d.overload_relay_pct || 0) / 110))
  setAttr('motor-heat', 'opacity', (0.78 * motorK).toFixed(2))
  const pk = clamp01((d.pressure_bar - 8.5) / 3.5)
  fx.pressureK = pk
  setAttr('airend-heat', 'opacity', (0.65 * clamp01(Math.max(pk, (d.discharge_temp_c - 92) / 18))).toFixed(2))
  setAttr('sep-heat', 'opacity', (0.55 * clamp01(Math.max(pk, (d.oil_temp_c - 82) / 18))).toFixed(2))
  setAttr('sep-glow', 'opacity', (0.9 * pk).toFixed(2))
  setAttr('tank-glow', 'opacity', (0.95 * pk).toFixed(2))
  document.querySelectorAll<SVGElement>('#machine .pb').forEach(el => { el.style.stroke = ramp(pk, '#C3C9D1', '#F59E0B', '#DC2626') })
  const dv = (d.volt - 380) / 380
  const vk = clamp01((Math.abs(dv) - 0.03) / 0.09)
  setAttr('cable', 'stroke', dv >= 0 ? ramp(vk, '#2B2F36', '#F59E0B', '#EF4444') : ramp(vk, '#2B2F36', '#60A5FA', '#7C3AED'))
  setAttr('cable-glow', 'stroke', dv >= 0 ? '#FACC15' : '#60A5FA')
  setAttr('cable-glow', 'opacity', (0.9 * vk).toFixed(2))
  setAttr('tbox', 'fill', ramp(vk, '#2E4C7C', dv >= 0 ? '#F59E0B' : '#60A5FA', dv >= 0 ? '#EF4444' : '#7C3AED'))
  setAttr('brg-cover', 'fill', ({ A: '#9AA3AE', B: '#E5C04B', C: '#F28C28', D: '#E0261B' } as any)[d.vibration_zone] || '#9AA3AE')
  fx.shake = Math.min(3.5, Math.max(0, d.vibration_mm_s - 2.3) * 0.32)
  fx.rpm = d.rpm
}

// ------------------------------------------------------------------ controls
function RangeControl({ label, unit, min, max, step, value, digits, hint, disabled, onCommit }: {
  label: string; unit: string; min: number; max: number; step: number; value: number; digits: number
  hint?: [string, string, string]; disabled?: boolean; onCommit: (v: number) => void
}) {
  const [draft, setDraft] = useState<number | null>(null)
  const sent = useRef<number | null>(null)
  useEffect(() => {
    if (sent.current !== null && Math.abs(value - sent.current) <= step / 2) { sent.current = null; setDraft(null) }
  }, [value, step])
  const shown = draft ?? value
  const commit = () => {
    if (draft === null) return
    sent.current = draft
    onCommit(draft)
    window.setTimeout(() => { if (sent.current !== null) { sent.current = null; setDraft(null) } }, 3000)
  }
  return (
    <div className="ctrl">
      <div className="ctrl-top"><span>{label}</span><b>{shown.toFixed(digits)} {unit}</b></div>
      <input type="range" min={min} max={max} step={step} value={shown} disabled={disabled}
        onChange={e => setDraft(parseFloat(e.target.value))} onPointerUp={commit} onKeyUp={commit} onBlur={commit} />
      {hint && <div className="ctrl-range"><span>{hint[0]}</span><span>{hint[1]}</span><span>{hint[2]}</span></div>}
    </div>
  )
}

function metricState(bad: boolean, warn: boolean) { return bad ? 'bad' : warn ? 'warn' : '' }

export default function SimulationPage() {
  const { pkt } = useLive()
  const d = twinView(pkt)
  const edge = pkt?.source === 'edge'
  const lastRef = useRef<any>(null)
  const fxRef = useRef<Fx>({ shake: 0, rpm: 0, pressureK: 0 })
  const [pressed, setPressed] = useState('')
  const [error, setError] = useState('')

  lastRef.current = d
  useEffect(() => { if (d) paint(d, fxRef.current) })

  // rotating fans, moving shaft stripes, machine shake and receiver flash
  useEffect(() => {
    const angle = { fan: 0, boost: 0 }
    let shaftY = 0, vibPhase = 0, prev = performance.now(), raf = 0
    const frame = (now: number) => {
      const dt = (now - prev) / 1000; prev = now
      const last = lastRef.current, fx = fxRef.current
      if (last && $('fan-main')) {
        const a = last.actuators
        const running = RUNNING.includes(last.mode)
        const fan = a.main_fan && running ? 1 - ((last.faults || {}).main_fan_failure || 0) : 0
        angle.fan += 540 * fan * dt; angle.boost += 720 * (a.booster_fan_pct / 100) * dt
        ;($('fan-main') as HTMLElement).style.transform = `rotate(${angle.fan}deg)`
        const boost = $('fan-boost') as HTMLElement | null
        if (boost) boost.style.transform = `rotate(${angle.boost}deg)`
      }
      if ($('g-motor')) {
        shaftY = (shaftY + fx.rpm / 60 * 14 * 0.35 * dt) % 20
        setAttr('pShaft', 'patternTransform', `translate(0 ${shaftY.toFixed(2)})`)
        const amp = fx.shake, f = Math.min(9, Math.max(2.5, fx.rpm / 60 * 0.18))
        vibPhase += 2 * Math.PI * f * dt
        for (const [id, lag, k] of [['g-motor', 0, 1.0], ['g-airend', 0.9, 0.75]] as const) {
          const el = $(id); if (!el) continue
          if (amp < 0.05) { el.removeAttribute('transform'); continue }
          const x = amp * k * Math.sin(vibPhase - lag), y = 0.35 * amp * k * Math.sin(2 * (vibPhase - lag) + 0.6)
          el.setAttribute('transform', `translate(${x.toFixed(2)} ${y.toFixed(2)})`)
        }
        const flash = fx.pressureK > 0.6 ? 0.18 + 0.18 * Math.sin(now / 120) : 0
        setAttr('tank-heat', 'opacity', flash.toFixed(2))
      }
      raf = requestAnimationFrame(frame)
    }
    raf = requestAnimationFrame(frame)
    return () => cancelAnimationFrame(raf)
  }, [])

  const send = async (path: string, body: unknown) => {
    setError('')
    try { await postJSON(path, body) } catch (e: any) { setError(e.message) }
  }
  const press = (id: string, command: string) => {
    setPressed(id); window.setTimeout(() => setPressed(''), 600)
    send(`/api/machine/${command}`, {})
  }
  const act = (values: Record<string, unknown>) => send('/api/twin/actuators', { source: 'operator', ...values })
  const env = (values: Record<string, unknown>) => send('/api/twin/environment', values)

  const running = d ? RUNNING.includes(d.mode) : false
  const level = pkt?.detection?.level || 'NORMAL'
  const ls = LEVEL_STYLE[level] || LEVEL_STYLE.NORMAL
  const a = d?.actuators || {}, e = d?.environment || {}
  const locked = edge || !d

  // the cards show what the sensors measured; a sensor that is not reporting shows "–"
  const m = pkt?.reading
  const gt = (v: any, limit: number) => isNum(v) && v > limit
  const volt = m?.voltage_avg
  const phase = (i: number) => (Array.isArray(m?.voltage_v) ? fx(m.voltage_v[i], 0) : '–')
  const amps = Array.isArray(m?.current_a) && m.current_a.every(isNum) ? fx(Math.max(...m.current_a), 0) : '–'
  const zone = pkt?.detection?.vibration_zone || 'A'
  const metrics = m ? [
    { label: 'Vibration', value: fx(m.vibration_mm_s, 2), unit: 'mm/s', st: metricState(zone === 'D', zone === 'C'),
      sub: `ISO 20816 zone ${zone} · ${ZONE_WORD[zone] || ''}` },
    { label: 'Pressure', value: fx(m.pressure_bar, 2), unit: 'bar', st: metricState(gt(m.pressure_bar, 11), gt(m.pressure_bar, 9.5)),
      sub: `setpoint ${fx(num(a.unload_pressure_bar, 7.5), 1)} bar · ${String(m.mode || '').toLowerCase()}` },
    { label: 'Voltage', value: fx(volt, 0), unit: 'V',
      st: metricState(isNum(volt) && Math.abs(volt - 380) > 38, isNum(volt) && Math.abs(volt - 380) > 23),
      sub: `L1 ${phase(0)} · L2 ${phase(1)} · L3 ${phase(2)}` },
    { label: 'Rotation', value: fx(m.rpm, 0), unit: 'rpm',
      st: metricState(gt(m.rpm, 2400) || gt(m.overload_relay_pct, 70), gt(m.rpm, 1800) || gt(m.overload_relay_pct, 30)),
      sub: `setpoint ${fx(num(a.speed_rpm, 1460), 0)} rpm · motor ${amps} A` },
    { label: 'Oil temperature', value: fx(m.oil_temp_c), unit: '°C', st: metricState(gt(m.oil_temp_c, 95), gt(m.oil_temp_c, 88)),
      sub: `ambient ${fx(m.ambient_c, 0)} °C` },
    { label: 'Discharge temperature', value: fx(m.discharge_temp_c), unit: '°C',
      st: metricState(gt(m.discharge_temp_c, 106), gt(m.discharge_temp_c, 100)), sub: 'trips at 110 °C' },
    { label: 'Motor winding', value: fx(m.winding_temp_c), unit: '°C',
      st: metricState(gt(m.winding_temp_c, 140), gt(m.winding_temp_c, 125)), sub: 'class F insulation' },
    { label: 'Power', value: fx(m.power_kw), unit: 'kW', st: '',
      sub: `run hours ${isNum(m.run_hours) ? m.run_hours.toLocaleString('en-IN', { maximumFractionDigits: 0 }) : '–'}` },
  ] : []

  return (
    <div className="page sim-page">
      <PageHeader title="Simulation"
        subtitle={edge ? 'Digital twin mirroring the real compressor from the Raspberry Pi sensors'
          : 'Digital twin of a 37 kW oil-injected screw air compressor. Every reading comes from its physics model.'}
        right={<Link to="/dashboard" className="level-pill" style={{ background: ls.bg, color: ls.fg }}>{ls.label}</Link>} />

      {d?.mode === 'TRIPPED' && (
        <div className="trip-banner">
          <span>Safety trip: {d.trip_reason || ''}. The machine stays stopped until the owner resets it.</span>
          {!edge && <button className="btn" onClick={() => press('reset', 'reset')}>Owner reset</button>}
        </div>
      )}
      {error && <div className="error-banner">{error}</div>}

      <div className="sim-grid">
        <section className="card sim-controls">
          {edge && <p className="help">Controls are on the compressor itself. This view only mirrors the live sensors.</p>}
          <div className="sec">
            <h3>Machine control <span className="ctl-tag owner">owner only</span></h3>
            <div className="row">
              <button className={`btn ctl ${running ? 'on-green' : ''} ${pressed === 'start' ? 'pressed' : ''}`} disabled={locked}
                onClick={() => press('start', 'start')}><Play size={15} /> {d?.mode === 'STARTING' ? 'Starting' : running ? 'Running' : 'Start'}</button>
              <button className={`btn ctl ${d?.mode === 'STOPPED' ? 'on-red' : ''} ${pressed === 'stop' ? 'pressed' : ''}`} disabled={locked}
                onClick={() => press('stop', 'stop')}><Square size={14} /> {d?.mode === 'STOPPED' ? 'Stopped' : 'Stop'}</button>
              <button className={`btn ctl ${d?.mode === 'TRIPPED' ? 'on-amber' : 'muted'} ${pressed === 'reset' ? 'pressed' : ''}`} disabled={locked}
                onClick={() => press('reset', 'reset')}><RotateCcw size={14} /> Reset trip</button>
            </div>
          </div>

          <div className="sec">
            <h3>Machine inputs</h3>
            <RangeControl label="Rotation speed" unit="rpm" min={300} max={3000} step={10} digits={0} disabled={locked}
              value={Number(a.speed_rpm ?? 1460)} hint={['300 rpm', 'rated 1460', '3000 rpm']}
              onCommit={v => act({ speed_rpm: v })} />
            <RangeControl label="Pressure setpoint" unit="bar" min={4} max={13} step={0.1} digits={1} disabled={locked}
              value={Number(a.unload_pressure_bar ?? 7.5)} hint={['4 bar', 'rated 7.5', '13 bar']}
              onCommit={v => act({ unload_pressure_bar: v })} />
            <RangeControl label="Supply voltage" unit="V" min={300} max={440} step={1} digits={0} disabled={locked}
              value={Number(e.supply_voltage ?? 380)} hint={['300 V', 'rated 380', '440 V']}
              onCommit={v => env({ supply_voltage: v })} />
            <RangeControl label="Vibration" unit="mm/s" min={0} max={10} step={0.1} digits={1} disabled={locked}
              value={Number(e.unbalance_mm_s ?? 0)} hint={['0 mm/s', 'balanced 0', '10 mm/s']}
              onCommit={v => env({ unbalance_mm_s: v })} />
          </div>

          <div className="sec">
            <h3>Cooling and lubrication <span className="ctl-tag agent">agent controlled</span></h3>
            <div className="toggle"><span>Main cooling fan</span>
              <button className={`btn ${a.main_fan ? 'on' : ''}`} disabled={locked} onClick={() => act({ main_fan: !a.main_fan })}>
                {a.main_fan ? 'ON' : 'OFF'}</button></div>
            <RangeControl label="Booster cooling fan" unit="%" min={0} max={100} step={5} digits={0} disabled={locked}
              value={Number(a.booster_fan_pct ?? 0)} onCommit={v => act({ booster_fan_pct: v })} />
            <div className="toggle"><span>Auxiliary oil pump</span>
              <button className={`btn ${a.aux_oil_pump ? 'on' : ''}`} disabled={locked} onClick={() => act({ aux_oil_pump: !a.aux_oil_pump })}>
                {a.aux_oil_pump ? 'ON' : 'OFF'}</button></div>
          </div>
        </section>

        <div className="sim-main">
          <section className="card schematic">
            <div className="card-head">
              <h4>Live process view</h4>
              <span className="muted small">{d ? `${String(d.mode).toLowerCase()} · ${d.controller_warnings.length ? d.controller_warnings.join(', ') : 'no controller warnings'}` : 'waiting for data'}</span>
            </div>
            <MachineDrawing />
          </section>

          <section className="card">
            <h4>Sensor readings</h4>
            {d ? (
              <div className="metric-grid">
                {metrics.map(m => (
                  <div key={m.label} className={`metric ${m.st}`}>
                    <div className="metric-l">{m.label}<em>{m.st === 'bad' ? 'CRITICAL' : m.st === 'warn' ? 'HIGH' : 'NORMAL'}</em></div>
                    <div className="metric-v">{m.value} <small>{m.unit}</small></div>
                    <div className="metric-s">{m.sub}</div>
                  </div>
                ))}
              </div>
            ) : <div className="empty">Waiting for the first reading…</div>}
          </section>
        </div>
      </div>
    </div>
  )
}
