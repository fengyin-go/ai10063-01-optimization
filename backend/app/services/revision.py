"""修订建议服务：修订内容追踪、建议接受/驳回、修订版本对比。

记录 AI 审查与人工复核产生的修订建议，追踪建议采纳率和修订后的条款对比。
"""
from __future__ import annotations

from typing import Any
from difflib import SequenceMatcher

from app.services.base import BaseModuleService
from app.store import store


class RevisionService(BaseModuleService):
    MODULE = "revision"
    ENTITY = "修订建议"
    OPERATION_TERM = "提交建议"
    ACTION_HOLD = None
    LIST_FIELDS = ["建议编号", "涉及条款", "修订内容", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["建议编号", "涉及条款", "修订内容"]
    STATUS_ORDER = ["草稿", "待确认", "已采纳", "已驳回", "已撤回"]
    ACTION_RULES = {"提交建议": "待确认", "采纳建议": "已采纳", "驳回建议": "已驳回",
                     "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录", "驳回建议"]

    def create_revision(self, contract_id: int, clause_index: int,
                        original: str, suggested: str, author: str) -> dict[str, Any]:
        """创建修订建议，记录原条款与修订条款的差异。"""
        sm = SequenceMatcher(None, original, suggested)
        diffs = []
        for tag, i1, i2, j1, j2 in sm.get_opcodes():
            if tag == "equal":
                continue
            diffs.append({
                "op": tag,
                "original": original[i1:i2],
                "suggested": suggested[j1:j2] if tag != "delete" else "",
            })

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "建议编号": f"REVI-{entry['id']:04d}",
                "涉及条款": f"合同{contract_id}第{clause_index+1}条",
                "修订内容": suggested[:100],
                "登记编号": f"REVI-{entry['id']:04d}",
                "负责人": author, "生效版本": "V1",
                "附注": f"{len(diffs)}处修改建议",
            })
            entry["status"] = "待确认"
            entry["pending"] = True
            entry["abnormal"] = False
            entry["contract_id"] = contract_id
            entry["clause_index"] = clause_index
            entry["original"] = original
            entry["suggested"] = suggested
            entry["diffs"] = diffs
            rows.append(entry)
            return entry

    def adoption_rate(self) -> dict[str, Any]:
        """统计修订建议的采纳率。"""
        rows = store.rows(self.MODULE)
        total = len(rows)
        adopted = sum(1 for r in rows if r.get("status") == "已采纳")
        rejected = sum(1 for r in rows if r.get("status") == "已驳回")
        pending = sum(1 for r in rows if r.get("status") == "待确认")
        return {
            "total_suggestions": total,
            "adopted": adopted,
            "rejected": rejected,
            "pending": pending,
            "adoption_rate": round(adopted / max(total, 1), 2),
        }