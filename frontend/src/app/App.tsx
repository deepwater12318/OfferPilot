import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { ResumeStudioPage } from "../features/resume/ResumeStudioPage";
import { KnowledgePage } from "../features/knowledge/KnowledgePage";
import { MockInterviewPage } from "../features/mock-interview/MockInterviewPage";
import { BossDeliveryPage } from "../features/boss/BossDeliveryPage";
import { KanbanPage } from "../features/kanban/KanbanPage";
import { SettingsPage } from "../features/settings/SettingsPage";

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<DashboardPage />} />
          <Route path="resume" element={<ResumeStudioPage />} />
          <Route path="knowledge" element={<KnowledgePage />} />
          <Route path="interview" element={<MockInterviewPage />} />
          <Route path="boss" element={<BossDeliveryPage />} />
          <Route path="kanban" element={<KanbanPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
