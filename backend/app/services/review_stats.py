"""审查统计服务：审查数据聚合、风险分布统计、审查趋势分析。

汇总所有审查记录产生统计视图，计算审查通过率、风险分布和周期环比。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ReviewStatsService(BaseModuleService):
    MODULE = "review_stats"
    ENTITY = "审查统计"
    OPERATION_TERM = "生成统计"
    ACTION_HOLD = None
    LIST_FIELDS = ["统计周期", "风险分布", "审查通过", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["统计周期", "风险分布", "审查通过"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"生成统计": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def aggregate_review_stats(self, period: str = "2026Q4") -> dict[str, Any]:
        """按周期聚合审查统计数据。"""
        review_rows = store.rows("review_log")
        risk_rows = store.rows("risk_label")
        contract_rows = store.rows("contract")

        review_by_status = {}
        for r in review_rows:
            s = r.get("status", "未知")
            review_by_status[s] = review_by_status.get(s, 0) + 1

        risk_by_level = {}
        for r in risk_rows:
            cat = r.get("风险类别", "未知")
            risk_by_level[cat] = risk_by_level.get(cat, 0) + 1

        total_contracts = len(contract_rows)
        reviewed = sum(1 for r in review_rows if r.get("status") == "已确认")
        review_rate = round(reviewed / max(total_contracts, 1), 2)

        stats = {
            "period": period,
            "total_contracts": total_contracts,
            "reviewed_count": reviewed,
            "review_rate": review_rate,
            "review_by_status": review_by_status,
            "risk_distribution": risk_by_level,
            "abnormal_count": sum(1 for r in contract_rows if r.get("abnormal")),
        }

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "统计周期": period,
                "风险分布": str(risk_by_level),
                "审查通过": f"{reviewed}/{total_contracts}",
                "登记编号": f"REVI-{entry['id']:04d}",
                "负责人": "系统", "生效版本": "V1",
                "附注": f"审查率 {review_rate}",
            })
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = review_rate < 0.5
            entry["data"] = stats
            rows.append(entry)

        return stats