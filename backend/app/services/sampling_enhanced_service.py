"""抽样程序增强服务 — Phase 10 Task 6.1-6.4

截止性测试、账龄分析（FIFO）、月度明细填充、抽样结果与底稿关联。
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_models import TbLedger, TbAuxLedger
from app.services.dataset_query import active_rows_predicate, get_active_filter
from app.services.ledger_sampling_service import (
    LedgerQueryFilters,
    LedgerSamplingService,
)
from app.services.voucher_identity import line_identities

logger = logging.getLogger(__name__)

DEFAULT_CUTOFF_DAYS_BEFORE = 5
DEFAULT_CUTOFF_DAYS_AFTER = 5


@dataclass(frozen=True)
class CutoffWindow:
    period_end: date
    start: date
    end: date


def cutoff_window(
    year: int,
    cutoff_date: str | date | None = None,
    days_before: int = DEFAULT_CUTOFF_DAYS_BEFORE,
    days_after: int = DEFAULT_CUTOFF_DAYS_AFTER,
    window_side: str = "both",
) -> CutoffWindow:
    """按截止性测试既有规则计算期末日前后窗口；``window_side`` 取侧见 ``side_window``（ADR-8）。"""
    from app.services.voucher_sampling_cutoff_params import side_window

    period_end = date(year, 12, 31)
    if cutoff_date:
        try:
            period_end = date.fromisoformat(str(cutoff_date)[:10])
        except (ValueError, TypeError):
            period_end = date(year, 12, 31)
    start, end = side_window(period_end, days_before, days_after, window_side)
    return CutoffWindow(period_end=period_end, start=start, end=end)


class CutoffTestService:
    """截止性测试"""

    async def run_cutoff_test(
        self,
        db: AsyncSession,
        project_id: UUID,
        year: int,
        account_codes: list[str],
        days_before: int = DEFAULT_CUTOFF_DAYS_BEFORE,
        days_after: int = DEFAULT_CUTOFF_DAYS_AFTER,
        amount_threshold: float = 10000,
        cutoff_date: str | None = None,
        *,
        exclude_closing_codes: list[str] | None = None,
        exclusions: Any = None,
        window_side: str = "both",
    ) -> dict[str, Any]:
        """从 tb_ledger 提取截止基准日前后 N 天交易（``window_side`` 取侧见 ``side_window``）。

        - period_end：优先使用显式传入的 ``cutoff_date``（YYYY-MM-DD），
          非法或缺省时回退 ``date(year, 12, 31)``——支持期中/短期/非自然年度项目。
        - 科目匹配：前缀 LIKE（``6601%`` 命中 ``6601.01`` / ``660101`` 等子科目），
          与 ``LedgerSamplingService.build_ledger_query`` 口径一致，不再精确匹配漏子科目。
        - ``exclude_closing_codes``：客户本年利润码，同凭证有这些分录即整张排除（R4.2）；
          ``exclusions``：``collect_exclusions`` 的结果（已抽排除，与截止面板同口径，R4.8）。
        - 每条分录带凭证键与分录指纹（``voucher_key`` / ``line_fp``，回填时随 cutoff-fill 留痕）。
        """
        window = cutoff_window(
            year,
            cutoff_date=cutoff_date,
            days_before=days_before,
            days_after=days_after,
            window_side=window_side,
        )
        period_end = window.period_end
        start_date = window.start
        end_date = window.end

        valid_codes = [c for c in account_codes if c]

        # account_codes 空 → 空集合（不返回全表），保持 P0/Req1.5
        if not valid_codes:
            return {
                "period_end": period_end.isoformat(),
                "window": f"{start_date.isoformat()} ~ {end_date.isoformat()}",
                "threshold": amount_threshold,
                "total_entries": 0,
                "before_cutoff": 0,
                "after_cutoff": 0,
                "entries": [],
                "stats": {
                    "total_count": 0,
                    "debit_total": "0",
                    "credit_total": "0",
                    "amount_total": "0",
                    "truncated": False,
                },
            }

        # 查询构建收敛到 LedgerSamplingService.build_ledger_query 单一真源
        # （日期范围 + 科目前缀匹配 + dataset 安全隔离）。
        # 🔴 阈值口径统一（审计口径决策 2026-07-24）：采用富引擎 GREATEST(debit,credit)>=t，
        # t=0 时含零额凭证（与 cutoff-extract 完全一致）。cutoff-test 与 cutoff-extract
        # 查询语义至此完全对齐，不再有阈值差异（差异矩阵§4）。
        filters = LedgerQueryFilters(
            date_start=start_date,
            date_end=end_date,
            account_codes=valid_codes,
            amount_threshold=Decimal(str(amount_threshold)),
            direction_filter="all",
            exclude_closing_codes=list(exclude_closing_codes or []),
            **(exclusions.filter_kwargs() if exclusions is not None else {}),
        )
        stmt = (
            await LedgerSamplingService.build_ledger_query(db, project_id, year, filters)
        ).order_by(TbLedger.voucher_date, TbLedger.voucher_no)

        # 安全上限：正常截止窗口（±N 天/单科目）行数很小，MAX_ENTRIES 足够；
        # 病态超大总体不无界载入内存。用 limit(CAP+1) 探测溢出——
        # 未溢出时行为与"返回全部"完全一致（零回归），溢出时展示前 CAP 笔 +
        # 全量统计/前后分段走 DB 聚合（准确），truncated=True 透明告知。
        MAX_ENTRIES = 2000
        result = await db.execute(stmt.limit(MAX_ENTRIES + 1))
        fetched = list(result.scalars().all())
        truncated = len(fetched) > MAX_ENTRIES
        rows = fetched[:MAX_ENTRIES]

        entries = []
        rows_debit = Decimal("0")
        rows_credit = Decimal("0")
        rows_amount = Decimal("0")
        for r in rows:
            dr = Decimal(str(r.debit_amount or 0))
            cr = Decimal(str(r.credit_amount or 0))
            rows_debit += dr
            rows_credit += cr
            rows_amount += max(abs(dr), abs(cr))
            entries.append({
                "voucher_no": r.voucher_no,
                "voucher_date": r.voucher_date.isoformat() if r.voucher_date else None,
                "account_code": r.account_code,
                "account_name": r.account_name or "",
                "debit_amount": float(r.debit_amount or 0),
                "credit_amount": float(r.credit_amount or 0),
                "summary": r.summary or "",
                "is_before_cutoff": r.voucher_date <= period_end if r.voucher_date else True,
                "voucher_type": r.voucher_type or "",
                "company_code": r.company_code or "",
                "voucher_key": None,
                "line_fp": None,
            })
        try:  # 与 enrich_voucher_context 同范式：补身份失败不阻断取数（保存点内，失败不污染后续统计查询）
            async with db.begin_nested():
                identities = await line_identities(db, project_id=project_id, year=year, rows=rows, strict=True)
        except Exception as exc:  # noqa: BLE001
            logger.warning("截止测试分录身份补全失败 project=%s err=%s", project_id, exc)
            identities = {}
        for r, entry in zip(rows, entries):
            entry["voucher_key"], entry["line_fp"] = identities.get(str(r.id), (None, None))

        if truncated:
            # 超大总体：全量统计与前后分段计数走 DB 聚合（准确，不受展示截断影响）
            subq = stmt.subquery()
            agg = sa.select(
                sa.func.count(),
                sa.func.coalesce(sa.func.sum(subq.c.debit_amount), 0),
                sa.func.coalesce(sa.func.sum(subq.c.credit_amount), 0),
                sa.func.coalesce(
                    sa.func.sum(
                        sa.func.greatest(
                            sa.func.abs(sa.func.coalesce(subq.c.debit_amount, 0)),
                            sa.func.abs(sa.func.coalesce(subq.c.credit_amount, 0)),
                        )
                    ),
                    0,
                ),
                sa.func.coalesce(
                    sa.func.sum(
                        sa.case((subq.c.voucher_date <= period_end, 1), else_=0)
                    ),
                    0,
                ),
            ).select_from(subq)
            ar = (await db.execute(agg)).one()
            total_count = int(ar[0] or 0)
            debit_total = Decimal(str(ar[1] or 0))
            credit_total = Decimal(str(ar[2] or 0))
            amount_total = Decimal(str(ar[3] or 0))
            before_cnt = int(ar[4] or 0)
            after_cnt = total_count - before_cnt
        else:
            # 未截断：rows 即全量，统计/分段从行计算（与既有行为完全一致）
            total_count = len(entries)
            debit_total = rows_debit
            credit_total = rows_credit
            amount_total = rows_amount
            before_cnt = sum(1 for e in entries if e["is_before_cutoff"])
            after_cnt = total_count - before_cnt

        return {
            "period_end": period_end.isoformat(),
            "window": f"{start_date.isoformat()} ~ {end_date.isoformat()}",
            "threshold": amount_threshold,
            # total_entries=展示条数（截断时=MAX_ENTRIES）；全量口径见 stats.total_count
            "total_entries": len(entries),
            "before_cutoff": before_cnt,
            "after_cutoff": after_cnt,
            "entries": entries,
            # 加性全量统计（Req5.4）：total_count 为 DB 全量口径，truncated 透明告知是否展示截断。
            # 现有调用方（K8/K9/I2/I6）忽略此字段，不影响既有行为。
            "stats": {
                "total_count": total_count,
                "debit_total": str(debit_total),
                "credit_total": str(credit_total),
                "amount_total": str(amount_total),
                "truncated": truncated,
                **(exclusions.to_stats() if exclusions is not None else {}),
                "closing_excluded": await self._closing_excluded(db, project_id, year, filters, total_count),
            },
        }

    @staticmethod
    async def _closing_excluded(db: AsyncSession, project_id: UUID, year: int,
                                filters: LedgerQueryFilters, total_count: int) -> int | None:
        """窗口内被排除的结转凭证笔数（没开排除为 None），口径同 voucher_extract。"""
        if not filters.exclude_closing_codes:
            return None
        plain = await LedgerSamplingService.build_ledger_query(
            db, project_id, year, filters.model_copy(update={"exclude_closing_codes": []}))
        return (await LedgerSamplingService.execute_with_stats(db, plain, 1, 1))[1].total_count - total_count


class AgingAnalysisService:
    """账龄分析 — FIFO 先进先出核销算法"""

    async def analyze_aging(
        self,
        db: AsyncSession,
        project_id: UUID,
        account_code: str,
        aging_brackets: list[dict[str, Any]],
        base_date: str,
        year: int | None = None,
    ) -> dict[str, Any]:
        """FIFO 账龄分析

        aging_brackets: [{"label": "1年以内", "min_days": 0, "max_days": 365}, ...]
        """
        base = date.fromisoformat(base_date)

        # 查询辅助明细账
        if year:
            conditions = [
                await get_active_filter(db, TbAuxLedger.__table__, project_id, year),
                TbAuxLedger.account_code == account_code,
            ]
        else:
            conditions = [
                TbAuxLedger.project_id == project_id,
                TbAuxLedger.account_code == account_code,
                await active_rows_predicate(db, TbAuxLedger.__table__, project_ids=[project_id], year=None),
            ]

        stmt = (
            sa.select(TbAuxLedger)
            .where(*conditions)
            .order_by(TbAuxLedger.aux_code, TbAuxLedger.voucher_date)
        )
        result = await db.execute(stmt)
        rows = result.scalars().all()

        if not rows:
            return {"account_code": account_code, "base_date": base_date, "details": [], "summary": []}

        # 按辅助维度分组
        groups: dict[str, list] = {}
        for r in rows:
            key = r.aux_code or r.aux_name or "未分类"
            groups.setdefault(key, []).append(r)

        details = []
        for aux_key, entries in groups.items():
            aux_name = entries[0].aux_name or aux_key
            aging_result = self._fifo_aging(entries, base, aging_brackets)
            details.append({
                "aux_code": aux_key,
                "aux_name": aux_name,
                "total_balance": aging_result["total"],
                "brackets": aging_result["brackets"],
            })

        # 汇总
        summary = self._summarize_brackets(details, aging_brackets)

        return {
            "account_code": account_code,
            "base_date": base_date,
            "total_aux_count": len(details),
            "details": details,
            "summary": summary,
        }

    def _fifo_aging(
        self,
        entries: list,
        base_date: date,
        brackets: list[dict],
    ) -> dict[str, Any]:
        """FIFO 先进先出核销"""
        # 分离借方（形成应收）和贷方（回款核销）
        debits = []  # (date, amount)
        credits = []  # (date, amount)

        for e in entries:
            d_amt = float(e.debit_amount or 0)
            c_amt = float(e.credit_amount or 0)
            v_date = e.voucher_date
            if not v_date:
                continue
            if d_amt > 0:
                debits.append({"date": v_date, "remaining": d_amt})
            if c_amt > 0:
                credits.append({"date": v_date, "amount": c_amt})

        # 按日期正序排列
        debits.sort(key=lambda x: x["date"])
        credits.sort(key=lambda x: x["date"])

        # 贷方按 FIFO 核销最早的借方
        for credit in credits:
            remaining_credit = credit["amount"]
            for debit in debits:
                if remaining_credit <= 0:
                    break
                if debit["remaining"] <= 0:
                    continue
                offset = min(debit["remaining"], remaining_credit)
                debit["remaining"] -= offset
                remaining_credit -= offset

        # 计算未核销借方的账龄
        bracket_amounts = {b["label"]: 0.0 for b in brackets}
        total = 0.0

        for debit in debits:
            if debit["remaining"] <= 0:
                continue
            days = (base_date - debit["date"]).days
            total += debit["remaining"]
            placed = False
            for b in brackets:
                min_d = b.get("min_days", 0)
                max_d = b.get("max_days")
                if max_d is None:
                    if days >= min_d:
                        bracket_amounts[b["label"]] += debit["remaining"]
                        placed = True
                        break
                elif min_d <= days <= max_d:
                    bracket_amounts[b["label"]] += debit["remaining"]
                    placed = True
                    break
            if not placed and brackets:
                bracket_amounts[brackets[-1]["label"]] += debit["remaining"]

        return {
            "total": round(total, 2),
            "brackets": [
                {"label": b["label"], "amount": round(bracket_amounts[b["label"]], 2)}
                for b in brackets
            ],
        }

    def _summarize_brackets(
        self, details: list[dict], brackets: list[dict]
    ) -> list[dict]:
        """汇总所有辅助维度的账龄"""
        summary = {b["label"]: 0.0 for b in brackets}
        for d in details:
            for b in d["brackets"]:
                summary[b["label"]] = summary.get(b["label"], 0) + b["amount"]
        return [{"label": k, "amount": round(v, 2)} for k, v in summary.items()]


class MonthlyDetailService:
    """月度明细填充"""

    async def generate_monthly_detail(
        self,
        db: AsyncSession,
        project_id: UUID,
        account_code: str,
        year: int,
    ) -> dict[str, Any]:
        """按月汇总 tb_ledger 数据"""
        stmt = (
            sa.select(
                TbLedger.accounting_period,
                sa.func.sum(TbLedger.debit_amount).label("total_debit"),
                sa.func.sum(TbLedger.credit_amount).label("total_credit"),
                sa.func.count().label("entry_count"),
            )
            .where(
                await get_active_filter(db, TbLedger.__table__, project_id, year),
                TbLedger.account_code == account_code,
            )
            .group_by(TbLedger.accounting_period)
            .order_by(TbLedger.accounting_period)
        )
        result = await db.execute(stmt)
        rows = result.fetchall()

        months = []
        cumulative_balance = Decimal(0)
        for r in rows:
            period = r.accounting_period or 0
            debit = float(r.total_debit or 0)
            credit = float(r.total_credit or 0)
            net = debit - credit
            cumulative_balance += Decimal(str(net))
            months.append({
                "period": period,
                "debit_total": round(debit, 2),
                "credit_total": round(credit, 2),
                "net_change": round(net, 2),
                "cumulative": round(float(cumulative_balance), 2),
                "entry_count": r.entry_count,
            })

        return {
            "account_code": account_code,
            "year": year,
            "months": months,
            "total_debit": round(sum(m["debit_total"] for m in months), 2),
            "total_credit": round(sum(m["credit_total"] for m in months), 2),
        }
