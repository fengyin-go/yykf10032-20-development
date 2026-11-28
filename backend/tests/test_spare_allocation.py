"""配件适配批次与选件凭据：筛选、并发占用、释放、换领和凭据错配。

场景固定为 M-7 的 6305 轴承：维修单 9（维修一组）与维修单 10（维修二组）
同时申请最后一件批次 LOT-6305-B（spare_part id=10）。
"""
from __future__ import annotations

import copy
import os
import sys
import threading

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.seed import SEED_ROWS
from app.store import store
from app.services import spare_allocation as sa

LAST_ONE_BATCH = 10
BATCH_NO = "LOT-6305-B"
ORDER_FIRST = 9
ORDER_SECOND = 10


@pytest.fixture(autouse=True)
def reset_store():
    store._tables = {name: [copy.deepcopy(row) for row in rows] for name, rows in SEED_ROWS.items()}
    yield


def _claim_state(claim: dict) -> str:
    return claim["办理状态"]


class TestBatchScreening:
    def test_screen_returns_only_matching_equipment_and_spec(self):
        result, message = sa.screen_batches(ORDER_FIRST)
        assert result is not None, message
        batches = {item["批次号"] for item in result["items"]}
        assert BATCH_NO in batches
        # 同设备同规格的可用批次都能作为替代结果
        assert "LOT-6305-A" in batches
        # 已停用批次、6307 规格、M-8 设备都不能出现
        assert "LOT-6305-C" not in batches
        assert "LOT-6307-X" not in batches
        assert "LOT-6305-D" not in batches

    def test_disabled_batch_is_not_a_candidate(self):
        result, _ = sa.screen_batches(ORDER_FIRST)
        ids = {item["id"] for item in result["items"]}
        stopped = store.find("spare_part", 11)
        assert stopped["status"] == "已停用"
        assert 11 not in ids

    def test_spec_mismatch_is_not_a_candidate(self):
        result, _ = sa.screen_batches(ORDER_FIRST)
        ids = {item["id"] for item in result["items"]}
        assert 12 not in ids  # 规格 6307
        assert store.find("spare_part", 12)["规格型号"] == "6307"

    def test_selecting_disabled_or_mismatched_batch_rejected(self):
        selection, message = sa.create_selection(ORDER_FIRST, 11)
        assert selection is None
        assert "停用" in message or "不符" in message

        selection, message = sa.create_selection(ORDER_FIRST, 12)
        assert selection is None
        assert "不符" in message

    def test_screening_does_not_change_original_application(self):
        before = sa.application_of(store.find("repair_order", ORDER_FIRST))
        sa.screen_batches(ORDER_FIRST, equipment="M-7", spec="6305", name="6305轴承")
        after = sa.application_of(store.find("repair_order", ORDER_FIRST))
        assert before == after

    def test_missing_order_cannot_screen(self):
        result, message = sa.screen_batches(9999)
        assert result is None
        assert "不存在" in message


class TestSelectionCredential:
    def test_select_generates_usable_credential(self):
        selection, message = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        assert selection is not None, message
        assert selection["维修单"] == ORDER_FIRST
        assert selection["批次号"] == BATCH_NO
        assert selection["状态"] == "有效"
        # 凭据可以继续办理
        claim, occupied, message = sa.submit_claim(
            ORDER_FIRST, credential_id=selection["凭据号"], mode=sa.CLAIM_MODE_HOLD
        )
        assert claim is not None, message
        assert occupied is True

    def test_credential_cannot_be_used_on_another_order(self):
        selection, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        claim, occupied, message = sa.submit_claim(
            ORDER_SECOND, credential_id=selection["凭据号"], mode=sa.CLAIM_MODE_FORMAL
        )
        assert claim is None
        assert occupied is False
        assert "属于维修单" in message
        # 第二张工单没有被写入已分配批次
        assert sa.application_of(store.find("repair_order", ORDER_SECOND))["已分配批次"] == ""

    def test_claim_requires_credential(self):
        claim, occupied, message = sa.submit_claim(
            ORDER_FIRST, part_id=LAST_ONE_BATCH, mode=sa.CLAIM_MODE_FORMAL
        )
        assert claim is None
        assert occupied is False
        assert "选件凭据" in message


class TestConcurrentLastItem:
    def test_hold_and_formal_claim_only_one_occupies(self):
        first, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        second, _ = sa.create_selection(ORDER_SECOND, LAST_ONE_BATCH)

        barrier = threading.Barrier(2)

        def hold():
            barrier.wait()
            sa.submit_claim(
                ORDER_FIRST, credential_id=first["凭据号"], mode=sa.CLAIM_MODE_HOLD
            )

        def claim():
            barrier.wait()
            sa.submit_claim(
                ORDER_SECOND, credential_id=second["凭据号"], mode=sa.CLAIM_MODE_FORMAL
            )

        threads = [threading.Thread(target=hold), threading.Thread(target=claim)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        # 以落库后的最终状态为准：一条已出库，另一条只能是待释放。
        final_states = sorted(
            claim["办理状态"] for claim in store.rows(sa.CLAIM_MODULE)
            if claim["批次号"] == BATCH_NO
        )
        assert final_states == sorted(["待释放", "已出库"])
        batch = store.find("spare_part", LAST_ONE_BATCH)
        assert batch["现有数量"] == 0
        assert batch["已出库数量"] == 1
        assert sa.batch_available(batch) == 0

        issued = [
            claim for claim in store.rows(sa.CLAIM_MODULE)
            if claim["批次号"] == BATCH_NO and claim["办理状态"] == "已出库"
        ]
        assert len(issued) == 1, "最后一件只能出库一次"

    def test_formal_claim_preempts_prior_hold(self):
        first, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        second, _ = sa.create_selection(ORDER_SECOND, LAST_ONE_BATCH)
        hold_claim, occupied, _ = sa.submit_claim(
            ORDER_FIRST, credential_id=first["凭据号"], mode=sa.CLAIM_MODE_HOLD
        )
        assert occupied is True
        formal_claim, occupied, _ = sa.submit_claim(
            ORDER_SECOND, credential_id=second["凭据号"], mode=sa.CLAIM_MODE_FORMAL
        )
        assert occupied is True
        assert formal_claim["办理状态"] == "已出库"
        assert hold_claim["办理状态"] == "待释放"
        # 第一班的工单显示待释放，第二班拿到实际库存
        assert sa.application_of(store.find("repair_order", ORDER_FIRST))["办理状态"] == "待释放"
        assert sa.application_of(store.find("repair_order", ORDER_SECOND))["办理状态"] == "已领用"

    def test_second_formal_claim_after_issue_cannot_duplicate(self):
        first, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        second, _ = sa.create_selection(ORDER_SECOND, LAST_ONE_BATCH)
        sa.submit_claim(ORDER_SECOND, credential_id=second["凭据号"], mode=sa.CLAIM_MODE_FORMAL)

        late_claim, occupied, message = sa.submit_claim(
            ORDER_FIRST, credential_id=first["凭据号"], mode=sa.CLAIM_MODE_FORMAL
        )
        assert late_claim is not None
        assert occupied is False
        assert late_claim["办理状态"] == "待释放"
        assert "不能重复出库" in message
        batch = store.find("spare_part", LAST_ONE_BATCH)
        assert batch["现有数量"] == 0
        assert batch["已出库数量"] == 1

    def test_used_up_batch_is_not_offered_again(self):
        first, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        sa.submit_claim(ORDER_FIRST, credential_id=first["凭据号"], mode=sa.CLAIM_MODE_FORMAL)
        result, _ = sa.screen_batches(ORDER_SECOND)
        assert BATCH_NO not in {item["批次号"] for item in result["items"]}
        reused, message = sa.create_selection(ORDER_SECOND, LAST_ONE_BATCH)
        assert reused is None
        assert "没有在手数量" in message


class TestReleaseAndReswap:
    def test_loser_can_release_and_reswap_on_same_order(self):
        first, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        second, _ = sa.create_selection(ORDER_SECOND, LAST_ONE_BATCH)
        hold_claim, _, _ = sa.submit_claim(
            ORDER_FIRST, credential_id=first["凭据号"], mode=sa.CLAIM_MODE_HOLD
        )
        sa.submit_claim(ORDER_SECOND, credential_id=second["凭据号"], mode=sa.CLAIM_MODE_FORMAL)

        # 第一班的留用被顶掉后处于待释放
        assert hold_claim["办理状态"] == "待释放"
        released, ok, message = sa.release_claim(hold_claim["id"])
        assert ok, message
        assert released["办理状态"] == "已释放"

        # 原始配件申请仍在，可以在同一张工单重新筛选并换领其他合规格批次
        application = sa.application_of(store.find("repair_order", ORDER_FIRST))
        assert application["配件名称"] == "6305轴承"
        assert application["规格型号"] == "6305"
        assert application["设备编号"] == "M-7"

        result, _ = sa.screen_batches(ORDER_FIRST)
        options = {item["批次号"]: item["可用数量"] for item in result["items"]}
        assert options.get("LOT-6305-E", 0) > 0

        reswap, _ = sa.create_selection(ORDER_FIRST, 14)
        claim, occupied, message = sa.submit_claim(
            ORDER_FIRST, credential_id=reswap["凭据号"], mode=sa.CLAIM_MODE_FORMAL
        )
        assert occupied is True, message
        assert claim["办理状态"] == "已出库"
        assert store.find("spare_part", 14)["现有数量"] == 1

    def test_direct_reswap_closes_stale_hold(self):
        first, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        sa.submit_claim(ORDER_FIRST, credential_id=first["凭据号"], mode=sa.CLAIM_MODE_HOLD)
        second, _ = sa.create_selection(ORDER_SECOND, LAST_ONE_BATCH)
        sa.submit_claim(ORDER_SECOND, credential_id=second["凭据号"], mode=sa.CLAIM_MODE_FORMAL)

        # 不先释放，直接在同单换领另一个合规格批次
        reswap, _ = sa.create_selection(ORDER_FIRST, 9)  # LOT-6305-A，库存 5
        claim, occupied, message = sa.submit_claim(
            ORDER_FIRST, credential_id=reswap["凭据号"], mode=sa.CLAIM_MODE_FORMAL
        )
        assert occupied is True, message
        # 旧批次上残留的待释放记录不占用库存
        old_batch = store.find("spare_part", LAST_ONE_BATCH)
        assert old_batch["现有数量"] == 0
        assert old_batch.get("已占用数量", 0) == 0
        stale = [
            row for row in store.rows(sa.CLAIM_MODULE)
            if row["批次号"] == BATCH_NO and row["维修单"] == ORDER_FIRST
        ]
        assert all(row["办理状态"] != "留用中" for row in stale)

    def test_claim_detail_says_who_got_it_and_who_waits(self):
        first, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        second, _ = sa.create_selection(ORDER_SECOND, LAST_ONE_BATCH)
        hold_claim, _, _ = sa.submit_claim(
            ORDER_FIRST, credential_id=first["凭据号"], mode=sa.CLAIM_MODE_HOLD
        )
        formal_claim, _, _ = sa.submit_claim(
            ORDER_SECOND, credential_id=second["凭据号"], mode=sa.CLAIM_MODE_FORMAL
        )
        issued_detail = sa.claim_detail(formal_claim["id"])
        waiting_detail = sa.claim_detail(hold_claim["id"])
        assert "已出库给维修单 10" in issued_detail["分配结果"]
        assert "等待" in waiting_detail["分配结果"] or "待" in waiting_detail["分配结果"]
        assert waiting_detail["后续处理"]

    def test_repeated_hold_does_not_double_count(self):
        first, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        sa.submit_claim(ORDER_FIRST, credential_id=first["凭据号"], mode=sa.CLAIM_MODE_HOLD)
        again, occupied, message = sa.submit_claim(
            ORDER_FIRST, credential_id=first["凭据号"], mode=sa.CLAIM_MODE_HOLD
        )
        assert occupied is True
        assert "无需重复确认" in message
        batch = store.find("spare_part", LAST_ONE_BATCH)
        assert batch["已占用数量"] == 1
        holds = [
            claim for claim in store.rows(sa.CLAIM_MODULE)
            if claim["维修单"] == ORDER_FIRST and claim["办理状态"] == "留用中"
        ]
        assert len(holds) == 1

    def test_released_claim_cannot_be_released_twice(self):
        selection, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        claim, _, _ = sa.submit_claim(
            ORDER_FIRST, credential_id=selection["凭据号"], mode=sa.CLAIM_MODE_HOLD
        )
        assert sa.release_claim(claim["id"])[1] is True
        _, ok, message = sa.release_claim(claim["id"])
        assert ok is False
        assert "已经释放" in message


class TestApplicationModification:
    def test_other_orders_credential_is_rejected(self):
        own, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        order, ok, message = sa.modify_application(
            ORDER_SECOND, credential_id=own["凭据号"], name="6305轴承", quantity=1
        )
        assert order is None
        assert ok is False
        assert "属于维修单" in message
        # 第二张工单原本的申请没有被污染
        application = sa.application_of(store.find("repair_order", ORDER_SECOND))
        assert application["配件名称"] == "6305轴承"
        assert application["已分配批次"] == ""

    def test_own_credential_can_modify_application(self):
        own, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        order, ok, message = sa.modify_application(
            ORDER_FIRST, credential_id=own["凭据号"], quantity=2
        )
        assert ok, message
        assert order["申请数量"] == 2
        assert order["选件凭据"] == own["凭据号"]

    def test_modify_rejects_mismatched_batch(self):
        own, _ = sa.create_selection(ORDER_FIRST, LAST_ONE_BATCH)
        order, ok, message = sa.modify_application(
            ORDER_FIRST, credential_id=own["凭据号"], part_id=12
        )
        assert ok is False
        assert "不符" in message
