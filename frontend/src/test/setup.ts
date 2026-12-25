/**
 * Vitest 全局测试环境初始化：挂载 @testing-library/jest-dom 断言扩展，并在每个用例结束后自动清理 DOM 与还原全局 Mock/Stub，防止用例间状态串扰。
 */
import "@testing-library/jest-dom/vitest";
import { afterEach, vi } from "vitest";
import { cleanup } from "@testing-library/react";

// 每条测试执行完毕后卸载渲染树并重置所有 vi.stubGlobal / spy
afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});
