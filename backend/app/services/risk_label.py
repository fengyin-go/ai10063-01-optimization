"""风险标注服务：风险评分计算、置信度判定、风险等级聚合。

接收合同条款的风险检测结果，按合同维度聚合风险得分，给出综合风险等级。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.contract_ai import risk_scan


class RiskLabelService(BaseModuleService):
    MODULE = "risk_label"
    ENTITY = "风险标注"
    OPERATION_TERM = "确认风险"
    ACTION_HOLD = None
    LIST_FIELDS = ["风险类别", "标注依据", "涉及条款", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["风险类别", "标注依据", "涉及条款"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"确认风险": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def compute_contract_risk(self, contract_id: int, clauses: list[str]) -> dict[str, Any]:
        """为整个合同计算综合风险评分。"""
        all_risks: list[dict] = []
        per_clause: list[dict] = []
        for i, clause in enumerate(clauses):
            risks = risk_scan(clause)
            if risks:
                per_clause.append({"index": i + 1, "text": clause[:80], "risks": risks})
                all_risks.extend(risks)

        if not all_risks:
            return {"contract_id": contract_id, "overall_risk": "无风险", "score": 0, "detail": []}

        max_level = max(r["level"] for r in all_risks)
        total_score = sum(r["level"] for r in all_risks)
        avg_score = total_score / len(all_risks) if all_risks else 0

        if max_level >= 5:
            overall = "严重风险"
        elif max_level >= 4:
            overall = "高风险"
        elif max_level >= 3:
            overall = "中等风险"
        else:
            overall = "低风险"

        result = {
            "contract_id": contract_id,
            "overall_risk": overall,
            "max_risk_level": max_level,
            "total_risk_count": len(all_risks),
            "weighted_score": round(avg_score, 1),
            "clause_details": per_clause,
            "risk_distribution": {
                "严重": sum(1 for r in all_risks if r["level"] == 5),
                "高风险": sum(1 for r in all_risks if r["level"] == 4),
                "中等": sum(1 for r in all_risks if r["level"] == 3),
                "低风险": sum(1 for r in all_risks if r["level"] == 2),
            },
        }

        # 持久化风险记录
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "风险类别": overall,
                "标注依据": f"关键词匹配{len(all_risks)}项风险",
                "涉及条款": f"合同{contract_id}共{len(clauses)}条",
                "登记编号": f"RISK-{entry['id']:04d}",
                "负责人": "系统",
                "生效版本": "V1",
                "附注": f"综合评分{round(avg_score,1)}",
            })
            entry["status"] = "已确认" if max_level < 3 else "待确认"
            entry["pending"] = max_level >= 3
            entry["abnormal"] = max_level >= 5
            rows.append(entry)
            result["risk_entry_id"] = entry["id"]

        return result

    def review_risk_label(self, risk_entry_id: int, disposition: str,
                          reviewer: str, comment: str = "") -> dict[str, Any]:
        """人工确认或驳回风险标注结果。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, risk_entry_id)
            if entry is None:
                return {"ok": False, "message": f"风险标注 {risk_entry_id} 不存在"}
            if disposition == "confirm":
                entry["status"] = "已确认"
                entry["pending"] = False
                entry["附注"] = f"{entry['附注']}；复核人：{reviewer}"
            elif disposition == "dismiss":
                entry["status"] = "已撤回"
                entry["pending"] = False
                entry["附注"] = f"驳回：{comment}"
            return {"ok": True, "message": "风险标注已处理", "entry": entry}