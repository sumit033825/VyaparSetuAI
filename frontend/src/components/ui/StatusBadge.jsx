const TONE_MAP = {
  // Positive / Complete
  validated: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  approved: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  matched: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  confirmed: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  completed: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  paid: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  active: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  resolved: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  low: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  accepted: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  full: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',

  // Warning / Pending / Partial
  pending: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  pending_approval: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  needs_review: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  partial_match: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  partially_received: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  partially_paid: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  partial: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  moderate: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  medium: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  warning: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  in_review: 'bg-blue-500/15 text-blue-300 border-blue-500/30',
  open: 'bg-blue-500/15 text-blue-300 border-blue-500/30',
  sent_to_vendor: 'bg-blue-500/15 text-blue-300 border-blue-500/30',

  // Critical / Rejected / Mismatch
  flagged: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  rejected: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  mismatch: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  mismatched: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  missing_po: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  missing_grn: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  elevated: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  critical: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  high: 'bg-orange-500/15 text-orange-300 border-orange-500/30',
  suspended: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  unpaid: 'bg-rose-500/15 text-rose-300 border-rose-500/30',

  // Roles & Neutral
  owner: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
  admin: 'bg-violet-500/15 text-violet-300 border-violet-500/30',
  member: 'bg-slate-700/40 text-slate-300 border-slate-600/50',
  draft: 'bg-slate-700/40 text-slate-300 border-slate-600/50',
  dismissed: 'bg-slate-700/40 text-slate-400 border-slate-600/50',
  cancelled: 'bg-slate-700/40 text-slate-400 border-slate-600/50',
  inactive: 'bg-slate-700/40 text-slate-400 border-slate-600/50',
  insufficient_data: 'bg-slate-700/40 text-slate-300 border-slate-600/50',
}

export default function StatusBadge({ status, label, className = '' }) {
  const key = String(status || 'unknown').toLowerCase()
  const tone = TONE_MAP[key] || 'bg-slate-700/40 text-slate-300 border-slate-600/50'
  const text = label || String(status || 'unknown').replace(/_/g, ' ')
  return (
    <span
      className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium capitalize whitespace-nowrap ${tone} ${className}`}
    >
      {text}
    </span>
  )
}
