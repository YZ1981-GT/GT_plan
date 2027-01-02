"""知识库文档检索评测：对话面板实际走的检索路径（spec knowledge-retrieval-quality R7）。

与 ``eval_knowledge_retrieval.py``（只测业务数据分块）不同，本脚本测知识库文档：
调用 ``ContextBuilder._search_related_knowledge``（聊天面板取关联知识的同一个函数），
分两种宿主：

- ``global``  —— 知识库页面对话（无项目，``project_id=None``）
- ``project`` —— 项目内对话（业务数据分块与知识文档同场竞争名次）

指标（按名次看「关联知识」列表，项目模式里业务数据分块同样占名次）：

- ``doc@k``      —— 前 k 条里出现期望文档（或 alt_docs）
- ``passage@k``  —— 前 k 条里出现期望文档、且片段同时含全部 keys（段落命中）
- ``mrr``        —— 第一条段落命中的倒数名次（前 10 条内）

追问类（``history``）：新代码有 ``compose_retrieval_query`` 时按它补全检索语句，
旧代码只用本轮原话 —— 这正是要度量的差别。

用法（cwd=仓库根，``DATABASE_URL`` 不设 = 共享库，只读）：
    python backend/scripts/verify/eval_knowledge_doc_retrieval.py --out <报告.json>
退出码：0 完成；1 金标准与库内文档对不上（keys 不在期望文档正文里）。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import json
import pkgutil
import sys
import time
from pathlib import Path
from typing import Any
from uuid import UUID

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import app.models  # noqa: E402

for _m in pkgutil.walk_packages(app.models.__path__, "app.models."):
    importlib.import_module(_m.name)

GOLDEN = Path(__file__).with_name("kb_doc_golden_queries.json")
TOP_K = 10


def _compose(query: str, history: str | None) -> str:
    """新代码的追问补全；旧代码没有该函数时原样返回。"""
    if not history:
        return query
    try:
        from app.services.ai_chat.retrieval_query import compose_retrieval_query
    except ImportError:
        return query
    return compose_retrieval_query(query, [history])


def _doc_ok(item: dict[str, Any], name: str | None) -> bool:
    return bool(name) and name in {item["doc"], *item.get("alt_docs", [])}


def _passage_ok(item: dict[str, Any], name: str | None, content: str) -> bool:
    text = content or ""
    return _doc_ok(item, name) and all(k in text for k in item["keys"])


async def _check_golden(db: Any, golden: dict[str, Any]) -> list[str]:
    import sqlalchemy as sa

    from app.models.knowledge_models import KnowledgeDocument, KnowledgeFolder

    rows = (await db.execute(
        sa.select(KnowledgeDocument.name, KnowledgeDocument.content_text)
        .join(KnowledgeFolder, KnowledgeFolder.id == KnowledgeDocument.folder_id)
        .where(
            KnowledgeDocument.is_deleted.is_(False),
            KnowledgeFolder.name.in_(golden["corpus_folders"]),
        )
    )).all()
    by_name = {n: (c or "") for n, c in rows}
    problems = []
    for item in golden["items"]:
        text = by_name.get(item["doc"])
        if text is None:
            problems.append(f"{item['id']}: 库内没有文档 {item['doc']}")
            continue
        missing = [k for k in item["keys"] if k not in text]
        if missing:
            problems.append(f"{item['id']}: {item['doc']} 正文里没有 {missing}")
    return problems


async def _run(args: argparse.Namespace) -> int:
    import sqlalchemy as sa

    from app.core.database import async_session
    from app.models.core import User
    from app.services.doc_ai_context_builder import ContextBuilder

    golden = json.loads(GOLDEN.read_text(encoding="utf-8"))
    project_id = UUID(args.project or golden["project_id"])
    async with async_session() as db:
        problems = await _check_golden(db, golden)
        if problems:
            print("\n".join(problems))
            return 1
        user = (await db.execute(sa.select(User).where(User.username == args.user))).scalar_one()
        db_name = str(db.get_bind().url.database)

    report: dict[str, Any] = {"label": args.label, "database": db_name, "modes": {}}
    for mode in args.modes.split(","):
        per_item = []
        for item in golden["items"]:
            query = _compose(item["query"], item.get("history"))
            async with async_session() as db:
                builder = ContextBuilder(db)
                started = time.perf_counter()
                hits = await builder._search_related_knowledge(
                    project_id=project_id if mode == "project" else None,
                    query=query,
                    user=await db.get(User, user.id),
                )
                elapsed = time.perf_counter() - started
            ranked = [(getattr(h, "source_name", "") or "", h.content or "") for h in hits[:TOP_K]]
            doc_rank = next((i + 1 for i, (n, _) in enumerate(ranked) if _doc_ok(item, n)), None)
            passage_rank = next(
                (i + 1 for i, (n, c) in enumerate(ranked) if _passage_ok(item, n, c)), None
            )
            per_item.append({
                "id": item["id"], "type": item["type"], "query": query,
                "doc_rank": doc_rank, "passage_rank": passage_rank, "seconds": round(elapsed, 2),
                "top": [f"{n} | {c[:60]!r}" for n, c in ranked[:5]],
            })
        report["modes"][mode] = {"summary": _summarize(per_item), "items": per_item}
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for mode, body in report["modes"].items():
        print(mode, json.dumps(body["summary"]["all"], ensure_ascii=False))
    return 0


def _rate(items: list[dict[str, Any]], key: str, k: int) -> float:
    if not items:
        return 0.0
    return round(sum(1 for it in items if it[key] is not None and it[key] <= k) / len(items), 3)


def _summarize(items: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[str, list[dict[str, Any]]] = {"all": items}
    for it in items:
        groups.setdefault(it["type"], []).append(it)
    out = {}
    for name, group in groups.items():
        out[name] = {
            "n": len(group),
            "doc@1": _rate(group, "doc_rank", 1),
            "doc@5": _rate(group, "doc_rank", 5),
            "passage@1": _rate(group, "passage_rank", 1),
            "passage@3": _rate(group, "passage_rank", 3),
            "passage@10": _rate(group, "passage_rank", 10),
            "mrr": round(sum(1 / it["passage_rank"] for it in group if it["passage_rank"]) / len(group), 3),
            "avg_seconds": round(sum(it["seconds"] for it in group) / len(group), 2),
        }
    return out


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", required=True, help="报告 JSON 路径")
    parser.add_argument("--label", default="run")
    parser.add_argument("--project", default=None)
    parser.add_argument("--modes", default="global,project")
    parser.add_argument("--user", default="admin")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    raise SystemExit(main())
