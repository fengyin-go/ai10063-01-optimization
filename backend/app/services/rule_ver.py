"""规则版本服务：审查规则版本历史、版本切换、版本差异对比。

维护审查规则的版本变更历史，支持回退到历史版本和查看版本间的差异。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class RuleVerService(BaseModuleService):
    MODULE = "rule_ver"
    ENTITY = "规则版本"
    OPERATION_TERM = "发布版本"
    ACTION_HOLD = None
    LIST_FIELDS = ["版本编号", "生效日期", "变更说明", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["版本编号", "生效日期", "变更说明"]
    STATUS_ORDER = ["草稿", "待确认", "已发布", "已回退", "已撤回"]
    ACTION_RULES = {"发布版本": "已发布", "提交确认": "待确认", "撤回记录": "已撤回",
                     "回退版本": "已回退"}
    NEGATIVE_ACTIONS = ["撤回记录", "回退版本"]

    def publish_version(self, rule_id: int, version_no: str,
                        change_desc: str, author: str) -> dict[str, Any]:
        """发布规则的版本变更。"""
        rule_entry = store.find("rule_dict", rule_id)
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "版本编号": version_no,
                "生效日期": "2026-12-08",
                "变更说明": change_desc,
                "登记编号": f"RULE-{entry['id']:04d}",
                "负责人": author, "生效版本": version_no,
                "附注": f"关联规则：{rule_entry['规则名称'] if rule_entry else str(rule_id)}",
            })
            entry["status"] = "已发布"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["rule_id"] = rule_id
            entry["previous_version"] = self._get_latest_version(rule_id)
            rows.append(entry)
            return entry

    def _get_latest_version(self, rule_id: int) -> str | None:
        rows = [r for r in store.rows(self.MODULE) if r.get("rule_id") == rule_id]
        if not rows:
            return None
        latest = max(rows, key=lambda r: r["id"])
        return latest.get("版本编号")

    def get_version_history(self, rule_id: int) -> list[dict[str, Any]]:
        """获取规则的版本变更历史。"""
        rows = [r for r in store.rows(self.MODULE) if r.get("rule_id") == rule_id]
        rows.sort(key=lambda r: r["id"], reverse=True)
        return rows

    def rollback_version(self, version_id: int) -> dict[str, Any]:
        """回退到指定的历史规则版本。"""
        with store.edit(self.MODULE):
            entry = store.find(self.MODULE, version_id)
            if entry is None:
                return {"ok": False, "message": f"版本 {version_id} 不存在"}
            # 取消当前生效版本
            current_active = [
                r for r in store.rows(self.MODULE)
                if r.get("rule_id") == entry.get("rule_id") and r.get("status") == "已发布"
            ]
            for active in current_active:
                if active["id"] != version_id:
                    active["status"] = "已回退"
            entry["status"] = "已发布"
            entry["附注"] = entry.get("附注", "") + "；已回退至此版本"
            return {"ok": True, "message": f"已回退至版本 {entry['版本编号']}",
                    "entry": entry}