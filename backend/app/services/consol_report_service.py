"""合并报表服务 (ConsolReportService)

核心功能：
- generate_consol_reports — 复用 Phase 1 Report_Engine，数据源切换为 consol_trial.consol_amount
- verify_balance — 合并资产负债表平衡校验

合并附注不在本服务：个别数按已确认映射从单体附注拉取（``consol_note_subtree_reaggregate``），
原四页签合并底稿生成器（generate_consol_workpaper）无调用方，2026-12-29 删除；合并工作底稿文件走
``consol_artifact_service``（kind=consol_workpaper）。原 7 骨架章节生成器无调用方，已于 2026-10-22 删除（consol-note-header-library-and-node-reaggregate R6.1）。

Validates: Requirements (Phase 2 合并报表)
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from typing import TYPE_CHECKING
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

if TYPE_CHECKING:
    from app.services.consol_calc_basis import CalcBasis

from app.models.consolidation_models import (
    Company,
    ConsolScope,
    ConsolTrial,
    EliminationEntry,
    GoodwillCalc,
    MinorityInterest,
    AccountCategory,
)
from app.models.audit_platform_models import TrialBalance
from app.services.ledger_import.sign_convention_types import BALANCE_TOLERANCE
from app.models.report_models import FinancialReport
from app.models.report_models import FinancialReportType
from app.schemas.consol_context import ConsolContext
from app.services.consol_context_service import validate_context
from app.services.consol_tree_service import TreeNode
from app.models.consolidation_schemas import (
    ConsolTrialRow,
    BalanceCheckResult,
    ConsolReportRow,
)
from app.services.goodwill_service import get_goodwill_list
from app.services.minority_interest_service import get_mi_list

logger = logging.getLogger(__name__)


# ============================================================================
# 辅助函数
# ============================================================================

def _decimal(v) -> Decimal:
    """安全转换为 Decimal"""
    if v is None:
        return Decimal("0")
    if isinstance(v, Decimal):
        return v
    try:
        return Decimal(str(v))
    except (InvalidOperation, ValueError):
        return Decimal("0")


def _safe_float(v) -> float:
    """安全转换为 float"""
    try:
        return float(_decimal(v))
    except (InvalidOperation, ValueError, TypeError):
        return 0.0


def _enum_text(value) -> str:
    return str(getattr(value, "value", value) or "")


def _source_accounts(formula: str | None) -> list[str]:
    """公式直接取数的科目（``TB`` 前缀）与区间（``SUM_TB`` 写作 ``起~止``），供报表行溯源。"""
    from app.services.consol_report_values import analyze_formula

    if not (formula or "").strip():
        return []
    shape = analyze_formula(formula)
    return sorted({*shape.tb_codes, *(f"{a}~{b}" for a, b in shape.tb_ranges)})


# ============================================================================
# 合并报表服务
# ============================================================================

class ConsolReportService:
    """合并报表服务

    报表生成复用 ``report_engine.evaluate_formula``（与单体同一编排与 L1 内核），取数为计算口径的合并数
    （``consol_report_values.BasisResolver``），与合并试算平衡表页、报表差额表同一个行求值函数。
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    # ------------------------------------------------------------------
    # 核心方法：生成合并报表
    # ------------------------------------------------------------------

    async def generate_consol_reports(
        self,
        project_id: UUID,
        year: int,
        applicable_standard: str | None = None,
        *,
        context: ConsolContext | None = None,
        tree: TreeNode | None = None,
        basis: "CalcBasis | None" = None,
    ) -> dict[str, list[dict]]:
        """生成合并报表并落库 ``financial_report``（spec consol-elimination-single-source-push §4.5）。

        - 取数：计算口径（``consol_calc_basis``，与差额表 / 合并试算同一套取数、归属、符号）根节点的合并数，
          经 ``consol_report_values.report_values`` 逐行求值 —— 与试算平衡表页、报表差额表同一个求值函数
          （ADR-CSP-002 / ADR-CSP-003）。不再读 ``consol_trial`` 落库值（``ConsolTrialResolver`` 已由它取代）。
        - 口径：``applicable_standard`` 为 ``soe_consolidated`` / ``listed_consolidated`` 时照用，
          其余（未传、``enterprise``、``CAS``）按项目模板类型解析（上市版 ⇒ listed，其余 ⇒ soe）。
        - 范围：配置里的全部报表类型（资产负债表、利润表、现金流量表、权益变动表、补充资料、减值准备）。
        - 留空：取不到数的行 ``current_period_amount = NULL`` 并在 ``blank_reason`` 写明原因（需求 3.5）。
        - 上期：取上年同一企业合并项目已生成的同行本期值；没有 ⇒ NULL（不按本年口径臆造上年数）。

        🔴 **不取单体调整额**：``ADJ()`` 取的是单体 ``adjustments`` / ``adjustment_entries``，合并域的调整与抵销
        是 ``consol_adjustment`` / ``consol_elimination``（合并数 = 个别数汇总 + 差额表），两者是不同会计概念，
        喂进来会把同一笔调整计两次 ⇒ 本路径**不传 adj_data**，``ADJ()`` 在合并口径按「不取数的函数」留空并说明。

        只 flush 不 commit。Returns ``{report_type: [row_dict]}``。
        """
        from app.services.consol_calc_basis import (
            MEASURE_CONSOLIDATED,
            load_calc_basis,
            node_measures,
            validate_calc_basis,
        )
        from app.services.consol_context_service import validate_context
        from app.services.consol_tree_service import build_tree
        from app.services.consol_report_values import (
            CONSOL_STANDARDS,
            load_report_rows,
            report_values,
            resolve_consol_standard,
        )

        from app.services.report_freshness import CALC_VERSION

        standard = applicable_standard if applicable_standard in CONSOL_STANDARDS else (
            await resolve_consol_standard(self.db, project_id)
        )
        rows = await load_report_rows(self.db, standard, project_id)
        resolved_tree = tree if tree is not None else (basis.tree if basis is not None else None)
        if resolved_tree is None and context is not None:
            resolved_tree = await build_tree(self.db, project_id)
        validate_context(context, project_id, year, tree=resolved_tree)
        resolved_basis = basis
        if resolved_basis is None:
            resolved_basis = await load_calc_basis(self.db, project_id, year, tree=resolved_tree)
        if resolved_basis is None:
            raise ValueError(f"企业树构建失败：找不到合并项目 {project_id}")
        validate_calc_basis(resolved_basis, project_id, year, tree=resolved_tree)
        values = await report_values(
            rows,
            node_measures(resolved_basis)[resolved_basis.tree.node_key][MEASURE_CONSOLIDATED],
            categories=resolved_basis.categories,
        )
        prior = await self._prior_year_amounts(project_id, year)
        # 含已软删的行：唯一索引 (project_id, year, report_type, row_code) 不带 is_deleted 谓词，
        # 同键只能复用原行（软删后重新出现的行次 INSERT 会撞唯一约束）
        existing = {
            (_enum_text(r.report_type), r.row_code): r
            for r in (await self.db.execute(
                sa.select(FinancialReport).where(
                    FinancialReport.project_id == project_id, FinancialReport.year == year,
                )
            )).scalars().all()
        }
        now = datetime.now(timezone.utc)
        results: dict[str, list[dict]] = {}
        wanted: set[tuple[str, str]] = set()
        for row in rows:
            key = (row.report_type, row.row_code)
            wanted.add(key)
            value = values[row.row_code]
            prior_amount = prior.get(key)
            source = _source_accounts(row.formula)
            record = existing.get(key)
            if record is None:
                record = FinancialReport(
                    project_id=project_id, year=year, report_type=FinancialReportType(row.report_type),
                    row_code=row.row_code,
                )
                self.db.add(record)
            record.is_deleted = False
            record.row_name = row.row_name
            # 无公式的行按 0 写（与合计行求值口径一致，合计 = 各行之和）；手工填数不在派生报表里保留
            record.current_period_amount = value.amount
            record.prior_period_amount = prior_amount
            record.formula_used = row.formula
            # 字典形态的 source_accounts 是权益变动表矩阵 / 减值表分列等人工编辑载荷 ⇒ 保留，只刷新科目清单形态
            if not isinstance(record.source_accounts, dict):
                record.source_accounts = source or None
            record.generated_at = now
            record.indent_level = row.indent_level
            record.is_total_row = row.is_total_row
            record.is_stale = False
            record.calc_version = CALC_VERSION
            record.calc_error = None
            record.blank_reason = value.reason
            results.setdefault(row.report_type, []).append({
                "report_type": row.report_type,
                "row_number": row.row_number,
                "row_code": row.row_code,
                "row_name": row.row_name,
                "indent_level": row.indent_level,
                "is_total_row": row.is_total_row,
                "current_period_amount": None if value.amount is None else str(value.amount),
                "prior_period_amount": None if prior_amount is None else str(prior_amount),
                "formula_used": row.formula,
                "source_accounts": source,
                "blank_reason": value.reason,
                "prior_blank_reason": None,
                "has_formula": value.has_formula,
            })
        # 当前口径里已不存在的行次（改了模板类型 / 配置删了行）软删，避免报表页混入另一口径的行
        for key, record in existing.items():
            if key not in wanted and not record.is_deleted:
                record.is_deleted = True
        await self.db.flush()
        return results

    async def _prior_year_amounts(self, project_id: UUID, year: int) -> dict[tuple[str, str], Decimal | None]:
        """上年同一企业合并项目已生成的合并报表本期值 ⇒ 本年上期值（没有上年合并项目或未生成 ⇒ 空）。"""
        from app.models.core import Project

        company_code = (await self.db.execute(
            sa.select(Project.company_code).where(Project.id == project_id)
        )).scalar_one_or_none()
        if not company_code:
            return {}
        prior_ids = [pid for (pid,) in (await self.db.execute(
            sa.select(Project.id).where(
                Project.company_code == company_code,
                Project.report_scope == "consolidated",
                Project.audit_year == year - 1,
                Project.is_deleted.is_(False),
            ).order_by(Project.created_at, Project.id)
        )).all()]
        if not prior_ids:
            return {}
        result = await self.db.execute(
            sa.select(FinancialReport.report_type, FinancialReport.row_code, FinancialReport.current_period_amount)
            .where(
                FinancialReport.project_id == prior_ids[0],
                FinancialReport.year == year - 1,
                FinancialReport.is_deleted.is_(False),
            )
        )
        return {(_enum_text(t), code): amount for t, code, amount in result.all()}


    # ------------------------------------------------------------------
    # 合并资产负债表平衡校验
    # ------------------------------------------------------------------

    async def verify_balance(
        self,
        project_id: UUID,
        year: int,
    ) -> BalanceCheckResult:
        """
        合并资产负债表平衡校验：资产总计 = 负债和所有者权益总计（没有总计行时 = 负债合计 + 所有者权益合计）。

        合计行按「合计标记 + 规范化行名」认（``bs_total_rows``）。原先按 ``"BS-0" in row_code`` 子串认行：国企模板
        BS-001~BS-099 都命中，资产总计被取成 BS-099、负债合计被取成备忘行 BS-155 的 0、权益恒 0（2026-12-21 实测
        会报差 7,806,438,506.10，真实差 560,726,267.25）。所有者权益合计已含少数股东权益，不再另加；少数股东权益与
        商誉只作展示。缺合计行、合计行金额为空、两侧都为 0（报表未生成或被清零）⇒ ``status=unknown``、不算平。

        Returns:
            BalanceCheckResult: 校验结果
        """
        # 从 financial_report 表获取合并报表数据
        bs_result = await self.db.execute(
            sa.select(FinancialReport)
            .where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.report_type == FinancialReportType.balance_sheet,
                FinancialReport.is_deleted.is_(False),
            )
            .order_by(FinancialReport.row_code)
        )
        bs_rows = list(bs_result.scalars().all())

        if not bs_rows:
            # 如果报表不存在，尝试从合并试算表计算
            return await self._verify_balance_from_consol_trial(project_id, year)

        from app.services.bs_total_rows import judge_bs_balance, pick_amount

        judged = judge_bs_balance(bs_rows, lambda diff: abs(diff) < BALANCE_TOLERANCE)  # ±1 元以内（统一容差）
        minority = pick_amount(bs_rows, "少数股东权益")
        goodwill = pick_amount(bs_rows, "商誉")
        return BalanceCheckResult(
            is_balanced=judged.is_balanced,
            status=judged.status,
            total_assets=judged.assets or Decimal("0"),
            total_liabilities=judged.liabilities or Decimal("0"),
            total_equity=judged.equity or Decimal("0"),
            minority_interest=minority or Decimal("0"),
            goodwill=goodwill or Decimal("0"),
            difference=judged.difference or Decimal("0"),
            issues=list(judged.issues),
        )

    async def _verify_balance_from_consol_trial(
        self,
        project_id: UUID,
        year: int,
    ) -> BalanceCheckResult:
        """从合并试算表计算平衡校验"""
        consol_result = await self.db.execute(
            sa.select(ConsolTrial).where(
                ConsolTrial.project_id == project_id,
                ConsolTrial.year == year,
                ConsolTrial.is_deleted.is_(False),
            )
        )
        consol_rows = list(consol_result.scalars().all())

        if not consol_rows:
            return BalanceCheckResult(
                is_balanced=False,
                status="unknown",
                issues=["合并试算表为空，请先生成合并试算表"],
            )

        total_assets = Decimal("0")
        total_liabilities = Decimal("0")
        total_equity = Decimal("0")

        for row in consol_rows:
            amount = row.consol_amount or Decimal("0")
            category = row.account_category

            if category == AccountCategory.asset:
                total_assets += amount
            elif category == AccountCategory.liability:
                total_liabilities += amount
            elif category == AccountCategory.equity:
                total_equity += amount

        # 少数股东权益 / 商誉只作展示：合并试算的权益与资产已含抵销分录生成的少数股东权益与商誉科目，
        # 与正式路径（按报表合计行判）同口径。原先把计算表里的两项再加一遍 ⇒ 同一批数据两条路径结论不同。
        mi_records = await get_mi_list(self.db, project_id, year)
        mi_total = sum((r.minority_equity or Decimal("0")) for r in mi_records)
        gw_records = await get_goodwill_list(self.db, project_id, year)
        gw_total = sum((r.carrying_amount or Decimal("0")) for r in gw_records)

        # 校验：资产为 0 一律不算平（右侧也约为 0 ⇒ 合并试算未算出数，无法判断）
        difference = total_assets - (total_liabilities + total_equity)
        is_balanced = total_assets != 0 and abs(difference) < BALANCE_TOLERANCE
        status = "balanced" if is_balanced else (
            "unknown" if total_assets == 0 and abs(difference) < BALANCE_TOLERANCE else "unbalanced")

        issues = []
        if status == "unknown":
            issues.append("合并试算表资产与负债、权益合计均约为 0，无法判断资产负债表是否平衡")
        elif not is_balanced:
            issues.append(
                f"资产负债表不平衡：资产 {total_assets} ≠ 负债 {total_liabilities} + 权益 {total_equity}，"
                f"差额 {difference}"
            )

        return BalanceCheckResult(
            is_balanced=is_balanced,
            status=status,
            total_assets=total_assets,
            total_liabilities=total_liabilities,
            total_equity=total_equity,
            minority_interest=mi_total,
            goodwill=gw_total,
            difference=difference,
            issues=issues,
        )


# ============================================================================
# 便捷函数（async 风格，供路由层 await 调用）
# A3：统一 async，消除在 AsyncSession 上调同步 Session API 的 MissingGreenlet 风险。
# 保留 *_sync 名称以兼容既有 import，但实现为 async（路由层需 await）。
# ============================================================================

async def generate_consol_reports_sync(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    applicable_standard: str | None = None,
    *,
    context: ConsolContext | None = None,
    tree: TreeNode | None = None,
    basis: "CalcBasis | None" = None,
) -> dict[str, list[dict]]:
    """生成合并报表（async；口径不传或不是合并口径时按项目模板类型解析）。"""
    service = ConsolReportService(db)
    return await service.generate_consol_reports(
        project_id,
        year,
        applicable_standard,
        context=context,
        tree=tree,
        basis=basis,
    )


async def verify_balance_sync(
    db: AsyncSession,
    project_id: UUID,
    year: int,
) -> BalanceCheckResult:
    """资产负债表平衡校验（async）"""
    service = ConsolReportService(db)
    return await service.verify_balance(project_id, year)
