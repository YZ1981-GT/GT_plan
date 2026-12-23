"""Feature: formula-center-generalization-and-coverage, Property 9: 写入集合只增

任意 D1 checklist 数据（D1-1 审定表 / D1-2 / D1-4 明细、D1-5 调整分录、D1-7 备查簿、D1-8 贴现背书、D1-9 贴息、
D1-12 质押、D1-13 抽凭、D1-15 ECL、D1-16 转回核销，外加四表种子与调整分录台账），改动后的 D1 值来源写入方
（``d1_value_sources.all_records`` + ``checklist_value_sources.records(…, "D1")`` + ``d1_note_value_sources.records``）
产出的记录：

* 包含改动前写入方（基准提交 3dabfe846 的参考副本 ``_d1_value_sources_ref_3dabfe846`` /
  ``_checklist_value_sources_ref_3dabfe846`` / ``_checklist_aggregates_ref_3dabfe846``）产出的每一个键；
* 同一键的记录完全相同（值、输入原子、标签、口径说明逐项相等；同键多条时按出现次序逐条相等）；
* 新增的键只落在任务 8.1 登记的新条目 / 新字段内（:func:`_is_registered_new_key`）。

参考副本里 ``linkage_d1`` / ``d1_adjustment_bringin`` / ``formula_meta`` / ``value_provenance`` 仍指向生产模块：
它们自 3dabfe846 起只改了 ``linkage_d1._save_provenance``（写库挂钩，纯函数未动）、其余未改，``test_shared_deps_unchanged``
钉住这一前提（运行时不调用 git，比对的是文件 sha256）。

「同一键记录相等」有一处豁免（:func:`_text_ok`）：任务 10.1（C10 值来源标签全中文）并行把 D1 逐行记录的口径说明
``checklist_compute:{条目}`` 与 D1-5 的「Σmax(借,贷)」等展示文字改成纯中文；标签 / 口径说明 / 输入原子名这三类文字，
旧文字含英文标识符、新文字不含时放行，其余（值、原子 kind / value / source_ref、键）逐字比。

**Validates: Requirements 8.2**
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import sys
import types
import uuid
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

# 参考副本：先主模块（中部 import 伴生模块，伴生模块再反向 import 主模块已定义的符号），顺序同生产
from tests.formula_hub import _checklist_value_sources_ref_3dabfe846 as ref_cvs  # noqa: I001
from tests.formula_hub import _checklist_aggregates_ref_3dabfe846 as ref_agg
from tests.formula_hub import _d1_value_sources_ref_3dabfe846 as ref_dvs

from app.services.formula_hub import checklist_value_sources as cvs  # noqa: I001 —— 同上，先主模块
from app.services.formula_hub import checklist_aggregates as agg
from app.services.formula_hub import d1_note_value_sources as nvs
from app.services.formula_hub import d1_value_sources as dvs
from app.services.formula_hub import linkage_d1 as m

WP = uuid.UUID("00000000-0000-0000-0000-0000000008a4")
_KEY = re.compile(rf"^wp:{WP}:(?P<item>[^:]+):(?P<row>.+):(?P<field>[^:]+)$")

Record = tuple[str, float, list[dict[str, Any]], str, str]


# ── 写入方：旧（参考副本）/ 新（生产） ─────────────────────────────────────────────


def old_records(responses: dict, seeds: dict, groups: list) -> list[Record]:
    return ref_dvs.all_records(WP, responses, seeds, groups) + ref_cvs.records(WP, responses, "D1")


def new_records(responses: dict, seeds: dict, groups: list, variant: str | None, *,
                dvs_mod=dvs, cvs_mod=cvs) -> list[Record]:
    return (dvs_mod.all_records(WP, responses, seeds, groups) + cvs_mod.records(WP, responses, "D1")
            + nvs.records(WP, responses, variant))


#: 任务 8.1 登记的新条目（整条目都是新的）
_NEW_ITEMS = {dvs.SUMMARY_KEY, dvs.BD_TOTAL_KEY, dvs.BD_NOTETYPE_VALUES_KEY,
              "D1-ecl-total", "D1-writeoff-total", "D1-endorse-total"}
_DETAIL_ITEMS = {m.CAT_ROWS_KEY, dvs.BD_INDIVIDUAL_KEY, dvs.BD_PORTFOLIO_KEY}


def _is_registered_new_key(key: str) -> bool:
    hit = _KEY.match(key)
    if not hit:
        return False
    item, row, field = hit["item"], hit["row"], hit["field"]
    return (item in _NEW_ITEMS or item.startswith("D1-note-")
            or (item == m.ADJ_ROWS_KEY and field in ("change", "change-rate"))
            or (item in _DETAIL_ITEMS and field in ("prior-aud", "current-aud"))
            or (item == m.CAT_ROWS_KEY and row == "_aggregate")
            or (item == "D1-interest-rows" and row == "_aggregate")
            or (item == "D1-sampling-vouching-rows" and row == "_aggregate"
                and field in ("checkedCount", "checkedAmountTotal",
                              "debitInspectionRatio", "creditInspectionRatio",
                              "endingInspectionRatio")))


def _same(a: Any, b: Any) -> bool:
    """结构相等；浮点 NaN 视为相等（``round(nan)`` 仍是 nan，``==`` 恒假）。"""
    if isinstance(a, float) and isinstance(b, float):
        return a == b or (math.isnan(a) and math.isnan(b))
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return type(a) is type(b) and len(a) == len(b) and all(_same(x, y) for x, y in zip(a, b))
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_same(a[k], b[k]) for k in a)
    return type(a) is type(b) and a == b


#: 中文化豁免（任务 10.1 / C10 值来源标签全中文并行在改）：标签、口径说明、输入原子名三类展示文字，旧文字含 ASCII
#: 标识符（判据同 C10：``[A-Za-z_][A-Za-z0-9_]{2,}``，去掉技术术语白名单）而新文字不含 ⇒ 视为中文化改写、放行；
#: 其余一律逐字比（值、原子 kind / value / source_ref、键都不豁免）。实例：``checklist_compute:D1-pledge-rows`` →
#: 「检查表逐行重算（与页面同口径）」、``Σmax(借,贷)`` → 「Σ借贷较大者」
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
_TERMS = {"TB", "AJE", "RJE", "ECL", "CAS", "MUS", "SQL", "PDF", "LLM", "API", "UUID"}


def _has_ident(text: Any) -> bool:
    return isinstance(text, str) and any(w not in _TERMS for w in _IDENT.findall(text))


def _text_ok(old: Any, new: Any) -> bool:
    return _same(old, new) or (_has_ident(old) and isinstance(new, str) and not _has_ident(new))


def _record_ok(old: Record, new: Record) -> bool:
    if not (_same(old[:2], new[:2]) and _text_ok(old[3], new[3]) and _text_ok(old[4], new[4])):
        return False
    if len(old[2]) != len(new[2]):
        return False
    return all(a.keys() == b.keys() and all(_text_ok(a[k], b[k]) if k == "key" else _same(a[k], b[k]) for k in a)
               for a, b in zip(old[2], new[2]))


def _by_key(records: list[Record]) -> dict[str, list[Record]]:
    out: dict[str, list[Record]] = {}
    for rec in records:
        out.setdefault(rec[0], []).append(rec)
    return out


def check_superset(old: list[Record], new: list[Record]) -> None:
    old_k, new_k = _by_key(old), _by_key(new)
    missing = sorted(set(old_k) - set(new_k))
    assert not missing, f"新写入方少写了旧键：{missing[:5]}"
    for key, recs in old_k.items():
        assert len(new_k[key]) == len(recs), f"同键记录条数变了：{key} 旧 {len(recs)} 新 {len(new_k[key])}"
        for o, n in zip(recs, new_k[key]):
            assert _record_ok(o, n), f"同一键记录不同：{key}\n旧={o}\n新={n}"
    extra = sorted(k for k in set(new_k) - set(old_k) if not _is_registered_new_key(k))
    assert not extra, f"新增键不在任务 8.1 登记的前缀内：{extra[:5]}"


# ── 数据生成 ────────────────────────────────────────────────────────────────────

# 三分之一是 0：全零行 / 合计 0 是新旧判定最容易分叉的地方
amount = st.one_of(st.just(0), st.integers(-10**8, 10**8).map(lambda x: x / 100),
                   st.integers(0, 10**7).map(lambda x: x / 100))
rate = st.sampled_from([0, 0.03, 0.05, 0.5, 1, "", "abc"])
date = st.sampled_from(["", "2024-06-30", "2025-03-01", "2025-12-31", "2026-02-15", "无效日期"])
rid = st.integers(0, 6).map(lambda i: f"r{i}")  # 小范围 ⇒ 时有重复 rowId
_CAT_NAMES = {"fixed-bank": "银行承兑汇票", "fixed-commercial": "商业承兑汇票", "fixed-finance": "财务公司承兑汇票",
              "dynamic-lc": "信用证", "dynamic-x1": "国内保理票据"}
_SLUGS = ("bank", "commercial", "c-finance", "c-lc", "c-x1", "c-ghost")
_NOTE_TYPES = ("银行承兑汇票", "商业承兑汇票", "财务公司承兑汇票", "信用证", "", "不存在的种类")
_BD_FIELDS = ("priorUnadjusted", "priorAje", "priorRje", "currentProvision", "currentRecovery",
              "currentReversal", "currentWriteOff", "currentOther", "currentAje", "currentRje")


def _amounts(fields) -> st.SearchStrategy[dict]:
    return st.fixed_dictionaries({f: amount for f in fields})


cat_row = st.sampled_from(sorted(_CAT_NAMES)).flatmap(
    lambda r: _amounts(m._CAT_INPUT_FIELDS).map(lambda a: {"rowId": r, "category": _CAT_NAMES[r], **a}))
adj_row = st.tuples(st.sampled_from(m.EDITABLE_SECTIONS), st.sampled_from(_SLUGS)).flatmap(
    lambda t: _amounts([c for _, c in m.VALUE_FIELD_MAP]).map(
        lambda a: {"rowId": f"{t[0]}-{t[1]}", "label": t[1], "source": "manual", **a}))
bd_row = st.tuples(st.sampled_from(_NOTE_TYPES), st.integers(0, 9)).flatmap(
    lambda t: _amounts(_BD_FIELDS).map(lambda a: {"rowId": f"bd-{t[1]}", "label": f"明细{t[1]}", "noteType": t[0], **a}))
interest_row = st.fixed_dictionaries({
    "rowId": rid, "noteType": st.sampled_from(_NOTE_TYPES), "faceValue": amount, "discountRate": rate,
    "bookedInterest": amount, "maturityDate": date, "discountDate": date,
    "rowType": st.sampled_from(["", "", "summary"])})
ecl_row = st.fixed_dictionaries({"id": rid, "debtor": st.sampled_from(["甲", "乙", ""]), "balance": amount,
                                 "lossRate": rate, "actualProvision": amount})
reversal_row = st.fixed_dictionaries({"id": rid, "unitName": st.sampled_from(["甲", ""]),
                                      "reversalAmount": amount, "priorProvisionAmount": amount})
writeoff_row = st.fixed_dictionaries({"id": rid, "unitName": st.sampled_from(["丙", ""]), "writeoffAmount": amount})
pledge_row = st.fixed_dictionaries({"rowId": rid, "drawer": st.sampled_from(["丁", ""]),
                                    "noteAmount": amount, "pledgeAmount": amount})
entry_row = st.one_of(
    st.fixed_dictionaries({"rowId": rid, "category": st.sampled_from(["AJE", "RJE", "账项调整", "报表调整", ""]),
                           "accountName": st.sampled_from(["应收票据", "坏账准备"]),
                           "debitAmount": amount, "creditAmount": amount}),
    st.fixed_dictionaries({"amount": amount, "type": st.sampled_from(["AJE", "RJE"]),
                           "debitAccount": st.sampled_from(["应收票据", ""]),
                           "creditAccount": st.sampled_from(["应收账款", ""])}))
memo_row = st.fixed_dictionaries({
    "rowId": rid, "noteNumber": st.sampled_from(["N1", "N2", ""]), "amount": amount, "receivedDate": date,
    "status": st.sampled_from(["背书", "贴现", "到期承兑", "未到期", "已背书", "持有", ""]),
    "maturityDate": date, "transferDate": date})
sampling_row = st.fixed_dictionaries({
    "rowId": rid, "amount": amount,
    "existenceCheck": st.sampled_from(["", "已核实", "未核实", "不适用"]),
    "accuracyCheck": st.sampled_from(["", "一致", "金额不一致", "不适用"]),
    "appropriatenessCheck": st.sampled_from(["", "恰当", "不恰当", "不适用"])})
endorse_row = st.fixed_dictionaries({"rowId": rid, "billAmount": amount,
                                     "isDerecognized": st.sampled_from(["是", "否", "", " 是"]),
                                     "rowType": st.sampled_from(["", "", "summary"])})

#: (条目, 行策略)；随机取其中一部分表放数据
_TABLES = (
    (m.ADJ_ROWS_KEY, adj_row), (m.BD_INDIVIDUAL_KEY, bd_row), (m.BD_PORTFOLIO_KEY, bd_row),
    ("D1-interest-rows", interest_row), ("D1-ecl-individual-rows", ecl_row), ("D1-ecl-portfolio-rows", ecl_row),
    ("D1-writeoff-reversal-rows", reversal_row), ("D1-writeoff-writeoff-rows", writeoff_row),
    ("D1-pledge-rows", pledge_row), ("D1-entry-rows", entry_row), ("D1-sampling-vouching-rows", sampling_row),
    ("D1-endorse-discount-rows", endorse_row), ("D1-endorse-transfer-rows", endorse_row),
)


def _resp(items: dict[str, Any]) -> dict:
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


@st.composite
def d1_case(draw) -> tuple[dict, dict, list, str | None]:
    items: dict[str, Any] = {m.CAT_ROWS_KEY: draw(st.lists(cat_row, max_size=5))}
    for key, row in _TABLES:
        if draw(st.booleans()):
            items[key] = draw(st.lists(row, max_size=4))
    if draw(st.booleans()):
        items["D1-memo-rows"] = {"bankRows": draw(st.lists(memo_row, max_size=3)),
                                 "commercialRows": draw(st.lists(memo_row, max_size=3))}
        items["D1-memo-cutoff-date"] = draw(date)
    if draw(st.booleans()):
        items["D1-sampling-tolerable-rate"] = draw(st.sampled_from(["0.05", "0.1", "", "0"]))
    # 四表种子：取部分 D1-2 行原样作种子（「取自四表」分支）
    seeds = {m.CAT_ROWS_KEY: {r["rowId"]: {"row": r, "leaves": [{"code": "1121.01", "name": "应收票据", "opening": 1,
                                                                  "debit": 2, "credit": 3, "closing": 0}]}
                              for r in items[m.CAT_ROWS_KEY] if draw(st.booleans())}}
    groups: list[dict] = []
    if draw(st.booleans()):  # 已审批调整分录带入台账
        slug = draw(st.sampled_from(("bank", "commercial", "c-lc")))
        items["D1-adj-central-applied"] = {"g1": {"rowKey": f"gross-{slug}", "field": "current-aje",
                                                  "amount": draw(amount), "by": "backend"}}
        groups = [{"group_id": "g1", "no": "AJE-001"}]
    return _resp(items), seeds, groups, draw(st.sampled_from((None, "soe", "listed")))


#: 每张表都有数据、每条旧记录路径都会走到的固定用例（变异检验与 @example 共用）
RICH = (_resp({
    m.CAT_ROWS_KEY: [
        {"rowId": "fixed-bank", "category": "银行承兑汇票", "priorUnadjusted": 1000, "currentIncrease": 800,
         "currentDecrease": 300, "currentAje": 50},
        {"rowId": "dynamic-lc", "category": "信用证", "priorUnadjusted": 200, "currentIncrease": 100}],
    m.ADJ_ROWS_KEY: [{"rowId": "gross-bank", "label": "银行承兑汇票", "source": "manual", "currentRje": 20}],
    m.BD_PORTFOLIO_KEY: [{"rowId": "p1", "label": "组合", "noteType": "银行承兑汇票", "priorUnadjusted": 10,
                          "currentProvision": 5, "currentReversal": 2}],
    m.BD_INDIVIDUAL_KEY: [{"rowId": "i1", "label": "单项", "noteType": "信用证", "currentProvision": 3}],
    "D1-interest-rows": [{"rowId": "t1", "noteType": "银行承兑汇票", "faceValue": 100000, "discountRate": 0.03,
                          "bookedInterest": 200, "maturityDate": "2026-02-15", "discountDate": "2025-12-01"}],
    "D1-ecl-individual-rows": [{"id": "e1", "debtor": "甲", "balance": 500, "lossRate": 0.5, "actualProvision": 200}],
    "D1-ecl-portfolio-rows": [{"id": "e2", "debtor": "乙", "balance": 1500, "lossRate": 0.05, "actualProvision": 70}],
    "D1-writeoff-reversal-rows": [{"id": "w1", "unitName": "甲", "reversalAmount": 30, "priorProvisionAmount": 50}],
    "D1-writeoff-writeoff-rows": [{"id": "w2", "unitName": "丙", "writeoffAmount": 40}],
    "D1-pledge-rows": [{"rowId": "q1", "drawer": "丁", "noteAmount": 600, "pledgeAmount": 400}],
    "D1-entry-rows": [{"rowId": "a1", "category": "AJE", "accountName": "应收票据", "debitAmount": 50, "creditAmount": 0},
                      {"amount": 20, "type": "RJE", "debitAccount": "应收票据", "creditAccount": "应收账款"}],
    "D1-memo-rows": {"bankRows": [{"rowId": "n1", "noteNumber": "N1", "amount": 300, "receivedDate": "2024-06-30",
                                   "status": "背书", "maturityDate": "2026-02-15", "transferDate": "2025-03-01"}],
                     "commercialRows": [{"rowId": "n2", "noteNumber": "N2", "amount": 100, "receivedDate": "2025-03-01",
                                         "status": "持有", "maturityDate": "2026-02-15", "transferDate": ""}]},
    "D1-memo-cutoff-date": "2025-12-31",
    "D1-sampling-vouching-rows": [{"rowId": "s1", "amount": 900, "existenceCheck": "已核实",
                                   "accuracyCheck": "金额不一致", "appropriatenessCheck": "恰当"}],
    "D1-sampling-tolerable-rate": "0.05",
    "D1-endorse-discount-rows": [{"rowId": "d1", "billAmount": 250, "isDerecognized": "否"}],
    "D1-endorse-transfer-rows": [{"rowId": "d2", "billAmount": 120}],
    "D1-adj-central-applied": {"g1": {"rowKey": "gross-bank", "field": "current-aje", "amount": 30, "by": "backend"}},
}), {m.CAT_ROWS_KEY: {}}, [{"group_id": "g1", "no": "AJE-001"}], "soe")


# ── 性质 ────────────────────────────────────────────────────────────────────────

# Feature: formula-center-generalization-and-coverage, Property 9: 写入集合只增
@settings(max_examples=5, deadline=None)
@given(case=d1_case())
@example(case=RICH)
def test_new_writers_only_add_records(case):
    """**Validates: Requirements 8.2**"""
    responses, seeds, groups, variant = case
    check_superset(old_records(responses, seeds, groups), new_records(responses, seeds, groups, variant))


def test_rich_case_covers_every_old_writer_path():
    """固定用例让旧写入方的每类记录都出现（否则下面的变异检验会空转），且新写入方确有新增键。"""
    responses, seeds, groups, variant = RICH
    old_items = {_KEY.match(r[0])["item"] for r in old_records(responses, seeds, groups)}
    assert {m.CAT_ROWS_KEY, m.ADJ_ROWS_KEY, m.BD_PORTFOLIO_KEY, m.BD_INDIVIDUAL_KEY, "D1-interest-rows",
            "D1-ecl-individual-rows", "D1-ecl-portfolio-rows", "D1-writeoff-reversal-rows",
            "D1-writeoff-writeoff-rows", "D1-pledge-rows", "D1-entry-rows", "D1-memo-rows",
            "D1-sampling-vouching-rows"} <= old_items
    new = {r[0] for r in new_records(responses, seeds, groups, variant)}
    added = new - {r[0] for r in old_records(responses, seeds, groups)}
    assert added and all(_is_registered_new_key(k) for k in added)
    assert any(":D1-note-" in k for k in added) and any(":D1-endorse-total:" in k for k in added)


# ── 防空转：参考副本是基准原文、不是生产函数 ──────────────────────────────────────

_REF_SWAPS = {
    ref_dvs: [("from tests.formula_hub._d1_disclosure_extract_ref_3dabfe846 import adjudication_totals",
               "from app.services.formula_hub.d1_disclosure_extract import adjudication_totals"),
              ("from tests.formula_hub._d1_disclosure_extract_ref_3dabfe846 import provision_gap",
               "from app.services.formula_hub.d1_disclosure_extract import provision_gap")],
    ref_cvs: [("from tests.formula_hub._checklist_aggregates_ref_3dabfe846 import (",
               "from app.services.formula_hub.checklist_aggregates import (")],
    ref_agg: [("from tests.formula_hub._checklist_value_sources_ref_3dabfe846 import (",
               "from app.services.formula_hub.checklist_value_sources import ("),
              ("from tests.formula_hub._d1_value_bindings_ref import label_ref",
               "from app.services.formula_hub.d1_value_bindings import label_ref"),
              ("from tests.formula_hub._checklist_value_sources_ref_3dabfe846 import _compute_d1_memo_row",
               "from app.services.formula_hub.checklist_value_sources import _compute_d1_memo_row"),
              ("from tests.formula_hub import _d1_disclosure_extract_ref_3dabfe846 as disc",
               "from app.services.formula_hub import d1_disclosure_extract as disc"),
              ("from tests.formula_hub._d1_value_sources_ref_3dabfe846 import adj_value_key",
               "from app.services.formula_hub.d1_value_sources import adj_value_key")],
}


def _text(path: str | Path) -> str:
    # core.autocrlf=true 且 .gitattributes 未给 eol=lf ⇒ Windows 检出为 CRLF；原文 blob 是 LF，故先 LF 归一
    return Path(path).read_bytes().decode("utf-8").replace("\r\n", "\n")


@pytest.mark.parametrize("mod", list(_REF_SWAPS), ids=lambda m_: m_.__name__.rsplit(".", 1)[-1])
def test_reference_is_verbatim_copy(mod):
    text = _text(mod.__file__)
    assert "3dabfe846" in text
    header, body = text.split("# ---- 以下为原文 ----\n", 1)
    declared = re.search(r"原文 sha256 = ([0-9a-f]{64})", header).group(1)
    for ref_line, orig_line in _REF_SWAPS[mod]:
        assert body.count(ref_line) == 1, ref_line
        body = body.replace(ref_line, orig_line)
    assert hashlib.sha256(body.encode("utf-8")).hexdigest() == declared
    assert "from app.services.formula_hub.checklist_aggregates" not in _text(ref_cvs.__file__)
    assert "checklist_d1_totals" not in body and "d1_note_value_sources" not in body


_BACKEND = Path(__file__).resolve().parents[2]
#: 参考副本仍直接引用的生产依赖在基准提交 3dabfe846 的内容 sha256（LF）；``linkage_d1`` 自基准起只改了
#: ``_save_provenance``（写库挂钩，参考副本不调用），比对时按 AST 剔掉该函数
_SHARED_SHA256 = {
    "app/services/formula_hub/d1_adjustment_bringin.py":
        "c62d0d7d833a6aa46a7ddfa4f24edb40f9f9417cb77b8a96d0964831341c6bb7",
    "app/services/formula_hub/formula_meta.py": "a78235ebe35668332882263b7b81f29ff658e94934fa4a05d03527ea3de590ec",
    "app/services/formula_push/js_compat.py": "4f7ea9b65bf08b044f1491ac5d0525558ab0a36e4a7542c2f74e4cfb69f8a893",
}
#: ``value_provenance`` 自基准起只改了 ``_unadjusted_inputs``（试算表值来源的输入明细，只被本模块 ``_record`` 调用，
#: 参考副本不调用）：2026-12-22 余额表借贷分列负数修复，改为与 ``recalc_unadjusted`` 同一表达式 ``signed_balance_expr``。
#: 比对时按 AST 剔掉该函数；值 = 基准提交内容剔掉同一函数（整文件旧值 b3eda207…dd990d587 = 基准提交内容）
_VALUE_PROVENANCE_SHA256_WITHOUT_UNADJUSTED_INPUTS = "9d5c5f8f83de5fdd9f9d4626a1f2fac44adb8f00746a4545ec3e405ed3ba142c"
#: 2026-12-15 spec consol-note-d1-refresh-integrity 任务 4：``link_d1`` 加「同步结果与库里相同就不写」+ ``_same_json``
#: （写入路径，参考副本不调用这两个函数；原值 d50698ee…941e71 = 基准提交内容）
#: 2026-12-15 同 spec 待决策 D-3：有明细的种类未审数跟随明细（``detail_slugs`` / ``follows_detail`` / 同步记
#: ``replacedManual`` / ``replaced_notices``）。这是用户拍板的口径变更，参考副本与新写入方都经同一 ``m`` 读取，
#: 超集比较两侧同口径（上一值 84008b62…a2b8fe7d）
#: 2026-12-15 D-3 收尾：原值「有明细」改为 D1-2 该种类有非零录入金额（新增 ``gross_detail_slugs``，全 0 骨架行不算），
#: 同为口径变更、两侧同经 ``m``（上一值 35059a36…b1689b53）
_LINKAGE_D1_SHA256_WITHOUT_SAVE_PROVENANCE = "7eb16e794c824e0236108e3e61e7df56bfbc5628058467846bd62a4450eac6ef"


def _without_function(text: str, name: str) -> str:
    import ast

    lines = text.split("\n")
    node = next(n for n in ast.parse(text).body if getattr(n, "name", None) == name)
    return "\n".join(lines[: node.lineno - 1] + lines[node.end_lineno:])


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


@pytest.mark.parametrize("rel", list(_SHARED_SHA256))
def test_shared_deps_unchanged(rel):
    """参考副本借用的生产模块自基准提交起未变（否则「旧写入方」已不是旧的）；变了就把该文件也拷成参考副本。"""
    assert _sha(_text(_BACKEND / rel)) == _SHARED_SHA256[rel]


def test_shared_linkage_d1_pure_part_unchanged():
    assert ref_dvs.m is m  # 借用的就是生产 linkage_d1
    assert "_save_provenance" not in _text(ref_dvs.__file__) + _text(ref_agg.__file__)
    assert _sha(_without_function(_text(m.__file__), "_save_provenance")) == _LINKAGE_D1_SHA256_WITHOUT_SAVE_PROVENANCE


def test_shared_value_provenance_unchanged_except_unadjusted_inputs():
    """参考副本借用的 value_provenance 函数（wp_value_key / upsert_values / build_record …）自基准起未变。"""
    assert "_unadjusted_inputs" not in _text(ref_dvs.__file__) + _text(ref_cvs.__file__) + _text(ref_agg.__file__)
    text = _text(_BACKEND / "app/services/formula_hub/value_provenance.py")
    assert _sha(_without_function(text, "_unadjusted_inputs")) == _VALUE_PROVENANCE_SHA256_WITHOUT_UNADJUSTED_INPUTS


def test_chinese_exemption_is_narrow():
    """中文化豁免只放行「旧文字含英文标识符 → 新文字不含」；中文改中文、改值、改 source_ref 都红。"""
    key = f"wp:{WP}:D1-pledge-rows:q1:noteAmount"
    atom = {"kind": "WP_ROW", "key": "Σmax(借,贷)", "value": 1.0, "source_ref": None}
    rec = (key, 1.0, [atom], "标签 ECL", "checklist_compute:D1-pledge-rows")
    check_superset([rec], [(key, 1.0, [{**atom, "key": "Σ借贷较大者"}], "标签 ECL", "检查表逐行重算")])
    for bad in ((key, 1.0, [atom], "标签 ECL", "checklist_compute2:x"),  # 新文字仍含英文
                (key, 1.0, [atom], "标签 ECL 改", rec[4]),  # 中文改中文（白名单 ECL 不算英文）
                (key, 1.0, [{**atom, "value": 2.0}], rec[3], rec[4]),
                (key, 1.0, [{**atom, "source_ref": "x"}], rec[3], rec[4]),
                (key, 1.01, [atom], rec[3], rec[4])):
        with pytest.raises(AssertionError):
            check_superset([rec], [bad])


def test_reference_is_independent():
    assert ref_dvs.all_records is not dvs.all_records and ref_cvs.records is not cvs.records
    assert ref_agg._field_label is not agg._field_label
    assert ref_cvs._aggregate_d1_pledge.__module__ == ref_agg.__name__
    assert ref_agg.label_ref.__module__ == "tests.formula_hub._d1_value_bindings_ref"


# ── 进程内变异：改内存源码文本 exec 成新模块，不写磁盘 ─────────────────────────────


def _mutant(module, old: str, new: str, mp: pytest.MonkeyPatch) -> types.ModuleType:
    src = _text(module.__file__)
    assert src.count(old) == 1, f"变异靶点须恰好一处：{old!r}"
    mod = types.ModuleType(f"{module.__name__}_mutant")
    mod.__file__ = module.__file__
    mp.setitem(sys.modules, mod.__name__, mod)  # dataclass 装饰时按 __module__ 查 sys.modules
    exec(compile(src.replace(old, new), module.__file__, "exec"), mod.__dict__)
    return mod


_MUTATIONS = {
    "删一类旧记录（D1-12 质押聚合）": (cvs, "out.extend(_aggregate_d1_pledge(wp_id, responses))", "pass"),
    "删一条旧记录（审定表审定格）": (dvs, 'out.append((adj_value_key(wp_id, section, slug, period, "aud"), values["aud"],',
                              'False and out.append((adj_value_key(wp_id, section, slug, period, "aud"), values["aud"],'),
    "改一个旧值（明细期末未审 +0.01）": (dvs, "value = round(_detail_value(item, raw), 2)",
                                "value = round(_detail_value(item, raw), 2) + 0.01"),
    "改一个旧标签（明细行展示名）": (dvs, '{name} · 期末未审"', '{name} · 期末未审数"'),
    "改一个旧输入原子（质押金额）": (cvs, '_amount_atom("WP_ROW", "质押金额", pledge_amount)',
                              '_amount_atom("WP_ROW", "质押额", pledge_amount)'),
    "新键越界（汇总条目改名）": (dvs, 'SUMMARY_KEY = "D1-adj-summary"', 'SUMMARY_KEY = "D1-adj-summarx"'),
}


@pytest.mark.parametrize("name", list(_MUTATIONS))
def test_mutation_is_caught(name, monkeypatch):
    module, old, new = _MUTATIONS[name]
    mutant = _mutant(module, old, new, monkeypatch)
    kw = {"dvs_mod": mutant} if module is dvs else {"cvs_mod": mutant}
    responses, seeds, groups, variant = RICH
    check_superset(old_records(responses, seeds, groups), new_records(responses, seeds, groups, variant))
    with pytest.raises(AssertionError):
        check_superset(old_records(responses, seeds, groups), new_records(responses, seeds, groups, variant, **kw))
