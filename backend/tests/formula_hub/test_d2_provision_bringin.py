"""D2：已审批 1231-02 坏账准备调整 → D2-3 目标行（spec adjustment-detail-dimensions）。

判据：①只按维度定目标（往来单位 → 单项子行、账龄段 → 账龄组合子行、类别 → 客户类型子行、只有计提方式且该区没子行 → 小计行），
不猜 ②贷方为正（补提为正）③写 AJE / RJE 并重算该行与小计 ④台账防重复、撤回冲回 ⑤有子行却只给计提方式 ⇒ 不分配。
"""
from __future__ import annotations

import json

from app.services.formula_hub import d2_provision_bringin as p

SEGMENTS = [("within1", "1年以内", 0), ("y1to2", "1-2年", 366)]


def _row(row_id, label, sub=True, **amounts):
    row = {"rowId": row_id, "label": label, "isSubRow": sub, "isFixed": not sub,
           **{f: 0 for f in p.NUMERIC_FIELDS}, **amounts}
    p.recalc_row(row)
    return row


def _remarks(ledger=None, customer=None):
    individual = [_row("i1", "阜阳市人民医院", priorUnadjusted=100), _row("fixed-individual", "按单项计提小计", sub=False)]
    aging = [_row("a1", "1年以内", priorUnadjusted=50), _row("a2", "1-2年", priorUnadjusted=20),
             _row("fixed-aging", "账龄组合小计", sub=False)]
    p.recalc_fixed(individual)
    p.recalc_fixed(aging)
    out = {p.ITEMS["individual"]: json.dumps(individual, ensure_ascii=False),
           p.ITEMS["aging"]: json.dumps(aging, ensure_ascii=False),
           p.ITEMS["customer-type"]: json.dumps(customer if customer is not None
                                                else [_row("fixed-customer-type", "客户类型组合小计", sub=False)],
                                                ensure_ascii=False)}
    if ledger is not None:
        out[p.LEDGER_ITEM] = ledger
    return out


def _group(gid, parts, typ="aje"):
    # load_approved_groups 的净额口径 = Σ借 − Σ贷；补提坏账是贷方 ⇒ 负数
    return {"group_id": gid, "type": typ, "no": gid.upper(), "names": ["坏账准备-应收账款"], "descriptions": [],
            "net": sum(x["net"] for x in parts), "parts": parts}


def _rows(writes, category):
    return {r["rowId"]: r for r in json.loads(writes[p.ITEMS[category]])}


def test_counterparty_and_aging_dims_hit_the_sub_rows_and_subtotals_follow() -> None:
    writes, results = p.plan(_remarks(), [
        _group("g1", [{"net": -8, "dims": {"counterparty": "阜阳市人民医院"}, "names": []}]),
        _group("g2", [{"net": -5, "dims": {"classification": "账龄组合", "aging": "1-2年"}, "names": []}]),
    ], SEGMENTS)
    ind, aging = _rows(writes, "individual"), _rows(writes, "aging")
    assert ind["i1"]["currentAje"] == 8 and ind["i1"]["currentAudited"] == 108, "补提 8 ⇒ 坏账准备 +8"
    assert ind["fixed-individual"]["currentAje"] == 8, "小计跟着子行"
    assert aging["a2"]["currentAje"] == 5 and aging["fixed-aging"]["currentAudited"] == 75
    assert {r["status"] for r in results} == {"applied"}
    ledger = json.loads(writes[p.LEDGER_ITEM])
    assert ledger["g1"]["parts"] == [{"rowKey": "individual:i1", "field": "currentAje", "amount": 8}]


def test_no_dims_or_ambiguous_dims_are_not_guessed() -> None:
    writes, results = p.plan(_remarks(), [
        _group("none", [{"net": -3, "dims": {}, "names": []}]),
        _group("cls", [{"net": -3, "dims": {"classification": "账龄组合"}, "names": []}]),
        _group("seg", [{"net": -3, "dims": {"aging": "9年"}, "names": []}]),
    ], SEGMENTS)
    by = {r["group_id"]: r for r in results}
    assert writes == {} and {r["status"] for r in results} == {"skipped"}
    assert "不猜" in by["none"]["reason"] and "有子行" in by["cls"]["reason"] and "9年" in by["seg"]["reason"]


def test_missing_sub_row_is_inserted_before_the_subtotal_and_removed_on_revoke() -> None:
    group = _group("g1", [{"net": -6, "dims": {"counterparty": "新单项客户"}, "names": []}])
    writes, results = p.plan(_remarks(), [group], SEGMENTS)
    rows = json.loads(writes[p.ITEMS["individual"]])
    assert [r["label"] for r in rows] == ["阜阳市人民医院", "新单项客户", "按单项计提小计"]
    assert rows[1]["currentAje"] == 6 and rows[2]["currentAje"] == 6 and results[0]["inserted"] == ["新单项客户"]
    state = {**_remarks(writes[p.LEDGER_ITEM]), p.ITEMS["individual"]: writes[p.ITEMS["individual"]]}
    reverted, _r = p.plan(state, [], SEGMENTS)
    assert "新单项客户" not in [r["label"] for r in json.loads(reverted[p.ITEMS["individual"]])]
    # 该区只录了小计（没子行）⇒ 不插子行（插了小计会改按子行求和，冲掉已录小计）
    filled = [_row("fixed-customer-type", "客户类型组合小计", sub=False, priorUnadjusted=9)]
    _w, results = p.plan(_remarks(customer=filled), [_group("g2", [{"net": -1, "dims": {"category": "公立医院"},
                                                                         "names": []}])], SEGMENTS)
    assert results[0]["status"] == "skipped" and "只录了小计" in results[0]["reason"]


def test_classification_only_writes_the_subtotal_when_the_section_has_no_sub_rows() -> None:
    writes, _r = p.plan(_remarks(), [_group("g1", [{"net": -4, "dims": {"classification": "客户类型组合"}, "names": []}],
                                            typ="rje")], SEGMENTS)
    assert _rows(writes, "customer-type")["fixed-customer-type"]["currentRje"] == 4


def test_ledger_prevents_duplicates_and_revoke_reverts() -> None:
    group = _group("g1", [{"net": -8, "dims": {"counterparty": "阜阳市人民医院"}, "names": []}])
    writes, _r = p.plan(_remarks(), [group], SEGMENTS)
    state = {**_remarks(writes[p.LEDGER_ITEM]), p.ITEMS["individual"]: writes[p.ITEMS["individual"]]}
    assert p.plan(state, [group], SEGMENTS)[0] == {}, "台账已有 ⇒ 不重复带入"
    reverted, results = p.plan(state, [], SEGMENTS)
    assert _rows(reverted, "individual")["i1"]["currentAje"] == 0 and results[0]["status"] == "reverted"
    manual = _remarks(json.dumps({"g1": {"by": "manual", "allocations": []}}))
    assert p.plan(manual, [group], SEGMENTS)[0] == {}, "手工带入过的组不动"


def test_ledger_entry_whose_target_row_is_gone_is_voided_and_reapplied() -> None:
    """D2-3 重新导入（子行 rowId 变了）⇒ 台账的目标行不在：作废并按当前行重新带入，不再静默丢掉调整。"""
    grp = [_group("g2", [{"net": -5, "dims": {"classification": "账龄组合", "aging": "1-2年"}, "names": []}])]
    writes, _r = p.plan(_remarks(), grp, SEGMENTS)
    state = _remarks(ledger=writes[p.LEDGER_ITEM])
    aging = [{**r, "rowId": "b2" if r["rowId"] == "a2" else r["rowId"]} for r in json.loads(state[p.ITEMS["aging"]])]
    state[p.ITEMS["aging"]] = json.dumps(aging, ensure_ascii=False)
    again, results = p.plan(state, grp, SEGMENTS)
    assert _rows(again, "aging")["b2"]["currentAje"] == 5
    assert [r["status"] for r in results] == ["reverted", "applied"] and "不在明细里" in results[0]["reason"]
