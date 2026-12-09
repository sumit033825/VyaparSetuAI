export default function FormField({ label, required, error, helper, children, className = '' }) {
  return (
    <div className={`space-y-1.5 ${className}`}>
      {label && (
        <label className="block text-xs font-medium text-slate-300">
          {label}
          {required && <span className="ml-1 text-rose-400">*</span>}
        </label>
      )}
      {children}
      {error && <p className="text-xs text-rose-400">{error}</p>}
      {!error && helper && <p className="text-xs text-slate-500">{helper}</p>}
    </div>
  )
}
