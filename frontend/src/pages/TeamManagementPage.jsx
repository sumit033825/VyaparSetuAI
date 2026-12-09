import { useEffect, useState } from 'react'
import { Check, CheckCircle2, Copy, RefreshCw, UserPlus, Users } from 'lucide-react'
import {
  fetchWorkspaceMembers,
  inviteWorkspaceMember,
  updateWorkspaceMember,
} from '../api/client'
import { useWorkspace } from '../context/WorkspaceContext'
import {
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  NoWorkspaceState,
  PageHeader,
  StatusBadge,
  useToast,
} from '../components/ui'

export default function TeamManagementPage() {
  const { activeWorkspace, activeWorkspaceId, loading: wsLoading } = useWorkspace()
  const { toast } = useToast()

  const [members, setMembers] = useState([])
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState('')
  const [lastInvite, setLastInvite] = useState(null)
  const [copied, setCopied] = useState(false)

  const [inviteEmail, setInviteEmail] = useState('')
  const [inviteRole, setInviteRole] = useState('member')
  const [inviting, setInviting] = useState(false)

  async function loadMembers() {
    if (!activeWorkspaceId) {
      setMembers([])
      setLoading(false)
      return
    }
    setLoading(true)
    setError('')
    try {
      const res = await fetchWorkspaceMembers()
      setMembers(res.items || [])
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to load workspace members.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setLastInvite(null)
    setCopied(false)
    loadMembers()
  }, [activeWorkspaceId])

  async function handleInvite(e) {
    e.preventDefault()
    setInviting(true)
    setLastInvite(null)
    setCopied(false)
    try {
      const res = await inviteWorkspaceMember({ email: inviteEmail.trim(), role: inviteRole })
      toast.success(
        `Invitation ${res.invitation_id} created for ${res.email}. No email is sent in staging — copy the invite link below.`
      )
      if (res.invite_token) {
        setLastInvite({
          invitation_id: res.invitation_id,
          email: res.email,
          role: res.role,
          expires_at: res.expires_at,
          url: `${window.location.origin}/invitations/accept?token=${res.invite_token}`,
        })
      }
      setInviteEmail('')
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to create invitation.')
    } finally {
      setInviting(false)
    }
  }

  async function handleCopyInviteLink() {
    if (!lastInvite?.url) return
    try {
      await navigator.clipboard.writeText(lastInvite.url)
      setCopied(true)
      toast.success('Invitation link copied to clipboard.')
      setTimeout(() => setCopied(false), 2000)
    } catch {
      toast.error('Unable to copy automatically. Select and copy the link manually.')
    }
  }

  async function handleRoleChange(memberId, role) {
    try {
      await updateWorkspaceMember(memberId, { role })
      toast.success('Member role updated.')
      await loadMembers()
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to update role.')
    }
  }

  async function handleStatusChange(memberId, status) {
    try {
      await updateWorkspaceMember(memberId, { status })
      toast.success(`Member status updated to ${status}.`)
      await loadMembers()
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to update member status.')
    }
  }

  if (!wsLoading && !activeWorkspaceId) {
    return (
      <NoWorkspaceState
        title="No Workspace Selected"
        description="Create or select a workspace to manage team members, roles, and invitations."
      />
    )
  }

  const canManage = activeWorkspace?.role === 'owner' || activeWorkspace?.role === 'admin'
  const isOwner = activeWorkspace?.role === 'owner'

  return (
    <div className="space-y-6">
      <PageHeader
        title="Workspace Team & Invitations"
        description={
          activeWorkspace
            ? `Managing ${activeWorkspace.name} (${activeWorkspace.code || activeWorkspace.workspace_code}) — Your role: ${activeWorkspace.role}`
            : 'Select or create a workspace to manage team members.'
        }
        actions={
          <button type="button" onClick={loadMembers} disabled={loading} className="vs-btn-secondary">
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        }
      />

      {error && <ErrorState message={error} onRetry={loadMembers} />}

      {lastInvite && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 px-4 py-3.5 text-xs text-emerald-200 space-y-2.5">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 font-semibold text-emerald-300">
              <CheckCircle2 className="h-4 w-4 shrink-0" />
              <span>
                Invitation Link Ready ({lastInvite.invitation_id} · {lastInvite.role})
              </span>
            </div>
            <button
              type="button"
              onClick={handleCopyInviteLink}
              className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/40 bg-emerald-500/20 px-3 py-1 text-xs font-semibold text-emerald-100 hover:bg-emerald-500/30 transition"
            >
              {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
              {copied ? 'Copied' : 'Copy Invite Link'}
            </button>
          </div>
          <p className="text-amber-200/90">
            Email delivery is not configured in staging (no email was sent). Share this single-use link directly with{' '}
            <span className="font-semibold text-white">{lastInvite.email}</span> (expires {lastInvite.expires_at}):
          </p>
          <p className="font-mono text-emerald-100 break-all bg-slate-950/70 px-3 py-2 rounded-lg border border-emerald-500/20 select-all">
            {lastInvite.url}
          </p>
        </div>
      )}

      {canManage && (
        <form onSubmit={handleInvite} className="vs-card p-5 flex flex-wrap items-end gap-4">
          <div className="flex-1 min-w-[240px]">
            <label className="block text-xs font-medium text-slate-300 mb-1.5">Invite by Email</label>
            <input
              type="email"
              required
              placeholder="colleague@company.com"
              value={inviteEmail}
              onChange={(e) => setInviteEmail(e.target.value)}
              className="vs-input w-full"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-300 mb-1.5">Role</label>
            <select
              value={inviteRole}
              onChange={(e) => setInviteRole(e.target.value)}
              className="vs-input w-36"
            >
              <option value="member">Member</option>
              <option value="admin">Admin</option>
            </select>
          </div>
          <button type="submit" disabled={inviting} className="vs-btn-primary">
            <UserPlus className="h-4 w-4" />
            {inviting ? 'Creating...' : 'Create Invite Link'}
          </button>
        </form>
      )}

      <div className="vs-card overflow-x-auto">
        {loading ? (
          <div className="p-4">
            <LoadingSkeleton variant="table" count={4} />
          </div>
        ) : members.length === 0 ? (
          <div className="p-6">
            <EmptyState
              icon={Users}
              title="No workspace members found"
              description="Invite colleagues above to collaborate within this workspace."
            />
          </div>
        ) : (
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-900/90 border-b border-slate-800 text-slate-400 uppercase tracking-wider">
              <tr>
                <th className="p-3.5">Member</th>
                <th className="p-3.5">Email</th>
                <th className="p-3.5">Role</th>
                <th className="p-3.5">Status</th>
                {canManage && <th className="p-3.5">Actions</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/70">
              {members.map((m) => {
                const targetProtectedOwner = m.role === 'owner' && !isOwner
                return (
                  <tr key={m.member_id} className="hover:bg-slate-800/30">
                    <td className="p-3.5 font-medium text-white">{m.full_name || m.email}</td>
                    <td className="p-3.5 text-slate-300">{m.email}</td>
                    <td className="p-3.5">
                      <StatusBadge
                        status={m.role === 'owner' ? 'info' : m.role === 'admin' ? 'warning' : 'neutral'}
                        label={m.role}
                      />
                    </td>
                    <td className="p-3.5">
                      <StatusBadge status={m.status} />
                    </td>
                    {canManage && (
                      <td className="p-3.5 space-x-3">
                        <select
                          value={m.role}
                          disabled={targetProtectedOwner}
                          title={targetProtectedOwner ? 'Only an owner can modify another owner' : 'Change role'}
                          onChange={(e) => handleRoleChange(m.member_id, e.target.value)}
                          className="vs-input py-1 px-2 text-xs disabled:opacity-40"
                        >
                          <option value="member">member</option>
                          <option value="admin">admin</option>
                          {isOwner && <option value="owner">owner</option>}
                        </select>
                        {!targetProtectedOwner &&
                          (m.status === 'active' ? (
                            <button
                              type="button"
                              onClick={() => handleStatusChange(m.member_id, 'suspended')}
                              className="text-rose-400 hover:text-rose-300 hover:underline font-semibold"
                            >
                              Suspend
                            </button>
                          ) : (
                            <button
                              type="button"
                              onClick={() => handleStatusChange(m.member_id, 'active')}
                              className="text-emerald-400 hover:text-emerald-300 hover:underline font-semibold"
                            >
                              Activate
                            </button>
                          ))}
                      </td>
                    )}
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>
    </div>
  )
}
