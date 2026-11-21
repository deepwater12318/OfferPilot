import { useEffect, useRef, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { apiJson, formatErrorMessage } from "../../shared/api";
import type { JobPosting } from "../../shared/types";
import {
  exportResume,
  forkResumeVersion,
  listResumeVersions,
  listSnapshots,
  restoreSnapshot,
  updateResumeBlock,
  updateResumeMeta,
  uploadResumeFile,
} from "./api";
import { AgentChatPanel } from "./AgentChatPanel";
import { OriginalStyleCanvas } from "./OriginalStyleCanvas";
import { ResumeTemplates } from "./ResumeTemplates";
import { SelectedBlockDiffPanel } from "./SelectedBlockDiffPanel";
import type { DiffProposal, ResumeSnapshot, ResumeVersion } from "./types";

function getBlockText(version: ResumeVersion, blockId: string | null): string | null {
  if (!blockId) return null;
  if (version.render_mode === "template") {
    const d = version.structured_data;
    if (blockId === "profile.name") return d.profile.name;
    if (blockId === "profile.title") return d.profile.title;
    if (blockId === "profile.summary") return d.profile.summary;
    for (const s of [...d.skills, ...d.awards]) {
      if (s.block_id === blockId) return s.text;
    }
    for (const e of d.education) {
      if (e.block_id === blockId) return e.highlights;
    }
    for (const grp of [d.experiences, d.projects]) {
      for (const item of grp) {
        if (item.block_id === blockId) return item.organization;
        for (const b of item.bullets) {
          if (b.block_id === blockId) return b.text;
        }
      }
    }
  } else if (version.original_layout) {
    for (const page of version.original_layout.pages) {
      for (const blk of page.blocks) {
        if (blk.block_id === blockId) return blk.text;
      }
    }
  }
  return null;
}

function patchLocalText(version: ResumeVersion, blockId: string, text: string): ResumeVersion {
  const next = structuredClone(version);
  if (next.render_mode === "template") {
    const d = next.structured_data;
    if (blockId === "profile.name") d.profile.name = text;
    else if (blockId === "profile.title") d.profile.title = text;
    else if (blockId === "profile.summary") d.profile.summary = text;
    for (const s of [...d.skills, ...d.awards]) {
      if (s.block_id === blockId) s.text = text;
    }
    for (const e of d.education) {
      if (e.block_id === blockId) e.highlights = text;
    }
    for (const grp of [d.experiences, d.projects]) {
      for (const item of grp) {
        if (item.block_id === blockId) item.organization = text;
        for (const b of item.bullets) {
          if (b.block_id === blockId) b.text = text;
        }
      }
    }
  } else if (next.original_layout) {
    for (const page of next.original_layout.pages) {
      for (const blk of page.blocks) {
        if (blk.block_id === blockId) blk.text = text;
      }
    }
  }
  return next;
}

export function ResumeStudioPage() {
  const [searchParams] = useSearchParams();
  const [versions, setVersions] = useState<ResumeVersion[]>([]);
  const [active, setActive] = useState<ResumeVersion | null>(null);
  const [jobs, setJobs] = useState<JobPosting[]>([]);
  const [snapshots, setSnapshots] = useState<ResumeSnapshot[]>([]);
  const [selectedBlockId, setSelectedBlockId] = useState<string | null>(null);
  const [draftText, setDraftText] = useState("");
  const [isDirty, setIsDirty] = useState(false);
  const [proposal, setProposal] = useState<DiffProposal | null>(null);
  const [saving, setSaving] = useState(false);
  const [statusNotice, setStatusNotice] = useState("");
  const [errorNotice, setErrorNotice] = useState("");
  const [showSnapshots, setShowSnapshots] = useState(false);

  const selectedBlockIdRef = useRef<string | null>(null);

  function setSelection(bid: string | null, text = "") {
    selectedBlockIdRef.current = bid;
    setSelectedBlockId(bid);
    setDraftText(text);
    setProposal(null);
    setIsDirty(false);
  }

  function syncVersionState(updated: ResumeVersion) {
    setActive(updated);
    setVersions((prev) => prev.map((v) => (v.id === updated.id ? updated : v)));
  }

  useEffect(() => {
    let cancelled = false;

    async function loadInitial() {
      try {
        const [vList, jList] = await Promise.all([
          listResumeVersions(),
          apiJson<JobPosting[]>("/api/core/jobs"),
        ]);
        if (cancelled) return;
        setVersions(vList);
        setJobs(jList);
        setErrorNotice("");
        const targetVid = Number(searchParams.get("versionId"));
        const chosen = vList.find((v) => v.id === targetVid) ?? vList[0] ?? null;
        if (chosen) {
          setActive(chosen);
          const targetJobId = Number(searchParams.get("jobId"));
          if (targetJobId && chosen.bound_job_id !== targetJobId) {
            try {
              const bound = await updateResumeMeta(chosen.id, { bound_job_id: targetJobId });
              if (cancelled) return;
              syncVersionState(bound);
            } catch (err) {
              if (!cancelled) {
                setErrorNotice(`自动绑定目标 JD 失败：${formatErrorMessage(err)}`);
              }
            }
          }
        }
      } catch (err) {
        if (!cancelled) {
          setErrorNotice(`加载简历工作台失败：${formatErrorMessage(err)}`);
        }
      }
    }

    void loadInitial();
    return () => {
      cancelled = true;
    };
  }, [searchParams]);

  useEffect(() => {
    if (!active) {
      setSnapshots([]);
      return;
    }
    let cancelled = false;
    const versionId = active.id;

    async function fetchSnapshots() {
      try {
        const list = await listSnapshots(versionId);
        if (!cancelled) {
          setSnapshots(list);
        }
      } catch (err) {
        if (!cancelled) {
          setErrorNotice(`加载历史快照失败：${formatErrorMessage(err)}`);
        }
      }
    }

    void fetchSnapshots();
    return () => {
      cancelled = true;
    };
  }, [active?.id]);

  async function commitBlockText(
    targetBlockId: string,
    text: string,
    createSnapshot: boolean,
    summary: string,
    fontSize?: number
  ): Promise<boolean> {
    if (!active || !targetBlockId) return false;
    setSaving(true);
    setErrorNotice("");
    try {
      const updated = await updateResumeBlock(active.id, {
        block_id: targetBlockId,
        new_text: text,
        mode: active.render_mode,
        font_size: fontSize,
        create_snapshot: createSnapshot,
        change_summary: summary,
      });
      syncVersionState(updated);
      if (selectedBlockIdRef.current === targetBlockId) {
        setDraftText(getBlockText(updated, targetBlockId) ?? text);
        setIsDirty(false);
      }
      setProposal((curr) => (curr?.block_id === targetBlockId ? null : curr));
      if (createSnapshot) {
        try {
          setSnapshots(await listSnapshots(updated.id));
        } catch (err) {
          setErrorNotice(`刷新快照列表失败：${formatErrorMessage(err)}`);
        }
      }
      return true;
    } catch (err) {
      setErrorNotice(`保存失败：${formatErrorMessage(err)}`);
      return false;
    } finally {
      setSaving(false);
    }
  }

  async function applyMetaUpdate(
    versionId: number,
    patch: Parameters<typeof updateResumeMeta>[1],
    notice?: string
  ) {
    try {
      setErrorNotice("");
      if (isDirty && selectedBlockId && active && active.id === versionId) {
        const saved = await commitBlockText(selectedBlockId, draftText, false, "切换配置前自动保存");
        if (!saved) return;
      }
      const updated = await updateResumeMeta(versionId, patch);
      syncVersionState(updated);

      if (patch.render_mode !== undefined) {
        setSelection(null, "");
      } else if (selectedBlockIdRef.current) {
        const refreshed = getBlockText(updated, selectedBlockIdRef.current);
        if (refreshed !== null) {
          setDraftText(refreshed);
          setIsDirty(false);
        } else {
          setSelection(null, "");
        }
      }

      if (notice) setStatusNotice(notice);
    } catch (err) {
      setErrorNotice(`更新简历配置失败：${formatErrorMessage(err)}`);
    }
  }

  function handleSelectBlock(bid: string, text: string) {
    if (isDirty && selectedBlockId && selectedBlockId !== bid && active) {
      const prevId = selectedBlockId;
      const prevText = draftText;
      void (async () => {
        const saved = await commitBlockText(prevId, prevText, false, "切换段落前自动保存");
        if (!saved) return;
        setSelection(bid, text);
      })();
      return;
    }
    if (selectedBlockId === bid) {
      setProposal(null);
      return;
    }
    setSelection(bid, text);
  }

  async function handleUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    setErrorNotice("");
    setStatusNotice("正在解析上传的简历文档...");
    try {
      const created = await uploadResumeFile(file);
      setVersions((prev) => [created, ...prev]);
      setActive(created);
      setSelection(null, "");
      setStatusNotice(`已导入并解析：${created.version_name}`);
    } catch (err) {
      setStatusNotice("");
      setErrorNotice(`上传并解析简历失败：${formatErrorMessage(err)}`);
    } finally {
      e.target.value = "";
    }
  }

  async function handleExport(fmt: "pdf" | "png") {
    if (!active) return;
    const targetId = active.id;
    setErrorNotice("");
    setStatusNotice(`正在无损渲染导出 ${fmt.toUpperCase()}...`);
    try {
      const res = await exportResume(targetId, fmt);
      const urlPatch =
        fmt === "pdf"
          ? { exported_pdf_url: res.download_url }
          : { exported_image_url: res.download_url };
      setActive((prev) => (prev && prev.id === targetId ? { ...prev, ...urlPatch } : prev));
      setVersions((prev) =>
        prev.map((v) => (v.id === targetId ? { ...v, ...urlPatch } : v))
      );
      setStatusNotice(res.notice || `导出成功 (${res.engine_used})，开始下载...`);
      window.open(res.download_url, "_blank");
    } catch (err) {
      setStatusNotice("");
      setErrorNotice(`导出 ${fmt.toUpperCase()} 失败：${formatErrorMessage(err)}`);
    }
  }

  async function handleFork() {
    if (!active) return;
    const name = window.prompt("输入新派生版本名称（如 AI 应用开发_v1）：", `${active.title}_AI版`);
    if (!name || !name.trim()) return;
    setErrorNotice("");
    try {
      if (isDirty && selectedBlockId) {
        const saved = await commitBlockText(selectedBlockId, draftText, false, "派生版本前自动保存");
        if (!saved) return;
      }
      const forked = await forkResumeVersion(active.id, name.trim());
      setVersions((prev) => [forked, ...prev]);
      setActive(forked);
      setSelection(null, "");
      setStatusNotice(`已派生新版本：${forked.version_name}`);
    } catch (err) {
      setErrorNotice(`派生版本失败：${formatErrorMessage(err)}`);
    }
  }

  async function handleSwitchVersion(nextVersionId: number) {
    if (!active || active.id === nextVersionId) return;
    const found = versions.find((v) => v.id === nextVersionId);
    if (!found) return;
    if (isDirty && selectedBlockId) {
      const saved = await commitBlockText(selectedBlockId, draftText, false, "切换版本前自动保存");
      if (!saved) return;
    }
    setActive(found);
    setSelection(null, "");
    setShowSnapshots(false);
  }

  async function handleRestoreSnapshot(snapshotId: number) {
    if (!active) return;
    const prevMode = active.render_mode;
    setErrorNotice("");
    try {
      const restored = await restoreSnapshot(active.id, snapshotId);
      syncVersionState(restored);
      if (restored.render_mode === prevMode && selectedBlockIdRef.current) {
        const refreshed = getBlockText(restored, selectedBlockIdRef.current);
        if (refreshed !== null) {
          setDraftText(refreshed);
          setProposal(null);
          setIsDirty(false);
        } else {
          setSelection(null, "");
        }
      } else {
        setSelection(null, "");
      }
      setShowSnapshots(false);
      setStatusNotice("已回滚到历史快照");
    } catch (err) {
      setErrorNotice(`回滚快照失败：${formatErrorMessage(err)}`);
    }
  }

  return (
    <div className="flex h-full flex-col overflow-hidden">
      {/* Top Workspace Toolbar */}
      <header className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-white px-5 py-3">
        <div className="flex flex-wrap items-center gap-2.5">
          {active && (
            <>
              <select
                aria-label="切换简历版本"
                value={active.id}
                onChange={(e) => void handleSwitchVersion(Number(e.target.value))}
                className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs font-bold"
              >
                {versions.map((v) => (
                  <option key={v.id} value={v.id}>
                    {v.version_name}
                  </option>
                ))}
              </select>
              <button
                type="button"
                onClick={() => void handleFork()}
                className="rounded-lg border px-2.5 py-1.5 text-xs font-semibold hover:bg-slate-50"
              >
                + 派生版本
              </button>

              <div className="flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs font-semibold">
                <button
                  type="button"
                  onClick={() => void applyMetaUpdate(active.id, { render_mode: "template" })}
                  className={`rounded-md px-2.5 py-1 ${
                    active.render_mode === "template" ? "bg-white text-indigo-700 shadow-sm" : "text-slate-600"
                  }`}
                >
                  预设模板
                </button>
                <button
                  type="button"
                  onClick={() => void applyMetaUpdate(active.id, { render_mode: "original_style" })}
                  className={`rounded-md px-2.5 py-1 ${
                    active.render_mode === "original_style"
                      ? "bg-white text-indigo-700 shadow-sm"
                      : "text-slate-600"
                  }`}
                >
                  原样式编辑
                </button>
              </div>

              {active.render_mode === "template" && (
                <select
                  aria-label="选择预设模板"
                  value={active.template_id}
                  onChange={(e) =>
                    void applyMetaUpdate(active.id, {
                      template_id: e.target.value as ResumeVersion["template_id"],
                    })
                  }
                  className="rounded-lg border border-slate-200 px-2 py-1.5 text-xs font-medium"
                >
                  <option value="minimal_dev">极简研发单页</option>
                  <option value="compact_single">紧凑高密度版</option>
                  <option value="dual_column_tech">双栏技术栈突出</option>
                </select>
              )}

              <select
                aria-label="绑定目标JD"
                value={active.bound_job_id ?? ""}
                onChange={(e) => {
                  const val = e.target.value;
                  void applyMetaUpdate(
                    active.id,
                    val ? { bound_job_id: Number(val) } : { clear_bound_job: true }
                  );
                }}
                className="rounded-lg border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-semibold text-emerald-800"
              >
                <option value="">关联目标 JD（可选）</option>
                {jobs.map((j) => (
                  <option key={j.id} value={j.id}>
                    JD：{j.company} · {j.title}
                  </option>
                ))}
              </select>
            </>
          )}
        </div>

        <div className="flex items-center gap-2">
          <label className="cursor-pointer rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-slate-50">
            上传 PDF/Word
            <input type="file" accept=".pdf,.docx" className="hidden" onChange={(e) => void handleUpload(e)} />
          </label>
          {active && (
            <>
              <button
                type="button"
                onClick={() => setShowSnapshots((s) => !s)}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-slate-50"
              >
                快照 ({snapshots.length})
              </button>
              <button
                type="button"
                onClick={() => void handleExport("pdf")}
                className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold hover:bg-slate-50"
              >
                导出 PDF
              </button>
              <button
                type="button"
                onClick={() => void handleExport("png")}
                className="rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-bold text-white hover:bg-indigo-700"
              >
                导出高清长图
              </button>
            </>
          )}
        </div>
      </header>

      {(errorNotice || statusNotice || (active && active.missing_keywords.length > 0)) && (
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-5 py-1.5 text-xs">
          {active && active.missing_keywords.length > 0 ? (
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-semibold text-amber-800">关联 JD 缺失关键词建议补充：</span>
              {active.missing_keywords.map((kw) => (
                <span key={kw} className="rounded bg-amber-100 px-2 py-0.5 font-semibold text-amber-900">
                  {kw}
                </span>
              ))}
            </div>
          ) : (
            <span />
          )}
          <div className="flex flex-wrap items-center gap-3">
            {errorNotice && (
              <span role="alert" className="font-semibold text-rose-700">
                {errorNotice}
              </span>
            )}
            {statusNotice && <span className="font-semibold text-indigo-700">{statusNotice}</span>}
          </div>
        </div>
      )}

      {/* Main 3-Pane Split Layout: Left Red Canvas + Right Stacked Yellow Diff & Blue Agent */}
      {!active ? (
        <div className="flex flex-1 items-center justify-center p-8">
          <div className="max-w-md space-y-3 rounded-2xl border-2 border-dashed border-slate-300 bg-white p-10 text-center">
            <h2 className="text-lg font-bold">上传你的第一份简历开始三栏精修</h2>
            <p className="text-sm text-slate-500">支持 `.pdf` 与 `.docx`，自动提取结构化版本与原样式保真层。</p>
            <label className="inline-block cursor-pointer rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-bold text-white hover:bg-indigo-700">
              选择 PDF / Word 文件
              <input type="file" accept=".pdf,.docx" className="hidden" onChange={(e) => void handleUpload(e)} />
            </label>
          </div>
        </div>
      ) : (
        <div className="grid flex-1 grid-cols-1 gap-4 overflow-hidden p-4 lg:grid-cols-12">
          {/* Left Red Pane: Live Resume Preview */}
          <section className="flex flex-col overflow-hidden rounded-xl border-2 border-rose-300 bg-slate-100 lg:col-span-7">
            <div className="flex items-center justify-between border-b border-rose-100 bg-white px-4 py-2">
              <span className="rounded-md bg-rose-500 px-2.5 py-0.5 text-xs font-bold text-white">
                实时简历预览
              </span>
              <span className="text-xs text-slate-500">点击或框选任意段落同步右侧精修</span>
            </div>
            <div className="flex-1 overflow-auto p-5">
              {active.render_mode === "template" ? (
                <ResumeTemplates
                  data={active.structured_data}
                  templateId={active.template_id}
                  selectedBlockId={selectedBlockId}
                  onSelectBlock={handleSelectBlock}
                />
              ) : active.original_layout ? (
                <OriginalStyleCanvas
                  versionId={active.id}
                  layout={active.original_layout}
                  selectedBlockId={selectedBlockId}
                  onSelectBlock={handleSelectBlock}
                  onAdjustFontSize={(bid, nextSize) => {
                    const blk = active.original_layout?.pages
                      .flatMap((p) => p.blocks)
                      .find((b) => b.block_id === bid);
                    if (blk) {
                      selectedBlockIdRef.current = bid;
                      setSelectedBlockId(bid);
                      void commitBlockText(bid, blk.text, false, `字号调整为 ${nextSize}pt`, nextSize);
                    }
                  }}
                  onSwitchToTemplate={() =>
                    void applyMetaUpdate(active.id, { render_mode: "template" })
                  }
                />
              ) : null}
            </div>
          </section>

          {/* Right Column: Top Yellow Diff Panel + Bottom Blue Agent Chat */}
          <div className="grid grid-rows-2 gap-4 overflow-hidden lg:col-span-5">
            <SelectedBlockDiffPanel
              selectedBlockId={selectedBlockId}
              draftText={draftText}
              proposal={proposal}
              saving={saving}
              onDraftChange={(val) => {
                setDraftText(val);
                setIsDirty(true);
                if (selectedBlockId) {
                  setActive((prev) => (prev ? patchLocalText(prev, selectedBlockId, val) : prev));
                }
              }}
              onSaveManual={() => {
                if (selectedBlockId) {
                  void commitBlockText(selectedBlockId, draftText, true, "手动精修保存");
                }
              }}
              onAcceptProposal={() => {
                if (proposal) {
                  void commitBlockText(
                    proposal.block_id,
                    proposal.proposed_text,
                    true,
                    `采纳 Agent 建议：${proposal.reason}`
                  );
                }
              }}
              onMoveProposalToEditor={() => {
                if (proposal) {
                  const nextText = proposal.proposed_text;
                  const targetBlockId = proposal.block_id;
                  selectedBlockIdRef.current = targetBlockId;
                  setSelectedBlockId(targetBlockId);
                  setDraftText(nextText);
                  setProposal(null);
                  setIsDirty(true);
                  setActive((prev) => (prev ? patchLocalText(prev, targetBlockId, nextText) : prev));
                }
              }}
              onDismissProposal={() => setProposal(null)}
            />

            <AgentChatPanel
              key={active.id}
              versionId={active.id}
              selectedBlockId={selectedBlockId}
              selectedText={draftText}
              boundJobId={active.bound_job_id}
              onProposalReceived={setProposal}
            />
          </div>
        </div>
      )}

      {showSnapshots && active && (
        <div className="fixed right-6 top-16 z-40 w-80 rounded-xl border border-slate-200 bg-white p-4 shadow-xl">
          <div className="mb-2 flex items-center justify-between">
            <span className="text-sm font-bold">历史修改快照</span>
            <button type="button" onClick={() => setShowSnapshots(false)} className="text-xs text-slate-500">
              关闭
            </button>
          </div>
          {snapshots.length === 0 ? (
            <div className="text-xs text-slate-500">暂无快照（每次采纳 AI 修改或手动保存都会自动留痕）。</div>
          ) : (
            <div className="max-h-64 space-y-2 overflow-auto">
              {snapshots.map((s) => (
                <div key={s.id} className="flex items-center justify-between rounded-lg border p-2 text-xs">
                  <div>
                    <div className="font-semibold">{s.change_summary}</div>
                    <div className="text-[11px] text-slate-400">{new Date(s.created_at).toLocaleString()}</div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void handleRestoreSnapshot(s.id)}
                    className="rounded bg-indigo-50 px-2 py-1 font-semibold text-indigo-700"
                  >
                    回滚
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
