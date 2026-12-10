import type { ServerLiveStat } from '../../api/client'

export interface TrafficTopologyProps {
  servers: ReadonlyArray<ServerLiveStat>
  algorithmLabel: string
  isRunning: boolean
}

export function TrafficTopology({
  servers,
  algorithmLabel,
  isRunning,
}: TrafficTopologyProps) {
  const count = servers.length
  const viewHeight = Math.max(300, count * 42)
  const centerY = viewHeight / 2
  const yPadding = 30

  return (
    <svg
      role="img"
      aria-label="Live traffic topology"
      viewBox={`0 0 620 ${viewHeight}`}
      className="block h-[300px] w-full"
    >
      <rect
        x={16}
        y={centerY - 20}
        width={80}
        height={40}
        rx={8}
        fill="#171b23"
        stroke="#1e232c"
      />
      <text
        x={56}
        y={centerY + 4}
        fill="#8a93a3"
        fontFamily="JetBrains Mono, ui-monospace, monospace"
        fontSize={11}
        textAnchor="middle"
      >
        clients
      </text>

      <path
        className={isRunning ? 'll-flow' : undefined}
        d={`M96 ${centerY}H196`}
        stroke="#3b82f6"
        strokeWidth={3}
        strokeDasharray="6 10"
        fill="none"
      />

      <rect
        x={196}
        y={centerY - 35}
        width={136}
        height={70}
        rx={12}
        fill="#14233f"
        stroke="#3b82f6"
      />
      <text
        x={264}
        y={centerY - 5}
        fill="#f5f7fa"
        fontFamily="JetBrains Mono, ui-monospace, monospace"
        fontSize={12}
        fontWeight={600}
        textAnchor="middle"
      >
        LOAD BALANCER
      </text>
      <text
        x={264}
        y={centerY + 14}
        fill="#8a93a3"
        fontFamily="JetBrains Mono, ui-monospace, monospace"
        fontSize={10}
        textAnchor="middle"
      >
        {algorithmLabel}
      </text>

      {count === 0 ? (
        <text
          x={480}
          y={centerY + 4}
          fill="#8a93a3"
          fontFamily="JetBrains Mono, ui-monospace, monospace"
          fontSize={11}
        >
          No servers
        </text>
      ) : (
        servers.map((srv, index) => {
          const y =
            count > 1
              ? yPadding + (index * (viewHeight - yPadding * 2)) / (count - 1)
              : centerY
          const isDown = !srv.actually_up
          const isOverloaded = !isDown && (srv.utilization > 1 || !srv.healthy)
          const strokeColor = isDown
            ? '#ef4444'
            : isOverloaded
              ? '#f59e0b'
              : '#3b82f6'
          const clampedShare = Math.max(0, Math.min(1, srv.traffic_share))
          const lineThickness = isDown ? 1.5 : 1 + clampedShare * 14
          const utilText = isDown
            ? 'DOWN'
            : `${Math.round(srv.utilization * 100)}%`

          return (
            <g
              key={srv.server_id}
              data-server-id={srv.server_id}
              data-node-color={strokeColor}
            >
              <path
                className={!isDown && isRunning ? 'll-flow' : undefined}
                d={`M332 ${centerY}C402 ${centerY} 402 ${y} 470 ${y}`}
                stroke={strokeColor}
                strokeWidth={lineThickness}
                strokeDasharray={isDown ? '2 6' : '6 10'}
                fill="none"
                opacity={0.85}
              />
              <rect
                x={470}
                y={y - 16}
                width={134}
                height={32}
                rx={8}
                fill="#11141a"
                stroke={strokeColor}
              />
              <text
                x={482}
                y={y + 4}
                fill="#f5f7fa"
                fontFamily="JetBrains Mono, ui-monospace, monospace"
                fontSize={11}
              >
                {srv.name}
              </text>
              <text
                x={594}
                y={y + 4}
                fill={strokeColor}
                fontFamily="JetBrains Mono, ui-monospace, monospace"
                fontSize={11}
                textAnchor="end"
              >
                {utilText}
              </text>
            </g>
          )
        })
      )}
    </svg>
  )
}
