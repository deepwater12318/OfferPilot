from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.orm import Session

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
    BossConfigOut,
    BossConfigUpdate,
    BossDeliveryLogOut,
    BossEvaluateOut,
    BossEvaluateRequest,
    BossHeartbeatRequest,
    BossRecordActionOut,
    BossRecordActionRequest,
    BossStatusOut,
    KanbanBoardOut,
)
from app.boss.service import (
    evaluate_boss_job,
    get_boss_status,
    get_or_create_boss_config,
    list_boss_logs,
    record_boss_delivery_action,
    record_heartbeat,
    to_boss_config_out,
    update_boss_config,
)
from app.core.ai_service import build_ai_service


def _get_db(request: Request):
    session_local = request.app.state.session_local
    db = session_local()
    try:
        yield db
    finally:
        db.close()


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
