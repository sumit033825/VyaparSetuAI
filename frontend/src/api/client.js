import axios from 'axios'
import { supabase } from '../lib/supabase'

const apiClient = axios.create({
  baseURL: import.meta.env.VITE_API_BASE_URL || '/api/v1',
  timeout: 30000,
})

apiClient.interceptors.request.use(async (config) => {
  if (supabase) {
    const { data } = await supabase.auth.getSession()
    const token = data?.session?.access_token
    if (token) {
      config.headers = config.headers || {}
      config.headers.Authorization = `Bearer ${token}`
    }
  }
  const activeWsId = localStorage.getItem('vyaparsetu_active_workspace_id')
  if (activeWsId) {
    config.headers = config.headers || {}
    config.headers['X-Workspace-Id'] = activeWsId
  }
  return config
})

apiClient.interceptors.response.use(
  (response) => response,
  async (error) => {
    const originalRequest = error?.config
    if (
      error?.response?.status === 401 &&
      originalRequest &&
      !originalRequest._retried &&
      supabase
    ) {
      originalRequest._retried = true
      const { data, error: refreshErr } = await supabase.auth.refreshSession()
      if (!refreshErr && data?.session?.access_token) {
        originalRequest.headers = originalRequest.headers || {}
        originalRequest.headers.Authorization = `Bearer ${data.session.access_token}`
        return apiClient(originalRequest)
      }
      await supabase.auth.signOut()
      if (!window.location.pathname.startsWith('/login')) {
        window.location.href = '/login?expired=1'
      }
    }
    return Promise.reject(error)
  }
)

export async function fetchAuthStatus() {
  const { data } = await apiClient.get('/auth/status')
  return data
}

export async function fetchAuthMe() {
  const { data } = await apiClient.get('/auth/me')
  return data
}

export async function updateAuthMe(payload) {
  const { data } = await apiClient.patch('/auth/me', payload)
  return data
}

export async function logoutAuthAudit() {
  const { data } = await apiClient.post('/auth/logout')
  return data
}

export async function fetchWorkspaces() {
  const { data } = await apiClient.get('/workspaces')
  return data
}

export async function createWorkspace(payload) {
  const { data } = await apiClient.post('/workspaces', payload)
  return data
}

export async function fetchWorkspaceMembers() {
  const { data } = await apiClient.get('/workspaces/current/members')
  return data
}

export async function inviteWorkspaceMember(payload) {
  const { data } = await apiClient.post('/workspaces/current/invitations', payload)
  return data
}

export async function acceptWorkspaceInvitation(token) {
  const { data } = await apiClient.post('/workspaces/invitations/accept', { token })
  return data
}

export async function updateWorkspaceMember(memberId, payload) {
  const { data } = await apiClient.patch(`/workspaces/current/members/${memberId}`, payload)
  return data
}

export async function fetchHealth() {
  const { data } = await apiClient.get('/health')
  return data
}

export async function fetchDashboardSummary() {
  const { data } = await apiClient.get('/dashboard/summary')
  return data
}

export async function seedDemoData() {
  const { data } = await apiClient.post('/dashboard/seed-demo')
  return data
}

export async function fetchInvoices(statusFilter = '', batchId = '') {
  const params = {}
  if (statusFilter) params.status = statusFilter
  if (batchId) params.batch_id = batchId
  const { data } = await apiClient.get('/invoices', { params })
  return data
}

export async function fetchInvoiceDetail(invoiceId) {
  const { data } = await apiClient.get(`/invoices/${invoiceId}`)
  return data
}

export async function fetchDocumentBatches() {
  const { data } = await apiClient.get('/document-batches')
  return data
}

export async function reprocessBatch(batchId) {
  const { data } = await apiClient.post(`/document-batches/${batchId}/reprocess`)
  return data
}

export async function confirmDocumentReview(invoiceId, notes = '') {
  const { data } = await apiClient.post(`/documents/${invoiceId}/confirm`, {
    reviewed_by: 'human_reviewer',
    notes: notes || null,
  })
  return data
}

export async function uploadInvoiceFile(file, onProgress) {
  const formData = new FormData()
  formData.append('file', file)
  const { data } = await apiClient.post('/invoices/upload', formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
    onUploadProgress: (evt) => {
      if (onProgress && evt.total) {
        onProgress(Math.round((evt.loaded * 100) / evt.total))
      }
    },
  })
  return data
}

export async function reprocessInvoice(invoiceId) {
  const { data } = await apiClient.post(`/invoices/${invoiceId}/reprocess`)
  return data
}

export function getBatchFileUrl(batchId) {
  const base = import.meta.env.VITE_API_BASE_URL || '/api/v1'
  return `${base}/document-batches/${batchId}/file`
}

export async function fetchVendors({ search = '', isActive = '' } = {}) {
  const params = {}
  if (search) params.search = search
  if (isActive !== '') params.is_active = isActive
  const { data } = await apiClient.get('/vendors', { params })
  return data
}

export async function fetchVendorDetail(vendorId) {
  const { data } = await apiClient.get(`/vendors/${vendorId}`)
  return data
}

export async function createVendor(payload) {
  const { data } = await apiClient.post('/vendors', payload)
  return data
}

export async function updateVendor(vendorId, payload) {
  const { data } = await apiClient.put(`/vendors/${vendorId}`, payload)
  return data
}

export async function toggleVendorActive(vendorId) {
  const { data } = await apiClient.post(`/vendors/${vendorId}/toggle-active`)
  return data
}

export async function fetchVendorInvoices(vendorId) {
  const { data } = await apiClient.get(`/vendors/${vendorId}/invoices`)
  return data
}

export async function createGoodsReceipt(payload) {
  const { data } = await apiClient.post('/goods-receipts', payload)
  return data
}

export async function fetchPOGoodsReceipts(poId) {
  const { data } = await apiClient.get(`/purchase-orders/${poId}/goods-receipts`)
  return data
}

export async function fetchReconciliations({ status = '', reviewStatus = '' } = {}) {
  const params = {}
  if (status) params.status = status
  if (reviewStatus) params.review_status = reviewStatus
  const { data } = await apiClient.get('/reconciliation', { params })
  return data
}

export async function fetchReconciliationDetail(reconciliationId) {
  const { data } = await apiClient.get(`/reconciliation/${reconciliationId}`)
  return data
}

export async function runReconciliation(invoiceId, poId = null) {
  const { data } = await apiClient.post('/reconciliation/run', {
    invoice_id: invoiceId,
    po_id: poId || null,
    actor: 'demo_user',
  })
  return data
}

export async function confirmReconciliation(reconciliationId, notes = '') {
  const { data } = await apiClient.post(`/reconciliation/${reconciliationId}/confirm`, {
    reviewed_by: 'human_reviewer',
    notes: notes || null,
  })
  return data
}

export async function rejectReconciliation(reconciliationId, notes = '') {
  const { data } = await apiClient.post(`/reconciliation/${reconciliationId}/reject`, {
    reviewed_by: 'human_reviewer',
    notes: notes || null,
  })
  return data
}

export async function fetchSemanticSearchStatus() {
  const { data } = await apiClient.get('/semantic-search/status')
  return data
}

export async function fetchSemanticIndexStats() {
  const { data } = await apiClient.get('/semantic-search/index-stats')
  return data
}

export async function runSemanticIndexing(sourceTypes = null) {
  const { data } = await apiClient.post('/semantic-search/index', {
    source_types: sourceTypes,
  })
  return data
}

export async function runSemanticQuery({
  query,
  sourceTypes = null,
  vendorId = null,
  limit = 10,
  rerank = true,
}) {
  const { data } = await apiClient.post('/semantic-search/query', {
    query,
    source_types: sourceTypes && sourceTypes.length > 0 ? sourceTypes : null,
    vendor_id: vendorId || null,
    limit,
    rerank,
  })
  return data
}

export async function fetchPOSummary() {
  const { data } = await apiClient.get('/purchase-orders/summary')
  return data
}

export async function fetchPurchaseOrders({ status = '', vendorId = '', search = '' } = {}) {
  const params = {}
  if (status) params.status = status
  if (vendorId) params.vendor_id = vendorId
  if (search) params.search = search
  const { data } = await apiClient.get('/purchase-orders', { params })
  return data
}

export async function fetchPurchaseOrderDetail(poId) {
  const { data } = await apiClient.get(`/purchase-orders/${poId}`)
  return data
}

export async function createPurchaseOrder(payload) {
  const { data } = await apiClient.post('/purchase-orders', payload)
  return data
}

export async function updatePurchaseOrder(poId, payload) {
  const { data } = await apiClient.put(`/purchase-orders/${poId}`, payload)
  return data
}

export async function submitPurchaseOrder(poId, notes = '') {
  const { data } = await apiClient.post(`/purchase-orders/${poId}/submit`, {
    actor: 'demo_user',
    notes: notes || null,
  })
  return data
}

export async function approvePurchaseOrder(poId, notes = '') {
  const { data } = await apiClient.post(`/purchase-orders/${poId}/approve`, {
    actor: 'demo_user',
    notes: notes || null,
  })
  return data
}

export async function cancelPurchaseOrder(poId, notes = '') {
  const { data } = await apiClient.post(`/purchase-orders/${poId}/cancel`, {
    actor: 'demo_user',
    notes: notes || null,
  })
  return data
}

export async function uploadPOAttachment(poId, file) {
  const formData = new FormData()
  formData.append('file', file)
  const { data } = await apiClient.post(`/purchase-orders/${poId}/attachment`, formData, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data
}

export function getPOAttachmentUrl(poId) {
  const base = import.meta.env.VITE_API_BASE_URL || '/api/v1'
  return `${base}/purchase-orders/${poId}/attachment`
}

export async function fetchVendorPurchaseOrders(vendorId) {
  const { data } = await apiClient.get(`/vendors/${vendorId}/purchase-orders`)
  return data
}

export async function fetchInvestigationStatus() {
  const { data } = await apiClient.get('/investigations/status')
  return data
}

export async function runInvestigation(payload) {
  const { data } = await apiClient.post('/investigations/run', payload)
  return data
}

export async function fetchInvestigations(params = {}) {
  const { data } = await apiClient.get('/investigations', { params })
  return data
}

export async function fetchInvestigationDetail(investigationId) {
  const { data } = await apiClient.get(`/investigations/${investigationId}`)
  return data
}

export async function fetchApprovals(params = {}) {
  const { data } = await apiClient.get('/approvals', { params })
  return data
}

export async function submitApprovalDecision(approvalId, payload) {
  const { data } = await apiClient.post(`/approvals/${approvalId}/decision`, payload)
  return data
}

export async function fetchFinancialDashboard(params = {}) {
  const { data } = await apiClient.get('/financial-intelligence/dashboard', { params })
  return data
}

export async function fetchPayables(params = {}) {
  const { data } = await apiClient.get('/financial-intelligence/payables', { params })
  return data
}

export async function fetchInvoiceAgeing(params = {}) {
  const { data } = await apiClient.get('/financial-intelligence/ageing', { params })
  return data
}

export async function fetchPaymentPlanner(params = {}) {
  const { data } = await apiClient.get('/financial-intelligence/payment-planner', { params })
  return data
}

export async function fetchCashFlowInsights(params = {}) {
  const { data } = await apiClient.get('/financial-intelligence/cash-flow', { params })
  return data
}

export async function recordPaymentEntry(payload) {
  const { data } = await apiClient.post('/financial-intelligence/payments/record', payload)
  return data
}

export async function fetchVendorRiskSummary(params = {}) {
  const { data } = await apiClient.get('/financial-intelligence/vendor-risk', { params })
  return data
}

export async function fetchVendorRiskHistory(vendorId) {
  const { data } = await apiClient.get(`/financial-intelligence/vendor-risk/${vendorId}/history`)
  return data
}

export async function fetchActionCenter(params = {}) {
  const { data } = await apiClient.get('/action-center', { params })
  return data
}

export async function updateActionStatus(actionId, payload) {
  const { data } = await apiClient.post(`/action-center/${actionId}/status`, payload)
  return data
}

export async function fetchNotifications(params = {}) {
  const { data } = await apiClient.get('/notifications', { params })
  return data
}

export async function syncNotifications() {
  const { data } = await apiClient.post('/notifications/sync')
  return data
}

export async function fetchUnreadNotificationsCount() {
  const { data } = await apiClient.get('/notifications/unread-count')
  return data
}

export async function markNotificationRead(notificationId, isRead = true) {
  const { data } = await apiClient.post(`/notifications/${notificationId}/read`, {
    is_read: isRead,
    actor: 'demo_user',
  })
  return data
}

export async function dismissNotification(notificationId, notes = '') {
  const { data } = await apiClient.post(`/notifications/${notificationId}/dismiss`, {
    actor: 'demo_user',
    notes: notes || null,
  })
  return data
}

export async function markAllNotificationsRead() {
  const { data } = await apiClient.post('/notifications/mark-all-read', { actor: 'demo_user' })
  return data
}

export async function fetchNotificationPreferences() {
  const { data } = await apiClient.get('/notification-preferences')
  return data
}

export async function updateNotificationPreferences(payload) {
  const { data } = await apiClient.put('/notification-preferences', payload)
  return data
}

export async function fetchReport(reportType, params = {}) {
  const { data } = await apiClient.get(`/reports/${reportType}`, { params })
  return data
}

export async function downloadReport(reportType, format = 'csv', params = {}) {
  const response = await apiClient.get(`/reports/${reportType}/export`, {
    params: { ...params, format },
    responseType: 'blob',
    timeout: 60000,
  })
  return response
}

export default apiClient
