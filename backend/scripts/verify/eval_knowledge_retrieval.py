"""知识库检索质量评估：NDCG@10 / MRR@10 / Recall@20，三条检索路径对照。

为什么需要它：项目此前对检索质量**零度量**。改分块、改融合、改重排都只能靠肉眼看
「排序对不对」，无法判断改动是收益还是回退。

三条路径（同一份金标准、同一批分块）：

- ``current``  —— ``semantic_search``，生产实际行为（向量 + 词法 + 重排合并）
- ``vector``   —— ``_vector_search``，纯向量召回
- ``lexical``  —— ``_bm25_fallback``，纯 BM25（jieba + 审计词典分词）

指标零依赖内联实现（不引入 ranx：它会拖进 numba + llvmlite，而本项目
``requirements.txt`` 连 numpy 都没钉版本；30 条查询的规模用不着 Numba）。

用法（cwd=backend）：
    python scripts/verify/eval_knowledge_retrieval.py
    python scripts/verify/eval_knowledge_retrieval.py --project <uuid>
    python scripts/verify/eval_knowledge_retrieval.py --kind paraphrase   # 只看语义改写
    python scripts/verify/eval_knowledge_retrieval.py --json              # 机器可读输出

退出码：0 = 评估完成；1 = 金标准集或索引不可用。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import math
import pkgutil
import sys
from pathlib import Path
from typing import Any
from uuid import UUID

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import app.models  # noqa: E402
from app.core.database import async_session  # noqa: E402
from app.services.knowledge_index_service import KnowledgeIndexService  # noqa: E402

# 与应用启动一致：导入全部模型子模块（外键目标表要在 metadata 里）
for _m in pkgutil.walk_packages(app.models.__path__, "app.models."):
    importlib.import_module(_m.name)

GOLDEN = Path(__file__).with_name("kb_golden_queries.json")
TOP_K = 20
NDCG_K = 10
MRR_K = 10
RECALL_K = 20


def _dcg(gains: list[int]) -> float:
    return sum(g / math.log2(i + 2) for i, g in enumerate(gains))


def ndcg_at_k(ranked: list[int], k: int) -> float:
    """二值相关性 NDCG@k：ranked 是按检索顺序排列的 0/1 列表。"""
    gains = ranked[:k]
    ideal = sorted(ranked, reverse=True)[:k]
    best = _dcg(ideal)
    return _dcg(gains) / best if best else 0.0


def mrr_at_k(ranked: list[int], k: int) -> float:
    for index, gain in enumerate(ranked[:k]):
        if gain:
            return 1.0 / (index + 1)
    return 0.0


def recall_at_k(ranked: list[int], total_relevant: int, k: int) -> float:
    if not total_relevant:
        return 0.0
    return sum(1 for gain in ranked[:k] if gain) / total_relevant


def _relevant(content: str, terms: list[str]) -> bool:
    return any(term in content for term in terms)


async def _run(service: KnowledgeIndexService, project: UUID, query: str, path: str) -> list[dict[str, Any]]:
    if path == "current":
        return await service.semantic_search(project, query, top_k=TOP_K, scope="project_data")
    if path == "vector":
        return await service._vector_search(project, query, TOP_K, "project_data")
    return await service._bm25_fallback(project, query, TOP_K, "project_data")


async def evaluate(project: UUID, kinds: list[str] | None, as_json: bool) -> int:
    out = open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False)
    spec = json.loads(GOLDEN.read_text(encoding="utf-8"))
    queries = [q for q in spec["queries"] if not kinds or q["kind"] in kinds]
    if not queries:
        out.write("金标准集为空（--kind 过滤后无查询）\n")
        return 1

    paths = ("current", "vector", "lexical")
    totals = {path: {"ndcg": 0.0, "mrr": 0.0, "recall": 0.0} for path in paths}
    per_kind: dict[str, dict[str, dict[str, float]]] = {}
    rows: list[dict[str, Any]] = []

    async with async_session() as db:
        service = KnowledgeIndexService(db)
        for item in queries:
            query, terms, kind = item["query"], item["terms"], item["kind"]
            row: dict[str, Any] = {"query": query, "kind": kind, "paths": {}}
            for path in paths:
                try:
                    hits = await _run(service, project, query, path)
                except Exception as exc:  # noqa: BLE001 - 单条失败不阻断整轮评估
                    row["paths"][path] = {"error": f"{type(exc).__name__}: {exc}"}
                    continue
                ranked = [1 if _relevant(str(h.get("content") or ""), terms) else 0 for h in hits]
                total_relevant = sum(ranked)
                metrics = {
                    "ndcg": ndcg_at_k(ranked, NDCG_K),
                    "mrr": mrr_at_k(ranked, MRR_K),
                    "recall": recall_at_k(ranked, total_relevant, RECALL_K),
                    "hits": len(hits),
                    "relevant_in_topk": total_relevant,
                }
                row["paths"][path] = metrics
                totals[path]["ndcg"] += metrics["ndcg"]
                totals[path]["mrr"] += metrics["mrr"]
                totals[path]["recall"] += metrics["recall"]
                bucket = per_kind.setdefault(kind, {}).setdefault(
                    path, {"ndcg": 0.0, "mrr": 0.0, "recall": 0.0, "n": 0}
                )
                bucket["ndcg"] += metrics["ndcg"]
                bucket["mrr"] += metrics["mrr"]
                bucket["recall"] += metrics["recall"]
                bucket["n"] += 1
            rows.append(row)

    count = len(queries)
    summary = {
        path: {name: round(value / count, 4) for name, value in totals[path].items()}
        for path in paths
    }
    by_kind = {
        kind: {
            path: {
                name: round(value / bucket["n"], 4)
                for name, value in bucket.items() if name != "n"
            }
            for path, bucket in buckets.items()
        }
        for kind, buckets in per_kind.items()
    }

    if as_json:
        out.write(json.dumps({"summary": summary, "by_kind": by_kind, "rows": rows}, ensure_ascii=False, indent=2))
        out.write("\n")
        out.flush()
        return 0

    out.write(f"评估项目：{project}    查询数：{count}\n")
    out.write(f"指标：NDCG@{NDCG_K} / MRR@{MRR_K} / Recall@{RECALL_K}（top_k={TOP_K}，二值相关性）\n\n")
    out.write(f"{'路径':<10}{'NDCG@10':>10}{'MRR@10':>10}{'Recall@20':>12}\n")
    for path in paths:
        m = summary[path]
        out.write(f"{path:<10}{m['ndcg']:>10.4f}{m['mrr']:>10.4f}{m['recall']:>12.4f}\n")

    out.write("\n按查询类型：\n")
    for kind, buckets in sorted(by_kind.items()):
        out.write(f"  [{kind}]\n")
        for path in paths:
            if path not in buckets:
                continue
            m = buckets[path]
            out.write(f"    {path:<10}{m['ndcg']:>10.4f}{m['mrr']:>10.4f}{m['recall']:>12.4f}\n")

    misses = [
        row for row in rows
        if row["paths"].get("current", {}).get("relevant_in_topk", 0) == 0
    ]
    if misses:
        out.write(f"\ncurrent 路径零命中的查询（{len(misses)} 条）：\n")
        for row in misses:
            out.write(f"  [{row['kind']}] {row['query']}\n")
    out.flush()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="知识库检索质量评估（NDCG/MRR/Recall）")
    parser.add_argument("--project", type=UUID, default=None, help="覆盖金标准集里的 eval_project")
    parser.add_argument("--kind", action="append", choices=["exact", "detail", "paraphrase"], default=None,
                        help="只评估该类查询（可重复）")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args()
    project = args.project
    if project is None:
        project = UUID(json.loads(GOLDEN.read_text(encoding="utf-8"))["eval_project"])
    sys.exit(asyncio.run(evaluate(project, args.kind, args.json)))


if __name__ == "__main__":
    main()
