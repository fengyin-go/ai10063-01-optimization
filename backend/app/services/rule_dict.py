"""审查规则服务：规则语义匹配、规则有效性校验、规则与条款关联。

审查规则定义了条款应满足的法律要求，本服务提供规则对条款的语义适用性判定。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class RuleDictService(BaseModuleService):
    MODULE = "rule_dict"
    ENTITY = "审查规则"
    OPERATION_TERM = "发布规则"
    ACTION_HOLD = None
    LIST_FIELDS = ["规则名称", "适用类别", "生效日期", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["规则名称", "适用类别", "生效日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"发布规则": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def check_rule_applies(self, rule_id: int, clause_category: str,
                           clause_text: str) -> dict[str, Any]:
        """检查一条审查规则是否适用于给定条款。"""
        entry = store.find(self.MODULE, rule_id)
        if entry is None:
            return {"applies": False, "reason": f"规则 {rule_id} 不存在"}
        rule_category = entry.get("适用类别", "")
        if rule_category and rule_category not in clause_category:
            return {"applies": False, "reason": f"规则类别 {rule_category} 不适用条款类别 {clause_category}"}
        keywords = entry.get("规则名称", "").replace("样例", "").strip()
        applies = keywords and any(k in clause_text for k in keywords.split())
        return {
            "applies": applies,
            "rule_id": rule_id,
            "rule_name": entry.get("规则名称"),
            "clause_category": clause_category,
            "match_keywords": keywords if applies else "",
        }

    def batch_check_rules(self, clause_category: str,
                          clause_text: str) -> list[dict[str, Any]]:
        """对一条条款，检查所有已发布规则的适用性。"""
        rows = store.rows(self.MODULE)
        published = [r for r in rows if r.get("status") == "已确认"]
        results = []
        for rule in published:
            result = self.check_rule_applies(int(rule["id"]), clause_category, clause_text)
            if result["applies"]:
                results.append(result)
        results.sort(key=lambda r: r["rule_id"])
        return results

    def create_rule(self, name: str, category: str, author: str) -> dict[str, Any]:
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "规则名称": name, "适用类别": category,
                "生效日期": "2026-12-08",
                "登记编号": f"RULE-{entry['id']:04d}",
                "负责人": author, "生效版本": "V1",
                "附注": f"规则匹配依据",
            })
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = False
            rows.append(entry)
            return entry