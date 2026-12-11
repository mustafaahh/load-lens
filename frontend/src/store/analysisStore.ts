import { create } from 'zustand'
import { api } from '../api/client'
import type {
  CompareResponse,
  ScenarioConfig,
  SweepResponse,
} from '../api/client'

export const DEFAULT_SWEEP_MIN_LOAD = 50
export const DEFAULT_SWEEP_MAX_LOAD = 500
export const DEFAULT_SWEEP_STEP = 25
export const MAX_SWEEP_LEVELS = 25

export function getScenarioAnalysisKey(scenario: ScenarioConfig): string {
  return JSON.stringify({
    name: scenario.name,
    servers: scenario.servers,
    pattern: scenario.pattern,
    pattern_params: scenario.pattern_params,
    duration_s: scenario.duration_s,
    seed: scenario.seed,
    health_interval_s: scenario.health_interval_s,
    health_threshold: scenario.health_threshold,
    sticky_sessions: scenario.sticky_sessions,
    autoscale: scenario.autoscale,
    failures: scenario.failures,
  })
}

export function validateSweepRange(
  minLoad: number,
  maxLoad: number,
  step: number,
): string | null {
  if (!Number.isFinite(minLoad) || minLoad < 0) {
    return 'Min load must be a non-negative number.'
  }
  if (!Number.isFinite(maxLoad) || maxLoad < minLoad) {
    return 'Max load must be greater than or equal to min load.'
  }
  if (!Number.isFinite(step) || step <= 0) {
    return 'Step must be a positive number.'
  }

  let count = 0
  while (true) {
    const level = Math.round((minLoad + count * step) * 1e6) / 1e6
    if (level > maxLoad + 1e-9) {
      break
    }
    count += 1
    if (count > MAX_SWEEP_LEVELS) {
      return `Sweep requests are limited to at most ${MAX_SWEEP_LEVELS} load levels; reduce load range or increase step.`
    }
  }

  return null
}

function getErrorMessage(err: unknown, fallback: string): string {
  if (err instanceof Error && err.message.trim()) {
    return err.message
  }
  return fallback
}

let inFlightCompareKey: string | null = null
let latestCompareKey: string | null = null

let inFlightSweepSig: string | null = null
let latestSweepSig: string | null = null

export interface AnalysisStoreState {
  compareAttemptedKey: string | null
  compareScenarioKey: string | null
  compareResult: CompareResponse | null
  compareLoading: boolean
  compareError: string | null

  sweepAttemptedKey: string | null
  sweepScenarioKey: string | null
  sweepMinLoad: number
  sweepMaxLoad: number
  sweepStep: number
  sweepResult: SweepResponse | null
  sweepLoading: boolean
  sweepError: string | null

  runCompare: (
    scenario: ScenarioConfig,
    slaP95Ms: number,
    options?: { force?: boolean },
  ) => Promise<void>
  runSweep: (
    scenario: ScenarioConfig,
    minLoad: number,
    maxLoad: number,
    step: number,
    options?: { force?: boolean },
  ) => Promise<void>
}

export const useAnalysisStore = create<AnalysisStoreState>((set, get) => ({
  compareAttemptedKey: null,
  compareScenarioKey: null,
  compareResult: null,
  compareLoading: false,
  compareError: null,

  sweepAttemptedKey: null,
  sweepScenarioKey: null,
  sweepMinLoad: DEFAULT_SWEEP_MIN_LOAD,
  sweepMaxLoad: DEFAULT_SWEEP_MAX_LOAD,
  sweepStep: DEFAULT_SWEEP_STEP,
  sweepResult: null,
  sweepLoading: false,
  sweepError: null,

  runCompare: async (scenario, slaP95Ms, options) => {
    const key = getScenarioAnalysisKey(scenario)
    const state = get()
    if (!options?.force && state.compareScenarioKey === key && state.compareResult) {
      return
    }
    if (inFlightCompareKey === key) {
      return
    }

    inFlightCompareKey = key
    latestCompareKey = key
    set({
      compareAttemptedKey: key,
      compareLoading: true,
      compareError: null,
    })

    try {
      const result = await api.compareAlgorithms({
        scenario,
        sla_p95_ms: slaP95Ms,
      })
      if (latestCompareKey === key) {
        set({
          compareResult: result,
          compareScenarioKey: key,
          compareLoading: false,
          compareError: null,
        })
      }
    } catch (err) {
      if (latestCompareKey === key) {
        set({
          compareLoading: false,
          compareError: getErrorMessage(
            err,
            'Failed to compare algorithms for the current scenario.',
          ),
        })
      }
    } finally {
      if (inFlightCompareKey === key) {
        inFlightCompareKey = null
      }
    }
  },

  runSweep: async (scenario, minLoad, maxLoad, step, options) => {
    const scenarioKey = getScenarioAnalysisKey(scenario)
    const validationError = validateSweepRange(minLoad, maxLoad, step)
    if (validationError !== null) {
      set({
        sweepAttemptedKey: scenarioKey,
        sweepMinLoad: minLoad,
        sweepMaxLoad: maxLoad,
        sweepStep: step,
        sweepLoading: false,
        sweepError: validationError,
      })
      return
    }

    const sig = `${scenarioKey}|${minLoad}|${maxLoad}|${step}`
    const state = get()
    if (
      !options?.force &&
      state.sweepScenarioKey === scenarioKey &&
      state.sweepMinLoad === minLoad &&
      state.sweepMaxLoad === maxLoad &&
      state.sweepStep === step &&
      state.sweepResult
    ) {
      return
    }
    if (inFlightSweepSig === sig) {
      return
    }

    inFlightSweepSig = sig
    latestSweepSig = sig
    set({
      sweepAttemptedKey: scenarioKey,
      sweepMinLoad: minLoad,
      sweepMaxLoad: maxLoad,
      sweepStep: step,
      sweepLoading: true,
      sweepError: null,
    })

    try {
      const result = await api.sweepLoads({
        scenario,
        min_load: minLoad,
        max_load: maxLoad,
        step,
      })
      if (latestSweepSig === sig) {
        set({
          sweepResult: result,
          sweepScenarioKey: scenarioKey,
          sweepLoading: false,
          sweepError: null,
        })
      }
    } catch (err) {
      if (latestSweepSig === sig) {
        set({
          sweepLoading: false,
          sweepError: getErrorMessage(
            err,
            'Failed to run load sweep for the current scenario.',
          ),
        })
      }
    } finally {
      if (inFlightSweepSig === sig) {
        inFlightSweepSig = null
      }
    }
  },
}))
