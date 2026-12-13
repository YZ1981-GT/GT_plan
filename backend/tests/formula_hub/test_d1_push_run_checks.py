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
