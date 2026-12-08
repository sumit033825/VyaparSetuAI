export default function PlaceholderPage({ title, phase, description }) {
  return (
    <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-8">
      <span className="inline-block px-3 py-1 rounded-full text-xs font-medium bg-indigo-500/15 text-indigo-300 border border-indigo-500/30 mb-3">
        Planned for {phase}
      </span>
      <h2 className="text-xl font-semibold text-white">{title}</h2>
      <p className="mt-2 text-sm text-slate-400 max-w-2xl">{description}</p>
    </div>
  )
}
