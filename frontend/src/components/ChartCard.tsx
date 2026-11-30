import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { fmtTime } from '../api'

interface Props {
  title: string
  unit: string
  data: any[]
  dataKey: string
  color: string
  alarm?: boolean
  limit?: number
  value?: number | string
}

export default function ChartCard({ title, unit, data, dataKey, color, alarm, limit, value }: Props) {
  return (
    <div className={`chart-card ${alarm ? 'anomaly' : ''}`}>
      <div className="chart-head">
        <h3 className="label">{title}</h3>
        <span className="chart-value">{value ?? '--'} <small>{unit}</small></span>
      </div>
      <div className="chart-body">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={data} syncId="machine" margin={{ top: 4, right: 8, bottom: 0, left: 0 }}>
            <CartesianGrid strokeDasharray="3 3" stroke="#E6DED3" vertical={false} />
            <XAxis dataKey="t" tickFormatter={fmtTime} stroke="#7A6A58" tick={{ fontSize: 11, fill: '#7A6A58' }}
              axisLine={false} tickLine={false} minTickGap={50} />
            <YAxis stroke="#7A6A58" tick={{ fontSize: 11, fill: '#7A6A58' }} domain={['auto', 'auto']}
              axisLine={false} tickLine={false} width={54} />
            <Tooltip contentStyle={{ background: '#fff', border: '1px solid #E6DED3', borderRadius: 10, color: '#2C2416' }}
              labelFormatter={l => fmtTime(l as number)} formatter={(v: any) => [`${v} ${unit}`, title]} />
            {limit !== undefined && <ReferenceLine y={limit} stroke="#C0392B" strokeDasharray="4 4" />}
            <Line type="monotone" dataKey={dataKey} stroke={color} strokeWidth={1.8} dot={false} isAnimationActive={false} />
          </LineChart>
        </ResponsiveContainer>
      </div>
    </div>
  )
}
