export default function EmptyState({ icon: Icon, title, description, action }) {
  return (
    <div className="vs-card p-10 text-center flex flex-col items-center justify-center gap-3">
      {Icon && (
        <div className="rounded-2xl border border-slate-700/70 bg-slate-800/60 p-3.5 text-slate-400">
          <Icon className="h-6 w-6" />
        </div>
      )}
      <h3 className="text-base font-semibold text-white">{title}</h3>
      {description && <p className="max-w-md text-sm text-slate-400">{description}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  )
}
