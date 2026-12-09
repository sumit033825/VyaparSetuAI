export default function FilterBar({ children, className = '' }) {
  return (
    <div className={`vs-card p-4 flex flex-wrap items-center gap-3 ${className}`}>
      {children}
    </div>
  )
}
