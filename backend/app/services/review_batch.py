"""审查批次服务：批次审查编排、批量合同提交、批次进度追踪。

支持将多份合同打包为一个审查批次，统一发起审查并追踪各合同进度。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ReviewBatchService(BaseModuleService):
    MODULE = "review_batch"
    ENTITY = "审查批次"
    OPERATION_TERM = "启动批次"
    ACTION_HOLD = None
    LIST_FIELDS = ["批次编号", "进入日期", "合同范围", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["批次编号", "进入日期", "合同范围"]
    STATUS_ORDER = ["草稿", "排队中", "审查中", "已完成", "已撤回"]
    ACTION_RULES = {"启动批次": "审查中", "提交确认": "排队中", "撤回记录": "已撤回",
                     "标记完成": "已完成"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def create_batch(self, batch_no: str, contract_ids: list[int],
                     owner: str) -> dict[str, Any]:
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "批次编号": batch_no,
                "进入日期": "2026-12-08",
                "合同范围": f"合同{min(contract_ids)}至{max(contract_ids)}",
                "登记编号": f"BATC-{entry['id']:04d}",
                "负责人": owner,
                "生效版本": "V1",
                "附注": f"包含 {len(contract_ids)} 份合同",
            })
            entry["status"] = "排队中"
            entry["pending"] = True
            entry["abnormal"] = False
            entry["contract_ids"] = contract_ids
            entry["contract_count"] = len(contract_ids)
            entry["progress"] = {"total": len(contract_ids), "completed": 0, "failed": 0}
            rows.append(entry)
            return entry

    def update_batch_progress(self, batch_id: int, completed: int,
                              failed: int) -> dict[str, Any]:
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, batch_id)
            if entry is None:
                return {"ok": False, "message": f"批次 {batch_id} 不存在"}
            total = entry["progress"]["total"]
            entry["progress"]["completed"] = min(completed, total)
            entry["progress"]["failed"] = min(failed, total)
            if entry["progress"]["completed"] + entry["progress"]["failed"] >= total:
                entry["status"] = "已完成"
                entry["pending"] = False
            return {"ok": True, "progress": entry["progress"], "status": entry["status"]}

    def batch_status_summary(self) -> dict[str, Any]:
        rows = store.rows(self.MODULE)
        in_progress = [r for r in rows if r["status"] in ("排队中", "审查中")]
        return {
            "total_batches": len(rows),
            "active_batches": len(in_progress),
            "total_contracts": sum(len(r.get("contract_ids", [])) for r in rows),
            "completed_contracts": sum(r["progress"]["completed"] for r in in_progress),
            "failed_contracts": sum(r["progress"]["failed"] for r in in_progress),
        }