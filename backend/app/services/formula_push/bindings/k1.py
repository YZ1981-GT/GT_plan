"""K1（其他应收款）公式推送 binding。

K1-2 明细表保存的 JSON 可在同一张 K1 工作纸内聚合到 K1-1 组合行未审数，
再由现有 derived 规则计算审定合计 3 键。明细来源缺失或无法解析时跳过目标，
不把来源缺失误写成 0；K1-2 一户坏账准备都没填（辅助余额导入的占位 0）时坏账准备按试算表 1231-03
未审数列示于账龄组合（``_baddebt_values``）。

审定合计 3 键 = derived（推送引擎计算，前端不保存）。
K1-2 组合原值 / 坏账准备 = editable（明细汇总可跟随，用户手工值保留）。
账龄 / 性质分布仍由前端同步，不由本 binding 推送。

附注推送：``note_rows()`` 期末取审定净值（receivable − baddebt），与试算表对不上时按试算表净值（``k1_note_main``），
从试算表 ``年初余额`` 推期初（同口径净值：其他应收款原值 − 其他应收款坏账准备）；输出单行 label="其他应收款"。

spec: formula-push-all-subjects-rollout · design §八 · 需求 1.1~1.3
spec: formula-push-note-rollout-batch-c · Task 3
"""
from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.services._decimal_helpers import round_cents
from app.services.formula_push.bindings import TargetSkip, WorkpaperTarget, k1_calc
from app.services.formula_push.js_compat import js_number_to_string
from app.services.formula_push.rules import PushRule, workpaper_addr_id
from app.services.formula_push.sources import FormulaSources, load_tb_audited
from app.services.four_table.k_cycle_specs import K_CYCLE_SPECS

WP_CODE = "K1"
#: 其他应收款原值 / 坏账准备的标准码（口径单一来源 k_cycle_specs：1221 / 1231-03）。试算表是正数口径，
#: 坏账准备存正数 ⇒ 净值 = 原值 − 坏账准备（与 D1 / D2 的 ``TB('1121') - TB('1231-01')`` 同口径）。
#: 🔴 原写 ``("1221", "1231")`` 且期初「原值 + 坏账准备」：``1231`` 按前缀把应收票据 / 应收账款的坏账准备（1231-01 /
#: 1231-02）也算进来、还加而不是减 —— 真库重药控股安徽_2025 附注期初推成 166,031,263.81
#: （= 1221 年初 150,302,795.09 + 1231-01~03 年初 15,728,468.72；应为 149,663,565.08）。
#: spec formula-fetch-and-wp-generation-defect-closure R1.4。
K1_GROSS_CODE: str = K_CYCLE_SPECS[WP_CODE].fallback_standard
K1_PROVISION_CODES: tuple[str, ...] = tuple(K_CYCLE_SPECS[WP_CODE].fallback_provision)
K1_ACCOUNT_CODES: tuple[str, ...] = (K1_GROSS_CODE, *K1_PROVISION_CODES)

DERIVATIONS: frozenset[str] = frozenset({
    "k1_audited_total",
    "k1_detail_combo_unadj",
    "k1_detail_combo_baddebt",
    "k1_note_main",
})

#: K1-2 明细表 JSON 保存键（与前端 K1TabDetail.persistRows 同源）
K1_DETAIL_ROWS_ITEM = "K1-2-detail-rows"
#: 前端 K1-1 组合行的固定顺序：单项计提、账龄组合、客户类型组合、其他组合
K1_PORTFOLIO_ROW_KEYS = ("r0", "r1", "r2", "r3")

#: 附注推送行标签（与附注模板 note_template_*「其他应收款」主表行名一致）
_NOTE_LABEL = "其他应收款"


@dataclass(frozen=True)
class _K1DetailAggregation:
    """从 K1-2 明细 JSON 得到的可安全写入组合未审数。"""

    receivable: tuple[float, ...]
    baddebt: tuple[float, ...]
    valid_rows: int
    raw_rows: int
    warning: str | None = None
    #: 任一有效行坏账准备非 0；辅助余额导入的明细坏账一律是占位 0（辅助余额没有坏账维度）
    has_provision: bool = False


def _finite_number(value: Any) -> float | None:
    """与前端 Number(v) + Number.isFinite 同口径；非法字段不进入汇总。"""
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _detail_rows(entries: Mapping[str, Any]) -> _K1DetailAggregation | None:
    """解析 K1-2 明细行；来源缺失/非法时返回 None，禁止把目标刷成零。"""
    raw = entries.get(K1_DETAIL_ROWS_ITEM)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return None
    if isinstance(raw, Mapping):
        raw = raw.get("remark") or raw.get("value")
    if not isinstance(raw, str):
        return _K1DetailAggregation((), (), 0, 0, "K1-2 明细数据不是 JSON 文本，组合未审数未推送")
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, TypeError):
        return _K1DetailAggregation((), (), 0, 0, "K1-2 明细数据 JSON 无法解析，组合未审数未推送")
    if not isinstance(parsed, list):
        return _K1DetailAggregation((), (), 0, 0, "K1-2 明细数据不是数组，组合未审数未推送")

    receivable = [0.0] * len(K1_PORTFOLIO_ROW_KEYS)
    baddebt = [0.0] * len(K1_PORTFOLIO_ROW_KEYS)
    valid_rows = 0
    invalid_rows = 0
    has_provision = False
    for row in parsed:
        if not isinstance(row, Mapping):
            invalid_rows += 1
            continue
        end = _finite_number(row.get("endBalance"))
        provision = _finite_number(row.get("badDebtProvision"))
        stage = _finite_number(row.get("stage"))
        if end is None or provision is None or stage is None:
            invalid_rows += 1
            continue
        # 与前端 classifyK1Portfolio 一致：stage 3 = individual，其余 = aging。
        row_index = 0 if stage == 3 else 1
        receivable[row_index] += end
        baddebt[row_index] += provision
        has_provision = has_provision or provision != 0
        valid_rows += 1

    warning = None
    if invalid_rows:
        warning = f"K1-2 明细有 {invalid_rows} 行字段非法，已跳过；有效行 {valid_rows}/{len(parsed)}"
    if not valid_rows:
        warning = warning or "K1-2 明细没有有效行，组合未审数未推送"
    return _K1DetailAggregation(
        tuple(_round2(v) for v in receivable),
        tuple(_round2(v) for v in baddebt),
        valid_rows,
        len(parsed),
        warning,
        has_provision,
    )


def _baddebt_values(
    aggregation: _K1DetailAggregation, provision_unadjusted: float | None,
) -> tuple[tuple[float, ...], str | None]:
    """K1-1 坏账准备四个组合行的未审数 ``(值, 告警)``（spec trim-review-residual-fixes R2）。

    K1-2 填了任何一户坏账准备 ⇒ 按明细汇总。一户都没填（辅助余额导入的占位 0）且试算表 1231-03 期末未审数非 0
    ⇒ 总额列在账龄组合（与渲染四表预填、D6 按组合评估同口径），其余组合 0；原先把占位 0 推进 K1-1，坏账准备恒 0。
    用未审数不用审定数：K1-1 审定 = 未审 + 调整，按审定数列会把调整再加一次。
    """
    if aggregation.has_provision or not provision_unadjusted:
        return aggregation.baddebt, None
    values = tuple(provision_unadjusted if key == "r1" else 0.0 for key in K1_PORTFOLIO_ROW_KEYS)
    return values, (f"K1：K1-2 明细没填坏账准备，K1-1 坏账准备未审数按试算表 {'/'.join(K1_PROVISION_CODES)} "
                    f"{provision_unadjusted:,.2f} 列示于账龄组合；单项计提等请在 K1-2 逐户填写后重新刷新")


async def _load_provision_unadjusted(db, project_id: UUID, year: int) -> float | None:
    """试算表坏账准备（1231-03）期末未审数的叶子合计，与 ``load_tb_audited`` 同一叶子口径；本年没有这些行返回 None。"""
    import sqlalchemy as sa

    from app.models.audit_platform_models import TrialBalance
    from app.services.tb_leaf_codes import leaf_total, scope_for_year

    rows = (await db.execute(sa.select(TrialBalance.standard_account_code, TrialBalance.unadjusted_amount).where(
        TrialBalance.project_id == project_id, TrialBalance.year == year, TrialBalance.is_deleted == sa.false(),
        sa.or_(*[TrialBalance.standard_account_code.like(f"{c}%") for c in K1_PROVISION_CODES]),
    ))).all()
    if not rows:
        return None
    scope = scope_for_year(year)
    total = sum(
        (leaf_total([r for r in rows if (r.standard_account_code or "").startswith(c)],
                    lambda r: r.unadjusted_amount, column="期末余额", scope=scope)
         for c in K1_PROVISION_CODES),
        Decimal("0"),
    )
    return _round2(float(total))


def _round2(value: float) -> float:
    """前端 ``roundCents``（按分 half-up）。"""
    return round_cents(value)



@dataclass
class K1Sources:
    formula: FormulaSources
    template_type: str | None = None
    warnings: list[str] = field(default_factory=list)
    #: 试算表 1231-03 期末未审数（K1-2 没填坏账准备时 K1-1 坏账准备按它列示）；取不到为 None
    provision_unadjusted: float | None = None


async def _load_template_type(db: Any, project_id: UUID) -> str | None:
    """附注模块渲染用的同一权威（与 TierA / E1 同源，ADR-PUSH-003）。"""
    from app.services.disclosure_engine import DisclosureEngine

    value = await DisclosureEngine(db)._get_active_template_type(project_id)
    return value if isinstance(value, str) and value else None


async def load_k1_sources(db, project_id: UUID, year: int, wp_id: UUID | None) -> K1Sources:
    """取齐 K1 推送所需的全部源数据。"""
    warnings: list[str] = []
    tb = await load_tb_audited(db, project_id, year, K1_ACCOUNT_CODES)
    if len(tb.company_codes) > 1:
        warnings.append(f"试算表含多个公司编码 {list(tb.company_codes)}，按全部合计")
    template_type = await _load_template_type(db, project_id)
    return K1Sources(formula=FormulaSources(tb=tb), template_type=template_type, warnings=warnings,
                     provision_unadjusted=await _load_provision_unadjusted(db, project_id, year))


class K1Binding:
    wp_code = WP_CODE
    account_prefixes = K1_ACCOUNT_CODES
    derivations = DERIVATIONS
    four_table_slots = frozenset()
    tb_columns = frozenset({"期末余额", "年初余额", "本期发生额"})
    paper_codes = (WP_CODE,)

    def __init__(self) -> None:
        # 附注推送用：load_sources 时缓存 TB 数据，note_rows 读取
        self._last_tb_data: Mapping[str, Mapping[str, Decimal]] | None = None
        # 坏账准备兜底用：明细目标与告警的签名不传 sources
        self._last_provision_unadjusted: float | None = None

    async def load_sources(self, db, project_id: UUID, year: int, wp_id: UUID | None) -> K1Sources:
        """取齐 K1 推送所需的全部源数据。"""
        sources = await load_k1_sources(db, project_id, year, wp_id)
        # 缓存 TB 数据供 note_rows 使用（engine 的 note_rows 签名不传 sources）
        tb = sources.formula.tb
        self._last_tb_data = tb.tb_data if tb is not None and tb.available else None
        self._last_provision_unadjusted = sources.provision_unadjusted
        return sources

    def _derive(self, rule: PushRule, entries: Mapping[str, Any]) -> Any:
        name = rule.source.name
        params = rule.source.params_map
        if name == "k1_audited_total":
            kind = params.get("kind")
            if kind == "receivable":
                return k1_calc.audited_receivable(entries)
            if kind == "baddebt":
                return k1_calc.audited_baddebt(entries)
            if kind == "net":
                return k1_calc.audited_net(entries)
            raise ValueError(f"{rule.rule_id}: k1_audited_total 的 kind={kind!r} 不合法")
        if name in {"k1_detail_combo_unadj", "k1_detail_combo_baddebt"}:
            aggregation = _detail_rows(entries)
            if aggregation is None or aggregation.valid_rows == 0:
                raise ValueError(
                    f"{rule.rule_id}: {aggregation.warning if aggregation else 'K1-2 明细来源缺失，组合未审数未推送'}"
                )
            values = (aggregation.receivable if name == "k1_detail_combo_unadj"
                      else _baddebt_values(aggregation, self._last_provision_unadjusted)[0])
            row_key = params.get("row_key")
            if row_key not in K1_PORTFOLIO_ROW_KEYS:
                raise ValueError(f"{rule.rule_id}: K1 组合行 row_key={row_key!r} 不合法")
            return values[K1_PORTFOLIO_ROW_KEYS.index(row_key)]
        raise ValueError(f"{rule.rule_id}: K1 不支持派生 {name!r}")

    def _detail_target(
        self, rule: PushRule, entries: Mapping[str, Any], provision_unadjusted: float | None = None,
    ) -> tuple[list[WorkpaperTarget], list[TargetSkip]]:
        aggregation = _detail_rows(entries)
        addr = workpaper_addr_id(WP_CODE, rule.target.sheet_code, rule.target.item_id)
        if aggregation is None:
            return [], [TargetSkip(rule.rule_id, addr, "K1-2 明细数据缺失，组合未审数保持原值")]
        if aggregation.valid_rows == 0:
            return [], [TargetSkip(rule.rule_id, addr, aggregation.warning or "K1-2 明细没有有效行，组合未审数保持原值")]
        if aggregation.warning:
            return [], [TargetSkip(rule.rule_id, addr, aggregation.warning + "；为避免部分汇总，本次组合未审数保持原值")]
        name = rule.source.name
        values = (aggregation.receivable if name == "k1_detail_combo_unadj"
                  else _baddebt_values(aggregation, provision_unadjusted)[0])
        row_key = rule.source.params_map.get("row_key")
        if row_key not in K1_PORTFOLIO_ROW_KEYS:
            raise ValueError(f"{rule.rule_id}: K1 组合行 row_key={row_key!r} 不合法")
        value = values[K1_PORTFOLIO_ROW_KEYS.index(row_key)]
        return [WorkpaperTarget(
            rule_id=rule.rule_id, policy=rule.policy, addr_id=addr, item_id=rule.target.item_id,
            formula_value=value, current_value=entries.get(rule.target.item_id),
        )], []

    def workpaper_targets(
        self, rule: PushRule, entries: Mapping[str, Any], sources: K1Sources,
        *, paper_code: str | None = None,
    ) -> tuple[list[WorkpaperTarget], list[TargetSkip]]:
        target = rule.target
        if target.domain != "workpaper":
            raise ValueError(f"{rule.rule_id} 不是底稿目标")
        kind = rule.source.kind
        if kind == "formula":
            from app.services.formula_engine import execute

            reason = sources.formula.unavailable_reason(rule.source.context_map)
            if reason:
                return [], [TargetSkip(rule.rule_id, workpaper_addr_id(WP_CODE, target.sheet_code, target.item_id), reason)]
            result = execute(rule.source.expression, sources.formula.context_for(rule.source.context_map, rule.source.expression))
            if not result.ok or result.value is None:
                reason = "；".join(result.errors) or ("公式被拦截" if result.blocked else "公式未返回数值")
                return [], [TargetSkip(rule.rule_id, workpaper_addr_id(WP_CODE, target.sheet_code, target.item_id),
                                       "公式求值失败：" + reason)]
            value: Any = float(result.value)
        elif kind == "derivation":
            if rule.source.name in {"k1_detail_combo_unadj", "k1_detail_combo_baddebt"}:
                return self._detail_target(rule, entries, getattr(sources, "provision_unadjusted", None))
            value = self._derive(rule, entries)
        else:
            raise ValueError(f"{rule.rule_id}: K1 不支持 source.kind={kind}")
        addr = workpaper_addr_id(WP_CODE, target.sheet_code, target.item_id)
        return [WorkpaperTarget(
            rule_id=rule.rule_id, policy=rule.policy, addr_id=addr, item_id=target.item_id,
            formula_value=value, current_value=entries.get(target.item_id),
        )], []

    def apply(self, entries: dict[str, Any], target: WorkpaperTarget, value: Any) -> bool:
        old = entries.get(target.item_id)
        new = "" if value is None else js_number_to_string(float(value))
        entries[target.item_id] = new
        return old != new

    def note_rows(self, entries: Mapping[str, Any], template_type: str, rule: PushRule) -> list[dict]:
        """K1 附注主表推送：单行"其他应收款"。

        期末 = ``k1_note_main.note_ending``：K1-1 审定净值与试算表对得上时取审定净值，对不上按试算表净值；
        期初 = TB ``年初余额``：原值（1221）− 坏账准备（1231-03），试算表口径的上期净值。
        """
        tb_data = self._last_tb_data

        def _tb_net(column: str) -> float:
            assert tb_data is not None
            return _round2(float(tb_data.get(K1_GROSS_CODE, {}).get(column, Decimal("0")))
                           - sum(float(tb_data.get(c, {}).get(column, Decimal("0"))) for c in K1_PROVISION_CODES))

        # ending：K1-1 审定表与试算表对得上 ⇒ 取审定净值；对不上 ⇒ 按试算表净值列示并记原因（与 D2 / D3 / D7 同，
        # spec trim-review-followup-closure R2）；一个条目都没存过 ⇒ 试算表净值；试算表也取不到 ⇒ 未取到，不写 0
        from app.services.formula_hub import k1_note_main

        ending, ending_resolved = k1_note_main.note_ending(entries, tb_data)

        # opening 从 TB 年初余额取（load_sources 时已缓存）
        if tb_data is not None:
            opening = _tb_net("年初余额")
            opening_resolved = True
        else:
            opening = 0.0
            opening_resolved = False

        return [{
            "key": f"{WP_CODE}-note-main",
            "label": _NOTE_LABEL,
            "note_label": _NOTE_LABEL,
            "is_total": False,
            "is_memo": False,
            "ending": ending,
            "opening": opening,
            "ending_resolved": ending_resolved,
            "opening_resolved": opening_resolved,
        }]

    def entry_warnings(self, entries: Mapping[str, Any]) -> list[str]:
        from app.services.formula_hub import k1_note_main

        aggregation = _detail_rows(entries)
        out = [aggregation.warning] if aggregation is not None and aggregation.warning else []
        if aggregation is not None and aggregation.valid_rows and not aggregation.warning:
            fallback = _baddebt_values(aggregation, self._last_provision_unadjusted)[1]
            out += [fallback] if fallback else []
        return out + k1_note_main.warnings(entries, self._last_tb_data)

    def entry_checks(self, entries: Mapping[str, Any]) -> list[dict]:
        """结构化勾稽结果（进运行记录 ``detail.checks``）：按 ``SUBJECTS[wp_code].check_producer`` 产出，每项补 ``wp_code``。

        与 :meth:`..balance_adj.BalanceAdjudicationBinding.entry_checks` 同语义；``tb_rows`` 与本类
        :meth:`note_rows` 的 TB 快照同源（``code_note_rows``，试算表不可用时为 None ⇒ ``k1.tb_reconciliation``
        不产出）。未登记 check_producer 的科目返回空。

        spec jk-cycle-formula-second-tier-closure 波次 3：K1 勾稽（jk_extra_checks 四条）经此产出——
        K1Binding 是独立类不在三族里，缺这个方法 = check_producer 登记了也永无出口（半截工程）。
        """
        from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

        spec = SUBJECTS.get(self.wp_code)
        if spec is None or not spec.check_producer:
            return []
        from app.services.formula_push.bindings.note_direct import code_note_rows

        tb = self._last_tb_data
        tb_rows = None if tb is None else code_note_rows(
            self.wp_code, _account_name(WP_CODE), self.account_prefixes, tb, None)
        return [{**c, "wp_code": self.wp_code} for c in resolve(spec.check_producer)(entries, tb_rows)]


def _account_name(wp_code: str) -> str:
    """从 ``wp_account_mapping.json`` 读科目名（同 balance_adj._load_account_name）。"""
    from app.services.formula_push.bindings.note_direct import _load_wp_mapping

    mapping = _load_wp_mapping()
    item = mapping.get(wp_code)
    return item.get("account_name", wp_code) if item else wp_code
