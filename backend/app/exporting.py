"""导出清单序列化：把业务行转换成可续传、可校验的 CSV 字节快照。

导出任务保存的是某一时刻的完整字节快照，因此后续列表被更正也不会
改动已经发出的前段；恢复下载时再用快照指纹区分新旧两版。
"""
from __future__ import annotations

import csv
import hashlib
import io
from typing import Any, Iterable

from app.services.base import BaseModuleService


def serialize_entries(
    service: BaseModuleService,
    items: Iterable[dict[str, Any]],
) -> bytes:
    """生成与资源导出接口一致的 CSV 字节（含 BOM、中文表头、标准转义）。"""
    output = io.StringIO()
    output.write("﻿")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [
            item.get("id"),
            *(item.get(field, "") for field in service.LIST_FIELDS),
            item.get("status", ""),
        ]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return output.getvalue().encode("utf-8")


def sha256_hex(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def last_line_of(payload: bytes) -> str:
    """返回清单最后一个非空行，用于回执核验（保留引号与中文原样）。"""
    text = payload.decode("utf-8-sig")
    lines = [line for line in text.splitlines() if line.strip()]
    return lines[-1] if lines else ""


def row_count_of(payload: bytes) -> int:
    text = payload.decode("utf-8-sig")
    if not text.strip():
        return 0
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    return max(len(rows) - 1, 0)
