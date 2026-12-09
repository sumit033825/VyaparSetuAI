import { createContext, useCallback, useContext, useState } from 'react'
import { AlertCircle, CheckCircle2, Info, X } from 'lucide-react'

const ToastContext = createContext(null)

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([])

  const dismiss = useCallback((id) => {
    setToasts((prev) => prev.filter((t) => t.id !== id))
  }, [])

  const push = useCallback(
    (type, message, title) => {
      const id = `${Date.now()}-${Math.random().toString(36).slice(2, 7)}`
      setToasts((prev) => [...prev.slice(-4), { id, type, message, title }])
      setTimeout(() => dismiss(id), 5000)
    },
    [dismiss]
  )

  const api = {
    success: (message, title = 'Success') => push('success', message, title),
    error: (message, title = 'Error') => push('error', message, title),
    info: (message, title = 'Notice') => push('info', message, title),
  }

  const styles = {
    success: 'border-emerald-500/40 bg-surface-900/95 text-emerald-200',
    error: 'border-rose-500/40 bg-surface-900/95 text-rose-200',
    info: 'border-indigo-500/40 bg-surface-900/95 text-indigo-200',
  }

  return (
    <ToastContext.Provider value={api}>
      {children}
      <div className="fixed bottom-4 right-4 z-[60] flex flex-col gap-2 max-w-sm w-full pointer-events-none px-4 sm:px-0">
        {toasts.map((t) => {
          const Icon =
            t.type === 'success' ? CheckCircle2 : t.type === 'error' ? AlertCircle : Info
          return (
            <div
              key={t.id}
              className={`pointer-events-auto rounded-xl border p-3.5 shadow-2xl shadow-black/60 backdrop-blur-md flex items-start gap-3 ${
                styles[t.type] || styles.info
              }`}
            >
              <Icon className="h-4 w-4 shrink-0 mt-0.5" />
              <div className="flex-1 min-w-0">
                <p className="text-xs font-semibold">{t.title}</p>
                <p className="text-xs text-slate-300 mt-0.5 break-words">{t.message}</p>
              </div>
              <button
                type="button"
                onClick={() => dismiss(t.id)}
                className="text-slate-400 hover:text-slate-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )
        })}
      </div>
    </ToastContext.Provider>
  )
}

export function useToast() {
  const ctx = useContext(ToastContext)
  if (!ctx) {
    throw new Error('useToast must be used inside ToastProvider')
  }
  return ctx
}
