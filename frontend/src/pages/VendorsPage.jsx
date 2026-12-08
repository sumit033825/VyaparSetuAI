import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  Building2,
  CheckCircle2,
  Loader2,
  Pencil,
  Plus,
  Power,
  Search,
  X,
} from 'lucide-react'
import {
  createVendor,
  fetchVendorDetail,
  fetchVendorInvoices,
  fetchVendorPurchaseOrders,
  fetchVendors,
  toggleVendorActive,
  updateVendor,
} from '../api/client'

const GSTIN_REGEX = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z]{1}[1-9A-Z]{1}Z[0-9A-Z]{1}$/

function formatInr(value) {
  if (value === null || value === undefined) return '₹0.00'
  return `₹${Number(value).toLocaleString('en-IN', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })}`
}

function ActiveBadge({ isActive }) {
  return isActive ? (
    <span className="px-2.5 py-0.5 rounded-full text-xs font-medium bg-emerald-500/15 text-emerald-300 border border-emerald-500/30">
      Active
    </span>
  ) : (
    <span className="px-2.5 py-0.5 rounded-full text-xs font-medium bg-slate-600/20 text-slate-400 border border-slate-600">
      Inactive
    </span>
  )
}

export default function VendorsPage() {
  const [vendors, setVendors] = useState([])
  const [summary, setSummary] = useState({ total_vendors: 0, active_vendors: 0, inactive_vendors: 0 })
  const [searchQuery, setSearchQuery] = useState('')
  const [activeFilter, setActiveFilter] = useState('')
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState(null)
  const [notice, setNotice] = useState(null)

  const [selectedVendor, setSelectedVendor] = useState(null)
  const [poHistory, setPoHistory] = useState([])
  const [invoiceHistory, setInvoiceHistory] = useState([])
  const [detailLoading, setDetailLoading] = useState(false)

  const [modalOpen, setModalOpen] = useState(false)
  const [editingVendorId, setEditingVendorId] = useState(null)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState(null)
  const [form, setForm] = useState({
    name: '',
    gstin: '',
    pan: '',
    email: '',
    phone: '',
    address: '',
    category: 'General',
    payment_terms_days: 30,
  })

  const loadVendors = async () => {
    setLoading(true)
    setError(null)
    try {
      const res = await fetchVendors({ search: searchQuery, isActive: activeFilter })
      setVendors(res.items || [])
      if (res.summary) setSummary(res.summary)
    } catch (err) {
      const detail = err?.response?.data?.detail
      setError(typeof detail === 'string' ? detail : detail?.message || 'Failed to load vendors.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadVendors()
  }, [activeFilter])

  const openVendorDetail = async (vendorId) => {
    setDetailLoading(true)
    try {
      const [detail, poRes, invRes] = await Promise.all([
        fetchVendorDetail(vendorId),
        fetchVendorPurchaseOrders(vendorId),
        fetchVendorInvoices(vendorId),
      ])
      setSelectedVendor(detail)
      setPoHistory(poRes.items || [])
      setInvoiceHistory(invRes.items || [])
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to load vendor details.')
    } finally {
      setDetailLoading(false)
    }
  }

  const openCreateModal = () => {
    setEditingVendorId(null)
    setFormError(null)
    setForm({
      name: '',
      gstin: '',
      pan: '',
      email: '',
      phone: '',
      address: '',
      category: 'General',
      payment_terms_days: 30,
    })
    setModalOpen(true)
  }

  const openEditModal = (v) => {
    setEditingVendorId(v.vendor_id)
    setFormError(null)
    setForm({
      name: v.name || '',
      gstin: v.gstin || '',
      pan: v.pan || '',
      email: v.email || '',
      phone: v.phone || '',
      address: v.address || '',
      category: v.category || 'General',
      payment_terms_days: v.payment_terms_days ?? 30,
    })
    setModalOpen(true)
  }

  const handleSaveVendor = async (e) => {
    e.preventDefault()
    setFormError(null)
    const gstinUpper = form.gstin.trim().toUpperCase()
    if (!GSTIN_REGEX.test(gstinUpper)) {
      setFormError('Invalid GSTIN format. Expected 15-character Indian GSTIN (e.g. 27AABCU9603R1ZN).')
      return
    }

    setSaving(true)
    try {
      const payload = {
        name: form.name.trim(),
        gstin: gstinUpper,
        pan: form.pan.trim() ? form.pan.trim().toUpperCase() : null,
        email: form.email.trim() || null,
        phone: form.phone.trim() || null,
        address: form.address.trim() || null,
        category: form.category.trim() || 'General',
        payment_terms_days: Number(form.payment_terms_days) || 30,
      }

      let saved
      if (editingVendorId) {
        saved = await updateVendor(editingVendorId, payload)
        setNotice(`Updated vendor '${saved.name}'.`)
      } else {
        saved = await createVendor(payload)
        setNotice(`Created vendor '${saved.name}' (${saved.vendor_id}).`)
      }
      setModalOpen(false)
      await loadVendors()
      await openVendorDetail(saved.vendor_id)
    } catch (err) {
      const detail = err?.response?.data?.detail
      if (Array.isArray(detail)) {
        setFormError(detail.map((d) => d.msg).join('; '))
      } else {
        setFormError(typeof detail === 'string' ? detail : detail?.message || 'Failed to save vendor.')
      }
    } finally {
      setSaving(false)
    }
  }

  const handleToggleActive = async (v) => {
    setError(null)
    setNotice(null)
    try {
      const updated = await toggleVendorActive(v.vendor_id)
      setNotice(
        `Vendor '${updated.name}' is now ${updated.is_active ? 'Active' : 'Inactive'}.`
      )
      await loadVendors()
      if (selectedVendor?.vendor_id === updated.vendor_id) {
        await openVendorDetail(updated.vendor_id)
      }
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to update vendor status.')
    }
  }

  const gstinFormatOk = GSTIN_REGEX.test(form.gstin.trim().toUpperCase())

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4">
        <div>
          <h2 className="text-2xl font-semibold text-white">Vendor Management</h2>
          <p className="text-sm text-slate-400">
            Manage verified SME suppliers, GSTIN checksums, PO history, and invoice performance
          </p>
        </div>
        <button
          onClick={openCreateModal}
          className="inline-flex items-center gap-2 px-4 py-2.5 rounded-xl text-xs font-medium bg-indigo-600 hover:bg-indigo-500 text-white transition"
        >
          <Plus className="w-4 h-4" />
          Add Vendor
        </button>
      </div>

      {/* Vendor KPIs */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5">
          <div className="text-xs uppercase text-slate-400">Total Vendors</div>
          <div className="text-2xl font-semibold text-white mt-2">{summary.total_vendors}</div>
        </div>
        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5">
          <div className="text-xs uppercase text-slate-400">Active Vendors</div>
          <div className="text-2xl font-semibold text-emerald-400 mt-2">
            {summary.active_vendors}
          </div>
        </div>
        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5">
          <div className="text-xs uppercase text-slate-400">Inactive Vendors</div>
          <div className="text-2xl font-semibold text-slate-400 mt-2">
            {summary.inactive_vendors}
          </div>
        </div>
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
            placeholder="Search by vendor name, GSTIN, or category..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            onKeyDown={(e) => e.key === 'Enter' && loadVendors()}
            className="w-full pl-10 pr-4 py-2 rounded-xl bg-surface-900 border border-slate-700 text-sm text-slate-200"
          />
        </div>
        <select
          value={activeFilter}
          onChange={(e) => setActiveFilter(e.target.value)}
          className="px-3.5 py-2 rounded-xl bg-surface-900 border border-slate-700 text-sm text-slate-200"
        >
          <option value="">All Vendors</option>
          <option value="true">Active Only</option>
          <option value="false">Inactive Only</option>
        </select>
        <button
          onClick={loadVendors}
          className="px-4 py-2 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-medium text-slate-200"
        >
          Search
        </button>
      </div>

      {/* Table + Detail Drawer */}
      <div className="grid grid-cols-1 xl:grid-cols-3 gap-6">
        <div
          className={`${
            selectedVendor ? 'xl:col-span-2' : 'xl:col-span-3'
          } rounded-2xl bg-surface-900/80 border border-slate-800/90 overflow-hidden`}
        >
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="bg-surface-800/70 text-xs uppercase text-slate-400">
                <tr>
                  <th className="px-4 py-3">Vendor</th>
                  <th className="px-4 py-3">GSTIN</th>
                  <th className="px-4 py-3">Category</th>
                  <th className="px-4 py-3">Terms</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-800/70">
                {loading ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-10 text-center text-slate-400">
                      <Loader2 className="w-5 h-5 animate-spin inline mr-2" />
                      Loading vendors...
                    </td>
                  </tr>
                ) : vendors.length === 0 ? (
                  <tr>
                    <td colSpan={6} className="px-4 py-10 text-center text-slate-500">
                      No vendors match your filter.
                    </td>
                  </tr>
                ) : (
                  vendors.map((v) => (
                    <tr
                      key={v.vendor_id}
                      onClick={() => openVendorDetail(v.vendor_id)}
                      className={`cursor-pointer hover:bg-slate-800/40 transition ${
                        selectedVendor?.vendor_id === v.vendor_id ? 'bg-indigo-500/10' : ''
                      }`}
                    >
                      <td className="px-4 py-3">
                        <div className="font-medium text-white flex items-center gap-2">
                          <Building2 className="w-4 h-4 text-indigo-400 shrink-0" />
                          <span>{v.name}</span>
                          {v.is_demo_data && (
                            <span className="px-1.5 py-0.5 rounded bg-indigo-500/15 text-indigo-300 text-[10px]">
                              Demo
                            </span>
                          )}
                        </div>
                        <div className="text-xs text-slate-500 mt-0.5">{v.email || v.vendor_id}</div>
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-slate-200">{v.gstin}</td>
                      <td className="px-4 py-3 text-xs text-slate-300">{v.category}</td>
                      <td className="px-4 py-3 text-xs text-slate-300">
                        {v.payment_terms_days ?? 30}d
                      </td>
                      <td className="px-4 py-3">
                        <ActiveBadge isActive={v.is_active !== false} />
                      </td>
                      <td className="px-4 py-3 text-xs" onClick={(e) => e.stopPropagation()}>
                        <div className="flex items-center gap-1.5">
                          <button
                            onClick={() => openEditModal(v)}
                            title="Edit Vendor"
                            className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200"
                          >
                            <Pencil className="w-3.5 h-3.5" />
                          </button>
                          <button
                            onClick={() => handleToggleActive(v)}
                            title={v.is_active !== false ? 'Deactivate' : 'Activate'}
                            className={`p-1.5 rounded-lg ${
                              v.is_active !== false
                                ? 'bg-amber-500/15 hover:bg-amber-500/25 text-amber-300'
                                : 'bg-emerald-500/15 hover:bg-emerald-500/25 text-emerald-300'
                            }`}
                          >
                            <Power className="w-3.5 h-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>

        {/* Vendor Detail Drawer */}
        {selectedVendor && (
          <div className="rounded-2xl bg-surface-900/90 border border-slate-800 p-5 space-y-4">
            <div className="flex items-start justify-between gap-2">
              <div>
                <h3 className="text-base font-semibold text-white">{selectedVendor.name}</h3>
                <p className="text-xs text-slate-400 font-mono">{selectedVendor.gstin}</p>
              </div>
              <button
                onClick={() => setSelectedVendor(null)}
                className="p-1.5 rounded-lg text-slate-400 hover:text-white hover:bg-slate-800"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            {detailLoading ? (
              <div className="py-8 text-center text-xs text-slate-400">
                <Loader2 className="w-4 h-4 animate-spin inline mr-2" />
                Loading vendor intelligence...
              </div>
            ) : (
              <>
                <div className="flex items-center gap-2">
                  <ActiveBadge isActive={selectedVendor.is_active !== false} />
                  <span className="px-2 py-0.5 rounded-full text-[11px] bg-slate-800 text-slate-400">
                    GSTN Live: {selectedVendor.gst_live_verification_status}
                  </span>
                </div>

                {/* Performance Stats */}
                <div className="grid grid-cols-2 gap-2.5 pt-2 border-t border-slate-800 text-xs">
                  <div className="rounded-xl bg-surface-800/60 p-3">
                    <div className="text-slate-400">Purchase Orders</div>
                    <div className="text-base font-semibold text-white mt-0.5">
                      {selectedVendor.stats?.total_purchase_orders ?? 0}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {formatInr(selectedVendor.stats?.total_po_value_inr)}
                    </div>
                  </div>
                  <div className="rounded-xl bg-surface-800/60 p-3">
                    <div className="text-slate-400">Invoices</div>
                    <div className="text-base font-semibold text-white mt-0.5">
                      {selectedVendor.stats?.total_invoices ?? 0}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {formatInr(selectedVendor.stats?.total_invoiced_value_inr)}
                    </div>
                  </div>
                  <div className="rounded-xl bg-surface-800/60 p-3">
                    <div className="text-slate-400">Validated Invoices</div>
                    <div className="text-sm font-semibold text-emerald-300 mt-0.5">
                      {selectedVendor.stats?.validated_invoices ?? 0}
                    </div>
                  </div>
                  <div className="rounded-xl bg-surface-800/60 p-3">
                    <div className="text-slate-400">Flagged / Review</div>
                    <div className="text-sm font-semibold text-amber-300 mt-0.5">
                      {selectedVendor.stats?.flagged_or_review_invoices ?? 0}
                    </div>
                  </div>
                </div>

                {/* Metadata */}
                <dl className="grid grid-cols-2 gap-2 text-xs border-t border-slate-800 pt-3">
                  <div>
                    <dt className="text-slate-500">PAN</dt>
                    <dd className="text-slate-200 font-mono">{selectedVendor.pan || '—'}</dd>
                  </div>
                  <div>
                    <dt className="text-slate-500">Phone</dt>
                    <dd className="text-slate-200">{selectedVendor.phone || '—'}</dd>
                  </div>
                  <div className="col-span-2">
                    <dt className="text-slate-500">Email</dt>
                    <dd className="text-slate-200">{selectedVendor.email || '—'}</dd>
                  </div>
                  <div className="col-span-2">
                    <dt className="text-slate-500">Address</dt>
                    <dd className="text-slate-200">{selectedVendor.address || '—'}</dd>
                  </div>
                </dl>

                {/* PO History */}
                <div className="border-t border-slate-800 pt-3 space-y-1.5">
                  <div className="text-xs font-medium text-slate-300">
                    PO History ({poHistory.length})
                  </div>
                  {poHistory.length === 0 ? (
                    <p className="text-xs text-slate-500">No purchase orders yet.</p>
                  ) : (
                    poHistory.slice(0, 5).map((po) => (
                      <div
                        key={po.po_number}
                        className="flex justify-between text-xs text-slate-300 bg-surface-800/40 px-2.5 py-1.5 rounded-lg"
                      >
                        <span>{po.po_number}</span>
                        <span>
                          {formatInr(po.total_amount)} · {po.status}
                        </span>
                      </div>
                    ))
                  )}
                </div>

                {/* Invoice History */}
                <div className="border-t border-slate-800 pt-3 space-y-1.5">
                  <div className="text-xs font-medium text-slate-300">
                    Invoice History ({invoiceHistory.length})
                  </div>
                  {invoiceHistory.length === 0 ? (
                    <p className="text-xs text-slate-500">No invoices yet.</p>
                  ) : (
                    invoiceHistory.slice(0, 5).map((inv) => (
                      <div
                        key={inv.invoice_id}
                        className="flex justify-between text-xs text-slate-300 bg-surface-800/40 px-2.5 py-1.5 rounded-lg"
                      >
                        <span>{inv.invoice_number || inv.invoice_id}</span>
                        <span>
                          {formatInr(inv.total_amount)} · {inv.status}
                        </span>
                      </div>
                    ))
                  )}
                </div>
              </>
            )}
          </div>
        )}
      </div>

      {/* Create / Edit Vendor Modal */}
      {modalOpen && (
        <div className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm flex items-center justify-center p-4">
          <form
            onSubmit={handleSaveVendor}
            className="w-full max-w-xl rounded-2xl bg-surface-900 border border-slate-700 p-6 space-y-4"
          >
            <div className="flex items-center justify-between">
              <h3 className="text-lg font-semibold text-white">
                {editingVendorId ? 'Edit Vendor' : 'Add New Vendor'}
              </h3>
              <button
                type="button"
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

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
              <div className="sm:col-span-2">
                <label className="block text-slate-400 mb-1">Vendor Name *</label>
                <input
                  required
                  value={form.name}
                  onChange={(e) => setForm({ ...form, name: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">GSTIN (15 chars) *</label>
                <input
                  required
                  maxLength={15}
                  value={form.gstin}
                  onChange={(e) => setForm({ ...form, gstin: e.target.value.toUpperCase() })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white font-mono"
                />
                {form.gstin && (
                  <p
                    className={`text-[11px] mt-1 ${
                      gstinFormatOk ? 'text-emerald-400' : 'text-amber-400'
                    }`}
                  >
                    {gstinFormatOk
                      ? 'Format valid (checksum verified on save)'
                      : 'Expected 15-char GSTIN (e.g. 27AABCU9603R1ZN)'}
                  </p>
                )}
              </div>
              <div>
                <label className="block text-slate-400 mb-1">PAN</label>
                <input
                  maxLength={10}
                  value={form.pan}
                  onChange={(e) => setForm({ ...form, pan: e.target.value.toUpperCase() })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white font-mono"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">Email</label>
                <input
                  type="email"
                  value={form.email}
                  onChange={(e) => setForm({ ...form, email: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">Phone</label>
                <input
                  value={form.phone}
                  onChange={(e) => setForm({ ...form, phone: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">Category</label>
                <input
                  value={form.category}
                  onChange={(e) => setForm({ ...form, category: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
              <div>
                <label className="block text-slate-400 mb-1">Payment Terms (Days)</label>
                <input
                  type="number"
                  min={0}
                  max={365}
                  value={form.payment_terms_days}
                  onChange={(e) => setForm({ ...form, payment_terms_days: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
              <div className="sm:col-span-2">
                <label className="block text-slate-400 mb-1">Address</label>
                <input
                  value={form.address}
                  onChange={(e) => setForm({ ...form, address: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl bg-surface-800 border border-slate-700 text-white"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-2 border-t border-slate-800">
              <button
                type="button"
                onClick={() => setModalOpen(false)}
                className="px-4 py-2 rounded-xl text-xs bg-slate-800 hover:bg-slate-700 text-slate-200"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={saving}
                className="px-4 py-2 rounded-xl text-xs font-medium bg-indigo-600 hover:bg-indigo-500 text-white"
              >
                {saving ? 'Saving...' : editingVendorId ? 'Update Vendor' : 'Create Vendor'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
