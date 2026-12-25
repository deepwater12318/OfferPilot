/**
 * @file api.ts
 * @description 全局前端 HTTP 请求封装与错误文本解析工具，统一处理 JSON 与二进制流响应。
 */

/**
 * 解析非 2xx 响应体中的错误信息
 * 优先提取 FastAPI 返回的 JSON `detail` 或 `message` 字段；若非 JSON 则回退原始文本或 HTTP 状态码。
 */
function parseResponseErrorText(text: string, status: number): string {
  if (!text) {
    return `HTTP ${status}`;
  }
  try {
    const parsed = JSON.parse(text) as { detail?: unknown; message?: unknown };
    if (typeof parsed.detail === "string" && parsed.detail.trim()) {
      return parsed.detail;
    }
    if (typeof parsed.message === "string" && parsed.message.trim()) {
      return parsed.message;
    }
  } catch {
    // 响应体不是合法 JSON，说明是纯文本错误提示，直接透传原文
  }
  return text;
}

/**
 * 将捕获的异常对象格式化为用户可读的中文错误提示
 */
export function formatErrorMessage(err: unknown): string {
  if (err instanceof Error && err.message) {
    return err.message;
  }
  return "网络或服务异常，请稍后重试";
}

/**
 * 发起 JSON 格式的后端 API 请求
 * 自动注入 `Content-Type: application/json`，并在 HTTP 状态异常时抛出解析后的 Error；204 响应返回 undefined。
 */
export async function apiJson<T>(url: string, init?: RequestInit): Promise<T> {
  const resp = await fetch(url, {
    method: init?.method ?? "GET",
    headers: { "Content-Type": "application/json", ...(init?.headers ?? {}) },
    ...init,
  });
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(parseResponseErrorText(text, resp.status));
  }
  // 204 No Content 无响应体，避免调用 resp.json() 报错
  if (resp.status === 204) {
    return undefined as T;
  }
  return (await resp.json()) as T;
}

/**
 * 发起返回二进制流（如 ZIP 备份、PDF、长图）的后端 API 请求
 */
export async function apiBlob(url: string, init?: RequestInit): Promise<Blob> {
  const resp = await fetch(url, init);
  if (!resp.ok) {
    const text = await resp.text();
    throw new Error(parseResponseErrorText(text, resp.status));
  }
  return await resp.blob();
}
