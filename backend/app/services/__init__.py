"""领域服务注册表：通用资源路由按模块 key 分派到独立业务服务。"""
from __future__ import annotations

from app.services.base import BaseModuleService
from app.services.contract import ContractService
from app.services.clause_dict import ClauseDictService
from app.services.risk_label import RiskLabelService
from app.services.review_log import ReviewLogService
from app.services.review_batch import ReviewBatchService
from app.services.rule_dict import RuleDictService
from app.services.compare_report import CompareReportService
from app.services.signer_audit import SignerAuditService
from app.services.law_library import LawLibraryService
from app.services.compliance import ComplianceService
from app.services.review_stats import ReviewStatsService
from app.services.revision import RevisionService
from app.services.archive import ArchiveService
from app.services.notify_tmpl import NotifyTmplService
from app.services.access_ctrl1 import AccessCtrl1Service
from app.services.audit_log import AuditLogService
from app.services.rule_ver import RuleVerService
from app.services.release_mgmt import ReleaseMgmtService

SERVICES: dict[str, BaseModuleService] = {
    "contract": ContractService(),
    "clause_dict": ClauseDictService(),
    "risk_label": RiskLabelService(),
    "review_log": ReviewLogService(),
    "review_batch": ReviewBatchService(),
    "rule_dict": RuleDictService(),
    "compare_report": CompareReportService(),
    "signer_audit": SignerAuditService(),
    "law_library": LawLibraryService(),
    "compliance": ComplianceService(),
    "review_stats": ReviewStatsService(),
    "revision": RevisionService(),
    "archive": ArchiveService(),
    "notify_tmpl": NotifyTmplService(),
    "access_ctrl1": AccessCtrl1Service(),
    "audit_log": AuditLogService(),
    "rule_ver": RuleVerService(),
    "release_mgmt": ReleaseMgmtService(),
}


def service_for(module: str) -> BaseModuleService | None:
    return SERVICES.get(module)
