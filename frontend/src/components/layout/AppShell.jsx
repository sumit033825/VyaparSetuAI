import { useState } from 'react'
import { NavLink } from 'react-router-dom'
import {
  BarChart3,
  Building2,
  ClipboardCheck,
  Database,
  FileText,
  GitCompare,
  LayoutDashboard,
  ListChecks,
  LogOut,
  Menu,
  PlusCircle,
  Search,
  ShieldAlert,
  TrendingUp,
  UserCircle2,
  Users,
  X,
} from 'lucide-react'
import { useAuth } from '../../context/AuthContext'
import { useWorkspace } from '../../context/WorkspaceContext'
import { FormField, Modal, StatusBadge, useToast } from '../ui'
import NotificationBell from './NotificationBell'

const navItems = [
  { to: '/', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/financial-intelligence', label: 'Financial Intel', icon: TrendingUp },
  { to: '/action-center', label: 'Action Center', icon: ListChecks },
  { to: '/invoices', label: 'Invoices', icon: FileText },
  { to: '/purchase-orders', label: 'Purchase Orders', icon: ClipboardCheck },
  { to: '/reconciliation', label: 'Reconciliation', icon: GitCompare },
  { to: '/semantic-search', label: 'Semantic Search', icon: Search },
  { to: '/vendors', label: 'Vendors', icon: Building2 },
  { to: '/team', label: 'Team & Roles', icon: Users },
  { to: '/approvals', label: 'Approvals (HITL)', icon: ShieldAlert },
  { to: '/reports', label: 'Reports', icon: BarChart3 },
]

export default function AppShell({ children, health }) {
  const dbConnected = health?.database === 'connected'
  const { profile, user, signOut } = useAuth()
  const {
    workspaces,
    activeWorkspace,
    loading: wsLoading,
    error: wsLoadError,
    selectWorkspace,
    createWorkspace,
    refreshWorkspaces,
    createModalOpen,
    openCreateWorkspaceModal,
    closeCreateWorkspaceModal,
  } = useWorkspace()
  const toast = useToast()

  const [mobileNavOpen, setMobileNavOpen] = useState(false)
  const [newWsName, setNewWsName] = useState('')
  const [newWsDesc, setNewWsDesc] = useState('')
  const [newWsGstin, setNewWsGstin] = useState('')
  const [wsError, setWsError] = useState('')
  const [wsCreating, setWsCreating] = useState(false)

  async function handleCreateWs(e) {
    e.preventDefault()
    setWsError('')
    const trimmedName = newWsName.trim()
    const trimmedGstin = newWsGstin.trim().toUpperCase()
    if (trimmedName.length < 2) {
      setWsError('Workspace name must be at least 2 characters.')
      return
    }
    if (trimmedGstin && trimmedGstin.length !== 15) {
      setWsError('GSTIN must be exactly 15 characters when provided.')
      return
    }
    setWsCreating(true)
    try {
      const created = await createWorkspace(trimmedName, trimmedGstin || null, newWsDesc.trim() || null)
      setNewWsName('')
      setNewWsDesc('')
      setNewWsGstin('')
      closeCreateWorkspaceModal()
      toast.success(`Workspace "${created.name}" (${created.workspace_code}) is now active.`, 'Workspace Created')
    } catch (err) {
      const detail = err?.response?.data?.detail
      let msg = 'Failed to create workspace.'
      if (typeof detail === 'string' && detail.trim()) {
        msg = detail
      } else if (Array.isArray(detail) && detail.length > 0) {
        msg = detail.map((d) => d?.msg || JSON.stringify(d)).join('; ')
      } else if (detail && typeof detail === 'object' && detail.message) {
        msg = detail.message
      } else if (err?.response?.status) {
        msg = `Workspace creation failed (HTTP ${err.response.status}). Please try again.`
      } else if (err?.message) {
        msg = err.message
      }
      setWsError(msg)
      toast.error(msg, 'Workspace Creation Failed')
    } finally {
      setWsCreating(false)
    }
  }

  return (
    <div className="min-h-screen flex flex-col lg:flex-row text-slate-100">
      <aside className="w-full lg:w-64 shrink-0 bg-surface-900/95 border-b lg:border-b-0 lg:border-r border-slate-800/80 backdrop-blur-xl flex flex-col">
        <div className="px-5 py-4 border-b border-slate-800/80 flex items-center justify-between gap-3">
          <div className="flex items-center gap-3 min-w-0">
            <div className="h-9 w-9 shrink-0 rounded-xl bg-gradient-to-br from-indigo-500 to-blue-600 flex items-center justify-center font-bold text-white shadow-lg shadow-indigo-500/25">
              VS
            </div>
            <div className="min-w-0">
              <h1 className="text-base font-semibold tracking-tight text-white truncate">VyaparSetu AI</h1>
              <p className="text-xs text-slate-400 truncate">Invoice Intelligence</p>
            </div>
          </div>
          <button
            type="button"
            onClick={() => setMobileNavOpen((v) => !v)}
            className="lg:hidden rounded-lg border border-slate-700 p-2 text-slate-300 hover:bg-slate-800"
            aria-label="Toggle navigation"
          >
            {mobileNavOpen ? <X className="h-4 w-4" /> : <Menu className="h-4 w-4" />}
          </button>
        </div>

        <nav className={`${mobileNavOpen ? 'block' : 'hidden'} lg:block flex-1 px-3 py-4 space-y-1 overflow-y-auto`}>
          {navItems.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              onClick={() => setMobileNavOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm font-medium transition-all ${
                  isActive
                    ? 'bg-gradient-to-r from-indigo-500/20 to-blue-500/10 text-white border border-indigo-500/35 shadow-sm'
                    : 'text-slate-400 hover:text-slate-100 hover:bg-slate-800/60'
                }`
              }
            >
              <Icon className="w-4 h-4 shrink-0" />
              <span className="truncate">{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="hidden lg:block p-4 border-t border-slate-800/80">
          <div className="rounded-xl bg-surface-800/70 border border-slate-700/60 p-3 text-xs space-y-1.5">
            <div className="flex items-center justify-between gap-2">
              <span className="text-slate-400 flex items-center gap-1.5">
                <Database className="w-3.5 h-3.5 shrink-0" />
                PostgreSQL
              </span>
              <span
                className={`px-2 py-0.5 rounded-full text-[11px] font-medium ${
                  dbConnected
                    ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                    : 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
                }`}
              >
                {health ? (dbConnected ? 'Connected' : 'Disconnected') : 'Checking'}
              </span>
            </div>
            <p className="text-[11px] text-slate-500">Multi-Tenant RLS Governance</p>
          </div>
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="px-4 sm:px-6 lg:px-8 py-3 border-b border-slate-800/70 bg-surface-900/70 backdrop-blur-md flex flex-wrap items-center justify-between gap-3">
          <div className="flex flex-wrap items-center gap-2.5 min-w-0">
            <Building2 className="h-4 w-4 text-indigo-400 shrink-0 hidden sm:block" />
            <select
              aria-label="Active Workspace"
              value={activeWorkspace?.id || ''}
              disabled={wsLoading}
              onChange={(e) => selectWorkspace(e.target.value)}
              className="rounded-xl border border-slate-700/80 bg-slate-900 text-slate-100 px-3 py-1.5 text-xs font-medium focus:border-indigo-500 focus:outline-none max-w-[260px] disabled:opacity-60"
            >
              {workspaces.length === 0 ? (
                <option value="">
                  {wsLoading
                    ? 'Loading workspaces...'
                    : wsLoadError
                    ? 'Unable to load workspaces'
                    : 'No Workspace (Create One)'}
                </option>
              ) : (
                workspaces.map((w) => (
                  <option key={w.id} value={w.id}>
                    {w.name} ({w.workspace_code}) — {w.role}
                  </option>
                ))
              )}
            </select>
            {wsLoadError && (
              <button
                type="button"
                onClick={() => refreshWorkspaces()}
                className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-300 hover:bg-rose-500/20 transition"
                title={wsLoadError}
              >
                Retry Load
              </button>
            )}
            {activeWorkspace && <StatusBadge status={activeWorkspace.role} />}
            <button
              type="button"
              onClick={openCreateWorkspaceModal}
              className="vs-btn-secondary py-1.5 px-3 text-xs"
            >
              <PlusCircle className="h-3.5 w-3.5 text-indigo-400" />
              New Workspace
            </button>
          </div>

          <div className="flex items-center gap-3 shrink-0">
            <NotificationBell />
            <div className="flex items-center gap-2 rounded-xl border border-slate-700/80 bg-slate-900/80 px-3 py-1.5 text-xs">
              <UserCircle2 className="h-4 w-4 text-indigo-400 shrink-0" />
              <span className="text-slate-200 max-w-[150px] truncate">
                {profile?.full_name || profile?.email || user?.email || 'Authenticated User'}
              </span>
              <button
                type="button"
                onClick={signOut}
                title="Sign Out"
                aria-label="Sign Out"
                className="ml-1 text-slate-400 hover:text-rose-400 transition-colors"
              >
                <LogOut className="h-4 w-4" />
              </button>
            </div>
          </div>
        </header>

        <Modal
          open={createModalOpen}
          onClose={() => {
            setWsError('')
            closeCreateWorkspaceModal()
          }}
          title="Create Company Workspace"
          subtitle="Workspaces are strictly isolated by PostgreSQL RLS. You will become the workspace owner."
          footer={
            <>
              <button
                type="button"
                onClick={() => {
                  setWsError('')
                  closeCreateWorkspaceModal()
                }}
                className="vs-btn-secondary"
              >
                Cancel
              </button>
              <button
                type="submit"
                form="create-workspace-form"
                disabled={wsCreating}
                className="vs-btn-primary"
              >
                {wsCreating ? 'Creating...' : 'Create Workspace'}
              </button>
            </>
          }
        >
          <form id="create-workspace-form" onSubmit={handleCreateWs} className="space-y-4">
            {wsError && (
              <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 px-3.5 py-2.5 text-xs text-rose-300">
                {wsError}
              </div>
            )}
            <FormField label="Company / Workspace Name" required>
              <input
                type="text"
                required
                minLength={2}
                placeholder="e.g., Acme Manufacturing Pvt Ltd"
                value={newWsName}
                onChange={(e) => setNewWsName(e.target.value)}
                className="vs-input"
              />
            </FormField>
            <FormField label="Description (Optional)" helper="Briefly describe this entity or business unit.">
              <textarea
                rows={2}
                maxLength={500}
                placeholder="e.g., West India manufacturing & procurement entity"
                value={newWsDesc}
                onChange={(e) => setNewWsDesc(e.target.value)}
                className="vs-input"
              />
            </FormField>
            <FormField label="GSTIN (Optional)" helper="15-character Indian GSTIN if applicable.">
              <input
                type="text"
                maxLength={15}
                placeholder="27AABCU9603R1ZM"
                value={newWsGstin}
                onChange={(e) => setNewWsGstin(e.target.value.toUpperCase())}
                className="vs-input uppercase font-mono"
              />
            </FormField>
          </form>
        </Modal>

        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-7xl w-full mx-auto min-w-0">{children}</main>
      </div>
    </div>
  )
}
