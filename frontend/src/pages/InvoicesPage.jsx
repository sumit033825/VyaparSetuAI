import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import {
  AlertTriangle,
  CheckCircle2,
  Copy,
  ExternalLink,
  FileText,
  GitCompare,
  Layers,
  Loader2,
  RefreshCw,
  ShieldCheck,
  UploadCloud,
  X,
} from 'lucide-react'
import {
  confirmDocumentReview,
  fetchDocumentBatches,
  fetchInvoiceDetail,
  fetchInvoices,
  getBatchFileUrl,
  reprocessBatch,
  reprocessInvoice,
  runReconciliation,
  uploadInvoiceFile,
} from '../api/client'
import { useWorkspace } from '../context/WorkspaceContext'
import { NoWorkspaceState, PageHeader, useToast } from '../components/ui'

const STATUS_STYLES = {
  validated: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  needs_review: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  flagged: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
  pending_approval: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
  uploaded: 'bg-slate-500/15 text-slate-300 border-slate-500/30',
}

const DOC_TYPE_STYLES = {
  TAX_INVOICE: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
  CREDIT_NOTE: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  DEBIT_NOTE: 'bg-purple-500/15 text-purple-300 border-purple-500/30',
  UNKNOWN: 'bg-slate-600/20 text-slate-300 border-slate-600',
}

function StatusBadge({ status }) {
  const style = STATUS_STYLES[status] || 'bg-slate-700/40 text-slate-300 border-slate-600'
  return (
    <span className={`px-2.5 py-0.5 rounded-full text-xs font-medium border ${style}`}>
      {status?.replace(/_/g, ' ') || 'unknown'}
    </span>
  )
}

function DocTypeBadge({ docType }) {
  const style = DOC_TYPE_STYLES[docType] || DOC_TYPE_STYLES.UNKNOWN
  return (
    <span className={`px-2 py-0.5 rounded-md text-[10px] font-semibold uppercase border ${style}`}>
      {(docType || 'TAX_INVOICE').replace(/_/g, ' ')}
    </span>
  )
}

function formatInr(value) {
  if (value === null || value === undefined) return '—'
  return `₹${Number(value).toLocaleString('en-IN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`
}

export default function InvoicesPage() {
  const navigate = useNavigate()
  const { activeWorkspaceId, loading: wsLoading } = useWorkspace()
  const { toast } = useToast()
  const [invoices, setInvoices] = useState([])
  const [batches, setBatches] = useState([])
  const [statusFilter, setStatusFilter] = useState('')
  const [selectedBatchId, setSelectedBatchId] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)

  const [dragActive, setDragActive] = useState(false)
  const [uploading, setUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState(0)
  const [uploadNotice, setUploadNotice] = useState(null)
  const [uploadError, setUploadError] = useState(null)

  const [selectedInvoice, setSelectedInvoice] = useState(null)
  const [reprocessingId, setReprocessingId] = useState(null)
  const [reprocessingBatchId, setReprocessingBatchId] = useState(null)
  const [confirming, setConfirming] = useState(false)
  const fileInputRef = useRef(null)

  const loadAll = async (filter = statusFilter, batchId = selectedBatchId) => {
    if (!activeWorkspaceId) {
      setInvoices([])
      setBatches([])
      setSelectedInvoice(null)
      setLoading(false)
      return
    }
    setLoading(true)
    setError(null)
    try {
      const [invRes, batchRes] = await Promise.all([
        fetchInvoices(filter, batchId),
        fetchDocumentBatches(),
      ])
      setInvoices(invRes.items || [])
      setBatches(batchRes.items || [])
    } catch (err) {
      setError(err?.response?.data?.detail?.message || 'Failed to load invoices and batches.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setSelectedInvoice(null)
    loadAll(statusFilter, selectedBatchId)
  }, [activeWorkspaceId, statusFilter, selectedBatchId])

  const handleFileUpload = async (file) => {
    if (!file) return
    setUploadError(null)
    setUploadNotice(null)
    const allowed = ['.pdf', '.png', '.jpg', '.jpeg']
    const lower = file.name.toLowerCase()
    if (!allowed.some((ext) => lower.endsWith(ext))) {
      setUploadError('Unsupported file type. Please upload PDF, PNG, JPG, or JPEG.')
      return
    }
    if (file.size > 10 * 1024 * 1024) {
      setUploadError('File exceeds the 10 MB maximum upload limit.')
      return
    }

    setUploading(true)
    setUploadProgress(0)
    try {
      const created = await uploadInvoiceFile(file, setUploadProgress)
      const count = created?.detected_document_count || 1
      setUploadNotice(
        `Processed '${file.name}': detected ${count} financial document${count > 1 ? 's' : ''}.`
      )
      setSelectedInvoice(created)
      await loadAll(statusFilter, selectedBatchId)
    } catch (err) {
      const detail = err?.response?.data?.detail
      if (err?.response?.status === 409 && (detail?.existing_invoice_id || detail?.existing_batch_id)) {
        setUploadError(detail.message || 'Duplicate file upload blocked.')
        if (detail.existing_invoice_id) {
          await handleSelectInvoice(detail.existing_invoice_id)
        }
      } else {
        setUploadError(
          typeof detail === 'string' ? detail : detail?.message || 'Upload or extraction failed.'
        )
      }
    } finally {
      setUploading(false)
      setUploadProgress(0)
      if (fileInputRef.current) fileInputRef.current.value = ''
    }
  }

  const handleSelectInvoice = async (invoiceId) => {
    try {
      const detail = await fetchInvoiceDetail(invoiceId)
      setSelectedInvoice(detail)
    } catch {
      // Keep current selection state
    }
  }

  const handleReprocessDocument = async (invoiceId) => {
    setReprocessingId(invoiceId)
    try {
      const updated = await reprocessInvoice(invoiceId)
      setSelectedInvoice(updated)
      await loadAll(statusFilter, selectedBatchId)
    } catch (err) {
      setUploadError(err?.response?.data?.detail || 'Document reprocessing failed.')
    } finally {
      setReprocessingId(null)
    }
  }

  const handleReprocessBatch = async (batchId) => {
    setReprocessingBatchId(batchId)
    try {
      const res = await reprocessBatch(batchId)
      setUploadNotice(
        `Reprocessed batch '${res.batch.source_filename}': ${res.documents.length} document(s) updated.`
      )
      await loadAll(statusFilter, selectedBatchId)
    } catch (err) {
      setUploadError(err?.response?.data?.detail || 'Batch reprocessing failed.')
    } finally {
      setReprocessingBatchId(null)
    }
  }

  const handleConfirmReview = async (invoiceId) => {
    setConfirming(true)
    try {
      const updated = await confirmDocumentReview(invoiceId, 'Confirmed via Invoices UI')
      setSelectedInvoice(updated)
      await loadAll(statusFilter, selectedBatchId)
    } catch (err) {
      setUploadError(err?.response?.data?.detail || 'Failed to confirm review.')
    } finally {
      setConfirming(false)
    }
  }

  if (!wsLoading && !activeWorkspaceId) {
    return (
      <NoWorkspaceState
        title="No Workspace Selected"
        description="Create or select a workspace to upload invoices, run OCR extraction, and manage document batches."
      />
    )
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Multi-Document Invoice Intelligence"
        description="Page-isolated extraction for Tax Invoices, Credit Notes & Debit Notes with signed GST reconciliation."
        actions={
          <div className="flex flex-wrap items-center gap-2">
          {selectedBatchId && (
            <button
              onClick={() => setSelectedBatchId('')}
              className="px-3 py-2 rounded-xl text-xs bg-slate-800 hover:bg-slate-700 text-slate-200"
            >
              Clear Batch Filter
            </button>
          )}
          <select
            value={statusFilter}
            onChange={(e) => setStatusFilter(e.target.value)}
            className="px-3.5 py-2 rounded-xl bg-surface-900 border border-slate-700 text-sm text-slate-200"
          >
            <option value="">All Statuses</option>
            <option value="validated">Validated</option>
            <option value="needs_review">Needs Review</option>
            <option value="flagged">Flagged</option>
            <option value="pending_approval">Pending Approval</option>
          </select>
        </div>
        }
      />

      {/* Drag & Drop Upload Zone */}
      <div
        onDragOver={(e) => {
          e.preventDefault()
          setDragActive(true)
        }}
        onDragLeave={() => setDragActive(false)}
        onDrop={(e) => {
          e.preventDefault()
          setDragActive(false)
          handleFileUpload(e.dataTransfer.files?.[0])
        }}
        className={`rounded-2xl border-2 border-dashed p-6 transition-colors ${
          dragActive
            ? 'border-indigo-400 bg-indigo-500/10'
            : 'border-slate-700/80 bg-surface-900/70 hover:border-slate-600'
        }`}
      >
        <div className="flex flex-col sm:flex-row items-center justify-between gap-4">
          <div className="flex items-center gap-4">
            <div className="p-3 rounded-2xl bg-indigo-500/15 text-indigo-400">
              <UploadCloud className="w-6 h-6" />
            </div>
            <div>
              <p className="text-sm font-medium text-white">
                Drag & drop a single or multi-document PDF / image, or browse files
              </p>
              <p className="text-xs text-slate-400 mt-0.5">
                Supports PDF, PNG, JPG, JPEG up to 10 MB. Identical files are blocked with SHA-256 audit logging.
              </p>
            </div>
          </div>
          <div>
            <input
              ref={fileInputRef}
              type="file"
              accept=".pdf,.png,.jpg,.jpeg"
              className="hidden"
              onChange={(e) => handleFileUpload(e.target.files?.[0])}
            />
            <button
              type="button"
              disabled={uploading}
              onClick={() => fileInputRef.current?.click()}
              className="px-4 py-2.5 rounded-xl text-xs font-medium bg-indigo-600 hover:bg-indigo-500 disabled:opacity-50 text-white transition"
            >
              {uploading ? 'Processing...' : 'Browse Files'}
            </button>
          </div>
        </div>

        {uploading && (
          <div className="mt-4">
            <div className="flex justify-between text-xs text-slate-300 mb-1">
              <span>Uploading & splitting pages...</span>
              <span>{uploadProgress}%</span>
            </div>
            <div className="h-2 rounded-full bg-slate-800 overflow-hidden">
              <div
                className="h-full bg-gradient-to-r from-indigo-500 to-emerald-500 transition-all"
                style={{ width: `${uploadProgress}%` }}
              />
            </div>
          </div>
        )}

        {uploadNotice && (
          <div className="mt-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 p-3 text-xs text-emerald-300 flex items-center gap-2">
            <CheckCircle2 className="w-4 h-4 shrink-0" />
            <span>{uploadNotice}</span>
          </div>
        )}

        {uploadError && (
          <div className="mt-4 rounded-xl bg-rose-500/10 border border-rose-500/30 p-3 text-xs text-rose-300 flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{String(uploadError)}</span>
          </div>
        )}
      </div>

      {/* Document Batches View */}
      {batches.length > 0 && (
        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5 space-y-3">
          <div className="flex items-center gap-2 text-sm font-semibold text-white">
            <Layers className="w-4 h-4 text-indigo-400" />
            <span>Uploaded Document Batches ({batches.length})</span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3">
            {batches.map((b) => (
              <div
                key={b.batch_id}
                className={`rounded-xl border p-4 transition ${
                  selectedBatchId === b.batch_id
                    ? 'border-indigo-500/50 bg-indigo-500/10'
                    : 'border-slate-800 bg-surface-800/50'
                }`}
              >
                <div className="flex items-start justify-between gap-2">
                  <button
                    onClick={() =>
                      setSelectedBatchId(selectedBatchId === b.batch_id ? '' : b.batch_id)
                    }
                    className="text-left"
                  >
                    <p className="text-sm font-medium text-white truncate max-w-[210px]">
                      {b.source_filename}
                    </p>
                    <p className="text-[11px] text-slate-400 mt-0.5">
                      {b.total_pages} page(s) · {b.detected_document_count} doc(s)
                    </p>
                  </button>
                  <StatusBadge status={b.needs_review_count > 0 ? 'needs_review' : 'validated'} />
                </div>
                <div className="mt-3 flex items-center justify-between text-[11px] text-slate-400">
                  <span>
                    Valid: <strong className="text-emerald-300">{b.successful_count}</strong> · Review:{' '}
                    <strong className="text-amber-300">{b.needs_review_count}</strong>
                  </span>
                  <div className="flex items-center gap-2">
                    <a
                      href={getBatchFileUrl(b.batch_id)}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-indigo-300 hover:text-indigo-200"
                    >
                      <ExternalLink className="w-3 h-3" />
                      View
                    </a>
                    <button
                      onClick={() => handleReprocessBatch(b.batch_id)}
                      disabled={reprocessingBatchId === b.batch_id}
                      className="inline-flex items-center gap-1 text-slate-300 hover:text-white"
                    >
                      <RefreshCw
                        className={`w-3 h-3 ${
                          reprocessingBatchId === b.batch_id ? 'animate-spin' : ''
                        }`}
                      />
                      Reprocess
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {error && (
        <div className="rounded-xl bg-amber-500/10 border border-amber-500/30 p-4 text-sm text-amber-200">
          {error}
        </div>
      )}

      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        {/* Individual Documents Table */}
        <div
          className={`${
            selectedInvoice ? 'xl:col-span-2' : 'xl:col-span-3'
          } rounded-2xl bg-surface-900/80 border border-slate-800/90 overflow-hidden`}
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-surface-800/70 text-xs uppercase text-slate-400">
                <tr>
                  <th className="px-4 py-3">Document</th>
                  <th className="px-4 py-3">Vendor</th>
                  <th className="px-4 py-3">Pages / Date</th>
                  <th className="px-4 py-3">Grand Total</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Extraction Conf.</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {loading ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                      <Loader2 className="w-5 h-5 animate-spin inline mr-2" />
                      Loading documents...
                    </td>
                  </tr>
                ) : invoices.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-10 text-center text-slate-500">
                      No documents found. Upload a PDF or image above to begin.
                    </td>
                  </tr>
                ) : (
                  invoices.map((inv) => (
                    <tr
                      key={inv.invoice_id}
                      onClick={() => handleSelectInvoice(inv.invoice_id)}
                      className={`cursor-pointer hover:bg-slate-800/40 transition ${
                        selectedInvoice?.invoice_id === inv.invoice_id ? 'bg-indigo-500/10' : ''
                      }`}
                    >
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2 flex-wrap">
                          <DocTypeBadge docType={inv.document_type} />
                          <span className="font-medium text-white">
                            {inv.invoice_number || inv.invoice_id}
                          </span>
                          {inv.is_demo_data && (
                            <span className="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-300 text-[10px]">
                              Demo
                            </span>
                          )}
                          {(inv.duplicate_of_invoice_id ||
                            (inv.discrepancy_flags || []).some((f) => f.includes('duplicate'))) && (
                            <span
                              title={
                                inv.duplicate_of_invoice_id
                                  ? `Duplicate of ${inv.duplicate_of_invoice_id}`
                                  : 'Duplicate detected'
                              }
                              className="px-1.5 py-0.5 rounded bg-rose-500/15 text-rose-300 border border-rose-500/30 text-[10px] font-medium"
                            >
                              Duplicate{inv.duplicate_of_invoice_id ? ` of ${inv.duplicate_of_invoice_id}` : ''}
                            </span>
                          )}
                        </div>
                        <div className="text-xs text-slate-500 mt-0.5">
                          {inv.source_filename || inv.invoice_id}
                        </div>
                      </td>
                      <td className="px-4 py-3">
                        <div className="text-slate-200">{inv.vendor_name || '—'}</div>
                        <div className="text-xs text-slate-500">{inv.vendor_gstin || 'No GSTIN'}</div>
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-300">
                        <div>{inv.invoice_date || '—'}</div>
                        {inv.source_page_numbers?.length > 0 && (
                          <div className="text-slate-500">
                            Page {inv.source_page_numbers.join(', ')}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 text-slate-200 font-medium">
                        {formatInr(inv.total_amount)}
                      </td>
                      <td className="px-4 py-3">
                        <StatusBadge status={inv.status} />
                      </td>
                      <td className="px-4 py-3 text-xs text-slate-300">
                        {inv.extraction_confidence !== null && inv.extraction_confidence !== undefined ? (
                          <div>
                            <span className="font-medium">
                              {Math.round(inv.extraction_confidence * 100)}%
                            </span>
                            {inv.validation_warnings?.length > 0 && (
                              <div className="text-[10px] text-amber-300/90">
                                {inv.validation_warnings.length} warning
                                {inv.validation_warnings.length > 1 ? 's' : ''}
                              </div>
                            )}
                          </div>
                        ) : (
                          '—'
                        )}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Document Detail Panel */}
        {selectedInvoice && (
          <div className="rounded-2xl bg-surface-900/90 border border-slate-800 p-5 space-y-4">
            <div className="flex items-start justify-between gap-2">
              <div>
                <div className="flex items-center gap-2">
                  <DocTypeBadge docType={selectedInvoice.document_type} />
                  {selectedInvoice.source_page_numbers?.length > 0 && (
                    <span className="text-[11px] text-slate-400">
                      Page {selectedInvoice.source_page_numbers.join(', ')}
                    </span>
                  )}
                </div>
                <h3 className="text-base font-semibold text-white mt-1">
                  {selectedInvoice.invoice_number || selectedInvoice.invoice_id}
                </h3>
                <p className="text-xs text-slate-400">
                  {selectedInvoice.source_filename || 'Seeded demo record'}
                </p>
              </div>
              <button
                onClick={() => setSelectedInvoice(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <StatusBadge status={selectedInvoice.status} />
              {selectedInvoice.extraction_confidence !== null &&
                selectedInvoice.extraction_confidence !== undefined && (
                  <span className="px-2 py-0.5 rounded-full text-[11px] bg-slate-800 text-slate-200 border border-slate-700">
                    Extraction: {Math.round(selectedInvoice.extraction_confidence * 100)}%
                  </span>
                )}
              {selectedInvoice.extraction_mode && (
                <span className="px-2 py-0.5 rounded-full text-[11px] bg-slate-800 text-slate-300">
                  {selectedInvoice.extraction_mode}
                </span>
              )}
              <div className="ml-auto flex items-center gap-2">
                {selectedInvoice.batch_id && (
                  <a
                    href={getBatchFileUrl(selectedInvoice.batch_id)}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs bg-slate-800 hover:bg-slate-700 text-indigo-300"
                  >
                    <ExternalLink className="w-3 h-3" />
                    PDF
                  </a>
                )}
                {selectedInvoice.stored_filename && (
                  <button
                    onClick={() => handleReprocessDocument(selectedInvoice.invoice_id)}
                    disabled={reprocessingId === selectedInvoice.invoice_id}
                    className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs bg-slate-800 hover:bg-slate-700 text-slate-200"
                  >
                    <RefreshCw
                      className={`w-3 h-3 ${
                        reprocessingId === selectedInvoice.invoice_id ? 'animate-spin' : ''
                      }`}
                    />
                    Reprocess
                  </button>
                )}
                <button
                  onClick={async () => {
                    try {
                      await runReconciliation(selectedInvoice.invoice_id)
                      navigate('/reconciliation')
                    } catch {
                      navigate('/reconciliation')
                    }
                  }}
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg text-xs bg-indigo-600/20 hover:bg-indigo-600/30 text-indigo-300 border border-indigo-500/30"
                >
                  <GitCompare className="w-3 h-3" />
                  Reconcile
                </button>
              </div>
            </div>

            {selectedInvoice.status === 'needs_review' && (
              <button
                onClick={() => handleConfirmReview(selectedInvoice.invoice_id)}
                disabled={confirming}
                className="w-full inline-flex items-center justify-center gap-2 px-3 py-2 rounded-xl text-xs font-medium bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300 border border-emerald-500/30"
              >
                <ShieldCheck className="w-4 h-4" />
                {confirming ? 'Confirming...' : 'Confirm Human Review & Mark Validated'}
              </button>
            )}

            {/* Duplicate Alert */}
            {selectedInvoice.duplicate_of_invoice_id && (
              <div className="rounded-xl bg-rose-500/10 border border-rose-500/30 p-3 text-xs text-rose-200 flex items-start gap-2">
                <Copy className="w-4 h-4 text-rose-400 shrink-0 mt-0.5" />
                <div>
                  <p className="font-medium">Duplicate Document Alert</p>
                  <p className="text-rose-300/80 mt-0.5">
                    Matches existing document{' '}
                    <button
                      onClick={() => handleSelectInvoice(selectedInvoice.duplicate_of_invoice_id)}
                      className="underline font-mono text-rose-200"
                    >
                      {selectedInvoice.duplicate_of_invoice_id}
                    </button>
                    .
                  </p>
                </div>
              </div>
            )}

            {/* Validation Warnings */}
            {selectedInvoice.validation_warnings?.length > 0 ? (
              <div className="rounded-xl bg-amber-500/10 border border-amber-500/30 p-3 space-y-1">
                <p className="text-xs font-medium text-amber-300 flex items-center gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5" />
                  Validation Warnings
                </p>
                <ul className="list-disc list-inside text-xs text-amber-200/90 space-y-0.5">
                  {selectedInvoice.validation_warnings.map((w, i) => (
                    <li key={i}>{w}</li>
                  ))}
                </ul>
              </div>
            ) : (
              <div className="rounded-xl bg-emerald-500/10 border border-emerald-500/30 p-3 text-xs text-emerald-300 flex items-center gap-2">
                <CheckCircle2 className="w-4 h-4" />
                <span>Signed financial reconciliation & validation passed.</span>
              </div>
            )}

            {/* Extracted Fields */}
            <dl className="grid grid-cols-2 gap-x-4 gap-y-2.5 text-xs pt-2 border-t border-slate-800">
              <div>
                <dt className="text-slate-500">Vendor</dt>
                <dd className="text-slate-200 font-medium">{selectedInvoice.vendor_name || '—'}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Vendor GSTIN</dt>
                <dd className="text-slate-200 font-mono">{selectedInvoice.vendor_gstin || '—'}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Original Invoice Ref</dt>
                <dd className="text-slate-200 font-mono">
                  {selectedInvoice.original_invoice_number || '—'}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Order ID</dt>
                <dd className="text-slate-200 font-mono">{selectedInvoice.order_id || '—'}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Document Date</dt>
                <dd className="text-slate-200">{selectedInvoice.invoice_date || '—'}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Place of Supply</dt>
                <dd className="text-slate-200">{selectedInvoice.place_of_supply || '—'}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Taxable Subtotal</dt>
                <dd className="text-slate-200">{formatInr(selectedInvoice.subtotal)}</dd>
              </div>
              <div>
                <dt className="text-slate-500">CGST / SGST / IGST</dt>
                <dd className="text-slate-200">
                  ₹{selectedInvoice.cgst_total ?? 0} / ₹{selectedInvoice.sgst_total ?? 0} / ₹
                  {selectedInvoice.igst_total ?? 0}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Shipping Adjustment</dt>
                <dd className="text-slate-200">{formatInr(selectedInvoice.shipping_adjustment)}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Exchange Adjustment</dt>
                <dd className="text-slate-200">{formatInr(selectedInvoice.exchange_adjustment)}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Extracted Grand Total</dt>
                <dd className="text-white font-semibold">{formatInr(selectedInvoice.total_amount)}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Reconciled Total</dt>
                <dd className="text-emerald-300 font-semibold">
                  {formatInr(selectedInvoice.reconciled_total)}
                </dd>
              </div>
            </dl>
          </div>
        )}
      </div>
    </div>
  )
}
