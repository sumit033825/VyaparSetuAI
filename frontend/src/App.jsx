import { useEffect, useState } from 'react'
import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { fetchHealth } from './api/client'
import AppShell from './components/layout/AppShell'
import ActionCenterPage from './pages/ActionCenterPage'
import DashboardPage from './pages/DashboardPage'
import FinancialIntelligencePage from './pages/FinancialIntelligencePage'
import InvestigationsPage from './pages/InvestigationsPage'
import InvoicesPage from './pages/InvoicesPage'
import PlaceholderPage from './pages/PlaceholderPage'
import PurchaseOrdersPage from './pages/PurchaseOrdersPage'
import ReconciliationPage from './pages/ReconciliationPage'
import SemanticSearchPage from './pages/SemanticSearchPage'
import VendorsPage from './pages/VendorsPage'

export default function App() {
  const [health, setHealth] = useState(null)

  useEffect(() => {
    fetchHealth()
      .then(setHealth)
      .catch(() => setHealth({ status: 'degraded', database: 'disconnected' }))
  }, [])

  return (
    <BrowserRouter>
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
          <Route path="/approvals" element={<InvestigationsPage />} />
          <Route
            path="/reports"
            element={
              <PlaceholderPage
                title="Reconciliation Reports"
                phase="Phase 5"
                description="Exportable reconciliation summaries and audit trail reports will be implemented in Phase 5."
              />
            }
          />
        </Routes>
      </AppShell>
    </BrowserRouter>
  )
}
