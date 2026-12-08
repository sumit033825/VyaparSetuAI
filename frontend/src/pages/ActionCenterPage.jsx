import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  CheckCircle2,
  ExternalLink,
  ListChecks,
  RefreshCw,
} from 'lucide-react'
import { fetchActionCenter, updateActionStatus } from '../api/client'

function routeForType(relType) {
  if (relType === 'invoice') return '/invoices'
  if (relType === 'purchase_order') return '/purchase-orders'
  if (relType === 'reconciliation') return '/reconciliation'
  if (relType === 'approval_request') return '/approvals'
  if (relType === 'vendor') return '/financial-intelligence'
  return '/'
}

function priorityStyle(prio) {
  if (prio === 'critical') return 'bg-rose-100 text-rose-800 border-rose-200'
  if (prio === 'high') return 'bg-amber-100 text-amber-800 border-amber-200'
  if (prio === 'medium') return 'bg-sky-100 text-sky-800 border-sky-200'
  return 'bg-slate-100 text-slate-700 border-slate-200'
}

export default function ActionCenterPage() {
  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [msg, setMsg] = useState('')

  const [priorityFilter, setPriorityFilter] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('open')
  const [searchTerm, setSearchTerm] = useState('')

  async function loadActions() {
    setLoading(true)
    setError('')
    try {
      const params = {}
      if (priorityFilter) params.priority = priorityFilter
      if (categoryFilter) params.category = categoryFilter
      if (statusFilter) params.status = statusFilter
      const res = await fetchActionCenter(params)
      setItems(res.items || [])
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to load Action Center.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadActions()
  }, [priorityFilter, categoryFilter, statusFilter])

  async function handleStatusChange(actionId, newStatus) {
    setError('')
    setMsg('')
    try {
      await updateActionStatus(actionId, {
        status: newStatus,
        actor: 'demo_user',
        notes: `Updated via Action Center UI to ${newStatus}`,
      })
      setMsg(`Action ${actionId} marked as ${newStatus}.`)
      await loadActions()
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to update action status.')
    }
  }

  const visibleItems = items.filter((it) => {
    if (!searchTerm) return true
    const q = searchTerm.toLowerCase()
    return (
      it.action_id.toLowerCase().includes(q) ||
      it.related_record_id.toLowerCase().includes(q) ||
      it.explanation.toLowerCase().includes(q)
    )
  })

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">AI Action Center</h1>
          <p className="text-sm text-slate-600 mt-1">
            Unified, deduplicated operational queue grounded in verified database evidence.
          </p>
        </div>
        <button
          type="button"
          onClick={loadActions}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-4 flex flex-wrap gap-3">
        <input
          type="text"
          placeholder="Search action ID, record ID, or explanation..."
          value={searchTerm}
          onChange={(e) => setSearchTerm(e.target.value)}
          className="flex-1 min-w-[220px] rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
        />
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
        >
          <option value="">All Statuses</option>
          <option value="open">Open</option>
          <option value="in_review">In Review</option>
          <option value="resolved">Resolved</option>
          <option value="dismissed">Dismissed</option>
        </select>
        <select
          value={priorityFilter}
          onChange={(e) => setPriorityFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
        >
          <option value="">All Priorities</option>
          <option value="critical">Critical</option>
          <option value="high">High</option>
          <option value="medium">Medium</option>
          <option value="low">Low</option>
        </select>
        <select
          value={categoryFilter}
          onChange={(e) => setCategoryFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
        >
          <option value="">All Categories</option>
          <option value="pending_investigation">Pending Investigation</option>
          <option value="pending_approval">Pending Approval</option>
          <option value="invoice_mismatch">Invoice Mismatch</option>
          <option value="missing_po_grn">Missing PO / GRN</option>
          <option value="overdue_invoice">Overdue Invoice</option>
          <option value="upcoming_payment">Upcoming Payment</option>
          <option value="high_value_payment">High-Value Payment</option>
          <option value="vendor_risk_alert">Vendor Risk Alert</option>
        </select>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {msg && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{msg}</span>
        </div>
      )}

      {loading ? (
        <div className="space-y-3">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-24 rounded-xl bg-slate-200/70 animate-pulse" />
          ))}
        </div>
      ) : visibleItems.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          <ListChecks className="h-8 w-8 mx-auto text-slate-400 mb-2" />
          No Action Center items match the selected filters.
        </div>
      ) : (
        <div className="space-y-4">
          {visibleItems.map((it) => (
            <div
              key={it.action_id}
              className="rounded-xl border border-slate-200 bg-white p-5 space-y-3"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span
                    className={`text-xs px-2.5 py-0.5 rounded-full border font-semibold uppercase ${priorityStyle(
                      it.priority
                    )}`}
                  >
                    {it.priority}
                  </span>
                  <span className="text-xs font-mono text-slate-600">{it.action_id}</span>
                  <span className="text-xs px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                    {it.category}
                  </span>
                </div>
                <span className="text-xs font-semibold text-slate-700">Status: {it.status}</span>
              </div>

              <p className="text-sm text-slate-900">{it.explanation}</p>
              <p className="text-xs text-slate-600">
                <strong>Suggested Next Step:</strong> {it.suggested_next_step}
              </p>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-slate-500">Evidence:</span>
                  {it.evidence_references.map((ref) => (
                    <span key={ref} className="font-mono px-1.5 py-0.5 rounded bg-slate-100 text-slate-700">
                      {ref}
                    </span>
                  ))}
                  <Link
                    to={routeForType(it.related_record_type)}
                    className="inline-flex items-center gap-1 text-indigo-600 font-semibold hover:underline ml-2"
                  >
                    Open Source <ExternalLink className="h-3 w-3" />
                  </Link>
                </div>

                <div className="flex flex-wrap gap-2">
                  {it.status !== 'in_review' && (
                    <button
                      type="button"
                      onClick={() => handleStatusChange(it.action_id, 'in_review')}
                      className="rounded border border-slate-300 px-2.5 py-1 text-slate-700 hover:bg-slate-50"
                    >
                      Mark In Review
                    </button>
                  )}
                  {it.status !== 'resolved' && (
                    <button
                      type="button"
                      onClick={() => handleStatusChange(it.action_id, 'resolved')}
                      className="rounded bg-emerald-600 px-2.5 py-1 font-semibold text-white hover:bg-emerald-700"
                    >
                      Resolve
                    </button>
                  )}
                  {it.status !== 'dismissed' && (
                    <button
                      type="button"
                      onClick={() => handleStatusChange(it.action_id, 'dismissed')}
                      className="rounded bg-slate-700 px-2.5 py-1 font-semibold text-white hover:bg-slate-800"
                    >
                      Dismiss
                    </button>
                  )}
                </div>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}
