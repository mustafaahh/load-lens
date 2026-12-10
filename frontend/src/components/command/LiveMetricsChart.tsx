import {
  CartesianGrid,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { LiveTick } from '../../api/client'

export interface LiveMetricsChartProps {
  ticks: ReadonlyArray<LiveTick>
}

interface ChartDatum {
  t: number
  label: string
  served_rps: number
  p95_ms: number
}

function formatSimTimestamp(seconds: number): string {
  const clamped = Math.max(0, Math.floor(seconds))
  const mins = Math.floor(clamped / 60)
  const secs = clamped % 60
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`
}

export function LiveMetricsChart({ ticks }: LiveMetricsChartProps) {
  if (ticks.length === 0) {
    return (
      <div className="flex h-[220px] items-center justify-center font-mono text-[11px] text-muted">
        Waiting for live ticks...
      </div>
    )
  }

  const data: ChartDatum[] = ticks.map((tick) => ({
    t: tick.t,
    label: formatSimTimestamp(tick.t),
    served_rps: Math.round(tick.served_rps * 10) / 10,
    p95_ms: Math.round(tick.p95_ms * 10) / 10,
  }))

  return (
    <div className="h-[220px] w-full min-w-0">
      <ResponsiveContainer width="100%" height={220} minWidth={0}>
        <LineChart
          data={data}
          margin={{ top: 8, right: 6, left: 0, bottom: 2 }}
        >
          <CartesianGrid
            stroke="#1e232c"
            strokeDasharray="3 3"
            vertical={false}
          />
          <XAxis
            dataKey="label"
            stroke="#1e232c"
            tick={{
              fill: '#8a93a3',
              fontSize: 10,
              fontFamily: 'JetBrains Mono, monospace',
            }}
            tickLine={false}
            minTickGap={28}
          />
          <YAxis
            yAxisId="rps"
            stroke="#1e232c"
            width={42}
            domain={[0, 'auto']}
            tick={{
              fill: '#3b82f6',
              fontSize: 10,
              fontFamily: 'JetBrains Mono, monospace',
            }}
            tickLine={false}
          />
          <YAxis
            yAxisId="latency"
            orientation="right"
            stroke="#1e232c"
            width={44}
            domain={[0, 'auto']}
            tick={{
              fill: '#f5f7fa',
              fontSize: 10,
              fontFamily: 'JetBrains Mono, monospace',
            }}
            tickLine={false}
          />
          <Tooltip
            contentStyle={{
              backgroundColor: '#11141a',
              border: '1px solid #1e232c',
              borderRadius: '8px',
              fontFamily: 'JetBrains Mono, monospace',
              fontSize: '11px',
              color: '#f5f7fa',
            }}
            labelStyle={{ color: '#8a93a3', marginBottom: '4px' }}
          />
          <Line
            yAxisId="rps"
            type="monotone"
            dataKey="served_rps"
            name="Served (req/s)"
            stroke="#3b82f6"
            strokeWidth={2}
            dot={false}
            isAnimationActive={false}
          />
          <Line
            yAxisId="latency"
            type="monotone"
            dataKey="p95_ms"
            name="p95 latency (ms)"
            stroke="#ffffff"
            strokeWidth={2}
            dot={false}
            isAnimationActive={false}
          />
        </LineChart>
      </ResponsiveContainer>
    </div>
  )
}
