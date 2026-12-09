import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  ResponsiveContainer,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from 'recharts'
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  FileSpreadsheet,
  FileText,
  GitCompareArrows,
  IndianRupee,
  ListChecks,
  RefreshCw,
} from 'lucide-react'
import { fetchDashboardSummary, seedDemoData } from '../api/client'
import { useWorkspace } from '../context/WorkspaceContext'
import {
  ChartCard,
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  NoWorkspaceState,
  PageHeader,
  StatCard,
  StatusBadge,
  useToast,
} from '../components/ui'

export default function DashboardPage({ health }) {
  const { activeWorkspace, activeWorkspaceId, loading: wsLoading } = useWorkspace()
  const { toast } = useToast()

  const [summary, setSummary] = useState(null)
  const [error, setError] = useState(null)
  const [loading, setLoading] = useState(true)
  const [seeding, setSeeding] = useState(false)

  const loadSummary = async () => {
    if (!activeWorkspaceId) {
      setSummary(null)
      setLoading(false)
      return
    }
    setLoading(true)
    setError(null)
    try {
      const data = await fetchDashboardSummary()
      setSummary(data)
    } catch (err) {
      const msg =
        err?.response?.data?.detail?.message ||
        err?.response?.data?.detail ||
        'Failed to load workspace dashboard metrics. Verify backend and database connectivity.'
      setError(typeof msg === 'string' ? msg : JSON.stringify(msg))
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadSummary()
  }, [activeWorkspaceId])

  const handleSeed = async () => {
    if (!activeWorkspaceId) return
    setSeeding(true)
    try {
      await seedDemoData()
      toast.success('Synthetic demo dataset seeded into active workspace.')
      await loadSummary()
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to seed demo dataset.')
    } finally {
      setSeeding(false)
    }
  }

  if (!wsLoading && !activeWorkspaceId) {
    return (
      <NoWorkspaceState
        title="No Workspace Selected"
        description="Create or select a workspace to view live invoice intelligence, reconciliation metrics, and pending human-in-the-loop actions."
      />
    )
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
      <PageHeader
        title="Invoice Intelligence Overview"
        description={
          activeWorkspace
            ? `Workspace: ${activeWorkspace.name} (${activeWorkspace.code}) — Live PostgreSQL metrics`
            : 'Live Supabase PostgreSQL metrics and reconciliation workspace'
        }
        badge={summary?.contains_demo_data ? 'Synthetic Demo Data Active' : undefined}
        actions={
          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={loadSummary}
              disabled={loading}
              className="vs-btn-secondary"
            >
              <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
              Refresh
            </button>
            <button
              type="button"
              onClick={handleSeed}
              disabled={seeding || health?.database !== 'connected'}
              className="vs-btn-primary"
            >
              <RefreshCw className={`w-4 h-4 ${seeding ? 'animate-spin' : ''}`} />
              Seed Demo Data
            </button>
          </div>
        }
      />

      {error && <ErrorState message={error} onRetry={loadSummary} />}

      {loading ? (
        <LoadingSkeleton variant="cards" count={4} />
      ) : (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          <StatCard
            title="Total Invoices"
            value={kpis.total_invoices}
            subtitle={`${kpis.total_purchase_orders} Purchase Orders`}
            icon={FileSpreadsheet}
            accent="indigo"
          />
          <StatCard
            title="Total Value (INR)"
            value={`₹${Number(kpis.total_invoice_value_inr || 0).toLocaleString('en-IN')}`}
            subtitle="Across tracked workspace invoices"
            icon={IndianRupee}
            accent="emerald"
          />
          <StatCard
            title="Flagged / Pending"
            value={kpis.flagged_or_pending_count}
            subtitle={`${kpis.pending_approvals} pending HITL approvals`}
            icon={AlertTriangle}
            accent="amber"
          />
          <StatCard
            title="Active Vendors"
            value={kpis.total_vendors}
            subtitle="Workspace vendor master"
            icon={CheckCircle2}
            accent="sky"
          />
        </div>
      )}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <ChartCard
          title="Invoice Status Breakdown"
          subtitle="Aggregated directly from workspace-scoped PostgreSQL records"
          className="lg:col-span-2"
        >
          <div className="h-72 w-full">
            {loading ? (
              <LoadingSkeleton variant="chart" />
            ) : summary?.status_breakdown?.length ? (
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={summary.status_breakdown}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#1e293b" />
                  <XAxis dataKey="status" stroke="#94a3b8" fontSize={12} />
                  <YAxis stroke="#94a3b8" fontSize={12} />
                  <Tooltip
                    contentStyle={{
                      backgroundColor: '#0d1424',
                      borderColor: '#334155',
                      borderRadius: '0.75rem',
                      color: '#f8fafc',
                    }}
                  />
                  <Bar dataKey="count" fill="#6366f1" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            ) : (
              <EmptyState
                icon={FileSpreadsheet}
                title="No invoice records yet"
                description="Upload an invoice or seed demo data to populate status analytics."
              />
            )}
          </div>
        </ChartCard>

        <div className="vs-card p-6 flex flex-col justify-between space-y-5">
          <div>
            <h3 className="text-base font-semibold text-white">Quick Workflows</h3>
            <p className="text-xs text-slate-400 mt-1">
              Jump directly to operational queues for {activeWorkspace?.name || 'your workspace'}.
            </p>
            <div className="mt-4 space-y-2.5">
              <Link
                to="/invoices"
                className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-900/60 px-3.5 py-2.5 text-sm text-slate-200 hover:border-indigo-500/40 hover:bg-slate-800/70 transition"
              >
                <span className="inline-flex items-center gap-2.5">
                  <FileText className="w-4 h-4 text-indigo-400" />
                  Upload &amp; Validate Invoices
                </span>
                <ArrowRight className="w-4 h-4 text-slate-500" />
              </Link>
              <Link
                to="/reconciliation"
                className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-900/60 px-3.5 py-2.5 text-sm text-slate-200 hover:border-indigo-500/40 hover:bg-slate-800/70 transition"
              >
                <span className="inline-flex items-center gap-2.5">
                  <GitCompareArrows className="w-4 h-4 text-sky-400" />
                  3-Way PO/GRN Reconciliation
                </span>
                <ArrowRight className="w-4 h-4 text-slate-500" />
              </Link>
              <Link
                to="/action-center"
                className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-900/60 px-3.5 py-2.5 text-sm text-slate-200 hover:border-indigo-500/40 hover:bg-slate-800/70 transition"
              >
                <span className="inline-flex items-center gap-2.5">
                  <ListChecks className="w-4 h-4 text-amber-400" />
                  Review Action Center
                </span>
                <StatusBadge status={kpis.flagged_or_pending_count > 0 ? 'warning' : 'success'} label={`${kpis.flagged_or_pending_count} open`} />
              </Link>
              <Link
                to="/reports"
                className="flex items-center justify-between rounded-xl border border-slate-800 bg-slate-900/60 px-3.5 py-2.5 text-sm text-slate-200 hover:border-indigo-500/40 hover:bg-slate-800/70 transition"
              >
                <span className="inline-flex items-center gap-2.5">
                  <FileSpreadsheet className="w-4 h-4 text-emerald-400" />
                  Export Audit &amp; Finance Reports
                </span>
                <ArrowRight className="w-4 h-4 text-slate-500" />
              </Link>
            </div>
          </div>

          <div className="rounded-xl border border-slate-800 bg-slate-950/60 px-3.5 py-2.5 text-xs text-slate-400">
            Human-in-the-loop (HITL) safeguards active: no automated payments or vendor emails.
          </div>
        </div>
      </div>
    </div>
  )
}
