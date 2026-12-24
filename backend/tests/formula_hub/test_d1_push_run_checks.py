"""D1 公式推送：结构化勾稽结果写进运行记录 ``formula_push_run.detail.checks``
（spec d1-formula-center-value-and-binding-closure R6.1 / R6.2，任务 8.1）。

复用 ``test_formula_push_batch_e_note`` 的 SQLite 真 ORM 环境（国企 D1 底稿 + mock 取数），真跑 ``run_and_commit``。
"""
from __future__ import annotations

import json
import uuid

import pytest

import sqlalchemy as sa

from app.services.formula_hub import d1_disclosure_extract as dx
from app.services.formula_push.bindings.tier_a import binding_for
from app.services.formula_push.results import RunResult, record_entry_checks
from tests._formula_push_env import base_entries
from tests.formula_hub.test_d1_disclosure_extract import SOURCES, _r, _without_note_type
from tests.test_formula_push_batch_e_note import env_soe  # noqa: F401  夹具按名注入


async def _seed(env, responses: dict) -> None:
    async with env.factory() as db:
        for item, value in responses.items():
            await db.execute(sa.text(
                "INSERT INTO checklist_responses (id, project_id, wp_id, item_id, remark, updated_at) "
                "VALUES (:id, :p, :w, :i, :r, :t)"
            ), {"id": str(uuid.uuid4()), "p": str(env.pid), "w": str(env.d1_wp_id), "i": item,
                "r": value["remark"], "t": "2026-09-01 08:00:00.000000+00:00"})
        await db.commit()


def _writeoff_mismatch() -> dict:
    """D1-4 组合行未选票据种类（审定表坏账期末 0 vs D1-4 合计 15）+ D1-16 核销区 30,001.50 vs D1-4 核销 1.50。"""
    return {**_without_note_type(), "D1-writeoff-writeoff-rows": _r([
        {"id": "wo1", "unitName": "乙公司", "writeoffAmount": 30001.5}])}


@pytest.mark.asyncio
async def test_d1_push_run_detail_carries_checks(env_soe):  # noqa: F811
    """真跑推送：运行记录 detail.checks 含两个勾稽标识，差额 / 一致与否与告警同源；告警文字不变。"""
    await env_soe.seed_entries(base_entries())
    responses = _writeoff_mismatch()
    await _seed(env_soe, responses)

    result = await env_soe.push(codes=["D1"])

    detail = (await env_soe.runs())[-1].detail
    checks = {c["check_id"]: c for c in detail["checks"]}
    assert {dx.CHECK_PROVISION_GAP, dx.CHECK_WRITEOFF} <= set(checks)
    assert all(c["wp_code"] == "D1" for c in detail["checks"])
    gap, wo = checks[dx.CHECK_PROVISION_GAP], checks[dx.CHECK_WRITEOFF]
    # 差额 = 审定表坏账准备期末 0 − D1-4 坏账准备合计期末 15；= D1-16 核销区合计 30,001.5 − D1-4 本期核销 1.5
    assert (gap["ok"], gap["diff"]) == (False, -15.0)
    assert (wo["ok"], wo["diff"]) == (False, 30000.0)
    json.dumps(detail["checks"])  # JSONB 可存
    # 告警由同一结果派生：运行记录里的 D1 告警 = 对不上的勾稽说明（带「D1：」前缀，provision_gap 带附注主表后缀）
    assert f"D1：{wo['message']}" in detail["warnings"] and f"D1：{wo['message']}" in result.warnings
    assert any(w.startswith(f"D1：{gap['message']}，附注主表坏账准备按此列示") for w in detail["warnings"])
    assert "checks" not in result.summary()  # 只进运行记录 detail，不进 SSE / 接口摘要


@pytest.mark.asyncio
async def test_d1_push_run_checks_ok_when_consistent(env_soe):  # noqa: F811
    """两侧一致：勾稽仍留痕（ok=True），不产出对应告警。"""
    await env_soe.seed_entries(base_entries())
    await _seed(env_soe, SOURCES)  # 组合行选了商业承兑汇票、D1-4 核销 1.5 = D1-16 核销 1.5

    await env_soe.push(codes=["D1"])

    detail = (await env_soe.runs())[-1].detail
    checks = {c["check_id"]: c for c in detail["checks"]}
    assert checks[dx.CHECK_PROVISION_GAP]["ok"] is True and checks[dx.CHECK_WRITEOFF]["ok"] is True
    assert checks[dx.CHECK_WRITEOFF]["diff"] == 0
    assert not any("核销区合计" in w or "审定表坏账准备" in w for w in detail["warnings"])


def test_disclosure_warnings_derived_from_checks():
    """``disclosure_warnings`` = ``disclosure_checks`` 中对不上的说明；没有 D1-4 / D1-16 的项不产出（无从比较）。"""
    for responses in (SOURCES, _without_note_type(), _writeoff_mismatch(), {}):
        checks = dx.disclosure_checks(responses)
        assert dx.disclosure_warnings(responses) == [c["message"] for c in checks if not c["ok"]]
    assert dx.disclosure_checks({}) == []
    no_writeoff = {k: v for k, v in SOURCES.items() if k != dx.WRITEOFF_KEY}
    assert dx.CHECK_WRITEOFF not in {c["check_id"] for c in dx.disclosure_checks(no_writeoff)}


def test_entry_checks_only_d1_and_failure_does_not_raise(monkeypatch):
    """只 D1 产出；产出抛错只记日志，不影响推送（运行结果不含该底稿勾稽）。"""
    entries = {k: v["remark"] for k, v in SOURCES.items()}
    assert binding_for("D2").entry_checks(entries) == []
    result = RunResult(project_id=uuid.uuid4(), year=2025, trigger="manual")

    def boom(_responses):
        raise RuntimeError("坏数据")

    monkeypatch.setattr(dx, "disclosure_checks", boom)
    record_entry_checks(result, binding_for("D1"), entries, "D1")
    assert result.checks == [] and result.detail()["checks"] == []
    record_entry_checks(result, object(), entries, "E1")  # 没有 entry_checks 的绑定
    assert result.checks == []


# ── 按科目登记的勾稽产出（spec formula-center-generalization-and-coverage 任务 5.1，R4.1 / R4.2）────────

_SEEN_TB_ROWS: list = []


def _fake_producer(entries, tb_rows):
    """测试用勾稽产出：记下收到的 ``tb_rows``，产出一项 ``warn=False`` 的不一致勾稽。"""
    _SEEN_TB_ROWS.append(tb_rows)
    return [{"check_id": "t.silent", "ok": False, "diff": 1.0, "message": "静默勾稽", "warn": False}]


def _d1_plus_silent(entries, tb_rows):
    """D1 现有勾稽 + 一项 ``warn=False`` 的不一致勾稽。"""
    return [*dx.subject_checks(entries, tb_rows), *_fake_producer(entries, tb_rows)]


def test_entry_checks_dispatch_by_subject_registry(monkeypatch):
    """``entry_checks`` 按 ``SUBJECTS[wp_code].check_producer`` 调用：D1 登记的就是 ``subject_checks``；
    登记到别的科目也生效并收到与 ``entry_warnings`` 同一取法的 ``tb_rows``；去掉登记 ⇒ 不产出。"""
    from dataclasses import replace

    from app.services.formula_hub import formula_subjects as fs
    from app.services.formula_push.bindings.note_direct import code_note_rows

    assert fs.resolve(fs.SUBJECTS["D1"].check_producer) is dx.subject_checks
    entries = {k: v["remark"] for k, v in SOURCES.items()}
    got = binding_for("D1").entry_checks(entries)  # 未取试算表 ⇒ tb_rows=None
    assert got == [{**c, "wp_code": "D1"} for c in dx.subject_checks(entries, None)]
    old = dx.disclosure_checks(SOURCES)
    assert got[:len(old)] == [{**c, "wp_code": "D1"} for c in old]  # 原有勾稽在前、原样（9.1 只追加 C 类）

    monkeypatch.setitem(fs.SUBJECTS, "D2", replace(
        fs.SUBJECTS["D1"], code="D2", check_producer=f"{__name__}:_fake_producer"))
    d2 = binding_for("D2")
    tb = {"1122": {"期末余额": 5, "年初余额": 3}}
    d2._last_tb_data = tb
    _SEEN_TB_ROWS.clear()
    (check,) = d2.entry_checks(entries)
    assert check["wp_code"] == "D2" and check["warn"] is False
    assert _SEEN_TB_ROWS == [code_note_rows("D2", d2._account_name, d2.account_prefixes, tb, None)]
    d2._last_tb_data = None
    d2.entry_checks(entries)
    assert _SEEN_TB_ROWS[-1] is None  # 试算表不可用 ⇒ None

    monkeypatch.setitem(fs.SUBJECTS, "D1", replace(fs.SUBJECTS["D1"], check_producer=None))
    assert binding_for("D1").entry_checks(entries) == []


def test_warn_field_recorded_only_when_given_and_filters_warnings():
    """``warn`` 缺省视为 True：运行记录只在产出方给出时带该键；告警文字只取对不上且 ``warn`` 为真的项。"""
    result = RunResult(project_id=uuid.uuid4(), year=2025, trigger="manual")
    result.add_check("D1", {"check_id": "a", "ok": False, "diff": 1, "message": "甲"})
    result.add_check("D1", {"check_id": "b", "ok": False, "diff": 2, "message": "乙", "warn": False})
    assert "warn" not in result.checks[0] and result.checks[1]["warn"] is False
    checks = [{"check_id": "a", "ok": False, "diff": 1, "message": "甲"},
              {"check_id": "b", "ok": False, "diff": 2, "message": "乙", "warn": False},
              {"check_id": "c", "ok": True, "diff": 0, "message": "丙", "warn": True},
              {"check_id": "d", "ok": False, "diff": 3, "message": "丁", "warn": True}]
    assert dx.warnings_of(checks) == ["甲", "丁"]


@pytest.mark.asyncio
async def test_d1_push_silent_check_recorded_without_warning(env_soe, monkeypatch):  # noqa: F811
    """真跑推送：登记产出的 ``warn=False`` 勾稽进 ``detail.checks``（带 ``warn: false``），不进 ``detail.warnings``；
    既有 D1 勾稽与告警照旧。"""
    from dataclasses import replace

    from app.services.formula_hub import formula_subjects as fs

    monkeypatch.setitem(fs.SUBJECTS, "D1", replace(
        fs.SUBJECTS["D1"], check_producer=f"{__name__}:_d1_plus_silent"))
    await env_soe.seed_entries(base_entries())
    await _seed(env_soe, _writeoff_mismatch())
    _SEEN_TB_ROWS.clear()

    await env_soe.push(codes=["D1"])

    detail = (await env_soe.runs())[-1].detail
    checks = {c["check_id"]: c for c in detail["checks"]}
    assert checks["t.silent"] == {"wp_code": "D1", "check_id": "t.silent", "ok": False, "diff": 1.0,
                                  "message": "静默勾稽", "warn": False}
    assert "warn" not in checks[dx.CHECK_WRITEOFF]
    assert not any("静默勾稽" in w for w in detail["warnings"])
    assert f"D1：{checks[dx.CHECK_WRITEOFF]['message']}" in detail["warnings"]
    assert _SEEN_TB_ROWS and _SEEN_TB_ROWS[-1]  # 推送取到了试算表，产出收到非空 tb_rows


def test_not_executed_check_keeps_none_and_reason_in_run_detail():
    result = RunResult(project_id=uuid.uuid4(), year=2025, trigger="manual")
    result.add_check("E1", {"check_id": "e1.tb_diff", "status": "not_executed", "ok": None,
                            "diff": None, "reason_code": "missing_tb_amount",
                            "reason": "尚无试算平衡表数", "message": "数据不足", "warn": False})
    assert result.detail()["checks"] == [{
        "wp_code": "E1", "check_id": "e1.tb_diff", "status": "not_executed", "ok": None,
        "diff": None, "message": "数据不足", "reason_code": "missing_tb_amount",
        "reason": "尚无试算平衡表数", "warn": False,
    }]


def test_check_wire_rejects_unknown_or_ambiguous_status():
    result = RunResult(project_id=uuid.uuid4(), year=2025, trigger="manual")
    with pytest.raises(ValueError, match="未知勾稽状态"):
        result.add_check("E1", {"check_id": "x", "status": "mystery", "ok": None})
    with pytest.raises(ValueError, match="不得带布尔结论"):
        result.add_check("E1", {"check_id": "x", "status": "not_executed", "ok": False,
                                "diff": None, "reason_code": "x", "reason": "x"})
    with pytest.raises(ValueError, match="ok 必须是 bool"):
        result.add_check("E1", {"check_id": "x", "ok": None, "diff": None})
