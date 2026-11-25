const DEFAULT_API_BASE = "http://127.0.0.1:8000";
const EXT_VERSION = chrome.runtime.getManifest().version;

async function getApiBase() {
  const stored = await chrome.storage.local.get(["apiBase"]);
  return (stored.apiBase || DEFAULT_API_BASE).replace(/\/+$/, "");
}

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
    // Local backend may not be running yet; sidepanel handles offline banner cleanly.
  }
}

chrome.runtime.onInstalled.addListener(() => {
  if (chrome.sidePanel?.setPanelBehavior) {
    chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
  }
  void sendHeartbeat();
});

chrome.runtime.onStartup.addListener(() => {
  if (chrome.sidePanel?.setPanelBehavior) {
    chrome.sidePanel.setPanelBehavior({ openPanelOnActionClick: true }).catch(() => {});
  }
  void sendHeartbeat();
});

setInterval(() => {
  void sendHeartbeat();
}, 45000);

chrome.runtime.onMessage.addListener((message, _sender, sendResponse) => {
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

  if (message?.type === "PING_HEARTBEAT") {
    void sendHeartbeat().then(() => sendResponse({ ok: true }));
    return true;
  }

  return false;
});
