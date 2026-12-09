import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ExternalLink,
  ListChecks,
  RefreshCw,
} from 'lucide-react'
import { fetchActionCenter, updateActionStatus } from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useWorkspace } from '../context/WorkspaceContext'
import {
  EmptyState,
  ErrorState,
  FilterBar,
  LoadingSkeleton,
  NoWorkspaceState,
  PageHeader,
  SearchInput,
  StatusBadge,
  useToast,
} from '../components/ui'

function routeForType(relType) {
  if (relType === 'invoice') return '/invoices'
  if (relType === 'purchase_order') return '/purchase-orders'
  if (relType === 'reconciliation') return '/reconciliation'
  if (relType === 'approval_request') return '/approvals'
  if (relType === 'vendor') return '/financial-intelligence'
  return '/'
}

export default function ActionCenterPage() {
  const { user } = useAuth()
  const { activeWorkspaceId, loading: wsLoading } = useWorkspace()
  const { toast } = useToast()

  const [items, setItems] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const [priorityFilter, setPriorityFilter] = useState('')
  const [categoryFilter, setCategoryFilter] = useState('')
  const [statusFilter, setStatusFilter] = useState('open')
  const [searchTerm, setSearchTerm] = useState('')

  async function loadActions() {
    if (!activeWorkspaceId) {
      setItems([])
      setLoading(false)
      return
    }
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
  }, [activeWorkspaceId, priorityFilter, categoryFilter, statusFilter])

  async function handleStatusChange(actionId, newStatus) {
    try {
      await updateActionStatus(actionId, {
        status: newStatus,
        actor: user?.email || 'workspace_user',
        notes: `Updated via Action Center UI to ${newStatus}`,
      })
      toast.success(`Action ${actionId} marked as ${newStatus}.`)
      await loadActions()
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to update action status.')
    }
  }

  if (!wsLoading && !activeWorkspaceId) {
    return (
      <NoWorkspaceState
        title="No Workspace Selected"
        description="Create or select a workspace to view prioritized discrepancy and approval actions."
      />
    )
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
      <PageHeader
        title="AI Action Center"
        description="Unified, deduplicated operational queue grounded in verified database evidence."
        actions={
          <button
            type="button"
            onClick={loadActions}
            disabled={loading}
            className="vs-btn-secondary"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        }
      />

      <FilterBar>
        <div className="flex-1 min-w-[220px]">
          <SearchInput
            value={searchTerm}
            onChange={setSearchTerm}
            placeholder="Search action ID, record ID, or explanation..."
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="vs-input w-full sm:w-44"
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
          className="vs-input w-full sm:w-44"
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
          className="vs-input w-full sm:w-52"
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
      </FilterBar>

      {error && <ErrorState message={error} onRetry={loadActions} />}

      {loading ? (
        <LoadingSkeleton variant="list" count={4} />
      ) : visibleItems.length === 0 ? (
        <EmptyState
          icon={ListChecks}
          title="No Action Center items match"
          description="Try clearing your search or status filters, or run reconciliation to generate new actions."
        />
      ) : (
        <div className="space-y-4">
          {visibleItems.map((it) => (
            <div key={it.action_id} className="vs-card p-5 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <StatusBadge status={it.priority} />
                  <span className="text-xs font-mono text-slate-400">{it.action_id}</span>
                  <span className="text-xs px-2.5 py-0.5 rounded-lg bg-slate-800/80 border border-slate-700 text-slate-300">
                    {it.category}
                  </span>
                </div>
                <StatusBadge status={it.status} />
              </div>

              <p className="text-sm text-slate-100 leading-relaxed">{it.explanation}</p>
              <p className="text-xs text-slate-400">
                <strong className="text-slate-200">Suggested Next Step:</strong>{' '}
                {it.suggested_next_step}
              </p>

              <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-slate-800/80 text-xs">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="text-slate-400">Evidence:</span>
                  {it.evidence_references.map((ref) => (
                    <span
                      key={ref}
                      className="font-mono px-2 py-0.5 rounded-md bg-slate-950 border border-slate-800 text-slate-300"
                    >
                      {ref}
                    </span>
                  ))}
                  <Link
                    to={routeForType(it.related_record_type)}
                    className="inline-flex items-center gap-1 text-indigo-400 font-medium hover:text-indigo-300 hover:underline ml-1"
                  >
                    Open Source <ExternalLink className="h-3 w-3" />
                  </Link>
                </div>

                <div className="flex flex-wrap gap-2">
                  {it.status !== 'in_review' && (
                    <button
                      type="button"
                      onClick={() => handleStatusChange(it.action_id, 'in_review')}
                      className="vs-btn-secondary py-1.5 px-3 text-xs"
                    >
                      Mark In Review
                    </button>
                  )}
                  {it.status !== 'resolved' && (
                    <button
                      type="button"
                      onClick={() => handleStatusChange(it.action_id, 'resolved')}
                      className="inline-flex items-center gap-1 rounded-xl bg-emerald-600/90 hover:bg-emerald-500 px-3 py-1.5 text-xs font-semibold text-white transition"
                    >
                      Resolve
                    </button>
                  )}
                  {it.status !== 'dismissed' && (
                    <button
                      type="button"
                      onClick={() => handleStatusChange(it.action_id, 'dismissed')}
                      className="vs-btn-secondary py-1.5 px-3 text-xs text-slate-400 hover:text-white"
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
