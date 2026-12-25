/**
 * @file 知识库与 RAG 问答共用 Markdown 渲染组件
 * 支持 GFM 表格、行内/块级代码高亮复制、图片懒加载以及 `[1]` / `[ref:1]` 可点击引用角标渲染。
 */
import { Fragment, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { Check, Copy } from "lucide-react";

interface MarkdownViewProps {
  /** 待渲染的 Markdown 文本 */
  content: string;
  /** 是否使用紧凑字号（如右侧 RAG 气泡内使用） */
  compact?: boolean;
  /** 点击引用角标 `[1]` 时触发，传入 1-based 引用序号 */
  onCitationClick?: (index: number) => void;
}

/** 区分行内代码与多行/带语言标识的代码块，并提供一键复制按钮 */
function CodeBlock({
  className,
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  const [copied, setCopied] = useState(false);
  const codeText = String(children).replace(/\n$/, "");
  const langMatch = /language-([\w+-]+)/.exec(className || "");
  const lang = langMatch ? langMatch[1].toUpperCase() : "CODE";
  // 有语言标识或包含换行符时按独立代码块渲染，否则按行内代码渲染
  const isBlock = Boolean(langMatch) || codeText.includes("\n");

  if (!isBlock) {
    return (
      <code className="rounded bg-indigo-50 px-1.5 py-0.5 font-mono text-[0.9em] font-medium text-indigo-700">
        {children}
      </code>
    );
  }

  const handleCopy = async () => {
    try {
      await navigator.clipboard.writeText(codeText);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1500);
    } catch {
      // 无头测试环境下剪贴板可能被禁用，静默忽略
    }
  };

  return (
    <div className="my-2.5 overflow-hidden rounded-xl border border-slate-800 bg-slate-900 text-slate-100 shadow-sm">
      <div className="flex items-center justify-between border-b border-slate-800 bg-slate-950/60 px-3 py-1.5 text-[10px] font-semibold tracking-wider text-slate-400">
        <span>{lang}</span>
        <button
          type="button"
          onClick={() => void handleCopy()}
          className="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[10px] text-slate-300 hover:bg-slate-800 hover:text-white"
        >
          {copied ? <Check className="h-3 w-3 text-emerald-400" /> : <Copy className="h-3 w-3" />}
          {copied ? "已复制" : "复制"}
        </button>
      </div>
      <pre className="overflow-x-auto p-3 font-mono text-[11px] leading-relaxed text-slate-100">
        <code>{codeText}</code>
      </pre>
    </div>
  );
}

/**
 * 递归扫描 React 文本节点，将 `[1]` 或 `[ref:1]` 替换为高亮可点击的引用角标按钮
 */
function renderCitationNodes(
  nodes: React.ReactNode,
  onCitationClick?: (index: number) => void
): React.ReactNode {
  if (!onCitationClick) return nodes;
  if (typeof nodes === "string") {
    // 同时兼容模型直接输出的 [1] 与后端规范化的 [ref:1] 角标格式
    const parts = nodes.split(/(\[\d+\]|\[ref:\d+\])/g);
    if (parts.length === 1) return nodes;
    return parts.map((part, idx) => {
      const mShort = /^\[(\d+)\]$/.exec(part);
      const mLong = /^\[ref:(\d+)\]$/.exec(part);
      const num = mShort ? Number(mShort[1]) : mLong ? Number(mLong[1]) : null;
      if (num === null) return <Fragment key={idx}>{part}</Fragment>;
      return (
        <button
          key={idx}
          type="button"
          onClick={() => onCitationClick(num)}
          className="mx-0.5 inline-flex -translate-y-0.5 items-center rounded bg-indigo-100 px-1.5 py-0.2 text-[10px] font-bold text-indigo-700 hover:bg-indigo-200"
          title={`定位到第 ${num} 条引用依据`}
        >
          [{num}]
        </button>
      );
    });
  }
  if (Array.isArray(nodes)) {
    return nodes.map((child, i) => (
      <Fragment key={i}>{renderCitationNodes(child, onCitationClick)}</Fragment>
    ));
  }
  return nodes;
}

/** 统一风格化的 Markdown 内容展示组件 */
export function MarkdownView({ content, compact = false, onCitationClick }: MarkdownViewProps) {
  const baseText = compact ? "text-xs leading-relaxed" : "text-[13px] leading-relaxed";
  return (
    <div className={`space-y-2 text-slate-700 ${baseText}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          h2: ({ children }) => (
            <h2 className="mt-4 mb-2 flex items-center gap-2 border-l-4 border-indigo-500 bg-indigo-50/60 px-3 py-1.5 text-xs font-bold text-slate-900 rounded-r-lg first:mt-0">
              {children}
            </h2>
          ),
          h3: ({ children }) => (
            <h3 className="mt-3 mb-1.5 text-xs font-bold text-indigo-900">{children}</h3>
          ),
          p: ({ children }) => (
            <p className="my-1.5 leading-relaxed text-slate-700">
              {renderCitationNodes(children, onCitationClick)}
            </p>
          ),
          ul: ({ children }) => (
            <ul className="my-1.5 list-disc space-y-1 pl-5 text-slate-700">{children}</ul>
          ),
          ol: ({ children }) => (
            <ol className="my-1.5 list-decimal space-y-1 pl-5 text-slate-700">{children}</ol>
          ),
          li: ({ children }) => (
            <li className="leading-relaxed">
              {renderCitationNodes(children, onCitationClick)}
            </li>
          ),
          blockquote: ({ children }) => (
            <blockquote className="my-2.5 rounded-xl border border-amber-200 bg-amber-50/70 px-3.5 py-2.5 text-xs font-medium text-amber-950">
              {children}
            </blockquote>
          ),
          strong: ({ children }) => (
            <strong className="font-bold text-slate-900">{children}</strong>
          ),
          table: ({ children }) => (
            <div className="my-2.5 overflow-x-auto rounded-xl border border-slate-200">
              <table className="w-full border-collapse text-left text-[11px]">{children}</table>
            </div>
          ),
          thead: ({ children }) => (
            <thead className="bg-slate-100 font-semibold text-slate-800">{children}</thead>
          ),
          th: ({ children }) => (
            <th className="border-b border-slate-200 px-3 py-2 font-bold text-slate-800">{children}</th>
          ),
          td: ({ children }) => (
            <td className="border-t border-slate-100 px-3 py-2 text-slate-700">
              {renderCitationNodes(children, onCitationClick)}
            </td>
          ),
          tr: ({ children }) => (
            <tr className="even:bg-slate-50/60 hover:bg-indigo-50/30">{children}</tr>
          ),
          // 由 CodeBlock 自行包裹外层深色容器，避免出现双重 pre 嵌套
          pre: ({ children }) => <>{children}</>,
          code: ({ className, children }) => (
            <CodeBlock className={className}>{children}</CodeBlock>
          ),
          img: ({ src, alt }) => (
            <img
              src={src}
              alt={alt || "技术原理图解"}
              referrerPolicy="no-referrer"
              loading="lazy"
              className="my-2 max-h-[420px] max-w-full rounded-xl border border-slate-200 bg-white object-contain"
            />
          ),
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
