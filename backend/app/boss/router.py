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
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


def _get_worker(request: Request) -> BossWorkerManager:
    return request.app.state.boss_worker


def get_ai_service_dep(request: Request, db: Session = Depends(_get_db)):
    return build_ai_service(db, request.app.state.secret_box)


boss_router = APIRouter(prefix="/api/boss", tags=["boss"])


@boss_router.get("/config", response_model=BossConfigOut)
def api_get_boss_config(db: Session = Depends(_get_db)):
    cfg = get_or_create_boss_config(db)
    return to_boss_config_out(db, cfg)


@boss_router.put("/config", response_model=BossConfigOut)
def api_update_boss_config(payload: BossConfigUpdate, db: Session = Depends(_get_db)):
    return update_boss_config(db, payload)


@boss_router.post("/heartbeat", response_model=BossStatusOut)
def api_boss_heartbeat(payload: BossHeartbeatRequest, db: Session = Depends(_get_db)):
    return record_heartbeat(db, payload)


@boss_router.get("/status", response_model=BossStatusOut)
def api_boss_status(db: Session = Depends(_get_db)):
    return get_boss_status(db)


@boss_router.post("/evaluate", response_model=BossEvaluateOut)
async def api_evaluate_boss_job(
    payload: BossEvaluateRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    return await evaluate_boss_job(db, ai_service, payload)


@boss_router.post("/record-action", response_model=BossRecordActionOut)
def api_record_boss_action(payload: BossRecordActionRequest, db: Session = Depends(_get_db)):
    return record_boss_delivery_action(db, payload)


@boss_router.get("/logs", response_model=list[BossDeliveryLogOut])
def api_list_boss_logs(limit: int = 50, db: Session = Depends(_get_db)):
    return list_boss_logs(db, limit=limit)


@boss_router.get("/cities")
def api_list_boss_cities():
    return list_supported_cities()


@boss_router.get("/preflight", response_model=BossPreflightOut)
def api_get_boss_preflight(db: Session = Depends(_get_db)):
    return get_boss_preflight(db)


@boss_router.get("/worker/status", response_model=BossWorkerStatusOut)
def api_get_worker_status(worker: BossWorkerManager = Depends(_get_worker)):
    return worker.get_status()


@boss_router.post("/worker/open-login", response_model=BossWorkerStatusOut)
def api_open_worker_login(
    payload: BossOpenLoginRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    return worker.open_login_window(payload.target)


@boss_router.post("/worker/close-login", response_model=BossWorkerStatusOut)
def api_close_worker_login(
    mark_authenticated: bool = True,
    worker: BossWorkerManager = Depends(_get_worker),
):
    return worker.close_login_window(mark_authenticated=mark_authenticated)


@boss_router.get("/worker/login-screen")
def api_get_worker_login_screen(worker: BossWorkerManager = Depends(_get_worker)):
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
    return worker.dispatch_login_action(payload)


@boss_router.post("/worker/import-cookies", response_model=BossImportCookiesOut)
def api_import_worker_cookies(
    payload: BossImportCookiesRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    return worker.import_cookies(payload)


@boss_router.post("/worker/stop", response_model=BossWorkerStatusOut)
def api_stop_worker(worker: BossWorkerManager = Depends(_get_worker)):
    return worker.stop()


@boss_router.get("/candidates", response_model=list[BossCandidateOut])
def api_list_boss_candidates(
    batch_id: str | None = "latest",
    status_filter: str | None = None,
    limit: int = 50,
    db: Session = Depends(_get_db),
):
    return list_boss_candidates(db, batch_id=batch_id, status_filter=status_filter, limit=limit)


@boss_router.post("/candidates/fetch", response_model=BossWorkerStatusOut)
def api_fetch_boss_candidates(
    payload: BossFetchCandidatesRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    return worker.start_fetch_batch(payload)


@boss_router.post("/candidates/enrich", response_model=BossWorkerStatusOut)
def api_enrich_boss_candidates(
    payload: BossEnrichCandidatesRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    return worker.start_enrich_candidates(payload)


@boss_router.post("/candidates/batch-deliver", response_model=BossWorkerStatusOut)
def api_batch_deliver_candidates(
    payload: BossBatchDeliverRequest,
    worker: BossWorkerManager = Depends(_get_worker),
):
    return worker.start_batch_deliver(payload)


@boss_router.patch("/candidates/{candidate_id}", response_model=BossCandidateOut)
def api_update_boss_candidate(
    candidate_id: int,
    payload: BossCandidateUpdate,
    db: Session = Depends(_get_db),
):
    return update_boss_candidate(db, candidate_id, payload)


@boss_router.post("/candidates/clear")
def api_clear_boss_candidates(batch_id: str | None = None, db: Session = Depends(_get_db)):
    deleted = clear_pending_candidates(db, batch_id=batch_id)
    return {"deleted": deleted}


@boss_router.post("/candidates/stage", response_model=BossStageCandidateOut)
async def api_stage_boss_candidate(
    payload: BossStageCandidateRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    return await stage_boss_candidate(db, ai_service, payload)


@boss_router.post("/candidates/batch-evaluate", response_model=list[BossCandidateOut])
async def api_batch_evaluate_boss_candidates(
    payload: BossBatchEvaluateRequest,
    db: Session = Depends(_get_db),
    ai_service=Depends(get_ai_service_dep),
):
    return await batch_evaluate_boss_candidates(db, ai_service, payload)


@boss_router.post("/candidates/{candidate_id}/company-raw", response_model=BossCandidateOut)
def api_submit_candidate_company_raw(
    candidate_id: int,
    payload: BossCompanyRawSubmitRequest,
    db: Session = Depends(_get_db),
):
    return submit_candidate_company_raw(db, candidate_id, payload)


@boss_router.post("/candidates/{candidate_id}/mark-delivered", response_model=BossMarkDeliveredOut)
def api_mark_candidate_delivered(
    candidate_id: int,
    payload: BossMarkDeliveredRequest,
    db: Session = Depends(_get_db),
):
    return mark_candidate_delivered(db, candidate_id, payload)


kanban_router = APIRouter(prefix="/api/kanban", tags=["kanban"])


@kanban_router.get("/board", response_model=KanbanBoardOut)
def api_get_kanban_board(source: str | None = None, q: str | None = None, db: Session = Depends(_get_db)):
    return list_kanban_board(db, source=source, query=q)


@kanban_router.post("/applications", response_model=ApplicationCardOut, status_code=status.HTTP_201_CREATED)
def api_create_kanban_application(payload: ApplicationCreate, db: Session = Depends(_get_db)):
    return create_kanban_application(db, payload)


@kanban_router.patch("/applications/{application_id}", response_model=ApplicationCardOut)
def api_update_kanban_application(
    application_id: int, payload: ApplicationUpdate, db: Session = Depends(_get_db)
):
    return update_kanban_application(db, application_id, payload)


@kanban_router.delete("/applications/{application_id}", status_code=status.HTTP_204_NO_CONTENT)
def api_delete_kanban_application(application_id: int, db: Session = Depends(_get_db)):
    delete_kanban_application(db, application_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
