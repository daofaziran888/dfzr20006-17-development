"""演练占用清单 API：新增、批量确认、批排/续排、开演、核销、培训待办。

固定 /api/drill-occupancy/ 前缀，必须在通用 /api/{module} 资源路由之前注册。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, Query

from app.schemas import ActionResult
from app.services import drill_occupancy as svc

router = APIRouter(prefix="/api/drill-occupancy", tags=["演练占用清单"])


# ---- 清单 ----

@router.get("/lists")
def list_lists() -> dict[str, Any]:
    return svc.list_occupancy_lists()


@router.post("/lists", response_model=ActionResult)
def create_list(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    result = svc.create_occupancy_list(payload)
    return ActionResult(ok=bool(result.get("ok")), message=str(result.get("message", "")),
                        entry=result.get("entry"), detail=result)


@router.get("/lists/{list_id}")
def get_list(list_id: int) -> dict[str, Any]:
    entry = svc.get_occupancy_list(list_id)
    if entry is None:
        return {"ok": False, "message": f"演练占用清单 {list_id} 不存在"}
    return {"ok": True, "entry": entry}


@router.post("/lists/{list_id}/confirm", response_model=ActionResult)
def confirm_list(list_id: int,
                 payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    result = svc.confirm_occupancy_list(list_id, payload.get("subjects"))
    return ActionResult(ok=bool(result.get("ok")), message=str(result.get("message", "")),
                        entry=result.get("entry"), detail=result)


@router.get("/lists/{list_id}/status")
def list_status(list_id: int) -> dict[str, Any]:
    return svc.occupancy_status(list_id)


@router.get("/lists/{list_id}/sessions")
def list_sessions(list_id: int,
                  mine_id: int | None = Query(default=None),
                  subject: str | None = Query(default=None),
                  status: str | None = Query(default=None)) -> dict[str, Any]:
    return svc.list_sessions(list_id, mine_id=mine_id, subject=subject, status=status)


@router.get("/lists/{list_id}/receipts")
def list_receipts(list_id: int, mine_id: int | None = Query(default=None)) -> dict[str, Any]:
    return svc.list_receipts(list_id, mine_id=mine_id)


@router.get("/lists/{list_id}/conflicts")
def list_conflicts(list_id: int) -> dict[str, Any]:
    return svc.list_conflicts(list_id)


# ---- 批排 / 续排 ----

@router.post("/lists/{list_id}/schedule", response_model=ActionResult)
def schedule(list_id: int,
             payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """批排场次：请求逐条办理，部分失败后返回未安排科目供续排。"""
    requests = payload.get("requests") or payload.get("items") or []
    result = svc.schedule_occupancy_list(list_id, requests)
    return ActionResult(ok=bool(result.get("ok")), message=str(result.get("message", "")),
                        detail=result)


@router.post("/lists/{list_id}/resume", response_model=ActionResult)
def resume(list_id: int,
           payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """续排尚未安排的科目；已开演的分矿回执保持不变。"""
    requests = payload.get("requests")
    result = svc.resume_occupancy_list(list_id, requests)
    return ActionResult(ok=bool(result.get("ok")), message=str(result.get("message", "")),
                        detail=result)


# ---- 场次 ----

@router.get("/sessions")
def sessions(mine_id: int | None = Query(default=None),
             subject: str | None = Query(default=None),
             status: str | None = Query(default=None)) -> dict[str, Any]:
    return svc.list_sessions(None, mine_id=mine_id, subject=subject, status=status)


@router.post("/sessions/{session_id}/start", response_model=ActionResult)
def start(session_id: int,
          payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    result = svc.start_session(session_id, payload.get("mine_ids"))
    return ActionResult(ok=bool(result.get("ok")), message=str(result.get("message", "")),
                        detail=result)


@router.post("/sessions/{session_id}/join", response_model=ActionResult)
def join(session_id: int,
         payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """名册确认后加入同一场共用演练（乙加入甲已领取的联络场次）。"""
    mine_id = payload.get("mine_id")
    if mine_id is None:
        return ActionResult(ok=False, message="缺少 mine_id")
    result = svc.join_session(session_id, int(mine_id))
    return ActionResult(ok=bool(result.get("ok")), message=str(result.get("message", "")),
                        detail=result)


@router.get("/sessions/{session_id}/attendance")
def attendance(session_id: int) -> dict[str, Any]:
    """共用科目执行后按矿核对参演人员。"""
    return svc.session_attendance(session_id)


# ---- 演练记录核销 ----

@router.post("/records/consume", response_model=ActionResult)
def consume(payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """演练记录消费演练占用清单，核销实际执行并同步缺席到培训待办。"""
    result = svc.consume_session(payload)
    return ActionResult(ok=bool(result.get("ok")), message=str(result.get("message", "")),
                        entry=result.get("entry"), detail=result)


# ---- 参演名册 ----

@router.get("/rosters")
def rosters(mine_id: int | None = Query(default=None)) -> dict[str, Any]:
    return svc.list_rosters(mine_id)


@router.post("/rosters/{roster_id}/confirm", response_model=ActionResult)
def confirm_roster(roster_id: int,
                   payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    result = svc.confirm_roster(roster_id, payload.get("names"), payload.get("subjects"))
    return ActionResult(ok=bool(result.get("ok")), message=str(result.get("message", "")),
                        entry=result.get("entry"))


# ---- 安全培训待办 ----

@router.get("/training-todos")
def training_todos(mine_id: int | None = Query(default=None),
                   subject: str | None = Query(default=None),
                   status: str | None = Query(default=None)) -> dict[str, Any]:
    return svc.list_training_todos(mine_id=mine_id, subject=subject, status=status)


@router.post("/training-todos/{todo_id}/arrange", response_model=ActionResult)
def arrange_training(todo_id: int,
                     payload: dict[str, Any] = Body(default_factory=dict)) -> ActionResult:
    """培训员按实际矿与科目安排补训。"""
    trainer = str(payload.get("trainer") or "")
    result = svc.arrange_training(
        todo_id, trainer,
        arranged_for=str(payload.get("arranged_for") or ""),
        mine_id=payload.get("mine_id"),
        subject=payload.get("subject"),
    )
    return ActionResult(ok=bool(result.get("ok")), message=str(result.get("message", "")),
                        entry=result.get("entry"))
