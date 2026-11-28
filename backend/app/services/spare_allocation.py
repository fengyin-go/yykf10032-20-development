"""配件适配批次与选件凭据领域逻辑。

一个维修单提出配件申请（名称 + 原规格 + 适用设备），维修班组先筛选出
设备与规格都匹配、且仍有可用数量的配件批次，挑选后生成「选件凭据」；
再用凭据提交「确认留用」或「正式领用」。

并发约束：一张批次的数量由「已占用数量（留用）」和「已出库数量（正式领用）」
共同扣减，两者之和不得超过现有数量。所有写操作都走同一把锁，保证两个班组
同时提交时只有一方能真正占有最后一件，另一方进入「待释放」。

锁定策略：正式领用是最终办理动作，优先于软性的留用确认。并发时正式领用
会把同批次其他工单的留用确认转为「待释放」，绝不重复出库。
"""
from __future__ import annotations

import threading
from datetime import datetime
from typing import Any

from app.store import store

# FastAPI 的同步接口在线程池里执行，两个班组并发提交时必须串行化库存判断。
ALLOCATION_LOCK = threading.RLock()

SELECTION_MODULE = "part_selection"
CLAIM_MODULE = "part_claim"

CLAIM_MODE_HOLD = "hold"
CLAIM_MODE_FORMAL = "claim"
MODE_LABELS = {CLAIM_MODE_HOLD: "确认留用", CLAIM_MODE_FORMAL: "正式领用"}

# 占着库存、但还没正式出库的申领状态。
PENDING_STATES = ("留用中", "待释放")


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _next_id(module: str) -> int:
    return max((int(row.get("id", 0)) for row in store.rows(module)), default=0) + 1


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return default


def _text(value: Any) -> str:
    return str(value or "").strip()


def _code(prefix: str, number: int) -> str:
    return f"{prefix}-{number:04d}"


def _find_repair_order(repair_order_id: int) -> dict[str, Any] | None:
    return store.find("repair_order", int(repair_order_id))


def _find_batch(part_id: int | str | None) -> dict[str, Any] | None:
    if part_id in (None, ""):
        return None
    try:
        return store.find("spare_part", int(part_id))
    except (TypeError, ValueError):
        return None


def _find_batch_by_no(batch_no: str) -> dict[str, Any] | None:
    for row in store.rows("spare_part"):
        if _text(row.get("批次号")) == _text(batch_no):
            return row
    return None


def _find_selection(credential: int | str | None) -> dict[str, Any] | None:
    if credential in (None, ""):
        return None
    text = str(credential).strip()
    for row in store.rows(SELECTION_MODULE):
        if text in (str(row.get("id")), _text(row.get("凭据号"))):
            return row
    return None


def application_of(order: dict[str, Any]) -> dict[str, Any]:
    """读取维修单上的原始配件申请；筛选和换批次都不会清空这些字段。"""
    equipment = _text(order.get("设备编号")) or _text(order.get("关联故障"))
    return {
        "设备编号": equipment,
        "配件名称": _text(order.get("申请配件名称")),
        "规格型号": _text(order.get("申请配件规格")),
        "申请数量": _as_int(order.get("申请数量"), 1) or 1,
        "办理状态": _text(order.get("配件办理状态")) or "未申请",
        "已分配批次": _text(order.get("已分配批次")),
        "选件凭据": _text(order.get("选件凭据")),
    }


def batch_available(row: dict[str, Any]) -> int:
    """批次仍可被新申请占用的数量。

    `现有数量` 是当前在手库存（出库时扣减），`已占用数量` 是留用软占；
    `已出库数量` 只作累计审计，不再重复扣减库存。
    """
    stock = _as_int(row.get("现有数量"))
    held = _as_int(row.get("已占用数量"))
    return max(stock - held, 0)


def batch_eligible(row: dict[str, Any], equipment: str, spec: str) -> bool:
    """设备、原规格一致，且批次没有停用/冻结的批次才可作替代结果。

    这里只判断“能不能作为替代件”；是否还有货由调用方用 batch_available 判断，
    这样已被占用（但设备规格合适）的批次在提交阶段能给出“待释放”，而不是“不符”。
    """
    if not equipment or not spec:
        return False
    if _text(row.get("适用设备")) != equipment:
        return False
    if _text(row.get("规格型号")).casefold() != spec.casefold():
        return False
    if _text(row.get("status")) == "已停用":
        return False
    if _text(row.get("批次状态")) == "已停用":
        return False
    return True


def _candidate_view(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row.get("id"),
        "配件编号": row.get("配件编号"),
        "配件名称": row.get("配件名称"),
        "适用设备": row.get("适用设备"),
        "规格型号": row.get("规格型号"),
        "批次号": row.get("批次号"),
        "批次状态": row.get("批次状态"),
        "现有数量": _as_int(row.get("现有数量")),
        "已占用数量": _as_int(row.get("已占用数量")),
        "已出库数量": _as_int(row.get("已出库数量")),
        "可用数量": batch_available(row),
        "存放位置": row.get("存放位置"),
        "占用工单": row.get("占用工单") or "",
    }


def screen_batches(
    repair_order_id: int,
    *,
    equipment: str | None = None,
    spec: str | None = None,
    name: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """按维修单的配件申请筛出可用替代批次。

    设备和原规格可以由查询条件覆盖（配件查询列表直接检索），
    但维修单必须存在，且原始申请字段不会被改写。
    """
    order = _find_repair_order(repair_order_id)
    if order is None:
        return None, f"维修单 {repair_order_id} 不存在或已归档"

    application = application_of(order)
    target_equipment = _text(equipment) or application["设备编号"]
    target_spec = _text(spec) or application["规格型号"]
    target_name = _text(name) or application["配件名称"]
    if not target_equipment or not target_spec:
        return None, "维修单缺少配件申请的设备或原规格，无法筛选适配批次"

    items: list[dict[str, Any]] = []
    for row in store.rows("spare_part"):
        if target_name and target_name.casefold() not in _text(row.get("配件名称")).casefold():
            continue
        if not batch_eligible(row, target_equipment, target_spec):
            continue
        # 已停用/冻结的批次不能作为替代结果；仍有可用量的才进入候选。
        if _text(row.get("批次状态")) != "可用":
            continue
        view = _candidate_view(row)
        if view["可用数量"] <= 0:
            continue
        items.append(view)
    items.sort(key=lambda item: int(item.get("id") or 0))

    return {
        "repair_order": {
            "id": order.get("id"),
            "维修班组": order.get("维修班组"),
            "维修人员": order.get("维修人员"),
        },
        "application": {
            "设备编号": application["设备编号"],
            "配件名称": target_name,
            "规格型号": target_spec,
            "申请数量": application["申请数量"],
            "办理状态": application["办理状态"],
        },
        "items": items,
        "total": len(items),
    }, f"为维修单 {repair_order_id} 筛出 {len(items)} 个符合设备和原规格的可用批次"


def create_selection(
    repair_order_id: int,
    part_id: int,
    *,
    equipment: str | None = None,
    spec: str | None = None,
    name: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """为维修单选定一个批次并生成选件凭据。"""
    with ALLOCATION_LOCK:
        order = _find_repair_order(repair_order_id)
        if order is None:
            return None, f"维修单 {repair_order_id} 不存在或已归档"
        application = application_of(order)
        target_equipment = _text(equipment) or application["设备编号"]
        target_spec = _text(spec) or application["规格型号"]
        target_name = _text(name) or application["配件名称"]
        batch = _find_batch(part_id)
        if batch is None:
            return None, f"配件批次 {part_id} 不存在或已归档"
        if not batch_eligible(batch, target_equipment, target_spec):
            return None, "该批次已停用或设备/规格与这张工单的配件申请不符"
        if _as_int(batch.get("现有数量")) <= 0:
            return None, "该批次已没有在手数量，请重新筛选其他批次"
        # 选件本身不占用库存，允许两个班组先各自持有凭据，真正占用在提交时判定。
        available = batch_available(batch)

        selection_id = _next_id(SELECTION_MODULE)
        row: dict[str, Any] = {
            "id": selection_id,
            "凭据号": _code("SEL", selection_id),
            "维修单": int(order["id"]),
            "维修单号": _text(order.get("维修单号")) or f"RO-{int(order['id']):04d}",
            "维修班组": order.get("维修班组", ""),
            "设备编号": target_equipment,
            "配件名称": target_name,
            "规格型号": target_spec,
            "配件编号": batch.get("配件编号", ""),
            "批次号": batch.get("批次号", ""),
            "可用数量": available,
            "选件数量": application["申请数量"],
            "状态": "有效",
            "status": "有效",
            "pending": True,
            "abnormal": False,
            "生成时间": _now(),
            "备注说明": f"维修单 {order['id']} 的适配批次选件凭据",
        }
        store.rows(SELECTION_MODULE).append(row)
        order["选件凭据"] = row["凭据号"]
        order["已分配批次"] = row["批次号"]
        if _text(order.get("配件办理状态")) in ("", "未申请"):
            order["配件办理状态"] = "已选批次"
        return row, f"已生成选件凭据 {row['凭据号']}，可继续办理留用或正式领用"


def _validate_credential(
    order: dict[str, Any], selection: dict[str, Any]
) -> tuple[str, str]:
    if _as_int(selection.get("维修单")) != _as_int(order.get("id")):
        return "mismatch", (
            f"选件凭据 {selection.get('凭据号')} 属于维修单 {selection.get('维修单')}，"
            f"不能用于维修单 {order.get('id')}"
        )
    if _text(selection.get("状态")) == "已使用":
        return "used", f"选件凭据 {selection.get('凭据号')} 已完成出库，不能重复使用"
    application = application_of(order)
    if _text(selection.get("设备编号")) != application["设备编号"]:
        return "mismatch", "选件凭据的设备与维修单配件申请不一致"
    if _text(selection.get("规格型号")).casefold() != application["规格型号"].casefold():
        return "mismatch", "选件凭据的规格与维修单原规格不一致"
    return "ok", ""


def _set_order_progress(
    order: dict[str, Any], batch: dict[str, Any], selection: dict[str, Any], state: str, note: str = ""
) -> None:
    order["配件办理状态"] = state
    order["已分配批次"] = batch.get("批次号", "")
    order["选件凭据"] = selection.get("凭据号", "")
    order["配件办理说明"] = note


def _append_claim(
    order: dict[str, Any],
    batch: dict[str, Any],
    selection: dict[str, Any],
    *,
    quantity: int,
    mode: str,
    state: str,
    note: str = "",
) -> dict[str, Any]:
    claim_id = _next_id(CLAIM_MODULE)
    row: dict[str, Any] = {
        "id": claim_id,
        "申领单号": _code("CLM", claim_id),
        "维修单": int(order["id"]),
        "维修单号": _text(order.get("维修单号")) or f"RO-{int(order['id']):04d}",
        "维修班组": order.get("维修班组", ""),
        "设备编号": _text(order.get("设备编号")) or _text(order.get("关联故障")),
        "配件名称": selection.get("配件名称", ""),
        "规格型号": selection.get("规格型号", ""),
        "配件编号": batch.get("配件编号", ""),
        "批次号": batch.get("批次号", ""),
        "数量": quantity,
        "办理方式": MODE_LABELS.get(mode, mode),
        "办理状态": state,
        "status": state,
        "选件凭据": selection.get("凭据号", ""),
        "pending": state in PENDING_STATES,
        "abnormal": state == "待释放",
        "申请时间": _now(),
        "备注说明": note,
    }
    store.rows(CLAIM_MODULE).append(row)
    return row


def _mark_selection(selection: dict[str, Any], state: str, *, abnormal: bool = False) -> None:
    selection["状态"] = state
    selection["status"] = state
    selection["pending"] = state in ("已留用", "待释放", "有效")
    selection["abnormal"] = abnormal


def submit_claim(
    repair_order_id: int,
    *,
    credential_id: int | str | None = None,
    part_id: int | None = None,
    mode: str = CLAIM_MODE_HOLD,
    quantity: int | None = None,
) -> tuple[dict[str, Any] | None, bool, str]:
    """提交留用确认或正式领用。

    返回 (申领记录, 是否真正占用了库存, 说明)。
    """
    mode = mode if mode in MODE_LABELS else CLAIM_MODE_HOLD
    with ALLOCATION_LOCK:
        order = _find_repair_order(repair_order_id)
        if order is None:
            return None, False, f"维修单 {repair_order_id} 不存在或已归档"
        selection = _find_selection(credential_id)
        if selection is None:
            return None, False, "缺少有效的选件凭据，请先在适配批次中选定批次"
        verdict, message = _validate_credential(order, selection)
        if verdict != "ok":
            return None, False, message

        batch = _find_batch(part_id) if part_id is not None else _find_batch_by_no(selection.get("批次号", ""))
        if batch is None:
            return None, False, "选件凭据对应的配件批次不存在"

        application = application_of(order)
        if not batch_eligible(batch, application["设备编号"], application["规格型号"]):
            return None, False, "该批次已停用或设备/规格与这张工单的配件申请不符"

        qty = application["申请数量"]
        if quantity is not None:
            qty = max(_as_int(quantity, qty), 1)

        if mode == CLAIM_MODE_HOLD:
            # 同一工单重复提交留用确认时复用原占用，避免把最后一件算成两件。
            for existing in store.rows(CLAIM_MODULE):
                if (
                    _as_int(existing.get("维修单")) == _as_int(order.get("id"))
                    and _text(existing.get("批次号")) == _text(batch.get("批次号"))
                    and _text(existing.get("办理状态")) == "留用中"
                ):
                    _set_order_progress(order, batch, selection, "已留用")
                    _mark_selection(selection, "已留用")
                    return existing, True, f"维修单 {order.get('id')} 已留用批次 {batch.get('批次号')}，无需重复确认"

            if batch_available(batch) >= qty:
                batch["已占用数量"] = _as_int(batch.get("已占用数量")) + qty
                if not _text(batch.get("占用工单")):
                    batch["占用工单"] = int(order["id"])
                batch["占用方式"] = "留用"
                claim = _append_claim(
                    order, batch, selection, quantity=qty, mode=mode, state="留用中",
                    note=f"{order.get('维修班组', '')} 确认留用批次 {batch.get('批次号')}",
                )
                _set_order_progress(order, batch, selection, "已留用")
                _mark_selection(selection, "已留用")
                return claim, True, f"已确认留用批次 {batch.get('批次号')}，等待正式领用"

            claim = _append_claim(
                order, batch, selection, quantity=qty, mode=mode, state="待释放",
                note="最后一件已被其他工单申请占用，留用确认进入待释放",
            )
            _set_order_progress(order, batch, selection, "待释放", "所选批次已被占用，可回本单重新筛选")
            _mark_selection(selection, "待释放", abnormal=True)
            return claim, False, "所选批次已无可用数量，留用确认进入待释放，可在原单重新筛选"

        # ---- 正式领用：最终办理，优先于同批次上其他工单的软留用。 ----
        # 先判断本单是否真的能拿到货；拿不到就不先动别班的留用，保持办理结果可解释。
        own_hold_claims: list[dict[str, Any]] = []
        others_holding: list[dict[str, Any]] = []
        for claim in store.rows(CLAIM_MODULE):
            if _text(claim.get("批次号")) != _text(batch.get("批次号")):
                continue
            if _text(claim.get("办理状态")) != "留用中":
                continue
            if _as_int(claim.get("维修单")) == _as_int(order.get("id")):
                own_hold_claims.append(claim)
            else:
                others_holding.append(claim)

        # 本单自己的留用也会在出库前释放，因此一并计入可获得的库存。
        releasable = sum(_as_int(claim.get("数量")) for claim in others_holding)
        releasable += sum(_as_int(claim.get("数量")) for claim in own_hold_claims)
        if batch_available(batch) + releasable < qty:
            claim = _append_claim(
                order, batch, selection, quantity=qty, mode=mode, state="待释放",
                note="批次已被其他工单正式领用，不能重复出库",
            )
            _set_order_progress(order, batch, selection, "待释放", "批次已占用，等待释放后可重新筛选")
            _mark_selection(selection, "待释放", abnormal=True)
            return claim, False, f"批次 {batch.get('批次号')} 已被其他工单占用，不能重复出库"

        for claim in others_holding:
            # 其他工单的留用被正式领用顶掉，转为待释放并释放软占用。
            claim["办理状态"] = "待释放"
            claim["status"] = "待释放"
            claim["pending"] = True
            claim["abnormal"] = True
            claim["备注说明"] = "同批次已被正式领用，原留用确认转为待释放"
            batch["已占用数量"] = max(_as_int(batch.get("已占用数量")) - _as_int(claim.get("数量")), 0)
            other_selection = _find_selection(claim.get("选件凭据"))
            if other_selection is not None:
                _mark_selection(other_selection, "待释放", abnormal=True)
            other_order = _find_repair_order(_as_int(claim.get("维修单")))
            if other_order is not None:
                _set_order_progress(
                    other_order, batch, other_selection or selection, "待释放",
                    "最后一件被正式领用，等待该批次释放后可重新筛选",
                )

        # 本单之前的留用全部转为正式出库，先从软占用里扣回再统一出库，避免重复计数。
        for own in own_hold_claims:
            batch["已占用数量"] = max(_as_int(batch.get("已占用数量")) - _as_int(own.get("数量")), 0)

        # 同一工单换了别的批次后，旧批次上还没出库的记录转入待释放。
        for claim in store.rows(CLAIM_MODULE):
            if _as_int(claim.get("维修单")) != _as_int(order.get("id")):
                continue
            if _text(claim.get("批次号")) == _text(batch.get("批次号")):
                continue
            if _text(claim.get("办理状态")) == "留用中":
                claim["办理状态"] = "待释放"
                claim["status"] = "待释放"
                claim["pending"] = True
                claim["abnormal"] = True
                claim["备注说明"] = "维修单已改领其他批次，原批次留用转为待释放"
                old_batch = _find_batch_by_no(claim.get("批次号", ""))
                if old_batch is not None:
                    old_batch["已占用数量"] = max(
                        _as_int(old_batch.get("已占用数量")) - _as_int(claim.get("数量")), 0
                    )
                    if old_batch["已占用数量"] <= 0 and _text(old_batch.get("批次状态")) == "已占用":
                        old_batch["批次状态"] = "可用"

        if batch_available(batch) < qty:
            claim = _append_claim(
                order, batch, selection, quantity=qty, mode=mode, state="待释放",
                note="批次已被其他工单正式领用，不能重复出库",
            )
            _set_order_progress(order, batch, selection, "待释放", "批次已占用，等待释放后可重新筛选")
            _mark_selection(selection, "待释放", abnormal=True)
            return claim, False, f"批次 {batch.get('批次号')} 已被其他工单占用，不能重复出库"

        batch["现有数量"] = max(_as_int(batch.get("现有数量")) - qty, 0)
        batch["已出库数量"] = _as_int(batch.get("已出库数量")) + qty
        batch["占用工单"] = int(order["id"])
        batch["占用方式"] = "领用"
        if batch_available(batch) <= 0:
            batch["批次状态"] = "已占用"

        if own_hold_claims:
            claim = own_hold_claims[0]
            claim["办理方式"] = MODE_LABELS[CLAIM_MODE_FORMAL]
            claim["办理状态"] = "已出库"
            claim["status"] = "已出库"
            claim["pending"] = False
            claim["abnormal"] = False
            claim["出库时间"] = _now()
            claim["备注说明"] = "留用确认转为正式出库"
            # 多余的重复留用记录一并关闭，避免同一件配件被计两次。
            for duplicate in own_hold_claims[1:]:
                duplicate["办理状态"] = "已取消"
                duplicate["status"] = "已取消"
                duplicate["pending"] = False
                duplicate["备注说明"] = "同一维修单重复留用，已并入首条正式出库记录"
        else:
            claim = _append_claim(
                order, batch, selection, quantity=qty, mode=mode, state="已出库",
                note=f"{order.get('维修班组', '')} 凭选件凭据正式领用批次 {batch.get('批次号')}",
            )
            claim["出库时间"] = _now()
        _set_order_progress(order, batch, selection, "已领用")
        _mark_selection(selection, "已使用")
        return claim, True, f"正式领用成功，批次 {batch.get('批次号')} 已出库给维修单 {order.get('id')}"


def release_claim(claim_id: int) -> tuple[dict[str, Any] | None, bool, str]:
    """释放一笔留用或待释放的申领；释放后其他班组可以继续申请。"""
    with ALLOCATION_LOCK:
        claim = store.find(CLAIM_MODULE, int(claim_id))
        if claim is None:
            return None, False, f"申领详情 {claim_id} 不存在"
        state = _text(claim.get("办理状态"))
        if state == "已出库":
            return claim, False, "已出库的申领不能释放"
        if state in ("已释放", "已取消"):
            return claim, False, "该申领已经释放"

        batch = _find_batch_by_no(claim.get("批次号", ""))
        if batch is not None and state == "留用中":
            batch["已占用数量"] = max(_as_int(batch.get("已占用数量")) - _as_int(claim.get("数量")), 0)
            if _as_int(batch.get("占用工单")) == _as_int(claim.get("维修单")):
                batch["占用工单"] = ""
                batch["占用方式"] = ""
        if batch is not None and _text(batch.get("批次状态")) == "已占用" and batch_available(batch) > 0:
            batch["批次状态"] = "可用"

        claim["办理状态"] = "已释放"
        claim["status"] = "已释放"
        claim["pending"] = False
        claim["abnormal"] = False
        claim["备注说明"] = "申领已释放，相关批次可继续被其他工单选件"
        claim["释放时间"] = _now()

        selection = _find_selection(claim.get("选件凭据"))
        if selection is not None and _text(selection.get("状态")) in ("已留用", "待释放"):
            _mark_selection(selection, "有效")

        order = _find_repair_order(_as_int(claim.get("维修单")))
        if order is not None:
            order["配件办理状态"] = "已释放"
            order["配件办理说明"] = "申领已释放，可在原单重新筛选批次"
        return claim, True, "申领已释放"


def modify_application(
    repair_order_id: int,
    *,
    credential_id: int | str,
    part_id: int | None = None,
    name: str | None = None,
    spec: str | None = None,
    quantity: int | None = None,
) -> tuple[dict[str, Any] | None, bool, str]:
    """凭选件凭据修改维修单的配件申请。

    凭据必须属于路径上的这张维修单；拿第一张工单的凭据改第二张工单
    会被直接拒绝，不会写入任何字段。
    """
    with ALLOCATION_LOCK:
        order = _find_repair_order(repair_order_id)
        if order is None:
            return None, False, f"维修单 {repair_order_id} 不存在或已归档"
        selection = _find_selection(credential_id)
        if selection is None:
            return None, False, "选件凭据不存在"
        if _as_int(selection.get("维修单")) != _as_int(order.get("id")):
            return None, False, (
                f"选件凭据 {selection.get('凭据号')} 属于维修单 {selection.get('维修单')}，"
                f"不能用于修改维修单 {order.get('id')}"
            )

        if part_id is not None:
            batch = _find_batch(part_id)
            if batch is None:
                return None, False, f"配件批次 {part_id} 不存在或已归档"
            target_equipment = _text(order.get("设备编号")) or _text(order.get("关联故障"))
            target_spec = _text(order.get("申请配件规格"))
            if not batch_eligible(batch, target_equipment, target_spec):
                return None, False, "该批次已停用或设备/规格与这张工单的配件申请不符"
            selection["批次号"] = batch.get("批次号", "")
            selection["配件编号"] = batch.get("配件编号", "")

        if name is not None and _text(name):
            order["申请配件名称"] = _text(name)
        if spec is not None and _text(spec):
            order["申请配件规格"] = _text(spec)
        if quantity is not None:
            order["申请数量"] = max(_as_int(quantity, 1), 1)
        order["选件凭据"] = selection.get("凭据号", "")
        order["配件办理状态"] = "已申请"
        order["配件办理说明"] = "已凭本单选件凭据更新配件申请"
        return order, True, f"维修单 {order.get('id')} 的配件申请已凭 {selection.get('凭据号')} 更新"


def list_selections(repair_order_id: int | None = None) -> list[dict[str, Any]]:
    rows = list(store.rows(SELECTION_MODULE))
    if repair_order_id is not None:
        rows = [row for row in rows if _as_int(row.get("维修单")) == int(repair_order_id)]
    return rows


def list_claims(
    *,
    repair_order_id: int | None = None,
    batch_no: str | None = None,
    state: str | None = None,
) -> list[dict[str, Any]]:
    rows = list(store.rows(CLAIM_MODULE))
    if repair_order_id is not None:
        rows = [row for row in rows if _as_int(row.get("维修单")) == int(repair_order_id)]
    if batch_no:
        rows = [row for row in rows if _text(row.get("批次号")) == _text(batch_no)]
    if state:
        rows = [row for row in rows if _text(row.get("办理状态")) == state]
    return rows


def claim_detail(claim_id: int) -> dict[str, Any] | None:
    """申领详情：说明这件配件分给了谁、谁还在等释放、下一步能做什么。"""
    claim = store.find(CLAIM_MODULE, int(claim_id))
    if claim is None:
        return None
    batch = _find_batch_by_no(claim.get("批次号", ""))
    state = _text(claim.get("办理状态"))
    if state == "已出库":
        allocation = f"已出库给维修单 {claim.get('维修单')}（{claim.get('维修班组')}）"
        next_step = "该批次已交付，无需继续等待"
    elif state == "留用中":
        allocation = f"已由维修单 {claim.get('维修单')}（{claim.get('维修班组')}）留用，尚未正式出库"
        next_step = "等待正式领用或释放"
    elif state == "待释放":
        allocation = "未分配，正在等待占用方释放最后一件"
        next_step = "释放后可在原单重新换领符合规格的批次"
    else:
        allocation = "已释放，不占用库存"
        next_step = "可重新筛选批次"
    detail = dict(claim)
    detail["分配结果"] = allocation
    detail["后续处理"] = next_step
    detail["批次剩余可用"] = batch_available(batch) if batch is not None else 0
    detail["批次现有数量"] = _as_int(batch.get("现有数量")) if batch is not None else 0
    return detail


def order_view(row: dict[str, Any]) -> dict[str, Any]:
    """给维修单列表补充可读的配件申请摘要。"""
    view = dict(row)
    application = application_of(row)
    view["配件申请摘要"] = " / ".join(
        part for part in (application["配件名称"], application["规格型号"]) if part
    )
    return view
