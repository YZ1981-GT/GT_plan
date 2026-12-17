"""D2 接入公式中心：登记、值绑定、``d2.tb_gap`` 勾稽与旧目录退役（spec formula-center-generalization-and-coverage
任务 15.1，R7.2 / R7.4 / R7.5 / R4.1）。

1. 登记：``SUBJECTS["D2"]`` 各路径指向本任务的实现；``FORMULA_INSTANCE_SUBJECTS`` 默认含 D2；``CYCLE_SHEET_FORMULAS`` 无 D2；
2. 值绑定：元数据 id 都在 ``d2.json``、段号不越界、每条绑定在共享库 D2 底稿 992e4d27 的已有值来源键里有记录（键清单
   钉在 :data:`EXISTING_KEYS`，来自只读查询，``tmp_formula_center_generalization/d2_keys.txt``）、不改来源标签
   （全部 ``labels_source=False``）；组装出的当前值 / 多段 / 行数只取这些记录；
3. ``d2.tb_gap``：diff = D2-1 原值审定合计 − 试算表 1122，先期末后期初，``warn=False``；告警文字不变；
4. SQLite 引擎级：真跑 D2 推送，运行记录 ``detail.checks`` 含 ``d2.tb_gap``（带 ``wp_code``），``detail.warnings`` 文字不变。
"""
from __future__ import annotations

import json
from decimal import Decimal

import pytest

from app.core.config import Settings
from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS
from app.services.formula_hub import d2_extra_checks, d2_note_main, d2_value_bindings as vb2, formula_subjects as fs
from app.services.formula_hub import formula_instance as gi
from app.services.formula_hub.formula_meta import meta_index
from app.services.formula_push.bindings.note_direct import code_note_rows
from app.services.formula_push.bindings.tier_a import binding_for
from tests.formula_hub.test_d1_value_bindings import missing_meta_ids, part_out_of_range, row_matches
from tests.formula_hub.test_d2_push_note import BD, _detail, _reconciled, _seed_d2, env  # noqa: F401  夹具按名注入

WP = "992e4d27-3f01-46ca-8324-02af30e42053"

#: 共享库【测试】安徽 D2 底稿 992e4d27 的 wp 域值来源键（``note-sync`` 除外，附注同步值不绑），2026-12-14 只读查询
EXISTING_KEYS = frozenset(tuple(k.split(":")) for k in """
D2-adj:aging:current-aje D2-adj:aging:current-aud D2-adj:aging:current-unadj D2-adj:aging:prior-aud
D2-adj:aging:prior-unadj D2-adj:customer-type:current-aud D2-adj:customer-type:current-unadj
D2-adj:customer-type:prior-aud D2-adj:customer-type:prior-unadj D2-adj:individual:current-aud
D2-adj:individual:current-unadj D2-adj:individual:prior-aud D2-adj:individual:prior-unadj D2-adj:net:current-aud
D2-adj:net:prior-aud D2-adj:total:current-aud D2-adj:total:prior-aud
D2-bd:aging:current-aud D2-bd:aging:current-provision D2-bd:aging:current-reversal D2-bd:aging:current-writeoff
D2-bd:aging:prior-aud D2-bd:customerType:current-aud D2-bd:customerType:current-provision
D2-bd:customerType:current-reversal D2-bd:customerType:current-writeoff D2-bd:customerType:prior-aud
D2-bd:individual:current-aud D2-bd:individual:current-provision D2-bd:individual:current-reversal
D2-bd:individual:current-writeoff D2-bd:individual:prior-aud
D2-detail-rows:aging-over5:agingAudited D2-detail-rows:aging-over5:agingPrior
D2-detail-rows:aging-within1:agingAudited D2-detail-rows:aging-within1:agingPrior
D2-detail-rows:aging-y1to2:agingAudited D2-detail-rows:aging-y1to2:agingPrior
D2-detail-rows:aging-y2to3:agingAudited D2-detail-rows:aging-y2to3:agingPrior
D2-detail-rows:aging-y3to4:agingAudited D2-detail-rows:aging-y3to4:agingPrior
D2-detail-rows:aging-y4to5:agingAudited D2-detail-rows:aging-y4to5:agingPrior
D2-detail-rows:class-aging:currentAje D2-detail-rows:class-aging:currentUnadjusted
D2-detail-rows:class-aging:priorAudited D2-detail-rows:class-customer-type:currentUnadjusted
D2-detail-rows:class-customer-type:priorAudited D2-detail-rows:class-individual:currentUnadjusted
D2-detail-rows:class-individual:priorAudited D2-detail-rows:total:currentUnadjusted
D2-detail-rows:total:priorAudited
D2-ecl-migration-matrix:fill-em1:avgRate D2-ecl-migration-matrix:fill-em1:expectedLossRate
D2-ecl-migration-matrix:fill-em2:avgRate D2-ecl-migration-matrix:fill-em2:expectedLossRate
D2-ecl-single-rows:fill-e1:difference D2-ecl-single-rows:fill-e1:shouldProvision
D2-ecl-single-rows:fill-e2:difference D2-ecl-single-rows:fill-e2:shouldProvision
D2-factoring-rows:_aggregate:derecognizedCount D2-factoring-rows:fill-f1:derecognition_str
D2-factoring-rows:fill-f2:derecognition_str
D2-pledge-rows:_aggregate:pledgeEndBalanceTotal D2-pledge-rows:_aggregate:pledgeRatio
D2-pledge-rows:_aggregate:pledgeTotal D2-vc-current-rows:_aggregate:abnormalAmount D2-vc-current-rows:_aggregate:abnormalCount
D2-vc-current-rows:_aggregate:abnormalRate D2-vc-current-rows:_aggregate:checkedAmount
D2-vc-current-rows:_aggregate:checkedCount D2-vc-current-rows:_aggregate:coverageRatio
""".split())


def _no_record(bindings) -> list[str]:
    """绑定在已有键里一条记录都匹配不到 ⇒ 不是「已有记录」的绑定。"""
    return [f"{b.meta_id} → {b.item}:{b.row}:{b.field}" for b in bindings
            if not any(i == b.item and f == b.field and row_matches(b.row, r) for i, r, f in EXISTING_KEYS)]


# ── 1. 登记与开关 ────────────────────────────────────────────────────────────


def test_d2_registration_points_to_this_task():
    spec = fs.SUBJECTS["D2"]
    from app.routers.wp_surfaced_d import D2_SHARED_SHEETS
    from app.services.formula_hub.d2_formula_instance import resolve_d2_sheet_code

    assert fs.resolve(spec.sheet_resolver) is resolve_d2_sheet_code
    assert fs.resolve(spec.shared_sheets) is D2_SHARED_SHEETS
    assert fs.resolve(spec.bindings) is vb2.SUBJECT_BINDINGS
    assert fs.resolve(spec.check_producer) is d2_extra_checks.subject_checks
    assert (spec.expand_plugins, spec.facts_loader, spec.item_prefixes) == ((), None, ("D2-",))
    assert spec.own_node_sheets == fs.D2_OWN_NODE_SHEETS == ("截止测试",)
    assert "D2" in fs.META_SUBJECTS and all(fs.subject_for_item(b.item) == "D2" for b in vb2.BINDINGS)


def test_switch_default_includes_d2_and_static_catalog_retired():
    # 默认值随后续科目接入增长（D4~D7 起），这里只钉 D1~D3 仍在
    assert {"D1", "D2", "D3"} <= set(Settings.model_fields["FORMULA_INSTANCE_SUBJECTS"].default.split(","))
    assert "D2" not in CYCLE_SHEET_FORMULAS
    from app.routers import wp_surfaced_d

    assert "D2" not in wp_surfaced_d.CATALOG and not hasattr(wp_surfaced_d, "D2_SECTION")


# ── 2. 值绑定 ──────────────────────────────────────────────────────────────────


def test_bindings_reference_d2_meta_and_existing_records():
    meta = meta_index("D2")
    assert missing_meta_ids(vb2.BINDINGS, meta) == []
    assert part_out_of_range(vb2.BINDINGS, meta) == []
    assert set(vb2.CHECK_BINDINGS) <= set(meta)
    assert vb2.CHECK_BINDINGS == {"d2-1.tb-check": d2_note_main.CHECK_TB_GAP,
                                  "d2-1.vs-d2-2": d2_extra_checks.CHECK_VS_D2_2,
                                  "d2-1.bad-debt-vs-d2-9": d2_extra_checks.CHECK_BAD_DEBT_VS_ECL,
                                  "d2-4.balance-check": d2_extra_checks.CHECK_ADJUSTMENT_BALANCE}
    assert _no_record(vb2.BINDINGS) == []


def test_bindings_do_not_change_source_labels():
    """D2 来源标签由写入方自拼 ⇒ 登记不得接管标签（``labels_source`` 全假，``label_ref`` 恒为 None）。"""
    from app.services.formula_hub.formula_value_bindings import label_ref

    assert not any(b.labels_source for b in vb2.BINDINGS)
    assert all(label_ref("D2", b.item, b.field) is None for b in vb2.BINDINGS)


def test_pledge_ratio_is_ratio_unit_and_not_realtime():
    """D2-12 质押比例（任务 5.1 转正）：显示单位 ratio（同 D1-12 先例，写入方记小数比率），且不得回流 REALTIME。"""
    from app.services.formula_hub.formula_value_bindings import unit_for_value_key

    assert unit_for_value_key(f"wp:{WP}:D2-pledge-rows:_aggregate:pledgeRatio") == "ratio"
    assert "d2-12.pledge-ratio" not in vb2.REALTIME


def test_mutation_bad_bindings_detected():
    from dataclasses import replace

    b = vb2.BINDINGS[0]
    assert missing_meta_ids([replace(b, meta_id="d2-1.no-such")], meta_index("D2"))
    assert _no_record([replace(b, field="current-unadjx")])
    assert _no_record([replace(b, row="individuals")])  # 行名写错 ⇒ 匹配不到分类行
    assert _no_record([replace(b, item="D2-adjx")])


def _values(keys: dict[str, float]) -> dict[str, float]:
    return {f"wp:{WP}:{k}": v for k, v in keys.items()}


def test_assembled_values_only_from_records():
    """组装：合计两段、分类行审定六段、D2-7 三段、tb-check 勾稽状态；没绑定的条目不带值。"""
    values = _values({
        "D2-adj:total:prior-aud": 527.0, "D2-adj:total:current-aud": 623.0, "D2-adj:net:current-aud": 596.0,
        **{f"D2-adj:{r}:current-aud": 1.0 for r in ("individual", "aging", "customer-type")},
        "D2-vc-current-rows:_aggregate:abnormalCount": 1.0, "D2-vc-current-rows:_aggregate:checkedCount": 4.0,
        "D2-vc-current-rows:_aggregate:abnormalRate": 25.0,
    })
    snap = gi.Snapshot(subject="D2", wp_id=WP, sheets=frozenset({"D2-1", "D2-7"}), values=values,
                       checks={"d2.tb_gap": {"check_id": "d2.tb_gap", "ok": False, "diff": 10.0, "message": "m"}},
                       checks_at="2026-12-14T00:00:00")
    meta = gi.load_meta(fs.meta_path("D2"))
    by_id = {e["id"].split(":")[2]: e for e in gi.build_entries(fs.SUBJECTS["D2"], meta, snap,
                                                                  sheet_codes_of=lambda t: [t])}
    assert [(p["label"], p["value"]) for p in by_id["d2-1.total"]["current_values"]] == [
        ("期初审定", 527.0), ("期末审定", 623.0)]
    # 分类行审定：6 段（3 分类 × 期初 / 期末），只取分类行，不混进合计 / 净值行；期初无记录的段为 None
    audited = by_id["d2-1.audited"]["current_values"]
    assert [p["label"] for p in audited] == [f"{c} · {p}" for c in ("单项计提", "账龄组合", "客户类型组合")
                                              for p in ("期初审定", "期末审定")]
    assert [p["value"] for p in audited] == [None, 1.0] * 3
    assert [(p["label"], p["value"]) for p in by_id["d2-7.abnormal-rate"]["current_values"]] == [
        ("异常笔数", 1.0), ("已检查笔数", 4.0), ("异常率（%）", 25.0)]
    assert by_id["d2-1.tb-check"]["check_status"] == {"ok": False, "diff": 10.0, "at": "2026-12-14T00:00:00"}
    assert "current_value" not in by_id["d2-1.change-rate"] and "check_status" not in by_id["d2-1.change-rate"]


# ── 3. d2.tb_gap 勾稽 ─────────────────────────────────────────────────────────


def _tb(end=1000, opening=800, c_end=60, c_open=40, *, contra=True):
    tb = {"1122": {"期末余额": Decimal(str(end)), "年初余额": Decimal(str(opening)), "本期发生额": Decimal("0")}}
    if contra:
        tb["1231-02"] = {"期末余额": Decimal(str(c_end)), "年初余额": Decimal(str(c_open)), "本期发生额": Decimal("0")}
    return tb


def _entries(items: dict) -> dict[str, str]:
    return {k: json.dumps(v, ensure_ascii=False) for k, v in items.items()}


def _rows(tb):
    b = binding_for("D2")
    return code_note_rows("D2", b._account_name, b.account_prefixes, tb, None)


def _check(entries, tb) -> dict | None:
    got = d2_note_main.subject_checks(entries, None if tb is None else _rows(tb))
    assert len(got) <= 1
    return got[0] if got else None


def _extra_check(check_id: str, entries) -> dict | None:
    got = [c for c in d2_extra_checks.subject_checks(entries, None) if c["check_id"] == check_id]
    assert len(got) <= 1
    return got[0] if got else None


RECONCILED = _entries(_reconciled())  # 原值 1000 / 期初 800，坏账 60 / 40


@pytest.mark.parametrize("entries, tb, want", [
    (RECONCILED, _tb(), (True, 0.0, "期末")),
    (_entries({"D2-detail-rows": _detail(), **BD}), _tb(), (False, 10.0, "期末")),  # 审定 1010 − 试算 1000
    (RECONCILED, _tb(opening=700), (False, 100.0, "期初")),  # 期末一致 ⇒ 报期初 800 − 700
    (RECONCILED, _tb(end=1003, opening=700), (False, -3.0, "期末")),  # 两期都差 ⇒ 先报期末
    (RECONCILED, _tb(c_end=70), (True, 0.0, "期末")),  # 坏账准备 ↔ 1231-02 不在本项（只在告警里）
    (RECONCILED, _tb(contra=False), (True, 0.0, "期末")),
])
def test_tb_gap_direction_and_period(entries, tb, want):
    check = _check(entries, tb)
    assert check["check_id"] == "d2.tb_gap" and check["warn"] is False
    assert (check["ok"], check["diff"]) == want[:2]
    assert f"（{want[2]}）" in check["message"]


@pytest.mark.parametrize("entries, tb", [
    (RECONCILED, None),  # 试算表没取到
    (_entries(BD), _tb()),  # D2-2 明细表还没有行（告警同样不报）
    ({}, _tb()),
])
def test_tb_gap_not_produced(entries, tb):
    assert _check(entries, tb) is None


def test_tb_gap_not_produced_without_1122_row():
    rows = [r for r in _rows(_tb()) if r.get("contra") or r.get("is_total")]
    assert d2_note_main.subject_checks(RECONCILED, rows) == []


def test_tb_gap_agrees_with_warning_on_gross():
    """原值那一支与告警同源：``tb_gap`` 点名原值差额 ⇔ ``d2.tb_gap`` 不一致，且差额文字相同。"""
    for entries, tb in ((RECONCILED, _tb()), (_entries({"D2-detail-rows": _detail(), **BD}), _tb()),
                        (RECONCILED, _tb(opening=700)), (RECONCILED, _tb(end=1000.004))):
        model = d2_note_main.model_mod.totals_from_remarks(entries)
        gap = d2_note_main.tb_gap(_rows(tb), model) or ""
        check = _check(entries, tb)
        assert ("D2-1 原值审定合计" in gap) is (not check["ok"])
        if not check["ok"]:
            assert f"差 {check['diff']:,.2f}" in gap and f"差 {check['diff']:,.2f}" in check["message"]


# ── 4. SQLite 引擎级 ──────────────────────────────────────────────────────────

#: 改动前（任务 15.1 前）同一场景的告警文字（``t151_warn_snapshot_before.json`` 的 gross_end_diff_10）
WARN_GROSS_10 = ("D2：D2-1 原值审定合计（期末）1,010.00 与试算表 1,000.00 差 10.00（已审批调整没分配到 D2-2 客户行、"
                 "试算表还没按调整重算，或明细与试算表不一致），附注主表按试算表列示")


@pytest.mark.asyncio
async def test_d2_push_run_detail_carries_tb_gap(env):  # noqa: F811
    await _seed_d2(env, {"D2-detail-rows": _detail(), **BD})
    result = await env.push(codes=["D2"])
    detail = (await env.runs())[-1].detail
    checks = [c for c in detail["checks"] if c["check_id"] == "d2.tb_gap"]
    assert checks == [{"wp_code": "D2", "check_id": "d2.tb_gap", "ok": False, "diff": 10.0, "warn": False,
                       "message": "D2-1 原值审定合计（期末）1,010.00 与试算表 1122 1,000.00 差 10.00"}]
    d2_warnings = [w for w in detail["warnings"] if w.startswith("D2：")]
    assert d2_warnings == [WARN_GROSS_10] and WARN_GROSS_10 in result.warnings
    assert "checks" not in result.summary()


@pytest.mark.asyncio
async def test_d2_push_consistent_records_ok_without_warning(env):  # noqa: F811
    await _seed_d2(env, _reconciled())
    await env.push(codes=["D2"])
    detail = (await env.runs())[-1].detail
    (check,) = [c for c in detail["checks"] if c["check_id"] == "d2.tb_gap"]
    assert (check["ok"], check["diff"], check["wp_code"]) == (True, 0.0, "D2")
    assert not any(w.startswith("D2：") for w in detail["warnings"])
