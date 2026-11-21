import { useCallback, useEffect, useState } from "react";
import { apiBlob, apiJson, formatErrorMessage } from "../../shared/api";
import type { AIConfig, AITestResult, SystemHealth } from "../../shared/types";

const PRESETS = [
  { id: "deepseek", label: "DeepSeek", base_url: "https://api.deepseek.com/v1", primary: "deepseek-chat", fast: "deepseek-chat" },
  { id: "qwen", label: "阿里云百炼 Qwen", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", primary: "qwen-max", fast: "qwen-turbo" },
  { id: "zhipu", label: "智谱 GLM", base_url: "https://open.bigmodel.cn/api/paas/v4", primary: "glm-4-plus", fast: "glm-4-flash" },
  { id: "openai", label: "OpenAI / 中转站", base_url: "https://api.openai.com/v1", primary: "gpt-4o", fast: "gpt-4o-mini" },
  { id: "ollama", label: "Ollama 本地离线", base_url: "http://127.0.0.1:11434/v1", primary: "qwen2.5:14b", fast: "qwen2.5:7b" },
];

export function SettingsPage() {
  const [cfg, setCfg] = useState<AIConfig | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [embeddingApiKeyInput, setEmbeddingApiKeyInput] = useState("");
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [loadError, setLoadError] = useState("");
  const [healthError, setHealthError] = useState("");
  const [actionError, setActionError] = useState("");
  const [testMsg, setTestMsg] = useState("");
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [backingUp, setBackingUp] = useState(false);

  const loadSettings = useCallback(async () => {
    setLoadError("");
    setHealthError("");
    const [configResult, healthResult] = await Promise.allSettled([
      apiJson<AIConfig>("/api/core/ai-config"),
      apiJson<SystemHealth>("/api/core/health"),
    ]);

    if (configResult.status === "fulfilled") {
      setCfg(configResult.value);
    } else {
      setLoadError(`加载本地配置失败：${formatErrorMessage(configResult.reason)}`);
    }

    if (healthResult.status === "fulfilled") {
      setHealth(healthResult.value);
    } else {
      setHealthError(`加载系统体检失败：${formatErrorMessage(healthResult.reason)}`);
    }
  }, []);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  if (!cfg) {
    if (loadError) {
      return (
        <div className="p-6">
          <div className="rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-700 space-y-3">
            <div className="font-semibold">{loadError}</div>
            <button
              type="button"
              onClick={() => void loadSettings()}
              className="rounded-lg border border-red-300 bg-white px-3 py-1.5 text-xs font-semibold text-red-700 hover:bg-red-100"
            >
              重新加载
            </button>
          </div>
        </div>
      );
    }
    return <div className="p-8 text-sm text-slate-500">正在加载本地配置...</div>;
  }

  async function handleSave() {
    if (!cfg) return;
    setSaving(true);
    setActionError("");
    setTestMsg("");
    try {
      const updated = await apiJson<AIConfig>("/api/core/ai-config", {
        method: "PUT",
        body: JSON.stringify({
          preset_name: cfg.preset_name,
          base_url: cfg.base_url,
          api_key: apiKeyInput.trim() || undefined,
          primary_model: cfg.primary_model,
          fast_model: cfg.fast_model,
          embedding_mode: cfg.embedding_mode,
          embedding_model: cfg.embedding_model,
          embedding_base_url: cfg.embedding_base_url,
          embedding_api_key: embeddingApiKeyInput.trim() || undefined,
          stt_provider: cfg.stt_provider,
          tts_provider: cfg.tts_provider,
          tts_voice: cfg.tts_voice,
        }),
      });
      setCfg(updated);
      setApiKeyInput("");
      setEmbeddingApiKeyInput("");
      setTestMsg("配置已保存到本地加密库");
    } catch (err) {
      setActionError(`保存配置失败：${formatErrorMessage(err)}`);
    } finally {
      setSaving(false);
    }
  }

  async function handleTest() {
    setTesting(true);
    setActionError("");
    setTestMsg("正在测试连通性...");
    try {
      const res = await apiJson<AITestResult>("/api/core/ai-config/test", {
        method: "POST",
      });
      setTestMsg(res.ok ? `✓ 连接成功（延迟 ${res.latency_ms}ms）` : `✕ 连接失败：${res.message}`);
    } catch (err) {
      setTestMsg("");
      setActionError(`测试连通性失败：${formatErrorMessage(err)}`);
    } finally {
      setTesting(false);
    }
  }

  async function handleBackup() {
    setBackingUp(true);
    setActionError("");
    try {
      const blob = await apiBlob("/api/core/backup", { method: "POST" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = "offerpilot-data-backup.zip";
      a.click();
      URL.revokeObjectURL(url);
      setTestMsg("数据备份压缩包已生成并开始下载");
    } catch (err) {
      setActionError(`备份下载失败：${formatErrorMessage(err)}`);
    } finally {
      setBackingUp(false);
    }
  }

  return (
    <div className="p-6 space-y-6">
      <div className="flex items-center justify-between">
        <h1 className="text-xl font-bold">AI 模型路由、本地向量库与系统体检</h1>
        <div className="flex gap-3">
          <button
            type="button"
            onClick={() => void handleBackup()}
            disabled={backingUp}
            className="rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-60"
          >
            {backingUp ? "打包中..." : "一键备份 data/"}
          </button>
          <button
            type="button"
            onClick={() => void handleSave()}
            disabled={saving}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700 disabled:opacity-60"
          >
            {saving ? "保存中..." : "保存配置"}
          </button>
        </div>
      </div>

      {actionError && (
        <div className="rounded-lg border border-red-200 bg-red-50 px-4 py-3 text-sm font-medium text-red-700">
          {actionError}
        </div>
      )}

      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <div className="flex items-center justify-between">
            <h2 className="text-base font-bold">1. 大语言模型（OpenAI 兼容双模型分流）</h2>
            <button
              type="button"
              onClick={() => void handleTest()}
              disabled={testing}
              className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700 disabled:opacity-60"
            >
              {testing ? "测试中..." : "测试连通性"}
            </button>
          </div>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() =>
                  setCfg({ ...cfg, preset_name: p.id, base_url: p.base_url, primary_model: p.primary, fast_model: p.fast })
                }
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold ${
                  cfg.preset_name === p.id
                    ? "border-indigo-500 bg-indigo-50 text-indigo-700"
                    : "border-slate-200 bg-slate-50 text-slate-600"
                }`}
              >
                {p.label}
              </button>
            ))}
          </div>
          <div className="space-y-3">
            <label className="block text-xs font-semibold text-slate-600">
              Base URL
              <input
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={cfg.base_url}
                onChange={(e) => setCfg({ ...cfg, base_url: e.target.value })}
              />
            </label>
            <label className="block text-xs font-semibold text-slate-600">
              API Key（当前：{cfg.has_api_key ? cfg.api_key_masked : "未配置"}）
              <input
                type="password"
                placeholder="输入新的 API Key（留空则保留现有密钥）"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
              />
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className="block text-xs font-semibold text-slate-600">
                主力强模型（精修 / 面试深挖）
                <input
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  value={cfg.primary_model}
                  onChange={(e) => setCfg({ ...cfg, primary_model: e.target.value })}
                />
              </label>
              <label className="block text-xs font-semibold text-slate-600">
                轻量快模型（JD 打分 / 招呼语）
                <input
                  className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  value={cfg.fast_model}
                  onChange={(e) => setCfg({ ...cfg, fast_model: e.target.value })}
                />
              </label>
            </div>
            {testMsg && <div className="text-xs font-semibold text-indigo-700">{testMsg}</div>}
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <h2 className="text-base font-bold">2. 本地依赖与数据目录健康检查</h2>
          {healthError ? (
            <div className="rounded-lg border border-amber-200 bg-amber-50 px-3.5 py-2.5 text-xs text-amber-800">
              {healthError}
            </div>
          ) : (
            <div className="space-y-2.5">
              {(health?.checks ?? []).map((item) => (
                <div key={item.name} className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3.5 py-2.5">
                  <div>
                    <div className="text-sm font-semibold">{item.label}</div>
                    <div className="text-xs text-slate-500">{item.detail}</div>
                  </div>
                  <span
                    className={`rounded-full px-2.5 py-0.5 text-xs font-bold ${
                      item.status === "ok"
                        ? "bg-emerald-100 text-emerald-700"
                        : item.status === "warn"
                          ? "bg-amber-100 text-amber-700"
                          : "bg-red-100 text-red-700"
                    }`}
                  >
                    {item.status === "ok" ? "正常" : item.status === "warn" ? "提示" : "异常"}
                  </span>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <h2 className="text-base font-bold">3. Embedding 向量检索配置</h2>
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-xs font-semibold text-slate-600">
              向量模式
              <select
                aria-label="向量模式"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                value={cfg.embedding_mode}
                onChange={(e) => setCfg({ ...cfg, embedding_mode: e.target.value as "local" | "api" })}
              >
                <option value="local">本地离线向量（local）</option>
                <option value="api">远程 API 向量（api）</option>
              </select>
            </label>
            <label className="block text-xs font-semibold text-slate-600">
              Embedding 模型
              <input
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={cfg.embedding_model}
                onChange={(e) => setCfg({ ...cfg, embedding_model: e.target.value })}
              />
            </label>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-xs font-semibold text-slate-600">
              Embedding Base URL（API 模式可选）
              <input
                placeholder="如 https://api.openai.com/v1"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={cfg.embedding_base_url}
                onChange={(e) => setCfg({ ...cfg, embedding_base_url: e.target.value })}
              />
            </label>
            <label className="block text-xs font-semibold text-slate-600">
              Embedding API Key（当前：{cfg.has_embedding_api_key ? "已配置" : "未配置"}）
              <input
                type="password"
                placeholder="留空则保留现有或复用主模型密钥"
                className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={embeddingApiKeyInput}
                onChange={(e) => setEmbeddingApiKeyInput(e.target.value)}
              />
            </label>
          </div>
        </section>

        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <h2 className="text-base font-bold">4. 模拟面试语音配置（STT / TTS）</h2>
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-xs font-semibold text-slate-600">
              语音识别（STT）
              <select
                aria-label="语音识别（STT）"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                value={cfg.stt_provider}
                onChange={(e) => setCfg({ ...cfg, stt_provider: e.target.value as "web_speech" | "whisper_api" })}
              >
                <option value="web_speech">浏览器 Web Speech API</option>
                <option value="whisper_api">Whisper API</option>
              </select>
            </label>
            <label className="block text-xs font-semibold text-slate-600">
              语音合成（TTS）
              <select
                aria-label="语音合成（TTS）"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                value={cfg.tts_provider}
                onChange={(e) => setCfg({ ...cfg, tts_provider: e.target.value as "edge_tts" | "openai_tts" })}
              >
                <option value="edge_tts">Edge-TTS 中文免费语音</option>
                <option value="openai_tts">OpenAI TTS</option>
              </select>
            </label>
          </div>
          <label className="block text-xs font-semibold text-slate-600">
            TTS 音色名称
            <input
              className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
              value={cfg.tts_voice}
              onChange={(e) => setCfg({ ...cfg, tts_voice: e.target.value })}
            />
          </label>
        </section>
      </div>
    </div>
  );
}
