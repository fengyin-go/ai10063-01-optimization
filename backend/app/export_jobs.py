"""导出任务登记：版本化快照、断点续传、撤权与完成回执。

一次导出会先冻结当前筛选结果的完整字节快照，再按块缓慢发送；
页面因此可以在响应体到达期间继续查询，也可以随时取消传输或撤销授权。
快照按“模块 + 筛选条件”形成版本序列，内容被更正后新快照会得到更高版本，
恢复下载时能明确区分“旧版前半段”和“新版完整文件”。
"""
from __future__ import annotations

from datetime import datetime, timezone
import json
import secrets
from threading import RLock
from typing import Any
from uuid import uuid4

from app.exporting import last_line_of, row_count_of, sha256_hex


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _export_key(module: str, filters: dict[str, str]) -> str:
    normalized = json.dumps(
        {"module": module, "filters": sorted(filters.items())},
        ensure_ascii=False, sort_keys=True,
    )
    return sha256_hex(normalized.encode("utf-8"))[:16]


class ExportJobRegistry:
    """内存登记表：单进程服务内共享，导出快照与回执都有稳定 id。"""

    def __init__(self) -> None:
        self._lock = RLock()
        self._snapshots: dict[str, dict[str, Any]] = {}
        self._order: list[str] = []
        self._handoffs: dict[str, dict[str, Any]] = {}
        self._handoff_order: list[str] = []

    # ------------------------------------------------------------------ 快照
    def create_snapshot(
        self,
        *,
        module: str,
        filters: dict[str, str],
        payload: bytes,
        filename: str,
        actor: str,
        scope: str,
        pace_ms: int = 0,
        chunk_bytes: int = 65536,
    ) -> dict[str, Any]:
        with self._lock:
            key = _export_key(module, filters)
            digest = sha256_hex(payload)
            same_key = [
                self._snapshots[sid]
                for sid in self._order
                if self._snapshots[sid]["export_key"] == key
            ]
            versions = {
                snap["content_sha256"]: snap["version"] for snap in same_key
            }
            if digest in versions:
                version = versions[digest]
            else:
                version = max((snap["version"] for snap in same_key), default=0) + 1
            snapshot = {
                "session_id": uuid4().hex[:12],
                "kind": "export_session",
                "module": module,
                "export_key": key,
                "filters": dict(filters),
                "scope": scope,
                "version": version,
                "content_sha256": digest,
                "payload": payload,
                "total_bytes": len(payload),
                "row_count": row_count_of(payload),
                "last_line": last_line_of(payload),
                "filename": filename,
                "created_at": _now(),
                "created_by": actor,
                "state": "active",
                "delivered_bytes": 0,
                "revoked_at": None,
                "revoked_delivered_bytes": None,
                "pace_ms": max(0, min(int(pace_ms), 5000)),
                "chunk_bytes": max(1, min(int(chunk_bytes), len(payload) or 1)),
                "events": [],
            }
            self._snapshots[snapshot["session_id"]] = snapshot
            self._order.append(snapshot["session_id"])
            return snapshot

    def snapshot(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._snapshots.get(session_id)

    def snapshots_for_key(self, export_key: str) -> list[dict[str, Any]]:
        with self._lock:
            return [
                self._snapshots[sid]
                for sid in self._order
                if self._snapshots[sid]["export_key"] == export_key
            ]

    def list_snapshots(self, module: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [
                self._snapshots[sid]
                for sid in reversed(self._order)
                if module is None or self._snapshots[sid]["module"] == module
            ]

    def latest_for_key(self, export_key: str) -> dict[str, Any] | None:
        with self._lock:
            candidates = self.snapshots_for_key(export_key)
            return candidates[-1] if candidates else None

    def record_event(
        self,
        session_id: str,
        kind: str,
        *,
        actor: str = "",
        detail: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            snapshot = self._snapshots[session_id]
            event = {
                "kind": kind,
                "at": _now(),
                "actor": actor,
                "version": snapshot["version"],
                **(detail or {}),
            }
            snapshot["events"].append(event)
            return event

    def mark_served(self, session_id: str, served: int) -> None:
        with self._lock:
            snapshot = self._snapshots.get(session_id)
            if snapshot is not None:
                snapshot["delivered_bytes"] = max(snapshot["delivered_bytes"], served)

    def cancel_download(
        self,
        session_id: str,
        *,
        actor: str,
        received_bytes: int | None = None,
        reason: str = "用户取消下载",
    ) -> dict[str, Any] | None:
        with self._lock:
            snapshot = self._snapshots.get(session_id)
            if snapshot is None:
                return None
            reported = snapshot["delivered_bytes"] if received_bytes is None else max(
                0, min(int(received_bytes), snapshot["total_bytes"])
            )
            snapshot["events"].append({
                "kind": "download_cancelled",
                "at": _now(),
                "actor": actor,
                "version": snapshot["version"],
                "reason": reason,
                "received_bytes": reported,
                "total_bytes": snapshot["total_bytes"],
                "file_saved": False,
            })
            snapshot["last_cancelled_bytes"] = reported
            return snapshot

    def revoke(
        self,
        session_id: str,
        *,
        actor: str,
        received_bytes: int | None = None,
        reason: str = "撤销导出授权",
    ) -> dict[str, Any] | None:
        """撤销继续联网读取的授权，冻结撤销时刻已送达的字节数。"""
        with self._lock:
            snapshot = self._snapshots.get(session_id)
            if snapshot is None:
                return None
            delivered = snapshot["delivered_bytes"]
            reported = delivered if received_bytes is None else max(
                0, min(int(received_bytes), delivered, snapshot["total_bytes"])
            )
            snapshot["state"] = "revoked"
            snapshot["revoked_at"] = _now()
            snapshot["revoked_delivered_bytes"] = reported
            snapshot["delivered_bytes"] = reported
            snapshot["events"].append({
                "kind": "export_revoked",
                "at": snapshot["revoked_at"],
                "actor": actor,
                "version": snapshot["version"],
                "reason": reason,
                "served_bytes": delivered,
                "received_bytes": reported,
                "total_bytes": snapshot["total_bytes"],
                "file_saved": False,
            })
            return snapshot

    def resume_view(
        self,
        session_id: str,
        *,
        offset: int | None = None,
        actor: str = "",
    ) -> dict[str, Any] | None:
        with self._lock:
            snapshot = self._snapshots.get(session_id)
            if snapshot is None:
                return None
            latest = self.latest_for_key(snapshot["export_key"])
            changed = (
                latest is not None
                and latest["version"] > snapshot["version"]
                and latest["content_sha256"] != snapshot["content_sha256"]
            )
            state = snapshot["state"]
            offset_value = snapshot["delivered_bytes"] if offset is None else min(
                max(int(offset), 0), snapshot["total_bytes"]
            )
            if state == "revoked":
                result = "revoked"
                message = "该次导出授权已撤销，不能继续联网读取；旧版前段只能由获准代管人处理。"
            elif changed:
                result = "version_changed"
                message = (
                    f"恢复时发现同一份归档已更正：前段属于 V{snapshot['version']}，"
                    f"当前可取的完整版本是 V{latest['version']}，两版字节不能拼接。"
                )
            else:
                result = "same_version"
                message = f"仍是 V{snapshot['version']}，可从第 {offset_value} 字节继续。"
            view = {
                "session_id": session_id,
                "module": snapshot["module"],
                "version": snapshot["version"],
                "state": state,
                "offset": offset_value,
                "resume_from": offset_value,
                "total_bytes": snapshot["total_bytes"],
                "content_sha256": snapshot["content_sha256"],
                "range_valid": state != "revoked" and offset_value < snapshot["total_bytes"],
                "result": result,
                "message": message,
                "created_at": snapshot["created_at"],
                "latest": None if latest is None else {
                    "session_id": latest["session_id"],
                    "version": latest["version"],
                    "state": latest["state"],
                    "content_sha256": latest["content_sha256"],
                    "total_bytes": latest["total_bytes"],
                    "created_at": latest["created_at"],
                },
                "versions": [
                    {
                        "session_id": item["session_id"],
                        "version": item["version"],
                        "state": item["state"],
                        "content_sha256": item["content_sha256"],
                        "total_bytes": item["total_bytes"],
                        "created_at": item["created_at"],
                        "distinct": item["content_sha256"] != snapshot["content_sha256"],
                    }
                    for item in self.snapshots_for_key(snapshot["export_key"])
                ],
            }
            self._snapshots[session_id]["events"].append({
                "kind": "resume_checked",
                "at": _now(),
                "actor": actor,
                "version": snapshot["version"],
                "result": result,
                "offset": offset_value,
                "latest_version": None if latest is None else latest["version"],
            })
            return view

    def receipt(
        self,
        session_id: str,
        *,
        filename: str,
        byte_length: int,
        last_line: str,
        row_count: int | None,
        sha256: str | None,
        recipient: str,
        actor: str,
    ) -> tuple[dict[str, Any] | None, str]:
        """核验完成回执：只有与整份快照一致的完整文件才能登记。"""
        with self._lock:
            snapshot = self._snapshots.get(session_id)
            if snapshot is None:
                return None, "导出任务不存在"
            problems: list[str] = []
            if int(byte_length) != snapshot["total_bytes"]:
                problems.append(
                    f"文件字节数 {byte_length} 与快照 {snapshot['total_bytes']} 不一致"
                )
            if str(last_line) != snapshot["last_line"]:
                problems.append("文件末行与快照末行不一致")
            if row_count is not None and int(row_count) != snapshot["row_count"]:
                problems.append(f"数据行数 {row_count} 与快照 {snapshot['row_count']} 不一致")
            if sha256 and sha256.lower() != snapshot["content_sha256"].lower():
                problems.append("文件摘要与快照不一致")
            if problems:
                snapshot["events"].append({
                    "kind": "receipt_rejected",
                    "at": _now(),
                    "actor": actor,
                    "version": snapshot["version"],
                    "recipient": recipient,
                    "filename": filename,
                    "problems": problems,
                })
                return None, "；".join(problems)
            receipt = {
                "receipt_id": uuid4().hex[:10],
                "kind": "receipt",
                "session_id": session_id,
                "module": snapshot["module"],
                "version": snapshot["version"],
                "filename": filename,
                "byte_length": snapshot["total_bytes"],
                "row_count": snapshot["row_count"],
                "last_line": snapshot["last_line"],
                "sha256": snapshot["content_sha256"],
                "recipient": recipient or actor,
                "registered_by": actor,
                "registered_at": _now(),
                "complete": True,
                "openable": True,
                "scope": snapshot["scope"],
                "filters": snapshot["filters"],
            }
            snapshot["events"].append({
                "kind": "receipt_complete",
                "at": receipt["registered_at"],
                "actor": actor,
                "version": snapshot["version"],
                "recipient": receipt["recipient"],
                "filename": filename,
            })
            snapshot.setdefault("receipts", []).append(receipt)
            return receipt, ""

    def receipts(self, module: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [
                receipt
                for sid in reversed(self._order)
                for receipt in self._snapshots[sid].get("receipts", [])
                if module is None or self._snapshots[sid]["module"] == module
            ]

    # ------------------------------------------------------------------ 交接
    def create_handoff(
        self,
        *,
        module: str,
        session_id: str,
        from_actor: str,
        custodian: str,
        a_local_bytes: int,
        note: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        with self._lock:
            snapshot = self._snapshots.get(session_id)
            if snapshot is None:
                return None, "导出任务不存在"
            if snapshot["state"] != "revoked":
                return None, "该导出尚未撤销授权，不能生成撤权交接单"
            tail_bytes = snapshot["total_bytes"] - int(a_local_bytes)
            if int(a_local_bytes) <= 0 or tail_bytes <= 0:
                return None, "交接分界必须落在已送达字节之内，且不能是整份文件"
            if int(a_local_bytes) > (snapshot["revoked_delivered_bytes"] or 0):
                return None, "甲本地字节数不能超过撤权时刻已送达的字节数"
            token = secrets.token_urlsafe(18)
            handoff = {
                "handoff_id": uuid4().hex[:10],
                "kind": "handoff",
                "module": module,
                "session_id": session_id,
                "old_version": snapshot["version"],
                "scope": snapshot["scope"],
                "filters": snapshot["filters"],
                "content_sha256": snapshot["content_sha256"],
                "total_bytes": snapshot["total_bytes"],
                "last_line": snapshot["last_line"],
                "from_actor": from_actor,
                "custodian": custodian,
                "a_local_bytes": int(a_local_bytes),
                "b_tail_bytes": tail_bytes,
                "revoked_at": snapshot["revoked_at"],
                "created_at": _now(),
                "state": "已交接",
                "custodian_token": token,
                "note": note,
                "owed_by": None,
                "new_scope": None,
                "receipt": None,
                "custodian_downloaded_bytes": 0,
            }
            self._handoffs[handoff["handoff_id"]] = handoff
            self._handoff_order.append(handoff["handoff_id"])
            snapshot["events"].append({
                "kind": "handoff_created",
                "at": handoff["created_at"],
                "actor": from_actor,
                "version": snapshot["version"],
                "handoff_id": handoff["handoff_id"],
                "custodian": custodian,
                "a_local_bytes": int(a_local_bytes),
                "b_tail_bytes": tail_bytes,
            })
            return handoff, ""

    def handoff(self, handoff_id: str) -> dict[str, Any] | None:
        with self._lock:
            return self._handoffs.get(handoff_id)

    def list_handoffs(self, module: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [
                self._handoffs[hid]
                for hid in reversed(self._handoff_order)
                if module is None or self._handoffs[hid]["module"] == module
            ]

    def handoff_for_session(self, session_id: str) -> dict[str, Any] | None:
        with self._lock:
            return next(
                (h for h in self._handoffs.values() if h["session_id"] == session_id),
                None,
            )

    def custodian_access(self, session_id: str, token: str) -> dict[str, Any] | None:
        with self._lock:
            handoff = self.handoff_for_session(session_id)
            if handoff is None or handoff["custodian_token"] != token:
                return None
            return handoff

    def note_custodian_download(self, handoff_id: str, served: int) -> None:
        with self._lock:
            handoff = self._handoffs.get(handoff_id)
            if handoff is not None:
                handoff["custodian_downloaded_bytes"] = max(
                    handoff["custodian_downloaded_bytes"], served
                )

    def decide_handoff(
        self,
        handoff_id: str,
        *,
        decision: str,
        actor: str,
        new_scope: str | None = None,
        new_filters: dict[str, str] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        with self._lock:
            handoff = self._handoffs.get(handoff_id)
            if handoff is None:
                return None, "交接单不存在"
            if actor != handoff["custodian"]:
                return None, "交接单只能由登记的接收人处理"
            if handoff["state"] != "已交接":
                return None, f"交接单当前状态为「{handoff['state']}」，不能再次处理"
            if decision == "custodian_complete":
                if handoff["custodian_downloaded_bytes"] < handoff["total_bytes"]:
                    return None, (
                        "接收人尚未取到旧版完整文件："
                        f"已取 {handoff['custodian_downloaded_bytes']} / {handoff['total_bytes']} 字节"
                    )
                snapshot = self._snapshots[handoff["session_id"]]
                receipt = {
                    "receipt_id": uuid4().hex[:10],
                    "kind": "receipt",
                    "session_id": handoff["session_id"],
                    "module": handoff["module"],
                    "version": handoff["old_version"],
                    "filename": snapshot["filename"],
                    "byte_length": handoff["total_bytes"],
                    "row_count": snapshot["row_count"],
                    "last_line": handoff["last_line"],
                    "sha256": handoff["content_sha256"],
                    "recipient": handoff["custodian"],
                    "registered_by": actor,
                    "registered_at": _now(),
                    "complete": True,
                    "openable": True,
                    "scope": handoff["scope"],
                    "filters": handoff["filters"],
                    "handoff_id": handoff_id,
                    "settled_old_item": True,
                }
                snapshot.setdefault("receipts", []).append(receipt)
                handoff["receipt"] = receipt
                handoff["state"] = "乙已核销旧件"
                handoff["settled_by"] = handoff["custodian"]
                handoff["owed_by"] = None
                snapshot["events"].append({
                    "kind": "old_item_settled",
                    "at": receipt["registered_at"],
                    "actor": actor,
                    "version": handoff["old_version"],
                    "recipient": handoff["custodian"],
                })
                return handoff, ""
            if decision == "return_for_reexport":
                if not new_scope or not new_scope.strip():
                    return None, "退回重导必须写明新的导出范围"
                handoff["state"] = "待甲重导"
                handoff["owed_by"] = handoff["from_actor"]
                handoff["new_scope"] = new_scope.strip()
                handoff["new_filters"] = dict(new_filters or {})
                handoff["returned_at"] = _now()
                snapshot = self._snapshots[handoff["session_id"]]
                snapshot["events"].append({
                    "kind": "handoff_returned",
                    "at": handoff["returned_at"],
                    "actor": actor,
                    "version": handoff["old_version"],
                    "owed_by": handoff["from_actor"],
                    "new_scope": handoff["new_scope"],
                })
                return handoff, ""
            return None, "未知的交接处理方式"

    def settle_old_item(
        self, handoff_id: str, *, actor: str
    ) -> tuple[dict[str, Any] | None, str]:
        """旧件只能由接收人核销，其他人来核销会被拒绝。"""
        with self._lock:
            handoff = self._handoffs.get(handoff_id)
            if handoff is None:
                return None, "交接单不存在"
            if actor != handoff["custodian"]:
                return None, (
                    f"旧件只能由交接接收人 {handoff['custodian']} 核销，"
                    f"{actor} 无权核销"
                )
            if handoff["state"] != "乙已核销旧件":
                return None, "该交接单尚未由接收人完成旧件归档"
            return handoff, ""

    def journal(self, module: str) -> list[dict[str, Any]]:
        """把会话事件整理成可区分的记录（含取消、故障、恢复、回执）。"""
        with self._lock:
            entries: list[dict[str, Any]] = []
            for sid in reversed(self._order):
                snapshot = self._snapshots[sid]
                if snapshot["module"] != module:
                    continue
                receipts = snapshot.get("receipts", [])
                entries.append({
                    "record_id": sid,
                    "kind": "export_session",
                    "session_id": sid,
                    "version": snapshot["version"],
                    "state": snapshot["state"],
                    "scope": snapshot["scope"],
                    "filters": snapshot["filters"],
                    "total_bytes": snapshot["total_bytes"],
                    "delivered_bytes": snapshot["delivered_bytes"],
                    "content_sha256": snapshot["content_sha256"],
                    "last_line": snapshot["last_line"],
                    "filename": snapshot["filename"],
                    "created_at": snapshot["created_at"],
                    "created_by": snapshot["created_by"],
                    "revoked_at": snapshot["revoked_at"],
                    "receipts": receipts,
                    "events": list(snapshot["events"]),
                })
            for hid in reversed(self._handoff_order):
                handoff = self._handoffs[hid]
                if handoff["module"] != module:
                    continue
                entries.append({
                    "record_id": hid,
                    "kind": "handoff",
                    "session_id": handoff["session_id"],
                    "version": handoff["old_version"],
                    "state": handoff["state"],
                    "scope": handoff["scope"],
                    "total_bytes": handoff["total_bytes"],
                    "a_local_bytes": handoff["a_local_bytes"],
                    "b_tail_bytes": handoff["b_tail_bytes"],
                    "from_actor": handoff["from_actor"],
                    "custodian": handoff["custodian"],
                    "owed_by": handoff["owed_by"],
                    "new_scope": handoff["new_scope"],
                    "receipt": handoff["receipt"],
                    "created_at": handoff["created_at"],
                    "revoked_at": handoff["revoked_at"],
                })
            entries.sort(key=lambda item: item.get("created_at") or "", reverse=True)
            return entries


export_jobs = ExportJobRegistry()
