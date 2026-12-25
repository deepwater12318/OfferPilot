/**
 * @file App.tsx
 * @description 应用根路由配置组件，统一声明各业务功能页面的前端路由映射。
 */
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { Layout } from "./Layout";
import { DashboardPage } from "../features/dashboard/DashboardPage";
import { ResumeStudioPage } from "../features/resume/ResumeStudioPage";
import { KnowledgePage } from "../features/knowledge/KnowledgePage";
import { MockInterviewPage } from "../features/mock-interview/MockInterviewPage";
import { BossDeliveryPage } from "../features/boss/BossDeliveryPage";
import { KanbanPage } from "../features/kanban/KanbanPage";
import { SettingsPage } from "../features/settings/SettingsPage";

/**
 * 根组件 App
 * 使用 BrowserRouter 管理 SPA 路由，所有页面共享 Layout 侧边栏布局壳。
 */
export function App() {
  return (
    <BrowserRouter>
      <Routes>
        {/* 所有子路由统一嵌套在侧边栏布局 Layout 内 */}
        <Route element={<Layout />}>
          {/* 首页默认展示工作台总览 */}
          <Route index element={<DashboardPage />} />
          {/* 简历精修台 */}
          <Route path="resume" element={<ResumeStudioPage />} />
          {/* 面试星级知识库 */}
          <Route path="knowledge" element={<KnowledgePage />} />
          {/* 语音模拟面试 */}
          <Route path="interview" element={<MockInterviewPage />} />
          {/* Boss直聘投递助手 */}
          <Route path="boss" element={<BossDeliveryPage />} />
          {/* 投递进度看板 */}
          <Route path="kanban" element={<KanbanPage />} />
          {/* AI 模型与本地向量设置 */}
          <Route path="settings" element={<SettingsPage />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}
