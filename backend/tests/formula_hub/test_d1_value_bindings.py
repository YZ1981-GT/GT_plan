"""D1 值绑定登记守卫（spec d1-formula-center-value-and-binding-closure 任务 4.2，R3.3 / R3.4 / R3.5）。

``d1_value_bindings.BINDINGS`` 是「元数据 id ↔ 值来源键」的唯一登记。本守卫断言：

1. 每条 ``meta_id`` 在 ``backend/data/formula_meta/d1.json`` 里存在（R3.4）；
2. ``part`` 不为 None 时小于该条 ``name`` 按「 / 」拆分的段数（R3.4）；
3. 每条 ``(item, row, field)`` 在 D1 值来源产出里出现（R3.5）。产出 = ``checklist_value_sources.records``
   （检查表逐行 spec + 聚合器 + 合计）+ ``d1_value_sources.all_records``（审定表 / 明细 / 合计写入方）+
   ``d1_note_value_sources.records``（附注国企版）对同一夹具的记录；``"{前缀}*"`` 只匹配该前缀的逐行 row。
   ``row`` 匹配：``_aggregate`` 与字面值精确相等；含 ``{k}`` 的模板按前后缀匹配且实例键非空；``*`` 匹配任意
   **逐行** row（不含 ``_aggregate``：聚合值登记成逐行属于形状写错）；
4. ``labels_source=True`` 的 ``(item, field)`` 唯一（``label_ref`` 反查不歧义）；
5. 模块只 import 标准库白名单（ast 解析，R3.3）；
6. ``ADJ_ROWS_KEY`` 与 ``linkage_d1.ADJ_ROWS_KEY`` 相同（模块为保持只依赖标准库没有 import 它）。

断言逻辑都是接收 bindings / meta / 产出键集合的纯函数，变异用例在进程内构造改过的列表传入，不改磁盘。
"""
from __future__ import annotations

import ast
import dataclasses
import json
import uuid
from collections import Counter
from pathlib import Path

import pytest

from app.services.formula_hub import checklist_value_sources as cvs  # 先主模块再伴生模块（循环导入顺序）
from app.services.formula_hub import checklist_aggregates  # noqa: F401,I001
from app.services.formula_hub import d1_note_value_sources as nvs
from app.services.formula_hub import d1_value_bindings as vb
from app.services.formula_hub import d1_value_sources as dvs
from app.services.formula_hub import linkage_d1

BACKEND = Path(__file__).resolve().parents[2]
META_PATH = BACKEND / "data" / "formula_meta" / "d1.json"
MODULE_PATH = BACKEND / "app" / "services" / "formula_hub" / "d1_value_bindings.py"

#: 值绑定模块允许 import 的顶层模块（全部是标准库）
STDLIB_WHITELIST = frozenset({"__future__", "dataclasses", "typing"})

#: 允许 import 的同包纯标准库模块（按完整模块名逐个登记，不放宽到任意 app.* import）：
#: spec formula-center-generalization-and-coverage C4 把 ``Binding`` 与两个视图移到通用模块，本模块从那里重导出
#: （同一个类）；该模块自身只依赖标准库与 ``formula_subjects`` / ``formula_meta``，由
#: ``test_formula_subjects_registry.test_pure_modules_import_stdlib_only`` 用 ast 断言，传递依赖仍是纯标准库。
SAME_PACKAGE_PURE_MODULES = frozenset({"app.services.formula_hub.formula_value_bindings"})


def _allowed_from(module: str, names: list[str]) -> bool:
    if module in SAME_PACKAGE_PURE_MODULES:
        return True
    # ``from app.services.formula_hub import formula_value_bindings as _fvb``：父包 + 登记过的子模块名
    return bool(names) and all(f"{module}.{n}" in SAME_PACKAGE_PURE_MODULES for n in names)

Triple = tuple[str, str, str]


def _resp(**items) -> dict:
    return {k: {"remark": v if isinstance(v, str) else json.dumps(v, ensure_ascii=False), "conclusion": None}
            for k, v in items.items()}


#: 覆盖 D1 全部检查表来源（逐行 spec + 四个聚合器）与审定表两个票据种类段的最小数据
#: （与 ``test_d1_formula_text_single_source._D1_RESPONSES`` 同一份；内联以免跨测试目录 import）
_D1_RESPONSES = _resp(**{
    "D1-interest-rows": [{"rowId": "i1", "noteType": "银行承兑汇票", "faceValue": 1000, "discountRate": 0.03,
                          "discountDate": "2025-01-01", "maturityDate": "2025-03-01", "bookedInterest": 4}],
    "D1-ecl-individual-rows": [{"id": "e1", "debtor": "甲公司", "balance": 100, "lossRate": 0.1, "actualProvision": 5}],
    "D1-ecl-portfolio-rows": [{"id": "e2", "debtor": "按组合计提", "balance": 100, "lossRate": 0.1, "actualProvision": 5}],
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
    "D1-sampling-vouching-rows": [{"rowId": "s1", "amount": 100, "existenceCheck": "未核实"}],
    "D1-endorse-discount-rows": [{"rowId": "d1", "billAmount": 300, "isDerecognized": "否"}],
    "D1-endorse-transfer-rows": [{"rowId": "t1", "billAmount": 200}],
    # 2026-12-15：D1-3 客户明细 / D1-10 监盘 / D1-11 关联方（新绑定覆盖）
    "D1-cust-rows": [{"rowId": "cu1", "customerName": "甲客户", "priorUnadjusted": 100,
                      "currentIncrease": 50, "currentDecrease": 20,
                      "priorAje": 0, "priorRje": 0, "reclassification": 0, "currentAje": 0, "currentRje": 0}],
    "D1-inventory-rows": [{"rowId": "inv1", "amount": 500}],
    "D1-rp-rows": [{"rowId": "rp1", "partyName": "甲关联方", "openingBalance": 100, "debitOccurrence": 50,
                    "creditOccurrence": 20, "badDebtProvision": 5, "postHonored": 10}],
    # spec formula-center-generalization-and-coverage 任务 8.2：D1-2 / D1-4 明细（逐行审定、合计、按票据种类小计）
    "D1-cat-rows": [{"rowId": "fixed-bank", "category": "银行承兑汇票", "isFixed": True, "priorUnadjusted": 100,
                     "currentIncrease": 80, "currentDecrease": 30, "currentAje": 5}],
    "D1-bd-portfolio-rows": [{"rowId": "fixed-portfolio", "label": "按组合计提", "noteType": "银行承兑汇票",
                              "priorUnadjusted": 10, "currentProvision": 4, "currentReversal": 1}],
    "D1-bd-individual-rows": [{"rowId": "ind-1", "label": "甲公司", "noteType": "银行承兑汇票", "priorUnadjusted": 2}],
})
#: 附注分类表只在全部按组合计提、审定表坏账与 D1-4 对得上时取数 ⇒ 附注记录另用去掉单项行与审定表覆盖的一份
_NOTE_RESPONSES = {k: v for k, v in _D1_RESPONSES.items() if k != "D1-adj-rows"} | _resp(
    **{"D1-ecl-individual-rows": [], "D1-bd-individual-rows": [],
       # 2026-12-16：国企④组合计提明细需要分类表里有组合行
       "D1-disc-soe-class-end-rows": [
           {"rowId": "class-end-portfolio-bank", "label": "按组合计提-银行承兑汇票", "balance": 100, "provision": 5},
           {"rowId": "class-end-portfolio-commercial", "label": "按组合计提-商业承兑汇票", "balance": 50, "provision": 2},
       ]})


# ── 输入 ──────────────────────────────────────────────────────────────────────


def load_meta() -> dict[str, dict]:
    doc = json.loads(META_PATH.read_text(encoding="utf-8"))
    return {str(e["id"]): e for e in doc.get("entries") or [] if e.get("id")}


def _triples(records) -> set[Triple]:
    out: set[Triple] = set()
    for rec in records:
        parts = rec[0].split(":")
        assert len(parts) == 5 and parts[0] == "wp", f"值键不是 wp:{{wp}}:{{条目}}:{{行}}:{{字段}}：{rec[0]}"
        out.add((parts[2], parts[3], parts[4]))
    return out


def produced_triples(responses: dict = _D1_RESPONSES) -> set[Triple]:
    """三个写入方的产出：检查表（逐行 + 聚合 + 合计）、审定表 / 明细 / 合计（``all_records``）、附注（国企版）。"""
    wp_id = uuid.UUID(int=1)
    return (_triples(cvs.records(wp_id, responses, "D1")) | _triples(dvs.all_records(wp_id, responses, {}, []))
            | _triples(nvs.records(wp_id, _NOTE_RESPONSES, "soe")))


# ── 纯函数判据 ────────────────────────────────────────────────────────────────


def row_matches(pattern: str, row: str) -> bool:
    if pattern == vb.EACH_ROW:
        return row != vb.AGGREGATE_ROW
    if pattern.endswith(vb.EACH_ROW) and "{k}" not in pattern:  # 前缀通配 "{前缀}*"：只匹配该前缀的逐行
        return row != vb.AGGREGATE_ROW and row.startswith(pattern[:-1]) and len(row) > len(pattern) - 1
    if "{k}" in pattern:
        pre, post = pattern.split("{k}", 1)
        return row.startswith(pre) and row.endswith(post) and len(row) > len(pre) + len(post)
    return row == pattern


def missing_meta_ids(bindings, meta) -> list[str]:
    return [f"{b.item}.{b.field} → {b.meta_id}" for b in bindings if b.meta_id not in meta]


def part_out_of_range(bindings, meta) -> list[str]:
    out = []
    for b in bindings:
        if b.part is None or b.meta_id not in meta:
            continue
        segments = len(str(meta[b.meta_id].get("name") or "").split(" / "))
        if not 0 <= b.part < segments:
            out.append(f"{b.meta_id}[{b.part}]：name 只有 {segments} 段")
    return out


def unproduced(bindings, produced: set[Triple]) -> list[str]:
    return [f"{b.item}:{b.row}:{b.field}（{b.meta_id}）" for b in bindings
            if not any(item == b.item and field == b.field and row_matches(b.row, row)
                       for item, row, field in produced)]


def duplicate_label_sources(bindings) -> list[tuple[str, str]]:
    counts = Counter((b.item, b.field) for b in bindings if b.labels_source)
    return sorted(k for k, n in counts.items() if n > 1)


#: 显示单位合法取值（独立写一份，下面断言与模块常量一致）
UNITS = frozenset({"ratio", "bool", "count"})


def invalid_units(bindings) -> list[str]:
    return [f"{b.meta_id}.{b.field}: unit={b.unit!r}" for b in bindings if b.unit is not None and b.unit not in UNITS]


def non_stdlib_imports(source: str) -> list[str]:
    bad = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            bad += [a.name for a in node.names if a.name.split(".")[0] not in STDLIB_WHITELIST]
        elif isinstance(node, ast.ImportFrom):
            if node.level or (node.module or "").split(".")[0] not in STDLIB_WHITELIST:
                if not node.level and _allowed_from(node.module or "", [a.name for a in node.names]):
                    continue
                bad.append("." * node.level + (node.module or ""))
    return bad


# ── 守卫 ──────────────────────────────────────────────────────────────────────


def test_fixture_covers_every_bound_item():
    """夹具要真的产出每个登记条目，否则判据 3 对该条目无从判断。"""
    produced_items = {t[0] for t in produced_triples()}
    assert {b.item for b in vb.BINDINGS} - produced_items == set()


def test_meta_ids_exist():
    assert missing_meta_ids(vb.BINDINGS, load_meta()) == []


def test_parts_within_name_segments():
    assert part_out_of_range(vb.BINDINGS, load_meta()) == []


def test_bindings_appear_in_value_source_output():
    assert unproduced(vb.BINDINGS, produced_triples()) == []


def test_label_source_item_field_unique():
    assert duplicate_label_sources(vb.BINDINGS) == []


def test_units_are_valid():
    assert vb.UNITS == UNITS
    assert invalid_units(vb.BINDINGS) == []


def test_ratio_and_bool_bindings_registered():
    """比率 / 判定值登记了单位（前端据此显示百分比 / 是否，不按金额两位小数）。"""
    units = {(b.meta_id, b.field): b.unit for b in vb.BINDINGS if b.unit}
    assert units == {
        ("d1-12.pledge-ratio", "pledgeRatio"): "ratio",
        **{("d1-13.exception-rate", f"{k}ExceptionRate"): "ratio" for k in ("existence", "accuracy", "appropriateness")},
        ("d1-5.balance-check", "isBalanced"): "bool",
        ("d1-12.pledge-warning", "isPledgeWarning"): "bool",
        # 笔数按整数显示，不按金额两位小数（1 不显示成 1.00）
        ("d1-9.totals", "diffCount"): "count",
        ("d1-13.checked", "checkedCount"): "count",
        # 任务 8.2：附注按计提方法分类的比例 / 预期信用损失率
        ("note.class-derived-columns", "ratio"): "ratio",
        ("note.class-derived-columns", "lossRate"): "ratio",
        # 2026-12-15：D1-1 变动率 / D1-13 检查比例 / 国企④小计损失率
        **{("d1-1.change-rate", "change-rate"): "ratio"},
        **{("d1-13.inspection-ratios", f): "ratio"
           for f in ("debitInspectionRatio", "creditInspectionRatio", "endingInspectionRatio")},
        ("note.soe-portfolio-subtotals", "lossRate"): "ratio",
    }


def test_module_imports_stdlib_only():
    assert non_stdlib_imports(MODULE_PATH.read_text(encoding="utf-8")) == []


def test_adj_rows_key_matches_linkage():
    assert vb.ADJ_ROWS_KEY == linkage_d1.ADJ_ROWS_KEY


# ── 变异：改过的登记必须被检出 ────────────────────────────────────────────────


def _replace(of_meta: str, of_field: str | None = None, /, **changes):
    """把 BINDINGS 里第一条匹配 (of_meta[, of_field]) 的绑定换成改过的副本。"""
    out, done = [], False
    for b in vb.BINDINGS:
        if not done and b.meta_id == of_meta and (of_field is None or b.field == of_field):
            b, done = dataclasses.replace(b, **changes), True
        out.append(b)
    assert done, f"BINDINGS 里没有 {of_meta} {of_field or ''}"
    return out


MUTATIONS = {
    "meta_id 改错": (lambda: _replace("d1-9.discount-interest", meta_id="d1-9.no-such-id"), "meta"),
    "段号越界": (lambda: _replace("d1-12.totals", "pledgeAmountTotal", part=2), "part"),
    "段号为负": (lambda: _replace("d1-5.aje-rje-total", "rjeTotal", part=-1), "part"),
    "字段改成不产出的名字": (lambda: _replace("d1-9.discount-days", field="discountDayz"), "produced"),
    "审定表字段改成不产出的名字": (lambda: _replace("d1-1.gross-from-d1-2", field="current-unadjusted"), "produced"),
    "模板前缀写错": (lambda: _replace("d1-1.bad-debt-from-d1-4", row="provision-{k}"), "produced"),
    "聚合值登记成逐行": (lambda: _replace("d1-12.pledge-ratio", row=vb.EACH_ROW), "produced"),
    "逐行值登记成聚合": (lambda: _replace("d1-15.difference", row=vb.AGGREGATE_ROW), "produced"),
    "条目改成不产出的条目": (lambda: _replace("d1-7.ending-balance", item="D1-memo-row"), "produced"),
    "逐行前缀写错": (lambda: _replace("d1-1.net-value", row="nett-*"), "produced"),
    "标签来源重复": (lambda: [*vb.BINDINGS, dataclasses.replace(vb.BINDINGS[2], meta_id="d1-5.balance-check")],
                   "labels"),
    "单位写成未定义的取值": (lambda: _replace("d1-12.pledge-ratio", unit="percent"), "unit"),
}


@pytest.mark.parametrize("name", list(MUTATIONS))
def test_mutation_is_detected(name):
    build, check = MUTATIONS[name]
    bindings = build()
    meta = load_meta()
    found = {
        "meta": missing_meta_ids(bindings, meta),
        "part": part_out_of_range(bindings, meta),
        "produced": unproduced(bindings, produced_triples()),
        "labels": duplicate_label_sources(bindings),
        "unit": invalid_units(bindings),
    }[check]
    assert found, f"变异「{name}」未被检出"


@pytest.mark.parametrize("injected", [
    "from app.services.formula_hub import linkage_d1\n",
    "import json\n",  # 标准库但不在白名单：新增依赖要显式登记
    "from . import linkage_d1\n",
])
def test_mutation_import_outside_whitelist_is_detected(injected):
    source = MODULE_PATH.read_text(encoding="utf-8") + "\n" + injected
    assert non_stdlib_imports(source)
