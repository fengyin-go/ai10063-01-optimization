"""合规检查服务：合规规则校验、合规结果判定、不合规整改追踪。

依据预设合规规则对合同条款执行逐条合规检查，输出合规结论与整改要求。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class ComplianceService(BaseModuleService):
    MODULE = "compliance"
    ENTITY = "合规检查"
    OPERATION_TERM = "提交检查"
    ACTION_HOLD = None
    LIST_FIELDS = ["检查项名称", "合规结果", "检查日期", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["检查项名称", "合规结果", "检查日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"提交检查": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 合规检查清单
    COMPLIANCE_RULES = {
        "民法典合规性": "合同条款不得违反民法典强制性规定",
        "劳动合同法合规": "劳动合同须具备九项必备条款",
        "数据安全合规": "涉及个人信息处理的合同须符合个人信息保护法",
        "反垄断合规": "不得包含排他性垄断条款",
        "税务合规": "合同价格条款须符合税务法规",
    }

    def run_compliance_check(self, contract_id: int, contract_text: str) -> dict[str, Any]:
        """对合同文本执行合规检查清单扫描。"""
        results: list[dict] = []
        for check_name, description in self.COMPLIANCE_RULES.items():
            keywords = check_name.replace("合规性", "").replace("合规", "")
            # 关键词匹配式合规检查
            matched = any(k in contract_text for k in keywords if len(k) > 1)
            result = {
                "check_name": check_name,
                "description": description,
                "passed": matched,
                "risk": "低" if matched else "中",
            }
            results.append(result)

        passed = sum(1 for r in results if r["passed"])
        overall = "通过" if passed >= len(results) * 0.6 else "需整改"

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "检查项名称": f"合同{contract_id}合规检查",
                "合规结果": overall,
                "检查日期": "2026-12-08",
                "登记编号": f"COMP-{entry['id']:04d}",
                "负责人": "系统",
                "生效版本": "V1",
                "附注": f"通过{passed}/{len(results)}项检查",
            })
            entry["status"] = "已确认" if overall == "通过" else "待确认"
            entry["pending"] = overall != "通过"
            entry["abnormal"] = overall != "通过"
            entry["items"] = results
            rows.append(entry)

        return {"contract_id": contract_id, "overall": overall,
                "passed": passed, "total": len(results), "items": results}