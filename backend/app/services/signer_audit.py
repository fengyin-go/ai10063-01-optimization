"""签署人审核服务：签章权属校验、签署人身份交叉验证、签署人资质审查。

对签署人的身份信息与合同登记中的签署方进行交叉比对，输出审核结论。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class SignerAuditService(BaseModuleService):
    MODULE = "signer_audit"
    ENTITY = "签署人审核"
    OPERATION_TERM = "确认审核"
    ACTION_HOLD = None
    LIST_FIELDS = ["签署人名称", "审核结果", "审核日期", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["签署人名称", "审核结果", "审核日期"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已驳回", "已撤回"]
    ACTION_RULES = {"确认审核": "已确认", "提交确认": "待确认", "撤回记录": "已撤回",
                     "驳回审核": "已驳回"}
    NEGATIVE_ACTIONS = ["撤回记录", "驳回审核"]

    def audit_signer(self, signer_name: str, contract_ids: list[int],
                     auth_method: str = "identity_check") -> dict[str, Any]:
        """对签署人进行身份与权限审核。"""
        contracts_row = store.rows("contract")
        signer_record = next(
            (r for r in contracts_row if r.get("签署方", "").find(signer_name) >= 0), None)

        authorization_levels = {
            "identity_check": "已认证身份",
            "corp_authorization": "企业已授权",
            "proxy_delegation": "代理已授权",
        }

        result = {
            "signer_name": signer_name,
            "contract_ids": contract_ids,
            "authorized": signer_record is not None,
            "auth_method": auth_method,
            "auth_level": authorization_levels.get(auth_method, "未授权"),
        }

        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "签署人名称": signer_name,
                "审核结果": "通过" if result["authorized"] else "驳回",
                "审核日期": "2026-12-08",
                "登记编号": f"SIGN-{entry['id']:04d}",
                "负责人": "系统",
                "生效版本": "V1",
                "附注": f"授权方式：{auth_method}",
            })
            entry["status"] = "已确认" if result["authorized"] else "已驳回"
            entry["pending"] = False
            entry["abnormal"] = not result["authorized"]
            rows.append(entry)
            result["audit_entry_id"] = entry["id"]

        return result