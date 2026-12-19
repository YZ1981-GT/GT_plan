"""性质测试：值来源标签全中文（spec formula-center-generalization-and-coverage 任务 10.2，design C10 / Property 11）。

Feature: formula-center-generalization-and-coverage, Property 11: 值来源标签全中文

以守卫 ``test_value_source_labels_chinese`` 的夹具（D1~D7、E1、F1~F3 每个检查表条目一行 + D2 审定表明细）为模板，
逐字段随机化：数值列取 0 / 空 / 负数 / 小数 / 非数字串，日期列取合法与非法日期，布尔列取各种真假写法，文字列取原值或
中英文混合的用户录入名称（``Acme 有限公司``、``AcmeGlobal`` 这类本身像标识符的名称），行主键取原值或随机主键，每张表
0~3 行、条目随机缺失或 JSON 损坏。跑 ``checklist_value_sources.records`` 全科目、D1 审定表 / 明细 / 合计 / 附注两版、
D2 审定表写入方，断言标签、口径说明与输入原子名不含白名单外的 ASCII 标识符。

平台生成文字与用户录入内容的区分：design C10 只规定判据正则与白名单，没规定用户录入的名称怎么办。名称（客户名、
票据号等）与行主键原样进标签是设计行为（``_row_label``），录入英文名不是平台露英文。判据因此只放行「整体落在本例生成的
某个用户录入串里」的命中词；拼进平台文字的英文字段名（``AcmeGlobal · debitAmount``）照红。随机串只用固定词表拼，守卫
:func:`test_user_vocabulary_cannot_hide_field_names` 钉住任何字段名都不是这些串的子串（否则放行会掩盖漏登记）。
数值列的非数字串、模板里的结构化行主键（``fixed-bank`` 等）不算用户录入，进标签即红。

**Validates: Requirements 10.1, 10.3**
"""
from __future__ import annotations

import inspect
import itertools
import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

import pytest
from hypothesis import HealthCheck, example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import checklist_value_sources as cvs  # 先主模块再伴生模块（循环导入顺序）
from app.services.formula_hub import checklist_aggregates as agg  # noqa: I001
from app.services.formula_hub import d1_note_value_sources as nvs
from app.services.formula_hub import d1_value_sources as dvs
from app.services.formula_hub import d2_value_sources as d2vs
from app.services.formula_hub import value_source_field_names as vfn
from tests.formula_hub.test_d1_value_bindings import _D1_RESPONSES
from tests.formula_hub.test_d1_value_sources_superset_properties import RICH, d1_case
from tests.formula_hub.test_value_source_labels_chinese import (
    CHECKLIST_CODES,
    IDENT,
    TERMS,
    WP,
    _D2_REMARKS,
    _G_RESPONSES,
    _N3_RESPONSES,
    _OTHER_RESPONSES,
    Record,
    ascii_identifiers,
)

PBT = settings(max_examples=5, deadline=None,
               suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large])


def platform_identifiers(records: Iterable[Record], user_texts: Iterable[str]) -> list[str]:
    """同 :func:`ascii_identifiers`，但整体落在某个用户录入串里的命中词放行（录入内容，不是平台文字）。"""
    user = tuple(user_texts)
    out: list[str] = []
    for key, _value, inputs, label, rule in records:
        texts = [("标签", label), ("口径", rule)]
        texts += [(f"输入[{i}]", str(atom.get("key") or "")) for i, atom in enumerate(inputs or [])]
        for where, text in texts:
            bad = [w for w in IDENT.findall(text or "") if w not in TERMS and not any(w in u for u in user)]
            if bad:
                out.append(f"{key} · {where}：{text}（{'、'.join(bad)}）")
    return out


# ── 生成器 ────────────────────────────────────────────────────────────────────

_EN_WORDS = ("Acme", "Global", "Trading", "Holdings", "Ltd", "Inc", "HK", "Pharma")
_ZH_WORDS = ("甲", "乙", "丙", "有限公司", "科技", "贸易", "（香港）", "集团")
_SEPARATORS = ("", " ", "-")
_user_name = st.builds(lambda parts, sep: sep.join(parts),
                       st.lists(st.sampled_from(_EN_WORDS + _ZH_WORDS), min_size=1, max_size=3),
                       st.sampled_from(_SEPARATORS))
#: 随机行主键：生产明细行主键是结构化 id（``fixed-*`` / ``row-*`` / 中文编号），不会出现裸 ASCII 短串；
#: 生成器若造 ``rp1`` 这类主键、而名称字段又被随机缺失，``_row_label`` 回落就会把 ASCII 主键带进标签
#: （模板主键不在用户录入放行集 ⇒ 假反例）。这里只产结构化 / 中文形态，贴近生产（2026-12-16 D1-rp 归因）。
_random_row_id = st.one_of(st.integers(0, 30).map("row-{}".format), st.integers(0, 30).map("行{}".format))
_JUNK = ("", "  ", "abc", "N/A", "1,234.5", "--", "一百")
_number = st.one_of(st.just(0), st.just(0.0), st.integers(-10**6, 10**6),
                    st.floats(-1e6, 1e6, allow_nan=False, allow_infinity=False), st.none(),
                    st.sampled_from(_JUNK), st.integers(-999, 999).map(str))
_date = st.sampled_from(("", "2024-06-30", "2025-12-31", "2026-01-02", "无效日期", "abc"))
_boolish = st.sampled_from((True, False, "是", "否", "Y", "true", "", None))
_money = st.one_of(st.just(0), st.integers(-10**6, 10**6))
_SEGMENTS = ((), [("y1", "1年以内")], [("y1", "1年以内"), ("y2", "1-2年"), ("y3", "2-3年")])
_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NUMERIC = re.compile(r"^-?\d+(\.\d+)?$")
_ROW_ID_KEYS = ("rowId", "id")
#: 行名称字段（客户 / 关联方 / 债务人 / 单位 / 凭证号 / 项目名等）：``_row_label`` 在名称为空或缺失时按设计
#: 回落行主键，而模板行主键（``rp1`` 这类 ASCII）不是本例生成的用户录入串、不在放行集 ⇒ 名称被随机缺失就会
#: 造出「回落 ASCII 主键进标签」的假反例（2026-12-16 D1-rp-rows 归因）。这些字段在行对象里**不随机缺失**
#: （值仍可随机），杜绝该路径；条目整体缺失 / JSON 损坏的随机化不受影响。
_NAME_FIELDS = frozenset({
    "partyName", "customerName", "debtorName", "unitName", "debtor", "drawer", "accountNo",
    "voucherNo", "ticketNo", "itemName", "noteNumber", "accountName", "contractName",
    # H 循环审定表行标签字段（spec h-cycle-formula-second-tier-closure 波次 2）：
    # _row_label 在名称为空/缺失时回落行主键，模板行主键（h9r1 等）不在放行集 ⇒ 假反例
    "name", "category",
    # F4/F5 检查表行名称字段（spec f-cycle-formula-second-tier-closure R1）：同型假反例防护
    "creditor", "supplierName", "product", "item", "label",
})


def _vary(draw, value: Any, key: str, user: set[str]) -> Any:
    """按模板值的形状随机化；生成的用户录入串（名称 / 随机行主键）收进 ``user``。"""
    if key in _ROW_ID_KEYS and isinstance(value, str):
        new = draw(st.one_of(st.just(value), _random_row_id))
        if new != value:
            user.add(new)
        return new
    if isinstance(value, bool):
        return draw(_boolish)
    if value is None or isinstance(value, (int, float)):
        return draw(_number)
    if isinstance(value, str):
        if _DATE.match(value):
            return draw(_date)
        if _NUMERIC.match(value):
            return draw(_number)
        # 🔴 名称字段不随机成空：``_row_label`` 在名称为空/缺失时按设计回落行主键，而模板行主键
        # （``rp1`` 这类）不是本例生成的用户录入串、不在放行集 ⇒ 名称被随机没就会造出「回落主键进标签」的
        # 假反例（2026-12-16 D1-rp-rows 归因）。名称要么保留、要么换成真实用户录入的中英文串。
        new = draw(st.one_of(st.just(value), _user_name))
        if new.strip() and new != value:
            user.add(new.strip())
        return new
    if isinstance(value, list):
        if not value:
            return []
        return [_vary(draw, draw(st.sampled_from(value)), key, user) for _ in range(draw(st.integers(0, 3)))]
    if isinstance(value, Mapping):
        return {k: _vary(draw, v, k, user) for k, v in value.items()
                if k in _NAME_FIELDS or draw(st.integers(0, 9))}  # 1/10 缺字段（名称字段除外，见 _NAME_FIELDS）
    return value


def _decode(raw: Any) -> Any:
    remark = raw.get("remark") if isinstance(raw, Mapping) else raw
    try:
        return json.loads(remark)
    except (TypeError, ValueError):
        return remark


def _encode(value: Any) -> str:
    return value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)


_CHECKLIST_TEMPLATE = {k: _decode(v) for k, v in {**_D1_RESPONSES, **_OTHER_RESPONSES}.items()}
_D2_TEMPLATE = {k: _decode(v) for k, v in _D2_REMARKS.items()}


def _vary_items(draw, template: Mapping[str, Any], user: set[str]) -> dict[str, str]:
    out: dict[str, str] = {}
    for key, value in template.items():
        mode = draw(st.integers(0, 9))
        if mode == 0:
            continue  # 条目缺失
        out[key] = "{损坏的 JSON" if mode == 1 else _encode(_vary(draw, value, key, user))
    return out


@st.composite
def label_case(draw):
    user: set[str] = set()
    checklist = {k: {"remark": v, "conclusion": None} for k, v in _vary_items(draw, _CHECKLIST_TEMPLATE, user).items()}
    # G 系审定结论键 / N3 递延所得税键走 conclusion 列（_resp 只写 remark）⇒ 原样并入（不随机化），
    # 否则删这些键的中文名后夹具无产出、变异守卫打不红（2026-12-19 归因）。
    checklist.update(_G_RESPONSES)
    checklist.update(_N3_RESPONSES)
    d2 = _vary_items(draw, _D2_TEMPLATE, user)
    tb = draw(st.one_of(st.none(), st.fixed_dictionaries({"unadjusted": _money, "opening": _money})))
    return checklist, d2, tb, draw(st.sampled_from(_SEGMENTS)), draw(st.sampled_from(("soe", "listed"))), \
        frozenset(user)


#: 守卫夹具原样（不随机化、无用户录入串）：每个检查表字段都有记录，变异检验靠它确定性打红
BASE = ({**_D1_RESPONSES, **_OTHER_RESPONSES, **_G_RESPONSES, **_N3_RESPONSES}, dict(_D2_REMARKS),
        {"unadjusted": 1000, "opening": 800},
        [("y1", "1年以内")], "soe", frozenset())


def _note_view(responses: Mapping[str, Any]) -> dict[str, Any]:
    """附注分类表只在全部按组合计提时取数 ⇒ 另跑一份去掉审定表覆盖与单项行的（同 ``_NOTE_RESPONSES``）。"""
    empty = {"remark": "[]", "conclusion": None}
    return {k: v for k, v in responses.items() if k != "D1-adj-rows"} | {
        "D1-ecl-individual-rows": empty, "D1-bd-individual-rows": empty}


def all_records(case) -> list[Record]:
    checklist, d2, tb, segments, variant, _user = case
    out = [r for code in CHECKLIST_CODES for r in cvs.records(WP, checklist, code)]
    # D2-7 覆盖率分母只在 save_and_prune 查 TB 后传入 ⇒ 补传一次让 coverageRatio 进产出
    # （否则中文名表登记该字段时「删表项 ⇒ 标签回落英文」的变异守卫打不红，见 stale 守卫同型处理）。
    out.extend(cvs.records(WP, checklist, "D2", coverage_denominator=1000.0))
    out += dvs.all_records(WP, checklist, {}, [])
    out += nvs.records(WP, checklist, variant) + nvs.records(WP, _note_view(checklist), variant)
    out += d2vs.all_records(WP, d2, tb, segments)
    return out


# ── 性质 ──────────────────────────────────────────────────────────────────────


@PBT
@given(case=label_case())
@example(case=BASE)
def test_value_source_labels_chinese_property(case):
    """Feature: formula-center-generalization-and-coverage, Property 11: 值来源标签全中文

    **Validates: Requirements 10.1, 10.3**
    """
    assert platform_identifiers(all_records(case), case[-1]) == []


@PBT
@given(case=d1_case())
@example(case=RICH)
def test_d1_writer_structures_labels_chinese_property(case):
    """Feature: formula-center-generalization-and-coverage, Property 11: 值来源标签全中文

    D1 写入方的结构分支（四表种子、调整分录台账、三种附注模板）用任务 8.4 的生成器补齐；名称全中文、行主键是结构化 id。

    **Validates: Requirements 10.1, 10.3**
    """
    responses, seeds, groups, variant = case
    records = (dvs.all_records(WP, responses, seeds, groups) + cvs.records(WP, responses, "D1")
               + nvs.records(WP, responses, variant))
    assert platform_identifiers(records, ()) == []


# ── 判据本身 ──────────────────────────────────────────────────────────────────


def _with_debtor(name: str):
    checklist = dict(BASE[0])
    checklist["D2-ecl-single-rows"] = {"remark": json.dumps([{"rowId": "a1", "debtorName": name, "auditedBalance": 100,
                                                              "expectedLossRate": 0.1, "actualBalance": 5}],
                                                            ensure_ascii=False), "conclusion": None}
    return (checklist, *BASE[1:-1], frozenset({name}))


def test_user_entered_english_name_is_not_platform_text():
    """录入英文名进标签：原判据红、本判据放行；平台文字拼回英文字段名仍红。"""
    case = _with_debtor("AcmeGlobal 有限公司")
    records = all_records(case)
    assert any("AcmeGlobal" in r[3] for r in records)
    assert ascii_identifiers(records) and platform_identifiers(records, case[-1]) == []
    key, value, inputs, label, rule = next(r for r in records if "AcmeGlobal" in r[3])
    assert platform_identifiers([(key, value, inputs, f"{label} · debitAmount", rule)], case[-1])
    assert platform_identifiers([(key, value, inputs, label.replace(" 有限公司", "debit"), rule)], case[-1])


def _field_names(value: Any) -> set[str]:
    if isinstance(value, Mapping):
        return set(value) | {f for v in value.values() for f in _field_names(v)}
    if isinstance(value, list):
        return {f for v in value for f in _field_names(v)}
    return set()


def test_user_vocabulary_cannot_hide_field_names():
    """放行只认用户录入串：任何字段名（模板各列 + 中文名表各项）都不是可能生成的录入串的子串。"""
    fields = (_field_names(_CHECKLIST_TEMPLATE) | _field_names(_D2_TEMPLATE)
              | {f for fields in vfn.FIELD_NAMES.values() for f in fields})
    fields = {f for f in fields if len(f) >= 3}  # 判据正则只认 ≥3 字符
    texts = [sep.join(p) for n in (1, 2) for p in itertools.product(_EN_WORDS, repeat=n) for sep in _SEPARATORS]
    texts += ["row-30", "行30"]
    hits = sorted({f for f in fields for t in texts if f in t})
    assert hits == []


# ── 变异 ──────────────────────────────────────────────────────────────────────

_FIELD_PAIRS = [(item, field) for item, fields in vfn.FIELD_NAMES.items() for field in fields]


@pytest.mark.parametrize(("item", "field"), _FIELD_PAIRS, ids=[f"{i}.{f}" for i, f in _FIELD_PAIRS])
def test_mutation_drop_field_name_turns_property_red(item, field, monkeypatch):
    """变异：中文名表删任一项 ⇒ 该字段标签回落英文字段名 ⇒ 性质打红。"""
    monkeypatch.setitem(vfn.FIELD_NAMES, item, {k: v for k, v in vfn.FIELD_NAMES[item].items() if k != field})
    with pytest.raises(AssertionError):
        test_value_source_labels_chinese_property()


def test_mutation_field_name_first_turns_property_red(monkeypatch):
    """变异：``_field_label`` 回落顺序改为先字段名 ⇒ 性质打红。

    ``_field_label`` 被 ``checklist_value_sources`` / ``checklist_d1_totals`` 按名 import，换函数对象打不到它们 ⇒ 换
    ``__code__``（同一函数对象，所有引用处同时生效；monkeypatch 收尾还原），源码只在内存里改。
    """
    src = inspect.getsource(agg._field_label)
    target = "    subject = subject_for_item(item)\n"
    assert src.count(target) == 1
    namespace: dict[str, Any] = {}
    exec(compile(src.replace(target, "    return field\n" + target), agg.__file__, "exec"), dict(agg.__dict__),
         namespace)
    monkeypatch.setattr(agg._field_label, "__code__", namespace["_field_label"].__code__)
    assert agg._field_label("F3-4-rows", "payableInterest") == "payableInterest"
    with pytest.raises(AssertionError):
        test_value_source_labels_chinese_property()


def test_property_passes_unmutated():
    """未变异时 BASE 不红（防变异检验因别的原因红而空转）。"""
    records = all_records(BASE)
    assert records and platform_identifiers(records, ()) == []
