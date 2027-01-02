"""知识检索伴生（spec knowledge-retrieval-quality）。

上下文加权从 ``knowledge_index_service`` 迁出，只为给主文件腾行数；主文件按原名再导出，
``from app.services.knowledge_index_service import _apply_context_boost`` 保持可用。
``purge_surplus_chunks`` 清掉重新切块后同一来源多出来的旧块（只软删，不提交）。
全局检索编排、重排下限和权威 / 时效权重也放在这里，主文件只留委托与各一行调用。
"""

from __future__ import annotations

import logging
from datetime import date, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_models import KnowledgeIndex
from app.services.knowledge_access_policy import KnowledgeRetrievalMode
from app.services.knowledge_chunking import chunk_document, index_text
from app.services.knowledge_doc_search import DocSearchRequest
from app.services.knowledge_vector_support import (
    recall_size,
    rerank_hits,
    resolve_rerank_route,
    rrf_fuse,
)

logger = logging.getLogger(__name__)

__all__ = [
    "AUTHORITY_WEIGHTS",
    "RERANK_FLOOR",
    "_ACCOUNT_NAMES",
    "_WP_CYCLE_MAP",
    "_apply_context_boost",
    "_matches_account",
    "_matches_cycle",
    "apply_doc_weights",
    "doc_meta_payload",
    "drop_below_rerank_floor",
    "global_knowledge_search",
    "knowledge_doc_pieces",
    "purge_surplus_chunks",
]

#: 重排分下限。只作用于带 ``rerank_score`` 的命中；未启用或重排失败时没有该字段，不过滤。
RERANK_FLOOR = 0.05
#: 权威级别 → 排序乘数。未标级别或不认识的值按 1.0，不在这张表里另造一档。
AUTHORITY_WEIGHTS: dict[str, float] = {
    "law": 1.15,
    "standard": 1.15,
    "regulation": 1.10,
    "guidance": 1.05,
    "internal": 1.0,
    "external": 0.85,
}
#: ``expired_on`` 早于今天再乘这一档。等于今天不降权。
_EXPIRED_FACTOR = 0.6
_KNOWLEDGE_DOC = "knowledge_doc"

# ─── Context-Aware Boost (V119) ──────────────────────────────────────────────

# wp_code 前缀 → 审计循环分类映射
_WP_CYCLE_MAP: dict[str, list[str]] = {
    "D": ["应收", "收入", "销售"],
    "E": ["货币资金", "银行", "现金"],
    "F": ["存货", "采购", "成本"],
    "G": ["投资", "长期股权", "金融资产"],
    "H": ["固定资产", "无形资产", "在建工程"],
    "I": ["长期资产", "递延", "商誉"],
    "J": ["薪酬", "职工", "福利"],
    "K": ["应付", "负债", "费用"],
    "L": ["借款", "融资", "利息"],
    "M": ["权益", "资本", "利润分配"],
    "N": ["税费", "所得税", "增值税"],
}

# 常见科目编码前缀→名称映射
_ACCOUNT_NAMES: dict[str, str] = {
    "1122": "应收账款", "1123": "预付账款", "1221": "其他应收款",
    "1401": "存货", "1501": "固定资产", "1601": "无形资产",
    "1701": "长期股权投资", "2202": "应付账款", "2211": "应付职工薪酬",
    "2221": "长期借款", "2241": "其他应付款", "6001": "营业收入",
    "6601": "销售费用", "6602": "管理费用", "6603": "财务费用",
}


def _apply_context_boost(
    results: list[dict],
    wp_code: str | None,
    account_code: str | None,
    audit_area: str | None,
) -> list[dict]:
    """对结果应用上下文加权: final_score = 0.7 * vector_score + 0.3 * boost。

    boost = 1.0 if both signals match, 0.5 if one matches, 0.0 if none match.
    """
    if not results:
        return results

    for r in results:
        boost = 0.0
        content_lower = (r.get("content") or "").lower()

        if wp_code and _matches_cycle(content_lower, wp_code):
            boost += 0.5

        if account_code and _matches_account(content_lower, account_code):
            boost += 0.5

        if audit_area and audit_area.lower() in content_lower:
            boost += 0.5

        boost = min(boost, 1.0)
        original_score = r.get("score", 0.0)
        r["score"] = round(0.7 * original_score + 0.3 * boost, 4)

    results.sort(key=lambda x: x.get("score", 0), reverse=True)
    return results


def _matches_cycle(content: str, wp_code: str) -> bool:
    """检查内容是否包含 wp_code 对应循环的关键词。"""
    prefix = wp_code[0].upper() if wp_code else ""
    keywords = _WP_CYCLE_MAP.get(prefix, [])
    return any(kw in content for kw in keywords)


def _matches_account(content: str, account_code: str) -> bool:
    """检查内容是否包含科目编码或常见科目名。"""
    if account_code in content:
        return True
    name = _ACCOUNT_NAMES.get(account_code[:4] if len(account_code) >= 4 else account_code, "")
    return name.lower() in content if name else False


def knowledge_doc_pieces(content: str | None) -> list[tuple[int, str]]:
    """知识文档入索引的 ``(chunk_index, 块文本)``。块文本 = ``index_text``（路径行 + 正文）。"""
    return [(chunk.index, index_text(chunk)) for chunk in chunk_document(content or "")]


async def purge_surplus_chunks(
    db: AsyncSession,
    project_id: UUID,
    source_id: UUID,
    keep_count: int,
) -> int:
    """软删该来源上 ``chunk_index >= keep_count`` 且未删除的索引行。不 commit。"""
    result = await db.execute(
        update(KnowledgeIndex)
        .where(
            KnowledgeIndex.project_id == project_id,
            KnowledgeIndex.source_id == source_id,
            KnowledgeIndex.chunk_index >= keep_count,
            KnowledgeIndex.is_deleted == False,  # noqa: E712
        )
        .values(is_deleted=True, updated_at=func.now())
    )
    return int(result.rowcount or 0)


def drop_below_rerank_floor(results: list[dict[str, Any]], route: Any) -> list[dict[str, Any]]:
    """丢掉重排分低于 ``RERANK_FLOOR`` 的命中。

    ``route`` 为空表示这次没启用重排，整表保留。启用了但某条没有 ``rerank_score``
    （重排失败，或这几条没拿到分数）也保留。全部低于下限时返回空列表，不抛错。
    """
    if not results or not route:
        return results
    kept: list[dict[str, Any]] = []
    for hit in results:
        raw = hit.get("rerank_score") if "rerank_score" in hit else None
        if raw is None:
            kept.append(hit)
            continue
        try:
            score = float(raw)
        except (TypeError, ValueError):
            kept.append(hit)
            continue
        if score < RERANK_FLOOR:
            continue
        kept.append(hit)
    return kept


def apply_doc_weights(
    results: list[dict[str, Any]], *, today: date | None = None,
) -> list[dict[str, Any]]:
    """按权威级别与失效日期调整知识文档命中的 ``score`` 并重排。

    只动 ``source_type=knowledge_doc`` 且带 ``doc_meta`` 字典的命中。业务数据没有
    ``doc_meta``，分数、``retrieval`` 都不改。调整后的分写回 ``score``，调整前的值留在
    ``pre_weight_score``。
    """
    if not results:
        return results
    current = today or date.today()
    for hit in results:
        meta = _doc_meta_of(hit)
        if meta is None:
            continue
        original = _as_float(hit.get("score"))
        hit["pre_weight_score"] = original
        hit["score"] = original * _authority_factor(meta, current)
    results.sort(key=lambda hit: -_as_float(hit.get("score")))
    return results


def doc_meta_payload(meta: Any) -> dict[str, Any]:
    """``DocMeta`` 的属性列 → 结果字典。日期一律 ``YYYY-MM-DD``，没有则为 None。"""
    return {
        "authority_level": _optional_text(getattr(meta, "authority_level", None)),
        "published_on": _iso_date(getattr(meta, "published_on", None)),
        "effective_on": _iso_date(getattr(meta, "effective_on", None)),
        "expired_on": _iso_date(getattr(meta, "expired_on", None)),
        "source_url": _optional_text(getattr(meta, "source_url", None)),
        "author": _optional_text(getattr(meta, "author", None)),
    }


async def global_knowledge_search(
    svc: Any,
    query: str,
    *,
    user: Any,
    top_k: int = 10,
    restrict_to: Any = None,
) -> list[dict[str, Any]]:
    """全局模式：哨兵分区向量 + 词法 + 重排 + 下限 + 权重。

    可见性只走 ``visible_documents(mode=global_)``（可读且非项目组）。向量或重排失败
    退回其余命中，不向外抛。``recall_k`` 与项目模式共用 ``recall_size``。
    """
    if user is None:
        raise ValueError("全局知识检索必须提供当前用户")
    from app.services.indexing_pipeline import GLOBAL_KB_PROJECT_ID
    from app.services.knowledge_index_service import _coerce_uuid_tuple, _hit_identity

    subject = await svc._resolve_subject(user)
    text_query = (query or "").strip()
    restrict = tuple(restrict_to or ())
    rerank_route = (
        await resolve_rerank_route(svc._db, svc._ai_svc) if text_query else []
    )
    recall_k = recall_size(top_k, bool(rerank_route))

    runs: list[list[dict[str, Any]]] = []
    if text_query:
        try:
            vector_hits = await svc._vector_search(
                GLOBAL_KB_PROJECT_ID, text_query, recall_k, _KNOWLEDGE_DOC,
            )
        except Exception as exc:  # noqa: BLE001 - 向量层可选，失败退回词法
            logger.warning(
                "全局向量召回不可用，改用文档词法检索：%s: %s",
                type(exc).__name__,
                exc,
            )
            vector_hits = []
        if vector_hits:
            runs.append(
                await _filter_global_vector_hits(svc, vector_hits, subject, restrict)
            )
    runs.append(
        await svc._lexical_doc_hits(
            DocSearchRequest(
                query=text_query,
                mode=KnowledgeRetrievalMode.global_,
                subject=subject,
                project_id=None,
                top_k=recall_k,
                restrict_to=_coerce_uuid_tuple(restrict),
            )
        )
    )
    results = rrf_fuse(runs, key=_hit_identity)
    results = await rerank_hits(svc._ai_svc, rerank_route, text_query, results)
    results = drop_below_rerank_floor(results, rerank_route)
    results = apply_doc_weights(results)
    return await svc._enrich_results(results[:top_k])


async def _filter_global_vector_hits(
    svc: Any,
    hits: list[dict[str, Any]],
    subject: Any,
    restrict: Any,
) -> list[dict[str, Any]]:
    """向量命中按 global 可见性过滤，并套用与项目模式相同的 ``resolve_restriction``。"""
    from app.services.knowledge_index_service import _coerce_uuid_tuple

    if not hits:
        return []
    restrict_ids = _coerce_uuid_tuple(restrict)
    try:
        async with svc._db.begin_nested():
            explicit_docs, folder_scope = await svc._doc_search.resolve_restriction(restrict_ids)
            visible = await svc._doc_search.visible_documents(
                [hit.get("source_id") for hit in hits],
                mode=KnowledgeRetrievalMode.global_,
                subject=subject,
                project_id=None,
                allow_superseded=explicit_docs,
            )
    except Exception as exc:  # noqa: BLE001 - 判权失败丢弃向量命中，词法层仍可用
        logger.warning(
            "全局向量命中判权失败（丢弃向量命中）：%s: %s", type(exc).__name__, exc,
        )
        return []

    explicit = set(explicit_docs)
    folders = set(folder_scope)
    kept: list[dict[str, Any]] = []
    for hit in hits:
        try:
            doc_id = UUID(str(hit.get("source_id")))
        except (ValueError, TypeError):
            continue
        meta = visible.get(doc_id)
        if meta is None:
            continue
        if restrict_ids and doc_id not in explicit and getattr(meta, "folder_id", None) not in folders:
            continue
        hit.setdefault("document_name", getattr(meta, "name", None))
        folder_id = getattr(meta, "folder_id", None)
        if folder_id is not None:
            hit.setdefault("folder_id", str(folder_id))
        if hit.get("doc_version") is None:
            hit["doc_version"] = getattr(meta, "version", None)
        hit["doc_meta"] = doc_meta_payload(meta)
        kept.append(hit)
    return kept


def _doc_meta_of(hit: dict[str, Any]) -> dict[str, Any] | None:
    if hit.get("source_type") != _KNOWLEDGE_DOC:
        return None
    meta = hit.get("doc_meta")
    return meta if isinstance(meta, dict) else None


def _authority_factor(meta: dict[str, Any], today: date) -> float:
    level = meta.get("authority_level")
    factor = AUTHORITY_WEIGHTS[level] if isinstance(level, str) and level in AUTHORITY_WEIGHTS else 1.0
    expired = _coerce_date(meta.get("expired_on"))
    if expired is not None and expired < today:
        factor *= _EXPIRED_FACTOR
    return factor


def _coerce_date(value: Any) -> date | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return date.fromisoformat(text[:10])
        except ValueError:
            return None
    return None


def _iso_date(value: Any) -> str | None:
    parsed = _coerce_date(value)
    return parsed.isoformat() if parsed is not None else None


def _optional_text(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _as_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0
