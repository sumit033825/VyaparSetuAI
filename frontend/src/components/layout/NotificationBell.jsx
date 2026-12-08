import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  Bell,
  Check,
  CheckCheck,
  RefreshCw,
  Settings,
  X,
} from 'lucide-react'
import {
  dismissNotification,
  fetchNotificationPreferences,
  fetchNotifications,
  fetchUnreadNotificationsCount,
  markAllNotificationsRead,
  markNotificationRead,
  syncNotifications,
  updateNotificationPreferences,
} from '../../api/client'

const ALL_CATEGORIES = [
  { id: 'upcoming_due_date', label: 'Upcoming Due Dates' },
  { id: 'overdue_invoice', label: 'Overdue Invoices' },
  { id: 'reconciliation_mismatch', label: 'Reconciliation Mismatches' },
  { id: 'pending_approval', label: 'Pending Human Approvals' },
  { id: 'duplicate_invoice', label: 'Duplicate Invoices' },
  { id: 'vendor_risk_change', label: 'Vendor Risk Changes' },
  { id: 'high_value_payment', label: 'High-Value Payments' },
]

function sourceRoute(relType) {
  if (relType === 'invoice') return '/invoices'
  if (relType === 'reconciliation') return '/reconciliation'
  if (relType === 'approval_request') return '/approvals'
  if (relType === 'vendor') return '/financial-intelligence'
  return '/action-center'
}

export default function NotificationBell() {
  const [open, setOpen] = useState(false)
  const [prefsOpen, setPrefsOpen] = useState(false)
  const [unreadCount, setUnreadCount] = useState(0)
  const [items, setItems] = useState([])
  const [includeHistory, setIncludeHistory] = useState(false)
  const [loading, setLoading] = useState(false)
  const [syncing, setSyncing] = useState(false)

  const [dueSoonDays, setDueSoonDays] = useState(7)
  const [highValueThreshold, setHighValueThreshold] = useState('100000.00')
  const [concentrationPct, setConcentrationPct] = useState('40.00')
  const [enabledCategories, setEnabledCategories] = useState(ALL_CATEGORIES.map((c) => c.id))
  const [prefSaving, setPrefSaving] = useState(false)
  const [prefMsg, setPrefMsg] = useState('')

  async function refreshCount() {
    try {
      const res = await fetchUnreadNotificationsCount()
      setUnreadCount(res.unread_count || 0)
    } catch {
      // ignore background count errors
    }
  }

  async function loadNotifications() {
    setLoading(true)
    try {
      const res = await fetchNotifications({ include_dismissed: includeHistory, limit: 30 })
      setItems(res.items || [])
      setUnreadCount(res.unread_count || 0)
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    refreshCount()
  }, [])

  useEffect(() => {
    if (open) {
      loadNotifications()
    }
  }, [open, includeHistory])

  async function handleSync() {
    setSyncing(true)
    try {
      await syncNotifications()
      await loadNotifications()
    } finally {
      setSyncing(false)
    }
  }

  async function handleToggleRead(n) {
    await markNotificationRead(n.notification_id, !n.is_read)
    await loadNotifications()
  }

  async function handleDismiss(n) {
    await dismissNotification(n.notification_id, 'Dismissed from header notification bell')
    await loadNotifications()
  }

  async function handleMarkAllRead() {
    await markAllNotificationsRead()
    await loadNotifications()
  }

  async function openPreferences() {
    setPrefMsg('')
    const p = await fetchNotificationPreferences()
    setDueSoonDays(p.due_soon_days)
    setHighValueThreshold(p.high_value_threshold_inr)
    setConcentrationPct(p.vendor_concentration_pct)
    setEnabledCategories(p.enabled_categories || ALL_CATEGORIES.map((c) => c.id))
    setPrefsOpen(true)
  }

  async function savePreferences(e) {
    e.preventDefault()
    setPrefSaving(true)
    setPrefMsg('')
    try {
      await updateNotificationPreferences({
        due_soon_days: Number(dueSoonDays),
        high_value_threshold_inr: highValueThreshold,
        vendor_concentration_pct: concentrationPct,
        enabled_categories: enabledCategories,
        updated_by: 'demo_user',
      })
      setPrefMsg('Preferences saved.')
      setTimeout(() => setPrefsOpen(false), 600)
    } finally {
      setPrefSaving(false)
    }
  }

  function toggleCategory(catId) {
    setEnabledCategories((prev) =>
      prev.includes(catId) ? prev.filter((c) => c !== catId) : [...prev, catId]
    )
  }

  return (
    <div className="relative">
      <button
        type="button"
        aria-label="Notifications"
        onClick={() => setOpen((o) => !o)}
        className="relative inline-flex items-center justify-center rounded-xl border border-slate-700 bg-slate-800/80 p-2 text-slate-200 hover:bg-slate-700"
      >
        <Bell className="h-5 w-5" />
        {unreadCount > 0 && (
          <span className="absolute -top-1.5 -right-1.5 min-w-[18px] h-[18px] px-1 rounded-full bg-rose-600 text-[10px] font-bold text-white flex items-center justify-center">
            {unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 mt-2 w-96 max-w-[92vw] rounded-xl border border-slate-200 bg-white text-slate-900 shadow-2xl z-50 overflow-hidden">
          <div className="flex items-center justify-between px-4 py-3 border-b border-slate-200 bg-slate-50">
            <div>
              <h3 className="text-sm font-bold text-slate-900">Notifications ({unreadCount} unread)</h3>
              <p className="text-[11px] text-slate-500">In-app only — no external emails sent</p>
            </div>
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                title="Sync Alerts"
                onClick={handleSync}
                className="p-1.5 rounded-lg hover:bg-slate-200 text-slate-700"
              >
                <RefreshCw className={`h-4 w-4 ${syncing ? 'animate-spin' : ''}`} />
              </button>
              <button
                type="button"
                title="Mark All Read"
                onClick={handleMarkAllRead}
                className="p-1.5 rounded-lg hover:bg-slate-200 text-slate-700"
              >
                <CheckCheck className="h-4 w-4" />
              </button>
              <button
                type="button"
                title="Notification Preferences"
                onClick={openPreferences}
                className="p-1.5 rounded-lg hover:bg-slate-200 text-slate-700"
              >
                <Settings className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="p-1.5 rounded-lg hover:bg-slate-200 text-slate-700"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="px-4 py-2 border-b border-slate-100 flex items-center justify-between text-xs text-slate-600">
            <label className="inline-flex items-center gap-1.5">
              <input
                type="checkbox"
                checked={includeHistory}
                onChange={(e) => setIncludeHistory(e.target.checked)}
              />
              Show dismissed / resolved history
            </label>
          </div>

          <div className="max-h-96 overflow-y-auto divide-y divide-slate-100">
            {loading ? (
              <p className="p-4 text-xs text-slate-500">Loading notifications...</p>
            ) : items.length === 0 ? (
              <p className="p-4 text-xs text-slate-500">
                No active notifications. Click refresh to evaluate alerts.
              </p>
            ) : (
              items.map((n) => (
                <div
                  key={n.notification_id}
                  className={`p-3.5 text-xs space-y-1.5 ${
                    n.is_read ? 'bg-white' : 'bg-indigo-50/50'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <span
                      className={`px-1.5 py-0.5 rounded text-[10px] font-bold uppercase ${
                        n.severity === 'critical'
                          ? 'bg-rose-100 text-rose-800'
                          : n.severity === 'warning'
                          ? 'bg-amber-100 text-amber-800'
                          : 'bg-sky-100 text-sky-800'
                      }`}
                    >
                      {n.severity}
                    </span>
                    <span className="text-[11px] text-slate-500">
                      {n.lifecycle_state !== 'active' ? n.lifecycle_state : n.category}
                    </span>
                  </div>
                  <p className="font-semibold text-slate-900">{n.title}</p>
                  <p className="text-slate-600">{n.message}</p>
                  <div className="flex items-center justify-between pt-1">
                    <Link
                      to={sourceRoute(n.related_record_type)}
                      onClick={() => setOpen(false)}
                      className="text-indigo-600 font-semibold hover:underline"
                    >
                      View Source ({n.related_record_id})
                    </Link>
                    {!n.is_dismissed && (
                      <div className="flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => handleToggleRead(n)}
                          className="text-slate-600 hover:text-slate-900 inline-flex items-center gap-0.5"
                        >
                          <Check className="h-3 w-3" />
                          {n.is_read ? 'Unread' : 'Read'}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDismiss(n)}
                          className="text-rose-600 hover:text-rose-800"
                        >
                          Dismiss
                        </button>
                      </div>
                    )}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      )}

      {prefsOpen && (
        <div className="fixed inset-0 z-50 bg-slate-900/50 flex items-center justify-center p-4">
          <form
            onSubmit={savePreferences}
            className="bg-white text-slate-900 rounded-xl max-w-md w-full p-6 space-y-4 shadow-xl"
          >
            <h3 className="text-base font-bold">Notification Preferences</h3>
            <div className="grid grid-cols-3 gap-3">
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Due Soon (d)</label>
                <input
                  type="number"
                  min={1}
                  max={365}
                  value={dueSoonDays}
                  onChange={(e) => setDueSoonDays(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-2.5 py-1.5 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">High-Value (₹)</label>
                <input
                  type="text"
                  value={highValueThreshold}
                  onChange={(e) => setHighValueThreshold(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-2.5 py-1.5 text-sm"
                />
              </div>
              <div>
                <label className="block text-xs font-medium text-slate-700 mb-1">Conc. (%)</label>
                <input
                  type="text"
                  value={concentrationPct}
                  onChange={(e) => setConcentrationPct(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-2.5 py-1.5 text-sm"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                Enabled Categories
              </label>
              <div className="space-y-1.5 max-h-40 overflow-y-auto text-xs">
                {ALL_CATEGORIES.map((c) => (
                  <label key={c.id} className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={enabledCategories.includes(c.id)}
                      onChange={() => toggleCategory(c.id)}
                    />
                    <span>{c.label}</span>
                  </label>
                ))}
              </div>
            </div>

            {prefMsg && <p className="text-xs text-emerald-700 font-semibold">{prefMsg}</p>}

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={() => setPrefsOpen(false)}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-sm text-slate-700"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={prefSaving}
                className="rounded-lg bg-indigo-600 px-4 py-1.5 text-sm font-semibold text-white hover:bg-indigo-700"
              >
                {prefSaving ? 'Saving...' : 'Save Preferences'}
              </button>
            </div>
          </form>
        </div>
      )}
    </div>
  )
}
