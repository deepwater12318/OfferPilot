/**
 * @file SettingsPage.tsx
 * @description AI 模型路由、本地向量库、模拟面试语音配置以及系统健康体检页面。
 */
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { apiBlob, apiJson, formatErrorMessage } from "../../shared/api";
import type { AIConfig, AIModelsResult, AITestResult, SystemHealth } from "../../shared/types";

/** 常见 OpenAI 兼容模型服务商一键预设列表 */
const PRESETS = [
  { id: "deepseek", label: "DeepSeek", base_url: "https://api.deepseek.com/v1", primary: "deepseek-chat", fast: "deepseek-chat" },
  { id: "qwen", label: "阿里云百炼 Qwen", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1", primary: "qwen-max", fast: "qwen-turbo" },
  { id: "zhipu", label: "智谱 GLM", base_url: "https://open.bigmodel.cn/api/paas/v4", primary: "glm-4-plus", fast: "glm-4-flash" },
  { id: "openai", label: "OpenAI / 中转站", base_url: "https://api.openai.com/v1", primary: "gpt-4o", fast: "gpt-4o-mini" },
  { id: "ollama", label: "Ollama 本地离线", base_url: "http://127.0.0.1:11434/v1", primary: "qwen2.5:14b", fast: "qwen2.5:7b" },
];

/**
 * 根据中转站返回的模型 ID 列表，智能推荐主力强模型（primary）与轻量快模型（fast）
 * 会优先排除 embedding、tts、whisper 等非对话辅助模型。
 */
function pickRecommendedModels(models: string[]): { primary: string; fast: string } {
  if (models.length === 0) {
    return { primary: "", fast: "" };
  }
  // 过滤掉向量、语音识别/合成、绘图、审核等非文本对话辅助模型
  const isAuxModel = (m: string) =>
    /embedding|embed|rerank|whisper|tts|audio|dall-e|image|moderation|realtime|transcribe/i.test(m);
  const chatCandidates = models.filter((m) => !isAuxModel(m));
  const pool = chatCandidates.length > 0 ? chatCandidates : models;

  // 识别轻量低延迟模型关键词
  const isFastModel = (m: string) =>
    /mini|flash|turbo|haiku|fast|lite|nano|small|7b|8b/i.test(m);
  // 识别旗舰/强推理模型关键词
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

/**
 * AI 模型与向量设置页面组件
 * 支持双模型分流配置、中转站模型拉取筛选、连通性探测、本地依赖体检及 data/ 目录一键打包备份。
 */
export function SettingsPage() {
  // 当前表单编辑中的配置与最近一次已保存的配置快照（用于判断是否有未保存变更）
  const [cfg, setCfg] = useState<AIConfig | null>(null);
  const [savedCfg, setSavedCfg] = useState<AIConfig | null>(null);
  // API Key 输入框独立受控：默认留空以保护既有密钥，仅在用户输入新值时提交覆盖
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [embeddingApiKeyInput, setEmbeddingApiKeyInput] = useState("");
  const [health, setHealth] = useState<SystemHealth | null>(null);
  const [loadError, setLoadError] = useState("");
  const [healthError, setHealthError] = useState("");
  const [actionError, setActionError] = useState("");
  const [testMsg, setTestMsg] = useState("");
  const [testOk, setTestOk] = useState<boolean | null>(null);
  const [showUnsavedSaveHint, setShowUnsavedSaveHint] = useState(false);
  // 中转站拉取到的模型列表与关键词筛选状态
  const [availableModels, setAvailableModels] = useState<string[]>([]);
  const [modelFilter, setModelFilter] = useState("");
  const [loadingModels, setLoadingModels] = useState(false);
  const [modelsFeedback, setModelsFeedback] = useState<{ ok: boolean; message: string } | null>(null);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [backingUp, setBackingUp] = useState(false);

  // 记录上次失焦自动拉取的「BaseURL::Key」签名，避免重复请求；以及竞态请求序号
  const lastAutoFetchKeyRef = useRef("");
  const modelsReqSeqRef = useRef(0);

  /** 并行拉取本地 AI 配置与系统健康检查结果 */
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

  /** 根据已拉取的模型列表自动计算推荐的主力强模型与轻量快模型 */
  const recommendedModels = useMemo(
    () => pickRecommendedModels(availableModels),
    [availableModels]
  );

  /** 按用户输入的关键词实时过滤可选模型列表 */
  const filteredModels = useMemo(() => {
    const q = modelFilter.trim().toLowerCase();
    if (!q) return availableModels;
    return availableModels.filter((m) => m.toLowerCase().includes(q));
  }, [availableModels, modelFilter]);

  // 初始配置尚未加载完成时，分别渲染失败重试卡片或加载中占位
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

  // 计算当前填写的模型是否存在于中转站列表，用于控制下拉兜底项与推荐提示显示
  const primaryTrimmed = cfg.primary_model.trim();
  const fastTrimmed = cfg.fast_model.trim();
  const primaryInList = availableModels.includes(primaryTrimmed);
  const fastInList = availableModels.includes(fastTrimmed);
  const primaryMissing = availableModels.length > 0 && (!primaryTrimmed || !primaryInList);
  const fastMissing = availableModels.length > 0 && (!fastTrimmed || !fastInList);

  // 若当前选中的模型在列表内但被过滤词隐藏，仍将其置顶保留在下拉选项中，防止下拉值丢失
  const primarySelectOptions =
    primaryInList && !filteredModels.includes(primaryTrimmed)
      ? [primaryTrimmed, ...filteredModels]
      : filteredModels;
  const fastSelectOptions =
    fastInList && !filteredModels.includes(fastTrimmed)
      ? [fastTrimmed, ...filteredModels]
      : filteredModels;

  /** 向中转站 /v1/models 接口拉取当前可用的模型列表 */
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

    // 递增请求序号，丢弃过期异步响应，防止并发切换预设或地址时结果错乱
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

  /** API Key 输入框失焦时，若签名有变化则自动触发一次模型列表拉取 */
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

  /** 保存配置到本地加密存储：密钥输入框留空传 undefined，后端将保留已有密钥不覆盖 */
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
      // 保存成功后立即清空内存中的明文密钥输入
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

  /** 使用当前表单草稿参数探测大模型连通性与响应延迟 */
  async function handleTest() {
    if (!cfg) return;
    setTesting(true);
    setActionError("");
    setShowUnsavedSaveHint(false);
    setTestOk(null);
    setTestMsg("正在测试连通性...");

    // 若用户修改了参数但尚未保存，测试成功后需提示点击「保存配置」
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

  /** 请求后端打包 data/ 目录并触发浏览器 ZIP 下载 */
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
      {/* 顶部标题栏：提供一键备份 data/ 与保存配置按钮 */}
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

      {/* 四大设置分区网格：大模型路由、系统健康体检、Embedding 向量库、面试语音配置 */}
      <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
        {/* 分区 1：大语言模型双模型分流配置 */}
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
          {/* 服务商一键预设按钮组，切换时重置已拉取的旧模型列表 */}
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
            {/* API Key 脱敏回显与留空保密输入框 */}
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

            {/* 拉取成功且模型数量 > 0 时，显示关键词筛选框与命中计数 */}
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

            {/* 主力强模型与轻量快模型双栏配置（均支持中转站下拉选择与手动输入） */}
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

        {/* 分区 2：本地依赖（Playwright / Pandoc 等）与数据目录健康检查 */}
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

        {/* 分区 3：知识库与相似题检索的 Embedding 向量配置 */}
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

        {/* 分区 4：语音模拟面试的 STT 识别与 TTS 播报引擎配置 */}
        <section className="rounded-xl border border-slate-200 bg-white p-5 space-y-4">
          <h2 className="text-base font-bold">4. 模拟面试语音配置（STT / TTS）</h2>
          <div className="grid grid-cols-2 gap-3">
            <label className="block text-xs font-semibold text-slate-600">
              语音识别（STT）
              <select
                aria-label="语音识别（STT）"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm"
                value={cfg.stt_provider}
                onChange={(e) => setCfg({ ...cfg, stt_provider: e.target.value as "local_whisper" | "local_sherpa" | "web_speech" | "whisper_api" })}
              >
                <option value="local_whisper">本地离线 Faster-Whisper（推荐·中英技术词极准）</option>
                <option value="local_sherpa">本地离线 SenseVoice（极速·纯中文）</option>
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
                onChange={(e) => setCfg({ ...cfg, tts_provider: e.target.value as "local_sherpa" | "edge_tts" | "openai_tts" })}
              >
                <option value="local_sherpa">本地离线中英双语语音（推荐·断网可用）</option>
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
