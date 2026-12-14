"""推送独占锚点：公式管理只读显示 + render 种子按本项目有效推送公式（单一来源）。

spec: d1-formula-management-and-save-integrity-closure R2

背景（2026-12-09 实测）：D1-1 的「试算平衡表数」在公式管理底稿节点可「编辑」，但推送规则
D1.adj_tb_amount 已把值写进库 ⇒ render 种子手工优先跳过、推送用自己的表达式 ⇒ 改了不生效。
"""
from __future__ import annotations

import asyncio

import pytest

from app.services.d_cycle_extraction import presets as presets_mod
from app.services.d_cycle_extraction.presets import (
    SOURCE_DISABLED,
    SOURCE_PRESET,
    load_presets,
)
from app.services.formula_push.tier_a_ownership import (
    SOURCE_PUSH,
    apply_push_ownership,
    push_owned_rule_id,
)
from tests.d_cycle_extraction._push_doubles import patch_effective_push

PID = "0ec33ac9-3de5-4e65-b3bf-f9dccd7b2a49"


def _run(coro):
    return asyncio.run(coro)


def test_every_d_cycle_tier_a_preset_is_push_owned():
    """D1~D7 的 Tier A 预设锚点全部由推送规则独占（否则只读化会误伤可编辑的公式）。"""
    seen = 0
    for code in ("D1", "D2", "D3", "D4", "D5", "D6", "D7"):
        for b in load_presets(code):
            assert push_owned_rule_id(code, b["anchor"]), f"{code} {b['anchor']} 没有推送规则"
            assert b["label"], f"{code} {b['anchor']} 缺显示名称 label"
            seen += 1
    # 9 = D2 加期初试算平衡表数（formula-hub §8.9）；12 = + D5 期末 / 期初 + D7 期初（d5-d6-d7 §9 G1 / G4）
    # 13 = + D3 期初（d5-d6-d7 §10）
    assert seen == 13


def test_d1_anchors_map_to_their_rules():
    assert push_owned_rule_id("D1", "D1-adj-tb-amount") == "D1.adj_tb_amount"
    assert push_owned_rule_id("D1", "D1-adj-tb-amount-prior") == "D1.adj_tb_amount_prior"
    assert push_owned_rule_id("D2", "D2-adj-tb-amount-prior") == "D2.adj_tb_amount_prior"
    assert push_owned_rule_id("D1", "D1-adj-note") is None
    assert push_owned_rule_id("D2", "D1-adj-tb-amount") is None, "只认本循环的规则"
    assert push_owned_rule_id(None, "D1-adj-tb-amount") == "D1.adj_tb_amount"


def test_owned_anchor_uses_project_effective_push_expression(monkeypatch):
    patch_effective_push(monkeypatch, wp_code="D1", anchor="D1-adj-tb-amount",
                         expression="TB('1121','期末余额')")
    custom = {"anchor": "D1-adj-tb-amount", "expression": "TB('9999','期末余额')", "source": "custom", "tier": "A"}
    other = {"anchor": "D1-adj-note", "expression": "x", "source": SOURCE_PRESET, "tier": "A"}
    out = _run(apply_push_ownership(None, PID, "D1", [custom, other]))
    owned, untouched = out
    assert owned["expression"] == "TB('1121','期末余额')", "按本项目有效推送公式，不认底稿侧改写"
    assert owned["source"] == SOURCE_PUSH and owned["readonly"] is True
    assert owned["push_rule_id"] == "D1.adj_tb_amount" and owned["push_status"] == "active"
    assert untouched == other, "非独占锚点原样返回"
    assert custom["expression"] == "TB('9999','期末余额')", "不改入参"


def test_invalid_push_rule_marks_disabled(monkeypatch):
    patch_effective_push(monkeypatch, wp_code="D1", anchor="D1-adj-tb-amount-prior", status="invalid")
    b = {"anchor": "D1-adj-tb-amount-prior", "expression": "TB('1121','年初余额')", "source": SOURCE_PRESET}
    (out,) = _run(apply_push_ownership(None, PID, "D1", [b]))
    assert out["source"] == SOURCE_DISABLED and out["readonly"] is True
    assert out["push_status"] == "invalid"


def test_effective_rules_read_failure_falls_back_to_rule_file(monkeypatch):
    async def _boom(db, project_id, **kw):
        raise RuntimeError("db down")

    monkeypatch.setattr("app.services.formula_settings.push_settings.effective_push_rules", _boom)
    b = {"anchor": "D1-adj-tb-amount", "expression": "TB('9999','期末余额')", "source": "custom"}
    (out,) = _run(apply_push_ownership(None, PID, "D1", [b]))
    assert out["readonly"] is True and out["source"] == SOURCE_PUSH
    assert out["expression"] == "TB('1121','期末余额') - TB('1231-01','期末余额')", "回退规则清单的系统预设"
    # 推送状态表的目标地址：公式管理点这一行查来源用（formula-hub §8.6）
    assert out["push_addr_id"] == "D1/D1-1/D1-adj-tb-amount"


def test_no_owned_anchor_returns_copy_without_db(monkeypatch):
    async def _never(*a, **kw):  # pragma: no cover - 被调用即失败
        raise AssertionError("没有独占锚点时不应读推送有效定义")

    monkeypatch.setattr("app.services.formula_settings.push_settings.effective_push_rules", _never)
    b = {"anchor": "D1-adj-note", "expression": "x"}
    assert _run(apply_push_ownership(None, PID, "D1", [b])) == [b]


@pytest.mark.parametrize("anchor,label", [
    ("D1-adj-tb-amount", "试算平衡表数（期末）"),
    ("D1-adj-tb-amount-prior", "试算平衡表数（期初）"),
])
def test_d1_presets_carry_display_label(anchor, label, monkeypatch):
    monkeypatch.setattr(presets_mod, "_cached_mtime", None, raising=False)
    got = {b["anchor"]: b for b in load_presets("D1")}
    assert got[anchor]["label"] == label
