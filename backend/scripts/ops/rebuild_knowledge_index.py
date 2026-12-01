"""按当前向量模型全量重建知识库索引（spec enterprise-embedding-rerank-closure R5）。

为什么需要它：``knowledge_index.embedding_model`` 记录生成该分块的向量模型签名
（``模型名@维度``）。检索只与**同签名**分块比较相似度，因此切换向量模型（例如启用
``wemm-embedding-4b``）后，旧签名的分块不会参与比较：

- 普通检索（``semantic_search``）静默退化为词法兜底；
- 严格检索（``semantic_search_strict`` / DSH ``kb_search``）直接报
  「知识库索引需按当前向量模型重建」。

而 ``KnowledgeIndexService.build_index()`` 在生产代码里没有调用方，也没有 HTTP 入口，
所以模型切换后必须用本脚本重建。

用法（cwd=backend）：
    python scripts/ops/rebuild_knowledge_index.py                 # 全部项目 + 全局公共分区
    python scripts/ops/rebuild_knowledge_index.py --dry-run       # 只报告签名分布，不重建
    python scripts/ops/rebuild_knowledge_index.py --project <uuid>
    python scripts/ops/rebuild_knowledge_index.py --global-only

前置条件：向量模型已在「模型配置」里启用、已录入 Key、且「测试连接」通过
（``/embeddings`` 真发一次）。否则每个项目都会失败并打印原因。
"""

from __future__ import annotations

import argparse
import asyncio
import importlib
import pkgutil
import sys
from pathlib import Path
from uuid import UUID

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

import sqlalchemy as sa  # noqa: E402

import app.models  # noqa: E402
from app.core.database import async_session  # noqa: E402
from app.models.ai_models import KnowledgeIndex  # noqa: E402
from app.models.core import Project  # noqa: E402
from app.services.ai_service import AIService  # noqa: E402
from app.services.indexing_pipeline import GLOBAL_KB_PROJECT_ID  # noqa: E402
from app.services.knowledge_index_service import KnowledgeIndexService  # noqa: E402

# 与应用启动一致：导入全部模型子模块（外键目标表要在 metadata 里）
for _m in pkgutil.walk_packages(app.models.__path__, "app.models."):
    importlib.import_module(_m.name)


async def _signature_counts(db) -> dict[str, int]:
    """当前索引里的向量模型签名分布（None 记为「未记录签名」）。"""
    rows = await db.execute(
        sa.select(KnowledgeIndex.embedding_model, sa.func.count())
        .where(KnowledgeIndex.is_deleted == sa.false())
        .group_by(KnowledgeIndex.embedding_model)
    )
    return {(sig or "（未记录签名）"): int(count) for sig, count in rows.all()}


async def _targets(db, project: UUID | None, global_only: bool) -> list[tuple[UUID, str]]:
    """待重建分区：项目分区 + 全局公共文档哨兵分区。"""
    if project is not None:
        return [(project, str(project))]
    if global_only:
        return [(GLOBAL_KB_PROJECT_ID, "全局公共文档分区")]
    rows = await db.execute(
        sa.select(Project.id, Project.client_name, Project.audit_year)
        .where(Project.is_deleted == sa.false())
        .order_by(Project.audit_year, Project.client_name)
    )
    targets = [
        (pid, f"{name}（{year}）") for pid, name, year in rows.all()
    ]
    targets.append((GLOBAL_KB_PROJECT_ID, "全局公共文档分区"))
    return targets


async def _active_embedding_model(db) -> str:
    """当前生效的向量模型名（未启用时返回空串）。"""
    try:
        route = await AIService(db).embedding_route()
    except Exception as exc:  # noqa: BLE001 - 只是报告用
        return f"（读取失败：{type(exc).__name__}）"
    config = next((c.config for c in route if c.config is not None), None)
    return config.model_name if config is not None else "（未启用向量模型）"


async def run(project: UUID | None, global_only: bool, dry_run: bool) -> int:
    out = open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False)
    failures = 0
    async with async_session() as db:
        model = await _active_embedding_model(db)
        before = await _signature_counts(db)
        out.write(f"当前生效向量模型：{model}\n")
        out.write(f"重建前签名分布：{before or '（索引为空）'}\n")

        targets = await _targets(db, project, global_only)
        out.write(f"待重建分区：{len(targets)} 个\n")
        if dry_run:
            for pid, label in targets:
                out.write(f"  [dry-run] {label}  {pid}\n")
            out.write("试运行：未重建任何分区\n")
            out.flush()
            return 0

        for index, (pid, label) in enumerate(targets, start=1):
            service = KnowledgeIndexService(db)
            try:
                chunks = await service.build_index(pid)
            except Exception as exc:  # noqa: BLE001 - 单个分区失败不阻断其余分区
                failures += 1
                out.write(f"  [{index}/{len(targets)}] {label}：失败 {type(exc).__name__}: {exc}\n")
                await db.rollback()
                continue
            out.write(f"  [{index}/{len(targets)}] {label}：{chunks} 个分块\n")
            out.flush()

        after = await _signature_counts(db)
        out.write(f"重建后签名分布：{after or '（索引为空）'}\n")
        if failures:
            out.write(f"完成，但有 {failures} 个分区失败（见上）\n")
        else:
            out.write("完成：全部分区已按当前向量模型重建\n")
    out.flush()
    return failures


def main() -> None:
    parser = argparse.ArgumentParser(description="按当前向量模型全量重建知识库索引")
    parser.add_argument("--project", type=UUID, default=None, help="只重建该项目分区")
    parser.add_argument("--global-only", action="store_true", help="只重建全局公共文档分区")
    parser.add_argument("--dry-run", action="store_true", help="只报告签名分布与待重建分区，不重建")
    args = parser.parse_args()
    failures = asyncio.run(run(args.project, args.global_only, args.dry_run))
    sys.exit(1 if failures else 0)


if __name__ == "__main__":
    main()
