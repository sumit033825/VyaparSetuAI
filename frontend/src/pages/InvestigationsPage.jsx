import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ClipboardCheck,
  FileSearch,
  FileWarning,
  ListChecks,
  Loader2,
  Mail,
  RefreshCw,
  ShieldCheck,
  XCircle,
} from 'lucide-react'
import {
  fetchApprovals,
  fetchInvestigationDetail,
  fetchInvestigations,
  fetchInvestigationStatus,
  fetchInvoices,
  runInvestigation,
  submitApprovalDecision,
} from '../api/client'
import { useAuth } from '../context/AuthContext'
import { useWorkspace } from '../context/WorkspaceContext'
import {
  EmptyState,
  ErrorState,
  LoadingSkeleton,
  NoWorkspaceState,
  PageHeader,
  StatCard,
  StatusBadge,
  useToast,
} from '../components/ui'

function isFallbackMode(agentMode, llmConfigured) {
  if (!agentMode) return !llmConfigured
  return String(agentMode).toLowerCase().includes('fallback') || String(agentMode).toLowerCase().includes('deterministic')
}

export default function InvestigationsPage() {
  const { user } = useAuth()
  const { activeWorkspaceId, loading: wsLoading } = useWorkspace()
  const { toast } = useToast()

  const [engineStatus, setEngineStatus] = useState(null)
  const [investigations, setInvestigations] = useState([])
  const [approvals, setApprovals] = useState([])
  const [invoices, setInvoices] = useState([])
  const [selected, setSelected] = useState(null)
  const [selectedInvoiceId, setSelectedInvoiceId] = useState('')
  const [loading, setLoading] = useState(true)
  const [running, setRunning] = useState(false)
  const [deciding, setDeciding] = useState(false)
  const [error, setError] = useState('')

  const [reviewerName, setReviewerName] = useState(user?.email || 'finance_reviewer')
  const [decisionNotes, setDecisionNotes] = useState('')
  const [draftSubject, setDraftSubject] = useState('')
  const [draftBody, setDraftBody] = useState('')

  useEffect(() => {
    if (user?.email) {
      setReviewerName(user.email)
    }
  }, [user?.email])

  async function loadAll(selectId = null) {
    if (!activeWorkspaceId) {
      setEngineStatus(null)
      setInvestigations([])
      setApprovals([])
      setInvoices([])
      setSelected(null)
      setLoading(false)
      return
    }
    setLoading(true)
    setError('')
    try {
      const [st, invgRes, appRes, invRes] = await Promise.all([
        fetchInvestigationStatus(),
        fetchInvestigations({ limit: 50 }),
        fetchApprovals({ limit: 50 }),
        fetchInvoices().catch(() => ({ items: [] })),
      ])
      setEngineStatus(st)
      const invgItems = invgRes?.items || []
      setInvestigations(invgItems)
      setApprovals(appRes?.items || [])
      const invoiceList = Array.isArray(invRes) ? invRes : invRes?.items || []
      setInvoices(invoiceList)
      if (!selectedInvoiceId && invoiceList.length > 0) {
        setSelectedInvoiceId(invoiceList[0].invoice_id)
      }
      const targetId = selectId || selected?.investigation_id || invgItems[0]?.investigation_id
      if (targetId) {
        const detail = await fetchInvestigationDetail(targetId)
        setSelected(detail)
        setDraftSubject(detail?.draft_communication?.email_subject || '')
        setDraftBody(detail?.draft_communication?.email_body || '')
      } else {
        setSelected(null)
      }
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to load investigation dashboard.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    setSelected(null)
    setSelectedInvoiceId('')
    loadAll()
  }, [activeWorkspaceId])

  async function handleSelectInvestigation(investigationId) {
    setError('')
    try {
      const detail = await fetchInvestigationDetail(investigationId)
      setSelected(detail)
      setDraftSubject(detail?.draft_communication?.email_subject || '')
      setDraftBody(detail?.draft_communication?.email_body || '')
      setDecisionNotes('')
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to load investigation detail.')
    }
  }

  async function handleRunInvestigation(forceRefresh = false) {
    if (!selectedInvoiceId) {
      toast.warning('Select an invoice to investigate.')
      return
    }
    setRunning(true)
    setError('')
    try {
      const res = await runInvestigation({
        invoice_id: selectedInvoiceId,
        force_refresh: forceRefresh,
      })
      toast.success(
        res.deduplicated
          ? `Returned existing up-to-date investigation ${res.investigation_id}.`
          : `Investigation ${res.investigation_id} completed (${res.agent_mode}).`
      )
      await loadAll(res.investigation_id)
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Investigation run failed.')
    } finally {
      setRunning(false)
    }
  }

  async function handleDecision(decision) {
    const approvalId = selected?.draft_communication?.approval_id
    if (!approvalId) return
    if (!reviewerName.trim()) {
      toast.warning('Reviewer name is required for human approval.')
      return
    }
    setDeciding(true)
    try {
      const res = await submitApprovalDecision(approvalId, {
        decision,
        reviewed_by: reviewerName.trim(),
        decision_notes: decisionNotes || null,
        email_subject: draftSubject || null,
        email_body: draftBody || null,
      })
      toast.success(res.governance_note || `Approval ${approvalId} marked as ${decision}.`)
      await loadAll(selected.investigation_id)
    } catch (err) {
      toast.error(err?.response?.data?.detail || 'Failed to record approval decision.')
    } finally {
      setDeciding(false)
    }
  }

  if (!wsLoading && !activeWorkspaceId) {
    return (
      <NoWorkspaceState
        title="No Workspace Selected"
        description="Create or select a workspace to run AI discrepancy investigations and manage human-in-the-loop approvals."
      />
    )
  }

  const pendingApprovalsCount = approvals.filter((a) => a.status === 'pending').length
  const rca = selected?.root_cause_analysis || {}
  const discrepancies = rca.discrepancies || rca.detected_discrepancies || selected?.discrepancies || []
  const missingDocs = rca.missing_documents || selected?.missing_documents || []
  const nextSteps = rca.suggested_next_steps || selected?.suggested_next_steps || []
  const usingFallback = selected
    ? isFallbackMode(selected.agent_mode, engineStatus?.llm?.configured)
    : !engineStatus?.llm?.configured

  return (
    <div className="space-y-6">
      <PageHeader
        title="Agentic AI Investigations & Human Approvals"
        description="Grounded discrepancy root-cause analysis, draft vendor clarifications, and mandatory human sign-off."
        actions={
          <button type="button" onClick={() => loadAll()} disabled={loading} className="vs-btn-secondary">
            <RefreshCw className={`h-4 w-4 ${loading ? 'animate-spin' : ''}`} />
            Refresh
          </button>
        }
      />

      {engineStatus && (
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
          <StatCard
            title="Reasoning Engine"
            value={engineStatus.llm?.configured ? engineStatus.llm?.model : 'Deterministic Fallback'}
            subtitle={
              engineStatus.llm?.api_key_configured
                ? `LLM Provider: ${engineStatus.llm?.provider}`
                : 'No LLM API key — deterministic rule engine active'
            }
            icon={Bot}
            accent={engineStatus.llm?.configured ? 'indigo' : 'amber'}
          />
          <StatCard
            title="Total Investigations"
            value={investigations.length}
            subtitle={`SIE Search: ${engineStatus.sie?.status || 'unknown'}`}
            icon={FileSearch}
            accent="sky"
          />
          <StatCard
            title="Pending Human Approvals"
            value={pendingApprovalsCount}
            subtitle={`Total approval items: ${approvals.length}`}
            icon={ClipboardCheck}
            accent="amber"
          />
          <StatCard
            title="HITL Governance"
            value="Enforced"
            subtitle="No auto-email, auto-payment, or auto-edits"
            icon={ShieldCheck}
            accent="emerald"
          />
        </div>
      )}

      <div className="vs-card p-4 flex flex-wrap items-end gap-4">
        <div className="flex-1 min-w-[260px]">
          <label className="block text-xs font-semibold uppercase tracking-wider text-slate-400 mb-1.5">
            Select Invoice to Investigate
          </label>
          <select
            value={selectedInvoiceId}
            onChange={(e) => setSelectedInvoiceId(e.target.value)}
            className="vs-input w-full"
          >
            <option value="">-- Choose Invoice --</option>
            {invoices.map((inv) => (
              <option key={inv.invoice_id} value={inv.invoice_id}>
                {inv.invoice_number || inv.invoice_id} — {inv.vendor_name || 'Unknown Vendor'} ({inv.status})
              </option>
            ))}
          </select>
        </div>

        <button
          type="button"
          disabled={running || !selectedInvoiceId}
          onClick={() => handleRunInvestigation(false)}
          className="vs-btn-primary"
        >
          {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Bot className="h-4 w-4" />}
          Run Investigation
        </button>

        <button
          type="button"
          disabled={running || !selectedInvoiceId}
          onClick={() => handleRunInvestigation(true)}
          className="vs-btn-secondary"
        >
          Force Re-Run
        </button>
      </div>

      {error && <ErrorState message={error} onRetry={() => loadAll()} />}

      {loading ? (
        <LoadingSkeleton variant="list" count={3} />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="vs-card overflow-hidden">
            <div className="border-b border-slate-800 px-4 py-3 bg-slate-900/90">
              <h2 className="text-sm font-semibold text-white">Investigation Reports</h2>
            </div>
            <div className="divide-y divide-slate-800/70 max-h-[680px] overflow-y-auto">
              {investigations.length === 0 ? (
                <div className="p-6">
                  <EmptyState
                    icon={FileSearch}
                    title="No investigations yet"
                    description="Select an invoice above and click Run Investigation."
                  />
                </div>
              ) : (
                investigations.map((item) => (
                  <button
                    key={item.investigation_id}
                    type="button"
                    onClick={() => handleSelectInvestigation(item.investigation_id)}
                    className={`w-full text-left p-4 hover:bg-slate-800/40 transition ${
                      selected?.investigation_id === item.investigation_id ? 'bg-indigo-500/10' : ''
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-mono font-semibold text-indigo-400">
                        {item.investigation_id}
                      </span>
                      <StatusBadge
                        status={item.confidence_level || 'low'}
                        label={`Conf: ${item.confidence_level || 'unknown'}`}
                      />
                    </div>
                    <p className="mt-1.5 text-sm font-semibold text-white">
                      {item.invoice_number || item.invoice_id}
                    </p>
                    <div className="mt-2 flex items-center justify-between text-xs text-slate-400">
                      <span>{isFallbackMode(item.agent_mode, engineStatus?.llm?.configured) ? 'Deterministic Fallback' : 'LLM Reasoning'}</span>
                      <StatusBadge status={item.human_approval_status} />
                    </div>
                  </button>
                ))
              )}
            </div>
          </div>

          <div className="lg:col-span-2 space-y-6">
            {!selected ? (
              <div className="vs-card p-8">
                <EmptyState
                  icon={Bot}
                  title="No Investigation Selected"
                  description="Select an investigation report on the left to inspect grounded findings, evidence, and approval controls."
                />
              </div>
            ) : (
              <>
                <div className="vs-card p-5 space-y-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-mono text-indigo-400 font-semibold">
                          {selected.investigation_id}
                        </span>
                        <StatusBadge
                          status={usingFallback ? 'warning' : 'info'}
                          label={usingFallback ? 'Deterministic Fallback (No LLM)' : `LLM Reasoning (${selected.agent_mode})`}
                        />
                        <StatusBadge
                          status={selected.human_approval_status}
                          label={`Approval: ${selected.human_approval_status}`}
                        />
                      </div>
                      <h2 className="text-lg font-bold text-white mt-1.5">
                        Invoice {selected.invoice_number || selected.invoice_id}
                      </h2>
                      <p className="text-xs text-slate-400 mt-0.5">
                        Reconciliation: {selected.reconciliation_status || 'not_reconciled'} · Created:{' '}
                        {selected.created_at}
                      </p>
                    </div>
                    <StatusBadge
                      status={selected.confidence_level}
                      label={`Confidence: ${selected.confidence_level} (${selected.confidence_score ?? 'N/A'})`}
                    />
                  </div>

                  <p className="text-sm text-slate-200 bg-slate-950/70 rounded-xl p-3.5 border border-slate-800 leading-relaxed">
                    {rca.summary || 'No root-cause summary available.'}
                  </p>
                  {selected.confidence_explanation && (
                    <p className="text-xs text-slate-400">{selected.confidence_explanation}</p>
                  )}

                  {discrepancies.length > 0 && (
                    <div className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 space-y-1.5">
                      <h3 className="text-xs font-bold uppercase tracking-wider text-rose-300 flex items-center gap-1.5">
                        <AlertTriangle className="h-3.5 w-3.5" />
                        Detected Discrepancies ({discrepancies.length})
                      </h3>
                      <ul className="space-y-1 text-xs text-rose-100 list-disc pl-4">
                        {discrepancies.map((d, idx) => (
                          <li key={idx}>{typeof d === 'string' ? d : d.description || d.summary || JSON.stringify(d)}</li>
                        ))}
                      </ul>
                    </div>
                  )}

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3.5">
                      <h3 className="text-xs font-bold uppercase tracking-wider text-emerald-300 mb-2">
                        Confirmed Facts (Grounded)
                      </h3>
                      {(rca.confirmed_facts || []).length === 0 ? (
                        <p className="text-xs text-slate-400">No confirmed facts recorded.</p>
                      ) : (
                        <ul className="space-y-2 text-xs text-slate-200">
                          {rca.confirmed_facts.map((f, idx) => (
                            <li key={idx} className="border-l-2 border-emerald-500 pl-2.5">
                              <p>{f.fact}</p>
                              <span className="text-[11px] font-mono text-emerald-400">
                                Ref: {f.evidence_id}
                              </span>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>

                    <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5">
                      <h3 className="text-xs font-bold uppercase tracking-wider text-amber-300 mb-2">
                        Hypotheses (Unconfirmed)
                      </h3>
                      {(rca.hypotheses || []).length === 0 ? (
                        <p className="text-xs text-slate-400">No speculative hypotheses generated.</p>
                      ) : (
                        <ul className="space-y-2 text-xs text-slate-200">
                          {rca.hypotheses.map((h, idx) => (
                            <li key={idx} className="border-l-2 border-amber-500 pl-2.5">
                              <p className="font-medium text-white">{h.hypothesis}</p>
                              <p className="text-[11px] text-slate-300">{h.rationale}</p>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>

                  {(missingDocs.length > 0 || nextSteps.length > 0) && (
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-1">
                      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3.5">
                        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300 mb-2 flex items-center gap-1.5">
                          <FileWarning className="h-3.5 w-3.5 text-amber-400" />
                          Missing Documents
                        </h3>
                        {missingDocs.length === 0 ? (
                          <p className="text-xs text-slate-400">None flagged.</p>
                        ) : (
                          <ul className="space-y-1 text-xs text-slate-300 list-disc pl-4">
                            {missingDocs.map((m, i) => (
                              <li key={i}>{typeof m === 'string' ? m : JSON.stringify(m)}</li>
                            ))}
                          </ul>
                        )}
                      </div>
                      <div className="rounded-xl border border-slate-800 bg-slate-900/60 p-3.5">
                        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-300 mb-2 flex items-center gap-1.5">
                          <ListChecks className="h-3.5 w-3.5 text-indigo-400" />
                          Suggested Next Steps
                        </h3>
                        {nextSteps.length === 0 ? (
                          <p className="text-xs text-slate-400">Review evidence and approve/reject below.</p>
                        ) : (
                          <ul className="space-y-1 text-xs text-slate-300 list-disc pl-4">
                            {nextSteps.map((s, i) => (
                              <li key={i}>{typeof s === 'string' ? s : JSON.stringify(s)}</li>
                            ))}
                          </ul>
                        )}
                      </div>
                    </div>
                  )}
                </div>

                <div className="vs-card p-5 space-y-3">
                  <h3 className="text-sm font-semibold text-white">
                    Evidence References ({(selected.evidence || []).length})
                  </h3>
                  <div className="space-y-2 max-h-52 overflow-y-auto">
                    {(selected.evidence || []).length === 0 ? (
                      <p className="text-xs text-slate-400">No evidence references attached.</p>
                    ) : (
                      selected.evidence.map((ev) => (
                        <div
                          key={ev.evidence_id}
                          className="rounded-xl border border-slate-800 bg-slate-900/60 p-3 text-xs flex flex-col gap-1"
                        >
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-mono font-semibold text-indigo-300">
                              {ev.evidence_id}
                            </span>
                            <span className="text-slate-400">
                              {ev.origin} · {ev.source_type}
                              {ev.relevance_score != null ? ` · score ${ev.relevance_score}` : ''}
                            </span>
                          </div>
                          <p className="text-slate-200">{ev.summary}</p>
                        </div>
                      ))
                    )}
                  </div>
                </div>

                {selected.draft_communication && (
                  <div className="vs-card p-5 space-y-4">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <Mail className="h-4 w-4 text-indigo-400" />
                        <h3 className="text-sm font-semibold text-white">
                          Human Approval Gate &amp; Draft Communication
                        </h3>
                      </div>
                      <StatusBadge status={selected.draft_communication.status} />
                    </div>

                    <div className="space-y-3">
                      <div>
                        <label className="block text-xs font-medium text-slate-300 mb-1.5">
                          Draft Email Subject (Draft-only — never auto-sent)
                        </label>
                        <input
                          type="text"
                          value={draftSubject}
                          onChange={(e) => setDraftSubject(e.target.value)}
                          className="vs-input w-full"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-slate-300 mb-1.5">
                          Draft Email Body
                        </label>
                        <textarea
                          rows={5}
                          value={draftBody}
                          onChange={(e) => setDraftBody(e.target.value)}
                          className="vs-input w-full font-mono text-xs"
                        />
                      </div>

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        <div>
                          <label className="block text-xs font-medium text-slate-300 mb-1.5">
                            Reviewer Name
                          </label>
                          <input
                            type="text"
                            value={reviewerName}
                            onChange={(e) => setReviewerName(e.target.value)}
                            className="vs-input w-full"
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-medium text-slate-300 mb-1.5">
                            Decision Notes
                          </label>
                          <input
                            type="text"
                            placeholder="Optional rationale for audit log"
                            value={decisionNotes}
                            onChange={(e) => setDecisionNotes(e.target.value)}
                            className="vs-input w-full"
                          />
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-3 pt-2">
                        <button
                          type="button"
                          disabled={deciding || selected.draft_communication.status !== 'pending'}
                          onClick={() => handleDecision('approved')}
                          className="inline-flex items-center gap-1.5 rounded-xl bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-40 transition"
                        >
                          <CheckCircle2 className="h-4 w-4" />
                          Approve Decision
                        </button>
                        <button
                          type="button"
                          disabled={deciding || selected.draft_communication.status !== 'pending'}
                          onClick={() => handleDecision('rejected')}
                          className="vs-btn-danger disabled:opacity-40"
                        >
                          <XCircle className="h-4 w-4" />
                          Reject
                        </button>
                      </div>
                    </div>
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
