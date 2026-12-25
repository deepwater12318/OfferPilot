/**
 * @file vite.config.ts
 * @description Vite 构建与 Vitest 单测配置文件，配置本地开发服务器、后端 API 代理与 jsdom 测试环境。
 */
import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";

export default defineConfig({
  plugins: [react()],
  server: {
    // 仅监听本地回环地址，防止局域网暴露
    host: "127.0.0.1",
    port: 5173,
    // 将所有 /api 请求代理至本地 FastAPI 后端服务
    proxy: {
      "/api": "http://127.0.0.1:8000",
    },
  },
  test: {
    // 使用 jsdom 模拟浏览器 DOM 环境执行组件单测
    environment: "jsdom",
    globals: true,
    setupFiles: "./src/test/setup.ts",
  },
});
