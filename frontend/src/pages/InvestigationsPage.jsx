import { useEffect, useState } from 'react'
import {
  AlertTriangle,
  Bot,
  CheckCircle2,
  ClipboardCheck,
  FileSearch,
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

function confidenceBadge(level) {
  if (level === 'high') return 'bg-emerald-100 text-emerald-800 border-emerald-200'
  if (level === 'medium') return 'bg-amber-100 text-amber-800 border-amber-200'
  return 'bg-rose-100 text-rose-800 border-rose-200'
}

function statusBadge(status) {
  if (status === 'approved' || status === 'completed') {
    return 'bg-emerald-100 text-emerald-800 border-emerald-200'
  }
  if (status === 'rejected' || status === 'failed') {
    return 'bg-rose-100 text-rose-800 border-rose-200'
  }
  return 'bg-amber-100 text-amber-800 border-amber-200'
}

export default function InvestigationsPage() {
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
  const [successMsg, setSuccessMsg] = useState('')

  const [reviewerName, setReviewerName] = useState('finance_reviewer')
  const [decisionNotes, setDecisionNotes] = useState('')
  const [draftSubject, setDraftSubject] = useState('')
  const [draftBody, setDraftBody] = useState('')

  async function loadAll(selectId = null) {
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
      }
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to load investigation dashboard.')
    } finally {
      setLoading(false)
    }
  }

  useEffect(() => {
    loadAll()
  }, [])

  async function handleSelectInvestigation(investigationId) {
    setError('')
    setSuccessMsg('')
    try {
      const detail = await fetchInvestigationDetail(investigationId)
      setSelected(detail)
      setDraftSubject(detail?.draft_communication?.email_subject || '')
      setDraftBody(detail?.draft_communication?.email_body || '')
      setDecisionNotes('')
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to load investigation detail.')
    }
  }

  async function handleRunInvestigation(forceRefresh = false) {
    if (!selectedInvoiceId) {
      setError('Select an invoice to investigate.')
      return
    }
    setRunning(true)
    setError('')
    setSuccessMsg('')
    try {
      const res = await runInvestigation({
        invoice_id: selectedInvoiceId,
        force_refresh: forceRefresh,
      })
      setSuccessMsg(
        res.deduplicated
          ? `Returned existing up-to-date investigation ${res.investigation_id} (deduplicated).`
          : `Investigation ${res.investigation_id} completed (${res.agent_mode}).`
      )
      await loadAll(res.investigation_id)
    } catch (err) {
      setError(err?.response?.data?.detail || 'Investigation run failed.')
    } finally {
      setRunning(false)
    }
  }

  async function handleDecision(decision) {
    const approvalId = selected?.draft_communication?.approval_id
    if (!approvalId) return
    if (!reviewerName.trim()) {
      setError('Reviewer name is required for human approval.')
      return
    }
    setDeciding(true)
    setError('')
    setSuccessMsg('')
    try {
      const res = await submitApprovalDecision(approvalId, {
        decision,
        reviewed_by: reviewerName.trim(),
        decision_notes: decisionNotes || null,
        email_subject: draftSubject || null,
        email_body: draftBody || null,
      })
      setSuccessMsg(res.governance_note || `Approval ${approvalId} marked as ${decision}.`)
      await loadAll(selected.investigation_id)
    } catch (err) {
      setError(err?.response?.data?.detail || 'Failed to record approval decision.')
    } finally {
      setDeciding(false)
    }
  }

  const pendingApprovalsCount = approvals.filter((a) => a.status === 'pending').length

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900">
            Agentic AI Investigations & Human Approvals
          </h1>
          <p className="text-sm text-slate-600 mt-1">
            Grounded discrepancy root-cause analysis, draft vendor clarifications, and mandatory human sign-off.
          </p>
        </div>
        <button
          type="button"
          onClick={() => loadAll()}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
        >
          <RefreshCw className="h-4 w-4" />
          Refresh
        </button>
      </div>

      {engineStatus && (
        <div className="grid grid-cols-1 md:grid-cols-4 gap-4">
          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between text-xs font-medium text-slate-500">
              <span>LLM Reasoning Mode</span>
              <Bot className="h-4 w-4 text-indigo-600" />
            </div>
            <p className="mt-2 text-lg font-semibold text-slate-900">
              {engineStatus.llm?.configured ? engineStatus.llm?.model : 'Deterministic Fallback'}
            </p>
            <p className="text-xs text-slate-500 mt-1">
              {engineStatus.llm?.api_key_configured
                ? `Provider: ${engineStatus.llm?.provider}`
                : 'No LLM API key configured (safe fallback active)'}
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between text-xs font-medium text-slate-500">
              <span>Total Investigations</span>
              <FileSearch className="h-4 w-4 text-sky-600" />
            </div>
            <p className="mt-2 text-2xl font-bold text-slate-900">{investigations.length}</p>
            <p className="text-xs text-slate-500 mt-1">
              SIE Search: {engineStatus.sie?.status || 'unknown'}
            </p>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex items-center justify-between text-xs font-medium text-slate-500">
              <span>Pending Human Approvals</span>
              <ClipboardCheck className="h-4 w-4 text-amber-600" />
            </div>
            <p className="mt-2 text-2xl font-bold text-amber-700">{pendingApprovalsCount}</p>
            <p className="text-xs text-slate-500 mt-1">Total approval items: {approvals.length}</p>
          </div>

          <div className="rounded-xl border border-emerald-200 bg-emerald-50 p-4">
            <div className="flex items-center justify-between text-xs font-medium text-emerald-800">
              <span>Governance Guardrails</span>
              <ShieldCheck className="h-4 w-4 text-emerald-700" />
            </div>
            <p className="mt-2 text-sm font-semibold text-emerald-900">Human-in-the-Loop Enforced</p>
            <p className="text-xs text-emerald-800 mt-1">
              No auto-email, no auto-payment, no auto-edits.
            </p>
          </div>
        </div>
      )}

      <div className="rounded-xl border border-slate-200 bg-white p-4 flex flex-wrap items-end gap-4">
        <div className="flex-1 min-w-[260px]">
          <label className="block text-xs font-semibold uppercase tracking-wide text-slate-600 mb-1">
            Select Invoice to Investigate
          </label>
          <select
            value={selectedInvoiceId}
            onChange={(e) => setSelectedInvoiceId(e.target.value)}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm text-slate-800"
          >
            <option value="">-- Choose Invoice --</option>
            {invoices.map((inv) => (
              <option key={inv.invoice_id} value={inv.invoice_id}>
                {inv.invoice_number || inv.invoice_id} — {inv.vendor_name || 'Unknown Vendor'} (
                {inv.status})
              </option>
            ))}
          </select>
        </div>

        <button
          type="button"
          disabled={running || !selectedInvoiceId}
          onClick={() => handleRunInvestigation(false)}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
        >
          {running ? <Loader2 className="h-4 w-4 animate-spin" /> : <Bot className="h-4 w-4" />}
          Run Investigation
        </button>

        <button
          type="button"
          disabled={running || !selectedInvoiceId}
          onClick={() => handleRunInvestigation(true)}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50"
        >
          Force Re-Run
        </button>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800 flex items-center gap-2">
          <AlertTriangle className="h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {successMsg && (
        <div className="rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm text-emerald-800 flex items-center gap-2">
          <CheckCircle2 className="h-4 w-4 shrink-0" />
          <span>{successMsg}</span>
        </div>
      )}

      {loading ? (
        <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
          Loading investigations...
        </div>
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
          <div className="rounded-xl border border-slate-200 bg-white overflow-hidden">
            <div className="border-b border-slate-200 px-4 py-3 bg-slate-50">
              <h2 className="text-sm font-semibold text-slate-800">Investigation Reports</h2>
            </div>
            <div className="divide-y divide-slate-200 max-h-[650px] overflow-y-auto">
              {investigations.length === 0 ? (
                <p className="p-4 text-sm text-slate-500">
                  No investigations yet. Select an invoice above and click Run Investigation.
                </p>
              ) : (
                investigations.map((item) => (
                  <button
                    key={item.investigation_id}
                    type="button"
                    onClick={() => handleSelectInvestigation(item.investigation_id)}
                    className={`w-full text-left p-4 hover:bg-slate-50 transition ${
                      selected?.investigation_id === item.investigation_id ? 'bg-indigo-50/70' : ''
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-mono font-semibold text-indigo-700">
                        {item.investigation_id}
                      </span>
                      <span
                        className={`text-xs px-2 py-0.5 rounded-full border font-medium ${confidenceBadge(
                          item.confidence_level
                        )}`}
                      >
                        {item.confidence_level || 'unknown'}
                      </span>
                    </div>
                    <p className="mt-1 text-sm font-semibold text-slate-900">
                      {item.invoice_number || item.invoice_id}
                    </p>
                    <div className="mt-2 flex items-center justify-between text-xs text-slate-500">
                      <span>Mode: {item.agent_mode}</span>
                      <span
                        className={`px-2 py-0.5 rounded-full border ${statusBadge(
                          item.human_approval_status
                        )}`}
                      >
                        Approval: {item.human_approval_status}
                      </span>
                    </div>
                  </button>
                ))
              )}
            </div>
          </div>

          <div className="lg:col-span-2 space-y-6">
            {!selected ? (
              <div className="rounded-xl border border-slate-200 bg-white p-8 text-center text-sm text-slate-500">
                Select an investigation report to inspect grounded findings, evidence, and approval controls.
              </div>
            ) : (
              <>
                <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <span className="text-xs font-mono text-indigo-700 font-semibold">
                        {selected.investigation_id}
                      </span>
                      <h2 className="text-lg font-bold text-slate-900">
                        Invoice {selected.invoice_number || selected.invoice_id}
                      </h2>
                      <p className="text-xs text-slate-500">
                        Reconciliation: {selected.reconciliation_status || 'not_reconciled'} | Mode:{' '}
                        {selected.agent_mode} | Created: {selected.created_at}
                      </p>
                    </div>
                    <span
                      className={`text-xs px-2.5 py-1 rounded-full border font-semibold ${confidenceBadge(
                        selected.confidence_level
                      )}`}
                    >
                      Confidence: {selected.confidence_level} ({selected.confidence_score ?? 'N/A'})
                    </span>
                  </div>

                  <p className="text-sm text-slate-700 bg-slate-50 rounded-lg p-3 border border-slate-200">
                    {selected.root_cause_analysis?.summary}
                  </p>
                  <p className="text-xs text-slate-600">{selected.confidence_explanation}</p>

                  <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                    <div className="rounded-lg border border-emerald-200 bg-emerald-50/50 p-3">
                      <h3 className="text-xs font-bold uppercase tracking-wide text-emerald-900 mb-2">
                        Confirmed Facts (Grounded)
                      </h3>
                      <ul className="space-y-2 text-xs text-slate-800">
                        {(selected.root_cause_analysis?.confirmed_facts || []).map((f, idx) => (
                          <li key={idx} className="border-l-2 border-emerald-500 pl-2">
                            <p>{f.fact}</p>
                            <span className="text-[11px] font-mono text-emerald-700">
                              Ref: {f.evidence_id}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </div>

                    <div className="rounded-lg border border-amber-200 bg-amber-50/50 p-3">
                      <h3 className="text-xs font-bold uppercase tracking-wide text-amber-900 mb-2">
                        Hypotheses (Unconfirmed)
                      </h3>
                      {(selected.root_cause_analysis?.hypotheses || []).length === 0 ? (
                        <p className="text-xs text-slate-500">No speculative hypotheses generated.</p>
                      ) : (
                        <ul className="space-y-2 text-xs text-slate-800">
                          {selected.root_cause_analysis.hypotheses.map((h, idx) => (
                            <li key={idx} className="border-l-2 border-amber-500 pl-2">
                              <p className="font-medium">{h.hypothesis}</p>
                              <p className="text-[11px] text-slate-600">{h.rationale}</p>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>
                  </div>
                </div>

                <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-3">
                  <h3 className="text-sm font-semibold text-slate-900">
                    Evidence References ({(selected.evidence || []).length})
                  </h3>
                  <div className="space-y-2 max-h-48 overflow-y-auto">
                    {(selected.evidence || []).map((ev) => (
                      <div
                        key={ev.evidence_id}
                        className="rounded-lg border border-slate-200 p-2.5 text-xs flex flex-col gap-1"
                      >
                        <div className="flex items-center justify-between">
                          <span className="font-mono font-semibold text-slate-800">
                            {ev.evidence_id}
                          </span>
                          <span className="text-slate-500">
                            {ev.origin} · {ev.source_type}
                            {ev.relevance_score != null ? ` · score ${ev.relevance_score}` : ''}
                          </span>
                        </div>
                        <p className="text-slate-700">{ev.summary}</p>
                      </div>
                    ))}
                  </div>
                </div>

                {selected.draft_communication && (
                  <div className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-2">
                        <Mail className="h-4 w-4 text-indigo-600" />
                        <h3 className="text-sm font-semibold text-slate-900">
                          Human Approval Gate & Draft Communication
                        </h3>
                      </div>
                      <span
                        className={`text-xs px-2.5 py-0.5 rounded-full border font-semibold ${statusBadge(
                          selected.draft_communication.status
                        )}`}
                      >
                        {selected.draft_communication.status}
                      </span>
                    </div>

                    <div className="space-y-3">
                      <div>
                        <label className="block text-xs font-medium text-slate-600 mb-1">
                          Draft Email Subject (Draft-only — never auto-sent)
                        </label>
                        <input
                          type="text"
                          value={draftSubject}
                          onChange={(e) => setDraftSubject(e.target.value)}
                          className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
                        />
                      </div>
                      <div>
                        <label className="block text-xs font-medium text-slate-600 mb-1">
                          Draft Email Body
                        </label>
                        <textarea
                          rows={5}
                          value={draftBody}
                          onChange={(e) => setDraftBody(e.target.value)}
                          className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-2 text-xs font-mono"
                        />
                      </div>

                      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                        <div>
                          <label className="block text-xs font-medium text-slate-600 mb-1">
                            Reviewer Name
                          </label>
                          <input
                            type="text"
                            value={reviewerName}
                            onChange={(e) => setReviewerName(e.target.value)}
                            className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
                          />
                        </div>
                        <div>
                          <label className="block text-xs font-medium text-slate-600 mb-1">
                            Decision Notes
                          </label>
                          <input
                            type="text"
                            placeholder="Optional rationale for audit log"
                            value={decisionNotes}
                            onChange={(e) => setDecisionNotes(e.target.value)}
                            className="w-full rounded-lg border border-slate-300 bg-white text-slate-900 px-3 py-1.5 text-sm"
                          />
                        </div>
                      </div>

                      <div className="flex flex-wrap gap-3 pt-1">
                        <button
                          type="button"
                          disabled={deciding}
                          onClick={() => handleDecision('approved')}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-700 disabled:opacity-50"
                        >
                          <CheckCircle2 className="h-4 w-4" />
                          Approve Decision
                        </button>
                        <button
                          type="button"
                          disabled={deciding}
                          onClick={() => handleDecision('rejected')}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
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
