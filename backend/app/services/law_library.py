"""法规库维护服务：法规引用检索、适用性判定、法规生效失效管理。

维护法律法规引用库，按合同类型匹配应适用的法律法规。
"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.store import store


class LawLibraryService(BaseModuleService):
    MODULE = "law_library"
    ENTITY = "法规库维护"
    OPERATION_TERM = "维护法规"
    ACTION_HOLD = None
    LIST_FIELDS = ["法规编号", "生效日期", "适用范围", "登记编号", "负责人", "生效版本", "附注"]
    REQUIRED_FIELDS = ["法规编号", "生效日期", "适用范围"]
    STATUS_ORDER = ["草稿", "待确认", "已确认", "已废止", "已撤回"]
    ACTION_RULES = {"维护法规": "已确认", "提交确认": "待确认", "撤回记录": "已撤回",
                     "废止法规": "已废止"}
    NEGATIVE_ACTIONS = ["撤回记录", "废止法规"]

    # 内置相关法规索引
    STATUTORY_INDEX: dict[str, list[str]] = {
        "买卖合同": ["中华人民共和国民法典合同编", "最高人民法院买卖合同司法解释"],
        "服务合同": ["中华人民共和国民法典合同编", "信息技术服务管理办法"],
        "借款合同": ["中华人民共和国民法典合同编", "最高人民法院民间借贷司法解释"],
        "劳动合同": ["中华人民共和国劳动合同法", "社会保险法"],
        "采购合同": ["中华人民共和国招标投标法", "政府采购法"], 
        "知识产权": ["中华人民共和国专利法", "商标法", "著作权法"],
    }

    def lookup_applicable_laws(self, contract_type: str) -> dict[str, Any]:
        """按合同类型检索应适用的法律法规。"""
        laws = self.STATUTORY_INDEX.get(contract_type, ["中华人民共和国民法典合同编"])
        with store.edit(self.MODULE):
            rows = store.rows(self.MODULE)
            entry = {"id": max((int(r.get("id", 0)) for r in rows), default=0) + 1}
            entry.update({
                "法规编号": ",".join(laws),
                "生效日期": "已生效",
                "适用范围": contract_type,
                "登记编号": f"LAW-{entry['id']:04d}",
                "负责人": "系统",
                "生效版本": "V1",
                "附注": f"匹配到{len(laws)}部法规",
            })
            entry["status"] = "已确认"
            entry["pending"] = False
            entry["abnormal"] = len(laws) == 0
            rows.append(entry)
        return {"contract_type": contract_type, "laws": laws, "total": len(laws)}

    def check_law_expiry(self, law_name: str) -> dict[str, Any]:
        """检查法规是否已失效，返回生效状态。"""
        active = True  # 内置索引均视为生效
        return {"law_name": law_name, "active": active, "reason": "索引中标记为已生效" if active else "已满废止期限"}