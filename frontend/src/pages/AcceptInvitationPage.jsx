import { useState } from 'react'
import { useNavigate, useSearchParams } from 'react-router-dom'
import { CheckCircle2, MailCheck } from 'lucide-react'
import { acceptWorkspaceInvitation } from '../api/client'
import { useWorkspace } from '../context/WorkspaceContext'
import { useToast } from '../components/ui'

export default function AcceptInvitationPage() {
  const [searchParams] = useSearchParams()
  const navigate = useNavigate()
  const { refreshWorkspaces, selectWorkspace } = useWorkspace()
  const { toast } = useToast()

  const [token, setToken] = useState(searchParams.get('token') || '')
  const [error, setError] = useState('')
  const [submitting, setSubmitting] = useState(false)

  async function handleAccept(e) {
    e.preventDefault()
    setSubmitting(true)
    setError('')
    try {
      const res = await acceptWorkspaceInvitation(token.trim())
      await refreshWorkspaces(res.workspace_id || undefined)
      if (res.workspace_id) selectWorkspace(res.workspace_id)
      toast.success('Workspace invitation accepted.')
      navigate('/', { replace: true })
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to accept invitation.')
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="max-w-md mx-auto mt-12 vs-card p-6 space-y-4">
      <div className="flex items-center gap-3">
        <div className="p-2.5 rounded-xl bg-indigo-500/15 border border-indigo-500/30 text-indigo-400">
          <MailCheck className="w-5 h-5" />
        </div>
        <div>
          <h1 className="text-lg font-bold text-white">Accept Workspace Invitation</h1>
          <p className="text-xs text-slate-400">
            Your verified account email must match the invited email address.
          </p>
        </div>
      </div>

      {error && (
        <p className="text-xs text-rose-300 bg-rose-500/10 border border-rose-500/30 p-3 rounded-xl">
          {error}
        </p>
      )}

      <form onSubmit={handleAccept} className="space-y-4">
        <input
          type="text"
          required
          placeholder="Paste invitation token"
          value={token}
          onChange={(e) => setToken(e.target.value)}
          className="vs-input w-full font-mono text-sm"
        />
        <button type="submit" disabled={submitting} className="vs-btn-primary w-full justify-center">
          <CheckCircle2 className="h-4 w-4" />
          {submitting ? 'Joining...' : 'Accept Invitation'}
        </button>
      </form>
    </div>
  )
}
