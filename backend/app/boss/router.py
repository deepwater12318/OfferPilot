"""Boss直聘自动化与求职看板 FastAPI 路由入口。

包含两个路由组：
- `boss_router`（`/api/boss`）：策略配置、Chrome 扩展桥接（心跳/预检/暂存/回传）、
  后台 Playwright Worker 控制（抓取/工商补查/批量投递/远程登录窗口）及投递日志查询；
- `kanban_router`（`/api/kanban`）：求职投递看板列表、漏斗统计与卡片 CRUD。
"""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.boss.city_codes import list_supported_cities
from app.boss.kanban_service import (
    create_kanban_application,
    delete_kanban_application,
    list_kanban_board,
    update_kanban_application,
)
from app.boss.schemas import (
    ApplicationCardOut,
    ApplicationCreate,
    ApplicationUpdate,
    BossBatchDeliverRequest,
    BossBatchEvaluateRequest,
    BossCandidateOut,
    BossCandidateUpdate,
    BossCompanyRawSubmitRequest,
    BossConfigOut,
    BossConfigUpdate,
    BossDeliveryLogOut,
    BossEnrichCandidatesRequest,
    BossEvaluateOut,
    BossEvaluateRequest,
    BossFetchCandidatesRequest,
    BossHeartbeatRequest,
    BossImportCookiesOut,
    BossImportCookiesRequest,
    BossLoginActionRequest,
    BossMarkDeliveredOut,
    BossMarkDeliveredRequest,
    BossOpenLoginRequest,
    BossPreflightOut,
    BossRecordActionOut,
    BossRecordActionRequest,
    BossStageCandidateOut,
    BossStageCandidateRequest,
    BossStatusOut,
    BossWorkerStatusOut,
    KanbanBoardOut,
)
from app.boss.service import (
    batch_evaluate_boss_candidates,
    clear_pending_candidates,
    evaluate_boss_job,
    get_boss_preflight,
    get_boss_status,
    get_or_create_boss_config,
    list_boss_candidates,
    list_boss_logs,
    mark_candidate_delivered,
    record_boss_delivery_action,
    record_heartbeat,
    stage_boss_candidate,
    submit_candidate_company_raw,
    to_boss_config_out,
    update_boss_candidate,
    update_boss_config,
)
from app.boss.worker import BossWorkerManager
from app.core.ai_service import build_ai_service


def _get_db(request: Request):
    """获取请求级 SQLAlchemy 数据库会话，并在请求结束时自动关闭。"""
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def _get_worker(request: Request) -> BossWorkerManager:
    """从 FastAPI 全局应用状态获取线程安全的 BossWorkerManager 单例。"""
    return request.app.state.boss_worker


def get_ai_service_dep(request: Request, db: Session = Depends(_get_db)):
    """按当前数据库中的配置与密钥盒构建 AI 服务实例（支持测试覆写依赖）。"""
    return build_ai_service(db, request.app.state.secret_box)


# ==================== Boss 自动化投递与扩展桥接路由 ====================
boss_router = APIRouter(prefix="/api/boss", tags=["boss"])


@boss_router.get("/config", response_model=BossConfigOut)
def api_get_boss_config(db: Session = Depends(_get_db)):
    """读取 Boss 自动化配置与扩展连接状态、今日已发送计数。"""
    cfg = get_or_create_boss_config(db)
    return to_boss_config_out(db, cfg)


@boss_router.put("/config", response_model=BossConfigOut)
def api_update_boss_config(payload: BossConfigUpdate, db: Session = Depends(_get_db)):
    """更新过滤规则、打招呼模板、AI 开关、工商数据源等自动化策略。"""
    return update_boss_config(db, payload)


@boss_router.post("/heartbeat", response_model=BossStatusOut)
def api_boss_heartbeat(payload: BossHeartbeatRequest, db: Session = Depends(_get_db)):
    """接收 Chrome 扩展定时心跳，刷新在线状态与当前页面 URL。"""
    return record_heartbeat(db, payload)


@boss_router.get("/status", response_model=BossStatusOut)
def api_boss_status(db: Session = Depends(_get_db)):
    """查询扩展连接状态、今日配额进度与最近投递动作日志。"""
    return get_boss_status(db)


@boss_router.post("/evaluate", response_model=BossEvaluateOut)
async def api_evaluate_boss_job(
    payload: BossEvaluateRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    """单岗规则过滤 + AI 匹配评估 + 个性化招呼语生成（可选是否落库）。"""
    return await evaluate_boss_job(db, ai_service, payload)


@boss_router.post("/record-action", response_model=BossRecordActionOut)
def api_record_boss_action(payload: BossRecordActionRequest, db: Session = Depends(_get_db)):
    """记录单次投递动作（greeted / image_sent / risk_paused 等）并联动更新看板阶段。"""
    return record_boss_delivery_action(db, payload)


@boss_router.get("/logs", response_model=list[BossDeliveryLogOut])
def api_list_boss_logs(limit: int = 50, db: Session = Depends(_get_db)):
    """按时间倒序分页查看 Boss 投递审计日志。"""
    return list_boss_logs(db, limit=limit)


@boss_router.get("/cities")
def api_list_boss_cities():
    """返回支持按城市编码搜索的 Boss直聘城市列表。"""
    return list_supported_cities()


@boss_router.get("/preflight", response_model=BossPreflightOut)
def api_get_boss_preflight(db: Session = Depends(_get_db)):
    """Chrome 扩展抓取前预检：下发已处理岗位 ID、黑名单关键词与今日配额。"""
    return get_boss_preflight(db)


@boss_router.get("/worker/status", response_model=BossWorkerStatusOut)
def api_get_worker_status(worker: BossWorkerManager = Depends(_get_worker)):
    """轮询后台 Playwright Worker 实时状态机、进度、事件日志与登录窗快照状态。"""
    return worker.get_status()


@boss_router.post("/worker/open-login", response_model=BossWorkerStatusOut)
def api_open_worker_login(
    payload: BossOpenLoginRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    """启动 Boss / 企查查 / 爱企查远程交互登录窗口（供前端预览截图并操作滑块/扫码）。"""
    return worker.open_login_window(payload.target)


@boss_router.post("/worker/close-login", response_model=BossWorkerStatusOut)
def api_close_worker_login(
    mark_authenticated: bool = True,
    worker: BossWorkerManager = Depends(_get_worker),
):
    """关闭交互登录窗口，并按需写入本地会话已就绪标记。"""
    return worker.close_login_window(mark_authenticated=mark_authenticated)


@boss_router.get("/worker/login-screen")
def api_get_worker_login_screen(worker: BossWorkerManager = Depends(_get_worker)):
    """获取当前登录窗口的实时 JPEG 画面帧（禁用缓存以保证实时性）。"""
    screenshot = worker.get_login_screenshot()
    if not screenshot:
        raise HTTPException(status_code=404, detail="当前无可用的登录画面截图")
    return Response(
        content=screenshot,
        media_type="image/jpeg",
        headers={"Cache-Control": "no-store"},
    )


@boss_router.post("/worker/login-action", response_model=BossWorkerStatusOut)
def api_dispatch_worker_login_action(
    payload: BossLoginActionRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    """将前端用户在远程画面上的点击、拖拽滑块、输入等操作投递到浏览器线程执行。"""
    return worker.dispatch_login_action(payload)


@boss_router.post("/worker/import-cookies", response_model=BossImportCookiesOut)
def api_import_worker_cookies(
    payload: BossImportCookiesRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    """从请求头或 Chrome 扩展导入 Cookie 并注入 Playwright 持久化上下文。"""
    return worker.import_cookies(payload)


@boss_router.post("/worker/stop", response_model=BossWorkerStatusOut)
def api_stop_worker(worker: BossWorkerManager = Depends(_get_worker)):
    """向正在运行的后台 Worker 发送安全停止信号（当前条目完成后退出）。"""
    return worker.stop()


@boss_router.get("/candidates", response_model=list[BossCandidateOut])
def api_list_boss_candidates(
    batch_id: str | None = "latest",
    status_filter: str | None = None,
    limit: int = 50,
    db: Session = Depends(_get_db),
):
    """按批次（默认最新批次）与状态筛选待确认候选岗位池。"""
    return list_boss_candidates(db, batch_id=batch_id, status_filter=status_filter, limit=limit)


@boss_router.post("/candidates/fetch", response_model=BossWorkerStatusOut)
def api_fetch_boss_candidates(
    payload: BossFetchCandidatesRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    """触发后台 Worker 自动抓取 Boss 推荐岗位并按配置联动工商核查。"""
    return worker.start_fetch_batch(payload)


@boss_router.post("/candidates/enrich", response_model=BossWorkerStatusOut)
def api_enrich_boss_candidates(
    payload: BossEnrichCandidatesRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    """触发后台 Worker 为候选岗位补查企查查/爱企查工商参保信息。"""
    return worker.start_enrich_candidates(payload)


@boss_router.post("/candidates/batch-deliver", response_model=BossWorkerStatusOut)
def api_batch_deliver_candidates(
    payload: BossBatchDeliverRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    """按人工勾选的候选列表与修改后的招呼语执行后台批量投递（支持 Dry-Run）。"""
    return worker.start_batch_deliver(payload)


@boss_router.patch("/candidates/{candidate_id}", response_model=BossCandidateOut)
def api_update_boss_candidate(
    candidate_id: int,
    payload: BossCandidateUpdate,
    db: Session = Depends(_get_db),
):
    """修改单条候选岗位的招呼语、跳过状态或一键拉黑对应公司。"""
    return update_boss_candidate(db, candidate_id, payload)


@boss_router.post("/candidates/clear")
def api_clear_boss_candidates(batch_id: str | None = None, db: Session = Depends(_get_db)):
    """清理未投递的历史候选岗位（pending / failed / skipped）。"""
    deleted = clear_pending_candidates(db, batch_id=batch_id)
    return {"deleted": deleted}


@boss_router.post("/candidates/stage", response_model=BossStageCandidateOut)
async def api_stage_boss_candidate(
    payload: BossStageCandidateRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    """Chrome 扩展端抓取岗位入池：去重 + 规则校验 + 可选延迟 AI 评估（defer_ai）。"""
    return await stage_boss_candidate(db, ai_service, payload)


@boss_router.post("/candidates/batch-evaluate", response_model=list[BossCandidateOut])
async def api_batch_evaluate_boss_candidates(
    payload: BossBatchEvaluateRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    """对扩展端 `defer_ai=True` 入池的候选岗位执行并发 AI 评分与招呼语生成。"""
    return await batch_evaluate_boss_candidates(db, ai_service, payload)


@boss_router.post("/candidates/{candidate_id}/company-raw", response_model=BossCandidateOut)
def api_submit_candidate_company_raw(
    candidate_id: int,
    payload: BossCompanyRawSubmitRequest,
    db: Session = Depends(_get_db),
):
    """接收扩展端代查回传的企查查/爱企查页面原文，解析入库并自动回填同批次同公司候选。"""
    return submit_candidate_company_raw(db, candidate_id, payload)


@boss_router.post("/candidates/{candidate_id}/mark-delivered", response_model=BossMarkDeliveredOut)
def api_mark_candidate_delivered(
    candidate_id: int,
    payload: BossMarkDeliveredRequest,
    db: Session = Depends(_get_db),
):
    """接收扩展端本地完成打招呼后的状态回传，同步更新候选状态、配额与看板阶段。"""
    return mark_candidate_delivered(db, candidate_id, payload)


# ==================== 求职投递看板（Kanban）路由 ====================
kanban_router = APIRouter(prefix="/api/kanban", tags=["kanban"])


@kanban_router.get("/board", response_model=KanbanBoardOut)
def api_get_kanban_board(source: str | None = None, q: str | None = None, db: Session = Depends(_get_db)):
    """获取投递看板全量漏斗统计与按条件过滤后的卡片列表。"""
    return list_kanban_board(db, source=source, query=q)


@kanban_router.post("/applications", response_model=ApplicationCardOut, status_code=status.HTTP_201_CREATED)
def api_create_kanban_application(payload: ApplicationCreate, db: Session = Depends(_get_db)):
    """在看板中手工新建官网/内推/Boss 投递卡片。"""
    return create_kanban_application(db, payload)


@kanban_router.patch("/applications/{application_id}", response_model=ApplicationCardOut)
def api_update_kanban_application(
    application_id: int, payload: ApplicationUpdate, db: Session = Depends(_get_db)
):
    """更新看板卡片的求职阶段、简历版本、面试时间或复盘备注。"""
    return update_kanban_application(db, application_id, payload)


@kanban_router.delete("/applications/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_kanban_application(application_id: int, db: Session = Depends(_get_db)):
    """从看板移除指定投递记录。"""
    delete_kanban_application(db, application_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
