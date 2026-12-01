"""探测企业模型（对话 / 向量 / 重排 / OCR / 版面解析）是否真的可用。

走与前端「调用路由」面板同一条路径（``model_route_status.collect_route_status``）：
真发 ``/chat/completions``、``/embeddings``、``/rerank`` 与 OCR 请求，而不是只看
``GET /models`` —— 网关把模型名列在 ``/models`` 里，不代表它挂了对应接口
（本机 8100 就是「/models 200 但没有 /embeddings」）。

用法（cwd=backend）：
    python scripts/verify/probe_enterprise_models.py
    python scripts/verify/probe_enterprise_models.py --kind embedding --kind rerank
    python scripts/verify/probe_enterprise_models.py --refresh      # 忽略探测缓存
    python scripts/verify/probe_enterprise_models.py --no-endpoints # 不打印端点地址
    python scripts/verify/probe_enterprise_models.py --deep         # 追加维度 / 指令 / 打分校验

``--deep`` 额外验证三件事（都是「探测通过」看不出来的）：
1. 向量维度是否等于 ``INDEX_VECTOR_DIM``（不等就写不进 ``vector(1024)``）；
2. query 侧 instruction 是否真的改变了向量（加了前缀还完全一样 ⇒ 网关忽略了前缀）；
3. 重排是否把相关段落排在前面；
4. 向量模型与 OCR 模型是否共用同一个 Key（只打印指纹，不打印 Key）。

退出码：0 = 每个被探测的类都有可用候选；1 = 至少一类全部不可用。
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import importlib
import pkgutil
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import sqlalchemy as sa  # noqa: E402

import app.models  # noqa: E402
from app.core.database import async_session  # noqa: E402
from app.models.ai_models import AIModelConfig, AIModelType  # noqa: E402
from app.services.ai_model_secret_service import decrypt_api_key  # noqa: E402
from app.services.knowledge_vector_support import (  # noqa: E402
    INDEX_VECTOR_DIM,
    KB_RETRIEVAL_INSTRUCTION,
)
from app.services.llm_runtime import embedding, rerank, resolve_route  # noqa: E402
from app.services.model_route_status import KINDS, collect_route_status  # noqa: E402

# 与应用启动一致：导入全部模型子模块（外键目标表要在 metadata 里）
for _m in pkgutil.walk_packages(app.models.__path__, "app.models."):
    importlib.import_module(_m.name)

_MARK = {"available": "OK  ", "unavailable": "FAIL", "unknown": "??  "}


def _fingerprint(secret: str | None) -> str:
    """Key 指纹（sha256 前 8 位）：只用于判断两个模型是否共用同一把 Key。"""
    if not secret:
        return "（无 Key）"
    return hashlib.sha256(secret.encode("utf-8")).hexdigest()[:8]


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = sum(x * x for x in a) ** 0.5
    nb = sum(y * y for y in b) ** 0.5
    return dot / (na * nb) if na and nb else 0.0


async def _deep_checks(db, out) -> list[str]:
    """维度 / 指令 / 打分 / Key 共用四项校验；返回失败项说明。"""
    problems: list[str] = []

    emb_route = await resolve_route(db, AIModelType.embedding)
    emb_config = next((c.config for c in emb_route if c.config is not None), None)
    if emb_config is None:
        problems.append("向量模型未启用，跳过维度与指令校验")
    else:
        plain = await embedding(emb_config, "应收账款坏账准备的计提方法", timeout=30.0)
        guided = await embedding(
            emb_config, "应收账款坏账准备的计提方法",
            instruction=KB_RETRIEVAL_INSTRUCTION, timeout=30.0,
        )
        out.write(
            f"\n[深度校验] 向量 {emb_config.model_name}："
            f"维度 {len(plain)}（索引列要求 {INDEX_VECTOR_DIM}）\n"
        )
        if len(plain) != INDEX_VECTOR_DIM:
            problems.append(f"向量维度 {len(plain)} ≠ {INDEX_VECTOR_DIM}，写不进 vector(1024)")
        same = _cosine(plain, guided)
        out.write(
            f"  带 instruction 与不带 instruction 的余弦相似度：{same:.6f}"
            f"（{'前缀未生效' if same > 0.999999 else '前缀已生效'}）\n"
        )
        if same > 0.999999:
            problems.append("query 侧 instruction 未改变向量，网关可能忽略了 Instruct 前缀")

    rr_route = await resolve_route(db, AIModelType.rerank)
    rr_config = next((c.config for c in rr_route if c.config is not None), None)
    if rr_config is None:
        problems.append("重排模型未启用，跳过打分校验")
    else:
        docs = ["固定资产折旧年限为 5 年", "应收账款坏账准备按账龄分析法计提"]
        scores = await rerank(
            rr_config, "坏账准备怎么计提", docs,
            instruction=KB_RETRIEVAL_INSTRUCTION, timeout=30.0,
        )
        out.write(f"\n[深度校验] 重排 {rr_config.model_name}：{[(s.index, round(s.score, 4)) for s in scores]}\n")
        if not scores or scores[0].index != 1:
            problems.append("重排未把相关段落（坏账准备）排在第一")

    rows = (
        await db.execute(
            sa.select(AIModelConfig.model_name, AIModelConfig.model_type, AIModelConfig.api_key_ciphertext)
            .where(AIModelConfig.is_deleted == sa.false(), AIModelConfig.is_active == sa.true())
        )
    ).all()
    prints = {
        (name, mtype.value): _fingerprint(decrypt_api_key(cipher))
        for name, mtype, cipher in rows
    }
    emb_print = next((v for (n, t), v in prints.items() if t == AIModelType.embedding.value), None)
    out.write("\n[深度校验] Key 指纹（同一指纹 = 共用同一把 Key）\n")
    for (name, mtype), value in sorted(prints.items()):
        out.write(f"  {mtype:14s} {name:32s} {value}\n")
    ocr_prints = {v for (n, t), v in prints.items() if t == AIModelType.ocr.value}
    if emb_print and ocr_prints:
        shared = emb_print in ocr_prints
        out.write(f"  向量模型与 OCR 模型共用同一把 Key：{'是' if shared else '否'}\n")
    return problems


async def run(kinds: list[str], refresh: bool, show_endpoints: bool, deep: bool) -> int:
    out = open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False)
    async with async_session() as db:
        result = await collect_route_status(
            db, refresh=refresh, probe_kinds=kinds, include_endpoints=show_endpoints
        )
        out.write(f"探测时间：{result['checked_at']}\n")
        missing: list[str] = []
        for route in result["routes"]:
            if route["kind"] not in kinds:
                continue
            out.write(f"\n[{route['label']}] kind={route['kind']} policy={route['policy']}\n")
            if route["error"]:
                out.write(f"  读取配置失败：{route['error']}\n")
            if not route["candidates"]:
                out.write("  （没有已启用的候选）\n")
                missing.append(route["kind"])
                continue
            for cand in route["candidates"]:
                latency = f"{cand['latency_ms']}ms" if cand.get("latency_ms") is not None else "-"
                endpoint = f"  {cand['endpoint']}" if show_endpoints and cand.get("endpoint") else ""
                out.write(
                    f"  {_MARK.get(cand['status'], cand['status'])} "
                    f"{cand.get('model_name')} [{cand.get('deployment')}] "
                    f"{latency}  {cand.get('reason')}{endpoint}\n"
                )
            if route["effective"] is None:
                missing.append(route["kind"])
        problems = await _deep_checks(db, out) if deep else []
    out.write("\n")
    if missing:
        out.write(f"结论：以下类没有可用候选 → {', '.join(missing)}\n")
    else:
        out.write("结论：全部被探测的类都有可用候选\n")
    for item in problems:
        out.write(f"  ⚠ {item}\n")
    out.flush()
    return 1 if missing or problems else 0


def main() -> None:
    parser = argparse.ArgumentParser(description="探测企业模型可用性（真发请求）")
    parser.add_argument(
        "--kind", action="append", choices=list(KINDS), default=None,
        help="只探测该类（可重复）；默认全部",
    )
    parser.add_argument("--refresh", action="store_true", help="忽略探测缓存，强制重探")
    parser.add_argument("--no-endpoints", action="store_true", help="不打印端点地址")
    parser.add_argument("--deep", action="store_true", help="追加维度 / 指令 / 打分 / Key 共用校验")
    args = parser.parse_args()
    kinds = args.kind or list(KINDS)
    sys.exit(asyncio.run(run(kinds, args.refresh, not args.no_endpoints, args.deep)))


if __name__ == "__main__":
    main()
