import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiBlob, apiJson, formatErrorMessage } from "../../shared/api";
import type { AIConfig, AIModelsResult, AITestResult, SystemHealth } from "../../shared/types";

const PRESETS = [
  { id: "deepseek", label: "DeepSeek", base_url: "https://api.deepseek.com/v1", primary: "deepseek-chat", fast: "deepseek-chat" },
  { id: "qwen", label: "阿里云百炼 Qwen", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", primary: "qwen-max", fast: "qwen-turbo" },
  { id: "zhipu", label: "智谱 GLM", base_url: "https://open.bigmodel.cn/api/paas/v4", primary: "glm-4-plus", fast: "glm-4-flash" },
  { id: "openai", label: "OpenAI / 中转站", base_url: "https://api.openai.com/v1", primary: "gpt-4o", fast: "gpt-4o-mini" },
  { id: "ollama", label: "Ollama 本地离线", base_url: "http://127.0.0.1:11434/v1", primary: "qwen2.5:14b", fast: "qwen2.5:7b" },
];

function pickRecommendedModels(models: string[]): { primary: string; fast: string } {
  if (models.length === 0) {
    return { primary: "", fast: "" };
  }
  const isAuxModel = (m: string) =>
    /embedding|embed|rerank|whisper|tts|audio|dall-e|image|moderation|realtime|transcribe/i.test(m);
  const chatCandidates = models.filter((m) => !isAuxModel(m));
  const pool = chatCandidates.length > 0 ? chatCandidates : models;

  const isFastModel = (m: string) =>
    /mini|flash|turbo|haiku|fast|lite|nano|small|7b|8b/i.test(m);
  const isStrongModel = (m: string) =>
    !isFastModel(m) &&
    /sonnet|opus|gpt-4o|gpt-4\.1|gpt-5|deepseek-r1|deepseek-v3|deepseek-reasoner|deepseek-chat|qwen-max|qwen3|glm-4-plus|gemini-2\.5-pro|gemini-2|pro|o3|o1/i.test(
      m
    );

  const primary =
    pool.find((m) => isStrongModel(m)) ??
    pool.find((m) => !isFastModel(m)) ??
    pool[0];
  const fast =
    pool.find((m) => isFastModel(m)) ??
    pool.find((m) => m !== primary) ??
    primary;
  return { primary, fast };
}

export function SettingsPage() {
  const [cfg, setCfg] = useState<AIConfig | null>(null);
  const [savedCfg, setSavedCfg] = useState<AIConfig | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [embeddingApiKeyInput, setEmbeddingApiKeyInput] = useState("");
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [loadError, setLoadError] = useState("");
  const [healthError, setHealthError] = useState("");
  const [actionError, setActionError] = useState("");
  const [testMsg, setTestMsg] = useState("");
  const [testOk, setTestOk] = useState<boolean | null>(null);
  const [showUnsavedSaveHint, setShowUnsavedSaveHint] = useState(false);
  const [availableModels, setAvailableModels] = useState<string[]>([]);
  const [modelFilter, setModelFilter] = useState("");
  const [loadingModels, setLoadingModels] = useState(false);
  const [modelsFeedback, setModelsFeedback] = useState<{ ok: boolean; message: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [backingUp, setBackingUp] = useState(false);

  const lastAutoFetchKeyRef = useRef("");
  const modelsReqSeqRef = useRef(0);

  const loadSettings = useCallback(async () => {
    setLoadError("");
    setHealthError("");
    const [configResult, healthResult] = await Promise.allSettled([
      apiJson<AIConfig>("/api/core/ai-config"),
      apiJson<SystemHealth>("/api/core/health"),
    ]);

    if (configResult.status === "fulfilled") {
      setCfg(configResult.value);
      setSavedCfg(configResult.value);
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

  const recommendedModels = useMemo(
    () => pickRecommendedModels(availableModels),
    [availableModels]
  );

  const filteredModels = useMemo(() => {
    const q = modelFilter.trim().toLowerCase();
    if (!q) return availableModels;
    return availableModels.filter((m) => m.toLowerCase().includes(q));
  }, [availableModels, modelFilter]);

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

  const primaryTrimmed = cfg.primary_model.trim();
  const fastTrimmed = cfg.fast_model.trim();
  const primaryInList = availableModels.includes(primaryTrimmed);
  const fastInList = availableModels.includes(fastTrimmed);
  const primaryMissing = availableModels.length > 0 && (!primaryTrimmed || !primaryInList);
  const fastMissing = availableModels.length > 0 && (!fastTrimmed || !fastInList);

  const primarySelectOptions =
    primaryInList && !filteredModels.includes(primaryTrimmed)
      ? [primaryTrimmed, ...filteredModels]
      : filteredModels;
  const fastSelectOptions =
    fastInList && !filteredModels.includes(fastTrimmed)
      ? [fastTrimmed, ...filteredModels]
      : filteredModels;

  async function handleFetchModels(overrideBaseUrl?: string, overrideApiKey?: string) {
    if (!cfg) return;
    const baseUrl = (overrideBaseUrl ?? cfg.base_url).trim();
    const apiKey = (overrideApiKey ?? apiKeyInput).trim();
    if (!baseUrl) {
      setModelsFeedback({ ok: false, message: "请先填写 Base URL 后再获取可用模型" });
      return;
    }

    if (apiKey) {
      lastAutoFetchKeyRef.current = `${baseUrl}::${apiKey}`;
    }

    const reqId = ++modelsReqSeqRef.current;
    setLoadingModels(true);
    setModelsFeedback(null);
    try {
      const res = await apiJson<AIModelsResult>("/api/core/ai-config/models", {
        method: "POST",
        body: JSON.stringify({
          base_url: baseUrl,
          api_key: apiKey || undefined,
        }),
      });
      if (reqId !== modelsReqSeqRef.current) return;
      if (res.ok && res.models.length > 0) {
        setAvailableModels(res.models);
        setModelFilter("");
        setModelsFeedback({
          ok: true,
          message: res.message || `成功获取 ${res.models.length} 个可用模型`,
        });
      } else {
        setAvailableModels([]);
        setModelsFeedback({
          ok: false,
          message: res.message || "未获取到可用模型，请检查中转站地址与 API Key",
        });
      }
    } catch (err) {
      if (reqId !== modelsReqSeqRef.current) return;
      setAvailableModels([]);
      setModelsFeedback({
        ok: false,
        message: `获取模型列表失败：${formatErrorMessage(err)}`,
      });
    } finally {
      if (reqId === modelsReqSeqRef.current) {
        setLoadingModels(false);
      }
    }
  }

  function handleApiKeyBlur() {
    if (!cfg) return;
    const baseUrl = cfg.base_url.trim();
    const key = apiKeyInput.trim();
    if (!baseUrl || !key) return;
    const signature = `${baseUrl}::${key}`;
    if (lastAutoFetchKeyRef.current === signature) return;
    lastAutoFetchKeyRef.current = signature;
    void handleFetchModels(baseUrl, key);
  }

  async function handleSave() {
    if (!cfg) return;
    setSaving(true);
    setActionError("");
    setTestMsg("");
    setTestOk(null);
    setShowUnsavedSaveHint(false);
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
      setSavedCfg(updated);
      setApiKeyInput("");
      setEmbeddingApiKeyInput("");
      lastAutoFetchKeyRef.current = "";
      setTestOk(true);
      setTestMsg("配置已保存到本地加密库");
    } catch (err) {
      setActionError(`保存配置失败：${formatErrorMessage(err)}`);
    } finally {
      setSaving(false);
    }
  }

  async function handleTest() {
    if (!cfg) return;
    setTesting(true);
    setActionError("");
    setShowUnsavedSaveHint(false);
    setTestOk(null);
    setTestMsg("正在测试连通性...");

    const hasUnsavedChanges =
      Boolean(apiKeyInput.trim()) ||
      (savedCfg !== null &&
        (cfg.base_url.trim() !== savedCfg.base_url.trim() ||
          cfg.primary_model.trim() !== savedCfg.primary_model.trim() ||
          cfg.fast_model.trim() !== savedCfg.fast_model.trim()));

    try {
      const res = await apiJson<AITestResult>("/api/core/ai-config/test", {
        method: "POST",
        body: JSON.stringify({
          base_url: cfg.base_url.trim() || undefined,
          api_key: apiKeyInput.trim() || undefined,
          primary_model: cfg.primary_model.trim() || undefined,
          fast_model: cfg.fast_model.trim() || undefined,
        }),
      });
      setTestOk(res.ok);
      if (res.ok) {
        const modelSuffix = res.model ? ` · 模型：${res.model}` : "";
        setTestMsg(`✓ 连接成功（延迟 ${res.latency_ms}ms）${modelSuffix}`);
        setShowUnsavedSaveHint(hasUnsavedChanges);
      } else {
        setTestMsg(`✕ 连接失败：${res.message}`);
      }
    } catch (err) {
      setTestOk(false);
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
      setTestOk(true);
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
              className="rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 disabled:opacity-60"
            >
              {testing ? "测试中..." : "测试连通性"}
            </button>
          </div>
          <div className="flex flex-wrap gap-2">
            {PRESETS.map((p) => (
              <button
                key={p.id}
                type="button"
                onClick={() => {
                  setCfg({
                    ...cfg,
                    preset_name: p.id,
                    base_url: p.base_url,
                    primary_model: p.primary,
                    fast_model: p.fast,
                  });
                  setAvailableModels([]);
                  setModelFilter("");
                  setModelsFeedback(null);
                  setShowUnsavedSaveHint(false);
                  lastAutoFetchKeyRef.current = "";
                }}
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
            <div className="space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <label htmlFor="ai-api-key-input" className="text-xs font-semibold text-slate-600">
                  API Key（当前：{cfg.has_api_key ? cfg.api_key_masked : "未配置"}）
                </label>
                <button
                  type="button"
                  onClick={() => void handleFetchModels()}
                  disabled={loadingModels}
                  className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1 text-xs font-semibold text-emerald-700 hover:bg-emerald-100 disabled:opacity-60"
                >
                  {loadingModels ? "拉取中..." : "获取可用模型"}
                </button>
              </div>
              <input
                id="ai-api-key-input"
                type="password"
                placeholder="输入新的 API Key（留空则保留现有密钥，填完失焦自动获取模型）"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                value={apiKeyInput}
                onChange={(e) => setApiKeyInput(e.target.value)}
                onBlur={handleApiKeyBlur}
              />
              {modelsFeedback && (
                <div
                  className={`rounded-lg px-2.5 py-1.5 text-xs font-medium ${
                    modelsFeedback.ok
                      ? "border border-emerald-200 bg-emerald-50 text-emerald-700"
                      : "border border-amber-200 bg-amber-50 text-amber-800"
                  }`}
                >
                  {modelsFeedback.ok ? `✓ ${modelsFeedback.message}` : `⚠ ${modelsFeedback.message}`}
                </div>
              )}
            </div>

            {availableModels.length > 0 && (
              <div className="flex items-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-3 py-2">
                <input
                  aria-label="筛选可用模型"
                  type="text"
                  placeholder="输入关键词筛选中转站模型（如 claude / gpt / deepseek）"
                  className="w-full rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs"
                  value={modelFilter}
                  onChange={(e) => setModelFilter(e.target.value)}
                />
                <span className="shrink-0 text-xs text-slate-500">
                  {filteredModels.length}/{availableModels.length}
                </span>
              </div>
            )}

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label htmlFor="primary-model-input" className="block text-xs font-semibold text-slate-600">
                  主力强模型（精修 / 面试深挖）
                </label>
                {availableModels.length > 0 && (
                  <select
                    aria-label="选择主力强模型"
                    className="w-full rounded-lg border border-indigo-200 bg-indigo-50/40 px-2.5 py-2 text-sm text-slate-800"
                    value={primaryInList ? primaryTrimmed : ""}
                    onChange={(e) => {
                      if (e.target.value) {
                        setCfg({ ...cfg, primary_model: e.target.value });
                      }
                    }}
                  >
                    {!primaryInList && (
                      <option value="">
                        -- 从中转站列表选择（共 {filteredModels.length} 个）--
                      </option>
                    )}
                    {primarySelectOptions.map((modelId) => (
                      <option key={modelId} value={modelId}>
                        {modelId}
                      </option>
                    ))}
                  </select>
                )}
                <input
                  id="primary-model-input"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  value={cfg.primary_model}
                  onChange={(e) => setCfg({ ...cfg, primary_model: e.target.value })}
                />
                {primaryMissing && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-xs text-amber-800 space-y-1">
                    <div>当前模型不在中转站列表内，建议从下拉中选择</div>
                    {recommendedModels.primary && (
                      <button
                        type="button"
                        onClick={() => setCfg({ ...cfg, primary_model: recommendedModels.primary })}
                        className="rounded border border-amber-300 bg-white px-2 py-0.5 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                      >
                        一键选用推荐：{recommendedModels.primary}
                      </button>
                    )}
                  </div>
                )}
              </div>

              <div className="space-y-1.5">
                <label htmlFor="fast-model-input" className="block text-xs font-semibold text-slate-600">
                  轻量快模型（JD 打分 / 招呼语）
                </label>
                {availableModels.length > 0 && (
                  <select
                    aria-label="选择轻量快模型"
                    className="w-full rounded-lg border border-indigo-200 bg-indigo-50/40 px-2.5 py-2 text-sm text-slate-800"
                    value={fastInList ? fastTrimmed : ""}
                    onChange={(e) => {
                      if (e.target.value) {
                        setCfg({ ...cfg, fast_model: e.target.value });
                      }
                    }}
                  >
                    {!fastInList && (
                      <option value="">
                        -- 从中转站列表选择（共 {filteredModels.length} 个）--
                      </option>
                    )}
                    {fastSelectOptions.map((modelId) => (
                      <option key={modelId} value={modelId}>
                        {modelId}
                      </option>
                    ))}
                  </select>
                )}
                <input
                  id="fast-model-input"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm"
                  value={cfg.fast_model}
                  onChange={(e) => setCfg({ ...cfg, fast_model: e.target.value })}
                />
                {fastMissing && (
                  <div className="rounded-lg border border-amber-200 bg-amber-50 px-2.5 py-1.5 text-xs text-amber-800 space-y-1">
                    <div>当前模型不在中转站列表内，建议从下拉中选择</div>
                    {recommendedModels.fast && (
                      <button
                        type="button"
                        onClick={() => setCfg({ ...cfg, fast_model: recommendedModels.fast })}
                        className="rounded border border-amber-300 bg-white px-2 py-0.5 text-xs font-semibold text-amber-900 hover:bg-amber-100"
                      >
                        一键选用推荐：{recommendedModels.fast}
                      </button>
                    )}
                  </div>
                )}
              </div>
            </div>

            {testMsg && (
              <div
                className={`text-xs font-semibold ${
                  testOk === false ? "text-red-600" : "text-indigo-700"
                }`}
              >
                {testMsg}
              </div>
            )}
            {showUnsavedSaveHint && (
              <div className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800">
                连通性正常，请点击右上角「保存配置」使简历解析生效
              </div>
            )}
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
