"""配件适配批次的 HTTP 级端到端测试。

环境里的 starlette TestClient 需要额外安装 httpx2，这里用最小 ASGI
调用器直接驱动 FastAPI 应用，覆盖真实路由、查询参数编码和并发提交。
"""
from __future__ import annotations

import asyncio
import copy
import json
import threading
from urllib.parse import urlencode

import pytest

from app.main import app
from app.seed import SEED_ROWS
from app.store import store


def _call(method: str, path: str, *, params: dict | None = None, body: dict | None = None) -> tuple[int, object]:
    query = urlencode(params or {}).encode()
    payload = json.dumps(body, ensure_ascii=False).encode() if body is not None else b""
    headers = [(b"content-type", b"application/json"), (b"content-length", str(len(payload)).encode())]
    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": method.upper(),
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query,
        "root_path": "",
        "headers": headers,
        "client": ("127.0.0.1", 50000),
        "server": ("testserver", 80),
    }
    sent = {"body": b"", "status": 500}
    finished = threading.Event()

    async def receive():
        await asyncio.sleep(0)
        return {"type": "http.request", "body": payload, "more_body": False}

    async def send(message):
        if message["type"] == "http.response.start":
            sent["status"] = message["status"]
        elif message["type"] == "http.response.body":
            sent["body"] += message.get("body", b"")

    async def run():
        await app(scope, receive, send)
        finished.set()

    asyncio.run(run())
    assert finished.is_set()
    raw = sent["body"]
    content = json.loads(raw.decode()) if raw else None
    return sent["status"], content


@pytest.fixture(autouse=True)
def reset_store():
    store._tables = {name: [copy.deepcopy(row) for row in rows] for name, rows in SEED_ROWS.items()}
    yield


def test_screen_rejects_disabled_and_wrong_spec():
    status, payload = _call(
        "GET", "/api/spare_part/batches",
        params={"repair_order_id": 9, "equipment": "M-7", "spec": "6305"},
    )
    assert status == 200
    batches = {item["批次号"]: item for item in payload["items"]}
    assert "LOT-6305-B" in batches
    assert "LOT-6305-C" not in batches  # 已停用
    assert "LOT-6307-X" not in batches  # 规格不符
    assert "LOT-6305-D" not in batches  # 适用其他设备


def test_spare_part_list_filters_by_name():
    status, payload = _call("GET", "/api/spare_part", params={"配件名称": "6305", "size": 50})
    assert status == 200
    assert payload["total"] >= 3


def test_concurrent_hold_and_formal_claim_only_one_ships():
    _, first = _call("POST", "/api/spare_part/batches/select",
                     body={"repair_order_id": 9, "part_id": 10})
    _, second = _call("POST", "/api/spare_part/batches/select",
                      body={"repair_order_id": 10, "part_id": 10})
    assert first["ok"] and second["ok"]

    barrier = threading.Barrier(2)
    responses: dict[str, tuple[int, object]] = {}

    def submit(name: str, order_id: int, credential: str, mode: str) -> None:
        barrier.wait()
        responses[name] = _call(
            "POST", f"/api/repair_order/{order_id}/spare-claims",
            body={"credential_id": credential, "mode": mode},
        )

    threads = [
        threading.Thread(target=submit, args=("hold", 9, first["entry"]["凭据号"], "hold")),
        threading.Thread(target=submit, args=("claim", 10, second["entry"]["凭据号"], "claim")),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    entries = [payload["entry"] for _, payload in responses.values() if payload.get("entry")]
    # 并发下“最先返回 ok”的一方可能是先拿到软占用的留用，但最终落库只能是：
    # 一件正式出库，另一件待释放。以落库后的申领记录为准核对。
    final_records = [
        claim for claim in store.rows("part_claim")
        if claim["批次号"] == "LOT-6305-B"
    ]
    assert sorted(claim["办理状态"] for claim in final_records) == sorted(["已出库", "待释放"])
    assert any(payload["ok"] for _, payload in responses.values())

    batch = store.find("spare_part", 10)
    assert batch["现有数量"] == 0
    assert batch["已出库数量"] == 1
    issued_records = [claim for claim in final_records if claim["办理状态"] == "已出库"]
    assert len(issued_records) == 1

    # 工单列表里只有一方显示已领用，另一方待释放
    _, order_a = _call("GET", "/api/repair_order/9/spare-claims")
    _, order_b = _call("GET", "/api/repair_order/10/spare-claims")
    outbound = [
        claims for claims in (order_a, order_b)
        if any(claim["办理状态"] == "已出库" for claim in claims)
    ]
    assert len(outbound) == 1

    # 申领详情说明归属和等待状态（以最终落库的申领 id 查询）
    issued = issued_records[0]
    waiting = next(claim for claim in final_records if claim["办理状态"] == "待释放")
    _, issued_detail = _call("GET", f"/api/part-claim/{issued['id']}")
    _, waiting_detail = _call("GET", f"/api/part-claim/{waiting['id']}")
    assert "已出库给维修单" in issued_detail["分配结果"]
    assert "等待" in waiting_detail["分配结果"]


def test_loser_can_reswap_and_mismatched_credential_rejected():
    _, first = _call("POST", "/api/spare_part/batches/select",
                     body={"repair_order_id": 9, "part_id": 10})
    _, second = _call("POST", "/api/spare_part/batches/select",
                      body={"repair_order_id": 10, "part_id": 10})
    _call("POST", "/api/repair_order/9/spare-claims",
          body={"credential_id": first["entry"]["凭据号"], "mode": "hold"})
    _, formal = _call("POST", "/api/repair_order/10/spare-claims",
                      body={"credential_id": second["entry"]["凭据号"], "mode": "claim"})
    assert formal["ok"]

    _, order_9_claims = _call("GET", "/api/repair_order/9/spare-claims")
    waiting = order_9_claims[0]
    assert waiting["办理状态"] == "待释放"
    status, released = _call("POST", f"/api/part-claim/{waiting['id']}/release")
    assert status == 200 and released["ok"]

    _, re_screened = _call("GET", "/api/spare_part/batches", params={"repair_order_id": 9})
    assert re_screened["application"]["配件名称"] == "6305轴承"
    assert "LOT-6305-E" in {item["批次号"] for item in re_screened["items"]}

    _, reswap = _call("POST", "/api/spare_part/batches/select",
                      body={"repair_order_id": 9, "part_id": 14})
    _, reswap_claim = _call("POST", "/api/repair_order/9/spare-claims",
                            body={"credential_id": reswap["entry"]["凭据号"], "mode": "claim"})
    assert reswap_claim["ok"]

    status, mismatched = _call(
        "PATCH", "/api/repair_order/10/spare-application",
        body={"credential_id": reswap["entry"]["凭据号"], "name": "6305轴承", "quantity": 1},
    )
    assert status == 200
    assert mismatched["ok"] is False
    assert "不能用于修改维修单" in mismatched["message"]
