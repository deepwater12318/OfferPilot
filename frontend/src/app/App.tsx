import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { ResumeStudioPage } from "../features/resume/ResumeStudioPage";
import { BossDeliveryPage } from "../features/boss/BossDeliveryPage";
import { KanbanPage } from "../features/kanban/KanbanPage";
import { SettingsPage } from "../features/settings/SettingsPage";

function UpcomingPhase({ title, phase }: { title: string; phase: string }) {
  return (
    <div className="flex h-full items-center justify-center p-8">
      <div className="max-w-md rounded-xl border border-slate-200 bg-white p-6 text-center space-y-2">
        <span className="rounded-full bg-indigo-50 px-3 py-1 text-xs font-bold text-indigo-700">{phase}</span>
        <h2 className="text-lg font-bold">{title}</h2>
        <p className="text-sm text-slate-500">该模块将在下一实施周期按蓝图规格独立交付。</p>
      </div>
    </div>
  );
}

export function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<DashboardPage />} />
          <Route path="resume" element={<ResumeStudioPage />} />
          <Route path="knowledge" element={<UpcomingPhase title="面试星级知识库 & RAG 问答" phase="Phase 2" />} />
          <Route path="interview" element={<UpcomingPhase title="语音模拟面试与复盘" phase="Phase 2" />} />
          <Route path="boss" element={<BossDeliveryPage />} />
          <Route path="kanban" element={<KanbanPage />} />
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
