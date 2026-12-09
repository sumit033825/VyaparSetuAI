import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import {
  AlertTriangle,
  Database,
  ExternalLink,
  Loader2,
  RefreshCw,
  Search,
  Sparkles,
} from 'lucide-react'
import {
  fetchSemanticIndexStats,
  fetchSemanticSearchStatus,
  fetchVendors,
  runSemanticIndexing,
  runSemanticQuery,
} from '../api/client'
import { useWorkspace } from '../context/WorkspaceContext'
import { NoWorkspaceState, PageHeader, useToast } from '../components/ui'

const EXAMPLE_QUERIES = [
  'Find previous invoices with GST mismatches.',
  'Show invoices from vendors with repeated discrepancies.',
  'Find purchase orders related to industrial components.',
  'Show previous GRNs for this vendor.',
  'Find reconciliation cases with similar tax differences.',
]

const SOURCE_TYPES = [
  { id: 'invoice', label: 'Invoices', path: '/invoices' },
  { id: 'purchase_order', label: 'Purchase Orders', path: '/purchase-orders' },
  { id: 'goods_receipt', label: 'Goods Receipts', path: '/purchase-orders' },
  { id: 'reconciliation', label: 'Reconciliations', path: '/reconciliation' },
  { id: 'vendor', label: 'Vendors', path: '/vendors' },
]

function getRouteForSource(sourceType) {
  return SOURCE_TYPES.find((s) => s.id === sourceType)?.path || '/'
}

export default function SemanticSearchPage() {
  const { activeWorkspaceId, loading: wsLoading } = useWorkspace()
  const { toast } = useToast()
  const [statusData, setStatusData] = useState(null)
  const [indexStats, setIndexStats] = useState(null)
  const [vendors, setVendors] = useState([])

  const [query, setQuery] = useState('')
  const [selectedTypes, setSelectedTypes] = useState([])
  const [vendorId, setVendorId] = useState('')
  const [rerank, setRerank] = useState(true)

  const [searching, setSearching] = useState(false)
  const [indexing, setIndexing] = useState(false)
  const [response, setResponse] = useState(null)
  const [indexNotice, setIndexNotice] = useState(null)
  const [error, setError] = useState(null)

  const loadMeta = async () => {
    if (!activeWorkspaceId) {
      setStatusData(null)
      setIndexStats(null)
      setVendors([])
      return
    }
    try {
      const [st, stats, vnd] = await Promise.all([
        fetchSemanticSearchStatus(),
        fetchSemanticIndexStats(),
        fetchVendors(),
      ])
      setStatusData(st)
      setIndexStats(stats)
      setVendors(vnd.items || [])
    } catch (err) {
      setError(err?.response?.data?.detail?.message || 'Failed to load semantic search status.')
    }
  }

  useEffect(() => {
    setResponse(null)
    setIndexNotice(null)
    setError(null)
    loadMeta()
  }, [activeWorkspaceId])

  const handleIndex = async () => {
    setIndexing(true)
    setIndexNotice(null)
    setError(null)
    try {
      const res = await runSemanticIndexing(selectedTypes.length ? selectedTypes : null)
      if (res.status === 'unavailable') {
        setError(res.errors?.[0] || 'SIE service is unavailable for indexing.')
      } else {
        setIndexNotice(
          `Indexing ${res.status}: ${res.indexed} indexed, ${res.skipped_unchanged} unchanged, ${res.failed} failed.`
        )
      }
      await loadMeta()
    } catch (err) {
      setError(err?.response?.data?.detail || 'Indexing failed.')
    } finally {
      setIndexing(false)
    }
  }

  const handleSearch = async (e, overrideQuery = null) => {
    if (e) e.preventDefault()
    const q = (overrideQuery ?? query).trim()
    if (q.length < 2) return
    if (overrideQuery) setQuery(overrideQuery)

    setSearching(true)
    setError(null)
    try {
      const res = await runSemanticQuery({
        query: q,
        sourceTypes: selectedTypes,
        vendorId: vendorId || null,
        limit: 10,
        rerank,
      })
      setResponse(res)
    } catch (err) {
      const detail = err?.response?.data?.detail
      setError(typeof detail === 'string' ? detail : detail?.message || 'Semantic query failed.')
    } finally {
      setSearching(false)
    }
  }

  const toggleType = (id) => {
    setSelectedTypes((prev) =>
      prev.includes(id) ? prev.filter((t) => t !== id) : [...prev, id]
    )
  }

  if (!wsLoading && !activeWorkspaceId) {
    return (
      <NoWorkspaceState
        title="No Workspace Selected"
        description="Create or select a workspace to index documents and run workspace-isolated semantic search."
      />
    )
  }

  const sieAvailable = statusData?.sie?.status === 'available'

  return (
    <div className="space-y-6">
      <PageHeader
        title="Semantic Intelligence Search"
        description="Superlinked SIE embeddings & reranking backed by workspace-isolated Supabase pgvector."
        actions={
          <button
            type="button"
            onClick={handleIndex}
            disabled={indexing}
            className="vs-btn-primary"
          >
            <RefreshCw className={`w-4 h-4 ${indexing ? 'animate-spin' : ''}`} />
            {indexing ? 'Indexing...' : 'Index Documents'}
          </button>
        }
      />

      {/* SIE & pgvector Status Banner */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-4 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-slate-400 flex items-center gap-1.5">
              <Sparkles className="w-3.5 h-3.5 text-indigo-400" />
              Superlinked SIE
            </span>
            <span
              className={`px-2 py-0.5 rounded-full font-medium ${
                sieAvailable
                  ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                  : 'bg-amber-500/15 text-amber-300 border border-amber-500/30'
              }`}
            >
              {statusData ? (sieAvailable ? 'Available' : 'Unavailable') : 'Checking...'}
            </span>
          </div>
          <p className="text-slate-500 mt-1.5">
            {statusData?.sie?.reason ||
              `Model: ${statusData?.sie?.embedding_model || 'BAAI/bge-m3'}`}
          </p>
        </div>

        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-4 text-xs">
          <div className="flex items-center justify-between">
            <span className="text-slate-400 flex items-center gap-1.5">
              <Database className="w-3.5 h-3.5 text-emerald-400" />
              Supabase pgvector
            </span>
            <span
              className={`px-2 py-0.5 rounded-full font-medium ${
                statusData?.pgvector_enabled
                  ? 'bg-emerald-500/15 text-emerald-300 border border-emerald-500/30'
                  : 'bg-rose-500/15 text-rose-300 border border-rose-500/30'
              }`}
            >
              {statusData ? (statusData.pgvector_enabled ? 'Enabled' : 'Disabled') : '...'}
            </span>
          </div>
          <p className="text-slate-500 mt-1.5">
            Vector dim: {statusData?.embedding_dim || 1024} · Indexed:{' '}
            {indexStats?.total_indexed ?? 0}
          </p>
        </div>

        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-4 text-xs">
          <div className="text-slate-400 mb-1.5">Indexed by Source Type</div>
          <div className="flex flex-wrap gap-1.5">
            {SOURCE_TYPES.map((st) => (
              <span key={st.id} className="px-2 py-0.5 rounded bg-surface-800 text-slate-300">
                {st.label}: {indexStats?.by_source_type?.[st.id] ?? 0}
              </span>
            ))}
          </div>
        </div>
      </div>

      {/* Search Form */}
      <form
        onSubmit={(e) => handleSearch(e)}
        className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5 space-y-4"
      >
        <div className="flex flex-col sm:flex-row gap-3">
          <div className="relative flex-1">
            <Search className="w-4 h-4 text-slate-500 absolute left-3.5 top-3" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Ask a natural-language question across invoices, POs, GRNs, vendors, and reconciliations..."
              className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-surface-800 border border-slate-700 text-sm text-white"
            />
          </div>
          <button
            type="submit"
            disabled={searching || query.trim().length < 2}
            className="px-5 py-2.5 rounded-xl text-xs font-medium bg-indigo-600 hover:bg-indigo-500 disabled:opacity-40 text-white"
          >
            {searching ? 'Searching...' : 'Search'}
          </button>
        </div>

        <div className="flex flex-wrap items-center gap-2 text-xs">
          <span className="text-slate-400">Source filters:</span>
          {SOURCE_TYPES.map((st) => (
            <button
              key={st.id}
              type="button"
              onClick={() => toggleType(st.id)}
              className={`px-2.5 py-1 rounded-lg border transition ${
                selectedTypes.includes(st.id)
                  ? 'bg-indigo-500/20 text-indigo-300 border-indigo-500/40'
                  : 'bg-surface-800 text-slate-400 border-slate-700 hover:text-slate-200'
              }`}
            >
              {st.label}
            </button>
          ))}
          <select
            value={vendorId}
            onChange={(e) => setVendorId(e.target.value)}
            className="ml-auto px-3 py-1.5 rounded-lg bg-surface-800 border border-slate-700 text-slate-200"
          >
            <option value="">All Vendors</option>
            {vendors.map((v) => (
              <option key={v.vendor_id} value={v.vendor_id}>
                {v.name}
              </option>
            ))}
          </select>
          <label className="inline-flex items-center gap-1.5 text-slate-300 cursor-pointer">
            <input
              type="checkbox"
              checked={rerank}
              onChange={(e) => setRerank(e.target.checked)}
              className="rounded"
            />
            Rerank with SIE
          </label>
        </div>

        {/* Example Queries */}
        <div className="flex flex-wrap gap-1.5 pt-1">
          {EXAMPLE_QUERIES.map((ex) => (
            <button
              key={ex}
              type="button"
              onClick={() => handleSearch(null, ex)}
              className="text-[11px] px-2.5 py-1 rounded-full bg-surface-800/70 hover:bg-surface-700 text-slate-300 border border-slate-700/60"
            >
              {ex}
            </button>
          ))}
        </div>
      </form>

      {indexNotice && (
        <div className="rounded-xl bg-emerald-500/10 border border-emerald-500/30 p-3 text-xs text-emerald-300">
          {indexNotice}
        </div>
      )}

      {error && (
        <div className="rounded-xl bg-amber-500/10 border border-amber-500/30 p-3 text-xs text-amber-200 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />
          <span>{String(error)}</span>
        </div>
      )}

      {/* Results */}
      {response && (
        <div className="rounded-2xl bg-surface-900/80 border border-slate-800/90 p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
            <span className="text-slate-300 font-medium">
              {response.count} result(s) · Retrieval: {response.retrieval_method}
            </span>
            <span
              className={`px-2.5 py-0.5 rounded-full border ${
                response.reranked
                  ? 'bg-emerald-500/15 text-emerald-300 border-emerald-500/30'
                  : 'bg-slate-800 text-slate-400 border-slate-700'
              }`}
            >
              {response.reranked ? 'Reranked (SIE)' : `Not reranked (${response.rerank_status})`}
            </span>
          </div>

          {response.status === 'unavailable' ? (
            <div className="rounded-xl bg-amber-500/10 border border-amber-500/30 p-4 text-xs text-amber-200">
              Semantic search unavailable: {response.reason}
            </div>
          ) : response.results.length === 0 ? (
            <div className="py-8 text-center text-sm text-slate-500">
              {searching ? (
                <Loader2 className="w-5 h-5 animate-spin inline mr-2" />
              ) : (
                'No matching indexed evidence found.'
              )}
            </div>
          ) : (
            <div className="space-y-3">
              {response.results.map((r, i) => (
                <div
                  key={`${r.source_type}-${r.source_id}-${i}`}
                  className="rounded-xl bg-surface-800/50 border border-slate-800 p-4 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <div className="flex items-center gap-2">
                      <span className="px-2 py-0.5 rounded text-[10px] font-semibold uppercase bg-indigo-500/15 text-indigo-300 border border-indigo-500/30">
                        {r.source_type.replace(/_/g, ' ')}
                      </span>
                      <span className="text-sm font-medium text-white font-mono">
                        {r.source_id}
                      </span>
                      {r.is_demo_data && (
                        <span className="px-1.5 py-0.5 rounded bg-slate-700 text-slate-300 text-[10px]">
                          Demo
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-3 text-xs">
                      <span className="text-emerald-300 font-medium">
                        Score: {Number(r.relevance_score).toFixed(3)}
                      </span>
                      <Link
                        to={getRouteForSource(r.source_type)}
                        className="inline-flex items-center gap-1 text-indigo-300 hover:text-indigo-200"
                      >
                        Open
                        <ExternalLink className="w-3 h-3" />
                      </Link>
                    </div>
                  </div>
                  <p className="text-xs text-slate-300 leading-relaxed">{r.snippet}</p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  )
}
