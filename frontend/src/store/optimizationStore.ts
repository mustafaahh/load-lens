import { create } from 'zustand'
import type {
  CapacityResponse,
  CompareResponse,
  RecommendResponse,
  ReportCreateResponse,
  RunResponse,
} from '../api/client'

export type RecommendGoal = 'lowest_latency' | 'fewest_errors' | 'fairest'

export interface AutoscaleComparisonState {
  off: CompareResponse
  on: CompareResponse
}

export interface OptimizationStoreState {
  syncedRunId: number | null

  autoscaleEnabled: boolean
  scaleUpPct: number
  scaleDownPct: number
  cooldownInput: string
  minServersInput: string
  maxServersInput: string
  autoscaleCompare: AutoscaleComparisonState | null

  targetLoadInput: string
  capacityResult: CapacityResponse | null

  goal: RecommendGoal
  recommendation: RecommendResponse | null

  lastReport: ReportCreateResponse | null

  syncFromRun: (run: RunResponse) => void
  setAutoscaleEnabled: (enabled: boolean) => void
  setScaleUpPct: (pct: number) => void
  setScaleDownPct: (pct: number) => void
  setCooldownInput: (val: string) => void
  setMinServersInput: (val: string) => void
  setMaxServersInput: (val: string) => void
  setAutoscaleCompare: (result: AutoscaleComparisonState | null) => void

  setTargetLoadInput: (val: string) => void
  setCapacityResult: (result: CapacityResponse | null) => void

  setGoal: (goal: RecommendGoal) => void
  setRecommendation: (result: RecommendResponse | null) => void

  setLastReport: (report: ReportCreateResponse | null) => void
}

function clampPct(raw: number, min: number, max: number): number {
  if (!Number.isFinite(raw)) {
    return min
  }
  return Math.max(min, Math.min(max, Math.round(raw)))
}

export const useOptimizationStore = create<OptimizationStoreState>((set) => ({
  syncedRunId: null,

  autoscaleEnabled: false,
  scaleUpPct: 75,
  scaleDownPct: 30,
  cooldownInput: '10',
  minServersInput: '2',
  maxServersInput: '8',
  autoscaleCompare: null,

  targetLoadInput: '600',
  capacityResult: null,

  goal: 'lowest_latency',
  recommendation: null,

  lastReport: null,

  syncFromRun: (run) =>
    set((state) => {
      if (state.syncedRunId === run.id) {
        return state
      }
      const policy = run.config.autoscale
      return {
        syncedRunId: run.id,
        autoscaleEnabled: policy.enabled,
        scaleUpPct: clampPct(policy.scale_up_util * 100, 50, 95),
        scaleDownPct: clampPct(policy.scale_down_util * 100, 10, 50),
        cooldownInput: String(policy.cooldown_s),
        minServersInput: String(policy.min_servers),
        maxServersInput: String(policy.max_servers),
        autoscaleCompare: null,
        recommendation: null,
      }
    }),

  setAutoscaleEnabled: (autoscaleEnabled) => set({ autoscaleEnabled }),
  setScaleUpPct: (scaleUpPct) => set({ scaleUpPct }),
  setScaleDownPct: (scaleDownPct) => set({ scaleDownPct }),
  setCooldownInput: (cooldownInput) => set({ cooldownInput }),
  setMinServersInput: (minServersInput) => set({ minServersInput }),
  setMaxServersInput: (maxServersInput) => set({ maxServersInput }),
  setAutoscaleCompare: (autoscaleCompare) => set({ autoscaleCompare }),

  setTargetLoadInput: (targetLoadInput) => set({ targetLoadInput }),
  setCapacityResult: (capacityResult) => set({ capacityResult }),

  setGoal: (goal) => set({ goal }),
  setRecommendation: (recommendation) => set({ recommendation }),

  setLastReport: (lastReport) => set({ lastReport }),
}))
