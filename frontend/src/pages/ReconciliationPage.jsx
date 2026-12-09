import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  GitCompare,
  Loader2,
  Play,
  ShieldCheck,
  X,
  XCircle,
} from 'lucide-react'
import {
  confirmReconciliation,
  fetchInvoices,
  fetchPurchaseOrders,
  fetchReconciliationDetail,
  fetchReconciliations,
  rejectReconciliation,
  runReconciliation,
} from '../api/client'
import { useWorkspace } from '../context/WorkspaceContext'
import { NoWorkspaceState, PageHeader, useToast } from '../components/ui'

const RECON_STATUS_STYLES = {
  MATCHED: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  PARTIALLY_MATCHED: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  MISMATCHED: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  NEEDS_REVIEW: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  MISSING_PO: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  MISSING_GRN: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
}

function ReconBadge({ status }) {
  const style = RECON_STATUS_STYLES[status] || 'bg-slate-700/40 text-slate-300 border-slate-600'
  return (
    <span className={`px-2.5 py-0.5 rounded-full text-xs font-medium border ${style}`}>
      {(status || 'UNKNOWN').replace(/_/g, ' ')}
    </span>
  )
}

function formatInr(value) {
  if (value === null || value === undefined) return '—'
  return `₹${Number(value).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}

export default function ReconciliationPage() {
  const { activeWorkspaceId, loading: wsLoading } = useWorkspace()
  const { toast } = useToast()
  const [items, setItems] = useState([])
  const [summary, setSummary] = useState({
    total_reconciliations: 0,
    matched_invoices: 0,
    mismatched_invoices: 0,
    pending_review: 0,
  })
  const [statusFilter, setStatusFilter] = useState('')
  const [reviewFilter, setReviewFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)

  const [selected, setSelected] = useState(null)
  const [invoices, setInvoices] = useState([])
  const [pos, setPos] = useState([])
  const [runInvoiceId, setRunInvoiceId] = useState('')
  const [runPoId, setRunPoId] = useState('')
  const [running, setRunning] = useState(false)
  const [actioning, setActioning] = useState(false)

  const loadData = async () => {
    if (!activeWorkspaceId) {
      setItems([])
      setInvoices([])
      setPos([])
      setSelected(null)
      setLoading(false)
      return
    }
    setLoading(true)
    setError(null)
    try {
      const [recRes, invRes, poRes] = await Promise.all([
        fetchReconciliations({ status: statusFilter, reviewStatus: reviewFilter }),
        fetchInvoices(),
        fetchPurchaseOrders(),
      ])
      setItems(recRes.items || [])
      if (recRes.summary) setSummary(recRes.summary)
      setInvoices(invRes.items || [])
      setPos(poRes.items || [])
    } catch (err) {
      const detail = err?.response?.data?.detail
      setError(typeof detail === 'string' ? detail : detail?.message || 'Failed to load reconciliations.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setSelected(null)
    setRunInvoiceId('')
    setRunPoId('')
    loadData()
  }, [activeWorkspaceId, statusFilter, reviewFilter])

  const openDetail = async (recId) => {
    try {
      const detail = await fetchReconciliationDetail(recId)
      setSelected(detail)
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to load reconciliation detail.')
    }
  }

  const handleRun = async (e) => {
    e.preventDefault()
    if (!runInvoiceId) return
    setRunning(true)
    setError(null)
    setNotice(null)
    try {
      const created = await runReconciliation(runInvoiceId, runPoId || null)
      setNotice(`Completed 3-way reconciliation ${created.reconciliation_number}: ${created.status}.`)
      await loadData()
      await openDetail(created.reconciliation_id)
    } catch (err) {
      const detail = err?.response?.data?.detail
      if (err?.response?.status === 409 && detail?.existing_reconciliation_id) {
        setError(detail.message)
        await openDetail(detail.existing_reconciliation_id)
      } else {
        setError(typeof detail === 'string' ? detail : detail?.message || 'Reconciliation failed.')
      }
    } finally {
      setRunning(false)
    }
  }

  const handleConfirm = async () => {
    if (!selected) return
    if (!window.confirm(`Confirm reconciliation ${selected.reconciliation_number}?`)) return
    setActioning(true)
    setError(null)
    try {
      await confirmReconciliation(selected.reconciliation_id, 'Confirmed via Reconciliation UI')
      setNotice(`Confirmed ${selected.reconciliation_number}.`)
      await loadData()
      await openDetail(selected.reconciliation_id)
    } catch (err) {
      setError(err?.response?.data?.detail || 'Confirmation failed.')
    } finally {
      setActioning(false)
    }
  }

  const handleReject = async () => {
    if (!selected) return
    if (!window.confirm(`Reject reconciliation ${selected.reconciliation_number}?`)) return
    setActioning(true)
    setError(null)
    try {
      await rejectReconciliation(selected.reconciliation_id, 'Rejected via Reconciliation UI')
      setNotice(`Rejected ${selected.reconciliation_number}.`)
      await loadData()
      await openDetail(selected.reconciliation_id)
    } catch (err) {
      setError(err?.response?.data?.detail || 'Rejection failed.')
    } finally {
      setActioning(false)
    }
  }

  if (!wsLoading && !activeWorkspaceId) {
    return (
      <NoWorkspaceState
        title="No Workspace Selected"
        description="Create or select a workspace to run 3-way PO, GRN, and invoice reconciliation."
      />
    )
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Intelligent 3-Way Reconciliation"
        description="Deterministic Purchase Order ↔ Goods Receipt ↔ Vendor Invoice matching with human approval gate."
      />

      {/* KPIs */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5">
          <div className="text-xs uppercase text-slate-400">Total Reconciliations</div>
          <div className="text-2xl font-semibold text-white mt-2">
            {summary.total_reconciliations}
          </div>
        </div>
        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5">
          <div className="text-xs uppercase text-slate-400">Matched Invoices</div>
          <div className="text-2xl font-semibold text-emerald-400 mt-2">
            {summary.matched_invoices}
          </div>
        </div>
        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5">
          <div className="text-xs uppercase text-slate-400">Mismatched / Missing</div>
          <div className="text-2xl font-semibold text-rose-400 mt-2">
            {summary.mismatched_invoices}
          </div>
        </div>
        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5">
          <div className="text-xs uppercase text-slate-400">Pending Review</div>
          <div className="text-2xl font-semibold text-amber-400 mt-2">
            {summary.pending_review}
          </div>
        </div>
      </div>

      {/* Run Reconciliation Bar */}
      <form
        onSubmit={handleRun}
        className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-4 flex flex-col md:flex-row items-stretch md:items-center gap-3 text-xs"
      >
        <div className="flex items-center gap-2 text-slate-300 font-medium shrink-0">
          <GitCompare className="w-4 h-4 text-indigo-400" />
          <span>Run 3-Way Match:</span>
        </div>
        <select
          required
          value={runInvoiceId}
          onChange={(e) => setRunInvoiceId(e.target.value)}
          className="flex-1 px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
        >
          <option value="">Select Invoice...</option>
          {invoices.map((inv) => (
            <option key={inv.invoice_id} value={inv.invoice_id}>
              {inv.invoice_number || inv.invoice_id} — {inv.vendor_name || 'Unknown'} (
              {formatInr(inv.total_amount)})
            </option>
          ))}
        </select>
        <select
          value={runPoId}
          onChange={(e) => setRunPoId(e.target.value)}
          className="flex-1 px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
        >
          <option value="">Auto-detect PO from Invoice (or select PO)</option>
          {pos.map((po) => (
            <option key={po.po_number} value={po.po_id || po.po_number}>
              {po.po_number} — {po.vendor_name} ({formatInr(po.total_amount)})
            </option>
          ))}
        </select>
        <button
          type="submit"
          disabled={running || !runInvoiceId}
          className="inline-flex items-center justify-center gap-1.5 px-4 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white font-medium"
        >
          <Play className="w-3.5 h-3.5" />
          {running ? 'Running...' : 'Run Match'}
        </button>
      </form>

      {notice && (
        <div className="rounded-xl bg-emerald-500/10 border border-emerald-500/30 p-3 text-xs text-emerald-300 flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" />
          <span>{notice}</span>
        </div>
      )}

      {error && (
        <div className="rounded-xl bg-rose-500/10 border border-rose-500/30 p-3 text-xs text-rose-300 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 shrink-0" />
          <span>{String(error)}</span>
        </div>
      )}

      {/* Filters */}
      <div className="flex flex-wrap gap-3">
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3.5 py-2 rounded-xl bg-surface-900 border border-slate-700 text-sm text-slate-200"
        >
          <option value="">All Match Statuses</option>
          <option value="MATCHED">Matched</option>
          <option value="PARTIALLY_MATCHED">Partially Matched</option>
          <option value="MISMATCHED">Mismatched</option>
          <option value="NEEDS_REVIEW">Needs Review</option>
          <option value="MISSING_PO">Missing PO</option>
          <option value="MISSING_GRN">Missing GRN</option>
        </select>
        <select
          value={reviewFilter}
          onChange={(e) => setReviewFilter(e.target.value)}
          className="px-3.5 py-2 rounded-xl bg-surface-900 border border-slate-700 text-sm text-slate-200"
        >
          <option value="">All Review States</option>
          <option value="PENDING">Pending</option>
          <option value="CONFIRMED">Confirmed</option>
          <option value="REJECTED">Rejected</option>
        </select>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        {/* Listing */}
        <div
          className={`${
            selected ? 'xl:col-span-2' : 'xl:col-span-3'
          } rounded-2xl bg-surface-900/80 border border-slate-800/90 overflow-hidden`}
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-surface-800/70 text-xs uppercase text-slate-400">
                <tr>
                  <th className="px-4 py-3">Reconciliation</th>
                  <th className="px-4 py-3">Invoice / PO / GRNs</th>
                  <th className="px-4 py-3">Match Status</th>
                  <th className="px-4 py-3">Score</th>
                  <th className="px-4 py-3">Review</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {loading ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-10 text-center text-slate-400">
                      <Loader2 className="w-5 h-5 animate-spin inline mr-2" />
                      Loading reconciliations...
                    </td>
                  </tr>
                ) : items.length === 0 ? (
                  <tr>
                    <td colSpan={5} className="px-4 py-10 text-center text-slate-500">
                      No reconciliations yet. Select an invoice above and click &ldquo;Run Match&rdquo;.
                    </td>
                  </tr>
                ) : (
                  items.map((r) => (
                    <tr
                      key={r.reconciliation_id}
                      onClick={() => openDetail(r.reconciliation_id)}
                      className={`cursor-pointer hover:bg-slate-800/40 transition ${
                        selected?.reconciliation_id === r.reconciliation_id ? 'bg-indigo-500/10' : ''
                      }`}
                    >
                      <td className="px-4 py-3">
                        <div className="font-medium text-white">{r.reconciliation_number}</div>
                        <div className="text-xs text-slate-500">
                          {r.discrepancy_summary?.length || 0} discrepancy(s)
                        </div>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-300 space-y-0.5">
                        <div>Inv: {r.invoice_id}</div>
                        <div className="text-slate-400">
                          PO: {r.po_id || '—'} · GRNs: {r.grn_ids?.length || 0}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <ReconBadge status={r.status} />
                      </td>
                      <td className="px-4 py-3 text-xs font-medium text-slate-200">
                        {Math.round(r.match_score)}%
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-300">{r.review_status}</td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Detail Panel */}
        {selected && (
          <div className="rounded-2xl bg-surface-900/90 border border-slate-800 p-5 space-y-4">
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-base font-semibold text-white">
                  {selected.reconciliation_number}
                </h3>
                <p className="text-xs text-slate-400">
                  Inv {selected.invoice_id} · PO {selected.po_id || '—'} · GRNs:{' '}
                  {selected.grn_ids?.length ? selected.grn_ids.join(', ') : 'None'}
                </p>
              </div>
              <button
                onClick={() => setSelected(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <ReconBadge status={selected.status} />
              <span className="px-2 py-0.5 rounded-full text-[11px] bg-slate-800 text-slate-200">
                Score: {Math.round(selected.match_score)}%
              </span>
              <span className="px-2 py-0.5 rounded-full text-[11px] bg-slate-800 text-slate-300">
                Review: {selected.review_status}
              </span>
            </div>

            {selected.review_status === 'PENDING' && (
              <div className="flex gap-2">
                <button
                  onClick={handleConfirm}
                  disabled={actioning}
                  className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30"
                >
                  <ShieldCheck className="w-4 h-4" />
                  Confirm
                </button>
                <button
                  onClick={handleReject}
                  disabled={actioning}
                  className="flex-1 inline-flex items-center justify-center gap-1.5 px-3 py-2 rounded-xl text-xs font-medium bg-rose-600/20 hover:bg-rose-600/30 text-rose-300 border border-rose-500/30"
                >
                  <XCircle className="w-4 h-4" />
                  Reject
                </button>
              </div>
            )}

            {/* Discrepancies */}
            {selected.discrepancy_summary?.length > 0 ? (
              <div className="rounded-xl bg-amber-500/10 border border-amber-500/30 p-3 space-y-2">
                <div className="text-xs font-medium text-amber-300">
                  Discrepancies ({selected.discrepancy_summary.length})
                </div>
                {selected.discrepancy_summary.map((d, i) => (
                  <div key={i} className="text-xs border-t border-amber-500/20 pt-1.5">
                    <div className="font-medium text-amber-200">
                      {d.field} ({d.source_document})
                    </div>
                    <div className="text-amber-100/80">{d.explanation}</div>
                    <div className="text-[11px] text-amber-300/80">
                      Expected: {String(d.expected ?? '—')} · Actual: {String(d.actual ?? '—')}
                    </div>
                  </div>
                ))}
              </div>
            ) : (
              <div className="rounded-xl bg-emerald-500/10 border border-emerald-500/30 p-3 text-xs text-emerald-300 flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4" />
                <span>All 3-way checks passed with zero discrepancies.</span>
              </div>
            )}

            {/* Line Item Comparisons */}
            {selected.line_items?.length > 0 && (
              <div className="border-t border-slate-800 pt-3 space-y-1.5">
                <div className="text-xs font-medium text-slate-300">
                  Line-Item Comparison ({selected.line_items.length})
                </div>
                {selected.line_items.map((li) => (
                  <div
                    key={li.id}
                    className="rounded-lg bg-surface-800/50 border border-slate-800 p-2.5 text-xs space-y-1"
                  >
                    <div className="flex justify-between">
                      <span className="text-slate-200 font-medium">{li.description}</span>
                      <span className="text-slate-400">{li.status}</span>
                    </div>
                    <div className="text-[11px] text-slate-400">
                      Ord: {li.ordered_quantity ?? '—'} · GRN: {li.received_quantity ?? '—'} · Inv:{' '}
                      {li.invoiced_quantity ?? '—'} · PO ₹{li.po_unit_price ?? '—'} vs Inv ₹
                      {li.invoice_unit_price ?? '—'}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* Evidence Snapshot */}
            {selected.evidence_snapshot?.invoice && (
              <div className="border-t border-slate-800 pt-3 text-xs space-y-1">
                <div className="font-medium text-slate-300">Evidence Totals</div>
                <div className="grid grid-cols-2 gap-2 text-[11px] text-slate-400">
                  <div>
                    Invoice Total: {formatInr(selected.evidence_snapshot.invoice.total_amount)}
                  </div>
                  <div>
                    PO Total: {formatInr(selected.evidence_snapshot.purchase_order?.total_amount)}
                  </div>
                </div>
              </div>
            )}

            {/* Audit History */}
            {selected.audit_history?.length > 0 && (
              <div className="border-t border-slate-800 pt-3 space-y-1">
                <div className="text-xs font-medium text-slate-300">Audit History</div>
                {selected.audit_history.map((a) => (
                  <div key={a.audit_id} className="text-[11px] text-slate-400 flex justify-between">
                    <span>
                      {a.action} ({a.decision})
                    </span>
                    <span>{a.actor}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  )
}
