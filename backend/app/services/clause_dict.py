"""条款字典服务：条款模板管理、风险画像配置、模板匹配与自动归类。

条款字典维护标准条款模板及其风险配置，提供模板匹配能力：
给定一条合同文本，返回最佳匹配模板及偏离度。
"""
from __future__ import annotations

from typing import Any
from collections import Counter
from math import sqrt

from app.services.base import BaseModuleService
from app.store import store


class ClauseDictService(BaseModuleService):
    MODULE = "clause_dict"
    ENTITY = "条款字典"
    OPERATION_TERM = "发布条款"
    ACTION_HOLD = None
    LIST_FIELDS = ["条款类别", "判定说明", "风险等级", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["条款类别", "判定说明", "风险等级"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"发布条款": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 内置条款模板（类别→[标准条款范文, 风险等级]）
    TEMPLATES: dict[str, list[tuple[str, str]]] = {
        "违约责任": [
            ("违约方应在收到书面通知后十五日内纠正违约行为", "高"),
            ("逾期支付每日按未付金额的千分之一支付违约金", "高"),
            ("因不可抗力导致无法履行的，受影响方不承担违约责任", "低"),
        ],
        "知识产权": [
            ("本协议项下产生的知识产权归委托方所有", "高"),
            ("双方各自保留背景知识产权的所有权", "中"),
            ("使用许可为不可撤销的、免许可费的", "高"),
        ],
        "保密条款": [
            ("保密期限为协议终止后三年", "中"),
            ("保密信息不包括公开渠道获取的信息", "低"),
            ("离职员工仍需遵守保密义务", "中"),
        ],
    }

    def match_template(self, clause_text: str) -> dict[str, Any]:
        """将合同文本与条款模板做语义相似度匹配，返回最佳匹配及偏离度。"""
        best_category, best_score, best_template = None, 0.0, ""
        for category, templates in self.TEMPLATES.items():
            for template, risk_level in templates:
                sim = self._text_similarity(clause_text, template)
                if sim > best_score:
                    best_score = sim
                    best_category = category
                    best_template = template
        return {
            "category": best_category,
            "matched_template": best_template,
            "similarity": round(best_score, 4),
            "deviation_level": "低" if best_score > 0.3 else "中" if best_score > 0.1 else "高",
        }

    def create_template_entry(self, category: str, description: str,
                              risk_level: str, author: str) -> dict[str, Any]:
        """创建条款模板条目并持久化。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "条款类别": category,
                "判定说明": description,
                "风险等级": risk_level,
                "登记编号": f"CLAU-{entry['id']:04d}",
                "负责人": author,
                "生效版本": "V1",
                "附注": f"模板匹配基准",
            })
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = False
            rows.append(entry)
            return entry

    @staticmethod
    def _text_similarity(a: str, b: str) -> float:
        tokens_a = Counter(a[i:i+2] for i in range(len(a)-1))
        tokens_b = Counter(b[i:i+2] for i in range(len(b)-1))
        common = set(tokens_a) & set(tokens_b)
        if not common:
            return 0.0
        dot = sum(min(tokens_a[t], tokens_b[t]) for t in common)
        norm_a = sqrt(sum(v*v for v in tokens_a.values()))
        norm_b = sqrt(sum(v*v for v in tokens_b.values()))
        return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0