"""访问控制服务：角色权限模型、模块范围限定、数据边界隔离。

实现基于角色的访问控制，定义审查系统中的角色及其模块与数据访问权限。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class AccessCtrl1Service(BaseModuleService):
    MODULE = "access_ctrl1"
    ENTITY = "访问控制"
    OPERATION_TERM = "保存配置"
    ACTION_HOLD = None
    LIST_FIELDS = ["角色名称", "模块范围", "数据边界", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["角色名称", "模块范围", "数据边界"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已撤回"]
    ACTION_RULES = {"保存配置": "已确认", "提交确认": "待确认", "撤回记录": "已撤回"}
    NEGATIVE_ACTIONS = ["撤回记录"]

    # 预设角色权限矩阵
    ROLE_PERMISSIONS = {
        "超级管理员": {"modules": "全模块", "data_scope": "全部数据",
                       "actions": ["read", "write", "delete", "admin"]},
        "法务审查员": {"modules": "contract,risk_label,review_log,compare_report",
                       "data_scope": "组织内", "actions": ["read", "write"]},
        "合同管理员": {"modules": "contract,archive,review_batch",
                       "data_scope": "部门内", "actions": ["read", "write"]},
        "合规审查员": {"modules": "compliance,law_library,rule_dict",
                       "data_scope": "组织内", "actions": ["read", "write"]},
        "仅读查看员": {"modules": "全模块", "data_scope": "组织内",
                      "actions": ["read"]},
    }

    def check_access(self, role: str, module: str, action: str) -> dict[str, Any]:
        """检查角色对模块和操作的访问权限。"""
        perms = self.ROLE_PERMISSIONS.get(role)
        if perms is None:
            return {"granted": False, "reason": f"角色 {role} 不存在"}

        modules = perms["modules"]
        module_access = modules == "全模块" or module in modules.split(",")
        action_access = action in perms["actions"]

        return {
            "granted": module_access and action_access,
            "role": role,
            "module": module,
            "action": action,
            "data_scope": perms["data_scope"] if module_access and action_access else None,
        }

    def save_role_config(self, role_name: str, modules: str,
                         data_scope: str) -> dict[str, Any]:
        """保存角色权限配置。"""
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "角色名称": role_name,
                "模块范围": modules,
                "数据边界": data_scope,
                "登记编号": f"ACCE-{entry['id']:04d}",
                "负责人": "系统", "生效版本": "V1",
                "附注": f"权限策略配置",
            })
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = False
            rows.append(entry)
            return entry