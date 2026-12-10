import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AppShell } from './components/layout/AppShell'
import { AnalyticsPage } from './pages/AnalyticsPage'
import { CommandCenter } from './pages/CommandCenter'
import { OptimizationPage } from './pages/OptimizationPage'
import { SimulationLab } from './pages/SimulationLab'

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<CommandCenter />} />
          <Route path="/lab" element={<SimulationLab />} />
          <Route path="/analytics" element={<AnalyticsPage />} />
          <Route path="/optimization" element={<OptimizationPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}

export default App
