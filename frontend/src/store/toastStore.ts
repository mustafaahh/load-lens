import { create } from 'zustand'
import type { ToastItem, ToastVariant } from '../components/ui/Toast'

interface ToastStoreState {
  items: ToastItem[]
  pushToast: (variant: ToastVariant, title: string, message: string) => void
  dismissToast: (id: string) => void
}

let toastSeq = 1
const MAX_TOASTS = 4

export const useToastStore = create<ToastStoreState>((set) => ({
  items: [],

  pushToast: (variant, title, message) => {
    const id = `toast-${toastSeq++}`
    set((state) => ({
      items: [...state.items.slice(-(MAX_TOASTS - 1)), { id, variant, title, message }],
    }))
    window.setTimeout(() => {
      set((state) => ({
        items: state.items.filter((item) => item.id !== id),
      }))
    }, 4000)
  },

  dismissToast: (id) =>
    set((state) => ({
      items: state.items.filter((item) => item.id !== id),
    })),
}))
