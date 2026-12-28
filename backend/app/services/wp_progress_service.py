"""底稿交叉索引与完成度服务

Phase 9 Task 9.7: 交叉索引自动建立 + 完成度统计 + 超期预警
"""

from __future__ import annotations

import logging
import re
from datetime import date, timedelta
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.workpaper_models import WpCrossRef, WpIndex, WorkingPaper

logger = logging.getLogger(__name__)

#: 检查表存储只用到 wp_id 一列（轻量表引用，免得为统计 import 整个模型）
#: 科目主底稿编码：D~N 循环字母 + 数字、无后缀（D2、F1；D2-1 / D2A 不是）
_ACCOUNT_WP = re.compile(r"[D-N]\d+")

_CHECKLIST = sa.table("checklist_responses", sa.column("wp_id"))


class WpProgressService:
    """底稿完成度与交叉索引"""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def get_progress(self, project_id: UUID) -> dict:
        """按审计循环分组统计完成度

        A 循环特殊处理：除了底稿级 status（整体 prepared/reviewed），还读取
        FieldOverrideService 中各 A 类程序表的程序项完成率（procedure-level），
        提供更细粒度的"完成与报告"阶段进度。
        """
        # 已有数据：底稿在检查表存储里有内容（编制保存、导入、公式推送 / 一键刷新 / 一键抽凭写入都落这里）。
        # 与状态口径分开：状态是编制人的审计判断，刷新只填数、不代为标记「编制完成」。
        has_data = sa.exists().where(
            _CHECKLIST.c.wp_id == WorkingPaper.id
        ).where(WorkingPaper.wp_index_id == WpIndex.id, WorkingPaper.is_deleted == False)  # noqa
        rows = (await self.db.execute(
            sa.select(WpIndex.wp_code, WpIndex.audit_cycle, WpIndex.status, has_data.label("has_data"))
            .where(WpIndex.project_id == project_id, WpIndex.is_deleted == False)  # noqa
        )).all()

        is_trimmed, trim_unavailable = await self._trimmed_predicate(project_id)

        by_cycle: dict[str, dict] = {}
        for r in rows:
            cycle = r.audit_cycle or "OTHER"
            c = by_cycle.setdefault(cycle, {
                "total": 0, "not_started": 0, "in_progress": 0, "prepared": 0, "reviewed": 0, "archived": 0,
                "with_data": 0, "trimmed": 0, "accounts": 0, "accounts_with_data": 0,
            })
            # 分母 = 本项目裁剪后仍要做的底稿：粗裁或 C 类一键裁剪裁掉的整张底稿不计入
            if is_trimmed(r.wp_code):
                c["trimmed"] += 1
                continue
            c["total"] += 1
            status_key = r.status if r.status in c else "not_started"
            c[status_key] += 1
            if r.has_data:
                c["with_data"] += 1
            # 科目口径：一个科目的页签（D2-1 / D2-3…）数据都记在科目主底稿（D2）名下，
            # 按页签行数会严重低估 ⇒ 「已有数据」按科目主底稿算（A/B/C/S 与程序表不是科目，不进此口径）
            if _ACCOUNT_WP.fullmatch(r.wp_code or ""):
                c["accounts"] += 1
                if r.has_data:
                    c["accounts_with_data"] += 1

        total_all = sum(c["total"] for c in by_cycle.values())
        done_all = sum(c.get("prepared", 0) + c.get("reviewed", 0) + c.get("archived", 0) for c in by_cycle.values())
        data_all = sum(c["with_data"] for c in by_cycle.values())
        trimmed_all = sum(c["trimmed"] for c in by_cycle.values())
        accounts_all = sum(c["accounts"] for c in by_cycle.values())
        accounts_data_all = sum(c["accounts_with_data"] for c in by_cycle.values())
        overall_rate = round(done_all / total_all * 100, 1) if total_all > 0 else 0

        # A 循环程序级进度（从 FieldOverrideService 读 procedure_table:A* 的 status 字段）
        a_procedure_progress = await self._get_a_procedure_progress(project_id)

        return {
            "by_cycle": by_cycle,
            "total": total_all,
            "done": done_all,
            "with_data": data_all,
            "trimmed": trimmed_all,
            "accounts": accounts_all,
            "accounts_with_data": accounts_data_all,
            "total_before_trim": total_all + trimmed_all,
            "trim_unavailable": trim_unavailable,
            "rate": overall_rate,
            "a_procedure_progress": a_procedure_progress,
        }

    async def _trimmed_predicate(self, project_id: UUID):
        """返回 (底稿编码是否已被整张裁掉, 裁剪结果是否读取失败)。

        粗裁（程序裁剪页）与 C 类一键裁剪（表级记录里编码恰为整张底稿的那些）两路取并集；
        只裁掉底稿内部分页签的，底稿仍要做，照常计入。读取失败时按未裁剪统计并如实标出。
        """
        from app.services.procedure_scope_retention import load_trimmed_scope
        from app.services.sheet_trim_state import load_active_sheet_trims

        unavailable = False
        try:
            async with self.db.begin_nested():
                scope = await load_trimmed_scope(self.db, project_id)
        except Exception:  # noqa: BLE001 —— 统计不因裁剪读取失败整体 500
            logger.warning("load_trimmed_scope failed for %s", project_id, exc_info=True)
            scope, unavailable = None, True
        try:
            async with self.db.begin_nested():
                sheet_keys = {k.upper() for k in await load_active_sheet_trims(self.db, project_id)}
        except Exception:  # noqa: BLE001
            logger.warning("load_active_sheet_trims failed for %s", project_id, exc_info=True)
            sheet_keys, unavailable = set(), True

        def is_trimmed(code: str | None) -> bool:
            if not code:
                return False
            if code.upper() in sheet_keys:
                return True
            return bool(scope is not None and scope.is_trimmed(code))

        return is_trimmed, unavailable

    async def _get_a_procedure_progress(self, project_id: UUID) -> dict:
        """从 FieldOverrideService 读取 A 类程序表各项的完成状态，返回汇总进度。

        Returns: { total_items, completed_items, rate, by_wp: { A1: {total, completed}, ... } }
        """
        try:
            # 查所有 scope 以 procedure_table:A 开头的 field=status 的覆盖值
            stmt = sa.text("""
                SELECT scope, item_key, value
                FROM workpaper_field_overrides
                WHERE project_id = :pid
                  AND scope LIKE 'procedure_table:A%'
                  AND field = 'status'
            """)
            rows = (await self.db.execute(stmt, {"pid": str(project_id)})).all()

            by_wp: dict[str, dict] = {}
            total = 0
            completed = 0
            for r in rows:
                scope = r[0]  # 'procedure_table:A1'
                wp_code = scope.replace("procedure_table:", "")
                status_val = r[2]  # JSON value
                # value 可能是 JSON 字符串
                status = status_val if isinstance(status_val, str) else str(status_val or "")
                status = status.strip('"')

                if wp_code not in by_wp:
                    by_wp[wp_code] = {"total": 0, "completed": 0}
                by_wp[wp_code]["total"] += 1
                total += 1
                if status in ("completed", "not_applicable"):
                    by_wp[wp_code]["completed"] += 1
                    completed += 1

            rate = round(completed / total * 100, 1) if total > 0 else 0
            return {"total_items": total, "completed_items": completed, "rate": rate, "by_wp": by_wp}
        except Exception as e:
            logger.debug("A 循环程序级进度查询失败: %s", e)
            return {"total_items": 0, "completed_items": 0, "rate": 0, "by_wp": {}}

    async def get_overdue(self, project_id: UUID, days: int = 7) -> list[dict]:
        """超期底稿预警"""
        cutoff = date.today() - timedelta(days=days)
        q = (
            sa.select(
                WpIndex.id.label("wp_index_id"),
                WpIndex.wp_code,
                WpIndex.wp_name,
                WpIndex.audit_cycle,
                WpIndex.assigned_to,
                WpIndex.created_at,
                WorkingPaper.id.label("wp_id"),
            )
            .outerjoin(WorkingPaper, sa.and_(
                WorkingPaper.wp_index_id == WpIndex.id,
                WorkingPaper.is_deleted == False,  # noqa
            ))
            .where(
                WpIndex.project_id == project_id,
                WpIndex.is_deleted == False,  # noqa
                WpIndex.status == "not_started",
                WpIndex.created_at <= cutoff,
            )
            .order_by(WpIndex.created_at)
        )
        rows = (await self.db.execute(q)).all()
        return [
            {
                "wp_index_id": str(r.wp_index_id),
                "wp_id": str(r.wp_id) if r.wp_id else None,
                "wp_code": r.wp_code,
                "wp_name": r.wp_name,
                "audit_cycle": r.audit_cycle,
                "assigned_to": str(r.assigned_to) if r.assigned_to else None,
                "created_at": str(r.created_at),
                "overdue_days": (date.today() - r.created_at.date()).days if r.created_at else days,
            }
            for r in rows
        ]

    async def get_cross_refs(self, project_id: UUID) -> list[dict]:
        """获取底稿交叉引用关系（供力导向图可视化）"""
        q = (
            sa.select(WpCrossRef)
            .where(WpCrossRef.project_id == project_id)
        )
        rows = (await self.db.execute(q)).scalars().all()
        return [
            {
                "source_wp_id": str(r.source_wp_id),
                "target_wp_code": r.target_wp_code,
                "cell_reference": r.cell_reference,
            }
            for r in rows
        ]
