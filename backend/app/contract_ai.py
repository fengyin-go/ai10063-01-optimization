"""合同审查 AI 引擎：TF-IDF 条款分类、风险关键词匹配、低置信度转人工复核、复核反馈权重更新、合同比对差异检测。

标签集由条款字典/风险标注模块共享更新，样本池保存人工复核记录并参与后续分类投票。
"""
from __future__ import annotations

from collections import Counter
from contextlib import closing
from difflib import SequenceMatcher
from math import log, sqrt
import os
import re
from pathlib import Path
from typing import Any

import sqlite3
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/contract-ai", tags=["合同审查AI"])

# ---------------------------------------------------------------------------
# 条款类别样本（内置）
# ---------------------------------------------------------------------------
CLAUSE_SAMPLES: dict[str, list[str]] = {
    "违约责任": [
        "如甲方逾期支付款项，每逾期一日按未付金额的千分之一支付违约金",
        "任何一方违反本协议约定应赔偿对方因此遭受的全部损失",
        "违约方应在收到守约方书面通知后十五日内纠正违约行为",
        "因不可抗力导致无法履行本协议的，受影响方不承担违约责任",
    ],
    "知识产权": [
        "本协议项下产生的全部知识产权归甲方所有",
        "乙方授予甲方永久、不可撤销的软件使用许可",
        "双方各自保留背景知识产权的所有权，前景知识产权按贡献比例共有",
        "未经许可不得向第三方披露或使用对方的商业秘密",
    ],
    "保密条款": [
        "接收方对披露方提供的保密信息承担保密义务，期限为协议终止后三年",
        "保密信息不包括接收方已合法持有或通过公开渠道获取的信息",
        "离职员工仍需遵守保密协议约定的保密义务",
        "保密信息仅可在本协议目的范围内使用，不得用于其他目的",
    ],
    "付款条件": [
        "合同签订后五个工作日内支付合同总金额的百分之三十作为预付款",
        "验收合格后三十日内支付剩余款项",
        "逾期支付按日收取万分之五的逾期利息",
        "付款应以银行转账方式汇入收款方指定账户",
    ],
    "交付验收": [
        "乙方应在合同生效后三十个工作日内完成交付",
        "甲方收到交付物后十个工作日内完成验收并出具验收报告",
        "验收不合格的，乙方应在十五日内完成整改并重新提交验收",
        "验收以甲方书面确认为准，验收通过视为交付完成",
    ],
    "合同终止": [
        "任何一方可在提前三十日书面通知后终止本协议",
        "如一方严重违约且在收到通知后三十日内未纠正，守约方有权终止协议",
        "协议终止后双方已完成的权利义务不受终止影响",
        "终止协议不影响已发生费用和赔偿请求权的有效性",
    ],
    "争议解决": [
        "因本协议引起的争议，双方应友好协商解决",
        "协商不成的，提交合同签订地有管辖权的人民法院诉讼解决",
        "仲裁裁决为终局的，对双方均有约束力",
        "争议解决期间，除争议事项外，双方应继续履行协议其他条款",
    ],
    "合同变更": [
        "本协议的任何修改或补充须经双方书面同意",
        "合同变更需签署补充协议并加盖双方公章后生效",
        "一方因经营需要可提前六十日书面通知对方后调整服务内容",
        "变更前的权利义务以变更前的约定为准",
    ],
}

# 风险关键词及其风险等级
RISK_KEYWORDS: dict[str, tuple[int, str]] = {
    # 高风险关键词
    "全部责任": (5, "违约责任范围过宽"),
    "无限连带": (5, "无限连带责任"),
    "放弃追偿": (5, "放弃追偿权"),
    "单方解释权": (5, "单方解释权"),
    "不承担任何责任": (5, "完全免责"),
    "不可撤销": (4, "不可撤销授权"),
    "永久": (4, "永久性义务"),
    "不予退还": (4, "不予退还条款"),
    "惩罚性": (4, "惩罚性赔偿"),
    "竞业限制不补偿": (4, "无补偿竞业限制"),
    "最低采购": (3, "最低采购承诺"),
    "自动续期": (3, "自动续期条款"),
    "排他性": (3, "排他性约定"),
    "转嫁风险": (3, "风险转嫁"),
    "三十日后": (2, "应答周期过长"),
    "协商不成": (2, "争议条款模糊"),
    "另行约定": (2, "另行约定引用"),
    "乙方承担费用": (2, "费用承担倒置"),
    "视为": (2, "视为条款隐患"),
    "最终解释": (2, "最终解释权"),
}

# 低置信度阈值
CERTAINTY_THRESHOLD = 0.15
MARGIN_THRESHOLD = 0.05


def ai_db_path() -> Path:
    p = Path(os.environ.get("CONTRACT_AI_DB", "runtime/contract_ai.sqlite3"))
    p.parent.mkdir(parents=True, exist_ok=True)
    return p


def connect_db():
    db = sqlite3.connect(ai_db_path(), timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS review_log (
            id INTEGER PRIMARY KEY, contract_id INTEGER NOT NULL,
            clause_text TEXT NOT NULL, suggested TEXT, confidence REAL,
            reviewer TEXT, reviewed_label TEXT, reviewed_at TEXT,
            model_weight REAL DEFAULT 1.0
        );
        CREATE TABLE IF NOT EXISTS clause_votes (
            label TEXT PRIMARY KEY, sample TEXT UNIQUE,
            positive INTEGER DEFAULT 0, negative INTEGER DEFAULT 0,
            total_weight REAL DEFAULT 1.0
        );
    """)
    return db


# ---------------------------------------------------------------------------
# TF-IDF 向量化与分类
# ---------------------------------------------------------------------------
def chinese_tokens(text: str) -> Counter:
    chunks = re.findall(r"[\u3400-\u9fff]+|[a-z0-9]+", text.lower())
    tokens = Counter()
    for chunk in chunks:
        if chunk.isascii() or len(chunk) == 1:
            tokens[chunk] += 1
        else:
            for i in range(len(chunk) - 1):
                tokens[chunk[i:i + 2]] += 1
    return tokens


def tfidf_vector(counts: Counter, documents: list[Counter], freq: Counter) -> dict[str, float]:
    n_docs = len(documents) + 1
    return {
        t: (1 + log(n)) * log((1 + n_docs) / (1 + freq.get(t, 0)))
        for t, n in counts.items()
    }


def cosine_similarity(a: dict[str, float], b: dict[str, float]) -> float:
    denom = sqrt(sum(v * v for v in a.values())) * sqrt(sum(v * v for v in b.values()))
    if denom == 0:
        return 0.0
    return sum(v * b.get(t, 0) for t, v in a.items()) / denom


def classify_clause(
    text: str, examples: list[tuple[str, str]], db: sqlite3.Connection
) -> tuple[str | None, float, str | None]:
    """返回 (标签, 置信度, 最佳匹配样本), 标签为 None 表示低于阈值需人工复核。"""
    corpus = dict(examples)
    # 人工复核标记过的样本覆盖原有标签
    for row in db.execute("SELECT sample, label FROM clause_votes WHERE positive > 0"):
        if row["sample"]:
            corpus[row["sample"]] = row["label"]

    docs: dict[str, Counter] = {}
    for sample, label in corpus.items():
        docs[sample] = chinese_tokens(sample)
    freq = Counter()
    for doc in docs.values():
        freq.update(doc)

    query_tokens = chinese_tokens(text)
    query_vec = tfidf_vector(query_tokens, list(docs.values()), freq)

    best_label, best_score, best_sample = None, 0.0, None
    second_score = 0.0
    for sample, label in corpus.items():
        doc_vec = tfidf_vector(docs[sample], list(docs.values()), freq)
        sim = cosine_similarity(query_vec, doc_vec)
        if sim > best_score:
            second_score = best_score
            best_score, best_label, best_sample = sim, label, sample
        elif sim > second_score:
            second_score = sim

    if best_score >= CERTAINTY_THRESHOLD and best_score - second_score >= MARGIN_THRESHOLD:
        return best_label, round(best_score, 4), best_sample
    return None, round(best_score, 4), best_sample


# ---------------------------------------------------------------------------
# 风险关键词匹配
# ---------------------------------------------------------------------------
def risk_scan(text: str) -> list[dict[str, Any]]:
    """扫描合同文本，返回匹配的风险项列表。"""
    hits: list[dict] = []
    seen: set[str] = set()
    for keyword, (level, description) in RISK_KEYWORDS.items():
        if keyword in text and keyword not in seen:
            seen.add(keyword)
            risk_levels = {5: "严重", 4: "高风险", 3: "中等", 2: "低风险"}
            hits.append({
                "keyword": keyword,
                "level": level,
                "level_label": risk_levels.get(level, "低风险"),
                "description": description,
            })
    hits.sort(key=lambda h: (-h["level"], h["keyword"]))
    return hits


# ---------------------------------------------------------------------------
# 合同文本比对（差异检测）
# ---------------------------------------------------------------------------
def contract_diff(original: str, revised: str) -> list[dict[str, Any]]:
    """比较两份合同文本，返回差异段列表。"""
    sm = SequenceMatcher(None, original, revised)
    diffs: list[dict] = []
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "equal":
            continue
        context_start = max(0, i1 - 20)
        context_end = min(len(original), i2 + 20)
        diffs.append({
            "op": tag,  # replace / delete / insert
            "original_span": original[i1:i2],
            "revised_span": revised[j1:j2] if tag != "delete" else "",
            "original_range": [i1, i2],
            "revised_range": [j1, j2] if tag != "delete" else [],
            "context": original[context_start:context_end].strip(),
        })
    return diffs


# ---------------------------------------------------------------------------
# 复核反馈与模型权重更新
# ---------------------------------------------------------------------------
def update_weight(
    db: sqlite3.Connection, contract_id: int, clause_text: str,
    reviewed_label: str, reviewer: str,
) -> dict[str, Any]:
    """根据人工复核结果更新样本投票权重。"""
    db.execute(
        "INSERT OR IGNORE INTO clause_votes(label,sample) VALUES(?,?)",
        (reviewed_label, clause_text),
    )
    db.execute(
        "UPDATE clause_votes SET positive=positive+1, total_weight=total_weight+1.0 WHERE sample=?",
        (clause_text,),
    )
    # 对同一条文被驳回至其他标签的样本，增加负向权重
    db.execute(
        """UPDATE clause_votes SET negative=negative+1, total_weight=total_weight-0.5
           WHERE sample!=? AND label!=? AND positive=0""",
        (clause_text, reviewed_label),
    )
    db.execute(
        """UPDATE review_log SET reviewer=?, reviewed_label=?, reviewed_at=datetime('now')
           WHERE contract_id=? AND clause_text=?""",
        (reviewer, reviewed_label, contract_id, clause_text),
    )
    # 返回当前样本的投票状态
    row = db.execute(
        "SELECT positive, negative, total_weight FROM clause_votes WHERE sample=?",
        (clause_text,),
    ).fetchone()
    return {
        "clause": clause_text[:60] + "...",
        "reviewed_label": reviewed_label,
        "positive": row["positive"] if row else 0,
        "negative": row["negative"] if row else 0,
        "weight": round(row["total_weight"], 2) if row else 1.0,
    }


# ---------------------------------------------------------------------------
# API 模型
# ---------------------------------------------------------------------------
class ClauseInput(BaseModel):
    contract_id: int = Field(ge=1)
    clause_text: str = Field(min_length=4, max_length=3000)


class ReviewInput(BaseModel):
    contract_id: int = Field(ge=1)
    clause_text: str = Field(min_length=4, max_length=3000)
    reviewed_label: str = Field(min_length=1, max_length=100)
    reviewer: str = Field(min_length=1, max_length=50)


class DiffInput(BaseModel):
    contract_id: int = Field(ge=1)
    original: str = Field(min_length=10, max_length=100000)
    revised: str = Field(min_length=10, max_length=100000)


# ---------------------------------------------------------------------------
# API 端点
# ---------------------------------------------------------------------------
@router.post("/classify")
def classify_endpoint(item: ClauseInput):
    """对单条合同条款进行 TF-IDF 分类，返回分类标签与风险信息。"""
    with closing(connect_db()) as db:
        examples = [(s, label) for label, samples in CLAUSE_SAMPLES.items() for s in samples]
        label, confidence, sample = classify_clause(item.clause_text, examples, db)
        risks = risk_scan(item.clause_text)

        db.execute(
            """INSERT INTO review_log(contract_id,clause_text,suggested,confidence)
               VALUES(?,?,?,?)""",
            (item.contract_id, item.clause_text, label, confidence),
        )

        return {
            "contract_id": item.contract_id,
            "clause_text": item.clause_text[:120] + ("..." if len(item.clause_text) > 120 else ""),
            "auto_classified": label is not None,
            "suggested_label": label,
            "confidence": confidence,
            "needs_review": label is None,
            "matched_sample": sample,
            "risks": risks,
        }


@router.post("/batch-classify")
def batch_classify(contract_id: int, clauses: list[str]):
    """批量分类多条合同条款。"""
    with closing(connect_db()) as db:
        examples = [(s, label) for label, samples in CLAUSE_SAMPLES.items() for s in samples]
        results = []
        for clause in clauses:
            label, confidence, sample = classify_clause(clause, examples, db)
            risks = risk_scan(clause)
            db.execute(
                "INSERT INTO review_log(contract_id,clause_text,suggested,confidence) VALUES(?,?,?,?)",
                (contract_id, clause, label, confidence),
            )
            results.append({
                "clause_text": clause[:80] + ("..." if len(clause) > 80 else ""),
                "auto_classified": label is not None,
                "suggested_label": label,
                "confidence": confidence,
                "needs_review": label is None,
                "risks": risks,
            })
        return {"contract_id": contract_id, "total": len(results), "items": results}


@router.post("/review")
def submit_review(item: ReviewInput):
    """提交人工复核结果，反馈到模型权重。"""
    if item.reviewed_label not in CLAUSE_SAMPLES:
        raise HTTPException(422, "无效的条款类别")
    with closing(connect_db()) as db, db:
        result = update_weight(
            db, item.contract_id, item.clause_text,
            item.reviewed_label, item.reviewer,
        )
        return {
            "contract_id": item.contract_id,
            "status": "reviewed",
            **result,
        }


@router.get("/pending-reviews")
def pending_reviews():
    """查询需要人工复核的低置信度条款列表。"""
    with closing(connect_db()) as db:
        rows = db.execute(
            """SELECT id, contract_id, clause_text, suggested, confidence
               FROM review_log WHERE reviewed_label IS NULL
               ORDER BY confidence ASC, id DESC LIMIT 50"""
        ).fetchall()
        return {
            "total": len(rows),
            "items": [
                {
                    "id": r["id"],
                    "contract_id": r["contract_id"],
                    "clause_text": r["clause_text"][:200],
                    "suggested": r["suggested"],
                    "confidence": r["confidence"],
                }
                for r in rows
            ],
        }


@router.post("/diff")
def diff_endpoint(item: DiffInput):
    """比对两份合同文本，返回差异详情。"""
    diffs = contract_diff(item.original, item.revised)
    stats = {"added": 0, "removed": 0, "modified": 0}
    for d in diffs:
        if d["op"] == "insert":
            stats["added"] += 1
        elif d["op"] == "delete":
            stats["removed"] += 1
        elif d["op"] == "replace":
            stats["modified"] += 1
    return {
        "contract_id": item.contract_id,
        "total_diffs": len(diffs),
        "summary": stats,
        "diffs": diffs,
    }


@router.get("/model-status")
def model_status():
    """查询当前 AI 模型的投票权重状态，用于监控模型质量。"""
    with closing(connect_db()) as db:
        rows = db.execute(
            "SELECT label, COUNT(*) as samples, SUM(positive) as pos, SUM(negative) as neg FROM clause_votes GROUP BY label"
        ).fetchall()
        return {
            "labels": list(CLAUSE_SAMPLES.keys()),
            "builtin_samples": sum(len(v) for v in CLAUSE_SAMPLES.values()),
            "vote_pool": [
                {"label": r["label"], "samples": r["samples"], "positive": r["pos"], "negative": r["neg"]}
                for r in rows
            ],
        }