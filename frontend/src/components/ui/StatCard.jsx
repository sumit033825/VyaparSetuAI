export default function StatCard({ label, title, value, subtitle, icon: Icon, tone = 'indigo', accent }) {
  const tones = {
    indigo: 'bg-indigo-500/10 text-indigo-300 border-indigo-500/20',
    blue: 'bg-blue-500/10 text-blue-300 border-blue-500/20',
    sky: 'bg-sky-500/10 text-sky-300 border-sky-500/20',
    emerald: 'bg-emerald-500/10 text-emerald-300 border-emerald-500/20',
    amber: 'bg-amber-500/10 text-amber-300 border-amber-500/20',
    rose: 'bg-rose-500/10 text-rose-300 border-rose-500/20',
    slate: 'bg-slate-700/30 text-slate-300 border-slate-700/50',
  }
  const displayLabel = label || title
  const toneClass = tones[accent] || tones[tone] || tones.indigo

  return (
    <div className="vs-card p-5 transition-colors hover:border-slate-700">
      <div className="flex items-start justify-between gap-3">
        <div className="min-w-0">
          {displayLabel && (
            <p className="text-xs font-medium uppercase tracking-wider text-slate-400 leading-snug">
              {displayLabel}
            </p>
          )}
          <p className="mt-2 text-2xl font-semibold tracking-tight text-white break-words">{value}</p>
          {subtitle && <p className="mt-1.5 text-xs text-slate-400">{subtitle}</p>}
        </div>
        {Icon && (
          <div className={`shrink-0 rounded-xl border p-2.5 ${toneClass}`}>
            <Icon className="h-5 w-5" />
          </div>
        )}
      </div>
    </div>
  )
}
