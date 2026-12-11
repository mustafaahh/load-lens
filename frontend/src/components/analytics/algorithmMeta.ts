import type { AlgorithmId } from '../../api/client'

export interface AlgorithmDisplayMeta {
  id: AlgorithmId
  label: string
  shortLabel: string
  color: string
}

export const ALGORITHM_META: ReadonlyArray<AlgorithmDisplayMeta> = [
  {
    id: 'round_robin',
    label: 'Round Robin',
    shortLabel: 'RR',
    color: '#3b82f6',
  },
  {
    id: 'weighted_round_robin',
    label: 'Weighted Round Robin',
    shortLabel: 'WRR',
    color: '#22d3ee',
  },
  {
    id: 'least_connections',
    label: 'Least Connections',
    shortLabel: 'LC',
    color: '#ffffff',
  },
  {
    id: 'random',
    label: 'Random',
    shortLabel: 'RND',
    color: '#8a93a3',
  },
]

export const ALGORITHM_META_BY_ID: Record<AlgorithmId, AlgorithmDisplayMeta> = {
  round_robin: ALGORITHM_META[0],
  weighted_round_robin: ALGORITHM_META[1],
  least_connections: ALGORITHM_META[2],
  random: ALGORITHM_META[3],
}
