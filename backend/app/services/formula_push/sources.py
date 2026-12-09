"""公式推送的公共取数上下文（与 rules.FORMULA_CONTEXTS 一一对应）。

spec: chain-closure-phase2-formula-push-engine · design §四 / ADR-PUSH-001 / ADR-PUSH-002

* ``tb:trial_balance_audited`` —— ``TB(code,'期末余额')`` = ``trial_balance.audited_amount``（试算表
  持久化审定数），``TB(code,'年初余额')`` = ``opening_balance``；均按标准码前缀取科目及其子级、只计叶子行
  （父子并存时父行不计入，ADR-FHIC-03），与报表引擎审定模式（``ReportFormulaParser``）逐值同口径
  （``test_tb_context_matches_report_engine_including_sub_level_codes`` 守卫）。
* ``adj:hall_approved_excluding_workpaper`` —— ``ADJ(code,'aje_net')`` = 调整分录大厅**已批准**、
  且 ``origin≠workpaper`` 的净额（底稿来源分录已由 E1-5 本地调整计入，排除以免重计）；同样按标准码前缀
  归入所给科目，与试算表审定数口径一致。

两者都**不吞异常**：取数失败抛给引擎，整次推送判失败，不拿「查询失败的 0」去覆盖真实值。
"""
from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa

from app.services.formula_engine import FormulaContext
from app.services.tb_leaf_codes import leaf_total, scope_for_year


@dataclass(frozen=True)
class TbAuditedSnapshot:
    """试算表审定口径取数结果。``available=False`` = 本项目该年度试算表尚无任何行。"""

    tb_data: Mapping[str, Mapping[str, Decimal]]
    available: bool
    company_codes: tuple[str, ...] = ()


async def load_tb_audited(db, project_id: UUID, year: int, codes: Collection[str]) -> TbAuditedSnapshot:
    """按标准科目码**前缀**取宽集合、只累加叶子行的 ``audited_amount`` / ``opening_balance``（缺该科目 = 诚实的 0）。

    🔴 必须与报表引擎 ``ReportFormulaParser._resolve_tb`` 同口径（``LIKE 'code%'`` = 科目及其全部子级标准码）：
    「试算平衡表数」核对的是报表货币资金行。精确匹配会整段漏掉映射到子级标准码的科目 —— 真库和平药房_2024
    的 1012 本行为 0、``101202`` / ``101203`` 合计 52,475,713.77（报表计入），审定表会凭空多出这么大的差异数。
    父子并存（医疗器械 2025 的 ``1231`` 与 ``1231-01``~``05``）时前缀全加会把父行算两遍 ⇒ 宽集合内只计叶子，
    父行与叶子合计不符经 ``tb_leaf_codes`` 告警（引擎并入运行结果 ``warnings``，ADR-FHIC-03）。
    """
    from app.models.audit_platform_models import TrialBalance

    wanted = [str(c) for c in codes]
    base = sa.and_(
        TrialBalance.project_id == project_id,
        TrialBalance.year == year,
        TrialBalance.is_deleted == sa.false(),
    )
    company_rows = (await db.execute(
        sa.select(TrialBalance.company_code).where(base).distinct()
    )).scalars().all()
    rows = (await db.execute(
        sa.select(
            TrialBalance.standard_account_code,
            TrialBalance.audited_amount,
            TrialBalance.opening_balance,
        ).where(base, sa.or_(*[TrialBalance.standard_account_code.like(f"{c}%") for c in wanted]))
    )).all() if wanted else []
    scope = scope_for_year(year)
    tb_data: dict[str, dict[str, Decimal]] = {}
    for c in wanted:  # 每个科目各自按前缀取宽集合（与报表引擎逐个 TB() 求值一致）
        wide = [r for r in rows if (r.standard_account_code or "").startswith(c)]
        audited = leaf_total(wide, lambda r: r.audited_amount, column="期末余额", scope=scope)
        opening = leaf_total(wide, lambda r: r.opening_balance, column="年初余额", scope=scope)
        tb_data[c] = {"期末余额": audited, "年初余额": opening, "本期发生额": audited - opening}
    return TbAuditedSnapshot(
        tb_data=tb_data,
        available=bool(company_rows),
        company_codes=tuple(sorted(str(c) for c in company_rows if c is not None)),
    )


@dataclass(frozen=True)
class PriorPlSnapshot:
    """损益类科目的上年发生额。``tb_data`` = 上年试算表审定口径（``本期发生额``）；取不到为 ``None``，``reason`` 写明原因。"""

    tb_data: Mapping[str, Mapping[str, Decimal]] | None
    reason: str = ""


async def load_prior_pl(db, project_id: UUID, year: int, codes: Collection[str]) -> PriorPlSnapshot | None:
    """损益类（标准码 6 开头）附注「上期发生额」的来源：上年试算表审定数，与报表上期、PREV 同一查找口径
    （``prior_year_context.resolve_prior_source``：同项目有上年试算表 → 同项目；否则唯一的上年项目）。

    🔴 不能取本年试算表的 ``opening_balance``：损益类科目年初恒为 0（真库和平药房_2025 的 6 字头年初余额全是 0.00），
    原来这样取，附注上期发生额全部被推成 0（和平 销售费用上期应为 242,169,736.06，报表上期就是这个数）。取不到上年
    数据就不出值（附注保持原值、写明原因），不代入 0。没有损益类科目返回 ``None``。
    spec disclosure-note-template-word-realignment Task 34/35。
    """
    wanted = [str(c) for c in codes if str(c).startswith("6")]
    if not wanted:
        return None
    from app.services.prior_year_context import resolve_prior_source

    src = await resolve_prior_source(db, project_id, year)
    if src.project_id is None:
        return PriorPlSnapshot(None, f"损益类上期发生额取上年试算表：{src.reason}")
    prior = await load_tb_audited(db, src.project_id, src.year, wanted)
    if not prior.available:
        return PriorPlSnapshot(None, f"损益类上期发生额取上年试算表：上年项目没有 {src.year} 年试算表")
    return PriorPlSnapshot(prior.tb_data)


async def load_hall_adjustments(db, project_id: UUID, year: int, codes: Collection[str]) -> dict[str, dict[str, Decimal]]:
    """大厅已批准、非底稿来源的调整净额，按标准码**前缀**归入所给科目（键名沿用 ``adj_net_batch``，禁转换）。

    与 :func:`load_tb_audited` 同口径：记到子级标准码（如 ``101202`` 银行本票存款）的 AJE 进试算表 ``101202``
    行、被报表 ``TB('1012')`` 前缀汇总计入 —— 这里若只取 ``1012`` 本码，E1 审定合计就会漏掉它，与试算平衡表数
    凭空差出该笔调整。过滤与符号归一全部仍由 ``adj_net_batch`` 负责（approved、排除 ``origin=workpaper``）。
    """
    from app.models.audit_platform_models import Adjustment, AdjustmentEntry
    from app.services.adjustment_amount_source import adj_net_batch

    wanted = [str(c) for c in codes]
    if not wanted:
        return {}
    entry_codes = (await db.execute(
        sa.select(AdjustmentEntry.standard_account_code).distinct()
        .join(Adjustment, AdjustmentEntry.adjustment_id == Adjustment.id)
        .where(
            Adjustment.project_id == project_id,
            Adjustment.year == year,
            sa.or_(*[AdjustmentEntry.standard_account_code.like(f"{c}%") for c in wanted]),
        )
    )).scalars().all()
    by_code = await adj_net_batch(
        db,
        project_id=project_id,
        year=year,
        account_codes=sorted({*wanted, *(c for c in entry_codes if c)}),
        include_statuses=None,  # None = DEFAULT_INCLUDE_STATUSES（仅 approved，ADR-ADJ-003）
        exclude_origins=frozenset({"workpaper"}),
    )
    out: dict[str, dict[str, Decimal]] = {}
    for code, values in by_code.items():
        for c in wanted:
            if code.startswith(c):
                bucket = out.setdefault(c, {k: Decimal("0") for k in values})
                for k, v in values.items():
                    bucket[k] = bucket.get(k, Decimal("0")) + v
    return out


_TB_REF = re.compile(r"(?<![A-Za-z_])(SUM_TB|TB)\(\s*'([^']+)'\s*,\s*'([^']+)'\s*\)")


def tb_references(expression: str | None) -> list[tuple[bool, str, str]] | None:
    """公式里的 ``TB('科目','列')`` / ``SUM_TB('起~止','列')`` 引用：``[(是否区间, 科目或区间, 规范列名)]``。

    没有公式返回 ``None``（调用方照旧记全部）；有 ``TB(`` 却一个都解析不出（动态参数等）同样返回 ``None``。
    """
    from app.services.formula_engine import COLUMN_ALIASES

    if not expression:
        return None
    refs = [(m.group(1) == "SUM_TB", m.group(2).strip(), COLUMN_ALIASES.get(m.group(3).strip(), m.group(3).strip()))
            for m in _TB_REF.finditer(expression)
            if not re.search(r"PREV\(\s*$", expression[:m.start()])]  # PREV(TB(…)) 取上年数据，不是本年试算表
    if not refs and "TB(" in expression:
        return None
    return refs


def _referenced(refs: list[tuple[bool, str, str]], code: str, column: str) -> bool:
    from app.services.formula_engine import COLUMN_ALIASES

    canon = COLUMN_ALIASES.get(column, column)
    for is_range, target, col in refs:
        if col != canon:
            continue
        if not is_range and code == target:
            return True
        if is_range and "~" in target:
            start, end = target.split("~", 1)
            if start <= code[:len(start)] <= end:
                return True
    return False


@dataclass
class FormulaSources:
    """一次推送用到的公式上下文素材。"""

    #: context_for / unavailable_reason 共用的试算表口径名集合（新增口径只改这里）
    _TB_CONTEXTS: frozenset[str] = frozenset({"trial_balance_audited", "trial_balance_audited_occurrence"})

    tb: TbAuditedSnapshot | None = None
    hall_adj: dict[str, dict[str, Decimal]] = field(default_factory=dict)

    def context_for(self, context: Mapping[str, str], expression: str | None = None) -> FormulaContext:
        """按规则声明的 context 组装 FormulaContext（未声明的维度不给数据）。

        ``expression`` 给出时来源只记公式真正引用的科目 × 列（原先把预载的每个科目每一列都记成输入，
        期末公式的来源里也列出年初余额、本期发生额）；公式里的引用解析不出来时照旧全部记下。
        """
        tb_data: dict[str, dict[str, Decimal]] = {}
        adj_data: dict[str, dict[str, Decimal]] = {}
        if context.get("tb") in self._TB_CONTEXTS:
            if self.tb is None:
                raise RuntimeError("试算表审定口径未加载")
            tb_data = {k: dict(v) for k, v in self.tb.tb_data.items()}
            from app.services.formula_inputs import emit
            refs = tb_references(expression)
            for code, values in tb_data.items():
                for column, value in values.items():
                    if refs is None or _referenced(refs, code, column):
                        emit("TB", f"{code}|{column}", value, f"trial_balance:{code}")
        if context.get("adj") == "hall_approved_excluding_workpaper":
            adj_data = {k: dict(v) for k, v in self.hall_adj.items()}
            from app.services.formula_inputs import emit
            for code, values in adj_data.items():
                for column, value in values.items():
                    emit("ADJ", f"{code}|{column}", value, f"adjustment:{code}")
        return FormulaContext(tb_data=tb_data, adj_data=adj_data)

    def unavailable_reason(self, context: Mapping[str, str]) -> str | None:
        """规则所需上下文无从取数时的中文原因；None = 可求值。"""
        if context.get("tb") in self._TB_CONTEXTS and (self.tb is None or not self.tb.available):
            return "试算表尚未生成（四表导入并重算试算表后推送）"
        return None
