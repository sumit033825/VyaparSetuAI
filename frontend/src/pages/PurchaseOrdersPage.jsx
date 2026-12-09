import { useEffect, useMemo, useRef, useState } from 'react'
import {
  AlertTriangle,
  CheckCircle2,
  ClipboardCheck,
  ExternalLink,
  FileUp,
  Loader2,
  Pencil,
  Plus,
  Search,
  Send,
  Trash2,
  X,
  XCircle,
} from 'lucide-react'
import {
  approvePurchaseOrder,
  cancelPurchaseOrder,
  createGoodsReceipt,
  createPurchaseOrder,
  fetchPOGoodsReceipts,
  fetchPOSummary,
  fetchPurchaseOrderDetail,
  fetchPurchaseOrders,
  fetchVendorPurchaseOrders,
  fetchVendors,
  getPOAttachmentUrl,
  submitPurchaseOrder,
  updatePurchaseOrder,
  uploadPOAttachment,
} from '../api/client'
import { useWorkspace } from '../context/WorkspaceContext'
import { NoWorkspaceState, PageHeader, useToast } from '../components/ui'

const PO_STATUS_STYLES = {
  DRAFT: 'bg-slate-600/20 text-slate-300 border-slate-600',
  PENDING_APPROVAL: 'bg-amber-500/15 text-amber-300 border-amber-500/30',
  APPROVED: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  open: 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30',
  SENT_TO_VENDOR: 'bg-sky-500/15 text-sky-300 border-sky-500/30',
  PARTIALLY_RECEIVED: 'bg-indigo-500/15 text-indigo-300 border-indigo-500/30',
  COMPLETED: 'bg-emerald-600/20 text-emerald-200 border-emerald-500/40',
  CANCELLED: 'bg-rose-500/15 text-rose-300 border-rose-500/30',
}

function POStatusBadge({ status }) {
  const style = PO_STATUS_STYLES[status] || PO_STATUS_STYLES.DRAFT
  return (
    <span className={`px-2.5 py-0.5 rounded-full text-xs font-medium border ${style}`}>
      {(status || 'DRAFT').replace(/_/g, ' ')}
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

const EMPTY_LINE_ITEM = {
  sku: '',
  description: '',
  hsn_sac: '',
  quantity: 1,
  unit: 'PCS',
  unit_price: 0,
  discount: 0,
  gst_rate: 18,
}

export default function PurchaseOrdersPage() {
  const { activeWorkspaceId, loading: wsLoading } = useWorkspace()
  const { toast } = useToast()
  const [summary, setSummary] = useState(null)
  const [pos, setPos] = useState([])
  const [vendors, setVendors] = useState([])
  const [statusFilter, setStatusFilter] = useState('')
  const [searchQuery, setSearchQuery] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)

  const [selectedPO, setSelectedPO] = useState(null)
  const [grnHistory, setGrnHistory] = useState([])
  const [vendorHistory, setVendorHistory] = useState(null)

  const [grnModalOpen, setGrnModalOpen] = useState(false)
  const [grnSaving, setGrnSaving] = useState(false)
  const [grnError, setGrnError] = useState(null)
  const [grnForm, setGrnForm] = useState({
    receipt_date: new Date().toISOString().slice(0, 10),
    notes: '',
    items: [],
  })

  const [modalOpen, setModalOpen] = useState(false)
  const [editingPoId, setEditingPoId] = useState(null)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState(null)

  const [form, setForm] = useState({
    po_number: '',
    vendor_id: '',
    issue_date: new Date().toISOString().slice(0, 10),
    expected_delivery_date: '',
    buyer_state_code: '27',
    billing_address: '',
    shipping_address: '',
    notes: '',
    line_items: [{ ...EMPTY_LINE_ITEM }],
  })

  const attachmentInputRef = useRef(null)

  const loadData = async () => {
    if (!activeWorkspaceId) {
      setSummary(null)
      setPos([])
      setVendors([])
      setSelectedPO(null)
      setGrnHistory([])
      setVendorHistory(null)
      setLoading(false)
      return
    }
    setLoading(true)
    setError(null)
    try {
      const [sumRes, poRes, vndRes] = await Promise.all([
        fetchPOSummary(),
        fetchPurchaseOrders({ status: statusFilter, search: searchQuery }),
        fetchVendors(),
      ])
      setSummary(sumRes)
      setPos(poRes.items || [])
      setVendors(vndRes.items || [])
    } catch (err) {
      const detail = err?.response?.data?.detail
      const status = err?.response?.status
      const msg =
        (typeof detail === 'string' ? detail : detail?.message) ||
        err?.message ||
        'Failed to load purchase orders.'
      setError(status ? `Failed to load purchase orders (HTTP ${status}): ${msg}` : msg)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setSelectedPO(null)
    setGrnHistory([])
    setVendorHistory(null)
    loadData()
  }, [activeWorkspaceId, statusFilter])

  const selectedVendor = useMemo(
    () => vendors.find((v) => v.vendor_id === form.vendor_id),
    [vendors, form.vendor_id]
  )

  const liveTotals = useMemo(() => {
    const isIntra =
      selectedVendor && selectedVendor.state_code === (form.buyer_state_code || '27')
    let subtotal = 0
    let discount = 0
    let taxable = 0
    let cgst = 0
    let sgst = 0
    let igst = 0

    for (const item of form.line_items) {
      const qty = Number(item.quantity) || 0
      const price = Number(item.unit_price) || 0
      const disc = Number(item.discount) || 0
      const rate = Number(item.gst_rate) || 0
      const gross = qty * price
      const lineTaxable = Math.max(0, gross - disc)
      const lineTax = (lineTaxable * rate) / 100
      subtotal += gross
      discount += disc
      taxable += lineTaxable
      if (isIntra) {
        cgst += lineTax / 2
        sgst += lineTax / 2
      } else {
        igst += lineTax
      }
    }
    return {
      subtotal,
      discount,
      taxable,
      cgst,
      sgst,
      igst,
      grandTotal: taxable + cgst + sgst + igst,
    }
  }, [form.line_items, form.buyer_state_code, selectedVendor])

  const openCreateModal = () => {
    setEditingPoId(null)
    setFormError(null)
    setForm({
      po_number: `PO-2026-${Math.floor(1000 + Math.random() * 9000)}`,
      vendor_id: vendors[0]?.vendor_id || '',
      issue_date: new Date().toISOString().slice(0, 10),
      expected_delivery_date: '',
      buyer_state_code: '27',
      billing_address: '',
      shipping_address: '',
      notes: '',
      line_items: [{ ...EMPTY_LINE_ITEM }],
    })
    setModalOpen(true)
  }

  const openEditModal = (po) => {
    setEditingPoId(po.po_id || po.po_number)
    setFormError(null)
    setForm({
      po_number: po.po_number,
      vendor_id: po.vendor_id,
      issue_date: po.issue_date,
      expected_delivery_date: po.expected_delivery_date || '',
      buyer_state_code: po.buyer_state_code || '27',
      billing_address: po.billing_address || '',
      shipping_address: po.shipping_address || '',
      notes: po.notes || '',
      line_items: (po.line_items || []).map((li) => ({
        sku: li.sku || '',
        description: li.description || '',
        hsn_sac: li.hsn_sac || '',
        quantity: li.quantity || 1,
        unit: li.unit || 'PCS',
        unit_price: li.unit_price || 0,
        discount: li.discount || 0,
        gst_rate: li.gst_rate ?? 18,
      })),
    })
    setModalOpen(true)
  }

  const handleSavePO = async (submitAfterSave = false) => {
    setFormError(null)
    if (!form.vendor_id) {
      setFormError('Please select a valid existing vendor.')
      return
    }
    if (!form.po_number.trim()) {
      setFormError('PO Number is required.')
      return
    }
    if (form.line_items.some((li) => !li.description.trim() || Number(li.quantity) <= 0)) {
      setFormError('Every line item requires a description and quantity > 0.')
      return
    }

    setSaving(true)
    try {
      const cleanItems = form.line_items.map((li) => ({
        sku: li.sku || null,
        description: li.description.trim(),
        hsn_sac: li.hsn_sac || null,
        quantity: Number(li.quantity),
        unit: li.unit || 'PCS',
        unit_price: Number(li.unit_price),
        discount: Number(li.discount || 0),
        gst_rate: Number(li.gst_rate || 0),
      }))

      let saved
      if (editingPoId) {
        saved = await updatePurchaseOrder(editingPoId, {
          expected_delivery_date: form.expected_delivery_date || null,
          buyer_state_code: form.buyer_state_code,
          billing_address: form.billing_address || null,
          shipping_address: form.shipping_address || null,
          notes: form.notes || null,
          line_items: cleanItems,
        })
      } else {
        saved = await createPurchaseOrder({
          po_number: form.po_number.trim(),
          vendor_id: form.vendor_id,
          issue_date: form.issue_date,
          expected_delivery_date: form.expected_delivery_date || null,
          buyer_state_code: form.buyer_state_code,
          billing_address: form.billing_address || null,
          shipping_address: form.shipping_address || null,
          notes: form.notes || null,
          line_items: cleanItems,
        })
      }

      if (submitAfterSave) {
        saved = await submitPurchaseOrder(saved.po_id || saved.po_number, 'Submitted from PO editor')
      }

      setModalOpen(false)
      setSelectedPO(saved)
      setNotice(
        submitAfterSave
          ? `PO ${saved.po_number} submitted for approval.`
          : `PO ${saved.po_number} saved as DRAFT.`
      )
      await loadData()
    } catch (err) {
      setFormError(err?.response?.data?.detail || 'Failed to save purchase order.')
    } finally {
      setSaving(false)
    }
  }

  const handleWorkflowAction = async (actionFn, po, successMsg) => {
    setError(null)
    setNotice(null)
    try {
      const updated = await actionFn(po.po_id || po.po_number)
      setSelectedPO(updated)
      setNotice(successMsg)
      await loadData()
    } catch (err) {
      setError(err?.response?.data?.detail || 'Workflow action failed.')
    }
  }

  const handleAttachmentUpload = async (file) => {
    if (!file || !selectedPO) return
    setError(null)
    try {
      const updated = await uploadPOAttachment(selectedPO.po_id || selectedPO.po_number, file)
      setSelectedPO(updated)
      setNotice(`Uploaded supporting PDF '${updated.attachment_filename}'.`)
      await loadData()
    } catch (err) {
      setError(err?.response?.data?.detail || 'PDF attachment upload failed.')
    } finally {
      if (attachmentInputRef.current) attachmentInputRef.current.value = ''
    }
  }

  const handleViewVendorHistory = async (vendorId) => {
    try {
      const res = await fetchVendorPurchaseOrders(vendorId)
      setVendorHistory(res)
    } catch {
      setVendorHistory(null)
    }
  }

  const loadPODetailAndGRNs = async (poIdOrNum) => {
    const [detail, grnRes] = await Promise.all([
      fetchPurchaseOrderDetail(poIdOrNum),
      fetchPOGoodsReceipts(poIdOrNum).catch(() => ({ items: [] })),
    ])
    setSelectedPO(detail)
    setGrnHistory(grnRes.items || [])
    setVendorHistory(null)
  }

  const openGrnModal = (po) => {
    setGrnError(null)
    const items = (po.po_items || []).map((it) => ({
      po_item_id: it.id,
      description: it.description,
      ordered: it.quantity,
      received: it.received_quantity || 0,
      remaining: it.remaining_quantity ?? Math.max(0, it.quantity - (it.received_quantity || 0)),
      receive_now: it.remaining_quantity ?? Math.max(0, it.quantity - (it.received_quantity || 0)),
    }))
    setGrnForm({
      receipt_date: new Date().toISOString().slice(0, 10),
      notes: '',
      items,
    })
    setGrnModalOpen(true)
  }

  const handleCreateGRN = async (e) => {
    e.preventDefault()
    if (!selectedPO) return
    setGrnError(null)
    const activeItems = grnForm.items
      .filter((it) => Number(it.receive_now) > 0)
      .map((it) => ({
        po_item_id: it.po_item_id,
        received_quantity: Number(it.receive_now),
      }))
    if (activeItems.length === 0) {
      setGrnError('Enter a positive received quantity for at least one line item.')
      return
    }

    setGrnSaving(true)
    try {
      const created = await createGoodsReceipt({
        po_id: selectedPO.po_id || selectedPO.po_number,
        vendor_id: selectedPO.vendor_id,
        receipt_date: grnForm.receipt_date,
        received_by: 'demo_user',
        notes: grnForm.notes || null,
        items: activeItems,
      })
      setGrnModalOpen(false)
      setNotice(`Recorded ${created.status} Goods Receipt ${created.grn_number}.`)
      await loadData()
      await loadPODetailAndGRNs(selectedPO.po_id || selectedPO.po_number)
    } catch (err) {
      const detail = err?.response?.data?.detail
      setGrnError(typeof detail === 'string' ? detail : detail?.message || 'Failed to record GRN.')
    } finally {
      setGrnSaving(false)
    }
  }

  if (!wsLoading && !activeWorkspaceId) {
    return (
      <NoWorkspaceState
        title="No Workspace Selected"
        description="Create or select a workspace to manage purchase orders, goods receipts, and vendor attachments."
      />
    )
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title="Purchase Order Management"
        description="Create, approve, track, and attach supporting PDFs for 3-way reconciliation."
        actions={
          <button
            type="button"
            onClick={openCreateModal}
            className="vs-btn-primary"
          >
            <Plus className="w-4 h-4" />
            New Purchase Order
          </button>
        }
      />

      {/* PO Dashboard KPIs */}
      <div className="grid grid-cols-2 sm:grid-cols-4 xl:grid-cols-7 gap-3">
        {[
          { label: 'Total POs', val: summary?.total_purchase_orders ?? 0 },
          { label: 'Draft', val: summary?.draft_count ?? 0 },
          { label: 'Pending Approval', val: summary?.pending_approval_count ?? 0 },
          { label: 'Approved', val: summary?.approved_count ?? 0 },
          { label: 'Part. Received', val: summary?.partially_received_count ?? 0 },
          { label: 'Completed', val: summary?.completed_count ?? 0 },
          { label: 'Total PO Value', val: formatInr(summary?.total_po_value_inr ?? 0) },
        ].map((kpi) => (
          <div
            key={kpi.label}
            className="rounded-xl bg-surface-900/80 border border-slate-800/90 p-3.5"
          >
            <div className="text-[11px] text-slate-400">{kpi.label}</div>
            <div className="text-lg font-semibold text-white mt-1 truncate">{kpi.val}</div>
          </div>
        ))}
      </div>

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

      {/* Search & Filter */}
      <div className="flex flex-col sm:flex-row gap-3">
        <div className="relative flex-1">
          <Search className="w-4 h-4 text-slate-500 absolute left-3.5 top-2.5" />
          <input
            type="text"
            placeholder="Search by PO number or vendor name..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && loadData()}
            className="w-full pl-10 pr-4 py-2 rounded-xl bg-surface-900 border border-slate-700 text-sm text-slate-200"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3.5 py-2 rounded-xl bg-surface-900 border border-slate-700 text-sm text-slate-200"
        >
          <option value="">All Statuses</option>
          <option value="DRAFT">Draft</option>
          <option value="PENDING_APPROVAL">Pending Approval</option>
          <option value="APPROVED">Approved</option>
          <option value="PARTIALLY_RECEIVED">Partially Received</option>
          <option value="COMPLETED">Completed</option>
          <option value="CANCELLED">Cancelled</option>
        </select>
        <button
          onClick={loadData}
          className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-200"
        >
          Search
        </button>
      </div>

      {/* Listing + Detail Grid */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        <div
          className={`${
            selectedPO ? 'xl:col-span-2' : 'xl:col-span-3'
          } rounded-2xl bg-surface-900/80 border border-slate-800/90 overflow-hidden`}
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-surface-800/70 text-xs uppercase text-slate-400">
                <tr>
                  <th className="px-4 py-3">PO Number</th>
                  <th className="px-4 py-3">Vendor</th>
                  <th className="px-4 py-3">PO Date</th>
                  <th className="px-4 py-3">Expected Delivery</th>
                  <th className="px-4 py-3">Grand Total</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {loading ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-10 text-center text-slate-400">
                      <Loader2 className="w-5 h-5 animate-spin inline mr-2" />
                      Loading purchase orders...
                    </td>
                  </tr>
                ) : pos.length === 0 ? (
                  <tr>
                    <td colSpan={7} className="px-4 py-10 text-center text-slate-500">
                      No purchase orders found. Click &ldquo;New Purchase Order&rdquo; to create one.
                    </td>
                  </tr>
                ) : (
                  pos.map((po) => {
                    const id = po.po_id || po.po_number
                    return (
                      <tr
                        key={id}
                        onClick={() => loadPODetailAndGRNs(id)}
                        className={`cursor-pointer hover:bg-slate-800/40 transition ${
                          selectedPO?.po_number === po.po_number ? 'bg-indigo-500/10' : ''
                        }`}
                      >
                        <td className="px-4 py-3 font-medium text-white">
                          <div className="flex items-center gap-2">
                            <ClipboardCheck className="w-4 h-4 text-indigo-400" />
                            <span>{po.po_number}</span>
                            {po.is_demo_data && (
                              <span className="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-300 text-[10px]">
                                Demo
                              </span>
                            )}
                          </div>
                        </td>
                        <td className="px-4 py-3">
                          <div className="text-slate-200">{po.vendor_name}</div>
                          <div className="text-xs text-slate-500 font-mono">{po.vendor_gstin}</div>
                        </td>
                        <td className="px-4 py-3 text-xs text-slate-300">{po.issue_date}</td>
                        <td className="px-4 py-3 text-xs text-slate-300">
                          {po.expected_delivery_date || '—'}
                        </td>
                        <td className="px-4 py-3 font-medium text-slate-200">
                          {formatInr(po.total_amount)}
                        </td>
                        <td className="px-4 py-3">
                          <POStatusBadge status={po.status} />
                        </td>
                        <td
                          className="px-4 py-3 text-xs"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <div className="flex items-center gap-1.5">
                            {po.status === 'DRAFT' && (
                              <>
                                <button
                                  onClick={() => openEditModal(po)}
                                  title="Edit Draft"
                                  className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200"
                                >
                                  <Pencil className="w-3.5 h-3.5" />
                                </button>
                                <button
                                  onClick={() =>
                                    handleWorkflowAction(
                                      submitPurchaseOrder,
                                      po,
                                      `Submitted ${po.po_number} for approval.`
                                    )
                                  }
                                  title="Submit for Approval"
                                  className="p-1.5 rounded-lg bg-indigo-600/20 hover:bg-indigo-600/30 text-indigo-300"
                                >
                                  <Send className="w-3.5 h-3.5" />
                                </button>
                              </>
                            )}
                            {po.status === 'PENDING_APPROVAL' && (
                              <button
                                onClick={() =>
                                  handleWorkflowAction(
                                    approvePurchaseOrder,
                                    po,
                                    `Approved ${po.po_number} (demo mode).`
                                  )
                                }
                                title="Approve (Demo Mode)"
                                className="px-2 py-1 rounded-lg bg-emerald-600/20 hover:bg-emerald-600/30 text-emerald-300"
                              >
                                Approve
                              </button>
                            )}
                            {po.status !== 'CANCELLED' && po.status !== 'COMPLETED' && (
                              <button
                                onClick={() =>
                                  handleWorkflowAction(
                                    cancelPurchaseOrder,
                                    po,
                                    `Cancelled ${po.po_number}.`
                                  )
                                }
                                title="Cancel PO"
                                className="p-1.5 rounded-lg bg-rose-500/15 hover:bg-rose-500/25 text-rose-300"
                              >
                                <XCircle className="w-3.5 h-3.5" />
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    )
                  })
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* PO Detail Panel */}
        {selectedPO && (
          <div className="rounded-2xl bg-surface-900/90 border border-slate-800 p-5 space-y-4">
            <div className="flex items-start justify-between">
              <div>
                <h3 className="text-base font-semibold text-white">{selectedPO.po_number}</h3>
                <p className="text-xs text-slate-400">
                  {selectedPO.vendor_name} · {selectedPO.vendor_gstin}
                </p>
              </div>
              <button
                onClick={() => setSelectedPO(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <POStatusBadge status={selectedPO.status} />
              {['APPROVED', 'SENT_TO_VENDOR', 'PARTIALLY_RECEIVED', 'open'].includes(
                selectedPO.status
              ) && (
                <button
                  onClick={() => openGrnModal(selectedPO)}
                  className="px-2.5 py-1 rounded-lg text-xs font-medium bg-indigo-600 hover:bg-indigo-500 text-white"
                >
                  Record Goods Receipt
                </button>
              )}
              <button
                onClick={() => handleViewVendorHistory(selectedPO.vendor_id)}
                className="ml-auto text-xs text-indigo-300 hover:text-indigo-200 underline"
              >
                Vendor PO History
              </button>
            </div>

            {vendorHistory && (
              <div className="rounded-xl bg-surface-800/70 border border-slate-700 p-3 text-xs space-y-1">
                <div className="font-medium text-white">
                  {vendorHistory.vendor_name} ({vendorHistory.count} POs)
                </div>
                {vendorHistory.items.slice(0, 5).map((vp) => (
                  <div key={vp.po_number} className="flex justify-between text-slate-300">
                    <span>{vp.po_number}</span>
                    <span>
                      {formatInr(vp.total_amount)} ({vp.status})
                    </span>
                  </div>
                ))}
              </div>
            )}

            {/* Line Items */}
            <div className="space-y-2 border-t border-slate-800 pt-3">
              <div className="text-xs font-medium text-slate-300">
                Line Items ({selectedPO.line_items?.length || 0})
              </div>
              <div className="space-y-1.5 max-h-48 overflow-y-auto">
                {(selectedPO.line_items || []).map((li, i) => (
                  <div
                    key={i}
                    className="rounded-lg bg-surface-800/50 border border-slate-800 p-2.5 text-xs flex justify-between gap-2"
                  >
                    <div>
                      <div className="text-slate-200 font-medium">{li.description}</div>
                      <div className="text-slate-500">
                        HSN: {li.hsn_sac || '—'} · Ord: {li.quantity} · Recv:{' '}
                        {li.received_quantity ?? 0} · Rem:{' '}
                        {Math.max(0, (li.quantity || 0) - (li.received_quantity || 0))} · GST{' '}
                        {li.gst_rate}%
                      </div>
                    </div>
                    <div className="text-right text-slate-200 font-medium shrink-0">
                      {formatInr(li.line_total || li.quantity * li.unit_price)}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Tax Summary */}
            <dl className="grid grid-cols-2 gap-2 text-xs border-t border-slate-800 pt-3">
              <div>
                <dt className="text-slate-500">Taxable Amount</dt>
                <dd className="text-slate-200">{formatInr(selectedPO.taxable_amount || selectedPO.subtotal)}</dd>
              </div>
              <div>
                <dt className="text-slate-500">CGST / SGST / IGST</dt>
                <dd className="text-slate-200">
                  ₹{selectedPO.cgst_total ?? 0} / ₹{selectedPO.sgst_total ?? 0} / ₹
                  {selectedPO.igst_total ?? 0}
                </dd>
              </div>
              <div>
                <dt className="text-slate-500">Grand Total</dt>
                <dd className="text-white font-semibold">{formatInr(selectedPO.total_amount)}</dd>
              </div>
              <div>
                <dt className="text-slate-500">Remaining Balance</dt>
                <dd className="text-emerald-300 font-semibold">
                  {formatInr(selectedPO.remaining_balance ?? selectedPO.total_amount)}
                </dd>
              </div>
            </dl>

            {/* Supporting PDF */}
            <div className="border-t border-slate-800 pt-3 flex items-center justify-between text-xs">
              <input
                ref={attachmentInputRef}
                type="file"
                accept=".pdf"
                className="hidden"
                onChange={(e) => handleAttachmentUpload(e.target.files?.[0])}
              />
              {selectedPO.attachment_filename ? (
                <a
                  href={getPOAttachmentUrl(selectedPO.po_id || selectedPO.po_number)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 text-indigo-300 hover:text-indigo-200"
                >
                  <ExternalLink className="w-3.5 h-3.5" />
                  {selectedPO.attachment_filename}
                </a>
              ) : (
                <span className="text-slate-500">No supporting PDF attached</span>
              )}
              <button
                onClick={() => attachmentInputRef.current?.click()}
                className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200"
              >
                <FileUp className="w-3.5 h-3.5" />
                Upload PDF
              </button>
            </div>

            {/* GRN History */}
            <div className="border-t border-slate-800 pt-3 space-y-1.5">
              <div className="text-xs font-medium text-slate-300">
                Goods Receipts ({grnHistory.length})
              </div>
              {grnHistory.length === 0 ? (
                <p className="text-xs text-slate-500">No goods receipts recorded yet.</p>
              ) : (
                grnHistory.map((g) => (
                  <div
                    key={g.grn_id}
                    className="rounded-lg bg-surface-800/50 border border-slate-800 p-2 text-xs flex justify-between"
                  >
                    <div>
                      <span className="text-slate-200 font-medium">{g.grn_number}</span>
                      <span className="text-slate-500 ml-2">{g.receipt_date}</span>
                    </div>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-medium ${
                        g.status === 'FULL'
                          ? 'bg-emerald-500/15 text-emerald-300'
                          : 'bg-indigo-500/15 text-indigo-300'
                      }`}
                    >
                      {g.status}
                    </span>
                  </div>
                ))
              )}
            </div>

            {/* Status History */}
            {selectedPO.status_history?.length > 0 && (
              <div className="border-t border-slate-800 pt-3 space-y-1.5">
                <div className="text-xs font-medium text-slate-300">Status History</div>
                {selectedPO.status_history.map((h, i) => (
                  <div key={i} className="text-[11px] text-slate-400 flex justify-between">
                    <span>
                      {h.from_status ? `${h.from_status} → ` : ''}
                      <strong className="text-slate-200">{h.to_status}</strong>
                    </span>
                    <span>{h.actor}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        )}
      </div>

      {/* Record Goods Receipt Modal */}
      {grnModalOpen && selectedPO && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <form
            onSubmit={handleCreateGRN}
            className="w-full max-w-2xl rounded-2xl bg-surface-900 border border-slate-700 p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <div>
                <h3 className="text-lg font-semibold text-white">
                  Record Goods Receipt ({selectedPO.po_number})
                </h3>
                <p className="text-xs text-slate-400">{selectedPO.vendor_name}</p>
              </div>
              <button
                type="button"
                onClick={() => setGrnModalOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {grnError && (
              <div className="rounded-xl bg-rose-500/10 border border-rose-500/30 p-3 text-xs text-rose-300">
                {String(grnError)}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block text-slate-400 mb-1">Receipt Date *</label>
                <input
                  type="date"
                  required
                  value={grnForm.receipt_date}
                  onChange={(e) => setGrnForm({ ...grnForm, receipt_date: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">Notes</label>
                <input
                  value={grnForm.notes}
                  onChange={(e) => setGrnForm({ ...grnForm, notes: e.target.value })}
                  placeholder="Challan / delivery note ref..."
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
            </div>

            <div className="space-y-2 max-h-60 overflow-y-auto">
              {grnForm.items.map((it, idx) => (
                <div
                  key={it.po_item_id}
                  className="grid grid-cols-5 gap-2 items-center rounded-xl bg-surface-800/50 border border-slate-800 p-3 text-xs"
                >
                  <div className="col-span-2 text-slate-200 font-medium">{it.description}</div>
                  <div className="text-slate-400">
                    Ord: {it.ordered} · Recv: {it.received}
                  </div>
                  <div className="text-amber-300">Rem: {it.remaining}</div>
                  <input
                    type="number"
                    min="0"
                    max={it.remaining}
                    step="0.001"
                    value={it.receive_now}
                    onChange={(e) => {
                      const next = [...grnForm.items]
                      next[idx] = { ...next[idx], receive_now: e.target.value }
                      setGrnForm({ ...grnForm, items: next })
                    }}
                    className="px-2.5 py-1.5 rounded-lg bg-surface-900 border border-slate-700 text-white"
                  />
                </div>
              ))}
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-800">
              <button
                type="button"
                onClick={() => setGrnModalOpen(false)}
                className="px-4 py-2 rounded-xl text-xs bg-slate-800 hover:bg-slate-700 text-slate-200"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={grnSaving}
                className="px-4 py-2 rounded-xl text-xs font-medium bg-indigo-600 hover:bg-indigo-500 text-white"
              >
                {grnSaving ? 'Recording...' : 'Submit Goods Receipt'}
              </button>
            </div>
          </form>
        </div>
      )}

      {/* Create / Edit PO Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4 overflow-y-auto">
          <div className="w-full max-w-4xl rounded-2xl bg-surface-900 border border-slate-700 p-6 space-y-5 my-8">
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-semibold text-white">
                {editingPoId ? `Edit Draft PO (${form.po_number})` : 'Create Purchase Order'}
              </h3>
              <button
                onClick={() => setModalOpen(false)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
              >
                <X className="w-5 h-5" />
              </button>
            </div>

            {formError && (
              <div className="rounded-xl bg-rose-500/10 border border-rose-500/30 p-3 text-xs text-rose-300">
                {String(formError)}
              </div>
            )}

            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs">
              <div>
                <label className="block text-slate-400 mb-1">PO Number *</label>
                <input
                  type="text"
                  disabled={!!editingPoId}
                  value={form.po_number}
                  onChange={(e) => setForm({ ...form, po_number: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white disabled:opacity-50"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-slate-400 mb-1">Vendor (Existing Records) *</label>
                <select
                  disabled={!!editingPoId}
                  value={form.vendor_id}
                  onChange={(e) => setForm({ ...form, vendor_id: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white disabled:opacity-50"
                >
                  <option value="">Select Vendor...</option>
                  {vendors.map((v) => (
                    <option key={v.vendor_id} value={v.vendor_id}>
                      {v.name} ({v.gstin})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-slate-400 mb-1">Buyer State Code</label>
                <input
                  type="text"
                  maxLength={2}
                  value={form.buyer_state_code}
                  onChange={(e) => setForm({ ...form, buyer_state_code: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">PO Date *</label>
                <input
                  type="date"
                  disabled={!!editingPoId}
                  value={form.issue_date}
                  onChange={(e) => setForm({ ...form, issue_date: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white disabled:opacity-50"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">Expected Delivery</label>
                <input
                  type="date"
                  value={form.expected_delivery_date}
                  onChange={(e) => setForm({ ...form, expected_delivery_date: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-slate-400 mb-1">Notes</label>
                <input
                  type="text"
                  value={form.notes}
                  onChange={(e) => setForm({ ...form, notes: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
            </div>

            {/* Dynamic Line Items */}
            <div className="space-y-2">
              <div className="flex items-center justify-between">
                <span className="text-xs font-medium text-slate-300">Line Items</span>
                <button
                  type="button"
                  onClick={() =>
                    setForm({ ...form, line_items: [...form.line_items, { ...EMPTY_LINE_ITEM }] })
                  }
                  className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-800 hover:bg-slate-700 text-xs text-indigo-300"
                >
                  <Plus className="w-3.5 h-3.5" />
                  Add Item
                </button>
              </div>
              <div className="space-y-2 max-h-56 overflow-y-auto">
                {form.line_items.map((item, idx) => (
                  <div
                    key={idx}
                    className="grid grid-cols-2 sm:grid-cols-8 gap-2 items-center bg-surface-800/50 p-2.5 rounded-xl border border-slate-800 text-xs"
                  >
                    <input
                      placeholder="Description *"
                      value={item.description}
                      onChange={(e) => {
                        const next = [...form.line_items]
                        next[idx] = { ...next[idx], description: e.target.value }
                        setForm({ ...form, line_items: next })
                      }}
                      className="col-span-2 px-2.5 py-1.5 rounded-lg bg-surface-900 border border-slate-700 text-white"
                    />
                    <input
                      placeholder="HSN/SAC"
                      value={item.hsn_sac}
                      onChange={(e) => {
                        const next = [...form.line_items]
                        next[idx] = { ...next[idx], hsn_sac: e.target.value }
                        setForm({ ...form, line_items: next })
                      }}
                      className="px-2.5 py-1.5 rounded-lg bg-surface-900 border border-slate-700 text-white"
                    />
                    <input
                      type="number"
                      min="0.01"
                      step="0.01"
                      placeholder="Qty"
                      value={item.quantity}
                      onChange={(e) => {
                        const next = [...form.line_items]
                        next[idx] = { ...next[idx], quantity: e.target.value }
                        setForm({ ...form, line_items: next })
                      }}
                      className="px-2.5 py-1.5 rounded-lg bg-surface-900 border border-slate-700 text-white"
                    />
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      placeholder="Price"
                      value={item.unit_price}
                      onChange={(e) => {
                        const next = [...form.line_items]
                        next[idx] = { ...next[idx], unit_price: e.target.value }
                        setForm({ ...form, line_items: next })
                      }}
                      className="px-2.5 py-1.5 rounded-lg bg-surface-900 border border-slate-700 text-white"
                    />
                    <input
                      type="number"
                      min="0"
                      step="0.01"
                      placeholder="Disc"
                      value={item.discount}
                      onChange={(e) => {
                        const next = [...form.line_items]
                        next[idx] = { ...next[idx], discount: e.target.value }
                        setForm({ ...form, line_items: next })
                      }}
                      className="px-2.5 py-1.5 rounded-lg bg-surface-900 border border-slate-700 text-white"
                    />
                    <input
                      type="number"
                      min="0"
                      max="28"
                      placeholder="GST %"
                      value={item.gst_rate}
                      onChange={(e) => {
                        const next = [...form.line_items]
                        next[idx] = { ...next[idx], gst_rate: e.target.value }
                        setForm({ ...form, line_items: next })
                      }}
                      className="px-2.5 py-1.5 rounded-lg bg-surface-900 border border-slate-700 text-white"
                    />
                    <div className="flex items-center justify-between gap-1">
                      <span className="text-slate-300 font-medium truncate">
                        {formatInr(
                          Math.max(
                            0,
                            Number(item.quantity) * Number(item.unit_price) - Number(item.discount || 0)
                          ) *
                            (1 + Number(item.gst_rate || 0) / 100)
                        )}
                      </span>
                      {form.line_items.length > 1 && (
                        <button
                          type="button"
                          onClick={() =>
                            setForm({
                              ...form,
                              line_items: form.line_items.filter((_, i) => i !== idx),
                            })
                          }
                          className="p-1 text-rose-400 hover:text-rose-300"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      )}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            {/* Live Tax Summary & Actions */}
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-t border-slate-800 pt-4">
              <div className="text-xs text-slate-300 space-y-0.5">
                <div>
                  Taxable: <strong>{formatInr(liveTotals.taxable)}</strong> · CGST:{' '}
                  <strong>{formatInr(liveTotals.cgst)}</strong> · SGST:{' '}
                  <strong>{formatInr(liveTotals.sgst)}</strong> · IGST:{' '}
                  <strong>{formatInr(liveTotals.igst)}</strong>
                </div>
                <div className="text-sm text-white">
                  Grand Total: <strong>{formatInr(liveTotals.grandTotal)}</strong>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => handleSavePO(false)}
                  className="px-4 py-2 rounded-xl text-xs font-medium bg-slate-800 hover:bg-slate-700 text-white"
                >
                  Save Draft
                </button>
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => handleSavePO(true)}
                  className="px-4 py-2 rounded-xl text-xs font-medium bg-indigo-600 hover:bg-indigo-500 text-white"
                >
                  Submit for Approval
                </button>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
