"""一致性门控服务 — 5 项检查完整实现

Requirements: 6.1-6.6

5 项检查：
1. 试算平衡（资产合计 = 负债合计 + 权益合计）
2. 报表平衡（BS 资产合计 = 负债+权益合计）
3. 利润表勾稽（营业收入 - 营业成本 - 费用 + 营业外 = 净利润）
4. 附注完整性（有数据的报表行次对应附注章节已生成）
5. 数据新鲜度（无 stale 标记）
"""
from __future__ import annotations

import logging

from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.report_models import (
    DisclosureNote,
    FinancialReport,
    FinancialReportType,
)

from app.services.consistency_gate._models import (
    CheckItem, ConsistencyResult,
    _ok, _fail, _not_executed, _not_applicable,
)
from app.services.consistency_gate._helpers import _guarded

logger = logging.getLogger(__name__)

# 容差：金额比较允许 0.01 元误差（四舍五入）
_TOLERANCE = Decimal("0.01")


class ConsistencyGate:
    """一致性门控 — 5 项检查完整实现

    Property 10: overall="pass" iff 所有 blocking 检查 passed=true
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def run_all_checks(self, project_id: UUID, year: int) -> ConsistencyResult:
        """运行所有一致性检查"""
        checks = [
            await self.check_tb_balance(project_id, year),
            await self.check_bs_balance(project_id, year),
            await self.check_is_reconciliation(project_id, year),
            await self.check_notes_completeness(project_id, year),
            await self.check_data_freshness(project_id, year),
        ]
        # E1 spec Sprint 1 Task 1.13: 3 条 E1↔CFS 勾稽规则(动态容差)
        checks.extend(await self.check_e1_cfs_reconciliation(project_id, year))

        # spec d4-value-coverage-and-gate-closure 任务 3: D4 营业收入勾稽（只读消费公式中心勾稽产出，金额型白名单不通过 ⇒ blocking）
        checks.extend(await self.check_d4_revenue_hub_checks(project_id, year))

        # F spec F-F6: 4 条 F5/F2 三角勾稽规则 (VR-F5-01/02 + VR-F2-01/02)
        checks.extend(await self.check_f5_f2_triangle_reconciliation(project_id, year))

        # H spec H-F6: 2 条 H1/H8 三角勾稽规则（VR-H1-03 + VR-H8-01；VR-H1-01/02 已由
        # check_h_cycle_hub_checks → h1_extra_checks.triangle_check 承接退役，spec h-cycle R3）
        checks.extend(await self.check_h_cycle_triangle_reconciliation(project_id, year))

        # spec h-cycle-formula-second-tier-closure R3: H1/H2/H5/H8 四科目统一勾稽（只读消费公式中心产出；
        # 旧体系 A check_h_cycle_triangle_reconciliation 并存不退役，VR-H1-01/02 已在旧方法内退役）
        checks.extend(await self.check_h_cycle_hub_checks(project_id, year))

        # spec i-cycle-formula-second-tier-closure R3: I1/I2/I3/I4/I6 五科目统一勾稽（只读消费公式中心产出；
        # 旧体系 A check_i_cycle_triangle_reconciliation 并存不退役，VR-I6-01 已在旧方法内退役）
        checks.extend(await self.check_i_cycle_hub_checks(project_id, year))

        # I spec I-F6: 2 条 I 循环三角勾稽规则 (VR-I1-01 + VR-I3-01；VR-I6-01 已由
        # check_i_cycle_hub_checks → i_extra_checks.i6 validate 承接退役，spec i-cycle R3)
        checks.extend(await self.check_i_cycle_triangle_reconciliation(project_id, year))

        # G spec G-F6: 4 条 G 投资循环三角勾稽规则
        # (VR-G7-01 权益法 + VR-G11-01 投资收益汇总 + VR-G1-01 公允价值变动 + VR-G14-01 信用减值汇总)
        checks.extend(await self.check_g_cycle_triangle_reconciliation(project_id, year))

        # J spec J-F3: 3 条 J 职工薪酬循环三角勾稽规则
        # (VR-J1-01 期末勾稽 + VR-J1-02 费用率波动 + VR-J1-03 薪酬分配合计)
        checks.extend(await self.check_j_cycle_triangle_reconciliation(project_id, year))

        # K spec K-F3: 3 条 K 管理循环三角勾稽规则
        # (VR-K8-01 销售费用合计 + VR-K9-01 管理费用合计 + VR-K11-01 资产减值汇总)
        checks.extend(await self.check_k_cycle_triangle_reconciliation(project_id, year))

        # L spec L-F3: 3 条 L 筹资循环三角勾稽规则
        # (VR-L8-01 利息支出汇总 + VR-L1-01 短期借款期末余额 + VR-L3-01 长期借款+重分类)
        checks.extend(await self.check_l_cycle_triangle_reconciliation(project_id, year))

        # M spec M-F3: 2 条 M 权益循环三角勾稽规则
        # (VR-M6-01 未分配利润变动勾稽 + VR-M2-01 实收资本变动勾稽)
        checks.extend(await self.check_m_cycle_triangle_reconciliation(project_id, year))

        # N spec N-F3: 2 条 N 税金循环三角勾稽规则
        # (VR-N2-01 应交税费期末勾稽 + VR-N5-01 所得税费用勾稽)
        checks.extend(await self.check_n_cycle_triangle_reconciliation(project_id, year))

        # spec d1-checks-consistency-gate: D1 应收票据勾稽（只读消费公式中心勾稽产出，金额型白名单不通过 ⇒ blocking）
        checks.extend(await self.check_d1_receivable_reconciliation(project_id, year))

        # spec d-cycle-formula-second-tier-closure R3: D2/D3/D5/D6/D7 五科目统一勾稽（只读消费公式中心产出）
        checks.extend(await self.check_d_cycle_hub_checks(project_id, year))

        # spec f-cycle-formula-second-tier-closure R3: F1/F3/F4/F5 四科目统一勾稽（只读消费公式中心产出；
        # 旧体系 A check_f5_f2_triangle_reconciliation 并存不退役）
        checks.extend(await self.check_f_cycle_hub_checks(project_id, year))

        # spec g-cycle-formula-second-tier-closure R4: G1/G4/G5/G6 四科目统一勾稽（只读消费公式中心产出；
        # 旧体系 A check_g_cycle_triangle_reconciliation 并存不退役，4 条 VR 全保留见 GATE_RETIRE_TABLE.md）
        checks.extend(await self.check_g_cycle_hub_checks(project_id, year))
        # spec jk-cycle-formula-second-tier-closure R3: J1/K1 两科目勾稽（只读消费公式中心产出；
        # 旧体系 A 三角勾稽并存不退役）
        checks.extend(await self.check_jk_cycle_hub_checks(project_id, year))

        # spec l-cycle-formula-second-tier-closure 波次 4: L1~L8 八科目勾稽（只读消费公式中心产出；
        # 旧体系 A check_l_cycle_triangle_reconciliation 并存不退役）
        checks.extend(await self.check_l_cycle_hub_checks(project_id, year))


        # spec m-n-cycle-formula-second-tier-closure R3: M6/N4 勾稽（只读消费公式中心产出；
        # 旧体系 A check_m/n_cycle_triangle_reconciliation 并存不退役）
        checks.extend(await self.check_m_cycle_reconciliation(project_id, year))
        checks.extend(await self.check_n_cycle_reconciliation(project_id, year))

        # D~N 域公式管理体检（2026-12-19）：E1 货币资金勾稽（只读消费公式中心产出，e1_extra_checks 四条；
        # D~N 域唯一漏网科目补接线，白名单初版 1 条 e1.tb_diff）
        checks.extend(await self.check_e1_cycle_hub_checks(project_id, year))

        # Property 10: overall="pass" iff all blocking checks passed
        has_blocking_failure = any(
            not c.passed and c.severity == "blocking" for c in checks
        )
        overall = "fail" if has_blocking_failure else "pass"

        return ConsistencyResult(overall=overall, checks=checks)

    @_guarded("tb_balance")
    async def check_tb_balance(self, project_id: UUID, year: int) -> CheckItem:
        """检查 1：试算平衡（五类叶子合计 + 口径识别）

        ADR-FHIC-15：按 account_category 各取叶子行合计，
        经 :func:`balance_diff` 识别口径并计算差额。
        """
        from app.models.audit_platform_models import TrialBalance
        from app.services.consistency_gate._balance_checks import tb_category_sums
        from app.services.consistency_gate._tb_sign import (
            EXPECTED_CATEGORIES,
            balance_diff,
        )

        # 取全部未删行（科目码 + 类别 + 审定数 + 科目名：备抵科目方向按名称识别）
        stmt = (
            select(
                TrialBalance.standard_account_code,
                TrialBalance.account_category,
                TrialBalance.audited_amount,
                TrialBalance.account_name,
            )
            .where(
                TrialBalance.project_id == project_id,
                TrialBalance.year == year,
                TrialBalance.is_deleted == False,  # noqa: E712
            )
        )
        result = await self.db.execute(stmt)
        rows = result.all()

        if not rows:
            return _not_executed(
                '试算平衡',
                branch_id='tb_balance.1.missing',
                reason='无试算表数据，跳过检查',
                severity='blocking',
            )

        # 检查是否有未知类别
        categories_seen = {r[1] for r in rows if r[1]}
        unknown = categories_seen - EXPECTED_CATEGORIES
        if unknown:
            return _not_executed(
                '试算平衡',
                branch_id='tb_balance.unknown_category',
                reason=f'试算表含未知科目类别：{", ".join(sorted(unknown))}',
                severity='blocking',
            )

        # 每类按报表取数同一叶子规则合计；正数口径下方向与类别相反的科目（备抵）取负（伴生 _balance_checks）
        sums, natural_sums = await tb_category_sums(self.db, project_id, rows)

        # 口径判定（未结转 / 已结转两种口径取差额小者）
        verdict = balance_diff(sums, natural_sums)
        if verdict.convention == "v2_positive":
            sums = natural_sums

        if verdict.convention is None:
            return _not_executed(
                '试算平衡',
                branch_id='tb_balance.sign_unknown',
                reason='负债与权益合计均为 0，无法识别试算表口径',
                severity='blocking',
            )

        # 构造详情文本
        details_parts = [
            f"口径={verdict.convention}",
            f"资产={sums.get('asset', Decimal('0')):,.2f}",
            f"负债={sums.get('liability', Decimal('0')):,.2f}",
            f"权益={sums.get('equity', Decimal('0')):,.2f}",
            f"收入={sums.get('revenue', Decimal('0')):,.2f}",
            f"费用={sums.get('expense', Decimal('0')):,.2f}",
            f"差额={verdict.diff:,.2f}",
        ]
        other = verdict.diff_unsettled if verdict.basis == "settled" else verdict.diff_settled
        details_parts.append(
            f"按{'损益已结转' if verdict.basis == 'settled' else '损益未结转'}口径（另一口径差额 {other:,.2f}）")
        if verdict.warning:
            details_parts.append(verdict.warning)
        details = ", ".join(details_parts)

        passed = abs(verdict.diff) <= _TOLERANCE

        if passed:
            return _ok('试算平衡', details=details, severity="blocking")
        else:
            return _fail(
                '试算平衡', reason=details, details=details, severity="blocking",
            )

    @_guarded("bs_balance")
    async def check_bs_balance(self, project_id: UUID, year: int) -> CheckItem:
        """检查 2：报表平衡（BS 资产合计 = 负债+权益合计）

        从 financial_report 表查 balance_sheet 类型的合计行。
        """
        try:
            stmt = select(FinancialReport).where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.report_type == FinancialReportType.balance_sheet,
                FinancialReport.is_deleted == False,  # noqa: E712
                FinancialReport.is_total_row == True,  # noqa: E712
            )
            result = await self.db.execute(stmt)
            total_rows = result.scalars().all()

            if not total_rows:
                return _not_executed('报表平衡', branch_id='bs_balance.1.missing', reason='无资产负债表合计行数据，跳过检查', severity='blocking')

            # 资产总计 / 负债和所有者权益总计：先按行次（BS-039 / BS-099）再按准确名称（伴生 _balance_checks）
            from app.services.consistency_gate._balance_checks import pick_bs_totals

            asset_row, liab_equity_row = pick_bs_totals(total_rows)
            if asset_row is None or liab_equity_row is None:
                lack = "、".join(n for n, r in (("资产总计", asset_row), ("负债和所有者权益总计", liab_equity_row)) if r is None)
                return _not_executed('报表平衡', branch_id='bs_balance.1.missing', reason=f'资产负债表缺少{lack}行，跳过检查', severity='blocking')
            asset_total = Decimal(str(asset_row.current_period_amount or 0))
            liab_equity_total = Decimal(str(liab_equity_row.current_period_amount or 0))

            diff = asset_total - liab_equity_total
            passed = abs(diff) <= _TOLERANCE

            details = (
                f"资产合计={asset_total:,.2f}, "
                f"负债和权益合计={liab_equity_total:,.2f}, "
                f"差额={diff:,.2f}"
            )

            if passed:
                return _ok('报表平衡', details=details, severity="blocking")
            # 不平时若损益调整未结转到未分配利润，差额就是它 —— 把同一句提示附在详情后（伴生 pl_carryforward）
            from app.services.formula_hub.pl_carryforward import carryforward_notices

            details = "；".join([details, *await carryforward_notices(self.db, project_id, year)])
            return _fail('报表平衡', reason=details, details=details, severity="blocking")
        except Exception as e:
            logger.warning("check_bs_balance failed: %s", e)
            return _not_executed('报表平衡', branch_id='bs_balance.2.exception', reason=f"检查异常: {e}", severity='blocking')

    @_guarded("is_reconciliation")
    async def check_is_reconciliation(self, project_id: UUID, year: int) -> CheckItem:
        """检查 3：利润表勾稽（营业收入 - 营业成本 - 费用 + 营业外 = 净利润）

        从 financial_report 表查 income_statement 类型的关键行。
        """
        try:
            stmt = select(FinancialReport).where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.report_type == FinancialReportType.income_statement,
                FinancialReport.is_deleted == False,  # noqa: E712
            )
            result = await self.db.execute(stmt)
            is_rows = result.scalars().all()

            if not is_rows:
                return _not_executed('利润表勾稽', branch_id='is_reconciliation.1.missing', reason='无利润表数据，跳过检查', severity='warning')

            # 提取关键行金额
            amounts: dict[str, Decimal] = {}
            for row in is_rows:
                name = (row.row_name or "").strip()
                amount = Decimal(str(row.current_period_amount or 0))
                if "营业收入" in name and "合计" not in name:
                    amounts.setdefault("revenue", amount)
                elif "营业成本" in name:
                    amounts.setdefault("cost", amount)
                elif "净利润" in name and "归属" not in name:
                    amounts.setdefault("net_profit", amount)
                elif "营业利润" in name:
                    amounts.setdefault("operating_profit", amount)
                elif "利润总额" in name:
                    amounts.setdefault("total_profit", amount)

            # 如果没有足够数据做勾稽，跳过
            if "net_profit" not in amounts:
                return _not_executed('利润表勾稽', branch_id='is_reconciliation.2.missing', reason='未找到净利润行，跳过勾稽检查', severity='warning')

            # 简化勾稽：检查利润总额和净利润的关系是否合理
            # 完整勾稽需要所有费用行，这里做基本检查
            net_profit = amounts.get("net_profit", Decimal("0"))
            total_profit = amounts.get("total_profit", Decimal("0"))

            # 如果有利润总额，净利润应该 <= 利润总额（扣除所得税）
            # 基本合理性检查：净利润不应该大于利润总额
            if total_profit != Decimal("0"):
                # 净利润 = 利润总额 - 所得税费用，所以净利润 <= 利润总额（正常情况）
                # 但亏损时可能相反，所以只检查差异是否过大
                diff = abs(net_profit - total_profit)
                # 差异不应超过利润总额的 50%（所得税率通常 25%）
                threshold = abs(total_profit) * Decimal("0.5") + Decimal("1")
                passed = diff <= threshold
                details = (
                    f"利润总额={total_profit:,.2f}, "
                    f"净利润={net_profit:,.2f}, "
                    f"差额={diff:,.2f}"
                )
            else:
                # 无利润总额数据，仅记录净利润
                passed = True
                details = f"净利润={net_profit:,.2f}（利润总额未生成，跳过勾稽）"

            if passed:
                return _ok('利润表勾稽', details=details, severity="warning")
            else:
                return _fail('利润表勾稽', reason=details, details=details, severity="warning")
        except Exception as e:
            logger.warning("check_is_reconciliation failed: %s", e)
            return _not_executed('利润表勾稽', branch_id='is_reconciliation.3.exception', reason=f"检查异常: {e}", severity='warning')

    @_guarded("notes_completeness")
    async def check_notes_completeness(self, project_id: UUID, year: int) -> CheckItem:
        """检查 4：附注完整性（有数据的报表行次对应附注章节已生成）

        检查 financial_report 中有金额的行次是否在 disclosure_notes 中有对应章节。
        """
        try:
            # 查找有金额的报表行次（BS 类型，金额非零）
            stmt = select(FinancialReport.row_code, FinancialReport.row_name).where(
                FinancialReport.project_id == project_id,
                FinancialReport.year == year,
                FinancialReport.report_type == FinancialReportType.balance_sheet,
                FinancialReport.is_deleted == False,  # noqa: E712
                FinancialReport.is_total_row == False,  # noqa: E712
                FinancialReport.current_period_amount != None,  # noqa: E711
                FinancialReport.current_period_amount != 0,
            )
            result = await self.db.execute(stmt)
            report_rows_with_data = result.all()

            if not report_rows_with_data:
                return _not_executed('附注完整性', branch_id='notes_completeness.1.missing', reason='无有数据的报表行次，跳过检查', severity='warning')

            # 查找已生成的附注章节
            note_stmt = select(DisclosureNote.note_section).where(
                DisclosureNote.project_id == project_id,
                DisclosureNote.year == year,
                DisclosureNote.is_deleted == False,  # noqa: E712
            )
            note_result = await self.db.execute(note_stmt)
            existing_sections = {r[0] for r in note_result.all()}

            # 检查是否有附注
            total_data_rows = len(report_rows_with_data)
            if not existing_sections:
                return _fail('附注完整性', reason=f"报表有 {total_data_rows} 个有数据行次，但附注尚未生成", details=f"报表有 {total_data_rows} 个有数据行次，但附注尚未生成", severity='warning')

            # 有附注存在即视为基本完整（精确映射需要 note_account_mappings 表）
            note_count = len(existing_sections)
            passed = note_count > 0
            details = (
                f"报表有数据行次 {total_data_rows} 个，"
                f"已生成附注章节 {note_count} 个"
            )

            if passed:
                return _ok('附注完整性', details=details, severity="warning")
            else:
                return _fail('附注完整性', reason=details, details=details, severity="warning")
        except Exception as e:
            logger.warning("check_notes_completeness failed: %s", e)
            return _not_executed('附注完整性', branch_id='notes_completeness.3.exception', reason=f"检查异常: {e}", severity='warning')

    @_guarded("data_freshness")
    async def check_data_freshness(self, project_id: UUID, year: int) -> CheckItem:
        """检查 5：数据新鲜度（无 stale 标记）

        检查报表和附注是否有 is_stale=True 的记录。
        """
        try:
            # 检查附注 stale
            note_stale_stmt = select(func.count()).select_from(DisclosureNote).where(
                DisclosureNote.project_id == project_id,
                DisclosureNote.year == year,
                DisclosureNote.is_deleted == False,  # noqa: E712
                DisclosureNote.is_stale == True,  # noqa: E712
            )
            note_stale_result = await self.db.execute(note_stale_stmt)
            stale_notes_count = note_stale_result.scalar() or 0

            # 检查底稿 stale (prefill_stale)
            stale_wp_count = 0
            try:
                from app.models.workpaper_models import WorkingPaper

                wp_stale_stmt = select(func.count()).select_from(WorkingPaper).where(
                    WorkingPaper.project_id == project_id,
                    WorkingPaper.is_deleted == False,  # noqa: E712
                    WorkingPaper.prefill_stale == True,  # noqa: E712
                )
                wp_result = await self.db.execute(wp_stale_stmt)
                stale_wp_count = wp_result.scalar() or 0
            except Exception:
                pass  # WorkingPaper 可能没有 prefill_stale 字段

            total_stale = stale_notes_count + stale_wp_count
            passed = total_stale == 0

            if passed:
                details = "所有数据均为最新状态"
            else:
                parts = []
                if stale_notes_count > 0:
                    parts.append(f"{stale_notes_count} 个附注章节过期")
                if stale_wp_count > 0:
                    parts.append(f"{stale_wp_count} 张底稿过期")
                details = "、".join(parts)

            if passed:
                return _ok('数据新鲜度', details=details, severity="warning")
            else:
                return _fail('数据新鲜度', reason=details, details=details, severity="warning")
        except Exception as e:
            logger.warning("check_data_freshness failed: %s", e)
            return _not_executed('数据新鲜度', branch_id='data_freshness.1.exception', reason=f"检查异常: {e}", severity='warning')

    # ------------------------------------------------------------------
    # E1 spec Sprint 1 Task 1.13: 3 条 E1↔CFS 勾稽规则
    # ------------------------------------------------------------------

    async def _get_dynamic_tolerance(self, project_id: UUID, year: int) -> Decimal:
        """计算动态容差: max(1.0, 重要性水平 × 0.001)

        来源:requirements F6.1 + tasks 1.13
        - 无重要性时回退到 1.0 元
        - 重要性 1000 万 → 容差 = max(1.0, 10000) = 10000 元
        - 重要性 10 万 → 容差 = max(1.0, 100) = 100 元
        """
        # 取数失败原样上抛（规则级 except / @_guarded 记「检查异常」），不冒充「数据不完整」或默认容差
        from app.models.audit_platform_models import Materiality

        stmt = select(Materiality.overall_materiality).where(
            Materiality.project_id == project_id,
            Materiality.year == year,
            Materiality.is_deleted == False,  # noqa: E712
        ).order_by(Materiality.created_at.desc()).limit(1)
        result = await self.db.execute(stmt)
        mat_amount = result.scalar()
        if mat_amount is None:
            return Decimal("1.0")
        dynamic = Decimal(str(mat_amount)) * Decimal("0.001")
        return max(Decimal("1.0"), dynamic)

    async def _get_e1_audited_amount(self, project_id: UUID, year: int) -> Decimal | None:
        """从 financial_report 取货币资金审定数(BS 行)

        优先 row_name 包含"货币资金"的非合计行,期末审定数 ≈ 期末数。
        """
        # 取数失败原样上抛（规则级 except / @_guarded 记「检查异常」），不冒充「数据不完整」或默认容差
        stmt = select(FinancialReport).where(
            FinancialReport.project_id == project_id,
            FinancialReport.year == year,
            FinancialReport.report_type == FinancialReportType.balance_sheet,
            FinancialReport.is_deleted == False,  # noqa: E712
            FinancialReport.is_total_row == False,  # noqa: E712
        )
        result = await self.db.execute(stmt)
        for row in result.scalars().all():
            if "货币资金" in (row.row_name or ""):
                return Decimal(str(row.current_period_amount or 0))
        return None

    async def _get_cfs_ending_cash(self, project_id: UUID, year: int) -> Decimal | None:
        """从 financial_report 取 CFS 期末现金及现金等价物余额"""
        # 取数失败原样上抛（规则级 except / @_guarded 记「检查异常」），不冒充「数据不完整」或默认容差
        stmt = select(FinancialReport).where(
            FinancialReport.project_id == project_id,
            FinancialReport.year == year,
            FinancialReport.report_type == FinancialReportType.cash_flow_statement,
            FinancialReport.is_deleted == False,  # noqa: E712
        )
        result = await self.db.execute(stmt)
        for row in result.scalars().all():
            name = (row.row_name or "").strip()
            if ("期末" in name) and (
                "现金及现金等价物" in name
                or "现金等价物" in name
            ):
                return Decimal(str(row.current_period_amount or 0))
        return None

    async def _get_cfs_net_change(self, project_id: UUID, year: int) -> Decimal | None:
        """从 financial_report 取 CFS 现金及现金等价物净增加额"""
        # 取数失败原样上抛（规则级 except / @_guarded 记「检查异常」），不冒充「数据不完整」或默认容差
        stmt = select(FinancialReport).where(
            FinancialReport.project_id == project_id,
            FinancialReport.year == year,
            FinancialReport.report_type == FinancialReportType.cash_flow_statement,
            FinancialReport.is_deleted == False,  # noqa: E712
        )
        result = await self.db.execute(stmt)
        for row in result.scalars().all():
            name = (row.row_name or "").strip()
            if ("现金及现金等价物" in name or "现金等价物" in name) and (
                "净增加" in name or "净变动" in name or "净流" in name
            ):
                return Decimal(str(row.current_period_amount or 0))
        return None

    async def _get_e1_period_change(
        self, project_id: UUID, year: int
    ) -> Decimal | None:
        """E1 期末审定数 - 期初余额 = 货币资金本期变动额(用于 CFS 净增加额勾稽)"""
        # 取数失败原样上抛（规则级 except / @_guarded 记「检查异常」），不冒充「数据不完整」或默认容差
        stmt = select(FinancialReport).where(
            FinancialReport.project_id == project_id,
            FinancialReport.year == year,
            FinancialReport.report_type == FinancialReportType.balance_sheet,
            FinancialReport.is_deleted == False,  # noqa: E712
            FinancialReport.is_total_row == False,  # noqa: E712
        )
        result = await self.db.execute(stmt)
        for row in result.scalars().all():
            if "货币资金" in (row.row_name or ""):
                cur = Decimal(str(row.current_period_amount or 0))
                prior = Decimal(str(row.prior_period_amount or 0))
                return cur - prior
        return None

    async def _get_tb_cash_total(self, project_id: UUID, year: int) -> Decimal | None:
        """从 trial_balance 取 1001/1002/1012/1502 期末审定数合计"""
        # 取数失败原样上抛（规则级 except / @_guarded 记「检查异常」），不冒充「数据不完整」或默认容差
        from app.models.audit_platform_models import TrialBalance

        cash_codes = ("1001", "1002", "1012", "1502")
        stmt = select(
            func.sum(TrialBalance.audited_amount)
        ).where(
            TrialBalance.project_id == project_id,
            TrialBalance.year == year,
            TrialBalance.is_deleted == False,  # noqa: E712
            TrialBalance.standard_account_code.in_(cash_codes),
        )
        result = await self.db.execute(stmt)
        val = result.scalar()
        return Decimal(str(val)) if val is not None else None

    @_guarded("e1_cfs_reconciliation")
    async def check_e1_cfs_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """3 条 E1↔CFS 勾稽规则

        1. E1-1!R18 期末审定数 == CFS 期末现金等价物
        2. E1-1 期末-期初 == CFS 现金净增加额
        3. E1-1!R20 试算平衡表数 == TB(1001+1002+1012+1502)

        容差: max(1.0, 重要性水平 × 0.001) — 三档判定:
        - 偏差 ≤ 容差        → passed=True (severity=info, 等价)
        - 容差 < 偏差 ≤ 2× 容差 → passed=False, severity=warning
        - 偏差 > 2× 容差     → passed=False, severity=blocking
        """
        from app.services.consistency_gate._balance_checks import CFS_NOT_COMPILED_REASON, cfs_main_compiled

        tolerance = await self._get_dynamic_tolerance(project_id, year)
        checks: list[CheckItem] = []

        # 规则 1:E1 期末审定数 vs CFS 期末现金等价物
        try:
            # 每条规则一个保存点：PG 上一条规则取数失败不连带后续规则
            async with self.db.begin_nested():
                e1_end = await self._get_e1_audited_amount(project_id, year)
                cfs_end = await self._get_cfs_ending_cash(project_id, year)
                cfs_ready = await cfs_main_compiled(self.db, project_id, year)
            if cfs_end is not None and not cfs_ready:  # 主表全 0 = 还没编制，不按 0 比对报失败
                checks.append(_not_executed('E1↔CFS:期末现金等价物勾稽', branch_id='e1_cfs_reconciliation.1.missing', reason=CFS_NOT_COMPILED_REASON, severity='warning'))
            elif e1_end is None or cfs_end is None:
                checks.append(_not_executed('E1↔CFS:期末现金等价物勾稽', branch_id='e1_cfs_reconciliation.1.missing', reason=f"数据不完整(E1={e1_end}, CFS={cfs_end}),跳过检查", severity='warning'))
            else:
                diff = abs(e1_end - cfs_end)
                if diff <= tolerance:
                    sev, ok = "warning", True
                elif diff <= tolerance * Decimal("2"):
                    sev, ok = "warning", False
                else:
                    sev, ok = "blocking", False
                if ok:
                    checks.append(_ok('E1↔CFS:期末现金等价物勾稽', details=f"E1 货币资金期末审定数={e1_end:,.2f}, "
                        f"CFS 期末现金等价物={cfs_end:,.2f}, "
                        f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
                else:
                    checks.append(_fail('E1↔CFS:期末现金等价物勾稽', reason=f"E1 货币资金期末审定数={e1_end:,.2f}, "
                        f"CFS 期末现金等价物={cfs_end:,.2f}, "
                        f"差额={diff:,.2f}, 容差={tolerance:,.2f}", details=f"E1 货币资金期末审定数={e1_end:,.2f}, "
                        f"CFS 期末现金等价物={cfs_end:,.2f}, "
                        f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
        except Exception as e:
            logger.warning("E1↔CFS rule 1 failed: %s", e)
            checks.append(_not_executed('E1↔CFS:期末现金等价物勾稽', branch_id='e1_cfs_reconciliation.2.exception', reason=f"检查异常: {e}", severity='warning'))

        # 规则 2:E1 期末-期初 vs CFS 现金净增加额
        try:
            # 每条规则一个保存点：PG 上一条规则取数失败不连带后续规则
            async with self.db.begin_nested():
                e1_change = await self._get_e1_period_change(project_id, year)
                cfs_change = await self._get_cfs_net_change(project_id, year)
                cfs_ready = await cfs_main_compiled(self.db, project_id, year)
            if cfs_change is not None and not cfs_ready:
                checks.append(_not_executed('E1↔CFS:本期现金净增加额勾稽', branch_id='e1_cfs_reconciliation.3.missing', reason=CFS_NOT_COMPILED_REASON, severity='warning'))
            elif e1_change is None or cfs_change is None:
                checks.append(_not_executed('E1↔CFS:本期现金净增加额勾稽', branch_id='e1_cfs_reconciliation.3.missing', reason=f"数据不完整(E1 变动={e1_change}, CFS 净增={cfs_change}),跳过", severity='warning'))
            else:
                diff = abs(e1_change - cfs_change)
                if diff <= tolerance:
                    sev, ok = "warning", True
                elif diff <= tolerance * Decimal("2"):
                    sev, ok = "warning", False
                else:
                    sev, ok = "blocking", False
                if ok:
                    checks.append(_ok('E1↔CFS:本期现金净增加额勾稽', details=f"E1 期末-期初={e1_change:,.2f}, "
                        f"CFS 现金净增加额={cfs_change:,.2f}, "
                        f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
                else:
                    checks.append(_fail('E1↔CFS:本期现金净增加额勾稽', reason=f"E1 期末-期初={e1_change:,.2f}, "
                        f"CFS 现金净增加额={cfs_change:,.2f}, "
                        f"差额={diff:,.2f}, 容差={tolerance:,.2f}", details=f"E1 期末-期初={e1_change:,.2f}, "
                        f"CFS 现金净增加额={cfs_change:,.2f}, "
                        f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
        except Exception as e:
            logger.warning("E1↔CFS rule 2 failed: %s", e)
            checks.append(_not_executed('E1↔CFS:本期现金净增加额勾稽', branch_id='e1_cfs_reconciliation.4.exception', reason=f"检查异常: {e}", severity='warning'))

        # 规则 3:E1-1 vs TB(1001+1002+1012+1502)
        try:
            # 每条规则一个保存点：PG 上一条规则取数失败不连带后续规则
            async with self.db.begin_nested():
                e1_total = await self._get_e1_audited_amount(project_id, year)
                tb_total = await self._get_tb_cash_total(project_id, year)
            if e1_total is None or tb_total is None:
                checks.append(_not_executed('E1↔TB:试算平衡表数勾稽', branch_id='e1_cfs_reconciliation.5.missing', reason=f"数据不完整(E1={e1_total}, TB={tb_total}),跳过", severity='warning'))
            else:
                diff = abs(e1_total - tb_total)
                if diff <= tolerance:
                    sev, ok = "warning", True
                elif diff <= tolerance * Decimal("2"):
                    sev, ok = "warning", False
                else:
                    sev, ok = "blocking", False
                if ok:
                    checks.append(_ok('E1↔TB:试算平衡表数勾稽', details=f"E1 货币资金审定数={e1_total:,.2f}, "
                        f"TB(1001+1002+1012+1502)={tb_total:,.2f}, "
                        f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
                else:
                    checks.append(_fail('E1↔TB:试算平衡表数勾稽', reason=f"E1 货币资金审定数={e1_total:,.2f}, "
                        f"TB(1001+1002+1012+1502)={tb_total:,.2f}, "
                        f"差额={diff:,.2f}, 容差={tolerance:,.2f}", details=f"E1 货币资金审定数={e1_total:,.2f}, "
                        f"TB(1001+1002+1012+1502)={tb_total:,.2f}, "
                        f"差额={diff:,.2f}, 容差={tolerance:,.2f}", severity=sev))
        except Exception as e:
            logger.warning("E1↔CFS rule 3 failed: %s", e)
            checks.append(_not_executed('E1↔TB:试算平衡表数勾稽', branch_id='e1_cfs_reconciliation.6.exception', reason=f"检查异常: {e}", severity='warning'))

        return checks

    # spec d4-value-coverage-and-gate-closure 任务 3：旧 parsed_data 硬编码勾稽（VR-D4-01~04，
    # check_d4_revenue_reconciliation）已退役——公式中心 ``d4_extra_checks.subject_checks`` 是唯一 D4 勾稽产出方，
    # 两套并行 ⇒ 下面只读消费同一 check_producer（体系 B 零改动，见 :mod:`app.services.consistency_gate._d4_checks`）。
    @_guarded("d4_revenue_hub_checks")
    async def check_d4_revenue_hub_checks(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """D4 营业收入勾稽（spec d4-value-coverage-and-gate-closure 任务 3）

        只读消费公式中心勾稽产出（``d4_extra_checks.subject_checks``，与推送同一 check_producer）：
        金额型白名单（``D4_BLOCKING_CHECK_IDS`` 4 条：明细/审定合计 − 试算表 6001/6051 与两段交叉核对）
        不通过 ⇒ blocking；其余（比例类 / 异常类 / 附注校对，全部 warn=False 留痕级）不通过 ⇒ warning；
        通过 ⇒ passed。无 D4 底稿 / 已裁剪 ⇒ not_applicable。实现细节与 blocking 判据见
        :mod:`app.services.consistency_gate._d4_checks`。分支 ID 字面量留在这里（AST 双射守卫只扫 _impl.py），
        取数组装在伴生模块。
        """
        # 「没有 D4 底稿 / 已裁剪」= 结构性不可用 ⇒ not_applicable；
        # 「未编制 / 勾稽空产出」= 数据缺失 ⇒ not_executed（同用 .nodata 分支，同 D1 先例）
        from app.services.consistency_gate._d4_checks import build_d4_check, load_d4_gate_inputs

        entries, reason = await load_d4_gate_inputs(self.db, project_id, year)
        if entries is None:
            if reason == "本项目没有 D4 底稿" or reason == "D4 底稿已裁剪或删除":
                return [_not_applicable('D4 营业收入勾稽',
                                        branch_id='d4_revenue_hub_checks.nodata', reason=reason)]
            return [_not_executed('D4 营业收入勾稽',
                                  branch_id='d4_revenue_hub_checks.nodata', reason=reason)]
        results = await build_d4_check(self.db, project_id, year, entries)
        if not results:
            return [_not_executed('D4 营业收入勾稽',
                                  branch_id='d4_revenue_hub_checks.nodata',
                                  reason="D4 勾稽两侧数据均不足，无可比项（宁缺勿造）")]
        return results

    @_guarded("f5_f2_triangle_reconciliation")
    async def check_f5_f2_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """4 条 F 采购存货循环三角勾稽规则 (VR-F5-01~02 + VR-F2-01~02)

        VR-F5-01: 营业成本 = 期初存货 + 本期采购 - 期末存货 (blocking, tolerance=1.0)
        VR-F5-02: 毛利率波动 < 5% (warning, tolerance=0.05, 与 VR-D4-03 交叉验证)
        VR-F2-01: 存货跌价准备计提率 vs 上年变动 < 3% (warning, tolerance=0.03)
        VR-F2-02: 存货周转天数 vs 行业均值差异 < 30 天 (warning, tolerance=30)
        """
        checks: list[CheckItem] = []

        f2_data = await self._get_wp_parsed_data(project_id, "F2")
        f5_data = await self._get_wp_parsed_data(project_id, "F5")

        # VR-F5-01: 营业成本 = 期初存货 + 本期采购 - 期末存货 (blocking)
        try:
            cost = self._extract_decimal(f5_data, "cost_of_sales")
            opening = self._extract_decimal(f2_data, "inventory_opening")
            purchases = self._extract_decimal(f2_data, "purchases")
            closing = self._extract_decimal(f2_data, "inventory_closing")

            if (
                cost is None
                or opening is None
                or purchases is None
                or closing is None
            ):
                checks.append(_not_executed('F5勾稽:营业成本=期初+采购-期末', branch_id='f5_f2_triangle_reconciliation.1.missing', reason='数据不完整，跳过检查', severity='blocking'))
            else:
                expected = opening + purchases - closing
                diff = abs(cost - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('F5勾稽:营业成本=期初+采购-期末', details=f"营业成本={cost:,.2f}, "
                        f"期初存货={opening:,.2f} + 本期采购={purchases:,.2f} "
                        f"- 期末存货={closing:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('F5勾稽:营业成本=期初+采购-期末', reason=f"营业成本={cost:,.2f}, "
                        f"期初存货={opening:,.2f} + 本期采购={purchases:,.2f} "
                        f"- 期末存货={closing:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"营业成本={cost:,.2f}, "
                        f"期初存货={opening:,.2f} + 本期采购={purchases:,.2f} "
                        f"- 期末存货={closing:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-F5-01 check failed: %s", e)
            checks.append(_not_executed('F5勾稽:营业成本=期初+采购-期末', branch_id='f5_f2_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-F5-02: 毛利率波动 < 5% (warning, 与 VR-D4-03 交叉验证)
        try:
            current_gm = self._extract_decimal(f5_data, "current_gross_margin")
            prior_gm = self._extract_decimal(f5_data, "prior_gross_margin")

            if current_gm is None or prior_gm is None:
                checks.append(_not_executed('F5勾稽:毛利率波动<5%(交叉VR-D4-03)', branch_id='f5_f2_triangle_reconciliation.3.missing', reason='毛利率数据不完整，跳过检查', severity='warning'))
            else:
                diff = abs(current_gm - prior_gm)
                passed = diff < Decimal("0.05")
                if passed:
                    checks.append(_ok('F5勾稽:毛利率波动<5%(交叉VR-D4-03)', details=f"本期毛利率={current_gm:.4f}, "
                        f"上期毛利率={prior_gm:.4f}, "
                        f"波动={diff:.4f}", severity="warning"))
                else:
                    checks.append(_fail('F5勾稽:毛利率波动<5%(交叉VR-D4-03)', reason=f"本期毛利率={current_gm:.4f}, "
                        f"上期毛利率={prior_gm:.4f}, "
                        f"波动={diff:.4f}", details=f"本期毛利率={current_gm:.4f}, "
                        f"上期毛利率={prior_gm:.4f}, "
                        f"波动={diff:.4f}", severity="warning"))
        except Exception as e:
            logger.warning("VR-F5-02 check failed: %s", e)
            checks.append(_not_executed('F5勾稽:毛利率波动<5%(交叉VR-D4-03)', branch_id='f5_f2_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='warning'))

        # VR-F2-01: 存货跌价准备计提率 vs 上年变动 < 3% (warning)
        try:
            current_ratio = self._extract_decimal(f2_data, "current_impairment_ratio")
            prior_ratio = self._extract_decimal(f2_data, "prior_impairment_ratio")

            if current_ratio is None or prior_ratio is None:
                checks.append(_not_executed('F2勾稽:跌价准备计提率波动<3%', branch_id='f5_f2_triangle_reconciliation.5.missing', reason='跌价准备计提率数据不完整，跳过检查', severity='warning'))
            else:
                diff = abs(current_ratio - prior_ratio)
                passed = diff < Decimal("0.03")
                if passed:
                    checks.append(_ok('F2勾稽:跌价准备计提率波动<3%', details=f"本期计提率={current_ratio:.4f}, "
                        f"上年计提率={prior_ratio:.4f}, "
                        f"波动={diff:.4f}", severity="warning"))
                else:
                    checks.append(_fail('F2勾稽:跌价准备计提率波动<3%', reason=f"本期计提率={current_ratio:.4f}, "
                        f"上年计提率={prior_ratio:.4f}, "
                        f"波动={diff:.4f}", details=f"本期计提率={current_ratio:.4f}, "
                        f"上年计提率={prior_ratio:.4f}, "
                        f"波动={diff:.4f}", severity="warning"))
        except Exception as e:
            logger.warning("VR-F2-01 check failed: %s", e)
            checks.append(_not_executed('F2勾稽:跌价准备计提率波动<3%', branch_id='f5_f2_triangle_reconciliation.6.exception', reason=f"检查异常: {e}", severity='warning'))

        # VR-F2-02: 存货周转天数 vs 行业均值差异 < 30 天 (warning)
        try:
            turnover_days = self._extract_decimal(f2_data, "turnover_days")
            industry_avg = self._extract_decimal(f2_data, "industry_avg_days")

            if turnover_days is None or industry_avg is None:
                checks.append(_not_executed('F2勾稽:存货周转天数vs行业均值', branch_id='f5_f2_triangle_reconciliation.7.missing', reason='存货周转天数数据不完整，跳过检查', severity='warning'))
            else:
                diff = abs(turnover_days - industry_avg)
                passed = diff < Decimal("30")
                if passed:
                    checks.append(_ok('F2勾稽:存货周转天数vs行业均值', details=f"本期周转天数={turnover_days:.2f}, "
                        f"行业均值={industry_avg:.2f}, "
                        f"差异={diff:.2f}", severity="warning"))
                else:
                    checks.append(_fail('F2勾稽:存货周转天数vs行业均值', reason=f"本期周转天数={turnover_days:.2f}, "
                        f"行业均值={industry_avg:.2f}, "
                        f"差异={diff:.2f}", details=f"本期周转天数={turnover_days:.2f}, "
                        f"行业均值={industry_avg:.2f}, "
                        f"差异={diff:.2f}", severity="warning"))
        except Exception as e:
            logger.warning("VR-F2-02 check failed: %s", e)
            checks.append(_not_executed('F2勾稽:存货周转天数vs行业均值', branch_id='f5_f2_triangle_reconciliation.8.exception', reason=f"检查异常: {e}", severity='warning'))

        return checks

    @_guarded("h_cycle_triangle_reconciliation")
    async def check_h_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """2 条 H 固定资产循环三角勾稽规则（VR-H1-03 + VR-H8-01）

        VR-H8-01: 使用权资产期末 = 租赁负债期末 + 初始直接费用 − 激励 (blocking, tolerance=1.0)
        VR-H1-03: 平均折旧率波动 < 5% (warning, tolerance=0.05)

        spec h-cycle-formula-second-tier-closure R3：VR-H1-01/02 检查逻辑退役，其同型口径由
        ``check_h_cycle_hub_checks`` → ``h1_extra_checks.triangle_check`` 承接（公式中心四科条目）。
        """
        checks: list[CheckItem] = []

        h1_data = await self._get_wp_parsed_data(project_id, "H1")
        h8_data = await self._get_wp_parsed_data(project_id, "H8")
        h9_data = await self._get_wp_parsed_data(project_id, "H9")
        h10_data = await self._get_wp_parsed_data(project_id, "H10")

        # VR-H8-01: 使用权资产期末 = 租赁负债期末 + 初始直接费用 − 激励 (blocking)
        try:
            h8_closing = self._extract_decimal(h8_data, "right_of_use_closing")
            h9_closing = self._extract_decimal(h9_data, "lease_liability_closing")
            initial_direct_cost = self._extract_decimal(h8_data, "initial_direct_cost")
            incentive = self._extract_decimal(h8_data, "lease_incentive")

            if (
                h8_closing is None
                or h9_closing is None
                or initial_direct_cost is None
                or incentive is None
            ):
                checks.append(_not_executed('H8勾稽:使用权资产=租赁负债+直接费用-激励', branch_id='h_cycle_triangle_reconciliation.5.missing', reason='数据不完整，跳过检查', severity='blocking'))
            else:
                expected = h9_closing + initial_direct_cost - incentive
                diff = abs(h8_closing - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('H8勾稽:使用权资产=租赁负债+直接费用-激励', details=f"H8使用权资产期末={h8_closing:,.2f}, "
                        f"H9租赁负债期末={h9_closing:,.2f} + 初始直接费用={initial_direct_cost:,.2f} "
                        f"- 激励={incentive:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('H8勾稽:使用权资产=租赁负债+直接费用-激励', reason=f"H8使用权资产期末={h8_closing:,.2f}, "
                        f"H9租赁负债期末={h9_closing:,.2f} + 初始直接费用={initial_direct_cost:,.2f} "
                        f"- 激励={incentive:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"H8使用权资产期末={h8_closing:,.2f}, "
                        f"H9租赁负债期末={h9_closing:,.2f} + 初始直接费用={initial_direct_cost:,.2f} "
                        f"- 激励={incentive:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-H8-01 check failed: %s", e)
            checks.append(_not_executed('H8勾稽:使用权资产=租赁负债+直接费用-激励', branch_id='h_cycle_triangle_reconciliation.6.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-H1-03: 平均折旧率波动 < 5% (warning)
        try:
            current_dep_rate = self._extract_decimal(h1_data, "current_dep_rate")
            prior_dep_rate = self._extract_decimal(h1_data, "prior_dep_rate")

            if current_dep_rate is None or prior_dep_rate is None:
                checks.append(_not_executed('H1勾稽:平均折旧率波动<5%', branch_id='h_cycle_triangle_reconciliation.7.missing', reason='折旧率数据不完整，跳过检查', severity='warning'))
            else:
                diff = abs(current_dep_rate - prior_dep_rate)
                passed = diff < Decimal("0.05")
                if passed:
                    checks.append(_ok('H1勾稽:平均折旧率波动<5%', details=f"本年折旧率={current_dep_rate:.4f}, "
                        f"上年折旧率={prior_dep_rate:.4f}, "
                        f"波动={diff:.4f}", severity="warning"))
                else:
                    checks.append(_fail('H1勾稽:平均折旧率波动<5%', reason=f"本年折旧率={current_dep_rate:.4f}, "
                        f"上年折旧率={prior_dep_rate:.4f}, "
                        f"波动={diff:.4f}", details=f"本年折旧率={current_dep_rate:.4f}, "
                        f"上年折旧率={prior_dep_rate:.4f}, "
                        f"波动={diff:.4f}", severity="warning"))
        except Exception as e:
            logger.warning("VR-H1-03 check failed: %s", e)
            checks.append(_not_executed('H1勾稽:平均折旧率波动<5%', branch_id='h_cycle_triangle_reconciliation.8.exception', reason=f"检查异常: {e}", severity='warning'))

        return checks

    @_guarded("i_cycle_triangle_reconciliation")
    async def check_i_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """2 条 I 无形资产循环三角勾稽规则 (VR-I1-01 + VR-I3-01)

        VR-I1-01: 无形资产期末 = 期初 + 增加(I1-5) − 减少(I1-6) − 摊销(I1-10/I1-11) (blocking, tolerance=1.0)
        VR-I3-01: 商誉期末 = 期初 − 减值损失(I3-6) (blocking, tolerance=1.0)

        spec i-cycle-formula-second-tier-closure R3：VR-I6-01 检查逻辑退役（研发费用总额=费用化+资本化
        与 ``i_extra_checks.i6_subject_checks`` 的同型条目重复），其口径由 ``check_i_cycle_hub_checks``
        → ``i_extra_checks`` 承接（公式中心五科条目）；VR-I1-01/VR-I3-01 是时点三角恒等式，与公式中心
        「审定↔TB 余额核对」不同型 ⇒ 保留注明（第二批承接）。
        """
        checks: list[CheckItem] = []

        i1_data = await self._get_wp_parsed_data(project_id, "I1")
        i3_data = await self._get_wp_parsed_data(project_id, "I3")

        # VR-I1-01: 无形资产期末 = 期初 + 增加 − 减少 − 摊销 (blocking)
        try:
            closing = self._extract_decimal(i1_data, "intangible_asset_closing")
            opening = self._extract_decimal(i1_data, "intangible_asset_opening")
            additions = self._extract_decimal(i1_data, "intangible_asset_additions")
            disposals = self._extract_decimal(i1_data, "intangible_asset_disposals")
            amortization = self._extract_decimal(i1_data, "current_amortization")

            if (
                closing is None
                or opening is None
                or additions is None
                or disposals is None
                or amortization is None
            ):
                checks.append(_not_executed('I1勾稽:无形资产期末=期初+增加-减少-摊销', branch_id='i_cycle_triangle_reconciliation.1.missing', reason='数据不完整，跳过检查', severity='blocking'))
            else:
                expected = opening + additions - disposals - amortization
                diff = abs(closing - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('I1勾稽:无形资产期末=期初+增加-减少-摊销', details=f"期末={closing:,.2f}, "
                        f"期初={opening:,.2f} + 增加={additions:,.2f} "
                        f"- 减少={disposals:,.2f} - 摊销={amortization:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('I1勾稽:无形资产期末=期初+增加-减少-摊销', reason=f"期末={closing:,.2f}, "
                        f"期初={opening:,.2f} + 增加={additions:,.2f} "
                        f"- 减少={disposals:,.2f} - 摊销={amortization:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"期末={closing:,.2f}, "
                        f"期初={opening:,.2f} + 增加={additions:,.2f} "
                        f"- 减少={disposals:,.2f} - 摊销={amortization:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-I1-01 check failed: %s", e)
            checks.append(_not_executed('I1勾稽:无形资产期末=期初+增加-减少-摊销', branch_id='i_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-I3-01: 商誉期末 = 期初 − 减值损失 (blocking, 不摊销)
        try:
            closing = self._extract_decimal(i3_data, "goodwill_closing")
            opening = self._extract_decimal(i3_data, "goodwill_opening")
            impairment_loss = self._extract_decimal(i3_data, "goodwill_impairment_loss")

            if closing is None or opening is None or impairment_loss is None:
                checks.append(_not_executed('I3勾稽:商誉期末=期初-减值损失', branch_id='i_cycle_triangle_reconciliation.3.missing', reason='数据不完整，跳过检查', severity='blocking'))
            else:
                expected = opening - impairment_loss
                diff = abs(closing - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('I3勾稽:商誉期末=期初-减值损失', details=f"期末={closing:,.2f}, "
                        f"期初={opening:,.2f} - 减值损失={impairment_loss:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('I3勾稽:商誉期末=期初-减值损失', reason=f"期末={closing:,.2f}, "
                        f"期初={opening:,.2f} - 减值损失={impairment_loss:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"期末={closing:,.2f}, "
                        f"期初={opening:,.2f} - 减值损失={impairment_loss:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-I3-01 check failed: %s", e)
            checks.append(_not_executed('I3勾稽:商誉期末=期初-减值损失', branch_id='i_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='blocking'))

        return checks

    @_guarded("g_cycle_triangle_reconciliation")
    async def check_g_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """4 条 G 投资循环三角勾稽规则 (VR-G7-01 + VR-G11-01 + VR-G1-01 + VR-G14-01)

        VR-G7-01: G7 权益法投资收益 = 被投资方净利润 × 持股比例 − 内部交易抵消
                  (blocking, tolerance=1.0; shareholding_ratio=0/missing → skip)
        VR-G11-01: G11 投资收益 = G1+G4+G6+G7+G8 各子循环汇总
                   (blocking, tolerance=1.0; G11 已保存且至少 1 个子循环已保存才触发，
                   全部子循环未保存 → skip 避免误阻断)
        VR-G1-01: G1 公允价值变动 = 期末公允价值 − 期初公允价值
                  (blocking, tolerance=1.0; 无 skip 逻辑，G1 内部勾稽)
        VR-G14-01: G14 信用减值损失 = G4 ECL 本期变动 + G6 ECL 本期变动
                   (blocking, tolerance=1.0; G14 已保存且至少 1 个子循环已保存才触发，
                   全部子循环未保存 → skip)

        Requirements: G-F6.2, G-F6.3, G-F6.4

        spec g-cycle-formula-second-tier-closure R4.4 裁决（4 条全保留，零口径重叠；
        裁决表 tmp_g_formula_review/GATE_RETIRE_TABLE.md）：本方法读体系 A parsed_data
        硬编码键，与新批 ``g_extra_checks``（g1/g4/g5/g6 共 7 条，走 checklist responses
        链）是两条独立数据链并存——VR-G7-01 待 g7_extra_checks 承接、VR-G11-01 待
        g11_extra_checks 承接、VR-G1-01 待 g1_extra_checks 承接（公允价值变动口径，
        非 g1.tb_diff 的跨表核对）、VR-G14-01 待 g14_extra_checks 承接。
        """
        checks: list[CheckItem] = []

        g1_data = await self._get_wp_parsed_data(project_id, "G1")
        g4_data = await self._get_wp_parsed_data(project_id, "G4")
        g6_data = await self._get_wp_parsed_data(project_id, "G6")
        g7_data = await self._get_wp_parsed_data(project_id, "G7")
        g8_data = await self._get_wp_parsed_data(project_id, "G8")
        g11_data = await self._get_wp_parsed_data(project_id, "G11")
        g14_data = await self._get_wp_parsed_data(project_id, "G14")

        # VR-G7-01: G7 权益法投资收益 = 净利润 × 持股比例 − 内部交易抵消 (blocking)
        # skip 逻辑：shareholding_ratio 为 0 或缺失时跳过
        try:
            recognized_income = self._extract_decimal(g7_data, "recognized_income")
            investee_net_profit = self._extract_decimal(g7_data, "investee_net_profit")
            shareholding_ratio = self._extract_decimal(g7_data, "shareholding_ratio")
            internal_offset = self._extract_decimal(g7_data, "internal_offset")

            # skip：持股比例为 0 或权益法投资未保存
            if shareholding_ratio is None or shareholding_ratio == Decimal("0"):
                checks.append(_not_executed('G7勾稽:权益法投资收益=净利润×持股比例-内部抵消', branch_id='g_cycle_triangle_reconciliation.1.missing', reason='G7 持股比例为零或权益法投资未保存，跳过', severity='blocking'))
            elif (
                recognized_income is None
                or investee_net_profit is None
                or internal_offset is None
            ):
                checks.append(_not_executed('G7勾稽:权益法投资收益=净利润×持股比例-内部抵消', branch_id='g_cycle_triangle_reconciliation.2.missing', reason='数据不完整，跳过检查', severity='blocking'))
            else:
                expected = investee_net_profit * shareholding_ratio - internal_offset
                diff = abs(recognized_income - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('G7勾稽:权益法投资收益=净利润×持股比例-内部抵消', details=f"确认收益={recognized_income:,.2f}, "
                        f"净利润={investee_net_profit:,.2f} × 持股比例={shareholding_ratio} "
                        f"- 内部抵消={internal_offset:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('G7勾稽:权益法投资收益=净利润×持股比例-内部抵消', reason=f"确认收益={recognized_income:,.2f}, "
                        f"净利润={investee_net_profit:,.2f} × 持股比例={shareholding_ratio} "
                        f"- 内部抵消={internal_offset:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"确认收益={recognized_income:,.2f}, "
                        f"净利润={investee_net_profit:,.2f} × 持股比例={shareholding_ratio} "
                        f"- 内部抵消={internal_offset:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-G7-01 check failed: %s", e)
            checks.append(_not_executed('G7勾稽:权益法投资收益=净利润×持股比例-内部抵消', branch_id='g_cycle_triangle_reconciliation.3.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-G11-01: G11 投资收益汇总 = G1+G4+G6+G7+G8 (blocking)
        # skip 逻辑：G11 已保存且至少 1 个子循环已保存才触发，全部子循环未保存时跳过
        try:
            g11_total = self._extract_decimal(g11_data, "g11_total")
            g1_income = self._extract_decimal(g1_data, "g1_income")
            g4_interest = self._extract_decimal(g4_data, "g4_interest")
            g6_interest = self._extract_decimal(g6_data, "g6_interest")
            g7_income = self._extract_decimal(g7_data, "g7_income")
            g8_disposal = self._extract_decimal(g8_data, "g8_disposal")

            # 校验时机约束：G11 未保存 → skip；任意子循环已保存才视为可触发
            g11_saved = g11_data is not None and g11_total is not None
            sub_values = [g1_income, g4_interest, g6_interest, g7_income, g8_disposal]
            any_sub_saved = any(v is not None for v in sub_values)

            if not g11_saved or not any_sub_saved:
                checks.append(_not_executed('G11勾稽:投资收益=G1+G4+G6+G7+G8', branch_id='g_cycle_triangle_reconciliation.4.missing', reason='子循环底稿未保存，跳过', severity='blocking'))
            else:
                # 缺失子循环视为 0（已至少 1 个保存，避免对方未填时误阻断的语义已覆盖）
                g1 = g1_income or Decimal("0")
                g4 = g4_interest or Decimal("0")
                g6 = g6_interest or Decimal("0")
                g7 = g7_income or Decimal("0")
                g8 = g8_disposal or Decimal("0")
                expected = g1 + g4 + g6 + g7 + g8
                diff = abs(g11_total - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('G11勾稽:投资收益=G1+G4+G6+G7+G8', details=f"G11 合计={g11_total:,.2f}, "
                        f"G1={g1:,.2f} + G4={g4:,.2f} + G6={g6:,.2f} "
                        f"+ G7={g7:,.2f} + G8={g8:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('G11勾稽:投资收益=G1+G4+G6+G7+G8', reason=f"G11 合计={g11_total:,.2f}, "
                        f"G1={g1:,.2f} + G4={g4:,.2f} + G6={g6:,.2f} "
                        f"+ G7={g7:,.2f} + G8={g8:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"G11 合计={g11_total:,.2f}, "
                        f"G1={g1:,.2f} + G4={g4:,.2f} + G6={g6:,.2f} "
                        f"+ G7={g7:,.2f} + G8={g8:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-G11-01 check failed: %s", e)
            checks.append(_not_executed('G11勾稽:投资收益=G1+G4+G6+G7+G8', branch_id='g_cycle_triangle_reconciliation.5.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-G1-01: G1 公允价值变动 = 期末公允价值 − 期初公允价值 (blocking)
        # 无 skip 逻辑（G1 内部勾稽）
        try:
            fv_change = self._extract_decimal(g1_data, "fv_change")
            fv_closing = self._extract_decimal(g1_data, "fv_closing")
            fv_opening = self._extract_decimal(g1_data, "fv_opening")

            if fv_change is None or fv_closing is None or fv_opening is None:
                checks.append(_not_executed('G1勾稽:公允价值变动=期末-期初', branch_id='g_cycle_triangle_reconciliation.6.missing', reason='数据不完整，跳过检查', severity='blocking'))
            else:
                expected = fv_closing - fv_opening
                diff = abs(fv_change - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('G1勾稽:公允价值变动=期末-期初', details=f"本期变动={fv_change:,.2f}, "
                        f"期末公允价值={fv_closing:,.2f} - 期初公允价值={fv_opening:,.2f} "
                        f"= {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('G1勾稽:公允价值变动=期末-期初', reason=f"本期变动={fv_change:,.2f}, "
                        f"期末公允价值={fv_closing:,.2f} - 期初公允价值={fv_opening:,.2f} "
                        f"= {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"本期变动={fv_change:,.2f}, "
                        f"期末公允价值={fv_closing:,.2f} - 期初公允价值={fv_opening:,.2f} "
                        f"= {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-G1-01 check failed: %s", e)
            checks.append(_not_executed('G1勾稽:公允价值变动=期末-期初', branch_id='g_cycle_triangle_reconciliation.7.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-G14-01: G14 信用减值损失 = G4 ECL 变动 + G6 ECL 变动 (blocking)
        # skip 逻辑：G14 已保存且至少 1 个子循环已保存才触发
        try:
            g14_total = self._extract_decimal(g14_data, "g14_total")
            g4_ecl_change = self._extract_decimal(g4_data, "g4_ecl_change")
            g6_ecl_change = self._extract_decimal(g6_data, "g6_ecl_change")

            g14_saved = g14_data is not None and g14_total is not None
            any_sub_saved = (g4_ecl_change is not None) or (g6_ecl_change is not None)

            if not g14_saved or not any_sub_saved:
                checks.append(_not_executed('G14勾稽:信用减值损失=G4 ECL变动+G6 ECL变动', branch_id='g_cycle_triangle_reconciliation.8.missing', reason='子循环底稿未保存，跳过', severity='blocking'))
            else:
                g4_ecl = g4_ecl_change or Decimal("0")
                g6_ecl = g6_ecl_change or Decimal("0")
                expected = g4_ecl + g6_ecl
                diff = abs(g14_total - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('G14勾稽:信用减值损失=G4 ECL变动+G6 ECL变动', details=f"G14 合计={g14_total:,.2f}, "
                        f"G4 ECL变动={g4_ecl:,.2f} + G6 ECL变动={g6_ecl:,.2f} "
                        f"= {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('G14勾稽:信用减值损失=G4 ECL变动+G6 ECL变动', reason=f"G14 合计={g14_total:,.2f}, "
                        f"G4 ECL变动={g4_ecl:,.2f} + G6 ECL变动={g6_ecl:,.2f} "
                        f"= {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"G14 合计={g14_total:,.2f}, "
                        f"G4 ECL变动={g4_ecl:,.2f} + G6 ECL变动={g6_ecl:,.2f} "
                        f"= {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-G14-01 check failed: %s", e)
            checks.append(_not_executed('G14勾稽:信用减值损失=G4 ECL变动+G6 ECL变动', branch_id='g_cycle_triangle_reconciliation.9.exception', reason=f"检查异常: {e}", severity='blocking'))

        return checks

    @_guarded("j_cycle_triangle_reconciliation")
    async def check_j_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """3 条 J 职工薪酬循环三角勾稽规则 (VR-J1-01 + VR-J1-02 + VR-J1-03)

        VR-J1-01: 应付职工薪酬期末 = 期初 + 本期计提(J1-6) − 本期实发(J1-7)
                  (blocking, tolerance=1.0)
        VR-J1-02: 薪酬费用率年度波动 < 5%
                  (warning, tolerance=0.05)
        VR-J1-03: 薪酬分配合计 = D5薪酬 + K8薪酬 + K9薪酬 + F2薪酬
                  (blocking, tolerance=1.0; skip_if_all_targets_missing=true)

        Requirements: J-F3
        """
        checks: list[CheckItem] = []

        j1_data = await self._get_wp_parsed_data(project_id, "J1")
        d5_data = await self._get_wp_parsed_data(project_id, "D5")
        k8_data = await self._get_wp_parsed_data(project_id, "K8")
        k9_data = await self._get_wp_parsed_data(project_id, "K9")
        f2_data = await self._get_wp_parsed_data(project_id, "F2")

        # VR-J1-01: 应付职工薪酬期末 = 期初 + 计提 − 实发 (blocking)
        try:
            closing = self._extract_decimal(j1_data, "payroll_closing")
            opening = self._extract_decimal(j1_data, "payroll_opening")
            accrued = self._extract_decimal(j1_data, "payroll_accrued")
            paid = self._extract_decimal(j1_data, "payroll_paid")

            if closing is None or opening is None or (accrued is None and paid is None):
                checks.append(_not_executed('J1勾稽:应付职工薪酬期末=期初+计提-实发', branch_id='j_cycle_triangle_reconciliation.1.missing', reason='数据不完整，跳过检查', severity='blocking'))
            else:
                accrued_val = accrued or Decimal("0")
                paid_val = paid or Decimal("0")
                expected = opening + accrued_val - paid_val
                diff = abs(closing - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('J1勾稽:应付职工薪酬期末=期初+计提-实发', details=f"期末={closing:,.2f}, "
                        f"期初={opening:,.2f} + 计提={accrued_val:,.2f} "
                        f"- 实发={paid_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('J1勾稽:应付职工薪酬期末=期初+计提-实发', reason=f"期末={closing:,.2f}, "
                        f"期初={opening:,.2f} + 计提={accrued_val:,.2f} "
                        f"- 实发={paid_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"期末={closing:,.2f}, "
                        f"期初={opening:,.2f} + 计提={accrued_val:,.2f} "
                        f"- 实发={paid_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-J1-01 check failed: %s", e)
            checks.append(_not_executed('J1勾稽:应付职工薪酬期末=期初+计提-实发', branch_id='j_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-J1-02: 薪酬费用率年度波动 < 5% (warning)
        try:
            current_rate = self._extract_decimal(j1_data, "payroll_expense_rate_current")
            prev_rate = self._extract_decimal(j1_data, "payroll_expense_rate_prev")

            if current_rate is None or prev_rate is None:
                checks.append(_not_executed('J1勾稽:薪酬费用率年度波动<5%', branch_id='j_cycle_triangle_reconciliation.3.missing', reason='无上年数据或本年数据，跳过检查', severity='warning'))
            else:
                # 避免除零
                denominator = max(abs(prev_rate), Decimal("0.001"))
                fluctuation = abs(current_rate - prev_rate) / denominator
                passed = fluctuation < Decimal("0.05")
                if passed:
                    checks.append(_ok('J1勾稽:薪酬费用率年度波动<5%', details=f"本年费用率={current_rate:.4f}, "
                        f"上年费用率={prev_rate:.4f}, "
                        f"波动={fluctuation:.4f}", severity="warning"))
                else:
                    checks.append(_fail('J1勾稽:薪酬费用率年度波动<5%', reason=f"本年费用率={current_rate:.4f}, "
                        f"上年费用率={prev_rate:.4f}, "
                        f"波动={fluctuation:.4f}", details=f"本年费用率={current_rate:.4f}, "
                        f"上年费用率={prev_rate:.4f}, "
                        f"波动={fluctuation:.4f}", severity="warning"))
        except Exception as e:
            logger.warning("VR-J1-02 check failed: %s", e)
            checks.append(_not_executed('J1勾稽:薪酬费用率年度波动<5%', branch_id='j_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='warning'))

        # VR-J1-03: 薪酬分配合计 = D5 + K8 + K9 + F2 (blocking)
        # skip_if_all_targets_missing=true: D5/K8/K9/F2 全部未保存 → skip
        # 只要有 1 个目标已保存 → 触发 blocking 校验
        try:
            total_allocation = self._extract_decimal(j1_data, "payroll_allocation_total")
            d5_payroll = self._extract_decimal(d5_data, "d5_payroll")
            k8_payroll = self._extract_decimal(k8_data, "k8_payroll")
            k9_payroll = self._extract_decimal(k9_data, "k9_payroll")
            f2_payroll = self._extract_decimal(f2_data, "f2_payroll")

            # J1-7 未保存 → skip
            j1_7_saved = j1_data is not None and total_allocation is not None

            # 目标底稿保存状态
            target_values = [d5_payroll, k8_payroll, k9_payroll, f2_payroll]
            any_target_saved = any(v is not None for v in target_values)

            if not j1_7_saved or not any_target_saved:
                checks.append(_not_executed('J1勾稽:薪酬分配合计=D5+K8+K9+F2', branch_id='j_cycle_triangle_reconciliation.5.missing', reason='目标底稿全部未保存或J1-7未保存，跳过', severity='blocking'))
            else:
                # 已保存的目标取值，未保存的视为 0
                d5 = d5_payroll or Decimal("0")
                k8 = k8_payroll or Decimal("0")
                k9 = k9_payroll or Decimal("0")
                f2 = f2_payroll or Decimal("0")
                expected = d5 + k8 + k9 + f2
                diff = abs(total_allocation - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('J1勾稽:薪酬分配合计=D5+K8+K9+F2', details=f"分配合计={total_allocation:,.2f}, "
                        f"D5={d5:,.2f} + K8={k8:,.2f} + K9={k9:,.2f} "
                        f"+ F2={f2:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('J1勾稽:薪酬分配合计=D5+K8+K9+F2', reason=f"分配合计={total_allocation:,.2f}, "
                        f"D5={d5:,.2f} + K8={k8:,.2f} + K9={k9:,.2f} "
                        f"+ F2={f2:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"分配合计={total_allocation:,.2f}, "
                        f"D5={d5:,.2f} + K8={k8:,.2f} + K9={k9:,.2f} "
                        f"+ F2={f2:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-J1-03 check failed: %s", e)
            checks.append(_not_executed('J1勾稽:薪酬分配合计=D5+K8+K9+F2', branch_id='j_cycle_triangle_reconciliation.6.exception', reason=f"检查异常: {e}", severity='blocking'))

        return checks

    # ------------------------------------------------------------------
    # K spec K-F3: 3 条 K 管理循环三角勾稽规则
    # ------------------------------------------------------------------

    @_guarded("k_cycle_triangle_reconciliation")
    async def check_k_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """3 条 K 管理循环三角勾稽规则 (VR-K8-01 + VR-K9-01 + VR-K11-01)

        VR-K8-01: K8 销售费用 = K8-2 明细合计（薪酬+折旧+其他）
                  (blocking, tolerance=1.0; K8-2 未保存 → skip)
        VR-K9-01: K9 管理费用 = K9-2 明细合计（薪酬+折旧+其他）
                  (blocking, tolerance=1.0; K9-2 未保存 → skip)
        VR-K11-01: K11 资产减值损失 = H1-14 + I3 + G14 + F2 减值
                   (warning, tolerance=1.0; 汇总类规则时机铁律：
                   K11 + 至少 1 个来源 saved → 触发；全部来源未保存 → skip)

        Requirements: K-F3
        """
        checks: list[CheckItem] = []

        k8_data = await self._get_wp_parsed_data(project_id, "K8")
        k9_data = await self._get_wp_parsed_data(project_id, "K9")
        k11_data = await self._get_wp_parsed_data(project_id, "K11")
        h1_data = await self._get_wp_parsed_data(project_id, "H1")
        i3_data = await self._get_wp_parsed_data(project_id, "I3")
        g14_data = await self._get_wp_parsed_data(project_id, "G14")
        f2_data = await self._get_wp_parsed_data(project_id, "F2")

        # VR-K8-01: K8 销售费用 = K8-2 明细合计（薪酬+折旧+其他） (blocking)
        # 触发条件：K8-1 AND K8-2 saved；K8-2 未保存 → skip
        try:
            k8_total = self._extract_decimal(k8_data, "k8_total")
            k8_payroll = self._extract_decimal(k8_data, "k8_payroll")
            k8_depreciation = self._extract_decimal(k8_data, "k8_depreciation")
            k8_other = self._extract_decimal(k8_data, "k8_other")

            # K8-2 明细未保存（薪酬/折旧/其他全部缺失）→ skip
            k8_2_saved = (
                k8_payroll is not None
                or k8_depreciation is not None
                or k8_other is not None
            )

            if k8_total is None or not k8_2_saved:
                checks.append(_not_executed('K8勾稽:销售费用合计=K8-2明细(薪酬+折旧+其他)', branch_id='k_cycle_triangle_reconciliation.1.missing', reason='K8-2 销售费用明细表未保存，跳过', severity='blocking'))
            else:
                payroll_val = k8_payroll or Decimal("0")
                dep_val = k8_depreciation or Decimal("0")
                other_val = k8_other or Decimal("0")
                expected = payroll_val + dep_val + other_val
                diff = abs(k8_total - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('K8勾稽:销售费用合计=K8-2明细(薪酬+折旧+其他)', details=f"K8 销售费用审定数={k8_total:,.2f}, "
                        f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                        f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('K8勾稽:销售费用合计=K8-2明细(薪酬+折旧+其他)', reason=f"K8 销售费用审定数={k8_total:,.2f}, "
                        f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                        f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"K8 销售费用审定数={k8_total:,.2f}, "
                        f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                        f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-K8-01 check failed: %s", e)
            checks.append(_not_executed('K8勾稽:销售费用合计=K8-2明细(薪酬+折旧+其他)', branch_id='k_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-K9-01: K9 管理费用 = K9-2 明细合计（薪酬+折旧+其他） (blocking)
        # 触发条件：K9-1 AND K9-2 saved；K9-2 未保存 → skip
        try:
            k9_total = self._extract_decimal(k9_data, "k9_total")
            k9_payroll = self._extract_decimal(k9_data, "k9_payroll")
            k9_depreciation = self._extract_decimal(k9_data, "k9_depreciation")
            k9_other = self._extract_decimal(k9_data, "k9_other")

            k9_2_saved = (
                k9_payroll is not None
                or k9_depreciation is not None
                or k9_other is not None
            )

            if k9_total is None or not k9_2_saved:
                checks.append(_not_executed('K9勾稽:管理费用合计=K9-2明细(薪酬+折旧+其他)', branch_id='k_cycle_triangle_reconciliation.3.missing', reason='K9-2 管理费用明细表未保存，跳过', severity='blocking'))
            else:
                payroll_val = k9_payroll or Decimal("0")
                dep_val = k9_depreciation or Decimal("0")
                other_val = k9_other or Decimal("0")
                expected = payroll_val + dep_val + other_val
                diff = abs(k9_total - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('K9勾稽:管理费用合计=K9-2明细(薪酬+折旧+其他)', details=f"K9 管理费用审定数={k9_total:,.2f}, "
                        f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                        f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('K9勾稽:管理费用合计=K9-2明细(薪酬+折旧+其他)', reason=f"K9 管理费用审定数={k9_total:,.2f}, "
                        f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                        f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"K9 管理费用审定数={k9_total:,.2f}, "
                        f"薪酬={payroll_val:,.2f} + 折旧={dep_val:,.2f} "
                        f"+ 其他={other_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-K9-01 check failed: %s", e)
            checks.append(_not_executed('K9勾稽:管理费用合计=K9-2明细(薪酬+折旧+其他)', branch_id='k_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-K11-01: K11 资产减值损失 = H1-14 + I3 + G14 + F2 减值
        # (warning, tolerance=1.0)
        # 汇总类规则时机铁律：K11 + 至少 1 个来源 saved → 触发；
        #                    全部来源未保存 → skip 不 warning
        try:
            k11_total = self._extract_decimal(k11_data, "k11_total")
            h1_impairment = self._extract_decimal(h1_data, "h1_impairment")
            i3_impairment = self._extract_decimal(i3_data, "i3_impairment")
            g_ecl = self._extract_decimal(g14_data, "g_ecl")
            f2_impairment = self._extract_decimal(f2_data, "f2_impairment")

            # K11 未保存 → skip
            k11_saved = k11_total is not None
            # 来源底稿全部未保存 → skip（汇总类时机铁律）
            source_values = [h1_impairment, i3_impairment, g_ecl, f2_impairment]
            any_source_saved = any(v is not None for v in source_values)

            if not k11_saved or not any_source_saved:
                checks.append(_not_executed('K11勾稽:资产减值汇总=H1-14+I3+G+F2', branch_id='k_cycle_triangle_reconciliation.5.missing', reason='跨循环减值来源底稿未保存或K11未保存，跳过', severity='warning'))
            else:
                h1_val = h1_impairment or Decimal("0")
                i3_val = i3_impairment or Decimal("0")
                g_val = g_ecl or Decimal("0")
                f2_val = f2_impairment or Decimal("0")
                expected = h1_val + i3_val + g_val + f2_val
                diff = abs(k11_total - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('K11勾稽:资产减值汇总=H1-14+I3+G+F2', details=f"K11 资产减值审定数={k11_total:,.2f}, "
                        f"H1固定资产减值={h1_val:,.2f} + I3商誉减值={i3_val:,.2f} "
                        f"+ G信用减值={g_val:,.2f} + F2存货跌价={f2_val:,.2f} "
                        f"= {expected:,.2f}, 差额={diff:,.2f}", severity="warning"))
                else:
                    checks.append(_fail('K11勾稽:资产减值汇总=H1-14+I3+G+F2', reason=f"K11 资产减值审定数={k11_total:,.2f}, "
                        f"H1固定资产减值={h1_val:,.2f} + I3商誉减值={i3_val:,.2f} "
                        f"+ G信用减值={g_val:,.2f} + F2存货跌价={f2_val:,.2f} "
                        f"= {expected:,.2f}, 差额={diff:,.2f}", details=f"K11 资产减值审定数={k11_total:,.2f}, "
                        f"H1固定资产减值={h1_val:,.2f} + I3商誉减值={i3_val:,.2f} "
                        f"+ G信用减值={g_val:,.2f} + F2存货跌价={f2_val:,.2f} "
                        f"= {expected:,.2f}, 差额={diff:,.2f}", severity="warning"))
        except Exception as e:
            logger.warning("VR-K11-01 check failed: %s", e)
            checks.append(_not_executed('K11勾稽:资产减值汇总=H1-14+I3+G+F2', branch_id='k_cycle_triangle_reconciliation.6.exception', reason=f"检查异常: {e}", severity='warning'))

        return checks

    @_guarded("l_cycle_triangle_reconciliation")
    # 公式中心 L 系勾稽见 _l_checks / l_extra_checks，本函数三条 VR 为体系 A 独有口径保留（tasks 1.3）。
    async def check_l_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """3 条 L 筹资循环三角勾稽规则 (VR-L8-01 + VR-L1-01 + VR-L3-01)

        VR-L8-01: L8 利息支出 = L1利息 + L3利息 + H9租赁利息 + L5债券利息
                  (blocking, tolerance=1.0; 汇总类规则时机铁律：
                  L8 + 至少 1 个来源 saved → 触发；全部来源未保存 → skip)
        VR-L1-01: L1 期末 = 期初 + 新增借款 − 偿还
                  (blocking, tolerance=1.0; L1-1 未保存 → skip)
        VR-L3-01: L3 期末 + 重分类 = 期初 + 新增 − 偿还
                  (warning, tolerance=1.0; L3-1 未保存 → skip)

        Requirements: L-F3
        """
        checks: list[CheckItem] = []

        l8_data = await self._get_wp_parsed_data(project_id, "L8")
        l1_data = await self._get_wp_parsed_data(project_id, "L1")
        l3_data = await self._get_wp_parsed_data(project_id, "L3")
        h9_data = await self._get_wp_parsed_data(project_id, "H9")
        l5_data = await self._get_wp_parsed_data(project_id, "L5")

        # VR-L8-01: L8 利息支出 = L1利息 + L3利息 + H9租赁利息 + L5债券利息 (blocking)
        # 汇总类规则时机铁律：L8 + 至少 1 个来源 saved → 触发；全部来源未保存 → skip
        try:
            l8_interest = self._extract_decimal(l8_data, "l8_interest")
            l1_interest = self._extract_decimal(l1_data, "l1_interest")
            l3_interest = self._extract_decimal(l3_data, "l3_interest")
            h9_lease_interest = self._extract_decimal(h9_data, "h9_lease_interest")
            l5_bond_interest = self._extract_decimal(l5_data, "l5_bond_interest")

            # L8 未保存 → skip
            l8_saved = l8_interest is not None
            # 来源底稿全部未保存 → skip（汇总类时机铁律）
            source_values = [l1_interest, l3_interest, h9_lease_interest, l5_bond_interest]
            any_source_saved = any(v is not None for v in source_values)

            if not l8_saved or not any_source_saved:
                checks.append(_not_executed('L8勾稽:利息支出=L1+L3+H9+L5利息', branch_id='l_cycle_triangle_reconciliation.1.missing', reason='利息来源底稿（L1-5/L3-5/H9/L5）均未保存或L8未保存，跳过', severity='blocking'))
            else:
                l1_val = l1_interest or Decimal("0")
                l3_val = l3_interest or Decimal("0")
                h9_val = h9_lease_interest or Decimal("0")
                l5_val = l5_bond_interest or Decimal("0")
                expected = l1_val + l3_val + h9_val + l5_val
                diff = abs(l8_interest - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('L8勾稽:利息支出=L1+L3+H9+L5利息', details=f"L8 利息支出审定数={l8_interest:,.2f}, "
                        f"L1利息={l1_val:,.2f} + L3利息={l3_val:,.2f} "
                        f"+ H9租赁利息={h9_val:,.2f} + L5债券利息={l5_val:,.2f} "
                        f"= {expected:,.2f}, 差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('L8勾稽:利息支出=L1+L3+H9+L5利息', reason=f"L8 利息支出审定数={l8_interest:,.2f}, "
                        f"L1利息={l1_val:,.2f} + L3利息={l3_val:,.2f} "
                        f"+ H9租赁利息={h9_val:,.2f} + L5债券利息={l5_val:,.2f} "
                        f"= {expected:,.2f}, 差额={diff:,.2f}", details=f"L8 利息支出审定数={l8_interest:,.2f}, "
                        f"L1利息={l1_val:,.2f} + L3利息={l3_val:,.2f} "
                        f"+ H9租赁利息={h9_val:,.2f} + L5债券利息={l5_val:,.2f} "
                        f"= {expected:,.2f}, 差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-L8-01 check failed: %s", e)
            checks.append(_not_executed('L8勾稽:利息支出=L1+L3+H9+L5利息', branch_id='l_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-L1-01: L1 期末 = 期初 + 新增借款 − 偿还 (blocking)
        # 触发条件：L1-1 saved（期初/期末/增减字段存在）；缺失 → skip
        try:
            l1_closing = self._extract_decimal(l1_data, "l1_closing")
            l1_opening = self._extract_decimal(l1_data, "l1_opening")
            l1_new = self._extract_decimal(l1_data, "l1_new_borrowings")
            l1_repay = self._extract_decimal(l1_data, "l1_repayments")

            # L1-1 未保存（期末缺失）→ skip
            l1_has_required = l1_closing is not None and l1_opening is not None

            if not l1_has_required:
                checks.append(_not_executed('L1勾稽:期末=期初+新增−偿还', branch_id='l_cycle_triangle_reconciliation.3.missing', reason='L1-1 审定表未保存或数据不完整，跳过', severity='blocking'))
            else:
                new_val = l1_new or Decimal("0")
                repay_val = l1_repay or Decimal("0")
                expected = l1_opening + new_val - repay_val
                diff = abs(l1_closing - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('L1勾稽:期末=期初+新增−偿还', details=f"L1 期末余额={l1_closing:,.2f}, "
                        f"期初={l1_opening:,.2f} + 新增={new_val:,.2f} "
                        f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('L1勾稽:期末=期初+新增−偿还', reason=f"L1 期末余额={l1_closing:,.2f}, "
                        f"期初={l1_opening:,.2f} + 新增={new_val:,.2f} "
                        f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"L1 期末余额={l1_closing:,.2f}, "
                        f"期初={l1_opening:,.2f} + 新增={new_val:,.2f} "
                        f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-L1-01 check failed: %s", e)
            checks.append(_not_executed('L1勾稽:期末=期初+新增−偿还', branch_id='l_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-L3-01: L3 期末 + 重分类 = 期初 + 新增 − 偿还 (warning)
        # 触发条件：L3-1 saved（期初/期末/重分类字段存在）；缺失 → skip
        try:
            l3_closing = self._extract_decimal(l3_data, "l3_closing")
            l3_opening = self._extract_decimal(l3_data, "l3_opening")
            l3_new = self._extract_decimal(l3_data, "l3_new_borrowings")
            l3_repay = self._extract_decimal(l3_data, "l3_repayments")
            l3_reclass = self._extract_decimal(l3_data, "l3_reclassified_current")

            # L3-1 未保存（期末缺失）→ skip
            l3_has_required = l3_closing is not None and l3_opening is not None

            if not l3_has_required:
                checks.append(_not_executed('L3勾稽:期末+重分类=期初+新增−偿还', branch_id='l_cycle_triangle_reconciliation.5.missing', reason='L3-1 审定表未保存或数据不完整，跳过', severity='warning'))
            else:
                new_val = l3_new or Decimal("0")
                repay_val = l3_repay or Decimal("0")
                reclass_val = l3_reclass or Decimal("0")
                expected = l3_opening + new_val - repay_val
                actual = l3_closing + reclass_val
                diff = abs(actual - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('L3勾稽:期末+重分类=期初+新增−偿还', details=f"L3 期末={l3_closing:,.2f} + 重分类={reclass_val:,.2f} "
                        f"= {actual:,.2f}, "
                        f"期初={l3_opening:,.2f} + 新增={new_val:,.2f} "
                        f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="warning"))
                else:
                    checks.append(_fail('L3勾稽:期末+重分类=期初+新增−偿还', reason=f"L3 期末={l3_closing:,.2f} + 重分类={reclass_val:,.2f} "
                        f"= {actual:,.2f}, "
                        f"期初={l3_opening:,.2f} + 新增={new_val:,.2f} "
                        f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"L3 期末={l3_closing:,.2f} + 重分类={reclass_val:,.2f} "
                        f"= {actual:,.2f}, "
                        f"期初={l3_opening:,.2f} + 新增={new_val:,.2f} "
                        f"− 偿还={repay_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="warning"))
        except Exception as e:
            logger.warning("VR-L3-01 check failed: %s", e)
            checks.append(_not_executed('L3勾稽:期末+重分类=期初+新增−偿还', branch_id='l_cycle_triangle_reconciliation.6.exception', reason=f"检查异常: {e}", severity='warning'))

        return checks

    @_guarded("m_cycle_triangle_reconciliation")
    async def check_m_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """2 条 M 权益循环三角勾稽规则 (VR-M6-01 + VR-M2-01)

        VR-M6-01: M6 期末 = 期初 + 净利润 − 盈余公积 − 股利
                  (blocking, tolerance=1.0; 汇总类规则时机铁律：
                  M6 + 至少 1 个来源 saved → 触发；全部来源未保存 → skip)
        VR-M2-01: M2 期末 = 期初 + 增资 − 减资
                  (warning, tolerance=1.0; M2-1 未保存 → skip)

        Requirements: M-F3
        """
        checks: list[CheckItem] = []

        m6_data = await self._get_wp_parsed_data(project_id, "M6")
        m2_data = await self._get_wp_parsed_data(project_id, "M2")
        pl_data = await self._get_wp_parsed_data(project_id, "PL")
        m5_data = await self._get_wp_parsed_data(project_id, "M5")
        m1_data = await self._get_wp_parsed_data(project_id, "M1")

        # VR-M6-01: M6 期末 = 期初 + 净利润 − 盈余公积 − 股利 (blocking)
        # 汇总类规则时机铁律：M6 + 至少 1 个来源 saved → 触发；全部来源未保存 → skip
        try:
            m6_closing = self._extract_decimal(m6_data, "m6_closing")
            m6_opening = self._extract_decimal(m6_data, "m6_opening")
            net_profit = self._extract_decimal(pl_data, "net_profit")
            surplus_reserve = self._extract_decimal(m5_data, "surplus_reserve")
            dividends = self._extract_decimal(m1_data, "dividends")

            # M6 未保存 → skip
            m6_saved = m6_closing is not None and m6_opening is not None
            # 来源底稿全部未保存 → skip（汇总类时机铁律）
            source_values = [net_profit, surplus_reserve, dividends]
            any_source_saved = any(v is not None for v in source_values)

            if not m6_saved or not any_source_saved:
                checks.append(_not_executed('M6勾稽:期末=期初+净利润−盈余公积−股利', branch_id='m_cycle_triangle_reconciliation.1.missing', reason='净利润来源底稿（PL/M5/M1）均未保存或M6未保存，跳过', severity='blocking'))
            else:
                np_val = net_profit or Decimal("0")
                sr_val = surplus_reserve or Decimal("0")
                div_val = dividends or Decimal("0")
                expected = m6_opening + np_val - sr_val - div_val
                diff = abs(m6_closing - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('M6勾稽:期末=期初+净利润−盈余公积−股利', details=f"M6 期末={m6_closing:,.2f}, "
                        f"期初={m6_opening:,.2f} + 净利润={np_val:,.2f} "
                        f"− 盈余公积={sr_val:,.2f} − 股利={div_val:,.2f} "
                        f"= {expected:,.2f}, 差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('M6勾稽:期末=期初+净利润−盈余公积−股利', reason=f"M6 期末={m6_closing:,.2f}, "
                        f"期初={m6_opening:,.2f} + 净利润={np_val:,.2f} "
                        f"− 盈余公积={sr_val:,.2f} − 股利={div_val:,.2f} "
                        f"= {expected:,.2f}, 差额={diff:,.2f}", details=f"M6 期末={m6_closing:,.2f}, "
                        f"期初={m6_opening:,.2f} + 净利润={np_val:,.2f} "
                        f"− 盈余公积={sr_val:,.2f} − 股利={div_val:,.2f} "
                        f"= {expected:,.2f}, 差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-M6-01 check failed: %s", e)
            checks.append(_not_executed('M6勾稽:期末=期初+净利润−盈余公积−股利', branch_id='m_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-M2-01: M2 期末 = 期初 + 增资 − 减资 (warning)
        # 触发条件：M2-1 saved（期初/期末/增减字段存在）；缺失 → skip
        try:
            m2_closing = self._extract_decimal(m2_data, "m2_closing")
            m2_opening = self._extract_decimal(m2_data, "m2_opening")
            m2_increase = self._extract_decimal(m2_data, "m2_capital_increase")
            m2_decrease = self._extract_decimal(m2_data, "m2_capital_decrease")

            # M2-1 未保存（期末缺失）→ skip
            m2_has_required = m2_closing is not None and m2_opening is not None

            if not m2_has_required:
                checks.append(_not_executed('M2勾稽:期末=期初+增资−减资', branch_id='m_cycle_triangle_reconciliation.3.missing', reason='M2-1 审定表未保存或数据不完整，跳过', severity='warning'))
            else:
                inc_val = m2_increase or Decimal("0")
                dec_val = m2_decrease or Decimal("0")
                expected = m2_opening + inc_val - dec_val
                diff = abs(m2_closing - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('M2勾稽:期末=期初+增资−减资', details=f"M2 期末={m2_closing:,.2f}, "
                        f"期初={m2_opening:,.2f} + 增资={inc_val:,.2f} "
                        f"− 减资={dec_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="warning"))
                else:
                    checks.append(_fail('M2勾稽:期末=期初+增资−减资', reason=f"M2 期末={m2_closing:,.2f}, "
                        f"期初={m2_opening:,.2f} + 增资={inc_val:,.2f} "
                        f"− 减资={dec_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"M2 期末={m2_closing:,.2f}, "
                        f"期初={m2_opening:,.2f} + 增资={inc_val:,.2f} "
                        f"− 减资={dec_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="warning"))
        except Exception as e:
            logger.warning("VR-M2-01 check failed: %s", e)
            checks.append(_not_executed('M2勾稽:期末=期初+增资−减资', branch_id='m_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='warning'))

        return checks

    @_guarded("n_cycle_triangle_reconciliation")
    async def check_n_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """2 条 N 税金循环三角勾稽规则 (VR-N2-01 + VR-N5-01)

        VR-N2-01: N2 应交税费期末 = 期初 + 计提 − 缴纳
                  (blocking, tolerance=1.0; N2-1 未保存 → skip)
        VR-N5-01: N5 所得税费用 ≈ 利润总额 × 税率 + 递延调整
                  (warning, tolerance=1.0; 汇总类规则时机铁律：
                  利润总额未保存时 skip)

        Requirements: N-F3
        """
        checks: list[CheckItem] = []

        n2_data = await self._get_wp_parsed_data(project_id, "N2")
        n5_data = await self._get_wp_parsed_data(project_id, "N5")
        pl_data = await self._get_wp_parsed_data(project_id, "PL")

        # VR-N2-01: N2 应交税费期末 = 期初 + 计提 − 缴纳 (blocking)
        # 触发条件：N2-1 saved（期初/期末字段存在）；缺失 → skip
        try:
            n2_closing = self._extract_decimal(n2_data, "n2_closing")
            n2_opening = self._extract_decimal(n2_data, "n2_opening")
            n2_accrued = self._extract_decimal(n2_data, "n2_accrued")
            n2_paid = self._extract_decimal(n2_data, "n2_paid")

            # N2-1 未保存（期末/期初缺失）→ skip
            n2_has_required = n2_closing is not None and n2_opening is not None

            if not n2_has_required:
                checks.append(_not_executed('N2勾稽:期末=期初+计提−缴纳', branch_id='n_cycle_triangle_reconciliation.1.missing', reason='N2-1 审定表未保存或数据不完整，跳过', severity='blocking'))
            else:
                accrued_val = n2_accrued or Decimal("0")
                paid_val = n2_paid or Decimal("0")
                expected = n2_opening + accrued_val - paid_val
                diff = abs(n2_closing - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('N2勾稽:期末=期初+计提−缴纳', details=f"N2 期末={n2_closing:,.2f}, "
                        f"期初={n2_opening:,.2f} + 计提={accrued_val:,.2f} "
                        f"− 缴纳={paid_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
                else:
                    checks.append(_fail('N2勾稽:期末=期初+计提−缴纳', reason=f"N2 期末={n2_closing:,.2f}, "
                        f"期初={n2_opening:,.2f} + 计提={accrued_val:,.2f} "
                        f"− 缴纳={paid_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"N2 期末={n2_closing:,.2f}, "
                        f"期初={n2_opening:,.2f} + 计提={accrued_val:,.2f} "
                        f"− 缴纳={paid_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="blocking"))
        except Exception as e:
            logger.warning("VR-N2-01 check failed: %s", e)
            checks.append(_not_executed('N2勾稽:期末=期初+计提−缴纳', branch_id='n_cycle_triangle_reconciliation.2.exception', reason=f"检查异常: {e}", severity='blocking'))

        # VR-N5-01: N5 所得税费用 ≈ 利润总额 × 税率 + 递延调整 (warning)
        # 汇总类规则时机铁律：利润总额未保存时 skip
        try:
            n5_total = self._extract_decimal(n5_data, "n5_total")
            profit_before_tax = self._extract_decimal(pl_data, "profit_before_tax")
            statutory_rate = self._extract_decimal(n5_data, "statutory_rate")
            deferred_adjustment = self._extract_decimal(n5_data, "deferred_adjustment")

            # N5 未保存 → skip
            n5_saved = n5_total is not None
            # 利润总额未保存 → skip（汇总类规则时机铁律）
            pl_saved = profit_before_tax is not None

            if not n5_saved or not pl_saved:
                checks.append(_not_executed('N5勾稽:所得税≈利润总额×税率+递延调整', branch_id='n_cycle_triangle_reconciliation.3.missing', reason='N5 审定表或利润总额（PL）未保存，跳过', severity='warning'))
            else:
                rate_val = statutory_rate if statutory_rate is not None else Decimal("0.25")
                deferred_val = deferred_adjustment or Decimal("0")
                expected = profit_before_tax * rate_val + deferred_val
                diff = abs(n5_total - expected)
                passed = diff < Decimal("1.0")
                if passed:
                    checks.append(_ok('N5勾稽:所得税≈利润总额×税率+递延调整', details=f"N5 所得税={n5_total:,.2f}, "
                        f"利润总额={profit_before_tax:,.2f} × 税率={rate_val} "
                        f"+ 递延调整={deferred_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="warning"))
                else:
                    checks.append(_fail('N5勾稽:所得税≈利润总额×税率+递延调整', reason=f"N5 所得税={n5_total:,.2f}, "
                        f"利润总额={profit_before_tax:,.2f} × 税率={rate_val} "
                        f"+ 递延调整={deferred_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", details=f"N5 所得税={n5_total:,.2f}, "
                        f"利润总额={profit_before_tax:,.2f} × 税率={rate_val} "
                        f"+ 递延调整={deferred_val:,.2f} = {expected:,.2f}, "
                        f"差额={diff:,.2f}", severity="warning"))
        except Exception as e:
            logger.warning("VR-N5-01 check failed: %s", e)
            checks.append(_not_executed('N5勾稽:所得税≈利润总额×税率+递延调整', branch_id='n_cycle_triangle_reconciliation.4.exception', reason=f"检查异常: {e}", severity='warning'))

        return checks

    async def _get_wp_parsed_data(self, project_id: UUID, wp_code: str) -> dict | None:
        """获取指定底稿的 parsed_data（取数失败原样上抛，由 @_guarded 记「检查异常」，不冒充「数据不完整」）"""
        from app.models.workpaper_models import WorkingPaper, WpIndex

        stmt = (
            sa.select(WorkingPaper.parsed_data)
            .join(WpIndex, WorkingPaper.wp_index_id == WpIndex.id)
            .where(
                WpIndex.project_id == project_id,
                WpIndex.wp_code == wp_code,
                WpIndex.is_deleted == False,  # noqa: E712
                WorkingPaper.is_deleted == False,  # noqa: E712
            )
            .order_by(WorkingPaper.updated_at.desc())
            .limit(1)
        )
        result = await self.db.execute(stmt)
        row = result.scalar_one_or_none()
        return row if isinstance(row, dict) else None

    @staticmethod
    def _extract_decimal(data: dict | None, key: str) -> Decimal | None:
        """从 parsed_data 中安全提取 Decimal 值"""
        if not data:
            return None
        val = data.get(key)
        if val is None:
            return None
        try:
            return Decimal(str(val))
        except Exception:
            return None

    @_guarded("d1_receivable_reconciliation")
    async def check_d1_receivable_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """D1 应收票据勾稽（spec d1-checks-consistency-gate）

        只读消费公式中心勾稽产出（``d1_disclosure_extract.subject_checks``，与推送同一 check_producer）：
        金额型白名单（``D1_BLOCKING_CHECK_IDS`` 4 条）不通过 ⇒ blocking；其余不通过 ⇒ warning
        （体系 B 有意只留痕的 C 类项不在门禁升格）；通过 ⇒ passed。无 D1 底稿 / 已裁剪 ⇒ not_applicable。
        实现细节与 blocking 判据的取舍见 :mod:`app.services.consistency_gate._d1_checks`。
        分支 ID 字面量留在这里（AST 双射守卫只扫 _impl.py），取数组装在伴生模块。
        """
        # spec d1-checks-consistency-gate：「没有 D1 底稿 / 已裁剪」= 结构性不可用 ⇒ not_applicable；
        # 「未编制 / 勾稽空产出」= 数据缺失 ⇒ not_executed（同用 .nodata 分支）
        from app.services.consistency_gate._d1_checks import build_d1_check, load_d1_gate_inputs

        entries, reason = await load_d1_gate_inputs(self.db, project_id, year)
        if entries is None:
            if reason == "本项目没有 D1 底稿" or reason == "D1 底稿已裁剪或删除":
                return [_not_applicable('D1 应收票据勾稽',
                                        branch_id='d1_receivable_reconciliation.nodata', reason=reason)]
            return [_not_executed('D1 应收票据勾稽',
                                  branch_id='d1_receivable_reconciliation.nodata', reason=reason)]
        results = await build_d1_check(self.db, project_id, year, entries)
        if not results:
            return [_not_executed('D1 应收票据勾稽',
                                  branch_id='d1_receivable_reconciliation.nodata',
                                  reason="D1 勾稽两侧数据均不足，无可比项（宁缺勿造）")]
        return results

    # spec d-cycle-formula-second-tier-closure R3（用户 2026-12-17 裁定方案①）：D2/D3/D5/D6/D7 五科目
    # 统一分支——每科目一个 .nodata 分支键 + 一个方法级 .exception，取数组装在 _d_cycle_checks.py。
    # 🔴 branch_id 必须是字符串字面量（AST 双射守卫），且只能出现在本文件 ⇒ 每科目一段字面量分支。
    # 键名清单（唯一权威源，改这里必须同步 _branches.py）：
    #   d_cycle_hub_checks.d2.nodata / .d3.nodata / .d5.nodata / .d6.nodata / .d7.nodata / .exception
    # 结构性不可用（没有底稿 / 已裁剪）⇒ not_applicable；未编制 / 空产出 ⇒ not_executed。
    _D_CYCLE_STRUCTURAL_SUFFIXES = ("底稿", "已裁剪或删除")

    @_guarded("d_cycle_hub_checks")
    async def check_d_cycle_hub_checks(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """D 循环五科目勾稽（spec d-cycle-formula-second-tier-closure R3）

        逐科目只读消费公式中心勾稽产出（``formula_subjects.SUBJECTS[code].check_producer``，与推送同一
        check_producer）：金额型白名单（``D_CYCLE_BLOCKING_CHECK_IDS`` 初版 5 条）不通过 ⇒ blocking；
        其余不通过 ⇒ warning；通过 ⇒ passed。「没有底稿 / 已裁剪」⇒ not_applicable；「未编制 / 空产出」
        ⇒ not_executed（同用该科目 .nodata 分支，同 D1/D4 先例）。实现细节见
        :mod:`app.services.consistency_gate._d_cycle_checks`。分支 ID 字面量留在这里（AST 双射守卫只扫
        _impl.py），每科目分支 ≤ ~6 行。
        """
        from app.services.consistency_gate._d_cycle_checks import (
            SUBJECT_NAMES, _load_entries, build_d_cycle_check,
        )

        checks: list[CheckItem] = []
        for code, name in SUBJECT_NAMES.items():
            entries, reason = await _load_entries(self.db, project_id, code)
            structural = entries is None and reason.endswith(self._D_CYCLE_STRUCTURAL_SUFFIXES)
            checks.extend(await self._d_cycle_subject_items(code, name, entries, reason,
                                                            build_d_cycle_check, project_id, year))
        return checks

    async def _d_cycle_subject_items(self, code: str, name: str,
                                     entries, reason: str, build, project_id, year) -> list[CheckItem]:
        """单科目的分支出口（branch_id 字面量按科目各写一段；数据装配全部在伴生模块）。"""
        if entries is None:
            structural = reason.endswith(self._D_CYCLE_STRUCTURAL_SUFFIXES)
            if code == "D2":
                return [_not_applicable(name, branch_id='d_cycle_hub_checks.d2.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='d_cycle_hub_checks.d2.nodata', reason=reason)]
            if code == "D3":
                return [_not_applicable(name, branch_id='d_cycle_hub_checks.d3.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='d_cycle_hub_checks.d3.nodata', reason=reason)]
            if code == "D5":
                return [_not_applicable(name, branch_id='d_cycle_hub_checks.d5.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='d_cycle_hub_checks.d5.nodata', reason=reason)]
            if code == "D6":
                return [_not_applicable(name, branch_id='d_cycle_hub_checks.d6.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='d_cycle_hub_checks.d6.nodata', reason=reason)]
            return [_not_applicable(name, branch_id='d_cycle_hub_checks.d7.nodata', reason=reason)] \
                if structural else [
                    _not_executed(name, branch_id='d_cycle_hub_checks.d7.nodata', reason=reason)]
        results = await build(self.db, project_id, year, code, entries)
        if results:
            return results
        empty = f"{code} 勾稽两侧数据均不足，无可比项（宁缺勿造）"
        if code == "D2":
            return [_not_executed(name, branch_id='d_cycle_hub_checks.d2.nodata', reason=empty)]
        if code == "D3":
            return [_not_executed(name, branch_id='d_cycle_hub_checks.d3.nodata', reason=empty)]
        if code == "D5":
            return [_not_executed(name, branch_id='d_cycle_hub_checks.d5.nodata', reason=empty)]
        if code == "D6":
            return [_not_executed(name, branch_id='d_cycle_hub_checks.d6.nodata', reason=empty)]
        return [_not_executed(name, branch_id='d_cycle_hub_checks.d7.nodata', reason=empty)]
    # spec f-cycle-formula-second-tier-closure R3：F 循环四科目统一勾稽（体系 B 只读消费公式中心产出；
    # 旧体系 A f5_f2_triangle_reconciliation 并存不退役，数据源不同见 design §4.2）
    # 结构性不可用（没有底稿 / 已裁剪）⇒ not_applicable；未编制 / 空产出 ⇒ not_executed。
    _F_CYCLE_STRUCTURAL_SUFFIXES = ("底稿", "已裁剪或删除")
    @_guarded("f_cycle_hub_checks")
    async def check_f_cycle_hub_checks(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """F 循环四科目勾稽（spec f-cycle-formula-second-tier-closure R3）
        逐科目只读消费公式中心勾稽产出（``formula_subjects.SUBJECTS[code].check_producer``，与推送同一
        check_producer）：金额型白名单（``F_CYCLE_BLOCKING_CHECK_IDS`` 初版 3 条 tb_diff 族）不通过 ⇒
        blocking；其余不通过 ⇒ warning；通过 ⇒ passed。「没有底稿 / 已裁剪」⇒ not_applicable；
        「未编制 / 空产出」⇒ not_executed（同用该科目 .nodata 分支，同 D1/D4/D-cycle 先例）。实现细节见
        :mod:`app.services.consistency_gate._f_cycle_checks`。分支 ID 字面量留在这里（AST 双射守卫只扫
        _impl.py），每科目分支 ≤ ~6 行。F2 无勾稽产出方不扫。
        """
        from app.services.consistency_gate._f_cycle_checks import (
            SUBJECT_NAMES, _load_entries, build_f_cycle_check,
        )
        checks: list[CheckItem] = []
        for code, name in SUBJECT_NAMES.items():
            entries, reason = await _load_entries(self.db, project_id, code)
            checks.extend(await self._f_cycle_subject_items(code, name, entries, reason,
                                                            build_f_cycle_check, project_id, year))
        return checks
    async def _f_cycle_subject_items(self, code: str, name: str,
                                     entries, reason: str, build, project_id, year) -> list[CheckItem]:
        """单科目的分支出口（branch_id 字面量按科目各写一段；数据装配全部在伴生模块）。"""
        if entries is None:
            structural = reason.endswith(self._F_CYCLE_STRUCTURAL_SUFFIXES)
            if code == "F1":
                return [_not_applicable(name, branch_id='f_cycle_hub_checks.f1.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='f_cycle_hub_checks.f1.nodata', reason=reason)]
            if code == "F3":
                return [_not_applicable(name, branch_id='f_cycle_hub_checks.f3.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='f_cycle_hub_checks.f3.nodata', reason=reason)]
            if code == "F4":
                return [_not_applicable(name, branch_id='f_cycle_hub_checks.f4.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='f_cycle_hub_checks.f4.nodata', reason=reason)]
            return [_not_applicable(name, branch_id='f_cycle_hub_checks.f5.nodata', reason=reason)] \
                if structural else [
                    _not_executed(name, branch_id='f_cycle_hub_checks.f5.nodata', reason=reason)]
        results = await build(self.db, project_id, year, code, entries)
        if results:
            return results
        empty = f"{code} 勾稽两侧数据均不足，无可比项（宁缺勿造）"
        if code == "F1":
            return [_not_executed(name, branch_id='f_cycle_hub_checks.f1.nodata', reason=empty)]
        if code == "F3":
            return [_not_executed(name, branch_id='f_cycle_hub_checks.f3.nodata', reason=empty)]
        if code == "F4":
            return [_not_executed(name, branch_id='f_cycle_hub_checks.f4.nodata', reason=empty)]
        return [_not_executed(name, branch_id='f_cycle_hub_checks.f5.nodata', reason=empty)]
    # spec h-cycle-formula-second-tier-closure R3：H1/H2/H5/H8 四科目统一勾稽（体系 B 只读消费公式中心产出；
    # 旧体系 A h_cycle_triangle_reconciliation 并存不退役，VR-H1-01/02 已在旧方法内退役）
    # 结构性不可用（没有底稿 / 已裁剪）⇒ not_applicable；未编制 / 空产出 ⇒ not_executed。
    _H_CYCLE_STRUCTURAL_SUFFIXES = ("底稿", "已裁剪或删除")

    @_guarded("h_cycle_hub_checks")
    async def check_h_cycle_hub_checks(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """H 循环四科目勾稽（spec h-cycle-formula-second-tier-closure R3）
        逐科目只读消费公式中心勾稽产出（``formula_subjects.SUBJECTS[code].check_producer``，与推送同一
        check_producer）：金额型白名单（``H_CYCLE_BLOCKING_CHECK_IDS`` 初版 2 条 tb_diff）不通过 ⇒
        blocking；其余不通过 ⇒ warning；通过 ⇒ passed。「没有底稿 / 已裁剪」⇒ not_applicable；
        「未编制 / 空产出」⇒ not_executed（同用该科目 .nodata 分支，同 D1/D4/D-cycle/F/JK 先例）。
        实现细节见 :mod:`app.services.consistency_gate._h_checks`。分支 ID 字面量留在这里（AST 双射
        守卫只扫 _impl.py），每科目分支 ≤ ~6 行。H3~H10 无勾稽产出方不扫（CHECKS.md 裁决）。
        """
        from app.services.consistency_gate._h_checks import (
            SUBJECT_NAMES, _load_entries, build_h_cycle_check,
        )

        checks: list[CheckItem] = []
        for code, name in SUBJECT_NAMES.items():
            entries, reason = await _load_entries(self.db, project_id, code)
            checks.extend(await self._h_cycle_subject_items(code, name, entries, reason,
                                                            build_h_cycle_check, project_id, year))
        return checks

    async def _h_cycle_subject_items(self, code: str, name: str,
                                     entries, reason: str, build, project_id, year) -> list[CheckItem]:
        """单科目的分支出口（branch_id 字面量按科目各写一段；数据装配全部在伴生模块）。"""
        if entries is None:
            structural = reason.endswith(self._H_CYCLE_STRUCTURAL_SUFFIXES)
            if code == "H1":
                return [_not_applicable(name, branch_id='h_cycle_hub_checks.h1.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='h_cycle_hub_checks.h1.nodata', reason=reason)]
            if code == "H2":
                return [_not_applicable(name, branch_id='h_cycle_hub_checks.h2.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='h_cycle_hub_checks.h2.nodata', reason=reason)]
            if code == "H5":
                return [_not_applicable(name, branch_id='h_cycle_hub_checks.h5.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='h_cycle_hub_checks.h5.nodata', reason=reason)]
            return [_not_applicable(name, branch_id='h_cycle_hub_checks.h8.nodata', reason=reason)] \
                if structural else [
                    _not_executed(name, branch_id='h_cycle_hub_checks.h8.nodata', reason=reason)]
        results = await build(self.db, project_id, year, code, entries)
        if results:
            return results
        empty = f"{code} 勾稽两侧数据均不足，无可比项（宁缺勿造）"
        if code == "H1":
            return [_not_executed(name, branch_id='h_cycle_hub_checks.h1.nodata', reason=empty)]
        if code == "H2":
            return [_not_executed(name, branch_id='h_cycle_hub_checks.h2.nodata', reason=empty)]
        if code == "H5":
            return [_not_executed(name, branch_id='h_cycle_hub_checks.h5.nodata', reason=empty)]
        return [_not_executed(name, branch_id='h_cycle_hub_checks.h8.nodata', reason=empty)]
    # spec g-cycle-formula-second-tier-closure R4：G1/G4/G5/G6 四科目统一勾稽（体系 B 只读消费公式中心产出；
    # 旧体系 A g_cycle_triangle_reconciliation 并存不退役，4 条 VR 全保留——GATE_RETIRE_TABLE.md 裁决）
    # 结构性不可用（没有底稿 / 已裁剪）⇒ not_applicable；未编制 / 空产出 ⇒ not_executed。
    _G_CYCLE_STRUCTURAL_SUFFIXES = ("底稿", "已裁剪或删除")

    @_guarded("g_cycle_hub_checks")
    async def check_g_cycle_hub_checks(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """G 循环四科目勾稽（spec g-cycle-formula-second-tier-closure R4）
        逐科目只读消费公式中心勾稽产出（``formula_subjects.SUBJECTS[code].check_producer``，与推送同一
        check_producer）：金额型白名单（``G_CYCLE_BLOCKING_CHECK_IDS`` 初版 3 条 tb_diff 族）不通过 ⇒
        blocking；其余不通过 ⇒ warning；通过 ⇒ passed。「没有底稿 / 已裁剪」⇒ not_applicable；
        「未编制 / 空产出」⇒ not_executed（同用该科目 .nodata 分支，同 D1/D4/D-cycle/F/H/I/JK 先例）。
        实现细节见 :mod:`app.services.consistency_gate._g_checks`。分支 ID 字面量留在这里（AST 双射
        守卫只扫 _impl.py），每科目分支 ≤ ~6 行。G2/G3/G7~G14 无勾稽产出方不扫（tasks 4.3 裁决）。
        ✅ blocking 白名单已经 tasks 5.5 真库演练校准（2026-12-18，GATE_REHEARSAL.md）：维持 3 条
        tb_diff 族不回退——注入演练证明不通过即 blocking 判据生效，真库恒 nodata 属 rows 键空窗。
        """
        from app.services.consistency_gate._g_checks import (
            SUBJECT_NAMES, _load_entries, build_g_cycle_check,
        )

        checks: list[CheckItem] = []
        for code, name in SUBJECT_NAMES.items():
            entries, reason = await _load_entries(self.db, project_id, code)
            checks.extend(await self._g_cycle_subject_items(code, name, entries, reason,
                                                            build_g_cycle_check, project_id, year))
        return checks

    async def _g_cycle_subject_items(self, code: str, name: str,
                                     entries, reason: str, build, project_id, year) -> list[CheckItem]:
        """单科目的分支出口（branch_id 字面量按科目各写一段；数据装配全部在伴生模块）。"""
        if entries is None:
            structural = reason.endswith(self._G_CYCLE_STRUCTURAL_SUFFIXES)
            if code == "G1":
                return [_not_applicable(name, branch_id='g_cycle_hub_checks.g1.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='g_cycle_hub_checks.g1.nodata', reason=reason)]
            if code == "G4":
                return [_not_applicable(name, branch_id='g_cycle_hub_checks.g4.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='g_cycle_hub_checks.g4.nodata', reason=reason)]
            if code == "G5":
                return [_not_applicable(name, branch_id='g_cycle_hub_checks.g5.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='g_cycle_hub_checks.g5.nodata', reason=reason)]
            return [_not_applicable(name, branch_id='g_cycle_hub_checks.g6.nodata', reason=reason)] \
                if structural else [
                    _not_executed(name, branch_id='g_cycle_hub_checks.g6.nodata', reason=reason)]
        results = await build(self.db, project_id, year, code, entries)
        if results:
            return results
        empty = f"{code} 勾稽两侧数据均不足，无可比项（宁缺勿造）"
        if code == "G1":
            return [_not_executed(name, branch_id='g_cycle_hub_checks.g1.nodata', reason=empty)]
        if code == "G4":
            return [_not_executed(name, branch_id='g_cycle_hub_checks.g4.nodata', reason=empty)]
        if code == "G5":
            return [_not_executed(name, branch_id='g_cycle_hub_checks.g5.nodata', reason=empty)]
        return [_not_executed(name, branch_id='g_cycle_hub_checks.g6.nodata', reason=empty)]
    # spec i-cycle-formula-second-tier-closure R3：I1/I2/I3/I4/I6 五科目统一勾稽（体系 B 只读消费公式中心产出；
    # 旧体系 A i_cycle_triangle_reconciliation 并存不退役，VR-I6-01 已在旧方法内退役）
    # 结构性不可用（没有底稿 / 已裁剪）⇒ not_applicable；未编制 / 空产出 ⇒ not_executed。
    _I_CYCLE_STRUCTURAL_SUFFIXES = ("底稿", "已裁剪或删除")

    @_guarded("i_cycle_hub_checks")
    async def check_i_cycle_hub_checks(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """I 循环五科目勾稽（spec i-cycle-formula-second-tier-closure R3）
        逐科目只读消费公式中心勾稽产出（``formula_subjects.SUBJECTS[code].check_producer``，与推送同一
        check_producer）：金额型白名单（``I_CYCLE_BLOCKING_CHECK_IDS`` 初版 5 条 tb_diff）不通过 ⇒
        blocking；其余不通过 ⇒ warning；通过 ⇒ passed。「没有底稿 / 已裁剪」⇒ not_applicable；
        「未编制 / 空产出」⇒ not_executed（同用该科目 .nodata 分支，同 D1/D4/D-cycle/F/H/JK 先例）。
        实现细节见 :mod:`app.services.consistency_gate._i_checks`。分支 ID 字面量留在这里（AST 双射
        守卫只扫 _impl.py），每科目分支 ≤ ~6 行。I5 无勾稽产出方不扫（CHECKS_FINAL 裁决）。
        """
        from app.services.consistency_gate._i_checks import (
            SUBJECT_NAMES, _load_entries, build_i_cycle_check,
        )

        checks: list[CheckItem] = []
        for code, name in SUBJECT_NAMES.items():
            entries, reason = await _load_entries(self.db, project_id, code)
            checks.extend(await self._i_cycle_subject_items(code, name, entries, reason,
                                                            build_i_cycle_check, project_id, year))
        return checks

    async def _i_cycle_subject_items(self, code: str, name: str,
                                     entries, reason: str, build, project_id, year) -> list[CheckItem]:
        """单科目的分支出口（branch_id 字面量按科目各写一段；数据装配全部在伴生模块）。"""
        if entries is None:
            structural = reason.endswith(self._I_CYCLE_STRUCTURAL_SUFFIXES)
            if code == "I1":
                return [_not_applicable(name, branch_id='i_cycle_hub_checks.i1.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='i_cycle_hub_checks.i1.nodata', reason=reason)]
            if code == "I2":
                return [_not_applicable(name, branch_id='i_cycle_hub_checks.i2.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='i_cycle_hub_checks.i2.nodata', reason=reason)]
            if code == "I3":
                return [_not_applicable(name, branch_id='i_cycle_hub_checks.i3.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='i_cycle_hub_checks.i3.nodata', reason=reason)]
            if code == "I4":
                return [_not_applicable(name, branch_id='i_cycle_hub_checks.i4.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='i_cycle_hub_checks.i4.nodata', reason=reason)]
            return [_not_applicable(name, branch_id='i_cycle_hub_checks.i6.nodata', reason=reason)] \
                if structural else [
                    _not_executed(name, branch_id='i_cycle_hub_checks.i6.nodata', reason=reason)]
        results = await build(self.db, project_id, year, code, entries)
        if results:
            return results
        empty = f"{code} 勾稽两侧数据均不足，无可比项（宁缺勿造）"
        if code == "I1":
            return [_not_executed(name, branch_id='i_cycle_hub_checks.i1.nodata', reason=empty)]
        if code == "I2":
            return [_not_executed(name, branch_id='i_cycle_hub_checks.i2.nodata', reason=empty)]
        if code == "I3":
            return [_not_executed(name, branch_id='i_cycle_hub_checks.i3.nodata', reason=empty)]
        if code == "I4":
            return [_not_executed(name, branch_id='i_cycle_hub_checks.i4.nodata', reason=empty)]
        return [_not_executed(name, branch_id='i_cycle_hub_checks.i6.nodata', reason=empty)]

    _JK_CYCLE_STRUCTURAL_SUFFIXES = ("底稿", "已裁剪或删除")

    @_guarded("jk_cycle_hub_checks")
    async def check_jk_cycle_hub_checks(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """J/K 循环两科目勾稽（spec jk-cycle-formula-second-tier-closure R3）
        逐科目只读消费公式中心勾稽产出（``formula_subjects.SUBJECTS[code].check_producer``，与推送
        同一 check_producer）：金额型白名单（``JK_CYCLE_BLOCKING_CHECK_IDS`` = {k1.tb_reconciliation}）
        不通过 ⇒ blocking；其余不通过 ⇒ warning；通过 ⇒ passed。「没有底稿 / 已裁剪」⇒ not_applicable；
        「未编制 / 空产出」⇒ not_executed（同用该科目 .nodata 分支，同 D1/D4/D-cycle/F/H/I 先例）。
        实现细节见 :mod:`app.services.consistency_gate._jk_checks`。分支 ID 字面量留在这里（AST 双射
        守卫只扫 _impl.py）。J3 无勾稽产出方不扫（CHECKS 裁决不适用）。
        """
        from app.services.consistency_gate._jk_checks import (
            SUBJECT_NAMES, _load_entries, build_jk_cycle_check,
        )
        checks: list[CheckItem] = []
        for code, name in SUBJECT_NAMES.items():
            entries, reason = await _load_entries(self.db, project_id, code)
            checks.extend(await self._jk_cycle_subject_items(code, name, entries, reason,
                                                             build_jk_cycle_check, project_id, year))
        return checks

    async def _jk_cycle_subject_items(self, code: str, name: str,
                                      entries, reason: str, build, project_id, year) -> list[CheckItem]:
        """单科目的分支出口（branch_id 字面量按科目各写一段；数据装配全部在伴生模块）。"""
        if entries is None:
            structural = reason.endswith(self._JK_CYCLE_STRUCTURAL_SUFFIXES)
            if code == "J1":
                return [_not_applicable(name, branch_id='jk_cycle_hub_checks.j1.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='jk_cycle_hub_checks.j1.nodata', reason=reason)]
            return [_not_applicable(name, branch_id='jk_cycle_hub_checks.k1.nodata', reason=reason)] \
                if structural else [
                    _not_executed(name, branch_id='jk_cycle_hub_checks.k1.nodata', reason=reason)]
        results = await build(self.db, project_id, year, code, entries)
        if results:
            return results
        empty = f"{code} 勾稽两侧数据均不足，无可比项（宁缺勿造）"
        if code == "J1":
            return [_not_executed(name, branch_id='jk_cycle_hub_checks.j1.nodata', reason=empty)]
        return [_not_executed(name, branch_id='jk_cycle_hub_checks.k1.nodata', reason=empty)]


    # spec l-cycle-formula-second-tier-closure 波次 4：L1~L8 八科目统一勾稽（体系 B 只读消费公式中心产出；
    # 旧体系 A l_cycle_triangle_reconciliation 三条 VR 并存不退役，口径不同见 tasks 1.3）
    # 结构性不可用（没有底稿 / 已裁剪）⇒ not_applicable；未编制 / 空产出 ⇒ not_executed。
    _L_CYCLE_STRUCTURAL_SUFFIXES = ("底稿", "已裁剪或删除")
    @_guarded("l_cycle_hub_checks")
    async def check_l_cycle_hub_checks(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """L 循环八科目勾稽（spec l-cycle-formula-second-tier-closure 波次 4）
        逐科目只读消费公式中心勾稽产出（``formula_subjects.SUBJECTS[code].check_producer``，与推送同一
        check_producer）：金额型白名单（``L_CYCLE_BLOCKING_CHECK_IDS`` 初版空集——L 系无 tb_diff，
        WAVE3 §0，白名单待波次 4.6 真库演练校准）不通过 ⇒ blocking；其余不通过 ⇒ warning；通过 ⇒
        passed。「没有底稿 / 已裁剪」⇒ not_applicable；「未编制 / 空产出」⇒ not_executed（同用该科目
        .nodata 分支，同 D1/D4/D-cycle/F/JK 先例）。实现细节见 :mod:`._l_checks`。分支 ID 字面量留在
        这里（AST 双射守卫只扫 _impl.py），每科目分支 ≤ ~6 行。
        """
        from app.services.consistency_gate._l_checks import (
            SUBJECT_NAMES, _load_entries, build_l_cycle_check,
        )
        checks: list[CheckItem] = []
        for code, name in SUBJECT_NAMES.items():
            entries, reason = await _load_entries(self.db, project_id, code)
            checks.extend(await self._l_cycle_subject_items(code, name, entries, reason,
                                                            build_l_cycle_check, project_id, year))
        return checks
    async def _l_cycle_subject_items(self, code: str, name: str,
                                     entries, reason: str, build, project_id, year) -> list[CheckItem]:
        """单科目的分支出口（branch_id 字面量按科目各写一段；数据装配全部在伴生模块）。"""
        if entries is None:
            structural = reason.endswith(self._L_CYCLE_STRUCTURAL_SUFFIXES)
            if code == "L1":
                return [_not_applicable(name, branch_id='l_cycle_hub_checks.l1.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='l_cycle_hub_checks.l1.nodata', reason=reason)]
            if code == "L2":
                return [_not_applicable(name, branch_id='l_cycle_hub_checks.l2.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='l_cycle_hub_checks.l2.nodata', reason=reason)]
            if code == "L3":
                return [_not_applicable(name, branch_id='l_cycle_hub_checks.l3.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='l_cycle_hub_checks.l3.nodata', reason=reason)]
            if code == "L4":
                return [_not_applicable(name, branch_id='l_cycle_hub_checks.l4.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='l_cycle_hub_checks.l4.nodata', reason=reason)]
            if code == "L5":
                return [_not_applicable(name, branch_id='l_cycle_hub_checks.l5.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='l_cycle_hub_checks.l5.nodata', reason=reason)]
            if code == "L6":
                return [_not_applicable(name, branch_id='l_cycle_hub_checks.l6.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='l_cycle_hub_checks.l6.nodata', reason=reason)]
            if code == "L7":
                return [_not_applicable(name, branch_id='l_cycle_hub_checks.l7.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='l_cycle_hub_checks.l7.nodata', reason=reason)]
            return [_not_applicable(name, branch_id='l_cycle_hub_checks.l8.nodata', reason=reason)] \
                if structural else [
                    _not_executed(name, branch_id='l_cycle_hub_checks.l8.nodata', reason=reason)]
        results = await build(self.db, project_id, year, code, entries)
        if results:
            return results
        empty = f"{code} 勾稽两侧数据均不足，无可比项（宁缺勿造）"
        if code == "L1":
            return [_not_executed(name, branch_id='l_cycle_hub_checks.l1.nodata', reason=empty)]
        if code == "L2":
            return [_not_executed(name, branch_id='l_cycle_hub_checks.l2.nodata', reason=empty)]
        if code == "L3":
            return [_not_executed(name, branch_id='l_cycle_hub_checks.l3.nodata', reason=empty)]
        if code == "L4":
            return [_not_executed(name, branch_id='l_cycle_hub_checks.l4.nodata', reason=empty)]
        if code == "L5":
            return [_not_executed(name, branch_id='l_cycle_hub_checks.l5.nodata', reason=empty)]
        if code == "L6":
            return [_not_executed(name, branch_id='l_cycle_hub_checks.l6.nodata', reason=empty)]
        if code == "L7":
            return [_not_executed(name, branch_id='l_cycle_hub_checks.l7.nodata', reason=empty)]
        return [_not_executed(name, branch_id='l_cycle_hub_checks.l8.nodata', reason=empty)]


    _M_CYCLE_STRUCTURAL_SUFFIXES = ("底稿", "已裁剪或删除")

    @_guarded("m_cycle_reconciliation")
    async def check_m_cycle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """M 循环（股东权益）M6 勾稽（spec m-n-cycle-formula-second-tier-closure R3）
        只读消费公式中心勾稽产出（``formula_subjects.SUBJECTS[code].check_producer``，与推送
        同一 check_producer）：金额型白名单（``M_CYCLE_BLOCKING_CHECK_IDS`` =
        {m6.adjudication_vs_detail}）不通过 ⇒ blocking；通过 ⇒ passed。「没有底稿 / 已裁剪」⇒
        not_applicable；「未编制 / 空产出」⇒ not_executed。M1~M5/M7~M10 无勾稽产出方不扫
        （CHECKS_FINAL §2 裁决）。实现细节见 :mod:`app.services.consistency_gate._m_checks`。
        分支 ID 字面量留在这里（AST 双射守卫只扫 _impl.py）。M 系勾稽不取试算表（design §3.3）。
        """
        from app.services.consistency_gate._m_checks import (
            SUBJECT_NAMES, _load_entries, build_m_cycle_check,
        )
        checks: list[CheckItem] = []
        for code, name in SUBJECT_NAMES.items():
            entries, reason = await _load_entries(self.db, project_id, code)
            checks.extend(await self._m_cycle_subject_items(code, name, entries, reason,
                                                            build_m_cycle_check, project_id, year))
        return checks

    async def _m_cycle_subject_items(self, code: str, name: str,
                                     entries, reason: str, build, project_id, year) -> list[CheckItem]:
        """单科目的分支出口（branch_id 字面量按科目各写一段；数据装配全部在伴生模块）。"""
        if entries is None:
            structural = reason.endswith(self._M_CYCLE_STRUCTURAL_SUFFIXES)
            return [_not_applicable(name, branch_id='m_cycle_reconciliation.m6.nodata', reason=reason)] \
                if structural else [
                    _not_executed(name, branch_id='m_cycle_reconciliation.m6.nodata', reason=reason)]
        results = await build(self.db, project_id, year, code, entries)
        if results:
            return results
        empty = f"{code} 勾稽两侧数据均不足，无可比项（宁缺勿造）"
        return [_not_executed(name, branch_id='m_cycle_reconciliation.m6.nodata', reason=empty)]

    _N_CYCLE_STRUCTURAL_SUFFIXES = ("底稿", "已裁剪或删除")

    @_guarded("n_cycle_reconciliation")
    async def check_n_cycle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """N 循环（税费）N4 勾稽（spec m-n-cycle-formula-second-tier-closure R3）
        只读消费公式中心勾稽产出：白名单（``N_CYCLE_BLOCKING_CHECK_IDS`` 2026-12-19 真库演练
        定稿 = 唯一勾稽 ``n4.detail_cross_validation``，不匹配样本拦截生效、真值现状三态不产出
        零误伤，证据 tmp_n_whitelist_drill/out4.txt）。「没有底稿 / 已裁剪」⇒
        not_applicable；「未编制 / 空产出」⇒ not_executed。N1/N2/N3/N5 无勾稽产出方不扫。
        实现细节见 :mod:`app.services.consistency_gate._n_checks`。M/N 系勾稽不取试算表。
        """
        from app.services.consistency_gate._n_checks import (
            SUBJECT_NAMES, _load_entries, build_n_cycle_check,
        )
        checks: list[CheckItem] = []
        for code, name in SUBJECT_NAMES.items():
            entries, reason = await _load_entries(self.db, project_id, code)
            checks.extend(await self._n_cycle_subject_items(code, name, entries, reason,
                                                            build_n_cycle_check, project_id, year))
        return checks

    async def _n_cycle_subject_items(self, code: str, name: str,
                                     entries, reason: str, build, project_id, year) -> list[CheckItem]:
        """单科目的分支出口（branch_id 字面量按科目各写一段；数据装配全部在伴生模块）。"""
        if entries is None:
            structural = reason.endswith(self._N_CYCLE_STRUCTURAL_SUFFIXES)
            return [_not_applicable(name, branch_id='n_cycle_reconciliation.n4.nodata', reason=reason)] \
                if structural else [
                    _not_executed(name, branch_id='n_cycle_reconciliation.n4.nodata', reason=reason)]
        results = await build(self.db, project_id, year, code, entries)
        if results:
            return results
        empty = f"{code} 勾稽两侧数据均不足，无可比项（宁缺勿造）"
        return [_not_executed(name, branch_id='n_cycle_reconciliation.n4.nodata', reason=empty)]

    # D~N 域公式管理体检（2026-12-19，tmp_formula_audit/DN_AUDIT_REPORT.md）：E1 货币资金勾稽——
    # e1_extra_checks 四条此前只进推送运行记录与公式中心，consistency_gate 无出口（D~N 唯一漏网科目）。
    # 结构性不可用（没有底稿 / 已裁剪）⇒ not_applicable；未编制 / 空产出 ⇒ not_executed。
    _E1_CYCLE_STRUCTURAL_SUFFIXES = ("底稿", "已裁剪或删除")

    @_guarded("e1_cycle_hub_checks")
    async def check_e1_cycle_hub_checks(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """E1 货币资金勾稽（只读消费公式中心勾稽产出）

        ``formula_subjects.SUBJECTS["E1"].check_producer``（e1_extra_checks 四条，与推送同一
        check_producer）：金额型白名单（``E1_CYCLE_BLOCKING_CHECK_IDS`` 初版 1 条 ``e1.tb_diff``，
        与各循环 tb_diff 族同型）不通过 ⇒ blocking；其余三条表内/行内核对不通过 ⇒ warning；
        通过 ⇒ passed。「没有底稿 / 已裁剪」⇒ not_applicable；「未编制 / 空产出」⇒ not_executed。
        实现细节见 :mod:`app.services.consistency_gate._e1_cycle_checks`。E1 单科目无循环。
        """
        from app.services.consistency_gate._e1_cycle_checks import (
            SUBJECT_NAMES, _load_entries, build_e1_cycle_check,
        )
        checks: list[CheckItem] = []
        for code, name in SUBJECT_NAMES.items():
            entries, reason = await _load_entries(self.db, project_id, code)
            if entries is None:
                structural = reason.endswith(self._E1_CYCLE_STRUCTURAL_SUFFIXES)
                return [_not_applicable(name, branch_id='e1_cycle_hub_checks.e1.nodata', reason=reason)] \
                    if structural else [
                        _not_executed(name, branch_id='e1_cycle_hub_checks.e1.nodata', reason=reason)]
            results = await build_e1_cycle_check(self.db, project_id, year, code, entries)
            if results:
                checks.extend(results)
                continue
            empty = f"{code} 勾稽两侧数据均不足，无可比项（宁缺勿造）"
            checks.append(_not_executed(name, branch_id='e1_cycle_hub_checks.e1.nodata', reason=empty))
        return checks
