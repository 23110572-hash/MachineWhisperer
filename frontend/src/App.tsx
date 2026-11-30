import { Navigate, Route, Routes } from 'react-router-dom'
import Sidebar from './components/Sidebar'
import ConnectionBanner from './components/ConnectionBanner'
import SimulationPage from './pages/SimulationPage'
import DashboardPage from './pages/DashboardPage'
import CasesPage from './pages/CasesPage'
import AssistantPage from './pages/AssistantPage'
import MessagesPage from './pages/MessagesPage'
import SettingsPage from './pages/SettingsPage'

export default function App() {
  return (
    <div className="shell">
      <Sidebar />
      <main className="page-area">
        <ConnectionBanner />
        <Routes>
          <Route path="/" element={<Navigate to="/simulation" replace />} />
          <Route path="/simulation" element={<SimulationPage />} />
          <Route path="/dashboard" element={<DashboardPage />} />
          <Route path="/cases" element={<CasesPage />} />
          <Route path="/cases/:caseId" element={<CasesPage />} />
          <Route path="/assistant" element={<AssistantPage />} />
          <Route path="/messages" element={<MessagesPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/simulation" replace />} />
        </Routes>
      </main>
    </div>
  )
}
