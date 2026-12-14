"""Property 8：勾稽方向与状态映射（spec formula-center-generalization-and-coverage 任务 9.2 / design C5、C9）。

Feature: formula-center-generalization-and-coverage, Property 8: 勾稽方向与状态映射

- 方向：hypothesis 生成 D1-2 / D1-4 / D1-15 / D1-13 / D1-16 / 试算表输入，本文件按构造独立算出每个 C 类勾稽的
  左侧与右侧（元数据公式左 − 右），断言数值型 ``diff == round(左 − 右, 2)``、``ok == |左 − 右| ≤ 容差``
  （核销 vs 计提是单侧阈值：``ok == 左 ≤ 右``）、``warn is False``；判定型（D1-13 抽凭）``diff is None``、
  ``ok`` 与阈值判定一致；按缺数规则判定哪些勾稽产出。容差按 C9 写死在本文件（不读被测模块常量）。
- 状态映射：勾稽结果按运行记录 ``detail.checks`` 形态 JSON 往返 → ``formula_instance._check_of``（公式中心读运行
  记录的同一转换）→ ``formula_values.attach_check``；CHECK_BINDINGS 内的元数据 id 带 ``check_status``，其
  ``ok`` / ``diff`` 等于勾稽结果（映射缺该标识 ⇒ 都为 None），不在其中的 id 不带。
- 变异：进程内把被测模块源码里某个新勾稽的差额取反后 exec 成新模块（不写磁盘），方向判定必须打红。

**Validates: Requirements 4.3, 9.2**
"""
from __future__ import annotations

import json
import sys
import types
from pathlib import Path
from typing import Any

import pytest
from hypothesis import example, given, settings
from hypothesis import strategies as st

from app.services.formula_hub import d1_disclosure_extract as dx
from app.services.formula_hub import formula_meta
from app.services.formula_hub.formula_instance import _check_of
from app.services.formula_hub.formula_value_bindings import check_bindings
from app.services.formula_hub.formula_values import attach_check
from app.services.formula_push.bindings.note_direct import code_note_rows

NEW_IDS = (dx.CHECK_GROSS_VS_D1_2, dx.CHECK_TB_CURRENT, dx.CHECK_TB_PRIOR, dx.CHECK_NOTE_TYPE, dx.CHECK_ECL,
           dx.CHECK_SAMPLING, dx.CHECK_REVERSAL, dx.CHECK_WRITEOFF_PROVISION)
#: C9 容差（金额勾稽 0.005 / 票据种类小计 0.01 / ECL 1 元）
TOL = {dx.CHECK_GROSS_VS_D1_2: 0.005, dx.CHECK_TB_CURRENT: 0.005, dx.CHECK_TB_PRIOR: 0.005,
       dx.CHECK_NOTE_TYPE: 0.01, dx.CHECK_ECL: 1.0, dx.CHECK_REVERSAL: 0.005}
BANK, LETTER = "银行承兑汇票", "信用证"  # 信用证不在 D1-2 种类里 ⇒ D1-4 未识别种类行（不进按种类小计）

# ── 输入生成 ──────────────────────────────────────────────────────────────────

_amt = st.integers(-2000, 5000)
_pos = st.integers(1, 3000)
_bd_row = st.fixed_dictionaries({
    "noteType": st.sampled_from([BANK, LETTER]), "priorUnadjusted": st.integers(0, 1000),
    "currentProvision": st.integers(0, 500), "currentRecovery": st.integers(0, 80),
    "currentReversal": st.integers(0, 80)})
_sampling_row = st.fixed_dictionaries({
    "amount": st.integers(1, 1000), "existenceCheck": st.sampled_from(["已核实", "未核实", "不适用", ""]),
    "accuracyCheck": st.sampled_from(["金额一致", "金额不一致", "不适用", ""]),
    "appropriatenessCheck": st.sampled_from(["恰当", "不恰当", "不适用", ""])})
_ecl_row = st.fixed_dictionaries({"balance": st.integers(0, 3000),
                                  "lossRate": st.integers(0, 100).map(lambda k: k / 100)})
#: 一致优先（约一半为 0），其余落在容差内外
_delta = st.one_of(st.just(0), st.integers(-300, 300))


@st.composite
def cases(draw) -> dict[str, Any]:
    bank_cat = {"rowId": "fixed-bank", "category": BANK, "priorUnadjusted": draw(_pos),
                "currentIncrease": draw(_amt), "currentDecrease": draw(_amt)}
    cat = [bank_cat]
    if draw(st.booleans()):  # D1-2 另一种类（只进审定表原值，D1-4 没有该种类的行）
        cat.append({"rowId": "dynamic-fin", "category": "财务公司承兑汇票", "priorUnadjusted": draw(_amt),
                    "currentIncrease": draw(_amt), "currentDecrease": draw(_amt)})
    bank_bd = draw(_bd_row) | {"noteType": BANK, "priorUnadjusted": draw(_pos)}  # 保证 D1-4 有明细金额
    bd = [bank_bd] + draw(st.lists(_bd_row, max_size=3))
    ecl_offset = draw(st.integers(-30, 30))  # 「贴着 D1-4 期末审定」模式的偏移 × 0.1（容差 1 元内外）
    return {
        "cat": cat, "bd": bd,
        "gross_override": draw(_delta),  # 审定表商业承兑行人工期末未审（D1-2 没有商业承兑）
        "tb_mode": draw(st.sampled_from(["none", "full", "no_opening"])),
        "tb_end_bd": draw(_amt), "tb_open_bd": draw(_amt), "tb_delta_cur": draw(_delta),
        "tb_delta_prior": draw(_delta),
        "ecl_mode": draw(st.sampled_from(["none", "near", "random"])), "ecl_offset": ecl_offset,
        "ecl_random": draw(st.lists(_ecl_row, min_size=1, max_size=3)),
        "sampling": draw(st.lists(_sampling_row, max_size=4)),
        "tolerable": draw(st.sampled_from([None, "0.05", "0.1", "0.2", "abc"])),
        "reversal": draw(st.one_of(st.just(None), st.just("match"), st.lists(st.integers(0, 200), min_size=1, max_size=3))),
        "writeoff": draw(st.one_of(st.just(None), st.lists(st.integers(0, 400), min_size=1, max_size=3))),
    }


def _row_cur(r: dict) -> int:
    return r["priorUnadjusted"] + r["currentProvision"] - r["currentRecovery"] - r["currentReversal"]


# ── 按构造独立算两侧（不调用被测函数） ──────────────────────────────────────────


def _sides(case: dict[str, Any]) -> dict[str, tuple[float, float, Any] | None]:
    """勾稽标识 → (左, 右, 附加判定数据)；None = 该勾稽按缺数规则不产出。"""
    cat_cur = sum(c["priorUnadjusted"] + c["currentIncrease"] - c["currentDecrease"] for c in case["cat"])
    cat_prior = sum(c["priorUnadjusted"] for c in case["cat"])
    bank = [r for r in case["bd"] if r["noteType"] == BANK]
    bank_cur, bank_prior = sum(map(_row_cur, bank)), sum(r["priorUnadjusted"] for r in bank)
    all_cur, all_prior = sum(map(_row_cur, case["bd"])), sum(r["priorUnadjusted"] for r in case["bd"])
    x = case["gross_override"]
    out: dict[str, Any] = {dx.CHECK_GROSS_VS_D1_2: (cat_cur + x, cat_cur, None)}

    net_cur, net_prior = cat_cur + x - bank_cur, cat_prior - bank_prior  # 原值合计审定 − 坏账合计审定
    tb = _tb_inputs(case)  # 试算表数 = 1121 − 1231-01
    tb_end, tb_open = float(tb["end_1121"] - case["tb_end_bd"]), float(tb["open_1121"] - case["tb_open_bd"])
    out[dx.CHECK_TB_CURRENT] = None if case["tb_mode"] == "none" else (net_cur, tb_end, None)
    out[dx.CHECK_TB_PRIOR] = None if case["tb_mode"] != "full" else (net_prior, tb_open, None)

    # 按票据种类小计（只含银承行）− 本表全部行；先期末，期末一致再比期初
    out[dx.CHECK_NOTE_TYPE] = (bank_cur, all_cur, (bank_prior, all_prior))

    ecl = _ecl_rows(case)
    should = sum(float(r["balance"]) * float(r["lossRate"]) for r in ecl)
    out[dx.CHECK_ECL] = (should, float(all_cur), None) if ecl else None

    out[dx.CHECK_SAMPLING] = _sampling_side(case)

    rev = _reversal_amounts(case)
    out[dx.CHECK_REVERSAL] = None if rev is None else (
        float(sum(rev)), float(sum(r["currentRecovery"] + r["currentReversal"] for r in case["bd"])), None)

    provision, wo = sum(r["currentProvision"] for r in case["bd"]), case["writeoff"]
    out[dx.CHECK_WRITEOFF_PROVISION] = None if wo is None or provision <= 0 else (float(sum(wo)), float(provision), None)
    return out


def _ecl_rows(case) -> list[dict]:
    if case["ecl_mode"] == "none":
        return []
    if case["ecl_mode"] == "near":  # 期末审定全额 × 1 + 偏移行 × 0.1
        return [{"balance": sum(map(_row_cur, case["bd"])), "lossRate": 1.0},
                {"balance": case["ecl_offset"], "lossRate": 0.1}]
    return case["ecl_random"]


def _reversal_amounts(case) -> list[int] | None:
    """``"match"`` = 一行，金额恰为 D1-4 本期转回与收回合计（让一致的情形常出现）。"""
    if case["reversal"] == "match":
        return [sum(r["currentRecovery"] + r["currentReversal"] for r in case["bd"])]
    return case["reversal"]


def _sampling_side(case):
    """D1-13 阈值判定参考：核查金额 = 三项检查任一非空且非「不适用」；任一例外占比 > 可容忍误差率 ⇒ 不一致。"""
    fields = ("existenceCheck", "accuracyCheck", "appropriatenessCheck")
    flags = {"existenceCheck": "未核实", "accuracyCheck": "金额不一致", "appropriatenessCheck": "不恰当"}
    checked, exc = 0.0, dict.fromkeys(fields, 0.0)
    for r in case["sampling"]:
        if not any(r[f].strip() and r[f] != "不适用" for f in fields):
            continue
        checked += float(r["amount"])
        for f in fields:
            if r[f] == flags[f]:
                exc[f] += float(r["amount"])
    if checked == 0:
        return None
    tolerable = float(case["tolerable"]) if case["tolerable"] not in (None, "abc") else 0.05
    return (None, None, not any(exc[f] / checked > tolerable for f in fields))


def _entries(case: dict[str, Any]) -> dict[str, str]:
    dump = lambda v: json.dumps(v, ensure_ascii=False)  # noqa: E731
    bd = [r | {"rowId": f"bd-{i}", "label": f"明细{i}"} for i, r in enumerate(case["bd"])]
    ecl = _ecl_rows(case)
    out = {"D1-cat-rows": dump(case["cat"]), dx.BD_INDIVIDUAL_KEY: dump(bd[:2]), dx.BD_PORTFOLIO_KEY: dump(bd[2:])}
    if case["gross_override"]:
        out["D1-adj-gross-commercial-current-unadj"] = str(case["gross_override"])
    if ecl:
        out[dx.ECL_INDIVIDUAL_KEY], out[dx.ECL_PORTFOLIO_KEY] = dump(ecl[:1]), dump(ecl[1:])
    if case["sampling"]:
        out[dx.SAMPLING_KEY] = dump(case["sampling"])
    if case["tolerable"] is not None:
        out[dx.TOLERABLE_RATE_KEY] = case["tolerable"]
    if case["reversal"] is not None:
        out[dx.REVERSAL_KEY] = dump([{"reversalAmount": a} for a in _reversal_amounts(case)])
    if case["writeoff"] is not None:
        out[dx.WRITEOFF_KEY] = dump([{"writeoffAmount": a} for a in case["writeoff"]])
    return out


def _tb_rows(case: dict[str, Any]) -> list[dict] | None:
    if case["tb_mode"] == "none":
        return None
    s = _tb_inputs(case)
    rows = code_note_rows("D1", "应收票据", ("1121", "1231-01"),
                          {"1121": {"期末余额": s["end_1121"], "年初余额": s["open_1121"]},
                           "1231-01": {"期末余额": case["tb_end_bd"], "年初余额": case["tb_open_bd"]}}, None)
    if case["tb_mode"] == "no_opening":
        rows[0]["opening_resolved"] = False
    return rows


def _tb_inputs(case) -> dict[str, int]:
    """1121 期末 / 年初：按构造让「净值小计审定 − (1121 − 1231-01)」= 生成的偏差。"""
    cat_cur = sum(c["priorUnadjusted"] + c["currentIncrease"] - c["currentDecrease"] for c in case["cat"])
    cat_prior = sum(c["priorUnadjusted"] for c in case["cat"])
    bank = [r for r in case["bd"] if r["noteType"] == BANK]
    net_cur = cat_cur + case["gross_override"] - sum(map(_row_cur, bank))
    net_prior = cat_prior - sum(r["priorUnadjusted"] for r in bank)
    return {"end_1121": net_cur + case["tb_end_bd"] - case["tb_delta_cur"],
            "open_1121": net_prior + case["tb_open_bd"] - case["tb_delta_prior"]}


# ── 判定 ──────────────────────────────────────────────────────────────────────


def _direction_problems(module, case: dict[str, Any]) -> list[str]:
    """``module.subject_checks`` 的新勾稽与按构造算出的两侧不符之处（空 = 全部相符）。"""
    got = {c["check_id"]: c for c in module.subject_checks(_entries(case), _tb_rows(case)) if c["check_id"] in NEW_IDS}
    sides = _sides(case)
    problems = []
    expected_ids = {k for k, v in sides.items() if v is not None}
    if set(got) != expected_ids:
        problems.append(f"产出集合 {sorted(got)} ≠ 期望 {sorted(expected_ids)}")
    for cid in expected_ids & set(got):
        c, (left, right, extra) = got[cid], sides[cid]
        if c["warn"] is not False:
            problems.append(f"{cid} warn={c['warn']!r}")
        if cid == dx.CHECK_SAMPLING:
            want = {"diff": None, "ok": extra}
        elif cid == dx.CHECK_WRITEOFF_PROVISION:
            want = {"diff": round(left - right, 2), "ok": left <= right}
        elif cid == dx.CHECK_NOTE_TYPE:
            (bp, ap), tol = extra, TOL[cid]
            cur_ok, prior_ok = abs(left - right) <= tol, abs(bp - ap) <= tol
            diff = left - right if not cur_ok or prior_ok else bp - ap
            want = {"diff": round(diff, 2), "ok": cur_ok and prior_ok}
        else:
            want = {"diff": round(left - right, 2), "ok": abs(left - right) <= TOL[cid]}
        if {"diff": c["diff"], "ok": c["ok"]} != want:
            problems.append(f"{cid}: 得到 diff={c['diff']!r} ok={c['ok']!r}，期望 {want}（左 {left} 右 {right}）")
    return problems


def _base_case(**over) -> dict[str, Any]:
    case = {
        "cat": [{"rowId": "fixed-bank", "category": BANK, "priorUnadjusted": 1000, "currentIncrease": 500,
                 "currentDecrease": 200}],
        "bd": [{"noteType": BANK, "priorUnadjusted": 50, "currentProvision": 60, "currentRecovery": 5,
                "currentReversal": 10}],
        "gross_override": 0, "tb_mode": "full", "tb_end_bd": 95, "tb_open_bd": 50, "tb_delta_cur": 0,
        "tb_delta_prior": 0, "ecl_mode": "near", "ecl_offset": 0, "ecl_random": [{"balance": 1, "lossRate": 0.1}],
        "sampling": [{"amount": 1000, "existenceCheck": "已核实", "accuracyCheck": "金额一致",
                      "appropriatenessCheck": "恰当"}],
        "tolerable": None, "reversal": [15], "writeoff": [30],
    }
    return case | over


#: 全部一致 / 全部不一致（每个数值型勾稽差额非 0，取反必现形）
ALL_OK = _base_case()
ALL_BAD = _base_case(
    gross_override=70, tb_delta_cur=-130, tb_delta_prior=40, ecl_offset=25,
    bd=[{"noteType": BANK, "priorUnadjusted": 50, "currentProvision": 60, "currentRecovery": 5, "currentReversal": 10},
        {"noteType": LETTER, "priorUnadjusted": 7, "currentProvision": 3, "currentRecovery": 0, "currentReversal": 0}],
    sampling=[{"amount": 1000, "existenceCheck": "已核实", "accuracyCheck": "金额一致", "appropriatenessCheck": "恰当"},
              {"amount": 100, "existenceCheck": "未核实", "accuracyCheck": "", "appropriatenessCheck": ""}],
    reversal=[12, 8], writeoff=[80])


@settings(max_examples=5, deadline=None)
@example(case=ALL_OK)
@example(case=ALL_BAD)
@given(case=cases())
def test_property_8_direction(case):
    """Feature: formula-center-generalization-and-coverage, Property 8: 勾稽方向与状态映射（方向）。"""
    assert _direction_problems(dx, case) == []


def test_fixed_cases_cover_every_new_check():
    """防空转：两个固定例都产出全部 8 个新勾稽，ALL_OK 全一致、ALL_BAD 全不一致且数值型差额非 0。"""
    ok = {c["check_id"]: c for c in dx.subject_checks(_entries(ALL_OK), _tb_rows(ALL_OK))}
    bad = {c["check_id"]: c for c in dx.subject_checks(_entries(ALL_BAD), _tb_rows(ALL_BAD))}
    assert set(NEW_IDS) <= set(ok) and set(NEW_IDS) <= set(bad)
    assert all(ok[i]["ok"] for i in NEW_IDS if i != dx.CHECK_WRITEOFF_PROVISION)
    assert ok[dx.CHECK_WRITEOFF_PROVISION]["ok"]  # 核销 30 ≤ 计提 60
    assert not any(bad[i]["ok"] for i in NEW_IDS)
    assert all(bad[i]["diff"] not in (None, 0) for i in NEW_IDS if i != dx.CHECK_SAMPLING)


# ── 状态映射 ──────────────────────────────────────────────────────────────────

_META_IDS = sorted(formula_meta.meta_index("D1"))


@settings(max_examples=5, deadline=None)
@example(case=ALL_BAD, dropped=frozenset(), at="2026-12-14T08:00:00+00:00", extra_ids=())
@given(case=cases(), dropped=st.frozensets(st.sampled_from(NEW_IDS)),
       at=st.one_of(st.none(), st.sampled_from(["2026-12-14T08:00:00+00:00", "2026-01-01T00:00:00"])),
       extra_ids=st.lists(st.sampled_from(["d1-x.not-bound", "D1-nope"]), max_size=2))
def test_property_8_status_mapping(case, dropped, at, extra_ids):
    """Feature: formula-center-generalization-and-coverage, Property 8: 勾稽方向与状态映射（状态映射）。"""
    produced = dx.subject_checks(_entries(case), _tb_rows(case))
    # 运行记录 detail.checks 形态（带 wp_code、JSON 往返）→ 公式中心读运行记录的同一转换；随机丢掉部分勾稽
    stored = json.loads(json.dumps([c | {"wp_code": "D1"} for c in produced if c["check_id"] not in dropped]))
    mapping = {}
    for raw in stored:
        mapping.setdefault(_check_of(raw)["check_id"], _check_of(raw))
    by_id = {c["check_id"]: c for c in produced if c["check_id"] not in dropped}
    table = check_bindings("D1")
    assert {cid for cid in NEW_IDS} <= set(table.values())  # 新勾稽都有元数据 id 绑定
    for meta_id in _META_IDS + list(extra_ids):
        entry = attach_check({"id": meta_id}, "D1", meta_id, mapping, at)
        if meta_id not in table:
            assert "check_status" not in entry, meta_id
            continue
        hit = by_id.get(table[meta_id])
        assert entry["check_status"] == {"ok": hit["ok"] if hit else None, "diff": hit["diff"] if hit else None,
                                         "at": at}, meta_id
        # 运行记录读取失败（None）⇒ 不带字段
        assert "check_status" not in attach_check({}, "D1", meta_id, None, at)


# ── 变异：新勾稽差额取反 ⇒ 方向判定打红 ─────────────────────────────────────────

MUTATIONS = {
    "gross_vs_d1_2": ("ok, adj - detail,", "ok, detail - adj,"),
    "tb_check": ("ok, net - tb,", "ok, tb - net,"),
    "note_type": ("diffs.append((note_type - subtotal, label))", "diffs.append((subtotal - note_type, label))"),
    "ecl": ('diff = should - d14["currentAudited"]', 'diff = d14["currentAudited"] - should'),
    "reversal": ('ok, total - d14["reversal"],', 'ok, d14["reversal"] - total,'),
    "writeoff_provision": ('ok, total - d14["provision"],', 'ok, d14["provision"] - total,'),
    "quiet_all": ("None if diff is None else round(diff, 2)", "None if diff is None else round(-diff, 2)"),
}


def _mutant(old: str, new: str) -> types.ModuleType:
    src = Path(dx.__file__).read_text(encoding="utf-8")
    assert src.count(old) == 1, f"变异靶点不唯一或不存在：{old!r}"
    name = "app.services.formula_hub._d1_disclosure_extract_mutant"
    mod = types.ModuleType(name)
    mod.__file__ = dx.__file__
    sys.modules[name] = mod
    try:
        exec(compile(src.replace(old, new), dx.__file__, "exec"), mod.__dict__)  # noqa: S102 — 进程内变异，不写磁盘
    finally:
        sys.modules.pop(name, None)
    return mod


def test_mutant_loader_is_faithful():
    """不改源码 exec 出的模块与生产模块结果相同（变异打红不是装载方式造成的）。"""
    same = _mutant("_TOL = 0.005", "_TOL = 0.005")
    for case in (ALL_OK, ALL_BAD):
        assert same.subject_checks(_entries(case), _tb_rows(case)) == dx.subject_checks(_entries(case), _tb_rows(case))
        assert _direction_problems(same, case) == []


@pytest.mark.parametrize("name", sorted(MUTATIONS))
def test_mutation_diff_negated_is_caught(name):
    mod = _mutant(*MUTATIONS[name])
    problems = _direction_problems(mod, ALL_BAD)
    assert problems, f"变异 {name} 存活"
