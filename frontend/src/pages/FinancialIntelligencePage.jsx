import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  Banknote,
  Building2,
  CalendarClock,
  CheckCircle2,
  Clock,
  Loader2,
  RefreshCw,
  ShieldAlert,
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
  const [payMessage, setPayMessage] = useState('')

  async function loadAll() {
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
    loadAll()
  }, [])

  async function handleViewVendorHistory(vendorId) {
    setHistoryLoading(true)
    try {
      const hist = await fetchVendorRiskHistory(vendorId)
      setSelectedVendorHistory(hist)
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to load vendor history.')
    } finally {
      setHistoryLoading(false)
    }
  }

  async function handleRecordPayment(e) {
    e.preventDefault()
    if (!paymentModalInv) return
    setPaySubmitting(true)
    setError('')
    setPayMessage('')
    try {
      const res = await recordPaymentEntry({
        invoice_id: paymentModalInv.invoice_id,
        entry_type: 'payment',
        amount_paid: payAmount,
        payment_date: payDate,
        recorded_by: 'demo_user',
        payment_reference: payRef || null,
        payment_method: payMethod || null,
        notes: payNotes || null,
      })
      setPayMessage(
        `${res.governance_note} Payment ${res.payment_id} recorded (remaining: ${formatInr(
          res.remaining_balance_inr
        )}).`
      )
      setPaymentModalInv(null)
      setPayAmount('')
      setPayRef('')
      setPayNotes('')
      await loadAll()
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to record verified payment.')
    } finally {
      setPaySubmitting(false)
    }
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
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">Financial Intelligence</h1>
          <p className="text-sm text-slate-600 mt-1">
            Decimal-accurate payables, ageing, payment planning, cash flow liabilities, and vendor risk.
          </p>
        </div>
        <button
          type="button"
          onClick={loadAll}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900 flex flex-wrap items-center justify-between gap-2">
        <span>
          <strong>Governance Notice:</strong> Approved or reconciled invoices are never assumed paid. Only
          verified payment ledger entries reduce outstanding payables. Demo workspace identity active (RBAC
          planned for Phase 4).
        </span>
        {cashFlow && !cashFlow.bank_balance_available && (
          <span className="font-semibold">Bank Balance Integration: Unavailable</span>
        )}
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>{error}</span>
          </div>
          <button type="button" onClick={loadAll} className="text-xs font-semibold underline">
            Retry
          </button>
        </div>
      )}

      {payMessage && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{payMessage}</span>
        </div>
      )}

      <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-2">
        {TABS.map((t) => (
          <button
            key={t.id}
            type="button"
            onClick={() => setActiveTab(t.id)}
            className={`px-3.5 py-2 rounded-lg text-sm font-medium transition ${
              activeTab === t.id
                ? 'bg-indigo-600 text-white'
                : 'bg-white text-slate-700 border border-slate-200 hover:bg-slate-50'
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      {loading ? (
        <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
          {[1, 2, 3].map((i) => (
            <div key={i} className="h-28 rounded-xl bg-slate-200/70 animate-pulse" />
          ))}
        </div>
      ) : (
        <>
          {activeTab === 'overview' && dashboard && (
            <div className="space-y-6">
              <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <span className="text-xs text-slate-500">Total Billed</span>
                  <p className="mt-1 text-xl font-bold text-slate-900">
                    {formatInr(dashboard.kpis.total_billed_inr)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <span className="text-xs text-slate-500">Outstanding Payables</span>
                  <p className="mt-1 text-xl font-bold text-indigo-700">
                    {formatInr(dashboard.kpis.total_outstanding_payables_inr)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <span className="text-xs text-slate-500">Verified Paid</span>
                  <p className="mt-1 text-xl font-bold text-emerald-700">
                    {formatInr(dashboard.kpis.total_verified_paid_inr)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <span className="text-xs text-slate-500">Overdue Amount</span>
                  <p className="mt-1 text-xl font-bold text-rose-700">
                    {formatInr(dashboard.kpis.overdue_invoice_amount_inr)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <span className="text-xs text-slate-500">
                    Upcoming ({dashboard.thresholds.due_soon_days}d)
                  </span>
                  <p className="mt-1 text-xl font-bold text-amber-700">
                    {formatInr(dashboard.kpis.upcoming_payments_inr)}
                  </p>
                </div>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <h2 className="text-sm font-semibold text-slate-900 mb-3">
                    Paid vs. Unpaid Summary ({dashboard.paid_vs_unpaid.payment_tracking_mode})
                  </h2>
                  <div className="grid grid-cols-3 gap-3 text-center">
                    <div className="rounded-lg bg-emerald-50 p-3">
                      <p className="text-xs text-emerald-800">Paid</p>
                      <p className="text-lg font-bold text-emerald-900">
                        {dashboard.paid_vs_unpaid.paid_count}
                      </p>
                    </div>
                    <div className="rounded-lg bg-amber-50 p-3">
                      <p className="text-xs text-amber-800">Partial</p>
                      <p className="text-lg font-bold text-amber-900">
                        {dashboard.paid_vs_unpaid.partially_paid_count}
                      </p>
                    </div>
                    <div className="rounded-lg bg-slate-100 p-3">
                      <p className="text-xs text-slate-700">Unpaid</p>
                      <p className="text-lg font-bold text-slate-900">
                        {dashboard.paid_vs_unpaid.unpaid_count}
                      </p>
                    </div>
                  </div>
                </div>

                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <h2 className="text-sm font-semibold text-slate-900 mb-3">Monthly Payable Trends</h2>
                  {dashboard.monthly_trends.length === 0 ? (
                    <p className="text-xs text-slate-500">No monthly data available.</p>
                  ) : (
                    <div className="space-y-2 text-xs">
                      {dashboard.monthly_trends.map((m) => (
                        <div
                          key={m.month}
                          className="flex items-center justify-between border-b border-slate-100 pb-1.5"
                        >
                          <span className="font-mono font-medium text-slate-800">{m.month}</span>
                          <span className="text-slate-600">Billed: {formatInr(m.total_billed)}</span>
                          <span className="font-semibold text-indigo-700">
                            Outstanding: {formatInr(m.outstanding_amount)}
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white p-5">
                <h2 className="text-sm font-semibold text-slate-900 mb-3">
                  Vendor-Wise Outstanding Balances
                </h2>
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-xs">
                    <thead className="border-b border-slate-200 text-slate-500">
                      <tr>
                        <th className="py-2 pr-4">Vendor</th>
                        <th className="py-2 pr-4">Invoices</th>
                        <th className="py-2 pr-4">Outstanding</th>
                        <th className="py-2">Overdue</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {dashboard.vendor_balances.map((v) => (
                        <tr key={v.vendor_id || v.vendor_name}>
                          <td className="py-2 pr-4 font-medium text-slate-900">{v.vendor_name}</td>
                          <td className="py-2 pr-4 text-slate-700">{v.invoice_count}</td>
                          <td className="py-2 pr-4 font-semibold text-slate-900">
                            {formatInr(v.outstanding_amount)}
                          </td>
                          <td className="py-2 text-rose-700">{formatInr(v.overdue_amount)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </div>
          )}

          {activeTab === 'payables' && (
            <div className="space-y-4">
              <div className="flex flex-wrap gap-3 bg-white p-4 rounded-xl border border-slate-200">
                <input
                  type="text"
                  placeholder="Search invoice or vendor..."
                  value={searchTerm}
                  onChange={(e) => setSearchTerm(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm flex-1 min-w-[200px]"
                />
                <select
                  value={paymentStatusFilter}
                  onChange={(e) => setPaymentStatusFilter(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
                >
                  <option value="">All Payment Statuses</option>
                  <option value="unpaid">Unpaid</option>
                  <option value="partially_paid">Partially Paid</option>
                  <option value="paid">Paid</option>
                </select>
                <label className="inline-flex items-center gap-2 text-sm text-slate-700">
                  <input
                    type="checkbox"
                    checked={overdueOnly}
                    onChange={(e) => setOverdueOnly(e.target.checked)}
                  />
                  Overdue only
                </label>
              </div>

              <div className="rounded-xl border border-slate-200 bg-white overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                    <tr>
                      <th className="p-3">Invoice</th>
                      <th className="p-3">Vendor</th>
                      <th className="p-3">Due Date (Source)</th>
                      <th className="p-3">Total</th>
                      <th className="p-3">Paid</th>
                      <th className="p-3">Outstanding</th>
                      <th className="p-3">Status</th>
                      <th className="p-3">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100">
                    {filteredPayables.length === 0 ? (
                      <tr>
                        <td colSpan={8} className="p-6 text-center text-slate-500">
                          No payables match your filters.
                        </td>
                      </tr>
                    ) : (
                      filteredPayables.map((r) => (
                        <tr key={r.invoice_id}>
                          <td className="p-3 font-medium text-slate-900">{r.invoice_number}</td>
                          <td className="p-3 text-slate-700">{r.vendor_name}</td>
                          <td className="p-3">
                            <span className="text-slate-900">{r.effective_due_date || 'Undated'}</span>
                            <span className="ml-1.5 text-[11px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-600">
                              {r.is_due_date_calculated ? 'Calculated' : r.due_date_source}
                            </span>
                          </td>
                          <td className="p-3 text-slate-700">{formatInr(r.total_amount)}</td>
                          <td className="p-3 text-emerald-700">{formatInr(r.paid_amount)}</td>
                          <td className="p-3 font-semibold text-slate-900">
                            {formatInr(r.outstanding_amount)}
                          </td>
                          <td className="p-3">
                            <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-800">
                              {r.payment_status}
                            </span>
                          </td>
                          <td className="p-3">
                            {r.payment_status !== 'paid' && (
                              <button
                                type="button"
                                onClick={() => {
                                  setPaymentModalInv(r)
                                  setPayAmount(r.outstanding_amount)
                                }}
                                className="text-indigo-600 font-semibold hover:underline"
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
                <div key={b.bucket} className="rounded-xl border border-slate-200 bg-white p-4">
                  <div className="flex items-center justify-between text-xs text-slate-500">
                    <span>{BUCKET_LABELS[b.bucket] || b.bucket}</span>
                    <Clock className="h-4 w-4 text-slate-400" />
                  </div>
                  <p className="mt-2 text-xl font-bold text-slate-900">
                    {formatInr(b.outstanding_amount_inr)}
                  </p>
                  <p className="text-xs text-slate-500 mt-1">{b.count} invoice(s)</p>
                </div>
              ))}
            </div>
          )}

          {activeTab === 'planner' && planner && (
            <div className="rounded-xl border border-slate-200 bg-white overflow-x-auto">
              <table className="w-full text-left text-xs">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-600">
                  <tr>
                    <th className="p-3">Priority</th>
                    <th className="p-3">Invoice</th>
                    <th className="p-3">Vendor</th>
                    <th className="p-3">Outstanding</th>
                    <th className="p-3">Flags</th>
                    <th className="p-3">Reason</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {planner.recommendations.map((rec) => (
                    <tr key={rec.invoice_id}>
                      <td className="p-3 font-semibold uppercase text-slate-900">{rec.priority}</td>
                      <td className="p-3 text-slate-900">{rec.invoice_number}</td>
                      <td className="p-3 text-slate-700">{rec.vendor_name}</td>
                      <td className="p-3 font-semibold text-slate-900">
                        {formatInr(rec.outstanding_amount)}
                      </td>
                      <td className="p-3 space-x-1">
                        {rec.is_high_value && (
                          <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800">
                            High Value
                          </span>
                        )}
                        {rec.duplicate_payment_risk && (
                          <span className="px-1.5 py-0.5 rounded bg-rose-100 text-rose-800">
                            Dup Risk
                          </span>
                        )}
                      </td>
                      <td className="p-3 text-slate-600">{rec.recommendation_reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {activeTab === 'cashflow' && cashFlow && (
            <div className="space-y-6">
              <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <span className="text-xs text-slate-500">Confirmed Liabilities</span>
                  <p className="mt-1 text-xl font-bold text-slate-900">
                    {formatInr(cashFlow.confirmed_liabilities_inr)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <span className="text-xs text-slate-500">Expected Liabilities</span>
                  <p className="mt-1 text-xl font-bold text-amber-700">
                    {formatInr(cashFlow.expected_liabilities_inr)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4">
                  <span className="text-xs text-slate-500">Est. Cash Requirements</span>
                  <p className="mt-1 text-xl font-bold text-indigo-700">
                    {formatInr(cashFlow.estimated_cash_requirements_inr)}
                  </p>
                </div>
                <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                  <span className="text-xs text-slate-500">Bank Cash Balance</span>
                  <p className="mt-1 text-sm font-semibold text-slate-700">Unavailable (Not Connected)</p>
                </div>
              </div>

              <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <h3 className="text-sm font-semibold text-slate-900 mb-3">Weekly Expected Outflows</h3>
                  <div className="space-y-2 text-xs">
                    {cashFlow.weekly_schedule.map((w) => (
                      <div key={w.week_starting} className="flex justify-between border-b border-slate-100 pb-1">
                        <span className="font-mono text-slate-700">Week of {w.week_starting}</span>
                        <span className="font-semibold text-slate-900">
                          {formatInr(w.expected_outflow_inr)}
                        </span>
                      </div>
                    ))}
                  </div>
                </div>

                <div className="rounded-xl border border-slate-200 bg-white p-5">
                  <h3 className="text-sm font-semibold text-slate-900 mb-3">Vendor Concentration</h3>
                  <div className="space-y-2 text-xs">
                    {cashFlow.vendor_concentration.map((vc) => (
                      <div
                        key={vc.vendor_id || vc.vendor_name}
                        className="flex items-center justify-between border-b border-slate-100 pb-1"
                      >
                        <span className="text-slate-800">{vc.vendor_name}</span>
                        <span className={vc.exceeds_threshold ? 'font-bold text-rose-700' : 'text-slate-700'}>
                          {vc.share_pct}% ({formatInr(vc.outstanding_amount_inr)})
                        </span>
                      </div>
                    ))}
                  </div>
                </div>
              </div>
            </div>
          )}

          {activeTab === 'vendors' && vendorRisk && (
            <div className="space-y-4">
              <div className="flex items-center justify-between bg-white p-4 rounded-xl border border-slate-200">
                <span className="text-xs text-slate-600">
                  Evidence Gate: {vendorRisk.evidence_gate_rule}. Operational indicators never imply fraud.
                </span>
                <select
                  value={riskBandFilter}
                  onChange={(e) => setRiskBandFilter(e.target.value)}
                  className="rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
                >
                  <option value="">All Risk Bands</option>
                  <option value="low">Low</option>
                  <option value="moderate">Moderate</option>
                  <option value="elevated">Elevated</option>
                  <option value="insufficient_data">Insufficient Data</option>
                </select>
              </div>

              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {filteredVendors.map((v) => (
                  <div key={v.vendor_id} className="rounded-xl border border-slate-200 bg-white p-5 space-y-3">
                    <div className="flex items-start justify-between">
                      <div>
                        <h3 className="text-sm font-bold text-slate-900">{v.vendor_name}</h3>
                        <p className="text-xs font-mono text-slate-500">
                          {v.vendor_id} · GSTIN {v.gstin}
                        </p>
                      </div>
                      <span className="px-2.5 py-0.5 rounded-full text-xs font-semibold bg-slate-100 text-slate-800">
                        {v.risk_band} {v.risk_score != null ? `(${v.risk_score}/100)` : ''}
                      </span>
                    </div>
                    <p className="text-xs text-slate-700">{v.risk_prediction_summary}</p>
                    <button
                      type="button"
                      onClick={() => handleViewVendorHistory(v.vendor_id)}
                      className="text-xs font-semibold text-indigo-600 hover:underline"
                    >
                      {historyLoading ? 'Loading...' : 'View Risk History & Evidence'}
                    </button>
                  </div>
                ))}
              </div>

              {selectedVendorHistory && (
                <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-5 space-y-2">
                  <div className="flex items-center justify-between">
                    <h4 className="text-sm font-bold text-slate-900">
                      History: {selectedVendorHistory.vendor_name} ({selectedVendorHistory.event_count} events)
                    </h4>
                    <button
                      type="button"
                      onClick={() => setSelectedVendorHistory(null)}
                      className="text-xs text-slate-600 underline"
                    >
                      Close
                    </button>
                  </div>
                  {selectedVendorHistory.events.length === 0 ? (
                    <p className="text-xs text-slate-600">No investigation, reconciliation, or GRN events yet.</p>
                  ) : (
                    <ul className="space-y-1 text-xs text-slate-800">
                      {selectedVendorHistory.events.map((ev) => (
                        <li key={ev.record_id}>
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

      {paymentModalInv && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <form
            onSubmit={handleRecordPayment}
            className="bg-white rounded-xl max-w-md w-full p-6 space-y-4 shadow-xl"
          >
            <h3 className="text-base font-bold text-slate-900">
              Record Verified Payment — {paymentModalInv.invoice_number}
            </h3>
            <p className="text-xs text-slate-600">
              Records an already-executed external payment in the ledger. Never initiates bank transfers.
            </p>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Amount (INR)</label>
              <input
                type="text"
                required
                value={payAmount}
                onChange={(e) => setPayAmount(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
              />
            </div>
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Payment Date</label>
                <input
                  type="date"
                  required
                  value={payDate}
                  onChange={(e) => setPayDate(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Method</label>
                <input
                  type="text"
                  value={payMethod}
                  onChange={(e) => setPayMethod(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
                />
              </div>
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">UTR / Reference</label>
              <input
                type="text"
                value={payRef}
                onChange={(e) => setPayRef(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1">Notes</label>
              <input
                type="text"
                value={payNotes}
                onChange={(e) => setPayNotes(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
              />
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setPaymentModalInv(null)}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={paySubmitting}
                className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {paySubmitting ? 'Recording...' : 'Record Entry'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
