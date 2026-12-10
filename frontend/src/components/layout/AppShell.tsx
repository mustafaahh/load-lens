import { useCallback, useEffect, useState } from 'react'
import { Outlet, useLocation } from 'react-router-dom'
import { api } from '../../api/client'
import { useLiveRun } from '../../hooks/useLiveRun'
import { bootstrapInitialRun, useLiveStore } from '../../store/liveStore'
import { Button } from '../ui/Button'
import { ToastContainer } from '../ui/Toast'
import type { ToastItem, ToastVariant } from '../ui/Toast'
import { Sidebar } from './Sidebar'
import { TopBar } from './TopBar'

interface PageMeta {
  title: string
  subtitle: string
}

const ROUTE_META: Record<string, PageMeta> = {
  '/': {
    title: 'Command Center',
    subtitle: 'Live view of traffic and servers',
  },
  '/lab': {
    title: 'Simulation Lab',
    subtitle: 'Build the pool and generate traffic',
  },
  '/analytics': {
    title: 'Analytics & Comparison',
    subtitle: 'Compare algorithms under load',
  },
  '/optimization': {
    title: 'Optimization & Reports',
    subtitle: 'Scale, plan and export',
  },
}

const HEALTH_POLL_INTERVAL_MS = 15_000

export function AppShell() {
  const { pathname } = useLocation()
  const runId = useLiveStore((s) => s.runId)
  const error = useLiveStore((s) => s.error)
  const { send } = useLiveRun(runId)

  const [toasts, setToasts] = useState<ToastItem[]>([])
  const [toastSeq, setToastSeq] = useState(1)

  const dismissToast = useCallback((id: string) => {
    setToasts((prev) => prev.filter((item) => item.id !== id))
  }, [])

  const notify = useCallback(
    (variant: ToastVariant, title: string, message: string) => {
      const id = `toast-${toastSeq}`
      setToastSeq((n) => n + 1)
      setToasts((prev) => [...prev.slice(-3), { id, variant, title, message }])
      window.setTimeout(() => {
        dismissToast(id)
      }, 3500)
    },
    [dismissToast, toastSeq],
  )

  useEffect(() => {
    let active = true

    const checkHealth = async () => {
      try {
        const res = await api.getHealth()
        if (active) {
          useLiveStore
            .getState()
            .setEngineStatus(res.status === 'ok' ? 'ok' : 'offline')
        }
      } catch {
        if (active) {
          useLiveStore.getState().setEngineStatus('offline')
        }
      }
    }

    void checkHealth()
    void bootstrapInitialRun()

    const timer = window.setInterval(() => {
      void checkHealth()
    }, HEALTH_POLL_INTERVAL_MS)

    return () => {
      active = false
      window.clearInterval(timer)
    }
  }, [])

  const meta = ROUTE_META[pathname] ?? ROUTE_META['/']

  return (
    <div className="grid h-full grid-cols-[208px_1fr] bg-bg text-text max-[860px]:grid-cols-1 max-[860px]:grid-rows-[auto_1fr]">
      <Sidebar />

      <main className="flex h-full min-w-0 flex-col">
        <TopBar
          title={meta.title}
          subtitle={meta.subtitle}
          sendControl={send}
          onNotify={notify}
        />

        <div className="flex-1 overflow-auto px-[18px] py-[16px]">
          {error !== null ? (
            <div
              role="alert"
              className="mb-3 flex flex-wrap items-center justify-between gap-3 rounded-panel border border-[#5a2226] bg-[#2e1214]/70 px-4 py-2.5 text-xs text-[#ff8a8a]"
            >
              <span>{error}</span>
              <Button
                size="sm"
                onClick={() => {
                  useLiveStore.getState().setError(null)
                  void bootstrapInitialRun()
                }}
              >
                Retry
              </Button>
            </div>
          ) : null}

          <Outlet />
        </div>
      </main>

      <ToastContainer items={toasts} onDismiss={dismissToast} />
    </div>
  )
}
