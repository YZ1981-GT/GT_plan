"""知识库索引运维（两套互斥入口）。

1. 默认（spec knowledge-retrieval-quality R6.4）：只统计可重新排队的知识文档
   （未删除、有正文、非私有）。``--apply`` 才把它们重置为 pending、``index_attempts=0``、
   ``index_due_at`` 清空，由索引 worker 接手。``--folder`` 只处理该文件夹。
   无 ``--apply`` 时退出码 0 且不写库。

2. ``--legacy-build``：按当前向量模型重建项目分区（spec enterprise-embedding-rerank-closure R5）。
   旧的无参数「直接全量重建」已改成上面的只读统计，避免切块规则变更脚本误写向量。
   ``--project`` / ``--global-only`` / ``--dry-run`` 仍走这一支。

用法（cwd=backend）：
    python scripts/ops/rebuild_knowledge_index.py
    python scripts/ops/rebuild_knowledge_index.py --folder <uuid>
    python scripts/ops/rebuild_knowledge_index.py --apply
    python scripts/ops/rebuild_knowledge_index.py --legacy-build
    python scripts/ops/rebuild_knowledge_index.py --dry-run
    python scripts/ops/rebuild_knowledge_index.py --project <uuid>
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
from app.models.knowledge_models import (  # noqa: E402
    KnowledgeAccessLevel,
    KnowledgeDocument,
    KnowledgeFolder,
)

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


def _requeue_filter(folder_id: UUID | None):
    """未删除、有正文、生效级别不是私有。文档级 private 优先，否则看文件夹。"""
    doc_private = KnowledgeDocument.access_level == KnowledgeAccessLevel.private
    folder_private = KnowledgeFolder.access_level == KnowledgeAccessLevel.private
    # NULL = 'private' 在 SQL 里是 UNKNOWN，不能写成 NOT (level = private OR ...)。
    not_private = sa.or_(
        sa.and_(KnowledgeDocument.access_level.is_not(None), sa.not_(doc_private)),
        sa.and_(KnowledgeDocument.access_level.is_(None), sa.not_(folder_private)),
    )
    has_text = sa.and_(
        KnowledgeDocument.content_text.is_not(None),
        sa.func.length(sa.func.trim(KnowledgeDocument.content_text)) > 0,
    )
    cond = sa.and_(
        KnowledgeDocument.is_deleted.is_(False),
        has_text,
        not_private,
    )
    if folder_id is not None:
        cond = sa.and_(cond, KnowledgeDocument.folder_id == folder_id)
    return cond


def _requeue_ids_stmt(folder_id: UUID | None):
    return (
        sa.select(KnowledgeDocument.id)
        .join(KnowledgeFolder, KnowledgeFolder.id == KnowledgeDocument.folder_id)
        .where(_requeue_filter(folder_id))
    )


async def execute_requeue(db, *, folder_id: UUID | None = None, apply: bool = False) -> int:
    """统计可重新排队的文档。``apply`` 为真才重置并提交；否则不写库。"""
    ids = list((await db.execute(_requeue_ids_stmt(folder_id))).scalars().all())
    if not apply:
        return len(ids)
    if ids:
        await db.execute(
            sa.update(KnowledgeDocument)
            .where(KnowledgeDocument.id.in_(ids))
            .values(index_status="pending", index_attempts=0, index_due_at=None)
        )
        await db.commit()
    return len(ids)


async def _requeue_main(folder_id: UUID | None, apply: bool) -> int:
    out = open(sys.stdout.fileno(), "w", encoding="utf-8", closefd=False)
    async with async_session() as db:
        count = await execute_requeue(db, folder_id=folder_id, apply=apply)
    scope = str(folder_id) if folder_id is not None else "all"
    if apply:
        out.write(f"已重新排队 {count} 篇（folder={scope}）。索引 worker 会接手。\n")
    else:
        out.write(f"可重新排队 {count} 篇（folder={scope}）。未写库；加 --apply 才排队。\n")
    out.flush()
    return 0


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="知识库索引：默认只统计可重新排队的文档")
    parser.add_argument("--folder", type=UUID, default=None, help="只统计 / 排队该文件夹")
    parser.add_argument("--apply", action="store_true", help="把可重建文档重置为 pending，由 worker 接手")
    parser.add_argument(
        "--legacy-build", action="store_true",
        help="按当前向量模型重建项目分区（旧行为；无此参数时不再直接重建）",
    )
    parser.add_argument("--project", type=UUID, default=None, help="legacy-build：只重建该项目分区")
    parser.add_argument("--global-only", action="store_true", help="legacy-build：只重建全局公共文档分区")
    parser.add_argument("--dry-run", action="store_true", help="legacy-build：只报告签名分布，不重建")
    args = parser.parse_args(argv)
    legacy = args.legacy_build or args.project is not None or args.global_only or args.dry_run
    if legacy and (args.apply or args.folder is not None):
        parser.error("--apply / --folder 是重新排队，不能和 --legacy-build / --project / --global-only / --dry-run 一起用")
    if legacy:
        failures = asyncio.run(run(args.project, args.global_only, args.dry_run))
        sys.exit(1 if failures else 0)
    sys.exit(asyncio.run(_requeue_main(args.folder, args.apply)))


if __name__ == "__main__":
    main()
