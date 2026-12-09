import { useEffect, useState } from 'react'
import { BarChart3, Download, FileSpreadsheet, FileText } from 'lucide-react'
import { downloadReport, fetchReport, fetchVendors } from '../api/client'
import {
  DataTable,
  ErrorState,
  FilterBar,
  LoadingSkeleton,
  NoWorkspaceState,
  PageHeader,
  StatCard,
  StatusBadge,
  useToast,
} from '../components/ui'
import { useWorkspace } from '../context/WorkspaceContext'

const REPORT_TABS = [
  { key: 'reconciliation', label: 'Reconciliation' },
  { key: 'invoice_processing', label: 'Invoice Processing' },
  { key: 'vendor', label: 'Vendor' },
  { key: 'financial', label: 'Financial' },
  { key: 'approval', label: 'Approval (HITL)' },
  { key: 'audit_trail', label: 'Audit Trail' },
]

export default function ReportsPage() {
  const { activeWorkspaceId, activeWorkspace } = useWorkspace()
  const toast = useToast()

  const [reportType, setReportType] = useState('reconciliation')
  const [startDate, setStartDate] = useState('')
  const [endDate, setEndDate] = useState('')
  const [vendorId, setVendorId] = useState('')
  const [statusFilter, setStatusFilter] = useState('')
  const [vendors, setVendors] = useState([])
  const [report, setReport] = useState(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [exporting, setExporting] = useState('')

  useEffect(() => {
    if (!activeWorkspaceId) {
      setVendors([])
      setReport(null)
      return
    }
    fetchVendors({ limit: 200 })
      .then((res) => setVendors(res?.items || []))
      .catch(() => setVendors([]))
  }, [activeWorkspaceId])

  async function loadReport() {
    if (!activeWorkspaceId) return
    setLoading(true)
    setError('')
    try {
      const data = await fetchReport(reportType, {
        start_date: startDate || undefined,
        end_date: endDate || undefined,
        vendor_id: vendorId || undefined,
        status: statusFilter || undefined,
      })
      setReport(data)
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to generate report.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    if (activeWorkspaceId) {
      loadReport()
    }
  }, [activeWorkspaceId, reportType])

  async function handleExport(fmt) {
    if (!activeWorkspaceId) return
    setExporting(fmt)
    try {
      const blob = await downloadReport(reportType, fmt, {
        start_date: startDate || undefined,
        end_date: endDate || undefined,
        vendor_id: vendorId || undefined,
        status: statusFilter || undefined,
      })
      const url = URL.createObjectURL(blob)
      const a = document.createElement('a')
      a.href = url
      a.download = `${activeWorkspace?.workspace_code || 'workspace'}_${reportType}_report.${fmt}`
      document.body.appendChild(a)
      a.click()
      a.remove()
      URL.revokeObjectURL(url)
      toast.success(`Exported ${reportType.replace(/_/g, ' ')} report as ${fmt.toUpperCase()}.`)
    } catch {
      toast.error(`Failed to export ${fmt.toUpperCase()} report.`)
    } finally {
      setExporting('')
    }
  }

  if (!activeWorkspaceId) {
    return <NoWorkspaceState moduleName="Reports & Exports" />
  }

  const summaryEntries = Object.entries(report?.summary || {})
  const columns = (report?.columns || []).map((c) => ({
    key: c.key,
    label: c.label,
    render:
      c.key === 'status' || c.key === 'review_status' || c.key === 'risk_band'
        ? (row) => <StatusBadge status={row[c.key]} />
        : undefined,
  }))

  return (
    <div className="space-y-6">
      <PageHeader
        title="Reports & Audit Exports"
        subtitle="Workspace-scoped financial, reconciliation, vendor, approval, and immutable audit reports."
        badge={<StatusBadge status="active" label={activeWorkspace?.workspace_code} />}
        actions={
          <>
            <button
              type="button"
              onClick={() => handleExport('csv')}
              disabled={Boolean(exporting) || loading}
              className="vs-btn-secondary"
            >
              <FileSpreadsheet className="h-4 w-4 text-emerald-400" />
              {exporting === 'csv' ? 'Exporting CSV...' : 'Export CSV'}
            </button>
            <button
              type="button"
              onClick={() => handleExport('pdf')}
              disabled={Boolean(exporting) || loading}
              className="vs-btn-primary"
            >
              <Download className="h-4 w-4" />
              {exporting === 'pdf' ? 'Exporting PDF...' : 'Export PDF'}
            </button>
          </>
        }
      />

      <div className="flex flex-wrap gap-2">
        {REPORT_TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            onClick={() => setReportType(tab.key)}
            className={`rounded-xl px-4 py-2 text-xs font-medium transition-all ${
              reportType === tab.key
                ? 'bg-indigo-600 text-white shadow-sm shadow-indigo-950/50'
                : 'border border-slate-800 bg-surface-900 text-slate-300 hover:border-slate-700 hover:text-white'
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      <FilterBar>
        <div className="flex flex-wrap items-center gap-3 flex-1">
          <input
            type="date"
            aria-label="Start Date"
            value={startDate}
            onChange={(e) => setStartDate(e.target.value)}
            className="vs-input w-auto"
          />
          <span className="text-xs text-slate-500">to</span>
          <input
            type="date"
            aria-label="End Date"
            value={endDate}
            onChange={(e) => setEndDate(e.target.value)}
            className="vs-input w-auto"
          />
          <select
            aria-label="Vendor Filter"
            value={vendorId}
            onChange={(e) => setVendorId(e.target.value)}
            className="vs-input w-auto min-w-[180px]"
          >
            <option value="">All Vendors</option>
            {vendors.map((v) => (
              <option key={v.vendor_id} value={v.vendor_id}>
                {v.name}
              </option>
            ))}
          </select>
          <input
            type="text"
            aria-label="Status Filter"
            placeholder="Status filter (optional)"
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="vs-input w-auto min-w-[160px]"
          />
        </div>
        <button type="button" onClick={loadReport} disabled={loading} className="vs-btn-primary text-xs">
          Apply Filters
        </button>
      </FilterBar>

      {error && <ErrorState message={error} onRetry={loadReport} />}

      {loading ? (
        <LoadingSkeleton cards={4} rows={5} />
      ) : (
        <>
          {summaryEntries.length > 0 && (
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              {summaryEntries.map(([k, v]) => (
                <StatCard
                  key={k}
                  label={k.replace(/_/g, ' ')}
                  value={String(v)}
                  icon={k.includes('audit') ? FileText : BarChart3}
                  tone="indigo"
                />
              ))}
            </div>
          )}

          <DataTable
            columns={columns}
            rows={report?.rows || []}
            emptyIcon={BarChart3}
            emptyTitle={`No ${report?.title || 'Report'} Records`}
            emptyDescription="No workspace records matched your current date, vendor, or status filters."
          />
        </>
      )}
    </div>
  )
}
