"""合同登记服务：合同文本解析、条款拆分、合同登记类型判定。

合同是审查系统的核心对象，register_contract 方法完成合同创建后，
自动触发 AI 条款分类并记录审查日志。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store
from app.contract_ai import connect_db, classify_clause, CLAUSE_SAMPLES


class ContractService(BaseModuleService):
    MODULE = "contract"
    ENTITY = "合同登记"
    OPERATION_TERM = "登记合同"
    ACTION_HOLD = None
    LIST_FIELDS = ["合同名称", "签署方", "签署日期", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["合同名称", "签署方", "签署日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"登记合同": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def register_contract(self, contract_name: str, signatories: str,
                          contract_text: str, manager: str) -> dict[str, Any]:
        """登记合同并自动拆分为条款，触发 AI 分类。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "合同名称": contract_name,
                "签署方": signatories,
                "签署日期": "2026-12-08",
                "登记编号": f"CONT-{entry['id']:04d}",
                "负责人": manager,
                "生效版本": "V1",
                "附注": f"合同文本 {len(contract_text)} 字",
            })
            entry["status"] = "待确认"
            entry["pending"] = True
            entry["abnormal"] = False

            # 按自然段拆分条款
            clauses = self._extract_clauses(contract_text)
            entry["clause_count"] = len(clauses)
            entry["clauses"] = clauses

            # 触发 AI 分类
            from contextlib import closing
            with closing(connect_db()) as db:
                examples = [(s, label) for label, samples in CLAUSE_SAMPLES.items() for s in samples]
                classified = []
                for clause in clauses:
                    label, confidence, _ = classify_clause(clause, examples, db)
                    classified.append({
                        "text": clause[:100],
                        "label": label,
                        "confidence": confidence,
                        "manual_review": label is None,
                    })
                    db.execute(
                        "INSERT INTO review_log(contract_id,clause_text,suggested,confidence) VALUES(?,?,?,?)",
                        (entry["id"], clause, label, confidence),
                    )
                entry["classification"] = classified
                entry["needs_manual_review"] = sum(1 for c in classified if c["manual_review"])

            rows.append(entry)
            return entry

    @staticmethod
    def _extract_clauses(text: str) -> list[str]:
        """按中文编号分词拆分条款。"""
        parts = __import__('re').split(r'(\n|\r\n|[第]?[一二三四五六七八九十]+[条款、]|\d+[\.、\)）])', text)
        clauses: list[str] = []
        current = ""
        for part in parts:
            if not part.strip():
                continue
            if len(part) > 8 or not current:
                current += part
            else:
                if current.strip() and len(current.strip()) >= 10:
                    clauses.append(current.strip())
                current = part
        if current.strip() and len(current.strip()) >= 10:
            clauses.append(current.strip())
        return clauses if len(clauses) >= 2 else [text[:500]] if len(text) >= 10 else []