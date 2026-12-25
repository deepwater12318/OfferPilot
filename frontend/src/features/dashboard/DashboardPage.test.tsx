/**
 * 工作台总览页（DashboardPage）前端测试：覆盖核心数据汇总展示、弹窗快捷录入目标 JD 及接口异常中文报错提示。
 *
 * Mock/Fixture 策略：
 * - 通过 vi.stubGlobal("fetch", ...) 模拟 /api/core/dashboard/summary 与 /api/core/jobs 接口响应，使用 MemoryRouter 包裹页面。
 */
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { DashboardPage } from "./DashboardPage";

const INITIAL_SUMMARY = {
  resume_version_count: 2,
  job_count: 1,
  application_count: 3,
  stage_counts: { interviewing: 1 },
  recent_jobs: [
    {
      id: 10,
      source: "manual",
      external_job_id: null,
      company: "蚂蚁集团",
      title: "Java 资深工程师",
      salary_range: "35-55K",
      city: "杭州",
      hr_name: "",
      hr_active_text: "",
      jd_text: "负责分布式事务架构",
      track: "java_backend",
      match_score: 88,
      missing_keywords: [],
      url: "",
      created_at: "2026-11-21T10:00:00Z",
    },
  ],
  recent_versions: [
    {
      id: 5,
      resume_id: 1,
      version_name: "Java 后端高并发版",
      render_mode: "template",
      template_id: "classic_minimal",
      has_exported_image: true,
      has_exported_pdf: false,
      updated_at: "2026-11-21T10:00:00Z",
    },
  ],
};

// 工作台总览页测试集
describe("DashboardPage", () => {
  // 验证工作台正确渲染简历/岗位汇总与长图导出标识，且通过弹窗新增 JD 后实时刷新最近岗位列表
  it("renders dashboard summary and creates a new JD via modal", async () => {
    let jobCreated = false;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/core/dashboard/summary")) {
        return new Response(
          JSON.stringify(
            jobCreated
              ? {
                  ...INITIAL_SUMMARY,
                  job_count: 2,
                  recent_jobs: [
                    {
                      ...INITIAL_SUMMARY.recent_jobs[0],
                      id: 11,
                      company: "字节跳动",
                      title: "Java 后端",
                      salary_range: "30-50K",
                    },
                    ...INITIAL_SUMMARY.recent_jobs,
                  ],
                }
              : INITIAL_SUMMARY
          ),
          { status: 200 }
        );
      }
      if (url.endsWith("/api/core/jobs") && init?.method === "POST") {
        jobCreated = true;
        return new Response(
          JSON.stringify({
            id: 11,
            source: "manual",
            external_job_id: null,
            company: "字节跳动",
            title: "Java 后端",
            salary_range: "30-50K",
            city: "",
            hr_name: "",
            hr_active_text: "",
            jd_text: "熟悉 Spring Boot 和 Redis",
            track: "java_backend",
            match_score: null,
            missing_keywords: [],
            url: "",
            created_at: "2026-11-21T10:05:00Z",
          }),
          { status: 201 }
        );
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText("Java 资深工程师 · 蚂蚁集团")).toBeInTheDocument()
    );
    expect(screen.getByText("2 份")).toBeInTheDocument();
    expect(screen.getByText("Java 后端高并发版")).toBeInTheDocument();
    expect(screen.getByText(/已导出高清长图/)).toBeInTheDocument();

    await userEvent.click(screen.getByRole("button", { name: "+ 粘贴导入目标 JD" }));
    await userEvent.type(screen.getByPlaceholderText(/公司名称/), "字节跳动");
    await userEvent.type(screen.getByPlaceholderText(/岗位名称/), "Java 后端");
    await userEvent.type(screen.getByPlaceholderText(/薪资范围/), "30-50K");
    await userEvent.type(screen.getByPlaceholderText(/粘贴完整职位描述/), "熟悉 Spring Boot 和 Redis");
    await userEvent.click(screen.getByRole("button", { name: "保存到 JD 池" }));

    await waitFor(() =>
      expect(screen.getByText("Java 后端 · 字节跳动")).toBeInTheDocument()
    );
  });

  // 验证总览接口加载失败（500）与新建 JD 参数校验失败（422）均展示明确中文错误信息
  it("displays clear Chinese error messages on summary fetch failure and JD creation failure", async () => {
    let summaryCalls = 0;
    const fetchMock = vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const url = String(input);
      if (url.endsWith("/api/core/dashboard/summary")) {
        summaryCalls += 1;
        if (summaryCalls === 1) {
          return new Response(JSON.stringify({ detail: "数据库未就绪" }), { status: 500 });
        }
        return new Response(JSON.stringify(INITIAL_SUMMARY), { status: 200 });
      }
      if (url.endsWith("/api/core/jobs") && init?.method === "POST") {
        return new Response(JSON.stringify({ detail: "JD 保存参数错误" }), { status: 422 });
      }
      return new Response("{}", { status: 200 });
    });
    vi.stubGlobal("fetch", fetchMock);

    render(
      <MemoryRouter>
        <DashboardPage />
      </MemoryRouter>
    );

    await waitFor(() =>
      expect(screen.getByText(/加载工作台总览失败/)).toBeInTheDocument()
    );

    await userEvent.click(screen.getByRole("button", { name: "+ 粘贴导入目标 JD" }));
    await userEvent.type(screen.getByPlaceholderText(/公司名称/), "字节跳动");
    await userEvent.type(screen.getByPlaceholderText(/岗位名称/), "Java 后端");
    await userEvent.type(screen.getByPlaceholderText(/粘贴完整职位描述/), "JD 正文");
    await userEvent.click(screen.getByRole("button", { name: "保存到 JD 池" }));

    await waitFor(() =>
      expect(screen.getByText(/保存 JD 失败/)).toBeInTheDocument()
    );
  });
});
