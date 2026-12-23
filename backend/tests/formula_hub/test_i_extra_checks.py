"""I 循环 extra_checks 守卫测试（spec i-cycle-formula-second-tier-closure 波次 3，2026-12-18）。

覆盖 ``i_extra_checks.py`` 的十条勾稽：每条测 一致 / 不一致 / 缺数据不产出 三条路径 + 口径边界
（0.01 严格小于 / I2 的 0.01 小于等于 / I3·I4 的 0.005、小计行剔除、I2 行金额字段组新旧结构、
I6 审定合计行清单优先 / 标量兜底、VR-I6-01 三键缺失三态）；另钉 CHECK_BINDINGS 与 CHECK_* 常量
一致（同 ``test_d6_extra_checks.py`` 样板）。

口径（CHECKS_FINAL，2026-12-22 按代码实际行为更正）：五条 tb_diff 都比试算表审定数（``tb_rows`` 由
``load_tb_audited`` 构造）；I1/I3/I4/I6 页面差异行比的是 TB 未审数，I2 页面比审定数。
"""
from __future__ import annotations

import json

from app.services.formula_hub import i_extra_checks as x
from app.services.formula_hub.i1_value_bindings import SUBJECT_BINDINGS as I1_BINDINGS
from app.services.formula_hub.i2_value_bindings import SUBJECT_BINDINGS as I2_BINDINGS
from app.services.formula_hub.i3_value_bindings import SUBJECT_BINDINGS as I3_BINDINGS
from app.services.formula_hub.i4_value_bindings import SUBJECT_BINDINGS as I4_BINDINGS
from app.services.formula_hub.i6_value_bindings import SUBJECT_BINDINGS as I6_BINDINGS


def _hit(checks: list[dict], check_id: str) -> dict:
    hits = [c for c in checks if c["check_id"] == check_id]
    assert len(hits) == 1, f"{check_id} 产出 {len(hits)} 条"
    return hits[0]


def _none(checks: list[dict], check_id: str) -> None:
    assert not [c for c in checks if c["check_id"] == check_id], f"{check_id} 不该产出"


def _tb_row(code: str, ending: float, resolved: bool = True):
    return {"key": f"I-note-{code}", "is_total": False, "is_memo": False,
            "ending": ending, "ending_resolved": resolved}


def _rows_json(*rows) -> str:
    return json.dumps(list(rows), ensure_ascii=False)


# ── I1 ───────────────────────────────────────────────────────────────────────


def _i1_row(category="软件", audited=100.0, begin=0.0, increase=0.0, decrease=0.0, end=None):
    return {"rowId": f"r-{category}", "category": category, "beginBalance": begin,
            "increase": increase, "decrease": decrease, "endBalance": end if end is not None else begin,
            "audited": audited}


def _i1_entries(cost=None, amort=None, impair=None):
    out: dict = {}
    if cost is not None:
        out["I1-adj-cost-rows"] = _rows_json(*cost)
    if amort is not None:
        out["I1-adj-amort-rows"] = _rows_json(*amort)
    if impair is not None:
        out["I1-adj-impair-rows"] = _rows_json(*impair)
    return out


def _i1_full(audited=100.0):
    """三段各一行、三角全平（期末 = 期初+增−减）、审定 = 100。"""
    return _i1_entries(cost=[_i1_row("软件", audited=audited, begin=50.0, increase=60.0, decrease=10.0, end=100.0)],
                       amort=[_i1_row("摊销", audited=audited, begin=50.0, increase=60.0, decrease=10.0, end=100.0)],
                       impair=[_i1_row("减值", audited=audited, begin=50.0, increase=60.0, decrease=10.0, end=100.0)])


def test_i1_tb_diff_consistent():
    entries = _i1_full(audited=100.0)
    tb = [_tb_row("1701", 100.0), _tb_row("1702", 100.0), _tb_row("1703", 100.0)]
    hit = _hit(x.i1_subject_checks(entries, tb), x.CHECK_I1_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0 and hit["warn"] is False


def test_i1_tb_diff_mismatch():
    entries = _i1_full(audited=120.0)
    tb = [_tb_row("1701", 100.0), _tb_row("1702", 100.0), _tb_row("1703", 100.0)]
    hit = _hit(x.i1_subject_checks(entries, tb), x.CHECK_I1_TB_DIFF)
    assert hit["ok"] is False and hit["diff"] == 20.0


def test_i1_tb_diff_missing_skipped():
    # 任一段行清单缺 / 某码 TB 缺 / TB 未解析 ⇒ 不产出
    _none(x.i1_subject_checks(_i1_full(), [_tb_row("1701", 0.0), _tb_row("1702", 0.0)]), x.CHECK_I1_TB_DIFF)
    partial = _i1_entries(cost=[_i1_row()], amort=[_i1_row()])  # impair 段缺
    _none(x.i1_subject_checks(partial, [_tb_row("1701", 0.0), _tb_row("1702", 0.0), _tb_row("1703", 0.0)]),
          x.CHECK_I1_TB_DIFF)
    unresolved = [_tb_row("1701", 0.0), _tb_row("1702", 0.0, resolved=False), _tb_row("1703", 0.0)]
    _none(x.i1_subject_checks(_i1_full(), unresolved), x.CHECK_I1_TB_DIFF)
    _none(x.i1_subject_checks(_i1_full(), None), x.CHECK_I1_TB_DIFF)


def test_i1_triangle_balanced():
    entries = _i1_full()
    hit = _hit(x.i1_subject_checks(entries), x.CHECK_I1_TRIANGLE)
    assert hit["ok"] is True and hit["warn"] is False


def test_i1_triangle_imbalanced():
    entries = _i1_entries(cost=[_i1_row("软件", begin=0.0, increase=0.0, decrease=0.0, end=5.0)],
                          amort=[_i1_row()], impair=[_i1_row()])
    hit = _hit(x.i1_subject_checks(entries), x.CHECK_I1_TRIANGLE)
    assert hit["ok"] is False and hit["diff"] == 5.0


def test_i1_triangle_missing_skipped():
    _none(x.i1_subject_checks({}), x.CHECK_I1_TRIANGLE)  # 三段全缺
    # 坏 JSON 视为缺
    _none(x.i1_subject_checks({"I1-adj-cost-rows": "{bad", "I1-adj-amort-rows": "", "I1-adj-impair-rows": "[]"}),
          x.CHECK_I1_TRIANGLE)


def test_i1_subtotal_rows_not_double_counted():
    """小计行（isSubtotal / 名称「小计」）不计入合计（防旧数据双计）。"""
    entries = _i1_entries(
        cost=[_i1_row("软件", audited=100.0), {"rowId": "s", "category": "小计", "audited": 100.0,
                                               "isSubtotal": True}],
        amort=[_i1_row()], impair=[_i1_row()])
    tb = [_tb_row("1701", 100.0), _tb_row("1702", 100.0), _tb_row("1703", 100.0)]
    hit = _hit(x.i1_subject_checks(entries, tb), x.CHECK_I1_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0


# ── I2 ───────────────────────────────────────────────────────────────────────


def _i2_entries(rows=None, adj_rows=None):
    out: dict = {}
    if rows is not None:
        out["I2-1-rows"] = _rows_json(*rows)
    if adj_rows is not None:
        out["I2-3-rows"] = _rows_json(*adj_rows)
    return out


def test_i2_tb_diff_consistent_new_row_shape():
    entries = _i2_entries(rows=[{"rowId": "r1", "endUnadj": 90.0, "endAdj": 10.0}])
    hit = _hit(x.i2_subject_checks(entries, [_tb_row("1704", 100.0)]), x.CHECK_I2_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_i2_tb_diff_legacy_row_shape():
    entries = _i2_entries(rows=[{"rowId": "r1", "unadjusted": 90.0, "aje": 5.0, "rje": 5.0}])
    hit = _hit(x.i2_subject_checks(entries, [_tb_row("1704", 100.0)]), x.CHECK_I2_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_i2_tb_diff_boundary_inclusive():
    """判定 |diff| ≤ 0.01（前端 hasTbDiff 严格大于才告警）：恰 0.01 仍通过。"""
    entries = _i2_entries(rows=[{"rowId": "r1", "endUnadj": 100.01, "endAdj": 0.0}])
    hit = _hit(x.i2_subject_checks(entries, [_tb_row("1704", 100.0)]), x.CHECK_I2_TB_DIFF)
    assert hit["ok"] is True
    entries = _i2_entries(rows=[{"rowId": "r1", "endUnadj": 100.02, "endAdj": 0.0}])
    hit = _hit(x.i2_subject_checks(entries, [_tb_row("1704", 100.0)]), x.CHECK_I2_TB_DIFF)
    assert hit["ok"] is False


def test_i2_tb_diff_missing_skipped():
    _none(x.i2_subject_checks(_i2_entries(), [_tb_row("1704", 0.0)]), x.CHECK_I2_TB_DIFF)
    _none(x.i2_subject_checks(_i2_entries(rows=[{"rowId": "r1", "endUnadj": 1.0}]), None), x.CHECK_I2_TB_DIFF)


def test_i2_balance():
    entries = _i2_entries(adj_rows=[{"rowId": "a", "debitAmount": 100.0, "creditAmount": 100.0},
                                    {"rowId": "b", "debit": 50.0, "credit": 50.0}])  # 旧字段回退
    hit = _hit(x.i2_subject_checks(entries), x.CHECK_I2_BALANCE)
    assert hit["ok"] is True and hit["diff"] == 0.0
    entries = _i2_entries(adj_rows=[{"rowId": "a", "debitAmount": 100.0, "creditAmount": 90.0}])
    hit = _hit(x.i2_subject_checks(entries), x.CHECK_I2_BALANCE)
    assert hit["ok"] is False and hit["diff"] == 10.0
    _none(x.i2_subject_checks(_i2_entries()), x.CHECK_I2_BALANCE)  # 无分录行


# ── I3 ───────────────────────────────────────────────────────────────────────


def test_i3_tb_diff_consistent_and_tolerance():
    entries = {"I3-adj-rows": _rows_json({"rowId": "r1", "unadjusted": 100.0, "aje": 0.0, "rje": 0.0})}
    hit = _hit(x.i3_subject_checks(entries, [_tb_row("1711", 100.0)]), x.CHECK_I3_TB_DIFF)
    assert hit["ok"] is True
    assert "0.005" in hit["message"]  # 后端自选阈值须写明
    # 0.005 边界：恰 0.005 不通过（严格小于）。🔴 用 100.01 不用 100.005：双精度下
    # 100.005 − 100.0 = 0.0049999…（< 字面量 0.005），同 D4/D7 先例
    entries = {"I3-adj-rows": _rows_json({"rowId": "r1", "unadjusted": 100.01, "aje": 0.0, "rje": 0.0})}
    hit = _hit(x.i3_subject_checks(entries, [_tb_row("1711", 100.0)]), x.CHECK_I3_TB_DIFF)
    assert hit["ok"] is False and abs(hit["diff"] - 0.01) < 1e-9


def test_i3_tb_diff_legacy_key_alternates():
    """候选键序同前端 I3_ADJ_ROWS_CANDIDATES：主键缺失时读 legacy 键。"""
    entries = {"I3-1-adj-rows": _rows_json({"rowId": "r1", "unadjusted": 80.0, "aje": 20.0, "rje": 0.0})}
    hit = _hit(x.i3_subject_checks(entries, [_tb_row("1711", 100.0)]), x.CHECK_I3_TB_DIFF)
    assert hit["ok"] is True


def test_i3_tb_diff_missing_skipped():
    _none(x.i3_subject_checks({}, [_tb_row("1711", 0.0)]), x.CHECK_I3_TB_DIFF)
    _none(x.i3_subject_checks({"I3-adj-rows": _rows_json({"rowId": "r1", "unadjusted": 1.0})}),
          x.CHECK_I3_TB_DIFF)


# ── I4 ───────────────────────────────────────────────────────────────────────


def test_i4_tb_diff_and_triangle():
    entries = {"I4-adj-rows": _rows_json({"rowId": "r1", "unadjusted": 100.0, "aje": 0.0, "rje": 0.0,
                                          "beginBalance": 0.0, "increase": 100.0, "decrease": 0.0,
                                          "endBalance": 100.0})}
    checks = x.i4_subject_checks(entries, [_tb_row("1801", 100.0)])
    assert _hit(checks, x.CHECK_I4_TB_DIFF)["ok"] is True
    assert _hit(checks, x.CHECK_I4_TRIANGLE)["ok"] is True
    # 三角不平
    entries = {"I4-adj-rows": _rows_json({"rowId": "r1", "unadjusted": 100.0,
                                          "beginBalance": 0.0, "increase": 0.0, "decrease": 0.0,
                                          "endBalance": 3.0})}
    hit = _hit(x.i4_subject_checks(entries), x.CHECK_I4_TRIANGLE)
    assert hit["ok"] is False and hit["diff"] == 3.0
    _none(x.i4_subject_checks({}), x.CHECK_I4_TB_DIFF)
    _none(x.i4_subject_checks({}), x.CHECK_I4_TRIANGLE)


# ── I6 ───────────────────────────────────────────────────────────────────────


def test_i6_tb_diff_rows_win_over_saved_scalar():
    """行清单优先：保存时写的标量 200000 是旧值，之后改了格子（行清单 120）⇒ 按行清单算。"""
    entries = {"I6-adj-audited-total": "200000",
               "I6-1-rows": _rows_json({"rowId": "r1", "类别": "人员人工费用", "本期未审": 100.0, "本期AJE": 20.0})}
    hit = _hit(x.i6_subject_checks(entries, [_tb_row("6604", 120.0)]), x.CHECK_I6_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_i6_tb_diff_rows_recomputed_like_page():
    """行审定数照页面现算（未审 + AJE + RJE），不读行里存的「本期审定」；合计行剔除不双计。"""
    entries = {"I6-1-rows": _rows_json({"rowId": "r1", "本期未审": 100.0, "本期AJE": 15.0, "本期RJE": 5.0,
                                        "本期审定": 999.0},
                                       {"rowId": "s", "category": "合计", "本期未审": 120.0, "isSubtotal": True},
                                       {"rowId": "t", "本期未审": 120.0, "isTotal": True})}
    hit = _hit(x.i6_subject_checks(entries, [_tb_row("6604", 120.0)]), x.CHECK_I6_TB_DIFF)
    assert hit["ok"] is True and hit["diff"] == 0.0


def test_i6_tb_diff_legacy_rows_key_and_scalar_fallback():
    # I6-1-rows 缺 ⇒ 读旧键 I6-adj-rows（同页面 _loadRows）
    legacy = {"I6-adj-rows": _rows_json({"rowId": "r1", "本期未审": 80.0})}
    assert _hit(x.i6_subject_checks(legacy, [_tb_row("6604", 80.0)]), x.CHECK_I6_TB_DIFF)["ok"] is True
    # 两个行清单键都没有 ⇒ 才用保存的标量
    scalar_only = {"I6-adj-audited-total": "300"}
    hit = _hit(x.i6_subject_checks(scalar_only, [_tb_row("6604", 250.0)]), x.CHECK_I6_TB_DIFF)
    assert hit["ok"] is False and hit["diff"] == 50.0


def test_i6_tb_diff_missing_skipped():
    _none(x.i6_subject_checks({}, [_tb_row("6604", 0.0)]), x.CHECK_I6_TB_DIFF)
    _none(x.i6_subject_checks({"I6-adj-audited-total": "abc"}, [_tb_row("6604", 0.0)]), x.CHECK_I6_TB_DIFF)


def test_i6_vri601():
    entries = {"I6-adj-audited-total": "200000", "I6-adj-capitalized-i2": "50000",
               "I6-adj-expected-total": "250000"}
    hit = _hit(x.i6_subject_checks(entries), x.CHECK_I6_VRI601)
    assert hit["ok"] is True and hit["diff"] == 0.0
    entries = {"I6-adj-audited-total": "200000", "I6-adj-capitalized-i2": "50000",
               "I6-adj-expected-total": "300000"}
    hit = _hit(x.i6_subject_checks(entries), x.CHECK_I6_VRI601)
    assert hit["ok"] is False and hit["diff"] == -50000.0
    # 三态：任一键缺失（I2 未保存语义）
    _none(x.i6_subject_checks({"I6-adj-audited-total": "1", "I6-adj-expected-total": "1"}), x.CHECK_I6_VRI601)
    _none(x.i6_subject_checks({"I6-adj-capitalized-i2": "1", "I6-adj-expected-total": "1"}), x.CHECK_I6_VRI601)
    # 空串不当 0（推送写了空值 = 没数）
    _none(x.i6_subject_checks({"I6-adj-audited-total": "", "I6-adj-capitalized-i2": "1",
                               "I6-adj-expected-total": "1"}), x.CHECK_I6_VRI601)


def test_i6_balance():
    entries = {"I6-3-rows": _rows_json({"rowId": "a", "debitAmount": 10.0, "creditAmount": 10.0})}
    hit = _hit(x.i6_subject_checks(entries), x.CHECK_I6_BALANCE)
    assert hit["ok"] is True
    _none(x.i6_subject_checks({}), x.CHECK_I6_BALANCE)


# ── 登记一致性（同 d6 样板）──────────────────────────────────────────────────


def test_check_bindings_match_constants():
    """五科 CHECK_BINDINGS 的值必须是本模块产出的 check_id，且同一 id 不再留 REALTIME。"""
    all_ids = set(x.EXTRA_CHECK_IDS)
    for bindings in (I1_BINDINGS, I2_BINDINGS, I3_BINDINGS, I4_BINDINGS, I6_BINDINGS):
        for meta_id, check_id in bindings.check_bindings.items():
            assert check_id in all_ids, f"{meta_id} → {check_id} 不在 EXTRA_CHECK_IDS"
            assert meta_id not in bindings.realtime, f"{meta_id} 既有勾稽又留 REALTIME"


def test_check_ids_cover_bindings():
    """十条勾稽都登记了（没有产出后忘了绑）；I5 不建。"""
    bound = set()
    for bindings in (I1_BINDINGS, I2_BINDINGS, I3_BINDINGS, I4_BINDINGS, I6_BINDINGS):
        bound |= set(bindings.check_bindings.values())
    assert bound == set(x.EXTRA_CHECK_IDS)


def test_producers_three_state_and_shape():
    """五个 Check_Producer：全缺数据 ⇒ 空列表（不是假绿）；产出条目形态齐全。"""
    from app.services.formula_hub.formula_subjects import SUBJECTS, resolve

    for code in ("I1", "I2", "I3", "I4", "I6"):
        producer = resolve(SUBJECTS[code].check_producer)
        assert producer({}, None) == [], f"{code} 无数据不该产出"
        checks = producer({"I6-adj-audited-total": "1", "I6-adj-capitalized-i2": "2",
                           "I6-adj-expected-total": "3"}, None)
        for c in checks:
            assert set(c) >= {"check_id", "ok", "diff", "message", "warn"}, f"{code} 条目缺字段"
            assert c["warn"] is False