"""审查记录服务：审查生命周期管理、置信度追踪、审查结果校验。

跟踪每次合同审查的生命周期，支持置信度分层追踪和审查结果复核。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ReviewLogService(BaseModuleService):
    MODULE = "review_log"
    ENTITY = "审查记录"
    OPERATION_TERM = "登记审查"
    ACTION_HOLD = None
    LIST_FIELDS = ["审查编号", "审查人员", "审查日期", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["审查编号", "审查人员", "审查日期"]
    STATUS_ORDER = ["草稿", "审查中", "已确认", "已驳回", "已撤回"]
    ACTION_RULES = {"登记审查": "已确认", "提交确认": "待确认", "撤回记录": "已撤回",
                     "驳回审查": "已驳回", "开始审查": "审查中"}
    NEGATIVE_ACTIONS = ["撤回记录", "驳回审查"]

    def create_review_record(self, contract_id: int, reviewer: str,
                             source: str = "auto") -> dict[str, Any]:
        """创建审查记录并初始化为审查中状态。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "审查编号": f"REVI-{entry['id']:04d}",
                "审查人员": reviewer,
                "审查日期": "2026-12-08",
                "登记编号": f"REVI-{entry['id']:04d}",
                "负责人": reviewer,
                "生效版本": "V1",
                "附注": f"关联合同 {contract_id}，来源：{source}",
            })
            entry["status"] = "审查中"
            entry["pending"] = True
            entry["abnormal"] = False
            entry["contract_id"] = contract_id
            rows.append(entry)
            return entry

    def complete_review(self, review_id: int, result: str,
                        findings: list[dict]) -> dict[str, Any]:
        """完成审查并提交审查发现。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, review_id)
            if entry is None:
                return {"ok": False, "message": f"审查记录 {review_id} 不存在"}
            entry["status"] = "已确认" if result == "pass" else "已驳回"
            entry["pending"] = False
            entry["abnormal"] = result == "reject"
            # 聚合审查发现
            risk_count = sum(1 for f in findings if f.get("risk_level", 0) >= 3)
            entry["findings"] = findings
            entry["risk_count"] = risk_count
            entry["附注"] = f"审查完成：发现 {len(findings)} 项问题，{risk_count} 项高风险"
            return {"ok": True, "message": "审查已完成", "entry": entry}

    def get_review_stats(self) -> dict[str, Any]:
        """获取审查记录的聚合统计。"""
        rows = store.rows(self.MODULE)
        by_status = {}
        for r in rows:
            s = r.get("status", "未知")
            by_status[s] = by_status.get(s, 0) + 1
        return {
            "total_reviews": len(rows),
            "by_status": by_status,
            "avg_risk_count": sum(r.get("risk_count", 0) for r in rows) / max(len(rows), 1),
        }