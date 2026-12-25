/**
 * @file Layout.tsx
 * @description 全局应用外壳布局组件，提供左侧固定导航栏与右侧自适应内容区。
 */
import { NavLink, Outlet } from "react-router-dom";
import {
  LayoutDashboard,
  FileEdit,
  BookOpen,
  Mic,
  Send,
  Kanban,
  Settings,
} from "lucide-react";

/** 左侧主导航菜单项配置，按求职工作流顺序排列 */
const NAV_ITEMS: Array<{ to: string; label: string; icon: typeof LayoutDashboard; badge?: string }> = [
  { to: "/", label: "工作台总览", icon: LayoutDashboard },
  { to: "/resume", label: "简历精修台", icon: FileEdit },
  { to: "/knowledge", label: "面试星级知识库", icon: BookOpen },
  { to: "/interview", label: "语音模拟面试", icon: Mic },
  { to: "/boss", label: "Boss直聘投递", icon: Send },
  { to: "/kanban", label: "投递进度看板", icon: Kanban },
];

/**
 * 全局页面布局组件
 * 左侧固定宽度为 14rem（w-56）的导航栏，右侧通过 Outlet 渲染当前激活的子页面。
 */
export function Layout() {
  return (
    <div className="flex h-screen w-screen overflow-hidden bg-slate-50 text-slate-900">
      {/* 左侧导航栏 */}
      <aside className="flex w-56 shrink-0 flex-col border-r border-slate-200 bg-white px-3 py-5">
        {/* 品牌 Logo 与名称区 */}
        <div className="mb-3 flex items-center gap-2.5 px-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-sm font-extrabold text-white">
            OP
          </div>
          <div>
            <div className="text-sm font-bold leading-tight">OfferPilot</div>
            <div className="text-[11px] text-slate-500">个人求职工作台</div>
          </div>
        </div>
        {/* 本地服务状态徽章 */}
        <div className="mx-2 mb-4 inline-flex w-fit items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold text-emerald-700">
          <span className="h-2 w-2 rounded-full bg-emerald-500" />
          本地服务运行中
        </div>
        {/* 主功能导航列表 */}
        <nav className="flex flex-1 flex-col gap-1">
          {NAV_ITEMS.map(({ to, label, icon: Icon, badge }) => (
            <NavLink
              key={to}
              to={to}
              end={to === "/"}
              className={({ isActive }) =>
                `flex items-center justify-between rounded-lg px-3 py-2.5 text-sm font-medium transition ${
                  isActive
                    ? "bg-indigo-50 font-semibold text-indigo-700"
                    : "text-slate-600 hover:bg-slate-100"
                }`
              }
            >
              <span className="flex items-center gap-2.5">
                <Icon className="h-4 w-4" />
                {label}
              </span>
              {badge && (
                <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-500">
                  {badge}
                </span>
              )}
            </NavLink>
          ))}
        </nav>
        {/* 底部系统设置入口 */}
        <div className="border-t border-slate-100 pt-3">
          <NavLink
            to="/settings"
            className={({ isActive }) =>
              `flex items-center gap-2.5 rounded-lg px-3 py-2.5 text-sm font-medium ${
                isActive ? "bg-indigo-50 font-semibold text-indigo-700" : "text-slate-600 hover:bg-slate-100"
              }`
            }
          >
            <Settings className="h-4 w-4" />
            AI 模型与向量设置
          </NavLink>
        </div>
      </aside>
      {/* 右侧主内容滚动区域 */}
      <main className="flex min-w-0 flex-1 flex-col overflow-auto">
        <Outlet />
      </main>
    </div>
  );
}
