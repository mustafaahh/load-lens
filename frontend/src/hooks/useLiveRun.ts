import { useCallback, useEffect, useRef, useState } from 'react'
import { getWsUrl } from '../api/client'
import type { AlgorithmId, WsMessage } from '../api/client'
import { useLiveStore } from '../store/liveStore'
import type {
  ControlAction,
  SimulationSpeed,
  WsConnectionStatus,
} from '../store/liveStore'

export interface UseLiveRunResult {
  send: (
    actionOrPayload: ControlAction | ControlAction['action'],
    params?: Record<string, unknown>,
  ) => boolean
  wsStatus: WsConnectionStatus
  reconnect: () => void
}

const MAX_RECONNECT_DELAY_MS = 10_000
const BASE_RECONNECT_DELAY_MS = 1_000

function normalizeControlPayload(
  actionOrPayload: ControlAction | ControlAction['action'],
  params?: Record<string, unknown>,
): ControlAction {
  if (typeof actionOrPayload === 'string') {
    return { action: actionOrPayload, ...params } as ControlAction
  }
  return actionOrPayload
}

function applyOptimisticUpdate(payload: ControlAction): void {
  const store = useLiveStore.getState()
  switch (payload.action) {
    case 'pause':
      store.setRunState('paused')
      break
    case 'resume':
      store.setRunState('running')
      break
    case 'set_speed':
      store.setSpeed(payload.value as SimulationSpeed)
      break
    case 'set_algorithm':
      store.setAlgorithm(payload.value as AlgorithmId)
      break
    case 'reset':
      store.resetRunData()
      break
    default:
      break
  }
}

export function useLiveRun(runId: number | null): UseLiveRunResult {
  const wsStatus = useLiveStore((s) => s.wsStatus)
  const wsRef = useRef<WebSocket | null>(null)
  const [reconnectNonce, setReconnectNonce] = useState(0)

  const send = useCallback(
    (
      actionOrPayload: ControlAction | ControlAction['action'],
      params?: Record<string, unknown>,
    ): boolean => {
      const socket = wsRef.current
      if (!socket || socket.readyState !== WebSocket.OPEN) {
        return false
      }
      const payload = normalizeControlPayload(actionOrPayload, params)
      socket.send(JSON.stringify(payload))
      applyOptimisticUpdate(payload)
      return true
    },
    [],
  )

  const reconnect = useCallback(() => {
    setReconnectNonce((n) => n + 1)
  }, [])

  useEffect(() => {
    useLiveStore.getState().setSendControl(send)
    return () => {
      useLiveStore.getState().setSendControl(null)
    }
  }, [send])

  useEffect(() => {
    if (runId === null) {
      useLiveStore.getState().setWsStatus('disconnected')
      return
    }

    const currentState = useLiveStore.getState().runState
    if (currentState === 'finished') {
      useLiveStore.getState().setWsStatus('disconnected')
      return
    }

    let disposed = false
    let attempt = 0
    let connectTimer: number | null = null
    let retryTimer: number | null = null
    let activeSocket: WebSocket | null = null

    const clearTimers = () => {
      if (connectTimer !== null) {
        window.clearTimeout(connectTimer)
        connectTimer = null
      }
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer)
        retryTimer = null
      }
    }

    const scheduleReconnect = () => {
      if (disposed) {
        return
      }
      if (useLiveStore.getState().runState === 'finished') {
        useLiveStore.getState().setWsStatus('disconnected')
        return
      }
      const delay = Math.min(
        MAX_RECONNECT_DELAY_MS,
        BASE_RECONNECT_DELAY_MS * 2 ** attempt,
      )
      attempt += 1
      useLiveStore.getState().setWsStatus('reconnecting')
      retryTimer = window.setTimeout(() => {
        retryTimer = null
        connect()
      }, delay)
    }

    const connect = () => {
      if (disposed) {
        return
      }
      if (useLiveStore.getState().runState === 'finished') {
        useLiveStore.getState().setWsStatus('disconnected')
        return
      }

      useLiveStore
        .getState()
        .setWsStatus(attempt > 0 ? 'reconnecting' : 'connecting')

      const socket = new WebSocket(getWsUrl(`/ws/runs/${runId}`))
      activeSocket = socket
      wsRef.current = socket

      socket.onopen = () => {
        if (disposed || activeSocket !== socket) {
          socket.close(1000, 'superseded')
          return
        }
        attempt = 0
        const store = useLiveStore.getState()
        store.setWsStatus('connected')
        store.setError(null)
      }

      socket.onmessage = (event: MessageEvent<string>) => {
        if (disposed || activeSocket !== socket) {
          return
        }
        let parsed: WsMessage
        try {
          parsed = JSON.parse(event.data) as WsMessage
        } catch {
          return
        }

        if (parsed.type === 'tick') {
          useLiveStore.getState().pushTick(parsed)
        } else if (parsed.type === 'error') {
          useLiveStore.getState().setError(parsed.message)
        }
      }

      socket.onerror = () => {
        if (disposed || activeSocket !== socket) {
          return
        }
        useLiveStore.getState().setWsStatus('error')
      }

      socket.onclose = (event: CloseEvent) => {
        if (wsRef.current === socket) {
          wsRef.current = null
        }
        if (activeSocket === socket) {
          activeSocket = null
        }
        if (disposed) {
          return
        }

        const isNormalOrRejected = event.code === 1000 || event.code === 1008
        if (
          isNormalOrRejected ||
          useLiveStore.getState().runState === 'finished'
        ) {
          useLiveStore.getState().setWsStatus('disconnected')
          return
        }

        scheduleReconnect()
      }
    }

    // Defer initial open by one macrotask so StrictMode unmount/remount aborts before opening.
    connectTimer = window.setTimeout(() => {
      connectTimer = null
      connect()
    }, 0)

    return () => {
      disposed = true
      clearTimers()
      const socket = activeSocket
      activeSocket = null
      if (wsRef.current === socket) {
        wsRef.current = null
      }
      if (
        socket &&
        (socket.readyState === WebSocket.OPEN ||
          socket.readyState === WebSocket.CONNECTING)
      ) {
        socket.close(1000, 'cleanup')
      }
    }
  }, [runId, reconnectNonce])

  return { send, wsStatus, reconnect }
}
