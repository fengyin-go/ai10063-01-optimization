"""比对报告服务：合同文本比对、差异检测、对比结果报告生成。

使用 difflib 对两份合同文本做逐词比，输出差异段列表和统计摘要。
"""
from __future__ import annotations

from difflib import SequenceMatcher
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class CompareReportService(BaseModuleService):
    MODULE = "compare_report"
    ENTITY = "比对报告"
    OPERATION_TERM = "生成报告"
    ACTION_HOLD = None
    LIST_FIELDS = ["原合同号", "新合同号", "差异摘要", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["原合同号", "新合同号", "差异摘要"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"生成报告": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def compare_contracts(self, original_id: int, revised_id: int,
                          original_text: str, revised_text: str) -> dict[str, Any]:
        """比对两份合同文本，生成差异检测报告。"""
        sm = SequenceMatcher(None, original_text, revised_text)
        diffs: list[dict] = []
        stats = {"same": 0, "added": 0, "removed": 0, "modified": 0}

        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                stats["same"] += (i2 - i1)
                continue
            context_start = max(0, i1 - 15)
            context_end = min(len(original_text), i2 + 15)
            diff = {
                "op": tag,
                "original_span": original_text[i1:i2][:200],
                "revised_span": revised_text[j1:j2][:200] if tag != "delete" else "",
                "position": i1,
                "context": original_text[context_start:context_end][:100],
            }
            diffs.append(diff)
            if tag == "insert":
                stats["added"] += 1
            elif tag == "delete":
                stats["removed"] += 1
            elif tag == "replace":
                stats["modified"] += 1

        # Persist report
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "原合同号": f"CONT-{original_id:04d}",
                "新合同号": f"CONT-{revised_id:04d}",
                "差异摘要": f"新增{stats['added']}处，删除{stats['removed']}处，修改{stats['modified']}处",
                "登记编号": f"COMP-{entry['id']:04d}",
                "负责人": "系统",
                "生效版本": "V1",
                "附注": f"文本相似度 {round(sm.ratio(), 2)}",
            })
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = stats["modified"] > 10
            entry["diffs"] = diffs
            entry["similarity"] = round(sm.ratio(), 2)
            rows.append(entry)

        return {
            "original_id": original_id, "revised_id": revised_id,
            "similarity": round(sm.ratio(), 2),
            "total_diffs": len(diffs),
            "stats": stats, "diffs": diffs,
        }