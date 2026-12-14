"""向量 / 重排 / 连接测试的 HTTP 实现（从 `llm_runtime` 抽出的伴生模块）。

消费方兼容：`llm_runtime` 模块末尾 re-import 本模块全部公开符号，原有
`from app.services.llm_runtime import embedding, rerank, ...` 调用方**零改动**。
拆分原因：主文件加上下文窗口 400 转译后 814 行超行数门禁（≤800）。

改动守则：新增向量 / 重排能力一律加在本模块，主文件只保留对话链路与路由解析。
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.models.ai_models import AIModelType
from app.services.llm_endpoint_policy import LLMEndpointPolicyError
from app.services.llm_runtime import (
    LLMRuntimeError,
    ResolvedLLMConfig,
)


def _runtime_attr(name: str):
    """延迟解析主模块属性（chat 链路的函数级注入点）。

    测试的 ``net`` fixture 用 ``monkeypatch.setattr("app.services.llm_runtime.build_runtime_client", ...)``
    拦 HTTP 层；伴生模块若在 import 时绑定原函数引用，patch 就打不进来。此处每次调用时
    从 ``sys.modules`` 现取，与主模块内直接调用同一份补丁语义。
    """
    import sys

    return getattr(sys.modules["app.services.llm_runtime"], name)
def embedding_signature(model_name: str, dimensions: int) -> str:
    """向量模型签名「模型名@维度」：不同签名的向量不在同一空间，不能比较相似度。"""
    return f"{model_name}@{int(dimensions)}"


#: 指令感知向量模型（Qwen3-Embedding 系列及致同同源部署）。query 侧需带
#: ``Instruct: {任务}\nQuery: {文本}`` 前缀，document 侧保持原文；其他模型不加前缀——
#: 加了会偏离其训练分布，召回反而变差。
INSTRUCTION_AWARE_EMBEDDING_MODELS = ("qwen3-embedding", "wemm-embedding")
#: 指令感知重排模型（Qwen3-Reranker 系列）：``/rerank`` 接受 ``instruction`` 字段。
INSTRUCTION_AWARE_RERANK_MODELS = ("qwen3-reranker",)


def _matches_model_family(model_name: str, families: tuple[str, ...]) -> bool:
    name = (model_name or "").strip().lower()
    return any(name.startswith(family) for family in families)


def supports_embedding_instruction(model_name: str) -> bool:
    """该向量模型是否吃 ``Instruct: ...\nQuery: ...`` 前缀（Qwen3-Embedding 口径）。"""
    return _matches_model_family(model_name, INSTRUCTION_AWARE_EMBEDDING_MODELS)


def supports_rerank_instruction(model_name: str) -> bool:
    """该重排模型是否吃 ``instruction`` 字段（Qwen3-Reranker 口径）。"""
    return _matches_model_family(model_name, INSTRUCTION_AWARE_RERANK_MODELS)


def embedding_input_text(model_name: str, text: str, instruction: str | None) -> str:
    """query 侧输入文本：指令感知模型加 ``Instruct: ...\\nQuery: ...``，其余原样返回。

    document 侧（建索引）**不得**加前缀——Qwen3-Embedding 只在 query 侧吃指令。
    """
    if not instruction or not supports_embedding_instruction(model_name):
        return text
    return f"Instruct: {instruction}\nQuery: {text}"


#: 单次 ``/embeddings`` 请求的最大条数：网关与 4B 模型对 batch 有上限，过大直接 400。
#: 逐条调用是 O(N) 次往返（实测 ~900ms/次），全量重建索引要小时级；批量后降到 N/32。
EMBEDDING_BATCH_SIZE = 32


def _parse_embedding_rows(
    body: object, expected: int, dimensions: int | None
) -> list[list[float]]:
    """解析 ``/embeddings`` 响应，按 ``index`` 重排成输入顺序。

    OpenAI 兼容实现不保证响应顺序与输入一致；缺条按输出错误报出（少一条就会让分块与
    向量错位）。维度不符按配置错误报出，不静默截断——写库会进错空间或被 ``vector(1024)`` 拒收。
    """
    rows = body.get("data", []) if isinstance(body, dict) else []
    ordered: list[list[float] | None] = [None] * expected
    for position, row in enumerate(rows if isinstance(rows, list) else []):
        if not isinstance(row, dict):
            continue
        index = row.get("index", position)
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < expected:
            continue
        vector = row.get("embedding")
        if not isinstance(vector, list) or not vector:
            continue
        if dimensions and len(vector) != int(dimensions):
            raise LLMRuntimeError(
                "embedding_dimension_mismatch",
                f"向量维度 {len(vector)} 与配置的 {dimensions} 不一致（网关可能不支持 dimensions 参数）",
                kind="config",
            )
        ordered[index] = vector
    missing = sum(1 for item in ordered if item is None)
    if missing:
        raise LLMRuntimeError("empty_response", f"Embedding 未返回全部向量（缺 {missing} 条）", kind="output")
    return [item for item in ordered if item is not None]


async def _post_embeddings(
    config: ResolvedLLMConfig, payload: dict[str, object], timeout: float
) -> object:
    """POST ``/embeddings`` 并返回响应体；传输错误统一转成 ``LLMRuntimeError``。"""
    try:
        async with await _runtime_attr("build_runtime_client")(config, timeout=timeout, connect_timeout=5.0) as client:
            response = await client.post("embeddings", json=payload)
            _runtime_attr("_raise_for_status")(response, config)
            return _runtime_attr("_json_body")(response)
    except LLMRuntimeError:
        raise
    except (httpx.HTTPError, LLMEndpointPolicyError) as exc:
        raise await _runtime_attr("_transport_error")(config, exc, subject="Embedding ") from exc


async def embedding(
    config: ResolvedLLMConfig,
    text: str,
    *,
    instruction: str | None = None,
    timeout: float = 30.0,
) -> list[float]:
    """``instruction`` 只对指令感知模型生效（见 :func:`embedding_input_text`）。"""
    payload: dict[str, object] = {
        "model": config.model_name,
        "input": embedding_input_text(config.model_name, text, instruction),
    }
    if config.embedding_dimensions:
        payload["dimensions"] = int(config.embedding_dimensions)
    body = await _post_embeddings(config, payload, timeout)
    return _parse_embedding_rows(body, 1, config.embedding_dimensions)[0]


async def embedding_batch(
    config: ResolvedLLMConfig,
    texts: list[str],
    *,
    instruction: str | None = None,
    timeout: float = 120.0,
) -> list[list[float]]:
    """批量向量化：按 ``EMBEDDING_BATCH_SIZE`` 分批发 ``/embeddings``，按输入顺序返回。"""
    if not texts:
        return []
    vectors: list[list[float]] = []
    for start in range(0, len(texts), _runtime_attr("EMBEDDING_BATCH_SIZE")):
        batch = texts[start:start + _runtime_attr("EMBEDDING_BATCH_SIZE")]
        payload: dict[str, object] = {
            "model": config.model_name,
            "input": [embedding_input_text(config.model_name, text, instruction) for text in batch],
        }
        if config.embedding_dimensions:
            payload["dimensions"] = int(config.embedding_dimensions)
        body = await _post_embeddings(config, payload, timeout)
        vectors.extend(_parse_embedding_rows(body, len(batch), config.embedding_dimensions))
    return vectors


@dataclass(frozen=True)
class RerankScore:
    """重排结果：``index`` 指向请求里的第几篇文档，``score`` 为相关度（越大越相关）。"""

    index: int
    score: float


def _parse_rerank_results(body: object, document_count: int) -> list[RerankScore]:
    """解析 Cohere / Jina 形态 ``{"results": [{"index", "relevance_score"}]}``（兼容 ``score`` 键）。"""
    results = body.get("results") if isinstance(body, dict) else None
    if not isinstance(results, list):
        raise LLMRuntimeError(
            "invalid_response", "重排接口返回缺少 results，不是兼容的 rerank 格式", kind="config"
        )
    scores: list[RerankScore] = []
    seen: set[int] = set()
    for item in results:
        if not isinstance(item, dict):
            continue
        index = item.get("index")
        raw = item.get("relevance_score", item.get("score"))
        if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < document_count:
            continue
        if isinstance(raw, bool) or not isinstance(raw, (int, float)) or raw != raw:
            continue
        if index in seen:
            continue
        seen.add(index)
        scores.append(RerankScore(index, float(raw)))
    if document_count and not scores:
        raise LLMRuntimeError("empty_response", "重排接口未返回有效分数", kind="output")
    return sorted(scores, key=lambda s: s.score, reverse=True)


async def rerank(
    config: ResolvedLLMConfig,
    query: str,
    documents: list[str],
    *,
    top_n: int | None = None,
    instruction: str | None = None,
    timeout: float = 30.0,
) -> list[RerankScore]:
    """POST ``{base}/rerank``（vLLM / LiteLLM 网关的 Cohere 兼容接口）；按分数从高到低返回。

    ``instruction`` 只对指令感知重排模型下发（Qwen3-Reranker 的 retrieval 指令）；
    其余模型不下发——Cohere 兼容网关对未知字段可能直接 400。
    """
    if not documents:
        return []
    payload: dict[str, object] = {"model": config.model_name, "query": query, "documents": documents}
    if top_n:
        payload["top_n"] = int(top_n)
    if instruction and supports_rerank_instruction(config.model_name):
        payload["instruction"] = instruction
    try:
        async with await _runtime_attr("build_runtime_client")(config, timeout=timeout, connect_timeout=5.0) as client:
            response = await client.post("rerank", json=payload)
            _runtime_attr("_raise_for_status")(response, config)
            body = _runtime_attr("_json_body")(response)
    except LLMRuntimeError:
        raise
    except (httpx.HTTPError, LLMEndpointPolicyError) as exc:
        raise await _runtime_attr("_transport_error")(config, exc, subject="重排 ") from exc
    return _parse_rerank_results(body, len(documents))


# 连接测试的输出预算：只为证明协议可用，不追求完整答复。
_PROBE_MAX_TOKENS = 16


async def _probe_chat_completion(config: ResolvedLLMConfig) -> None:
    """连接测试：与生产同一 transport / 鉴权 / payload（含思考强度），只验证协议可用。

    推理模型在小 max_tokens 下会把预算全部用于思考，返回 content=null +
    finish_reason=length（本机 vLLM Qwen3.5 实测 max_tokens=1 与 16 均如此）。这已证明
    端点、凭证、模型名与参数都被接受；按生产 `chat_sync` 的「必须有正文」判据测试，
    推理模型会永远激活失败。
    """
    payload = _runtime_attr("build_chat_payload")(
        config, [{"role": "user", "content": "hi"}],
        temperature=0.0, max_tokens=_PROBE_MAX_TOKENS, stream=False,
    )
    try:
        async with await _runtime_attr("build_runtime_client")(config, timeout=15.0) as client:
            response = await client.post("chat/completions", json=payload)
            _runtime_attr("_raise_for_status")(response, config)
            data = _runtime_attr("_json_body")(response)
    except LLMRuntimeError:
        raise
    except (httpx.HTTPError, LLMEndpointPolicyError) as exc:
        raise await _runtime_attr("_transport_error")(config, exc) from exc
    choices = data.get("choices") if isinstance(data, dict) else None
    if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
        raise LLMRuntimeError(
            "invalid_response", "模型响应缺少 choices，不是 OpenAI 兼容格式", kind="config"
        )


async def test_runtime_config(config: ResolvedLLMConfig) -> None:
    """用生产同路径验证配置，不改变启用状态。"""
    if config.model_type == AIModelType.chat:
        await _probe_chat_completion(config)
    elif config.model_type == AIModelType.embedding:
        await embedding(config, "test", timeout=15.0)
    elif config.model_type == AIModelType.rerank:
        await rerank(config, "test", ["test"], timeout=15.0)
    else:
        raise LLMRuntimeError(
            "unsupported_model_type", "该模型类型不走 LLM HTTP 测试", kind="config"
        )


async def probe_runtime_config(config: ResolvedLLMConfig) -> bool:
    """低成本健康探针；不返回上游正文。"""
    try:
        async with await _runtime_attr("build_runtime_client")(config, timeout=5.0, connect_timeout=3.0) as client:
            response = await client.get("models")
            return response.status_code == 200
    except Exception:
        return False