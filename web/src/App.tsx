import React from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { useAuth } from "./auth";
import { Layout } from "./components/Layout";
import { ToastProvider } from "./components/ui";
import { LoginPage, SetupPage } from "./pages/Auth";
import { OverviewPage } from "./pages/Overview";
import { ProjectsPage } from "./pages/Projects";
import { QuickstartPage } from "./pages/Quickstart";
import { ProjectBuilderPage } from "./pages/ProjectBuilder";
import { ProjectDetailPage } from "./pages/ProjectDetail";
import { ExperimentsPage } from "./pages/Experiments";
import { GraphPage } from "./pages/Graph";
import { AgentCenterPage } from "./pages/AgentCenter";
import { ResourcesPage } from "./pages/Resources";
import { MemoryPage } from "./pages/Memory";
import { SettingsPage } from "./pages/Settings";

function Splash() {
  return (
    <div className="splash">
      <div className="brand-mark large"><span>A</span><em>R</em></div>
      <div className="splash-text">自动研究实验室</div>
      <div className="splash-bar"><span /></div>
    </div>
  );
}

export default function App() {
  const { loading, auth } = useAuth();
  if (loading) return <Splash />;

  if (!auth?.authenticated) {
    return auth?.needs_setup ? <SetupPage /> : <LoginPage />;
  }

  return (
    <ToastProvider>
      <Routes>
        <Route element={<Layout />}>
          <Route path="/" element={<OverviewPage />} />
          <Route path="/quickstart" element={<QuickstartPage />} />
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/projects/new" element={<ProjectBuilderPage />} />
          <Route path="/projects/new/:id" element={<ProjectBuilderPage />} />
          <Route path="/projects/:id" element={<ProjectDetailPage />} />
          <Route path="/experiments" element={<ExperimentsPage />} />
          <Route path="/graph" element={<GraphPage />} />
          <Route path="/agents" element={<AgentCenterPage />} />
          <Route path="/memory" element={<MemoryPage />} />
          <Route path="/resources" element={<ResourcesPage />} />
          <Route path="/settings" element={<SettingsPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </ToastProvider>
  );
}
