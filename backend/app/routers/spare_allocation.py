"""配件适配批次入口：按维修单的配件申请检索批次、生成选件凭据并办理申领。

这些是固定路径，必须注册在通用 `/{module}` 动态路由之前，否则
`/api/spare_part/batches` 会被当成 `entry_id=batches` 的资源查询。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.schemas import ActionResult
from app.services import service_for
from app.services.spare_allocation import (
    CLAIM_MODE_FORMAL,
    CLAIM_MODE_HOLD,
    claim_detail,
    create_selection,
    list_claims,
    list_selections,
    modify_application,
    release_claim,
    screen_batches,
    submit_claim,
)

router = APIRouter(prefix="/api", tags=["配件适配批次"])


class BatchSelectPayload(BaseModel):
    repair_order_id: int
    part_id: int
    equipment: str | None = None
    spec: str | None = None
    name: str | None = None


class ClaimPayload(BaseModel):
    credential_id: str | None = None
    part_id: int | None = None
    mode: str = Field(default=CLAIM_MODE_HOLD)
    quantity: int | None = None


class ApplicationUpdatePayload(BaseModel):
    credential_id: str
    part_id: int | None = None
    name: str | None = None
    spec: str | None = None
    quantity: int | None = None


@router.get("/spare_part/batches", response_model=dict)
def screen_spare_batches(
    repair_order_id: int = Query(..., description="维修单 id"),
    equipment: str | None = Query(default=None, description="设备编号，默认取维修单申请"),
    spec: str | None = Query(default=None, description="原规格型号，默认取维修单申请"),
    name: str | None = Query(default=None, description="配件名称，默认取维修单申请"),
) -> dict[str, Any]:
    result, message = screen_batches(
        repair_order_id, equipment=equipment, spec=spec, name=name
    )
    if result is None:
        raise HTTPException(status_code=404, detail=message)
    result["message"] = message
    return result


@router.post("/spare_part/batches/select", response_model=ActionResult)
def select_spare_batch(payload: BatchSelectPayload) -> ActionResult:
    entry, message = create_selection(
        payload.repair_order_id,
        payload.part_id,
        equipment=payload.equipment,
        spec=payload.spec,
        name=payload.name,
    )
    return ActionResult(ok=entry is not None, message=message, entry=entry)


@router.get("/repair_order/{repair_order_id}/spare-batches", response_model=dict)
def screen_spare_batches_for_order(
    repair_order_id: int,
    equipment: str | None = Query(default=None),
    spec: str | None = Query(default=None),
    name: str | None = Query(default=None),
) -> dict[str, Any]:
    result, message = screen_batches(
        repair_order_id, equipment=equipment, spec=spec, name=name
    )
    if result is None:
        raise HTTPException(status_code=404, detail=message)
    result["message"] = message
    return result


@router.get("/repair_order/{repair_order_id}/spare-selections", response_model=list[dict])
def get_order_selections(repair_order_id: int) -> list[dict[str, Any]]:
    return list_selections(repair_order_id)


@router.post("/repair_order/{repair_order_id}/spare-claims", response_model=ActionResult)
def create_order_claim(repair_order_id: int, payload: ClaimPayload) -> ActionResult:
    claim, occupied, message = submit_claim(
        repair_order_id,
        credential_id=payload.credential_id,
        part_id=payload.part_id,
        mode=payload.mode,
        quantity=payload.quantity,
    )
    return ActionResult(ok=occupied, message=message, entry=claim)


@router.get("/repair_order/{repair_order_id}/spare-claims", response_model=list[dict])
def get_order_claims(
    repair_order_id: int,
    state: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return list_claims(repair_order_id=repair_order_id, state=state)


@router.patch("/repair_order/{repair_order_id}/spare-application", response_model=ActionResult)
def update_order_application(
    repair_order_id: int, payload: ApplicationUpdatePayload
) -> ActionResult:
    entry, ok, message = modify_application(
        repair_order_id,
        credential_id=payload.credential_id,
        part_id=payload.part_id,
        name=payload.name,
        spec=payload.spec,
        quantity=payload.quantity,
    )
    return ActionResult(ok=ok, message=message, entry=entry)


@router.get("/part-claim", response_model=list[dict])
def get_claims(
    repair_order_id: int | None = Query(default=None),
    batch_no: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> list[dict[str, Any]]:
    return list_claims(repair_order_id=repair_order_id, batch_no=batch_no, state=status)


@router.get("/part-claim/{claim_id}", response_model=dict)
def get_claim(claim_id: int) -> dict[str, Any]:
    detail = claim_detail(claim_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"申领详情 {claim_id} 不存在")
    return detail


@router.post("/part-claim/{claim_id}/release", response_model=ActionResult)
def release(claim_id: int) -> ActionResult:
    claim, ok, message = release_claim(claim_id)
    return ActionResult(ok=ok, message=message, entry=claim)
