"""通知模板服务：模板变量渲染、通知触发条件匹配、通知记录追踪。

审查事件驱动的通知模板管理，根据审查阶段自动匹配并渲染通知内容。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class NotifyTmplService(BaseModuleService):
    MODULE = "notify_tmpl"
    ENTITY = "通知模板"
    OPERATION_TERM = "发布模板"
    ACTION_HOLD = None
    LIST_FIELDS = ["模板名称", "通知类型", "触发条件", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["模板名称", "通知类型", "触发条件"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"发布模板": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    BUILTIN_TEMPLATES = {
        "审查开始通知": {"type": "审查事件", "trigger": "审查批次启动",
                        "body": "尊敬的{reviewer}，您被分配{count}份合同待审查，请登录系统查看。"},
        "风险告警通知": {"type": "风险事件", "trigger": "高风险条款检测",
                        "body": "合同{contract_id}发现{risk_count}项高风险条款，请及时复核。"},
        "复核提醒通知": {"type": "复核提醒", "trigger": "低置信度待复核",
                        "body": "合同{contract_id}有{manual_count}条条款需人工复核，AI置信度不足。"},
        "审查完成通知": {"type": "审查事件", "trigger": "批次审查完成",
                        "body": "批次{batch_id}已完成审查，AI分类率{auto_rate}，请查看报告。"},
    }

    def render_notification(self, template_name: str,
                            variables: dict[str, Any]) -> dict[str, Any]:
        """根据模板渲染通知内容。"""
        template = self.BUILTIN_TEMPLATES.get(template_name)
        if template is None:
            return {"ok": False, "message": f"模板 {template_name} 不存在"}
        body = template["body"]
        for key, val in variables.items():
            body = body.replace(f"{{{key}}}", str(val))
        result = {"ok": True, "type": template["type"], "trigger": template["trigger"],
                   "body": body, "template": template_name}

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "模板名称": template_name,
                "通知类型": template["type"],
                "触发条件": template["trigger"],
                "登记编号": f"NOTI-{entry['id']:04d}",
                "负责人": "系统", "生效版本": "V1",
                "附注": body[:60],
            })
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = False
            entry["rendered_body"] = body
            rows.append(entry)

        return result