"""项目级公式健康度聚合服务（spec: formula-management-deep-optimization · R2）。

六维度指标：
1. push_coverage — 推送覆盖率（D~N 各循环接入率）
2. push_success_rate — 最近一次推送的 written/skipped/conflict 分布
3. formula_config_rate — 报表行有公式 vs 无公式的比例
4. pending_conflicts — FormulaSyncItem status=pending 的计数
5. cross_check_pass_rate — 最近一次 cross_check 的 pass/fail
6. stale_ratio — 过期的报表/附注数量
"""
from __future__ import annotations

import logging
import uuid
from typing import Any

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)


async def compute_health(
    db: AsyncSession, project_id: uuid.UUID, year: int
) -> dict[str, Any]:
    """聚合六维度公式健康指标。纯只读，不写数据。"""
    return {
        "project_id": str(project_id),
        "year": year,
        "push_coverage": _push_coverage(),
        "project_push_coverage": await _project_push_coverage(db, project_id, year),
        "push_success_rate": await _last_run_stats(db, project_id, year),
        "formula_config_rate": await _config_coverage(db, project_id, year),
        "pending_conflicts": await _pending_count(db, project_id),
        "cross_check_pass_rate": await _cross_check_stats(db, project_id, year),
        "consistency_gate_summary": await _consistency_gate_stats(db, project_id, year),
        "stale_ratio": await _stale_stats(db, project_id, year),
    }


# ── 维度 1：推送覆盖率（复用 coverage.py 纯函数） ──────────────────────────


def _push_coverage() -> dict[str, Any]:
    """D~N 各循环的接入率。纯函数，不碰 DB。"""
    try:
        from app.services.formula_push.coverage import load_coverage
        return load_coverage()
    except Exception:
        logger.warning("推送覆盖率计算失败", exc_info=True)
        return {"total_registered": 0, "total_codes": 0, "percentage": 0, "cycles": []}


async def _project_push_coverage(
    db: AsyncSession, project_id: uuid.UUID, year: int
) -> dict[str, Any]:
    """项目级推送覆盖率：该项目实际推送覆盖了多少个 wp_code。"""
    try:
        from app.models.formula_push_models import FormulaPushState

        # 该项目有推送状态的去重 wp_code（从 addr_id 提取首段）
        rows = (await db.execute(
            sa.select(FormulaPushState.addr_id).where(
                FormulaPushState.project_id == project_id,
                FormulaPushState.year == year,
            )
        )).scalars().all()
        # addr_id 格式: "E1/明细表E1-1/item.field" 或 "note://五、1/表/行.end"
        covered_codes: set[str] = set()
        for addr in rows:
            if addr and not addr.startswith("note://"):
                code = addr.split("/")[0].split("[")[0]
                if code:
                    covered_codes.add(code)
        return {
            "project_covered_codes": len(covered_codes),
            "covered_wp_codes": sorted(covered_codes)[:50],
        }
    except Exception:
        logger.warning("项目推送覆盖率查询失败", exc_info=True)
        return {"project_covered_codes": 0, "covered_wp_codes": []}


# ── 维度 2：最近一次推送统计 ────────────────────────────────────────────────


async def _last_run_stats(
    db: AsyncSession, project_id: uuid.UUID, year: int
) -> dict[str, Any]:
    """查 formula_push_run 最近一条。"""
    try:
        from app.models.formula_push_models import FormulaPushRun

        row = (await db.execute(
            sa.select(FormulaPushRun)
            .where(
                FormulaPushRun.project_id == project_id,
                FormulaPushRun.year == year,
            )
            .order_by(FormulaPushRun.started_at.desc())
            .limit(1)
        )).scalars().first()
        if row is None:
            return {"has_run": False}
        total = row.written_count + row.unchanged_count + row.kept_count + row.skipped_count
        return {
            "has_run": True,
            "status": row.status,
            "trigger": row.trigger_source,
            "written": row.written_count,
            "unchanged": row.unchanged_count,
            "kept": row.kept_count,
            "skipped": row.skipped_count,
            "total": total,
            "success_rate": round(
                (row.written_count + row.unchanged_count + row.kept_count) / total * 100, 1
            ) if total > 0 else 0,
            "started_at": row.started_at.isoformat() if row.started_at else None,
        }
    except Exception:
        logger.warning("推送统计查询失败", exc_info=True)
        return {"has_run": False, "error": "查询失败"}


# ── 维度 3：公式配置率（报表行有公式比例） ──────────────────────────────────


async def _config_coverage(
    db: AsyncSession, project_id: uuid.UUID, year: int
) -> dict[str, Any]:
    """统计项目有效报表配置中有公式的行数。

    ``report_config`` 没有 ``project_id`` 或 ``year`` 列。项目层通过
    ``applicable_standard = 'project:{project_id}'`` 表达，年度不是报表配置
    的持久化维度；这里必须复用有效配置加载器，和报表生成保持同一口径。
    """
    try:
        from app.services.formula_settings.effective_report import (
            load_effective_report_configs,
        )
        from app.services.report_config_service import ReportConfigService

        standard = await ReportConfigService.resolve_applicable_standard(db, project_id)
        rows = await load_effective_report_configs(
            db,
            standard=standard,
            project_id=project_id,
        )
        total = len(rows)
        with_formula = sum(
            1 for row in rows if row.formula is not None and str(row.formula).strip()
        )
        return {
            "available": True,
            "total_rows": total,
            "with_formula": with_formula,
            "without_formula": total - with_formula,
            "coverage_rate": round(with_formula / total * 100, 1) if total else 0,
        }
    except Exception:
        logger.warning(
            "公式配置率查询失败 [project=%s year=%s]",
            project_id,
            year,
            exc_info=True,
        )
        return {
            "available": False,
            "error": "FORMULA_CONFIG_COVERAGE_UNAVAILABLE",
            "message": "公式配置率暂时无法读取",
            "total_rows": None,
            "with_formula": None,
            "without_formula": None,
            "coverage_rate": None,
        }


# ── 维度 4：冲突待确认数 ───────────────────────────────────────────────────


async def _pending_count(db: AsyncSession, project_id: uuid.UUID) -> dict[str, Any]:
    """查 FormulaSyncItem status=pending 的计数。"""
    try:
        from app.models.formula_setting_models import FormulaSyncItem

        count_q = sa.select(sa.func.count()).select_from(FormulaSyncItem).where(
            FormulaSyncItem.project_id == project_id,
            FormulaSyncItem.status == "pending",
        )
        count = (await db.execute(count_q)).scalar() or 0
        return {"pending": count}
    except Exception:
        logger.warning("待确认项查询失败", exc_info=True)
        return {"pending": 0}


# ── 维度 5：表间审核通过率 ──────────────────────────────────────────────────


async def _cross_check_stats(
    db: AsyncSession, project_id: uuid.UUID, year: int
) -> dict[str, Any]:
    """查 cross_check_results 最近一批结果。"""
    try:
        from app.models.wp_optimization_models import CrossCheckResult as CrossCheckResultRow

        rows = (await db.execute(
            sa.select(CrossCheckResultRow.status)
            .where(
                CrossCheckResultRow.project_id == project_id,
                CrossCheckResultRow.year == year,
            )
        )).scalars().all()
        if not rows:
            return {"has_results": False, "total": 0}
        passed = sum(1 for s in rows if s == "passed")
        failed = sum(1 for s in rows if s == "failed")
        total = len(rows)
        return {
            "has_results": True,
            "total": total,
            "passed": passed,
            "failed": failed,
            "pass_rate": round(passed / total * 100, 1) if total > 0 else 0,
        }
    except Exception:
        logger.warning("表间审核统计查询失败", exc_info=True)
        return {"has_results": False, "total": 0}


# ── 一致性门禁执行统计 ───────────────────────────────────────────────────────


async def _consistency_gate_stats(
    db: AsyncSession, project_id: uuid.UUID, year: int
) -> dict[str, Any]:
    """即时运行门禁并按统一五态投影；查询失败显式标不可用。

    取项目看板「数据一致性」卡片同一服务（门禁全部检查项 + 调整额快照→实时一项），两处计数口径一致。
    """
    try:
        from app.services.consistency_check_service import ConsistencyCheckService

        return (await ConsistencyCheckService(db).check_full_chain(project_id, year))["execution_summary"]
    except Exception:
        logger.warning("一致性门禁统计失败", exc_info=True)
        return {
            "available": False,
            "counts": {"passed": 0, "failed": 0, "not_executed": 0, "not_applicable": 0, "error": 0},
            "executed": 0, "not_executed": 0, "unavailable": 0, "not_applicable": 0,
            "pass_rate": None, "execution_rate": None,
            "error": "CONSISTENCY_GATE_UNAVAILABLE",
        }


# ── 维度 6：过期占比 ───────────────────────────────────────────────────────


async def _stale_stats(
    db: AsyncSession, project_id: uuid.UUID, year: int
) -> dict[str, Any]:
    """统计报表行过期数（report_freshness.stale_clause：已标过期或计算版本不是当前版本）及计算失败 / 口径留空数。"""
    try:
        from app.services.report_freshness import count_summary

        counts = await count_summary(db, project_id, year)
        return {
            "report_total": counts.total,
            "report_stale": counts.stale,
            "report_stale_rate": round(
                counts.stale / counts.total * 100, 1
            ) if counts.total > 0 else 0,
            "report_calc_error": counts.calc_error,
            "report_blank": counts.blank,
        }
    except Exception:
        logger.warning("过期统计查询失败", exc_info=True)
        return {"report_total": 0, "report_stale": 0, "report_stale_rate": 0,
                "report_calc_error": 0, "report_blank": 0}
