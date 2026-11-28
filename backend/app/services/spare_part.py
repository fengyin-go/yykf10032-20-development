"""配件管理领域服务：维护配件批次字段，并对外暴露适配批次筛选入口。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.spare_allocation import screen_batches


class SparePartService(BaseModuleService):
    MODULE = "spare_part"
    ENTITY = "配件"
    OPERATION_TERM = "领用配件"
    LIST_FIELDS = [
        "配件编号", "配件名称", "适用设备", "规格型号", "批次号", "批次状态",
        "现有数量", "安全余量", "存放位置", "最近盘点", "备注说明",
    ]
    REQUIRED_FIELDS = ["配件编号", "配件名称", "适用设备"]
    STATUS_ORDER = ["草稿", "正常", "待补充", "已停用"]
    ACTION_RULES = {"领用配件": "正常", "申请补充": "待补充", "停用配件": "已停用"}
    NEGATIVE_ACTIONS = ["停用配件"]

    def list_entries(self, **kwargs: Any):
        """给列表补上可用数量，方便直接看到批次是否还有货。"""
        from app.services.spare_allocation import batch_available, batch_eligible

        items, total = super().list_entries(**kwargs)
        rows = []
        for item in items:
            equipment = str(item.get("适用设备") or "")
            spec = str(item.get("规格型号") or "")
            selectable = bool(equipment and spec) and batch_eligible(item, equipment, spec)
            rows.append({
                **item,
                "可用数量": batch_available(item) if selectable else 0,
                "已占用数量": int(item.get("已占用数量", 0) or 0),
                "已出库数量": int(item.get("已出库数量", 0) or 0),
                "可作为替代": selectable,
            })
        return rows, total

    def screen_for_order(
        self,
        repair_order_id: int,
        *,
        equipment: str | None = None,
        spec: str | None = None,
        name: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        """配件查询列表按设备 + 原规格为某张维修单筛适配批次。"""
        return screen_batches(
            repair_order_id, equipment=equipment, spec=spec, name=name
        )
