import { BrowserRouter, Navigate, Route, Routes } from 'react-router-dom'
import { AppShell } from './components/layout/AppShell'
import { AnalyticsPage } from './pages/AnalyticsPage'
import { CommandCenterPage } from './pages/CommandCenterPage'
import { OptimizationPage } from './pages/OptimizationPage'
import { SimulationLabPage } from './pages/SimulationLabPage'

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<CommandCenterPage />} />
          <Route path="/lab" element={<SimulationLabPage />} />
          <Route path="/analytics" element={<AnalyticsPage />} />
          <Route path="/optimization" element={<OptimizationPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  )
}

export default App
