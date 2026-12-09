import { useEffect, useState } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { fetchHealth } from './api/client'
import ProtectedRoute from './components/auth/ProtectedRoute'
import AppShell from './components/layout/AppShell'
import { ToastProvider } from './components/ui'
import { AuthProvider } from './context/AuthContext'
import { WorkspaceProvider } from './context/WorkspaceContext'
import AcceptInvitationPage from './pages/AcceptInvitationPage'
import ActionCenterPage from './pages/ActionCenterPage'
import DashboardPage from './pages/DashboardPage'
import FinancialIntelligencePage from './pages/FinancialIntelligencePage'
import ForgotPasswordPage from './pages/ForgotPasswordPage'
import InvestigationsPage from './pages/InvestigationsPage'
import InvoicesPage from './pages/InvoicesPage'
import LoginPage from './pages/LoginPage'
import PurchaseOrdersPage from './pages/PurchaseOrdersPage'
import ReconciliationPage from './pages/ReconciliationPage'
import ReportsPage from './pages/ReportsPage'
import ResetPasswordPage from './pages/ResetPasswordPage'
import SemanticSearchPage from './pages/SemanticSearchPage'
import SignupPage from './pages/SignupPage'
import TeamManagementPage from './pages/TeamManagementPage'
import VendorsPage from './pages/VendorsPage'
import VerifyEmailPage from './pages/VerifyEmailPage'

export default function App() {
  const [health, setHealth] = useState(null)

  useEffect(() => {
    fetchHealth()
      .then(setHealth)
      .catch(() => setHealth({ status: 'degraded', database: 'disconnected' }))
  }, [])

  return (
    <AuthProvider>
      <WorkspaceProvider>
        <ToastProvider>
          <BrowserRouter>
          <Routes>
            <Route path="/login" element={<LoginPage />} />
            <Route path="/signup" element={<SignupPage />} />
            <Route path="/forgot-password" element={<ForgotPasswordPage />} />
            <Route path="/reset-password" element={<ResetPasswordPage />} />
            <Route path="/verify-email" element={<VerifyEmailPage />} />
            <Route
              path="/*"
              element={
                <ProtectedRoute>
                  <AppShell health={health}>
                    <Routes>
                      <Route path="/" element={<DashboardPage health={health} />} />
                      <Route path="/financial-intelligence" element={<FinancialIntelligencePage />} />
                      <Route path="/action-center" element={<ActionCenterPage />} />
                      <Route path="/invoices" element={<InvoicesPage />} />
                      <Route path="/purchase-orders" element={<PurchaseOrdersPage />} />
                      <Route path="/reconciliation" element={<ReconciliationPage />} />
                      <Route path="/semantic-search" element={<SemanticSearchPage />} />
                      <Route path="/vendors" element={<VendorsPage />} />
                      <Route path="/team" element={<TeamManagementPage />} />
                      <Route path="/invitations/accept" element={<AcceptInvitationPage />} />
                      <Route path="/approvals" element={<InvestigationsPage />} />
                      <Route path="/reports" element={<ReportsPage />} />
                  </Routes>
                </AppShell>
              </ProtectedRoute>
            }
          />
        </Routes>
      </BrowserRouter>
        </ToastProvider>
      </WorkspaceProvider>
    </AuthProvider>
  )
}
