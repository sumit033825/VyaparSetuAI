import { AlertTriangle, RefreshCw } from 'lucide-react'

export default function ErrorState({ title = 'Unable to load data', message, onRetry }) {
  const safeMessage =
    typeof message === 'string'
      ? message
      : message?.message || message?.reason || (message ? JSON.stringify(message) : '')

  return (
    <div className="rounded-2xl border border-rose-500/30 bg-rose-500/10 p-6 flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
      <div className="flex items-start gap-3">
        <AlertTriangle className="h-5 w-5 text-rose-400 shrink-0 mt-0.5" />
        <div>
          <h3 className="text-sm font-semibold text-rose-200">{title}</h3>
          {safeMessage && <p className="mt-1 text-xs text-rose-300/90">{safeMessage}</p>}
        </div>
      </div>
      {onRetry && (
        <button type="button" onClick={onRetry} className="vs-btn-secondary shrink-0 text-xs">
          <RefreshCw className="h-3.5 w-3.5" />
          Retry
        </button>
      )}
    </div>
  )
}
