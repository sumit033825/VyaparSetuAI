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
import { useAuth } from '../../context/AuthContext'
import { useWorkspace } from '../../context/WorkspaceContext'
import { Modal, StatusBadge, useToast } from '../ui'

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
  const { user } = useAuth()
  const { activeWorkspaceId } = useWorkspace()
  const { toast } = useToast()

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
    if (!activeWorkspaceId) {
      setUnreadCount(0)
      return
    }
    try {
      const res = await fetchUnreadNotificationsCount()
      setUnreadCount(res.unread_count || 0)
    } catch {
      // ignore background count errors
    }
  }

  async function loadNotifications() {
    if (!activeWorkspaceId) {
      setItems([])
      setUnreadCount(0)
      return
    }
    setLoading(true)
    try {
      const res = await fetchNotifications({ include_dismissed: includeHistory, limit: 30 })
      setItems(res.items || [])
      setUnreadCount(res.unread_count || 0)
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to load notifications.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setItems([])
    setUnreadCount(0)
    refreshCount()
    if (open && activeWorkspaceId) {
      loadNotifications()
    }
  }, [activeWorkspaceId])

  useEffect(() => {
    if (open && activeWorkspaceId) {
      loadNotifications()
    }
  }, [open, includeHistory])

  async function handleSync() {
    if (!activeWorkspaceId) return
    setSyncing(true)
    try {
      await syncNotifications()
      await loadNotifications()
      toast.success('Alerts synchronized for active workspace.')
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to sync notifications.')
    } finally {
      setSyncing(false)
    }
  }

  async function handleToggleRead(n) {
    try {
      await markNotificationRead(n.notification_id, !n.is_read)
      await loadNotifications()
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to update notification.')
    }
  }

  async function handleDismiss(n) {
    try {
      await dismissNotification(n.notification_id, 'Dismissed from header notification bell')
      await loadNotifications()
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to dismiss notification.')
    }
  }

  async function handleMarkAllRead() {
    if (!activeWorkspaceId) return
    try {
      await markAllNotificationsRead()
      await loadNotifications()
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to mark all notifications read.')
    }
  }

  async function openPreferences() {
    if (!activeWorkspaceId) return
    setPrefMsg('')
    try {
      const p = await fetchNotificationPreferences()
      setDueSoonDays(p.due_soon_days)
      setHighValueThreshold(p.high_value_threshold_inr)
      setConcentrationPct(p.vendor_concentration_pct)
      setEnabledCategories(p.enabled_categories || ALL_CATEGORIES.map((c) => c.id))
      setPrefsOpen(true)
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to load notification preferences.')
    }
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
        updated_by: user?.email || 'workspace_user',
      })
      setPrefMsg('Preferences saved.')
      toast.success('Notification preferences updated.')
      setTimeout(() => setPrefsOpen(false), 500)
    } catch (err) {
      setPrefMsg(err?.response?.data?.detail || 'Failed to save preferences.')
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
        disabled={!activeWorkspaceId}
        onClick={() => setOpen((o) => !o)}
        className="relative inline-flex items-center justify-center rounded-xl border border-slate-700/80 bg-slate-900/80 p-2 text-slate-200 hover:bg-slate-800 hover:border-slate-600 disabled:opacity-40 transition"
      >
        <Bell className="h-4 w-4" />
        {unreadCount > 0 && (
          <span className="absolute -top-1.5 -right-1.5 min-w-[18px] h-[18px] px-1 rounded-full bg-rose-600 text-[10px] font-bold text-white flex items-center justify-center shadow">
            {unreadCount}
          </span>
        )}
      </button>

      {open && (
        <div className="absolute right-0 mt-2 w-96 max-w-[92vw] rounded-2xl border border-slate-800 bg-[#0d1424] text-slate-100 shadow-2xl shadow-black/60 z-50 overflow-hidden">
          <div className="flex items-center justify-between px-4 py-3 border-b border-slate-800 bg-slate-900/80">
            <div>
              <h3 className="text-sm font-semibold text-white">Notifications ({unreadCount} unread)</h3>
              <p className="text-[11px] text-slate-400">In-app only — no external emails sent</p>
            </div>
            <div className="flex items-center gap-1">
              <button
                type="button"
                title="Sync Alerts"
                onClick={handleSync}
                className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 transition"
              >
                <RefreshCw className={`h-4 w-4 ${syncing ? 'animate-spin' : ''}`} />
              </button>
              <button
                type="button"
                title="Mark All Read"
                onClick={handleMarkAllRead}
                className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 transition"
              >
                <CheckCheck className="h-4 w-4" />
              </button>
              <button
                type="button"
                title="Notification Preferences"
                onClick={openPreferences}
                className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-300 transition"
              >
                <Settings className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => setOpen(false)}
                className="p-1.5 rounded-lg hover:bg-slate-800 text-slate-400 hover:text-white transition"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          <div className="px-4 py-2 border-b border-slate-800/80 flex items-center justify-between text-xs text-slate-400 bg-slate-900/40">
            <label className="inline-flex items-center gap-2 cursor-pointer">
              <input
                type="checkbox"
                checked={includeHistory}
                onChange={(e) => setIncludeHistory(e.target.checked)}
                className="rounded border-slate-700 bg-slate-950 text-indigo-500"
              />
              Show dismissed / resolved history
            </label>
          </div>

          <div className="max-h-96 overflow-y-auto divide-y divide-slate-800/70">
            {!activeWorkspaceId ? (
              <p className="p-4 text-xs text-slate-400">
                Select or create a workspace to view notifications.
              </p>
            ) : loading ? (
              <p className="p-4 text-xs text-slate-400">Loading notifications...</p>
            ) : items.length === 0 ? (
              <p className="p-4 text-xs text-slate-400">
                No active notifications. Click refresh to evaluate alerts.
              </p>
            ) : (
              items.map((n) => (
                <div
                  key={n.notification_id}
                  className={`p-3.5 text-xs space-y-1.5 transition ${
                    n.is_read ? 'bg-transparent' : 'bg-indigo-500/10'
                  }`}
                >
                  <div className="flex items-center justify-between gap-2">
                    <StatusBadge status={n.severity} />
                    <span className="text-[11px] text-slate-400 font-mono">
                      {n.lifecycle_state !== 'active' ? n.lifecycle_state : n.category}
                    </span>
                  </div>
                  <p className="font-semibold text-white">{n.title}</p>
                  <p className="text-slate-300 leading-relaxed">{n.message}</p>
                  <div className="flex items-center justify-between pt-1">
                    <Link
                      to={sourceRoute(n.related_record_type)}
                      onClick={() => setOpen(false)}
                      className="text-indigo-400 font-medium hover:text-indigo-300 hover:underline"
                    >
                      View Source ({n.related_record_id})
                    </Link>
                    {!n.is_dismissed && (
                      <div className="flex items-center gap-2.5">
                        <button
                          type="button"
                          onClick={() => handleToggleRead(n)}
                          className="text-slate-400 hover:text-white inline-flex items-center gap-1 transition"
                        >
                          <Check className="h-3 w-3" />
                          {n.is_read ? 'Unread' : 'Read'}
                        </button>
                        <button
                          type="button"
                          onClick={() => handleDismiss(n)}
                          className="text-rose-400 hover:text-rose-300 transition"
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

      <Modal
        open={prefsOpen}
        onClose={() => setPrefsOpen(false)}
        title="Notification Preferences"
        description="Configure in-app alert thresholds for the active workspace."
      >
        <form onSubmit={savePreferences} className="space-y-4">
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">Due Soon (d)</label>
              <input
                type="number"
                min={1}
                max={365}
                value={dueSoonDays}
                onChange={(e) => setDueSoonDays(e.target.value)}
                className="vs-input w-full"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">High-Value (₹)</label>
              <input
                type="text"
                value={highValueThreshold}
                onChange={(e) => setHighValueThreshold(e.target.value)}
                className="vs-input w-full"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-300 mb-1.5">Conc. (%)</label>
              <input
                type="text"
                value={concentrationPct}
                onChange={(e) => setConcentrationPct(e.target.value)}
                className="vs-input w-full"
              />
            </div>
          </div>

          <div>
            <label className="block text-xs font-medium text-slate-300 mb-2">
              Enabled Categories
            </label>
            <div className="space-y-2 max-h-44 overflow-y-auto text-xs text-slate-300 rounded-xl border border-slate-800 bg-slate-950/60 p-3">
              {ALL_CATEGORIES.map((c) => (
                <label key={c.id} className="flex items-center gap-2.5 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={enabledCategories.includes(c.id)}
                    onChange={() => toggleCategory(c.id)}
                    className="rounded border-slate-700 bg-slate-900 text-indigo-500"
                  />
                  <span>{c.label}</span>
                </label>
              ))}
            </div>
          </div>

          {prefMsg && <p className="text-xs text-emerald-400 font-medium">{prefMsg}</p>}

          <div className="flex justify-end gap-2 pt-2">
            <button
              type="button"
              onClick={() => setPrefsOpen(false)}
              className="vs-btn-secondary"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={prefSaving}
              className="vs-btn-primary"
            >
              {prefSaving ? 'Saving...' : 'Save Preferences'}
            </button>
          </div>
        </form>
      </Modal>
    </div>
  )
}
