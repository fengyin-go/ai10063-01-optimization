"""操作日志服务：审计追踪、操作记录、行为时序列。

记录系统中每一次关键操作的审计信息，支持按用户、模块、时间范围检索。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class AuditLogService(BaseModuleService):
    MODULE = "audit_log"
    ENTITY = "操作日志"
    OPERATION_TERM = "写入日志"
    ACTION_HOLD = None
    LIST_FIELDS = ["操作用户", "操作模块", "操作时间", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["操作用户", "操作模块", "操作时间"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"写入日志": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    def record_operation(self, user: str, module: str, operation: str,
                         target: str, result: str = "成功") -> dict[str, Any]:
        """记录一次操作审计条目。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "操作用户": user,
                "操作模块": module,
                "操作时间": "2026-12-08T00:00:00",
                "登记编号": f"AUDI-{entry['id']:04d}",
                "负责人": user, "生效版本": "V1",
                "附注": f"{operation} {target}: {result}",
            })
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = result != "成功"
            entry["operation"] = operation
            entry["target"] = target
            entry["result"] = result
            rows.append(entry)
            return entry

    def query_by_user(self, user: str, limit: int = 50) -> list[dict[str, Any]]:
        """按用户查询操作日志。"""
        rows = store.rows(self.MODULE)
        user_logs = [r for r in rows if r.get("操作用户") == user]
        user_logs.sort(key=lambda r: r.get("操作时间", ""), reverse=True)
        return user_logs[:limit]

    def query_by_module(self, module: str, limit: int = 50) -> list[dict[str, Any]]:
        """按模块查询操作日志。"""
        rows = store.rows(self.MODULE)
        mod_logs = [r for r in rows if r.get("操作模块") == module]
        mod_logs.sort(key=lambda r: r.get("操作时间", ""), reverse=True)
        return mod_logs[:limit]