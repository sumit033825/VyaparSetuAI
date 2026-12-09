export function LoadingSkeleton({ rows = 4, cards = 0 }) {
  return (
    <div className="space-y-6 animate-pulse">
      {cards > 0 && (
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
          {Array.from({ length: cards }).map((_, i) => (
            <div key={i} className="vs-card p-5 space-y-3">
              <div className="h-3 w-24 rounded bg-slate-800" />
              <div className="h-7 w-32 rounded bg-slate-800" />
              <div className="h-3 w-20 rounded bg-slate-800/70" />
            </div>
          ))}
        </div>
      )}
      {rows > 0 && (
        <div className="vs-card p-5 space-y-3">
          <div className="h-4 w-40 rounded bg-slate-800" />
          {Array.from({ length: rows }).map((_, i) => (
            <div key={i} className="h-10 w-full rounded-xl bg-slate-800/60" />
          ))}
        </div>
      )}
    </div>
  )
}

export default LoadingSkeleton
