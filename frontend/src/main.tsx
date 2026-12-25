/**
 * @file main.tsx
 * @description 前端应用入口文件，负责挂载 React 根节点并引入全局样式。
 */
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./app/App";
import "./index.css";

// 获取 index.html 中的 #root 容器并启用 StrictMode 严格模式渲染主应用
createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>
);
