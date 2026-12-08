import { useEffect, useState } from 'react'
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from 'recharts'
import { AlertTriangle, CheckCircle2, FileSpreadsheet, IndianRupee, RefreshCw } from 'lucide-react'
import { fetchDashboardSummary, seedDemoData } from '../api/client'

function KpiCard({ title, value, subtitle, icon: Icon, accent }) {
  return (
    <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5 shadow-lg shadow-black/20">
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium uppercase tracking-wider text-slate-400">{title}</span>
        <div className={`p-2 rounded-xl ${accent}`}>
          <Icon className="w-4 h-4" />
        </div>
      </div>
      <div className="mt-3 text-2xl font-semibold text-white">{value}</div>
      {subtitle && <p className="mt-1 text-xs text-slate-400">{subtitle}</p>}
    </div>
  )
}

export default function DashboardPage({ health }) {
  const [summary, setSummary] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)
  const [seeding, setSeeding] = useState(false)

  const loadSummary = async () => {
    setLoading(true)
    setError(null)
    try {
      const data = await fetchDashboardSummary()
      setSummary(data)
    } catch (err) {
      const msg =
        err?.response?.data?.detail?.message ||
        'Backend or Supabase PostgreSQL is currently disconnected. Configure .env and start FastAPI.'
      setError(msg)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadSummary()
  }, [])

  const handleSeed = async () => {
    setSeeding(true)
    try {
      await seedDemoData()
      await loadSummary()
    } finally {
      setSeeding(false)
    }
  }

  const kpis = summary?.kpis || {
    total_invoices: 0,
    total_invoice_value_inr: 0,
    flagged_or_pending_count: 0,
    pending_approvals: 0,
    total_vendors: 0,
    total_purchase_orders: 0,
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold text-white">Invoice Intelligence Overview</h2>
          <p className="text-sm text-slate-400">
            Phase 1 Foundation — Live Supabase PostgreSQL metrics and reconciliation workspace
          </p>
        </div>
        <div className="flex items-center gap-3">
          {summary?.contains_demo_data && (
            <span className="px-3 py-1 rounded-full text-xs font-medium bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
              Synthetic Demo Data Active
            </span>
          )}
          <button
            onClick={handleSeed}
            disabled={seeding || health?.database !== 'connected'}
            className="inline-flex items-center gap-2 px-4 py-2 rounded-xl text-xs font-medium bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white transition"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${seeding ? 'animate-spin' : ''}`} />
            Seed Demo Data
          </button>
        </div>
      </div>

      {error && (
        <div className="rounded-2xl bg-amber-500/10 border border-amber-500/30 p-4 text-sm text-amber-200 flex items-start gap-3">
          <AlertTriangle className="w-5 h-5 text-amber-400 shrink-0 mt-0.5" />
          <div>
            <p className="font-medium">Database Disconnected</p>
            <p className="text-xs text-amber-300/80 mt-0.5">{error}</p>
          </div>
        </div>
      )}

      <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
        <KpiCard
          title="Total Invoices"
          value={loading ? '...' : kpis.total_invoices}
          subtitle={`${kpis.total_purchase_orders} Purchase Orders`}
          icon={FileSpreadsheet}
          accent="bg-indigo-500/15 text-indigo-400"
        />
        <KpiCard
          title="Total Value (INR)"
          value={loading ? '...' : `₹${Number(kpis.total_invoice_value_inr).toLocaleString('en-IN')}`}
          subtitle="Across tracked invoices"
          icon={IndianRupee}
          accent="bg-emerald-500/15 text-emerald-400"
        />
        <KpiCard
          title="Flagged / Pending"
          value={loading ? '...' : kpis.flagged_or_pending_count}
          subtitle="Requires review"
          icon={AlertTriangle}
          accent="bg-amber-500/15 text-amber-400"
        />
        <KpiCard
          title="Active Vendors"
          value={loading ? '...' : kpis.total_vendors}
          subtitle="Live GSTN lookup: Unavailable"
          icon={CheckCircle2}
          accent="bg-sky-500/15 text-sky-400"
        />
      </div>

      <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-6">
        <h3 className="text-base font-medium text-white mb-1">Invoice Status Breakdown</h3>
        <p className="text-xs text-slate-400 mb-6">
          Aggregated directly from Supabase PostgreSQL (`invoices` table)
        </p>
        <div className="h-72 w-full">
          {summary?.status_breakdown?.length ? (
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={summary.status_breakdown}>
                <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                <XAxis dataKey="status" stroke="#94a3b8" fontSize={12} />
                <YAxis stroke="#94a3b8" fontSize={12} />
                <Tooltip
                  contentStyle={{
                    backgroundColor: '#0f172a',
                    borderColor: '#334155',
                    borderRadius: '0.75rem',
                    color: '#f8fafc',
                  }}
                />
                <Bar dataKey="count" fill="#6366f1" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <div className="h-full flex items-center justify-center text-sm text-slate-500">
              {loading ? 'Loading chart...' : 'No invoice records found yet.'}
            </div>
          )}
        </div>
      </div>
    </div>
  )
}
