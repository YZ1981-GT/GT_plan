"""D6 render 不再下发 `adjudication_prefill`（spec d5-d6-d7-formula-hub-linkage §5）.

原 Tier B「审定表预填」在打开页面时把 tb_balance 1141 叶子子科目写进 D6-1 一、原值区手工格；D6-1 原值现按
D6-2 合同类型 SUMIF（审定表模型 `formula_hub/d6_adjudication.py`），D6-2 由公式管理「刷新」从四表种入，
render 再下发一份预填会与明细并存、口径分叉。本文件钉住：灰度开关开 / 关、tb_balance 有没有叶子，render 都
不返回该键，且顶层键与 characterization 基线一致。
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app.routers.wp_render_strategies import _d6_contract_assets as d6
from app.services.d_cycle_extraction import prefill as prefill_mod

# characterization 基线顶层键（见 test_d6_d2_render_characterization.py）
_BASELINE_KEYS = {
    "sections",
    "adjudication_config",
    "ecl_config",
    "project_context",
    "disclosure_visibility",
    "responses_snapshot",
}


def _run(coro):
    return asyncio.run(coro)


# ---------------------------------------------------------------------------
# Fake async DB —— 按 SQL 文本路由（tb_balance 叶子查询 + 既有 D6 查询）
# ---------------------------------------------------------------------------


class _FakeResult:
    def __init__(self, rows=None, one=None):
        self._rows = rows or []
        self._one = one

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._one


class _FakeSession:
    def __init__(
        self,
        *,
        checklist_rows=None,
        project_row=None,
        tb_row=None,
        rp_rows=None,
        tb_balance_rows=None,
        raise_on_tb_balance=False,
    ):
        self.checklist_rows = checklist_rows or []
        self.project_row = project_row
        self.tb_row = tb_row
        self.rp_rows = rp_rows or []
        self.tb_balance_rows = tb_balance_rows or []
        self.raise_on_tb_balance = raise_on_tb_balance

    async def execute(self, stmt, params=None):
        s = str(stmt).lower()
        # prefill 的叶子查询：SELECT ... FROM tb_balance（先于 trial_balance 判定，二者不互为子串）
        if "tb_balance" in s and "trial_balance" not in s:
            if self.raise_on_tb_balance:
                raise RuntimeError("tb_balance boom")
            return _FakeResult(rows=self.tb_balance_rows)
        if "checklist_responses" in s:
            return _FakeResult(rows=self.checklist_rows)
        if "related_party_registry" in s:
            return _FakeResult(rows=self.rp_rows)
        if "trial_balance" in s:
            return _FakeResult(one=self.tb_row)
        if "from projects" in s or "projects where" in s:
            return _FakeResult(one=self.project_row)
        return _FakeResult()

    async def rollback(self):
        return None


def _checklist_row(item_id: str, conclusion: str = "", remark: str = ""):
    return SimpleNamespace(item_id=item_id, conclusion=conclusion, remark=remark)


def _tb_leaf(code, name, *, opening=0.0, closing=0.0, debit=0.0, credit=0.0):
    """prefill 叶子查询返回行（labels: code/name/opening/closing/debit/credit）。"""
    return SimpleNamespace(
        code=code, name=name, opening=opening, closing=closing, debit=debit, credit=credit
    )


def _ctx(db):
    return SimpleNamespace(
        db=db,
        wp_id=uuid4(),
        project_id=uuid4(),
        year=2025,
        business_category="general",
        classification=SimpleNamespace(sheet_name="合同资产审定表D6-1"),
    )


def _session(*, checklist_rows=None, tb_balance_rows=None, raise_on_tb_balance=False):
    return _FakeSession(
        checklist_rows=checklist_rows or [],
        project_row=SimpleNamespace(
            client_name="测试客户",
            audit_year=2025,
            business_category="general",
            applicable_standards="listed",
        ),
        tb_row=SimpleNamespace(
            amount=98765.43,
            unadjusted=98765.43,
            audited=98765.43,
        ),
        rp_rows=[SimpleNamespace(name="关联方甲", relation_type="subsidiary")],
        tb_balance_rows=tb_balance_rows or [],
        raise_on_tb_balance=raise_on_tb_balance,
    )


def _patch_active_filter(monkeypatch):
    import sqlalchemy as sa

    async def _fake_filter(db, table, project_id, year, **kw):
        return sa.true()

    monkeypatch.setattr(prefill_mod, "get_active_filter", _fake_filter)


def _enable_flag(monkeypatch):
    monkeypatch.setattr(d6.settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", True)


def _disable_flag(monkeypatch):
    monkeypatch.setattr(d6.settings, "D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED", False)


# ---------------------------------------------------------------------------
# render 不下发审定表预填
# ---------------------------------------------------------------------------


def test_flag_off_no_prefill_baseline_equivalent(monkeypatch):
    """开关关闭 → 顶层键 == characterization 基线，无 adjudication_prefill。"""
    _disable_flag(monkeypatch)
    result = _run(d6.render(_ctx(_session())))
    assert set(result.keys()) == _BASELINE_KEYS
    assert "adjudication_prefill" not in result


@pytest.mark.parametrize("checklist", [
    [],
    [_checklist_row("D6-1-adj-block1-rowKeys", remark="[]")],
    [_checklist_row("D6-1-adj-block1-row-abc-currentAje", remark="100")],
])
def test_flag_on_with_leaves_still_no_prefill(monkeypatch, checklist):
    """开关开 + tb_balance 有 1141 叶子 + block1 空（原先恰是会预填的情形）→ 仍不返回 adjudication_prefill。"""
    _enable_flag(monkeypatch)
    _patch_active_filter(monkeypatch)
    rows = [
        _tb_leaf("1141.01", "工程类合同资产", opening=800.0, closing=1000.0),
        _tb_leaf("1141.02", "服务类合同资产", opening=200.0, closing=300.0),
    ]
    result = _run(d6.render(_ctx(_session(checklist_rows=checklist, tb_balance_rows=rows))))
    assert "adjudication_prefill" not in result
    keys = set(result.keys())
    assert _BASELINE_KEYS <= keys
    # 开关开时的既有 additive 键（取数溯源 / 明细 transient seed）不受影响
    assert keys - _BASELINE_KEYS <= {"tb_source_codes", "parent_check", "detail_prefill"}


def test_render_module_has_no_prefill_builder():
    """render 模块不再引用审定表预填构建函数（防止回加）。"""
    assert not hasattr(d6, "build_d_adjudication_prefill")
    assert not hasattr(d6, "_block1_has_user_data")
