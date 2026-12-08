import { NavLink } from 'react-router-dom'
import {
  LayoutDashboard,
  FileText,
  ClipboardCheck,
  Building2,
  GitCompare,
  ListChecks,
  Search,
  ShieldAlert,
  TrendingUp,
  BarChart3,
  Database,
} from 'lucide-react'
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
  { to: '/approvals', label: 'Approvals (HITL)', icon: ShieldAlert },
  { to: '/reports', label: 'Reports', icon: BarChart3 },
]

export default function AppShell({ children, health }) {
  const dbConnected = health?.database === 'connected'

  return (
    <div className="min-h-screen flex flex-col lg:flex-row text-slate-100">
      <aside className="w-full lg:w-64 bg-surface-900/90 border-b lg:border-b-0 lg:border-r border-slate-800/80 backdrop-blur-xl flex flex-col">
        <div className="px-6 py-5 border-b border-slate-800/80">
          <div className="flex items-center gap-3">
            <div className="h-9 w-9 rounded-xl bg-gradient-to-br from-indigo-500 to-emerald-500 flex items-center justify-center font-bold text-white shadow-lg shadow-indigo-500/20">
              VS
            </div>
            <div>
              <h1 className="text-base font-semibold tracking-tight text-white">VyaparSetu AI</h1>
              <p className="text-xs text-slate-400">Invoice Intelligence</p>
            </div>
          </div>
        </div>

        <nav className="flex-1 px-3 py-4 space-y-1 overflow-x-auto flex lg:block gap-2 lg:gap-0">
          {navItems.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              end={to === '/'}
              className={({ isActive }) =>
                `flex items-center gap-3 px-3.5 py-2.5 rounded-xl text-sm font-medium transition-colors whitespace-nowrap ${
                  isActive
                    ? 'bg-gradient-to-r from-indigo-500/20 to-emerald-500/10 text-white border border-indigo-500/30'
                    : 'text-slate-400 hover:text-slate-200 hover:bg-slate-800/50'
                }`
              }
            >
              <Icon className="w-4 h-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>

        <div className="p-4 border-t border-slate-800/80">
          <div className="rounded-xl bg-surface-800/70 border border-slate-700/60 p-3 text-xs">
            <div className="flex items-center justify-between mb-1">
              <span className="text-slate-400 flex items-center gap-1.5">
                <Database className="w-3.5 h-3.5" />
                Supabase PostgreSQL
              </span>
              <span
                className={`px-2 py-0.5 rounded-full font-medium ${
                  dbConnected
                    ? 'bg-emerald-500/15 text-emerald-400 border border-emerald-500/30'
                    : 'bg-amber-500/15 text-amber-400 border border-amber-500/30'
                }`}
              >
                {health ? (dbConnected ? 'Connected' : 'Disconnected') : 'Checking...'}
              </span>
            </div>
            <p className="text-[11px] text-slate-500">Phase 1 Foundation Shell</p>
          </div>
        </div>
      </aside>

      <div className="flex-1 flex flex-col min-w-0">
        <header className="px-5 lg:px-8 py-3 border-b border-slate-800/70 bg-surface-900/60 flex items-center justify-between">
          <span className="text-xs text-slate-400">
            Single-Workspace Demo Mode (RBAC planned for Phase 4)
          </span>
          <NotificationBell />
        </header>
        <main className="flex-1 p-5 lg:p-8 max-w-7xl w-full mx-auto">{children}</main>
      </div>
    </div>
  )
}
