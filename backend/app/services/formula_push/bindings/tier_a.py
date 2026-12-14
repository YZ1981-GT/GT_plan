"""Tier A 锚点族 binding（单公式审定表核对行）。

18 个底稿编码 / 21 条锚点，全部是 ``TB(...)`` 单值公式、``policy=system``、无派生、无四表叶子。
通过 ``binding_for(code)`` 工厂按科目实例化，注册表写法形如::

    "D1": "app.services.formula_push.bindings.tier_a:binding_for('D1')"

附注推送：``note_rows()`` 从试算表取审定数构建附注行，支持单科目（一行）和多科目（多行 + 合计行）。
损益类科目自动用 ``本期发生额`` 取数。

D1 特殊处理：``note_rows()`` 从 entries 中读 ``D1-cat-rows``（分类明细）和 ``D1-bd-notetype-rows``
（坏账按票据种类）快照，按 slug 聚合后返回六字段行（余额/坏账准备/账面价值 × 期末期初），
与前端 ``buildD1SyncPayload`` 行结构逐标签对拍。

spec: formula-push-all-subjects-rollout · design §九 · 需求 7.2, 7.3
spec: formula-push-note-rollout-batch-c · Task 2
spec: formula-push-note-rollout-batch-e · Task 2 · 需求 E2
"""
from __future__ import annotations

import importlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from functools import lru_cache
from pathlib import Path
from typing import Any
from uuid import UUID

from app.services.formula_push.bindings import TargetSkip, WorkpaperTarget
from app.services.formula_push.js_compat import js_number_to_string
from app.services.formula_push.rules import PushRule, workpaper_addr_id
from app.services.formula_push.sources import FormulaSources, PriorPlSnapshot, load_prior_pl, load_tb_audited

_DATA_DIR = Path(__file__).resolve().parents[4] / "data"
_PRESETS_PATH = _DATA_DIR / "d_cycle_extraction" / "d_cycle_extraction_presets.json"
_WP_MAPPING_PATH = _DATA_DIR / "wp_account_mapping.json"

#: TB() 第二参数（列名）提取正则
_TB_ARG_RE = re.compile(r"TB\(\s*'([^']*)'\s*,\s*'([^']*)'\s*\)")

#: 损益类科目前缀（6 开头）：附注取「本期发生额 / 上期发生额」而非「期末余额 / 年初余额」
_PL_PREFIX = "6"

#: D1 分类快照 item_id（与前端 useD1DetailCategory.ts STORAGE_KEY 一致）
_D1_CAT_ROWS_KEY = "D1-cat-rows"
#: D1 坏账按票据种类快照 item_id（与前端 d1AdjudicationModel.ts D1_BD_NOTETYPE_KEY 一致）；
#: 取数不读它 —— 坏账按票据种类由 D1-4 明细行现算（``linkage_d1.derive_note_type_rows``）
_D1_BD_NOTETYPE_KEY = "D1-bd-notetype-rows"

#: 固定行 rowId → 稳定 slug（与前端 d1CategorySlug 同构）
_D1_FIXED_SLUGS: dict[str, str] = {
    "fixed-bank": "bank",
    "fixed-commercial": "commercial",
}
#: slug → 附注中文行标签（用作 note_label 匹配附注模板行）
_D1_SLUG_LABELS: dict[str, str] = {
    "bank": "银行承兑汇票",
    "commercial": "商业承兑汇票",
}


@dataclass
class TierASources:
    """Tier A binding 的取数结果（只有试算表审定口径）。"""
    formula: FormulaSources
    template_type: str | None = None
    warnings: list[str] = field(default_factory=list)


@lru_cache(maxsize=1)
def _load_presets() -> dict[str, list[dict]]:
    """读取预设库（进程内缓存，按文件内容；不含以 ``_`` 开头的元数据键）。"""
    raw = json.loads(_PRESETS_PATH.read_text(encoding="utf-8"))
    return {k: v for k, v in raw.items() if isinstance(v, list) and not k.startswith("_")}


@lru_cache(maxsize=1)
def _load_wp_mapping() -> dict[str, str]:
    """按 wp_code 加载科目名映射（``account_name``），进程内缓存。"""
    raw = json.loads(_WP_MAPPING_PATH.read_text(encoding="utf-8"))
    return {
        item["wp_code"]: item.get("account_name", "")
        for item in raw.get("mappings", [])
        if item.get("wp_code")
    }


def _extract_account_codes(expression: str) -> tuple[str, ...]:
    """从 ``TB('code','col')`` 表达式提取所有科目码（去重、排序）。"""
    codes = sorted({m.group(1) for m in _TB_ARG_RE.finditer(expression)})
    if not codes:
        raise ValueError(f"表达式 {expression!r} 中未找到 TB() 调用")
    return tuple(codes)


def _presets_for(wp_code: str) -> list[dict]:
    """取指定底稿编码的预设列表；不存在则抛 KeyError。"""
    presets = _load_presets()
    if wp_code not in presets:
        raise KeyError(f"底稿 {wp_code} 在 Tier A 预设库中不存在")
    return presets[wp_code]


def _all_account_codes(wp_code: str) -> tuple[str, ...]:
    """汇总该底稿全部锚点公式里引用的科目码（去重排序）。"""
    codes: set[str] = set()
    for preset in _presets_for(wp_code):
        for m in _TB_ARG_RE.finditer(preset["expression"]):
            codes.add(m.group(1))
    return tuple(sorted(codes))


def _is_pl_code(code: str) -> bool:
    """损益类科目：标准码以 6 开头。"""
    return code.startswith(_PL_PREFIX)


def _safe_json_array(raw: Any) -> list[dict]:
    """安全解析 JSON 数组字符串；非字符串 / 空 / 非数组一律返空列表。"""
    if not isinstance(raw, str) or not raw.strip():
        return []
    try:
        parsed = json.loads(raw)
    except (json.JSONDecodeError, ValueError):
        return []
    if not isinstance(parsed, list):
        return []
    return [item for item in parsed if isinstance(item, dict)]


def _safe_float(val: Any) -> float:
    """安全取数值；非数值型返回 0.0。"""
    if val is None:
        return 0.0
    try:
        return float(val)
    except (TypeError, ValueError):
        return 0.0


def _d1_category_slug(row_id: str, category: str = "") -> str:
    """D1 行 slug 计算，与前端 ``d1CategorySlug`` 同构。

    ``fixed-bank`` → ``bank``、``fixed-commercial`` → ``commercial``、
    ``dynamic-{uuid}`` → ``c-{uuid}``、无 rowId 时按名称关键字兜底。
    """
    rid = (row_id or "").strip()
    if rid in _D1_FIXED_SLUGS:
        return _D1_FIXED_SLUGS[rid]
    if not rid:
        if "银行" in category:
            return "bank"
        if "商业" in category:
            return "commercial"
        return ""
    stripped = re.sub(r"^(dynamic|fixed)-", "", rid)
    safe = re.sub(r"[^A-Za-z0-9_-]", "", stripped)
    return f"c-{safe}" if safe else ""


def _d1_responses(entries: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """推送叠加层 ``{item_id: remark}`` → D1 模型的 responses 形态。"""
    return {k: {"remark": v, "conclusion": None} for k, v in entries.items()}


def _d1_note_rows_from_entries(entries: Mapping[str, Any], variant: str = "soe") -> list[dict]:
    """D1 附注主表六字段行：与披露表主表同一来源（审定表 D1-1 模型 ``readD1AdjudicationTotals`` 的后端移植）。

    原先直接读 D1-2 明细与 D1-4 按票据种类小计，审定表上录的调整（AJE / RJE 人工覆盖）进不了附注，且与离屏同步
    写出的主表不一致（推送拥有格会盖掉同步值）。现在两条路径同读审定表：余额 = 原值审定数、坏账准备 = 坏账审定数、
    账面价值 = 二者之差；审定表没有数时取披露表手工 / 导入的主表。全零行不出（与同步时的「按实际内容出行」一致）。
    """
    from app.services.formula_hub.d1_disclosure_extract import adjudication_totals, provision_gap, summary_rows
    from app.services.formula_inputs import emit

    responses = _d1_responses(entries)
    rows = summary_rows(responses, variant if variant in ("soe", "listed") else "soe")
    if not rows:
        return []
    # 来源：附注每格 ← 审定表同票据种类的期初 / 期末审定（值键见 d1_value_sources.adj_value_key），可逐级追到四表
    from_adjudication = adjudication_totals(responses)["hasData"]
    # 审定表坏账准备与 D1-4 合计对不上（D1-4 有明细行判不出票据种类）：逐种类坏账 / 账面价值不写（宁缺勿造），
    # 合计行直接写 D1-4 合计（= 试算表），附注合计才与报表一致（原先写进逐种类 0、合计按 0 重算，账面价值比报表多出整笔坏账）
    gap = provision_gap(responses) if from_adjudication else None
    fields = ("end_balance", "end_provision", "end_book_value", "prior_balance", "prior_provision", "prior_book_value")
    source = ("endBalance", "endProvision", "endBookValue", "priorBalance", "priorProvision", "priorBookValue")
    result: list[dict] = []
    for r in rows:
        values = {f: round(float(r[s]), 2) for f, s in zip(fields, source)}
        if all(abs(v) < 0.005 for v in values.values()):
            continue
        item: dict[str, Any] = {
            "key": f"D1-note-{r['slug']}", "note_label": r["category"] or _D1_SLUG_LABELS.get(r["slug"], r["slug"]),
            "label": r["slug"], "is_total": False, "is_memo": False,
            # 票据种类随 D1-2 增减（动态行）：附注里没有就补行，合计才对得上试算表
            "dynamic_row": True,
        }
        for f in fields:
            item[f] = values[f]
            item[f"{f}_resolved"] = not (gap and ("provision" in f or "book_value" in f))
            if not item[f"{f}_resolved"]:
                item[f"{f}_reason"] = f"{gap}；本行坏账准备 / 账面价值不写，合计行取 D1-4 合计"
        result.append(item)
        for period, prefix in (("end", "current"), ("prior", "prior")):
            tag = f"#note:{item['note_label']}.{period}"
            if not from_adjudication:
                emit("WP_TABLE", f"披露表主表（手工 / 导入）· {item['note_label']}", values[f"{period}_balance"],
                     f"wp_table:D1-disc-{variant}-top-summary-rows{tag}")
                continue
            for section, part, name in (("gross", "balance", "余额"), ("bd", "provision", "坏账准备")):
                emit("WP_ROW", f"D1-1 审定表 · {item['note_label']} · {name}（{'期末' if period == 'end' else '期初'}审定）",
                     values[f"{period}_{part}"], f"wp-item:D1-adj-rows:{section}-{r['slug']}:{prefix}-aud{tag}")
    if gap and result:
        result.append(_d1_gap_total_row(responses, result))
    return result


def _d1_gap_total_row(responses: Mapping[str, Any], rows: list[dict]) -> dict:
    """坏账对不上时的合计行：余额 = 各种类余额之和，坏账准备 = D1-4 合计（期初 / 期末审定），账面价值 = 二者之差。"""
    from app.services.formula_hub import linkage_d1 as m
    from app.services.formula_hub.d1_disclosure_extract import bad_debt_totals
    from app.services.formula_inputs import emit

    d14 = bad_debt_totals(responses) or {"priorAudited": 0.0, "currentAudited": 0.0}
    total: dict[str, Any] = {"key": "D1-note-total", "note_label": "合计", "label": "合计",
                             "is_total": False, "is_memo": False, "match_total": True}
    for period, col in (("end", "currentAudited"), ("prior", "priorAudited")):
        balance = round(sum(r[f"{period}_balance"] for r in rows), 2)
        provision = round(float(d14[col]), 2)
        for f, v in (("balance", balance), ("provision", provision), ("book_value", round(balance - provision, 2))):
            total[f"{period}_{f}"], total[f"{period}_{f}_resolved"] = v, True
        tag = f"#note:合计.{period}"
        for r in rows:  # 来源：余额 ← 各种类审定表原值；坏账准备 ← D1-4 各明细行
            emit("WP_ROW", f"D1-1 审定表 · {r['note_label']} · 余额", r[f"{period}_balance"],
                 f"wp-item:D1-adj-rows:gross-{r['label']}:{'current' if period == 'end' else 'prior'}-aud{tag}")
        for item in (m.BD_INDIVIDUAL_KEY, m.BD_PORTFOLIO_KEY):
            for raw in m._json_array(responses, item):
                if isinstance(raw, dict) and m._js_str(raw.get("rowId")):
                    emit("WP_ROW", f"D1-4 {m._js_str(raw.get('label')) or '明细行'} · 坏账准备",
                         round(m.bad_debt_row_amounts(raw)[col], 2), f"wp-item:{item}:{m._js_str(raw.get('rowId'))}:row{tag}")
    return total


def _d1_total_from_tb(tb_data: Mapping[str, Mapping[str, Decimal]]) -> list[dict]:
    """D1 无快照时的合计行：余额 = 1121、坏账准备 = 1231-01、账面价值 = 余额 − 坏账准备（期末审定 / 期初年初）。"""
    row: dict[str, Any] = {
        "key": "D1-note-total", "note_label": "合计", "label": "合计",
        "is_total": False, "is_memo": False, "match_total": True,
        "only_when_note_blank": True,  # 附注明细行已有数（前端推过）⇒ 合计按明细重算，不用试算表数（applicable_note_rows）
    }
    from app.services.formula_inputs import emit

    for side, column in (("end", "期末余额"), ("prior", "年初余额")):
        balance, balance_ok = _tb_value(tb_data, "1121", column)
        provision, provision_ok = _tb_value(tb_data, "1231-01", column)
        for code, amount, ok in (("1121", balance, balance_ok), ("1231-01", provision, provision_ok)):
            if ok:  # 来源：底稿没打开过时合计行直接取试算表
                emit("TB", f"{code}|{column}", amount, f"trial_balance:{code}#note:合计.{side}")
        row[f"{side}_balance"], row[f"{side}_balance_resolved"] = balance, balance_ok
        row[f"{side}_provision"], row[f"{side}_provision_resolved"] = provision, provision_ok
        row[f"{side}_book_value"] = round(balance - provision, 2)
        row[f"{side}_book_value_resolved"] = balance_ok
    return [row] if row["end_balance_resolved"] or row["prior_balance_resolved"] else []


def _tb_value(
    tb_data: Mapping[str, Mapping[str, Decimal]], code: str, column: str,
) -> tuple[float, bool]:
    """从 TB 快照取值；返回 ``(value, resolved)``。

    ``resolved=False`` 表示 TB 无该科目行（科目不存在），值为 0。
    """
    bucket = tb_data.get(code)
    if bucket is None:
        return 0.0, False
    raw = bucket.get(column, Decimal("0"))
    return float(raw), True


def _d1_disclosure_target(rule: PushRule, entries: Mapping[str, Any], sources: TierASources,
                          addr: str) -> tuple[list[WorkpaperTarget], list[TargetSkip]]:
    """D1 披露表子表：从 D1 其他底稿取数（``formula_hub.d1_disclosure_extract``）。只写本项目附注模板那一版。"""
    from app.services.formula_hub.d1_disclosure_extract import canonical_current, disclosure_value

    params = rule.source.params_map
    variant, table = str(params.get("variant") or ""), str(params.get("table") or "")
    labels = {"soe": "国企", "listed": "上市"}
    if sources.template_type not in labels:
        return [], [TargetSkip(rule.rule_id, addr, "项目未设置附注模板类型（国企 / 上市），不知道写哪一版披露表")]
    if sources.template_type != variant:
        return [], [TargetSkip(rule.rule_id, addr,
                               f"本项目附注为{labels[sources.template_type]}模板，不写{labels.get(variant, variant)}版披露表")]
    value, reason = disclosure_value(table, _d1_responses(entries), variant)
    if value is None:
        return [], [TargetSkip(rule.rule_id, addr, f"{reason}，披露表保持手工填写")]
    from app.services.formula_hub.d1_disclosure_extract import TABLE_SOURCES, TABLES
    from app.services.formula_inputs import emit

    for item in TABLE_SOURCES.get(table, ()):  # 来源：取自 D1 哪几张底稿表（口径说明见 TABLES），值 = 来源行数
        try:
            parsed = json.loads(entries.get(item) or "null")
        except (TypeError, ValueError):
            parsed = None
        emit("WP_TABLE", f"{item} · {TABLES[table][1]}", len(parsed) if isinstance(parsed, list) else None,
             f"wp_table:{item}")
    return [WorkpaperTarget(
        rule_id=rule.rule_id, policy=rule.policy, addr_id=addr, item_id=rule.target.item_id,
        formula_value=value, current_value=canonical_current(table, entries.get(rule.target.item_id)),
    )], []


class TierAAnchorBinding:
    """Tier A 单公式锚点族 binding：只有 ``source/formula`` 单值目标，无派生、无四表叶子。

    附注推送通过 ``note_rows()`` 从试算表取审定数构建附注行。
    """

    def __init__(self, wp_code: str, account_prefixes: tuple[str, ...], *, derivations: frozenset[str] | None = None) -> None:
        self.wp_code = wp_code
        self.account_prefixes = account_prefixes
        self.derivations: frozenset[str] = derivations or frozenset()
        self.four_table_slots: frozenset[str] = frozenset()
        self.tb_columns: frozenset[str] = frozenset({"期末余额", "年初余额", "本期发生额"})
        self.paper_codes: tuple[str, ...] = (wp_code,)
        # 附注推送用：load_sources 时缓存 TB 数据，note_rows 读取
        self._last_tb_data: Mapping[str, Mapping[str, Decimal]] | None = None
        #: 损益类科目的上年发生额（附注上期列）；没有损益类科目为 None
        self._last_prior_pl: PriorPlSnapshot | None = None
        # 科目名（从 wp_account_mapping 加载，用作附注行 label）
        self._account_name: str = _load_wp_mapping().get(wp_code, wp_code)

    @property
    def tb_load_codes(self) -> tuple[str, ...]:
        """推送实际取试算表的科目：主科目 + 附注另需科目（D4 成本列 6401 / 6402、D6 净额的备抵 1142 / 1231-05）。

        公式规则能引用的科目以此为准（``push_context_errors`` 同读），不是只有 ``account_prefixes``。
        """
        return tuple(dict.fromkeys(self.account_prefixes + _NOTE_EXTRA_CODES.get(self.wp_code, ())))

    async def load_sources(self, db: Any, project_id: UUID, year: int, wp_id: UUID | None) -> TierASources:
        """取齐推送所需的全部源数据（只有试算表审定口径；损益类另取上年试算表作上期）。"""
        warnings: list[str] = []
        codes = self.tb_load_codes
        tb = await load_tb_audited(db, project_id, year, codes)
        if len(tb.company_codes) > 1:
            warnings.append(f"试算表含多个公司编码 {list(tb.company_codes)}，按全部合计")
        # 缓存 TB 数据供 note_rows 使用（engine 的 note_rows 签名不传 sources）
        self._last_tb_data = tb.tb_data if tb.available else None
        self._last_prior_pl = await load_prior_pl(db, project_id, year, codes) if tb.available else None
        # 加载附注模板类型
        template_type = await _load_template_type(db, project_id)
        return TierASources(formula=FormulaSources(tb=tb), template_type=template_type, warnings=warnings)

    def workpaper_targets(
        self, rule: PushRule, entries: Mapping[str, Any], sources: TierASources,
        *, paper_code: str | None = None,
    ) -> tuple[list[WorkpaperTarget], list[TargetSkip]]:
        target = rule.target
        if target.domain != "workpaper":
            raise ValueError(f"{rule.rule_id} 不是底稿目标")
        kind = rule.source.kind
        addr = workpaper_addr_id(self.wp_code, target.sheet_code, target.item_id)
        if kind == "derivation" and self.wp_code == "D1" and rule.source.name == "d1_disclosure":
            return _d1_disclosure_target(rule, entries, sources, addr)
        if kind == "derivation" and self.wp_code == "D6" and rule.source.name == "d6_disclosure":
            from app.services.formula_hub.d6_disclosure_extract import groups_target

            return groups_target(rule, entries, sources.template_type, addr)
        if kind != "formula":
            raise ValueError(f"{rule.rule_id}: Tier A 只支持 formula 来源，收到 {kind!r}")

        reason = sources.formula.unavailable_reason(rule.source.context_map)
        if reason:
            return [], [TargetSkip(rule.rule_id, addr, reason)]

        from app.services.formula_engine import execute
        result = execute(rule.source.expression, sources.formula.context_for(rule.source.context_map, rule.source.expression))
        if not result.ok or result.value is None:
            reason = "；".join(result.errors) or ("公式被拦截" if result.blocked else "公式未返回数值")
            return [], [TargetSkip(rule.rule_id, addr, "公式求值失败：" + reason)]
        value: Any = float(result.value)
        return [WorkpaperTarget(
            rule_id=rule.rule_id, policy=rule.policy, addr_id=addr, item_id=target.item_id,
            formula_value=value, current_value=entries.get(target.item_id),
        )], []

    def apply(self, entries: dict[str, Any], target: WorkpaperTarget, value: Any) -> bool:
        """单值键写入；返回存储值是否改变。"""
        old = entries.get(target.item_id)
        if isinstance(value, str) and self.wp_code == "D6" and target.item_id.startswith("D6-note-"):
            # 期末段与手录上年段同键：按 (组合名, 账龄段) 合并，保留上年列 / rowId，语义没变不写
            from app.services.formula_hub import d6_disclosure_extract as d6x

            merged = d6x.merge_into(old, json.loads(value))
            if d6x.same_after_merge(old, merged):
                return False
            entries[target.item_id] = merged
            return True
        if isinstance(value, str) and target.item_id.startswith("D1-disc-"):
            # 披露表子表（规范 JSON 串 / 数值串）：语义相同不写，避免前端改键序或数值写法被当成改动
            from app.services.formula_hub.d1_disclosure_extract import canonical_current

            table = target.item_id.split("-", 3)[3]
            if canonical_current(table, old) == value:
                return False
            entries[target.item_id] = value
            return True
        new = "" if value is None else js_number_to_string(float(value))
        entries[target.item_id] = new
        return old != new

    def note_rows(self, entries: Mapping[str, Any], template_type: str, rule: PushRule) -> list[dict]:
        """从试算表 / entries 取审定数构建附注行。

        **D1 特殊路径**（rule_id == "D1.note.main"）：
        从 entries 读 ``D1-cat-rows`` + ``D1-bd-notetype-rows`` 快照，按 slug 聚合后返回
        六字段行（end_balance / end_provision / end_book_value / prior_* 各三），
        与前端 ``buildD1SyncPayload`` 行结构逐标签对拍。

        **其他 Tier A 科目**：
        单科目：一行（label=科目名），ending/opening 取自 TB。
        多科目：每个科目一行 + 合计行。
        损益类（科目码 6 开头）：ending 取「本期发生额」，opening 取「上期发生额」。

        返回格式与 E1 的 ``note_rows`` 一致（D1 扩展为六字段 + 对应 ``*_resolved``）。

        spec: formula-push-note-rollout-batch-e · Task 2 · 需求 E2
        """
        # D1 六字段路径：从 entries 读分类 + 坏账快照
        if self.wp_code == "D1" and rule.rule_id == "D1.note.main":
            rows = _d1_note_rows_from_entries(entries, template_type)
            if not rows and self._last_tb_data is not None:
                # 底稿没打开过（没有分类 / 坏账快照）：按票据种类拆不出来，只把试算表审定数写进「合计」行。
                # 原先返回空 ⇒ 附注应收票据恒 0（2026-11-30 浏览器实测 八、4，报表 19,046,910.15）
                return _d1_total_from_tb(self._last_tb_data)
            return rows

        # 其他 Tier A 科目：从 TB 取数（原逻辑）
        tb_data = self._last_tb_data
        if tb_data is None:
            # TB 不可用（未导入四表），返回空让引擎跳过
            return []

        # 损益类（6 开头）期末取「本期发生额」、上期取上年试算表发生额（本年年初余额恒为 0，不能当上期）
        from app.services.formula_push.bindings.note_direct import code_note_rows

        rows = code_note_rows(self.wp_code, self._account_name, self.account_prefixes, tb_data, self._last_prior_pl)
        hub = _HUB_NOTE_MAIN.get(self.wp_code)
        if hub and rule.rule_id == hub[0]:  # 审定表模型完整且与试算表一致时读审定表（§8.8 / d3-d4 §3.3）
            return importlib.import_module(hub[1]).note_rows(entries, rows)
        if self.wp_code == "D4" and rule.rule_id == "D4.note.main":  # 收入 / 成本四列（d3-d4 §4.3）
            from app.services.formula_hub.d4_note_main import note_rows as d4_note_rows

            return d4_note_rows(entries, tb_data, self._last_prior_pl)
        if self.wp_code == "D6" and rule.rule_id == "D6.note.main":  # 账面余额 / 减值准备 / 账面价值六列（d5-d6-d7 §5）
            from app.services.formula_hub.d6_note_main import note_rows as d6_note_rows

            return d6_note_rows(entries, tb_data)
        return rows

    def entry_warnings(self, entries: Mapping[str, Any]) -> list[str]:
        hub = _HUB_NOTE_MAIN.get(self.wp_code)
        if hub:
            from app.services.formula_push.bindings.note_direct import code_note_rows

            tb = self._last_tb_data  # 审定表与试算表对不上也告警（附注主表改跟试算表）
            return importlib.import_module(hub[1]).warnings(entries, None if tb is None else code_note_rows(
                self.wp_code, self._account_name, self.account_prefixes, tb, self._last_prior_pl))
        if self.wp_code == "D4":
            from app.services.formula_hub.d4_note_main import warnings as d4_warnings

            return d4_warnings(entries, self._last_tb_data, self._last_prior_pl)
        if self.wp_code == "D6":
            from app.services.formula_hub.d6_note_main import warnings as d6_warnings

            return d6_warnings(entries, self._last_tb_data)
        if self.wp_code == "D5":
            from app.services.formula_push.bindings.note_direct import code_note_rows
            from app.services.formula_hub import d5_adjudication as d5_model

            # D5 附注主表不推送（note_direct），但审定小计与试算表 1124 对不上时同样要告警
            # （D3/D4 同型；2026-12-12 D5 实测：fill 行使小计 1,423,000 vs TB 500,000 差 923,000 无告警）
            tb = self._last_tb_data
            if tb is None:
                return []
            model = d5_model.totals_from_remarks(entries)
            gap = d5_model.subtotal_tb_gap(
                model, code_note_rows(self.wp_code, self._account_name, self.account_prefixes, tb, self._last_prior_pl))
            return [f"D5：{gap}，请在 D5-2 明细行核对与试算表 1124 的差异"] if gap else []
        if self.wp_code != "D1":
            return []
        from app.services.formula_hub.d1_disclosure_extract import disclosure_warnings, provision_gap

        responses = _d1_responses(entries)
        gap = provision_gap(responses)
        # 审定表 / 附注主表的坏账准备按票据种类取 D1-4「按票据种类小计」（明细行按票据种类求和）；
        # 有明细行没有票据种类时附注主表坏账与试算表对不上
        out = [f"D1：{gap}，附注主表坏账准备按此列示，请在 D1-4 明细行选择票据种类"] if gap else []
        return out + [f"D1：{w}" for w in disclosure_warnings(responses) if w != gap]

    def entry_checks(self, entries: Mapping[str, Any]) -> list[dict[str, Any]]:
        """结构化勾稽结果（进运行记录 ``detail.checks``）：按 ``SUBJECTS[wp_code].check_producer`` 产出，每项补 ``wp_code``。

        未登记勾稽产出的科目返回空；``tb_rows`` 与 :meth:`entry_warnings` 同一取法（试算表不可用时为 None）。
        """
        from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

        spec = SUBJECTS.get(self.wp_code)
        if spec is None or not spec.check_producer:
            return []
        from app.services.formula_push.bindings.note_direct import code_note_rows

        tb = self._last_tb_data
        tb_rows = None if tb is None else code_note_rows(
            self.wp_code, self._account_name, self.account_prefixes, tb, self._last_prior_pl)
        return [{**c, "wp_code": self.wp_code} for c in resolve(spec.check_producer)(entries, tb_rows)]


async def _load_template_type(db: Any, project_id: UUID) -> str | None:
    """附注模块渲染用的同一权威（与 E1 binding 同源，ADR-PUSH-003）。"""
    from app.services.disclosure_engine import DisclosureEngine

    value = await DisclosureEngine(db)._get_active_template_type(project_id)
    return value if isinstance(value, str) and value else None


#: 附注主表要、锚点公式不引用的科目（取试算表时一并取）
_NOTE_EXTRA_CODES: dict[str, tuple[str, ...]] = {"D4": ("6401", "6402"), "D6": ("1142", "1231-05")}

#: 附注主表读公式中枢审定表模型的科目：``{底稿: (规则 id, 取数模块)}``；模块提供 ``note_rows(entries, tb_rows)`` /
#: ``warnings(entries, tb_rows)``（模型不完整或与试算表对不上时改取试算表并点名原因）
_HUB_NOTE_MAIN: dict[str, tuple[str, str]] = {
    "D2": ("D2.note.main", "app.services.formula_hub.d2_note_main"),
    "D3": ("D3.note.main", "app.services.formula_hub.d3_note_main"),
    "D7": ("D7.note.main", "app.services.formula_hub.d7_note_main"),
}

#: 有附注推送规则的 Tier A 科目及其派生名
_NOTE_DERIVATIONS: dict[str, frozenset[str]] = {
    "D1": frozenset({"d1_note_main", "d1_disclosure"}),
    "D2": frozenset({"d2_note_main"}),
    "D3": frozenset({"d3_note_main"}),
    "D4": frozenset({"d4_note_main"}),
    "D6": frozenset({"d6_note_main", "d6_disclosure"}),
    "D7": frozenset({"d7_note_main"}),
    "I3": frozenset({"i3_note_main"}),
    "I6": frozenset({"i6_note_main"}),
}


def binding_for(wp_code: str) -> TierAAnchorBinding:
    """族 binding 工厂：按预设库为指定底稿编码创建 TierAAnchorBinding 实例。"""
    # 锚点公式里引用的备抵科目（D6 净额 = 1141 − 1142 − 1231-05）只随 _NOTE_EXTRA_CODES 一并取数，不算本底稿
    # 主科目：主科目个数决定附注合计行兜底口径（单科目才按本科目写合计行，engine is_single）
    extra = _NOTE_EXTRA_CODES.get(wp_code, ())
    codes = tuple(c for c in _all_account_codes(wp_code) if c not in extra)
    derivations = _NOTE_DERIVATIONS.get(wp_code)
    return TierAAnchorBinding(wp_code=wp_code, account_prefixes=codes, derivations=derivations)
