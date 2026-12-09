import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  Banknote,
  Building2,
  CalendarClock,
  Clock,
  IndianRupee,
  RefreshCw,
  ShieldCheck,
  TrendingUp,
} from 'lucide-react'
import {
  fetchCashFlowInsights,
  fetchFinancialDashboard,
  fetchInvoiceAgeing,
  fetchPayables,
  fetchPaymentPlanner,
  fetchVendorRiskHistory,
  fetchVendorRiskSummary,
  recordPaymentEntry,
} from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useWorkspace } from '../context/WorkspaceContext'
import {
  EmptyState,
  ErrorState,
  FilterBar,
  LoadingSkeleton,
  Modal,
  NoWorkspaceState,
  PageHeader,
  SearchInput,
  StatCard,
  StatusBadge,
  useToast,
} from '../components/ui'

function formatInr(val) {
  if (val === null || val === undefined || val === '') return '—'
  const [intPart, decPart = '00'] = String(val).split('.')
  const numInt = Number(intPart)
  if (Number.isNaN(numInt)) return `₹${val}`
  return `₹${numInt.toLocaleString('en-IN')}.${decPart.padEnd(2, '0').slice(0, 2)}`
}

const TABS = [
  { id: 'overview', label: 'Financial Overview' },
  { id: 'payables', label: 'Payables' },
  { id: 'ageing', label: 'Invoice Ageing' },
  { id: 'planner', label: 'Payment Planner' },
  { id: 'cashflow', label: 'Cash Flow' },
  { id: 'vendors', label: 'Vendor Intelligence' },
]

const BUCKET_LABELS = {
  current: 'Current / Not Due',
  '1_30_days': '1–30 Days Overdue',
  '31_60_days': '31–60 Days Overdue',
  '61_90_days': '61–90 Days Overdue',
  over_90_days: 'Over 90 Days Overdue',
  undated: 'Undated',
}

export default function FinancialIntelligencePage() {
  const { user } = useAuth()
  const { activeWorkspaceId, loading: wsLoading } = useWorkspace()
  const { toast } = useToast()

  const [activeTab, setActiveTab] = useState('overview')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')

  const [dashboard, setDashboard] = useState(null)
  const [payables, setPayables] = useState(null)
  const [ageing, setAgeing] = useState(null)
  const [planner, setPlanner] = useState(null)
  const [cashFlow, setCashFlow] = useState(null)
  const [vendorRisk, setVendorRisk] = useState(null)

  const [searchTerm, setSearchTerm] = useState('')
  const [paymentStatusFilter, setPaymentStatusFilter] = useState('')
  const [overdueOnly, setOverdueOnly] = useState(false)
  const [riskBandFilter, setRiskBandFilter] = useState('')

  const [selectedVendorHistory, setSelectedVendorHistory] = useState(null)
  const [historyLoading, setHistoryLoading] = useState(false)

  const [paymentModalInv, setPaymentModalInv] = useState(null)
  const [payAmount, setPayAmount] = useState('')
  const [payDate, setPayDate] = useState(new Date().toISOString().slice(0, 10))
  const [payRef, setPayRef] = useState('')
  const [payMethod, setPayMethod] = useState('NEFT')
  const [payNotes, setPayNotes] = useState('')
  const [paySubmitting, setPaySubmitting] = useState(false)

  async function loadAll() {
    if (!activeWorkspaceId) {
      setDashboard(null)
      setPayables(null)
      setAgeing(null)
      setPlanner(null)
      setCashFlow(null)
      setVendorRisk(null)
      setSelectedVendorHistory(null)
      setLoading(false)
      return
    }
    setLoading(true)
    setError('')
    try {
      const [d, p, a, pl, cf, vr] = await Promise.all([
        fetchFinancialDashboard(),
        fetchPayables(),
        fetchInvoiceAgeing(),
        fetchPaymentPlanner(),
        fetchCashFlowInsights(),
        fetchVendorRiskSummary(),
      ])
      setDashboard(d)
      setPayables(p)
      setAgeing(a)
      setPlanner(pl)
      setCashFlow(cf)
      setVendorRisk(vr)
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to load financial intelligence data.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setSelectedVendorHistory(null)
    loadAll()
  }, [activeWorkspaceId])

  async function handleViewVendorHistory(vendorId) {
    setHistoryLoading(true)
    try {
      const hist = await fetchVendorRiskHistory(vendorId)
      setSelectedVendorHistory(hist)
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to load vendor history.')
    } finally {
      setHistoryLoading(false)
    }
  }

  async function handleRecordPayment(e) {
    e.preventDefault()
    if (!paymentModalInv) return
    setPaySubmitting(true)
    try {
      const res = await recordPaymentEntry({
        invoice_id: paymentModalInv.invoice_id,
        entry_type: 'payment',
        amount_paid: payAmount,
        payment_date: payDate,
        recorded_by: user?.email || 'workspace_user',
        payment_reference: payRef || null,
        payment_method: payMethod || null,
        notes: payNotes || null,
      })
      toast.success(
        `Payment ${res.payment_id} recorded (remaining: ${formatInr(res.remaining_balance_inr)}).`
      )
      setPaymentModalInv(null)
      setPayAmount('')
      setPayRef('')
      setPayNotes('')
      await loadAll()
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to record verified payment.')
    } finally {
      setPaySubmitting(false)
    }
  }

  if (!wsLoading && !activeWorkspaceId) {
    return (
      <NoWorkspaceState
        title="No Workspace Selected"
        description="Create or select a workspace to inspect payables, invoice ageing, payment planning, and vendor risk."
      />
    )
  }

  const filteredPayables = (payables?.items || []).filter((r) => {
    if (paymentStatusFilter && r.payment_status !== paymentStatusFilter) return false
    if (overdueOnly && !((r.days_overdue || 0) > 0)) return false
    if (searchTerm) {
      const q = searchTerm.toLowerCase()
      return (
        (r.invoice_number || '').toLowerCase().includes(q) ||
        (r.vendor_name || '').toLowerCase().includes(q)
      )
    }
    return true
  })

  const filteredVendors = (vendorRisk?.items || []).filter((v) => {
    if (riskBandFilter && v.risk_band !== riskBandFilter) return false
    return true
  })

  return (
    <div className="space-y-6">
      <PageHeader
        title="Financial Intelligence"
        description="Decimal-accurate payables, ageing, payment planning, cash flow liabilities, and vendor risk."
        actions={
          <button
            type="button"
            onClick={loadAll}
            disabled={loading}
            className="vs-btn-secondary"
          >
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        }
      />

      <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-xs text-amber-200 flex flex-wrap items-center justify-between gap-2">
        <span className="flex items-center gap-2">
          <ShieldCheck className="w-4 h-4 text-amber-400 shrink-0" />
          <span>
            <strong className="text-amber-100">Governance Notice:</strong> Approved or reconciled invoices are never assumed paid. Only verified human-recorded payment ledger entries reduce outstanding payables.
          </span>
        </span>
        {cashFlow && !cashFlow.bank_balance_available && (
          <StatusBadge status="info" label="Bank Balance Integration: Unavailable" />
        )}
      </div>

      {error && <ErrorState message={error} onRetry={loadAll} />}

      <div className="flex flex-wrap gap-2 border-b border-slate-800 pb-3">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={`px-3.5 py-2 rounded-xl text-sm font-medium transition ${
              activeTab === t.id
                ? 'bg-indigo-600 text-white shadow-lg shadow-indigo-600/20'
                : 'bg-slate-900/80 text-slate-300 border border-slate-800 hover:bg-slate-800 hover:text-white'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {loading ? (
        <LoadingSkeleton variant="cards" count={4} />
      ) : (
        <>
          {activeTab === 'overview' && dashboard && (
            <div className="space-y-6">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
                <StatCard
                  title="Total Billed"
                  value={formatInr(dashboard.kpis.total_billed_inr)}
                  icon={IndianRupee}
                  accent="slate"
                />
                <StatCard
                  title="Outstanding Payables"
                  value={formatInr(dashboard.kpis.total_outstanding_payables_inr)}
                  icon={Banknote}
                  accent="indigo"
                />
                <StatCard
                  title="Verified Paid"
                  value={formatInr(dashboard.kpis.total_verified_paid_inr)}
                  icon={ShieldCheck}
                  accent="emerald"
                />
                <StatCard
                  title="Overdue Amount"
                  value={formatInr(dashboard.kpis.overdue_invoice_amount_inr)}
                  icon={AlertTriangle}
                  accent="rose"
                />
                <StatCard
                  title={`Upcoming (${dashboard.thresholds.due_soon_days}d)`}
                  value={formatInr(dashboard.kpis.upcoming_payments_inr)}
                  icon={CalendarClock}
                  accent="amber"
                />
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <div className="vs-card p-5">
                  <h2 className="text-sm font-semibold text-white mb-4">
                    Paid vs. Unpaid Summary ({dashboard.paid_vs_unpaid.payment_tracking_mode})
                  </h2>
                  <div className="grid grid-cols-3 gap-3 text-center">
                    <div className="rounded-xl border border-emerald-500/20 bg-emerald-500/10 p-3.5">
                      <p className="text-xs text-emerald-300">Paid</p>
                      <p className="text-xl font-bold text-white mt-1">
                        {dashboard.paid_vs_unpaid.paid_count}
                      </p>
                    </div>
                    <div className="rounded-xl border border-amber-500/20 bg-amber-500/10 p-3.5">
                      <p className="text-xs text-amber-300">Partial</p>
                      <p className="text-xl font-bold text-white mt-1">
                        {dashboard.paid_vs_unpaid.partially_paid_count}
                      </p>
                    </div>
                    <div className="rounded-xl border border-slate-700 bg-slate-800/60 p-3.5">
                      <p className="text-xs text-slate-300">Unpaid</p>
                      <p className="text-xl font-bold text-white mt-1">
                        {dashboard.paid_vs_unpaid.unpaid_count}
                      </p>
                    </div>
                  </div>
                </div>

                <div className="vs-card p-5">
                  <h2 className="text-sm font-semibold text-white mb-4">Monthly Payable Trends</h2>
                  {dashboard.monthly_trends.length === 0 ? (
                    <p className="text-xs text-slate-400">No monthly data available.</p>
                  ) : (
                    <div className="space-y-2.5 text-xs">
                      {dashboard.monthly_trends.map((m) => (
                        <div
                          key={m.month}
                          className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-800/80 pb-2"
                        >
                          <span className="font-mono font-medium text-slate-200">{m.month}</span>
                          <span className="text-slate-400">Billed: {formatInr(m.total_billed)}</span>
                          <span className="font-semibold text-indigo-300">
                            Outstanding: {formatInr(m.outstanding_amount)}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              <div className="vs-card p-5">
                <h2 className="text-sm font-semibold text-white mb-4">
                  Vendor-Wise Outstanding Balances
                </h2>
                {dashboard.vendor_balances.length === 0 ? (
                  <EmptyState
                    icon={Building2}
                    title="No vendor balances"
                    description="No vendor payables recorded in this workspace yet."
                  />
                ) : (
                  <div className="overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead className="border-b border-slate-800 text-slate-400 uppercase tracking-wider">
                        <tr>
                          <th className="py-2.5 pr-4">Vendor</th>
                          <th className="py-2.5 pr-4">Invoices</th>
                          <th className="py-2.5 pr-4">Outstanding</th>
                          <th className="py-2.5">Overdue</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-800/70">
                        {dashboard.vendor_balances.map((v) => (
                          <tr key={v.vendor_id || v.vendor_name} className="hover:bg-slate-800/30">
                            <td className="py-2.5 pr-4 font-medium text-white">{v.vendor_name}</td>
                            <td className="py-2.5 pr-4 text-slate-300">{v.invoice_count}</td>
                            <td className="py-2.5 pr-4 font-semibold text-slate-100">
                              {formatInr(v.outstanding_amount)}
                            </td>
                            <td className="py-2.5 text-rose-400 font-medium">
                              {formatInr(v.overdue_amount)}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            </div>
          )}

          {activeTab === 'payables' && (
            <div className="space-y-4">
              <FilterBar>
                <div className="flex-1 min-w-[200px]">
                  <SearchInput
                    value={searchTerm}
                    onChange={setSearchTerm}
                    placeholder="Search invoice or vendor..."
                  />
                </div>
                <select
                  value={paymentStatusFilter}
                  onChange={(e) => setPaymentStatusFilter(e.target.value)}
                  className="vs-input w-full sm:w-48"
                >
                  <option value="">All Payment Statuses</option>
                  <option value="unpaid">Unpaid</option>
                  <option value="partially_paid">Partially Paid</option>
                  <option value="paid">Paid</option>
                </select>
                <label className="inline-flex items-center gap-2 text-xs text-slate-300 cursor-pointer px-2">
                  <input
                    type="checkbox"
                    checked={overdueOnly}
                    onChange={(e) => setOverdueOnly(e.target.checked)}
                    className="rounded border-slate-700 bg-slate-900 text-indigo-500"
                  />
                  Overdue only
                </label>
              </FilterBar>

              <div className="vs-card overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-900/90 border-b border-slate-800 text-slate-400 uppercase tracking-wider">
                    <tr>
                      <th className="p-3.5">Invoice</th>
                      <th className="p-3.5">Vendor</th>
                      <th className="p-3.5">Due Date (Source)</th>
                      <th className="p-3.5">Total</th>
                      <th className="p-3.5">Paid</th>
                      <th className="p-3.5">Outstanding</th>
                      <th className="p-3.5">Status</th>
                      <th className="p-3.5">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {filteredPayables.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="p-8 text-center text-slate-400">
                          No payables match your filters.
                        </td>
                      </tr>
                    ) : (
                      filteredPayables.map((r) => (
                        <tr key={r.invoice_id} className="hover:bg-slate-800/30">
                          <td className="p-3.5 font-medium text-white font-mono">{r.invoice_number}</td>
                          <td className="p-3.5 text-slate-300">{r.vendor_name}</td>
                          <td className="p-3.5">
                            <span className="text-slate-200">{r.effective_due_date || 'Undated'}</span>
                            <span className="ml-1.5 text-[10px] px-1.5 py-0.5 rounded bg-slate-800 border border-slate-700 text-slate-400">
                              {r.is_due_date_calculated ? 'Calculated' : r.due_date_source}
                            </span>
                          </td>
                          <td className="p-3.5 text-slate-300">{formatInr(r.total_amount)}</td>
                          <td className="p-3.5 text-emerald-400">{formatInr(r.paid_amount)}</td>
                          <td className="p-3.5 font-semibold text-white">
                            {formatInr(r.outstanding_amount)}
                          </td>
                          <td className="p-3.5">
                            <StatusBadge status={r.payment_status} />
                          </td>
                          <td className="p-3.5">
                            {r.payment_status !== 'paid' && (
                              <button
                                type="button"
                                onClick={() => {
                                  setPaymentModalInv(r)
                                  setPayAmount(r.outstanding_amount)
                                }}
                                className="text-indigo-400 font-semibold hover:text-indigo-300 hover:underline"
                              >
                                Record Payment
                              </button>
                            )}
                          </td>
                        </tr>
                      ))
                    )}
                  </tbody>
                </table>
              </div>
            </div>
          )}

          {activeTab === 'ageing' && ageing && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-4">
              {ageing.buckets.map((b) => (
                <div key={b.bucket} className="vs-card p-5">
                  <div className="flex items-center justify-between text-xs text-slate-400">
                    <span>{BUCKET_LABELS[b.bucket] || b.bucket}</span>
                    <Clock className="h-4 w-4 text-slate-500" />
                  </div>
                  <p className="mt-2.5 text-2xl font-bold text-white">
                    {formatInr(b.outstanding_amount_inr)}
                  </p>
                  <p className="text-xs text-slate-400 mt-1">{b.count} invoice(s)</p>
                </div>
              ))}
            </div>
          )}

          {activeTab === 'planner' && planner && (
            <div className="vs-card overflow-x-auto">
              {planner.recommendations.length === 0 ? (
                <div className="p-6">
                  <EmptyState
                    icon={CalendarClock}
                    title="No payment recommendations"
                    description="No pending payables require prioritized scheduling right now."
                  />
                </div>
              ) : (
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-900/90 border-b border-slate-800 text-slate-400 uppercase tracking-wider">
                    <tr>
                      <th className="p-3.5">Priority</th>
                      <th className="p-3.5">Invoice</th>
                      <th className="p-3.5">Vendor</th>
                      <th className="p-3.5">Outstanding</th>
                      <th className="p-3.5">Flags</th>
                      <th className="p-3.5">Reason</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/70">
                    {planner.recommendations.map((rec) => (
                      <tr key={rec.invoice_id} className="hover:bg-slate-800/30">
                        <td className="p-3.5">
                          <StatusBadge status={rec.priority} />
                        </td>
                        <td className="p-3.5 font-mono text-white">{rec.invoice_number}</td>
                        <td className="p-3.5 text-slate-300">{rec.vendor_name}</td>
                        <td className="p-3.5 font-semibold text-white">
                          {formatInr(rec.outstanding_amount)}
                        </td>
                        <td className="p-3.5 space-x-1.5">
                          {rec.is_high_value && <StatusBadge status="warning" label="High Value" />}
                          {rec.duplicate_payment_risk && <StatusBadge status="critical" label="Dup Risk" />}
                        </td>
                        <td className="p-3.5 text-slate-300">{rec.recommendation_reason}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              )}
            </div>
          )}

          {activeTab === 'cashflow' && cashFlow && (
            <div className="space-y-6">
              <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                <StatCard
                  title="Confirmed Liabilities"
                  value={formatInr(cashFlow.confirmed_liabilities_inr)}
                  icon={Banknote}
                  accent="slate"
                />
                <StatCard
                  title="Expected Liabilities"
                  value={formatInr(cashFlow.expected_liabilities_inr)}
                  icon={TrendingUp}
                  accent="amber"
                />
                <StatCard
                  title="Est. Cash Requirements"
                  value={formatInr(cashFlow.estimated_cash_requirements_inr)}
                  icon={IndianRupee}
                  accent="indigo"
                />
                <div className="vs-card p-5 flex flex-col justify-between">
                  <span className="text-xs font-medium uppercase tracking-wider text-slate-400">
                    Bank Cash Balance
                  </span>
                  <p className="mt-2 text-sm font-semibold text-slate-300">
                    Unavailable (Not Connected)
                  </p>
                  <p className="text-[11px] text-slate-500 mt-1">Read-only ledger mode</p>
                </div>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <div className="vs-card p-5">
                  <h3 className="text-sm font-semibold text-white mb-4">Weekly Expected Outflows</h3>
                  <div className="space-y-2.5 text-xs">
                    {cashFlow.weekly_schedule.length === 0 ? (
                      <p className="text-slate-400">No weekly outflows scheduled.</p>
                    ) : (
                      cashFlow.weekly_schedule.map((w) => (
                        <div key={w.week_starting} className="flex justify-between border-b border-slate-800/80 pb-2">
                          <span className="font-mono text-slate-300">Week of {w.week_starting}</span>
                          <span className="font-semibold text-white">
                            {formatInr(w.expected_outflow_inr)}
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                <div className="vs-card p-5">
                  <h3 className="text-sm font-semibold text-white mb-4">Vendor Concentration</h3>
                  <div className="space-y-2.5 text-xs">
                    {cashFlow.vendor_concentration.length === 0 ? (
                      <p className="text-slate-400">No vendor concentration data.</p>
                    ) : (
                      cashFlow.vendor_concentration.map((vc) => (
                        <div
                          key={vc.vendor_id || vc.vendor_name}
                          className="flex items-center justify-between border-b border-slate-800/80 pb-2"
                        >
                          <span className="text-slate-200">{vc.vendor_name}</span>
                          <span className={vc.exceeds_threshold ? 'font-bold text-rose-400' : 'text-slate-300'}>
                            {vc.share_pct}% ({formatInr(vc.outstanding_amount_inr)})
                          </span>
                        </div>
                      ))
                    )}
                  </div>
                </div>
              </div>
            </div>
          )}

          {activeTab === 'vendors' && vendorRisk && (
            <div className="space-y-4">
              <FilterBar className="justify-between">
                <span className="text-xs text-slate-300">
                  Evidence Gate: {vendorRisk.evidence_gate_rule}. Operational indicators never imply fraud.
                </span>
                <select
                  value={riskBandFilter}
                  onChange={(e) => setRiskBandFilter(e.target.value)}
                  className="vs-input w-full sm:w-48"
                >
                  <option value="">All Risk Bands</option>
                  <option value="low">Low</option>
                  <option value="moderate">Moderate</option>
                  <option value="elevated">Elevated</option>
                  <option value="insufficient_data">Insufficient Data</option>
                </select>
              </FilterBar>

              {filteredVendors.length === 0 ? (
                <EmptyState
                  icon={Building2}
                  title="No vendors match risk band"
                  description="Clear the risk band filter or add vendors to view risk profiles."
                />
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                  {filteredVendors.map((v) => (
                    <div key={v.vendor_id} className="vs-card p-5 space-y-3">
                      <div className="flex items-start justify-between gap-3">
                        <div>
                          <h3 className="text-sm font-semibold text-white">{v.vendor_name}</h3>
                          <p className="text-xs font-mono text-slate-400 mt-0.5">
                            {v.vendor_id} · GSTIN {v.gstin}
                          </p>
                        </div>
                        <StatusBadge
                          status={v.risk_band}
                          label={`${v.risk_band}${v.risk_score != null ? ` (${v.risk_score}/100)` : ''}`}
                        />
                      </div>
                      <p className="text-xs text-slate-300 leading-relaxed">{v.risk_prediction_summary}</p>
                      <button
                        type="button"
                        onClick={() => handleViewVendorHistory(v.vendor_id)}
                        className="text-xs font-semibold text-indigo-400 hover:text-indigo-300 hover:underline"
                      >
                        {historyLoading ? 'Loading...' : 'View Risk History & Evidence'}
                      </button>
                    </div>
                  ))}
                </div>
              )}

              {selectedVendorHistory && (
                <div className="rounded-2xl border border-indigo-500/30 bg-indigo-500/10 p-5 space-y-3">
                  <div className="flex items-center justify-between">
                    <h4 className="text-sm font-semibold text-white">
                      History: {selectedVendorHistory.vendor_name} ({selectedVendorHistory.event_count} events)
                    </h4>
                    <button
                      type="button"
                      onClick={() => setSelectedVendorHistory(null)}
                      className="text-xs text-slate-300 hover:text-white underline"
                    >
                      Close
                    </button>
                  </div>
                  {selectedVendorHistory.events.length === 0 ? (
                    <p className="text-xs text-slate-300">No investigation, reconciliation, or GRN events yet.</p>
                  ) : (
                    <ul className="space-y-1.5 text-xs text-slate-200 font-mono">
                      {selectedVendorHistory.events.map((ev) => (
                        <li key={ev.record_id} className="rounded-lg bg-slate-950/60 px-3 py-1.5 border border-slate-800">
                          [{ev.event_type}] {ev.record_id} — {ev.status} ({ev.timestamp})
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          )}
        </>
      )}

      <Modal
        open={Boolean(paymentModalInv)}
        onClose={() => setPaymentModalInv(null)}
        title={`Record Verified Payment — ${paymentModalInv?.invoice_number || ''}`}
        description="Records an already-executed external payment in the ledger. Never initiates bank transfers."
      >
        <form onSubmit={handleRecordPayment} className="space-y-4">
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">Amount (INR) *</label>
            <input
              type="text"
              required
              value={payAmount}
              onChange={(e) => setPayAmount(e.target.value)}
              className="vs-input w-full"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">Payment Date *</label>
              <input
                type="date"
                required
                value={payDate}
                onChange={(e) => setPayDate(e.target.value)}
                className="vs-input w-full"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">Method</label>
              <input
                type="text"
                value={payMethod}
                onChange={(e) => setPayMethod(e.target.value)}
                className="vs-input w-full"
              />
            </div>
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">UTR / Reference</label>
            <input
              type="text"
              value={payRef}
              onChange={(e) => setPayRef(e.target.value)}
              className="vs-input w-full"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">Notes</label>
            <input
              type="text"
              value={payNotes}
              onChange={(e) => setPayNotes(e.target.value)}
              className="vs-input w-full"
            />
          </div>
          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setPaymentModalInv(null)}
              className="vs-btn-secondary"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={paySubmitting}
              className="vs-btn-primary"
            >
              {paySubmitting ? 'Recording...' : 'Record Entry'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
