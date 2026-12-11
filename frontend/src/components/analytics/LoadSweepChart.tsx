import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts'
import type { AlgorithmId, SweepPoint, SweepResponse } from '../../api/client'
import { ALGORITHM_META } from './algorithmMeta'

export interface LoadSweepChartProps {
  sweep: SweepResponse
}

interface SweepPointMeta {
  p95_ms: number
  true_p95_ms: number
  error_rate: number
}

interface SweepChartDatum {
  load_rps: number
  round_robin: number | null
  weighted_round_robin: number | null
  least_connections: number | null
  random: number | null
  meta: Partial<Record<AlgorithmId, SweepPointMeta>>
}

interface BreakingPointMarker {
  algorithmId: AlgorithmId
  label: string
  shortLabel: string
  color: string
  loadRps: number
  overlapIndex: number
  isNearRightEdge: boolean
}

function buildChartData(sweep: SweepResponse): SweepChartDatum[] {
  const pointLookup: Record<AlgorithmId, Map<number, SweepPoint>> = {
    round_robin: new Map(),
    weighted_round_robin: new Map(),
    least_connections: new Map(),
    random: new Map(),
  }

  for (const algo of ALGORITHM_META) {
    const points = sweep.results[algo.id]?.points ?? []
    for (const pt of points) {
      pointLookup[algo.id].set(pt.load_rps, pt)
    }
  }

  return sweep.load_levels.map((loadRps) => {
    const rr = pointLookup.round_robin.get(loadRps)
    const wrr = pointLookup.weighted_round_robin.get(loadRps)
    const lc = pointLookup.least_connections.get(loadRps)
    const rnd = pointLookup.random.get(loadRps)

    const meta: Partial<Record<AlgorithmId, SweepPointMeta>> = {}
    const assignMeta = (id: AlgorithmId, pt: SweepPoint | undefined) => {
      if (pt) {
        meta[id] = {
          p95_ms: pt.p95_ms,
          true_p95_ms: pt.true_p95_ms,
          error_rate: pt.error_rate,
        }
      }
    }
    assignMeta('round_robin', rr)
    assignMeta('weighted_round_robin', wrr)
    assignMeta('least_connections', lc)
    assignMeta('random', rnd)

    return {
      load_rps: loadRps,
      round_robin: rr ? Math.round(rr.p95_ms * 10) / 10 : null,
      weighted_round_robin: wrr ? Math.round(wrr.p95_ms * 10) / 10 : null,
      least_connections: lc ? Math.round(lc.p95_ms * 10) / 10 : null,
      random: rnd ? Math.round(rnd.p95_ms * 10) / 10 : null,
      meta,
    }
  })
}

function buildBreakingMarkers(sweep: SweepResponse): BreakingPointMarker[] {
  const minLoad = sweep.load_levels[0] ?? 0
  const maxLoad = sweep.load_levels[sweep.load_levels.length - 1] ?? minLoad
  const span = maxLoad - minLoad
  const nearThreshold = span > 0 ? span * 0.14 : 0
  const placed: Array<{ loadRps: number; row: number }> = []
  const markers: BreakingPointMarker[] = []

  for (const algo of ALGORITHM_META) {
    const bp = sweep.results[algo.id]?.breaking_point_rps ?? null
    if (bp === null) {
      continue
    }
    const usedRows = new Set(
      placed
        .filter((p) => Math.abs(p.loadRps - bp) <= nearThreshold)
        .map((p) => p.row),
    )
    let overlapIndex = 0
    while (usedRows.has(overlapIndex)) {
      overlapIndex += 1
    }
    placed.push({ loadRps: bp, row: overlapIndex })
    const isNearRightEdge = span > 0 && bp >= minLoad + span * 0.72

    markers.push({
      algorithmId: algo.id,
      label: algo.label,
      shortLabel: algo.shortLabel,
      color: algo.color,
      loadRps: bp,
      overlapIndex,
      isNearRightEdge,
    })
  }

  return markers
}

interface CustomTooltipInput {
  active?: boolean
  payload?: ReadonlyArray<{ payload?: SweepChartDatum }>
}

function SweepTooltip({ active, payload }: CustomTooltipInput) {
  if (!active || !payload || payload.length === 0) {
    return null
  }
  const datum = payload[0]?.payload
  if (!datum) {
    return null
  }

  return (
    <div className="rounded-[8px] border border-border bg-panel px-3 py-2 font-mono text-[11px] text-text shadow-lg">
      <div className="mb-1.5 border-b border-border pb-1 text-muted">
        {datum.load_rps} req/s
      </div>
      <div className="flex flex-col gap-1">
        {ALGORITHM_META.map((algo) => {
          const stats = datum.meta[algo.id]
          if (!stats) {
            return null
          }
          const isCapped = stats.true_p95_ms > stats.p95_ms + 0.5
          return (
            <div
              key={algo.id}
              className="flex items-center justify-between gap-4 tabular-nums"
            >
              <span className="inline-flex items-center gap-1.5">
                <span
                  aria-hidden="true"
                  className="h-2 w-2 rounded-full"
                  style={{ backgroundColor: algo.color }}
                />
                <span style={{ color: algo.color }}>{algo.label}</span>
              </span>
              <span className="text-text">
                {stats.p95_ms.toFixed(1)} ms
                {isCapped ? ` (${Math.round(stats.true_p95_ms)})` : ''} ·{' '}
                {(stats.error_rate * 100).toFixed(1)}% err
              </span>
            </div>
          )
        })}
      </div>
    </div>
  )
}

export function LoadSweepChart({ sweep }: LoadSweepChartProps) {
  const data = buildChartData(sweep)
  if (data.length === 0) {
    return (
      <div className="flex h-[270px] items-center justify-center font-mono text-[11px] text-muted">
        No load sweep data points returned.
      </div>
    )
  }

  const markers = buildBreakingMarkers(sweep)
  const singlePoint = data.length === 1
  const singleLoad = data[0]?.load_rps ?? 0

  return (
    <div className="flex flex-col gap-2.5">
      <div className="h-[280px] w-full min-w-0" data-testid="load-sweep-chart">
        <ResponsiveContainer width="100%" height={280} minWidth={0}>
          <LineChart
            data={data}
            margin={{ top: 14, right: 16, left: 6, bottom: 16 }}
          >
            <CartesianGrid
              stroke="#1e232c"
              strokeDasharray="3 3"
              vertical={false}
            />
            <XAxis
              dataKey="load_rps"
              type="number"
              domain={
                singlePoint
                  ? [Math.max(0, singleLoad - 10), singleLoad + 10]
                  : ['dataMin', 'dataMax']
              }
              stroke="#1e232c"
              tick={{
                fill: '#8a93a3',
                fontSize: 10,
                fontFamily: 'JetBrains Mono, monospace',
              }}
              tickLine={false}
              label={{
                value: 'Load (RPS)',
                position: 'insideBottom',
                offset: -8,
                fill: '#8a93a3',
                fontSize: 11,
                fontFamily: 'JetBrains Mono, monospace',
              }}
            />
            <YAxis
              stroke="#1e232c"
              width={54}
              domain={[0, 'auto']}
              tick={{
                fill: '#8a93a3',
                fontSize: 10,
                fontFamily: 'JetBrains Mono, monospace',
              }}
              tickLine={false}
              label={{
                value: 'p95 (ms)',
                angle: -90,
                position: 'insideLeft',
                offset: 8,
                fill: '#8a93a3',
                fontSize: 11,
                fontFamily: 'JetBrains Mono, monospace',
              }}
            />
            <Tooltip
              content={(props) => (
                <SweepTooltip
                  active={props.active}
                  payload={
                    props.payload as ReadonlyArray<{
                      payload?: SweepChartDatum
                    }>
                  }
                />
              )}
            />
            <Legend
              verticalAlign="bottom"
              itemSorter={null}
              wrapperStyle={{
                fontSize: '11px',
                fontFamily: 'JetBrains Mono, monospace',
                paddingTop: '14px',
              }}
              formatter={(value: string) => (
                <span className="text-text">{value}</span>
              )}
            />

            {markers.map((marker) => (
              <ReferenceLine
                key={`bp-${marker.algorithmId}`}
                x={marker.loadRps}
                stroke={marker.color}
                strokeDasharray="4 4"
                strokeWidth={1.5}
                strokeOpacity={0.85}
                label={{
                  value: `${marker.shortLabel} ${marker.loadRps}`,
                  position: marker.isNearRightEdge
                    ? 'insideTopRight'
                    : 'insideTopLeft',
                  fill: marker.color,
                  fontSize: 10,
                  fontFamily: 'JetBrains Mono, monospace',
                  dy: 4 + marker.overlapIndex * 14,
                }}
              />
            ))}

            {ALGORITHM_META.map((algo) => (
              <Line
                key={algo.id}
                type="monotone"
                dataKey={algo.id}
                name={algo.label}
                stroke={algo.color}
                strokeWidth={2}
                dot={{ r: 2.5, fill: algo.color, strokeWidth: 0 }}
                activeDot={{
                  r: 4,
                  fill: algo.color,
                  stroke: '#11141a',
                  strokeWidth: 1.5,
                }}
                connectNulls
                isAnimationActive={false}
              />
            ))}
          </LineChart>
        </ResponsiveContainer>
      </div>

      <div
        className="flex flex-wrap items-center gap-2 border-t border-border pt-2.5 font-mono text-[11px]"
        aria-label="Breaking points summary"
      >
        <span className="text-muted">Breaking point:</span>
        {ALGORITHM_META.map((algo) => {
          const bp = sweep.results[algo.id]?.breaking_point_rps ?? null
          return (
            <span
              key={algo.id}
              className="inline-flex items-center gap-1.5 rounded-full border border-border bg-bg px-2.5 py-0.5 tabular-nums"
            >
              <span
                aria-hidden="true"
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: algo.color }}
              />
              <span style={{ color: algo.color }}>{algo.shortLabel}</span>
              <span className="text-muted">
                {bp !== null ? `${bp} RPS` : 'none'}
              </span>
            </span>
          )
        })}
      </div>
    </div>
  )
}
