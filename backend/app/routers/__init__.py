"""业务路由汇总：固定路径的专用路由先注册，通用资源路由兜底分派到领域服务。"""
from __future__ import annotations

from app.routers import resource, spare_allocation

ROUTERS = [spare_allocation, resource]
