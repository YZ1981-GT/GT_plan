"""D1 公式文字单一来源守卫（重复文案守卫）。

spec: d1-formula-center-instance-driven R4.1 / R4.2（任务 6）。公式文字只写在前端函数旁的 JSDoc 标签里，
扫描生成 ``backend/data/formula_meta/d1.json``；下列位置要么引用元数据 id，要么写的是元数据里没有的东西：

1. ``formula_push_rules.json``：规则的 ``source.formula_text`` 不得与元数据任一条 ``formula`` 完全相同
   （应改 ``formula_ref``）；D1 规则留着手写 ``formula_text`` 的必须在 :data:`PUSH_TEXT_KEPT` 登记理由；
   ``formula_ref`` 必须解析得到、加载后 ``formula_text`` 即元数据文字。
2. 检查表来源（``checklist_value_sources`` / ``checklist_aggregates``）：源码字符串不得与元数据 ``formula``
   完全相同；D1 来源标签里的项目名，在值绑定登记（``d1_value_bindings``）里有元数据 id 的必须等于元数据
   ``name``，没登记的在 :data:`LABEL_FIELDS_KEPT` 写理由。
3. ``test_d1_surfaced_catalog_parity.FORMULA_PIN`` 的目录片段不得是整句元数据 ``formula``（片段只钉常数 / 分支）。

4. 原手写目录所在模块 ``wp_surfaced_d1.py``：手写目录已退役（任务 9），源码字符串不得再与元数据 ``formula``
   完全相同（防有人把 D1 手写条目加回来）。过渡期豁免 ``TRANSITION_EXEMPT`` 已随之删除。

「完全相同」= 去首尾空白、连续空白折成一个空格后相等。
"""
from __future__ import annotations

import ast
import copy
import json
import re
import uuid
from pathlib import Path

import pytest

from app.services.formula_hub import checklist_value_sources as cvs  # 先主模块再伴生模块（循环导入顺序）
from app.services.formula_hub import checklist_aggregates as agg  # noqa: F401,I001
from app.services.formula_hub import d1_value_bindings as vb
from app.services.formula_hub.formula_meta import meta_index, meta_name
from app.services.formula_hub.value_source_field_names import FIELD_NAMES
from app.services.formula_push.engine import _binding_specs, load_push_rules
from app.services.formula_push.rules import PushRuleError, parse_rules

BACKEND = Path(__file__).resolve().parents[2]
RULES_PATH = BACKEND / "data" / "formula_push_rules.json"
CHECKLIST_SOURCES = [
    BACKEND / "app/services/formula_hub/checklist_value_sources.py",
    BACKEND / "app/services/formula_hub/checklist_aggregates.py",
    BACKEND / "app/services/formula_hub/d1_value_bindings.py",
    BACKEND / "app/services/formula_hub/checklist_d1_totals.py",
    BACKEND / "app/services/formula_hub/value_source_field_names.py",
]
PARITY_TEST = Path(__file__).resolve().parent / "test_d1_surfaced_catalog_parity.py"

#: D1 推送规则保留手写 formula_text 的理由（rule_id 前缀 → 理由）。这些规则描述的是「附注哪张子表 ← 底稿哪个区块」
#: 的取数链路（后端 d1_disclosure 派生按区块汇总），前端没有对应的计算函数，元数据里也就没有这条公式。
_DISCLOSURE_REASON = "取数链路说明（附注子表 ← 底稿区块按票据类型汇总），后端 d1_disclosure 派生实现，前端无对应公式函数"
PUSH_TEXT_KEPT: dict[str, str] = {
    **{f"D1.disc.{std}.{name}": _DISCLOSURE_REASON
       for std in ("soe", "listed")
       for name in ("pledged", "endorsed", "transfer", "individual_end", "reversal", "writeoff")},
    **{f"D1.disc.{std}.{name}": (
        "取数链路说明（附注按计提方法分类表 ← 审定表 D1-1 审定数，仅全部按组合计提时）；元数据 "
        "note.class-derived-columns 是附注读时推导的比例 / 损失率列，不是这条取数")
       for std in ("soe", "listed") for name in ("class_end", "class_prior")},
    **{f"D1.disc.{std}.movement": (
        "取数链路说明（附注坏账准备变动表 ← D1-4 各列）；元数据 note.movement-ending 是附注里期末列的推算式，"
        "不是这条逐列搬运") for std in ("soe", "listed")},
    **{f"D1.disc.{std}.writeoff_amount": (
        "取数链路说明（本期核销 ← D1-4 核销合计，无 D1-4 时取 D1-16 核销区合计）；这条回退是后端推送独有，"
        "元数据无对应条目") for std in ("soe", "listed")},
}

#: D1 来源标签里不取元数据 name 的 (条目, 字段) 与理由；这些字段的项目名取 ``value_source_field_names.FIELD_NAMES``
#: D1 那一节的中文名（不露英文字段名，见 ``tests/formula_hub/test_value_source_labels_chinese``），两边键集合相等由下面的用例守
_RAW_INPUT = "行内录入原值（不是计算结果），元数据只登记合计 / 计算，没有逐行录入值的条目"
LABEL_FIELDS_KEPT: dict[tuple[str, str], str] = {
    ("D1-writeoff-reversal-rows", "reversalAmount"): _RAW_INPUT,
    ("D1-writeoff-reversal-rows", "priorProvisionAmount"): _RAW_INPUT,
    ("D1-writeoff-writeoff-rows", "writeoffAmount"): _RAW_INPUT,
    ("D1-pledge-rows", "noteAmount"): _RAW_INPUT,
    ("D1-pledge-rows", "pledgeAmount"): _RAW_INPUT,
    ("D1-entry-rows", "debitAmount"): _RAW_INPUT,
    ("D1-entry-rows", "creditAmount"): _RAW_INPUT,
    ("D1-entry-rows", "balanceDiff"): (
        "元数据 d1-5.balance-check 登记的是平衡判定（|借 − 贷| < 0.005，已用于 isBalanced），差额本身无独立条目"),
    **{("D1-memo-rows", f): (
        "元数据 d1-7.status-movements 一条合写三列「本期背书 / 到期承兑 / 贴现（S / T / U 列）」，"
        "按「 / 」拆段会拆坏列注，拼不出准确的单列名") for f in ("currentEndorsed", "currentMatured", "currentDiscounted")},
    # spec formula-center-generalization-and-coverage 任务 8.2：D1-9 / D1-15 合计已登记值绑定（labels_source=False），
    # 但元数据 name 不分段，标签取中文名表（与绑定段名 label 同字）
    **{("D1-interest-rows", f): (
        "元数据 d1-9.totals 一条合写六个合计「合计与差异统计」，name 不按「 / 」分段，拼不出单值名")
       for f in ("noteAmountTotal", "interestTotal", "bookInterestTotal", "differenceTotal", "diffCount", "maxAbsDiff")},
    **{("D1-ecl-total", f): "元数据 d1-15.total 一条合写三个合计，name「合计」不分段，拼不出单值名"
       for f in ("shouldProvision", "actualProvision", "difference")},
    # 2026-12-15：D1-11 关联方合计行七列（元数据 name「合计」不分段）与 D1-13 检查比例（元数据 name「检查比例」不分段）
    **{("D1-rp-rows", f): "元数据 d1-11.total 一条合写七个合计，name「合计」不分段"
       for f in ("openingBalance", "debitOccurrence", "creditOccurrence", "badDebtProvision", "postHonored")},
    **{("D1-sampling-vouching-rows", f): "元数据 d1-13.inspection-ratios 一条合写三个比例，name「检查比例」不分段"
       for f in ("debitInspectionRatio", "creditInspectionRatio", "endingInspectionRatio")},
}

#: 原手写目录所在模块（任务 9 退役后不得再出现元数据公式文字）。不扫 ``wp_surfaced_d.py``：D2~D7 与 D1 口径相同的
#: 条目（如「期初未审 + 期初 AJE + 期初 RJE」）本就同字，属各循环自己的目录；D1 不再并入该目录由
#: ``test_d1_instance_catalog_switch.test_handwritten_catalog_retired`` 守。
CATALOG_MODULES = [BACKEND / "app/routers/wp_surfaced_d1.py"]


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _meta_formulas() -> dict[str, str]:
    """``{规范化 formula: 元数据 id}``。"""
    return {_norm(e["formula"]): mid for mid, e in meta_index("D1").items() if e.get("formula")}


def _rules_doc() -> dict:
    return json.loads(RULES_PATH.read_text(encoding="utf-8"))


# ── 1. 推送规则 ───────────────────────────────────────────────────────────────


def duplicate_push_texts(document: dict) -> list[str]:
    """规则文件里与元数据 formula 完全相同的手写 formula_text（任何循环的规则都查）。"""
    formulas = _meta_formulas()
    out = []
    for rule in document.get("rules") or []:
        text = (rule.get("source") or {}).get("formula_text")
        if isinstance(text, str) and _norm(text) in formulas:
            out.append(f"{rule.get('rule_id')}: formula_text 与元数据 {formulas[_norm(text)]} 逐字相同，"
                       f"应改 formula_ref")
    return out


def unregistered_d1_texts(document: dict) -> list[str]:
    """D1 规则留着手写 formula_text 却没在白名单登记理由的。"""
    return [r["rule_id"] for r in document.get("rules") or []
            if str(r.get("rule_id", "")).startswith("D1.")
            and "formula_text" in (r.get("source") or {}) and r["rule_id"] not in PUSH_TEXT_KEPT]


def test_push_rules_have_no_duplicated_meta_text():
    assert duplicate_push_texts(_rules_doc()) == []


def test_d1_rules_keeping_formula_text_are_registered():
    assert unregistered_d1_texts(_rules_doc()) == []


def test_push_text_whitelist_has_no_stale_entries():
    """白名单里的规则必须仍存在且仍手写 formula_text（改成 formula_ref 了就删登记）。"""
    rules = {r["rule_id"]: r for r in _rules_doc()["rules"]}
    stale = [rid for rid in PUSH_TEXT_KEPT if "formula_text" not in ((rules.get(rid) or {}).get("source") or {})]
    assert stale == []


def test_formula_ref_resolves_to_meta_text():
    """``formula_ref`` 规则加载后 ``formula_text`` = 元数据 formula（下游读 formula_text 的地方不变）。"""
    refs = {r["rule_id"]: r["source"]["formula_ref"] for r in _rules_doc()["rules"]
            if "formula_ref" in (r.get("source") or {})}
    assert refs, "至少 D1.note.main 已改 formula_ref"
    meta = meta_index("D1")
    loaded = {r.rule_id: r for r in load_push_rules()}
    for rid, ref in refs.items():
        assert ref in meta, f"{rid}: formula_ref={ref} 不在元数据里"
        assert loaded[rid].source.formula_ref == ref
        assert loaded[rid].source.formula_text == meta[ref]["formula"]
        assert loaded[rid].source.display_formula == meta[ref]["formula"]


def _mutated(rule_id: str, **source_changes) -> dict:
    doc = copy.deepcopy(_rules_doc())
    rule = next(r for r in doc["rules"] if r["rule_id"] == rule_id)
    for k, v in source_changes.items():
        if v is None:
            rule["source"].pop(k, None)
        else:
            rule["source"][k] = v
    return doc


def test_mutation_handwritten_meta_text_turns_duplicate_guard_red():
    """变异：D1.note.main 的 formula_ref 换回与元数据相同的手写 formula_text ⇒ 重复文案守卫红。"""
    text = meta_index("D1")["note.category-summary"]["formula"]
    doc = _mutated("D1.note.main", formula_ref=None, formula_text=text)
    assert duplicate_push_texts(doc) and "D1.note.main" in duplicate_push_texts(doc)[0]
    assert unregistered_d1_texts(doc) == ["D1.note.main"]


def test_mutation_unknown_formula_ref_rejected_by_loader():
    """变异：formula_ref 指向不存在的 id ⇒ 规则加载校验整份拒收。"""
    doc = _mutated("D1.note.main", formula_ref="note.no-such-id")
    with pytest.raises(PushRuleError) as exc:
        parse_rules(doc, binding_specs=_binding_specs())
    assert any("D1.note.main" in e and "formula_ref" in e for e in exc.value.errors)


def test_formula_ref_and_text_together_rejected():
    """两个真源同时出现 ⇒ 拒收。"""
    doc = _mutated("D1.note.main", formula_text="附注主表手写说明")
    with pytest.raises(PushRuleError) as exc:
        parse_rules(doc, binding_specs=_binding_specs())
    assert any("不能同时出现" in e for e in exc.value.errors)


def test_rules_without_formula_ref_unchanged():
    """向后兼容：没有 formula_ref 的规则照旧取手写 formula_text。"""
    raw = {r["rule_id"]: r["source"].get("formula_text") for r in _rules_doc()["rules"]}
    for rule in load_push_rules():
        if rule.source.formula_ref is None and rule.source.kind != "formula":
            assert rule.source.formula_text == raw[rule.rule_id], rule.rule_id


# ── 2. 检查表来源标签 ─────────────────────────────────────────────────────────


def _string_constants(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return [(n.lineno, n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]


def test_checklist_sources_do_not_handwrite_meta_formula():
    formulas = _meta_formulas()
    hits = [f"{p.name}:{line} 「{s}」= 元数据 {formulas[_norm(s)]}"
            for p in CHECKLIST_SOURCES for line, s in _string_constants(p) if _norm(s) in formulas]
    assert hits == []


def _resp(**items) -> dict:
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


#: 覆盖 D1 全部检查表来源（逐行 spec + 四个聚合器）的最小数据
_D1_RESPONSES = _resp(**{
    "D1-interest-rows": [{"rowId": "i1", "noteType": "银行承兑汇票", "faceValue": 1000, "discountRate": 0.03,
                          "discountDate": "2025-01-01", "maturityDate": "2025-03-01", "bookedInterest": 4}],
    "D1-ecl-individual-rows": [{"id": "e1", "debtor": "甲", "balance": 100, "lossRate": 0.1, "actualProvision": 5}],
    "D1-ecl-portfolio-rows": [{"id": "e2", "debtor": "组合", "balance": 100, "lossRate": 0.1, "actualProvision": 5}],
    "D1-writeoff-reversal-rows": [{"id": "r1", "unitName": "乙", "reversalAmount": 10, "priorProvisionAmount": 20}],
    "D1-writeoff-writeoff-rows": [{"id": "w1", "unitName": "丙", "writeoffAmount": 7}],
    "D1-pledge-rows": [{"rowId": "p1", "drawer": "甲公司", "noteAmount": 1000, "pledgeAmount": 700}],
    "D1-adj-rows": [{"rowId": "gross-bank", "label": "银行承兑汇票", "current-unadj": 2000},
                    {"rowId": "bd-bank", "label": "银行承兑汇票", "current-unadj": 800}],
    "D1-memo-rows": {"bankRows": [{"rowId": "m1", "noteNumber": "N1", "amount": 1000, "receivedDate": "2024-11-01",
                                   "status": "背书", "maturityDate": "2026-03-01", "transferDate": "2025-06-01"}],
                     "commercialRows": []},
    "D1-memo-cutoff-date": "2025-12-31",
    "D1-entry-rows": [{"rowId": "a1", "category": "AJE", "accountName": "应收票据", "debitAmount": 100,
                       "creditAmount": 0}],
    "D1-sampling-vouching-rows": [{"rowId": "s1", "amount": 100, "creditAmount": 50, "existenceCheck": "未核实"}],
    "D1-endorse-discount-rows": [{"rowId": "d1", "billAmount": 300, "isDerecognized": "否"}],
    "D1-endorse-transfer-rows": [{"rowId": "t1", "billAmount": 200}],
    # 2026-12-16：D1-3 客户 / D1-10 监盘 / D1-11 关联方（新绑定覆盖）
    "D1-cust-rows": [{"rowId": "cu1", "customerName": "甲客户", "priorUnadjusted": 100,
                      "currentIncrease": 50, "currentDecrease": 20,
                      "priorAje": 0, "priorRje": 0, "reclassification": 0, "currentAje": 0, "currentRje": 0}],
    "D1-inventory-rows": [{"rowId": "inv1", "amount": 500}],
    "D1-rp-rows": [{"rowId": "rp1", "partyName": "甲关联方", "openingBalance": 100, "debitOccurrence": 50,
                    "creditOccurrence": 20, "badDebtProvision": 5, "postHonored": 10}],
    # D1-2 种类明细（检查比例分母需要非零金额）
    "D1-cat-rows": [{"rowId": "fixed-bank", "category": "银行承兑汇票", "isFixed": True, "priorUnadjusted": 100,
                     "currentIncrease": 80, "currentDecrease": 30, "currentAje": 5}],
    "D1-bd-portfolio-rows": [{"rowId": "fixed-portfolio", "label": "按组合计提", "noteType": "银行承兑汇票",
                              "priorUnadjusted": 10, "currentProvision": 4, "currentReversal": 1}],
    "D1-bd-individual-rows": [{"rowId": "ind-1", "label": "甲公司", "noteType": "银行承兑汇票", "priorUnadjusted": 2}],
    # D1-13 specific-samples（期末余额检查比例分母）
    "D1-sampling-specific-samples": [{"rowId": "sp1", "amount": 200}],
})


def _d1_records():
    return cvs.records(uuid.UUID(int=1), _D1_RESPONSES, "D1")


def test_label_meta_ids_exist():
    """标签登记的元数据 id 都在、段号都取得到（标签改 id ⇒ 这里红，运行时只会回退字段名）。"""
    missing = [f"{b.item}.{b.field} → {b.meta_id}[{b.part}]" for b in vb.BINDINGS
               if meta_name("D1", b.meta_id, b.part) is None]
    assert missing == []


def test_d1_labels_take_meta_name_or_are_registered():
    recs = _d1_records()
    items = {spec.item for spec in cvs.SPECS["D1"]} | {
        "D1-sampling-vouching-rows", "D1-entry-rows", "D1-memo-rows", "D1-pledge-rows",
        "D1-ecl-total", "D1-writeoff-total", "D1-endorse-total",
        "D1-inventory-rows", "D1-rp-rows"}
    assert {r[0].split(":")[2] for r in recs} == items, "夹具没覆盖到全部 D1 检查表条目"
    problems = []
    for key, _value, _inputs, label, rule in recs:
        item, field = key.split(":")[2], key.split(":")[-1]
        ref = vb.label_ref(item, field)
        if ref is not None:
            name = meta_name("D1", *ref)
            if not name or name not in label:
                problems.append(f"{key}: 标签「{label}」不含元数据 {ref[0]} 的 name「{name}」")
        elif (item, field) not in LABEL_FIELDS_KEPT:
            problems.append(f"{key}: 标签项目名既没登记元数据 id（d1_value_bindings）也没在 LABEL_FIELDS_KEPT 写理由")
        if _norm(rule) in _meta_formulas():
            problems.append(f"{key}: 口径说明「{rule}」与元数据 formula 逐字相同")
    assert problems == []


def test_label_whitelist_fields_have_chinese_names():
    """白名单字段都登记了中文名（否则标签回退成英文字段名），中文名表也没有白名单外的多余项。"""
    d1_names = {(item, f) for item, fields in FIELD_NAMES.items() if item.startswith("D1-") for f in fields}
    assert d1_names == set(LABEL_FIELDS_KEPT)


def test_label_whitelist_has_no_stale_entries():
    produced = {(r[0].split(":")[2], r[0].split(":")[-1]) for r in _d1_records()}
    assert [k for k in LABEL_FIELDS_KEPT if k not in produced or vb.label_ref(*k) is not None] == []


def test_mutation_meta_name_change_flows_into_label(monkeypatch):
    """变异：元数据 name 改了 ⇒ 标签跟着变（证明标签确实读元数据，不是手写同一句）。"""
    import app.services.formula_hub.formula_meta as fm

    original = fm.meta_index

    def patched(wp_code, meta_dir=None):
        idx = dict(original(wp_code, meta_dir))
        idx["d1-9.discount-interest"] = {**idx["d1-9.discount-interest"], "name": "变异后的名字"}
        return idx

    monkeypatch.setattr(fm, "meta_index", patched)
    labels = {r[0].split(":")[-1]: r[3] for r in _d1_records() if ":D1-interest-rows:" in r[0]}
    assert labels["calculatedInterest"].endswith("变异后的名字")


# ── 3. FORMULA_PIN 目录片段 ───────────────────────────────────────────────────


def _formula_pin() -> dict:
    tree = ast.parse(PARITY_TEST.read_text(encoding="utf-8"))
    for node in tree.body:
        target = node.target if isinstance(node, ast.AnnAssign) else (
            node.targets[0] if isinstance(node, ast.Assign) else None)
        if isinstance(target, ast.Name) and target.id == "FORMULA_PIN":
            return ast.literal_eval(node.value)
    raise AssertionError("test_d1_surfaced_catalog_parity.py 里找不到 FORMULA_PIN")


def test_formula_pin_fragments_are_not_whole_meta_formulas():
    formulas = _meta_formulas()
    whole = [f"{mid}: 片段「{frag}」= 整句元数据 {formulas[_norm(frag)]}"
             for mid, pins in _formula_pin().items() for frag, _code, _sym in pins if _norm(frag) in formulas]
    assert whole == []


# ── 4. 原手写目录模块（任务 9 退役） ──────────────────────────────────────────


def catalog_module_duplicates(sources: dict[str, str]) -> list[str]:
    """``{文件名: 源码}`` 里与元数据 formula 完全相同的字符串常量。"""
    formulas = _meta_formulas()
    return [f"{name}:{n.lineno} 「{n.value}」= 元数据 {formulas[_norm(n.value)]}"
            for name, text in sources.items() for n in ast.walk(ast.parse(text))
            if isinstance(n, ast.Constant) and isinstance(n.value, str) and _norm(n.value) in formulas]


def test_catalog_modules_do_not_handwrite_meta_formula():
    assert catalog_module_duplicates({p.name: p.read_text(encoding="utf-8") for p in CATALOG_MODULES}) == []


def test_mutation_handwritten_d1_entry_turns_catalog_guard_red():
    """变异：往 wp_surfaced_d1.py 加回一条与元数据同字的手写条目 ⇒ 守卫红。"""
    text = meta_index("D1")["d1-2.current-unadjusted"]["formula"]
    src = CATALOG_MODULES[0].read_text(encoding="utf-8") + f'\nD1_CATALOG = {{"D1-2": [("期末未审数", "{text}")]}}\n'
    assert catalog_module_duplicates({"wp_surfaced_d1.py": src})
