"""归档管理服务：合同归档、归档期限判定、归档检索。

管理已完成合同的归档流程，按归档策略决定保留期限和归档批次。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ArchiveService(BaseModuleService):
    MODULE = "archive"
    ENTITY = "归档管理"
    OPERATION_TERM = "确认归档"
    ACTION_HOLD = None
    LIST_FIELDS = ["归档编号", "归档日期", "合同范围", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["归档编号", "归档日期", "合同范围"]
    STATUS_ORDER = ["草稿", "待确认", "已归档", "已撤回"]
    ACTION_RULES = {"确认归档": "已归档", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 合同类型对应的归档保留年限
    RETENTION_POLICY = {
        "采购合同": 5,
        "服务合同": 3,
        "借款合同": 10,
        "劳动合同": 30,
        "销售合同": 5,
    }

    def archive_contract(self, contract_id: int, contract_type: str) -> dict[str, Any]:
        """将合同归档并设定保留期限。"""
        retention_years = self.RETENTION_POLICY.get(contract_type, 5)
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "归档编号": f"ARCH-{entry['id']:04d}",
                "归档日期": "2026-12-08",
                "合同范围": f"合同{contract_id}",
                "登记编号": f"ARCH-{entry['id']:04d}",
                "负责人": "系统", "生效版本": "V1",
                "附注": f"类型：{contract_type}，保留{retention_years}年",
            })
            entry["status"] = "已归档"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["contract_id"] = contract_id
            entry["retention_years"] = retention_years
            rows.append(entry)
            return entry

    def get_archive_retention(self) -> dict[str, Any]:
        """返回各合同类型的归档保留策略。"""
        return {"policy": self.RETENTION_POLICY}