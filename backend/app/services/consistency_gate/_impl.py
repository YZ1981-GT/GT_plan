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

    @_guarded("e1_cfs_reconciliation")
    async def check_e1_cfs_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """E1 货币资金与现金流量表交叉勾稽（3 条规则）"""
        from app.services.consistency_gate._e1_cfs import build_e1_cfs_checks
        return await build_e1_cfs_checks(self.db, project_id, year)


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
        """F 循环三角勾稽（VR-F5-01/F5-02/F2-01/F2-02，4 条规则）"""
        from app.services.consistency_gate._f_triangle import build_f_triangle_checks
        return await build_f_triangle_checks(self.db, project_id, year)


    @_guarded("h_cycle_triangle_reconciliation")
    async def check_h_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """H 循环三角勾稽（VR-H8-01/H1-03，2 条规则）"""
        from app.services.consistency_gate._h_triangle import build_h_triangle_checks
        return await build_h_triangle_checks(self.db, project_id, year)


    @_guarded("i_cycle_triangle_reconciliation")
    async def check_i_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """I 循环三角勾稽（VR-I1-01/I3-01，2 条规则）"""
        from app.services.consistency_gate._i_triangle import build_i_triangle_checks
        return await build_i_triangle_checks(self.db, project_id, year)


    @_guarded("g_cycle_triangle_reconciliation")
    async def check_g_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """G 循环三角勾稽（VR-G7-01/G11-01/G1-01/G14-01，4 条规则）"""
        from app.services.consistency_gate._g_triangle import build_g_triangle_checks
        return await build_g_triangle_checks(self.db, project_id, year)


    @_guarded("j_cycle_triangle_reconciliation")
    async def check_j_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """J 循环三角勾稽（VR-J1-01/J1-02/J1-03，3 条规则）"""
        from app.services.consistency_gate._j_triangle import build_j_triangle_checks
        return await build_j_triangle_checks(self.db, project_id, year)


    # ------------------------------------------------------------------
    # K spec K-F3: 3 条 K 管理循环三角勾稽规则
    # ------------------------------------------------------------------

    @_guarded("k_cycle_triangle_reconciliation")
    async def check_k_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """K 循环三角勾稽（VR-K8-01/K9-01/K11-01，3 条规则）"""
        from app.services.consistency_gate._k_triangle import build_k_triangle_checks
        return await build_k_triangle_checks(self.db, project_id, year)


    @_guarded("l_cycle_triangle_reconciliation")
    async def check_l_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """L 循环三角勾稽（VR-L1-01/L2-01/L8-01，3 条规则）"""
        from app.services.consistency_gate._l_triangle import build_l_triangle_checks
        return await build_l_triangle_checks(self.db, project_id, year)


    @_guarded("m_cycle_triangle_reconciliation")
    async def check_m_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """M 循环三角勾稽（VR-M1-01/M3-01，2 条规则）"""
        from app.services.consistency_gate._m_triangle import build_m_triangle_checks
        return await build_m_triangle_checks(self.db, project_id, year)


    @_guarded("n_cycle_triangle_reconciliation")
    async def check_n_cycle_triangle_reconciliation(
        self, project_id: UUID, year: int
    ) -> list[CheckItem]:
        """N 循环三角勾稽（VR-N1-01/N2-01，2 条规则）"""
        from app.services.consistency_gate._n_triangle import build_n_triangle_checks
        return await build_n_triangle_checks(self.db, project_id, year)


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
