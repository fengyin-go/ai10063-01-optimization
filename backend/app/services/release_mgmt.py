"""版本发布服务：发布流水线审批、回退策略、发布清单追踪。

管理审查系统的版本发布流程，支持多角色审批和版本回退。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ReleaseMgmtService(BaseModuleService):
    MODULE = "release_mgmt"
    ENTITY = "版本发布"
    OPERATION_TERM = "确认发布"
    ACTION_HOLD = None
    LIST_FIELDS = ["发布说明", "审核人员", "回退版本", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["发布说明", "审核人员", "回退版本"]
    STATUS_ORDER = ["草稿", "审核中", "已发布", "已回退", "已撤回"]
    ACTION_RULES = {"确认发布": "已发布", "提交审核": "审核中", "撤回记录": "已撤回",
                     "回退发布": "已回退"}
    NEGATIVE_ACTIONS = ["撤回记录", "回退发布"]

    def create_release(self, description: str, reviewers: list[str],
                       rollback_version: str, author: str) -> dict[str, Any]:
        """创建发布流程并进入审核状态。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "发布说明": description,
                "审核人员": ",".join(reviewers),
                "回退版本": rollback_version,
                "登记编号": f"RELE-{entry['id']:04d}",
                "负责人": author, "生效版本": f"V{entry['id']}",
                "附注": f"审核人：{len(reviewers)}人",
            })
            entry["status"] = "审核中"
            entry["pending"] = True
            entry["abnormal"] = False
            entry["approvers"] = reviewers
            entry["approvals"] = {}
            entry["current_version"] = rollback_version
            rows.append(entry)
            return entry

    def approve_release(self, release_id: int, approver: str,
                        decision: str = "approved") -> dict[str, Any]:
        """审批人投票通过或拒绝发布。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, release_id)
            if entry is None:
                return {"ok": False, "message": f"发布 {release_id} 不存在"}
            entry["approvals"][approver] = decision
            total_approvers = len(entry["approvers"])
            approved = sum(1 for v in entry["approvals"].values() if v == "approved")
            rejected = sum(1 for v in entry["approvals"].values() if v == "rejected")
            if approved >= total_approvers:
                entry["status"] = "已发布"
                entry["pending"] = False
            elif rejected > 0:
                entry["status"] = "已撤回"
                entry["pending"] = False
                entry["abnormal"] = True
            return {"ok": True, "approvals": entry["approvals"],
                    "status": entry["status"]}

    def get_release_status(self, release_id: int) -> dict[str, Any]:
        """查询发布流程的当前审核状态。"""
        entry = store.find(self.MODULE, release_id)
        if entry is None:
            return {"ok": False, "message": f"发布 {release_id} 不存在"}
        return {
            "status": entry["status"],
            "approvals": entry["approvals"],
            "approvers": entry["approvers"],
            "description": entry["发布说明"],
        }