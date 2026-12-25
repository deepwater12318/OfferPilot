// 后台 Service Worker：负责维持与本地后端的 45 秒心跳上报、侧边栏行为注册，以及简历 PNG 图片的跨域代理拉取与 Base64 桥接
const DEFAULT_API_BASE = "http://127.0.0.1:8000";
const EXT_VERSION = chrome.runtime.getManifest().version;

/**
 * 读取本地存储的后端 API 基础地址，去除末尾多余斜杠
 */
async function getApiBase() {
  const stored = await chrome.storage.local.get(["apiBase"]);
  return (stored.apiBase || DEFAULT_API_BASE).replace(/\/+$/, "");
}

/**
 * 向本地后端发送心跳（含扩展版本与当前焦点标签页 URL），用于前端状态指示
 */
async function sendHeartbeat() {
  try {
    const apiBase = await getApiBase();
    const tabs = await chrome.tabs.query({ active: true, lastFocusedWindow: true });
    const activeUrl = tabs[0]?.url || "";
    await fetch(`${apiBase}/api/boss/heartbeat`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        extension_version: EXT_VERSION,
        active_url: activeUrl,
        status: "ready",
      }),
    });
  } catch {
    // 本地后端可能尚未启动；侧边栏会通过离线横幅独立处理断连提示
  }
}

// 扩展安装或更新时：配置点击扩展图标直接打开侧边栏，并立即触发一次心跳
chrome.runtime.onInstalled.addListener(() => {
  if (chrome.sidePanel?.setPanelBehavior) {
    chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
  }
  void sendHeartbeat();
});

// 浏览器启动时：同样确保侧边栏交互行为已启用，并触发一次心跳
chrome.runtime.onStartup.addListener(() => {
  if (chrome.sidePanel?.setPanelBehavior) {
    chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
  }
  void sendHeartbeat();
});

// 每 45 秒定时发送一次心跳，同步扩展在线状态与当前页面上下文
setInterval(() => {
  void sendHeartbeat();
}, 45000);

// 统一消息桥接入口：处理来自 Side Panel 或 Content Script 的跨域资源请求与主动保活探测
chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
  // 简历 PNG 长图桥接：由后台代为请求本地后端接口（绕过页面 CSP/CORS 限制），分块转为 Base64 回传给页面脚本构造 File 上传
  if (message?.type === "FETCH_RESUME_PNG") {
    (async () => {
      try {
        const apiBase = await getApiBase();
        const resp = await fetch(`${apiBase}/api/resume/versions/${message.versionId}/download/png`);
        if (!resp.ok) {
          sendResponse({ ok: false, error: `HTTP ${resp.status}` });
          return;
        }
        const buf = await resp.arrayBuffer();
        const bytes = new Uint8Array(buf);
        // 分块转字符，避免大文件使用展开运算符导致调用栈溢出
        const chunkSize = 8192;
        const chunks = [];
        for (let i = 0; i < bytes.byteLength; i += chunkSize) {
          chunks.push(String.fromCharCode(...bytes.subarray(i, i + chunkSize)));
        }
        const binary = chunks.join("");
        sendResponse({
          ok: true,
          base64: btoa(binary),
          filename: message.filename || "resume.png",
        });
      } catch (err) {
        sendResponse({ ok: false, error: String(err) });
      }
    })();
    return true;
  }

  // 来自 Side Panel 的心跳保活/唤醒指令，防止 MV3 Service Worker 休眠后状态失步
  if (message?.type === "PING_HEARTBEAT") {
    void sendHeartbeat().then(() => sendResponse({ ok: true }));
    return true;
  }

  return false;
});
