import { useEffect, useMemo, useRef, useState } from "react";
import type { ExperienceItem, ResumeStructuredData, ResumeTemplateId } from "./types";
import { useBlockSelection, useMarqueeSelection } from "./useBlockSelection";

interface Props {
  data: ResumeStructuredData;
  templateId: ResumeTemplateId;
  selectedBlockId: string | null;
  selectedBlockIds?: string[];
  onSelectBlock: (blockId: string, text: string) => void;
  onSelectBlocks?: (blockIds: string[], mergedText: string) => void;
}

export function ResumeTemplates({
  data,
  templateId,
  selectedBlockId,
  selectedBlockIds,
  onSelectBlock,
  onSelectBlocks,
}: Props) {
  const sheetRef = useRef<HTMLDivElement | null>(null);
  const [pageCount, setPageCount] = useState(1);

  const selectedIdSet = useMemo(() => {
    if (selectedBlockIds && selectedBlockIds.length > 0) {
      return new Set(selectedBlockIds);
    }
    return selectedBlockId ? new Set([selectedBlockId]) : new Set<string>();
  }, [selectedBlockIds, selectedBlockId]);

  const { marqueeRect, handleMouseDown, shouldSuppressClick } = useMarqueeSelection(
    sheetRef,
    (blockIds, mergedText) => {
      if (onSelectBlocks) {
        onSelectBlocks(blockIds, mergedText);
      } else if (blockIds.length > 0) {
        onSelectBlock(blockIds[0], mergedText);
      }
    }
  );
  const blockInteraction = useBlockSelection(onSelectBlock, shouldSuppressClick);

  useEffect(() => {
    if (!sheetRef.current) return;
    const h = sheetRef.current.scrollHeight;
    setPageCount(Math.max(1, Math.ceil(h / 1123)));
  }, [data, templateId]);

  const accent =
    templateId === "dual_column_tech"
      ? "text-blue-700 border-blue-700"
      : templateId === "compact_single"
        ? "text-teal-700 border-teal-700"
        : "text-slate-900 border-slate-900";

  const pad = templateId === "compact_single" ? "p-6 text-[12.5px]" : "p-8 text-[13.5px]";

  const blockCls = (bid: string) =>
    `cursor-pointer rounded px-1.5 py-0.5 transition ${
      selectedIdSet.has(bid)
        ? "bg-amber-50 ring-2 ring-rose-400 shadow-sm"
        : "hover:bg-rose-50/60"
    }`;

  const renderExperiences = (sectionTitle: string, items: ExperienceItem[]) =>
    items.length > 0 && (
      <section className="mb-4">
        <h2 className={`mb-2 border-b pb-1 text-sm font-bold ${accent}`}>{sectionTitle}</h2>
        <div className="space-y-3">
          {items.map((item) => (
            <div key={item.block_id}>
              <div className="flex items-baseline gap-2">
                <strong
                  className={blockCls(item.block_id)}
                  {...blockInteraction(item.block_id, item.organization)}
                >
                  {item.organization}
                </strong>
                <span className="text-slate-600 font-medium">{item.role}</span>
                <span className="ml-auto text-xs text-slate-500">{item.period}</span>
              </div>
              {item.tech_stack && (
                <div className="mt-0.5 text-xs text-slate-500">技术栈：{item.tech_stack}</div>
              )}
              <ul className="mt-1 list-disc space-y-1 pl-5">
                {item.bullets.map((b) => (
                  <li
                    key={b.block_id}
                    className={blockCls(b.block_id)}
                    {...blockInteraction(b.block_id, b.text)}
                  >
                    {b.text}
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </div>
      </section>
    );

  const skillsSection = data.skills.length > 0 && (
    <section className="mb-4">
      <h2 className={`mb-2 border-b pb-1 text-sm font-bold ${accent}`}>专业技能</h2>
      <ul className="list-disc space-y-1 pl-5">
        {data.skills.map((s) => (
          <li key={s.block_id} className={blockCls(s.block_id)} {...blockInteraction(s.block_id, s.text)}>
            {s.text}
          </li>
        ))}
      </ul>
    </section>
  );

  const eduSection = data.education.length > 0 && (
    <section className="mb-4">
      <h2 className={`mb-2 border-b pb-1 text-sm font-bold ${accent}`}>教育背景</h2>
      {data.education.map((e) => (
        <div key={e.block_id} className="mb-1.5">
          <div className="flex items-baseline gap-2">
            <strong>{e.school}</strong>
            <span>
              {e.major} ({e.degree})
            </span>
            <span className="ml-auto text-xs text-slate-500">{e.period}</span>
          </div>
          {e.highlights && (
            <div
              className={blockCls(e.block_id)}
              {...blockInteraction(e.block_id, e.highlights)}
            >
              {e.highlights}
            </div>
          )}
        </div>
      ))}
    </section>
  );

  const awardsSection = data.awards.length > 0 && (
    <section className="mb-4">
      <h2 className={`mb-2 border-b pb-1 text-sm font-bold ${accent}`}>荣誉奖项</h2>
      <ul className="list-disc space-y-1 pl-5">
        {data.awards.map((a) => (
          <li key={a.block_id} className={blockCls(a.block_id)} {...blockInteraction(a.block_id, a.text)}>
            {a.text}
          </li>
        ))}
      </ul>
    </section>
  );

  return (
    <div className="flex flex-col items-center gap-3">
      <div
        ref={sheetRef}
        data-testid="template-canvas-area"
        onMouseDown={handleMouseDown}
        className={`relative w-[794px] max-w-full min-h-[1000px] rounded bg-white shadow-md ${pad} leading-relaxed text-slate-900`}
      >
        <header className={`mb-4 border-b-2 pb-3 ${accent}`}>
          <h1
            className={`text-2xl font-extrabold ${blockCls("profile.name")}`}
            {...blockInteraction("profile.name", data.profile.name)}
          >
            {data.profile.name || "未命名候选人"}
          </h1>
          <div
            className={`mt-1 text-sm font-semibold ${blockCls("profile.title")}`}
            {...blockInteraction("profile.title", data.profile.title)}
          >
            {data.profile.title}
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {[data.profile.phone, data.profile.email, data.profile.location, data.profile.github]
              .filter(Boolean)
              .join(" · ")}
          </div>
          {data.profile.summary && (
            <div
              className={`mt-1.5 text-xs text-slate-700 ${blockCls("profile.summary")}`}
              {...blockInteraction("profile.summary", data.profile.summary)}
            >
              {data.profile.summary}
            </div>
          )}
        </header>

        {templateId === "dual_column_tech" ? (
          <div className="grid grid-cols-3 gap-5">
            <div className="col-span-1">
              {skillsSection}
              {eduSection}
              {awardsSection}
            </div>
            <div className="col-span-2">
              {renderExperiences("实习 / 工作经历", data.experiences)}
              {renderExperiences("核心项目经历", data.projects)}
            </div>
          </div>
        ) : (
          <>
            {eduSection}
            {skillsSection}
            {renderExperiences("实习 / 工作经历", data.experiences)}
            {renderExperiences("核心项目经历", data.projects)}
            {awardsSection}
          </>
        )}

        {marqueeRect && (
          <div
            data-testid="marquee-box"
            style={{
              position: "absolute",
              left: `${marqueeRect.left}px`,
              top: `${marqueeRect.top}px`,
              width: `${marqueeRect.width}px`,
              height: `${marqueeRect.height}px`,
              zIndex: 50,
            }}
            className="pointer-events-none rounded border-2 border-dashed border-sky-500 bg-sky-400/15"
          />
        )}
      </div>

      <div
        className={`rounded-full px-3.5 py-1 text-xs font-semibold ${
          pageCount > 1 ? "bg-amber-100 text-amber-800" : "bg-slate-200/80 text-slate-700"
        }`}
      >
        {pageCount === 1 ? "1 / 1 页 · 排版无溢出" : `当前约 ${pageCount} 页 · 可使用「精简防超页」压回单页`}
      </div>
    </div>
  );
}
