"""知识库向量层辅助：向量列门控、向量模型签名与检索结果重排。

从 ``KnowledgeIndexService`` 抽出（该文件已在行数门禁白名单上限附近）。
spec enterprise-embedding-rerank-closure：
- 写入：文本向量列总写；pgvector 列存在时只收 ``INDEX_VECTOR_DIM`` 维（其他维度写 NULL，清掉旧值）；
  每个分块记录生成它的向量模型签名（``llm_runtime.embedding_signature``）。
- 检索：只与同签名分块比较；存在其他签名分块时由调用方决定兜底 / 报「需重建」。
- 重排：权限过滤之后、截断之前按重排分数排序；未启用或失败保持原排序（fail-open）。
"""

from __future__ import annotations

import logging
import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_models import KnowledgeIndex

logger = logging.getLogger(__name__)

#: V119 / V263 ``knowledge_index.embedding_vec vector(1024)``；企业向量预设按 MRL 输出同维
INDEX_VECTOR_DIM = 1024
#: 启用重排时各层召回放大倍数与上限（重排模型能把召回靠后的相关段落提上来）
RERANK_RECALL_FACTOR = 3
RERANK_RECALL_CAP = 50
#: 单篇送重排的正文上限（分块 500 字；词法层给的是片段）—— 控制请求体积
RERANK_MAX_DOC_CHARS = 2000
#: 知识库检索任务指令：query 侧 embedding 与 rerank 共用同一口径。
#: 只对指令感知模型生效（``llm_runtime.supports_embedding_instruction`` /
#: ``supports_rerank_instruction``）；document 侧（建索引）不加，两侧必须不对称。
KB_RETRIEVAL_INSTRUCTION = "给定中文审计知识库查询，检索能回答该问题的段落"
#: RRF 的秩平滑常数（原论文与多数实现取 60）：越大越弱化名次差异。
RRF_K = 60
#: markdown 表格行：以 ``|`` 开头且至少两个 ``|``（表头/分隔行/数据行同形）。
_TABLE_ROW = re.compile(r"^\s*\|.*\|")


def chunk_markdown_table(text: str, chunk_size: int) -> list[str] | None:
    """整篇都是 markdown 表格时按**行**切块，表头（含分隔行）随每块重复。

    为什么不能按字符切：审计底稿的试算表/调整分录明细是表格，按 500 字符硬切会把一行
    科目从中间劈开，向量化后既不是完整科目也不是完整金额；表头不随行重复，切出来的块
    也没有列含义。

    只处理「整篇都是表格」的情形：混合正文时按字符切虽然不理想，但不会丢内容；按行切
    会把表格之外的行丢掉。不是表格返回 ``None``，由调用方走固定切分。
    """
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) < 3 or not all(_TABLE_ROW.match(line) for line in lines):
        return None
    header, body = lines[:2], lines[2:]
    chunks: list[str] = []
    current = list(header)
    for row in body:
        candidate = current + [row]
        if len("\n".join(candidate)) > chunk_size and len(current) > len(header):
            chunks.append("\n".join(current))
            current = list(header) + [row]
        else:
            current = candidate
    if len(current) > len(header):
        chunks.append("\n".join(current))
    return chunks or None


def rrf_fuse(
    runs: list[list[dict[str, Any]]], *, key: Any, k: int = RRF_K
) -> list[dict[str, Any]]:
    """Reciprocal Rank Fusion：按**名次**而非原始分数合并多路召回。

    为什么必须按名次：向量余弦分数量级是 1e-3（企业网关实测 0.002~0.004），BM25 分数是
    另一个量级，直接按分数合并会让一路系统性压掉另一路。RRF 只用名次，天然免疫量纲差异。

    同一分块在多路命中时累加 ``1/(k + rank)``；返回按融合分降序，``score`` 取融合分，
    原分保存在 ``recall_score``（重排后 ``score`` 会被重排分覆盖，口径与 ``rerank_hits`` 一致）。
    """
    fused: dict[Any, dict[str, Any]] = {}
    for run in runs:
        for rank, hit in enumerate(run):
            identity = key(hit)
            contribution = 1.0 / (k + rank + 1)
            existing = fused.get(identity)
            if existing is None:
                item = dict(hit)
                item["recall_score"] = hit.get("score")
                item["rrf_score"] = contribution
                item["score"] = contribution
                fused[identity] = item
            else:
                existing["rrf_score"] += contribution
                existing["score"] = existing["rrf_score"]
    return sorted(fused.values(), key=lambda hit: hit["rrf_score"], reverse=True)


def recall_size(top_k: int, rerank_enabled: bool) -> int:
    """各层召回条数：未启用重排 = top_k；启用 = top_k × 3（上限 50，但不小于 top_k）。"""
    if not rerank_enabled:
        return top_k
    return max(top_k, min(top_k * RERANK_RECALL_FACTOR, RERANK_RECALL_CAP))


def chunk_vector_values(
    vector: list[float], *, pgvector_column: bool, signature: str | None
) -> dict[str, Any]:
    """分块 upsert 的向量相关列。

    ``embedding_vec`` 只在列真实存在时出现在语句里（扩展缺失的库上带它就报 UndefinedColumn）；
    维度不是 ``INDEX_VECTOR_DIM`` 时写 NULL —— 既不让 vector(1024) 拒收整行，也清掉同一分块
    上一个模型留下的旧向量。
    """
    values: dict[str, Any] = {
        "embedding_vector": ",".join(str(v) for v in vector),
        "embedding_model": signature,
    }
    if pgvector_column:
        values["embedding_vec"] = list(vector) if len(vector) == INDEX_VECTOR_DIM else None
    return values


def score_text_vector_chunks(
    chunks: list[Any], query_vector: Any, *, parse_vector: Any, cosine_similarity: Any
) -> list[tuple[float, Any]]:
    """给只有文本向量的分块评分（pgvector 可用但该分块的 ``embedding_vec`` 仍为空时的兼容路径）。

    V263 加列前、或当时列不可用时写入的同签名分块只有 ``embedding_vector`` 文本列；若 ANN 路径仅加
    ``embedding_vec IS NOT NULL``，启用 pgvector 后它们会静默消失，也不会触发「其他签名」词法兜底。
    """
    scored: list[tuple[float, Any]] = []
    for chunk in chunks:
        raw = getattr(chunk, "embedding_vector", None)
        if not raw:
            continue
        try:
            vector = parse_vector(raw)
            if vector.shape != query_vector.shape:
                continue
            scored.append((float(cosine_similarity(query_vector, vector)), chunk))
        except Exception as exc:  # noqa: BLE001 - 单个历史坏向量不得让整次召回失败
            logger.warning("文本向量分块无法评分，跳过：%s", type(exc).__name__)
    return scored


async def has_foreign_signature(
    db: AsyncSession, conditions: list[Any], signature: str
) -> bool:
    """检索范围内是否有其他向量模型（或未记录签名）生成的分块；探测失败按「没有」处理。"""
    try:
        async with db.begin_nested():
            row = (
                await db.execute(
                    select(KnowledgeIndex.id)
                    .where(*conditions, KnowledgeIndex.embedding_model.is_distinct_from(signature))
                    .limit(1)
                )
            ).first()
    except Exception as exc:  # noqa: BLE001 - 只是兜底提示的依据，不能让检索失败
        logger.warning("向量签名覆盖探测失败（按无旧向量处理）：%s: %s", type(exc).__name__, exc)
        return False
    return row is not None


async def resolve_rerank_route(db: AsyncSession, ai_svc: Any) -> list[Any]:
    """在保存点里读重排路由；任何失败（库未迁移、政策全挡）都按未启用处理，不毒化调用方会话。"""
    try:
        async with db.begin_nested():
            return list(await ai_svc.rerank_route())
    except Exception as exc:  # noqa: BLE001 - 重排是可选增强
        logger.warning("重排路由不可用，本次不重排：%s: %s", type(exc).__name__, exc)
        return []


async def rerank_hits(
    ai_svc: Any, route: list[Any], query: str, hits: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """按重排分数从高到低重排命中；失败或无需重排时原样返回。

    重排后 ``score`` 取重排分（跨年合并等按 ``score`` 排序的调用方两侧同口径），
    原召回分保存在 ``recall_score``，重排分另存 ``rerank_score``。
    """
    text = (query or "").strip()
    if not route or not text or len(hits) < 2:
        return hits
    documents = [str(hit.get("content") or "")[:RERANK_MAX_DOC_CHARS] for hit in hits]
    try:
        scores = await ai_svc.rerank(
            text, documents, route=route, instruction=KB_RETRIEVAL_INSTRUCTION
        )
    except Exception as exc:  # noqa: BLE001 - fail-open：保持召回顺序
        logger.warning("重排失败，保持召回顺序：%s: %s", type(exc).__name__, exc)
        return hits
    by_index = {item.index: item.score for item in scores}
    ranked: list[dict[str, Any]] = []
    rest: list[dict[str, Any]] = []
    for index, hit in enumerate(hits):
        if index not in by_index:
            rest.append(hit)
            continue
        item = dict(hit)
        item["recall_score"] = hit.get("score")
        item["rerank_score"] = by_index[index]
        item["score"] = round(by_index[index], 6)
        ranked.append(item)
    ranked.sort(key=lambda item: -float(item["rerank_score"]))
    return ranked + rest
