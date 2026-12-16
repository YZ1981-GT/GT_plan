"""D4 营业收入勾稽门禁检查（spec d4-value-coverage-and-gate-closure 任务 3.4）

Validates: Requirements 批 D
- 旧 VR-D4-01~04（parsed_data 硬编码 revenue_total/main_revenue 等）已随
  ``check_d4_revenue_reconciliation`` 退役——公式中心 ``d4_extra_checks.subject_checks`` 是唯一 D4
  勾稽产出方（体系 B），门禁经 ``check_d4_revenue_hub_checks`` 只读消费同一 check_producer；
- 门禁产出侧（五态分支 + 金额型白名单 blocking 判据）在本文件；勾稽计算侧（一致性/容差/缺数据）
  的细粒度对拍在 ``tests/formula_hub/test_d4_extra_checks.py``。

不实际跑 DB（用 SQLite + 替身 db / monkeypatch，仅断言分支与白名单逻辑）。
"""
from __future__ import annotations

import json
from contextlib import asynccontextmanager
from pathlib import Path
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.orm import sessionmaker

from app.models.base import Base
from app.services.consistency_gate import ConsistencyGate

RULES_DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "d_cycle_validation_rules.json"


# ---------------------------------------------------------------------------
# 替身 db（照 test_d1_consistency_gate / test_d4_consistency_gate 模式）
# ---------------------------------------------------------------------------


class _FakeResult:
    def __init__(self, scalar=None, rows=None):
        self._scalar = scalar
        self._rows = rows if rows is not None else []

    def scalar_one_or_none(self):
        return self._scalar

    def all(self):
        return self._rows


@pytest_asyncio.fixture
async def db_session():
    """Create an in-memory SQLite database for testing."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async_session = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_session() as session:
        yield session
    await engine.dispose()


# ---------------------------------------------------------------------------
# 旧 VR-D4-01~04 JSON 退役确认（结构测试保留：退役的是门禁方法，不是数据文件的其他消费方）
# ---------------------------------------------------------------------------


class TestD4ValidationRulesJSONRetired:
    """VR-D4-01~04 规则条目仍留在数据文件（读它的还有 vr_coverage / 快照等），但门禁不再逐条实现。

    「4 条 VR-D4 规则存在」的原判据改为钉住退役事实：门禁的 D4 检查方法名已换成
    ``check_d4_revenue_hub_checks``（公式中心 check_producer 唯一产出）。
    """

    def test_method_renamed_to_hub_checks(self):
        assert not hasattr(ConsistencyGate, "check_d4_revenue_reconciliation")
        assert callable(getattr(ConsistencyGate, "check_d4_revenue_hub_checks", None))

    def test_rules_file_still_loadable(self):
        """数据文件本身仍可加载（别的消费方还在读，体系 B 之外不动它）"""
        data = json.loads(RULES_DATA_PATH.read_text(encoding="utf-8"))
        vr_d4 = [r for r in data["rules"] if r["rule_id"].startswith("VR-D4-")]
        assert len(vr_d4) == 4
        assert {r["severity"] for r in vr_d4} == {"blocking", "warning"}


# ---------------------------------------------------------------------------
# 五态分支（not_applicable / not_executed / 空产出 / blocking）——走生产方法 + 替身 db
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
class TestD4GateBranches:
    async def test_no_wp_index_is_not_applicable(self):
        """项目没有 D4 底稿 ⇒ not_applicable（结构性不可用，不冒充未执行）"""
        gate = ConsistencyGate(_NoRowsDb())  # type: ignore[arg-type]
        items = await gate.check_d4_revenue_hub_checks(uuid4(), 2025)
        assert len(items) == 1
        assert items[0].status == "not_applicable"
        assert "本项目没有 D4 底稿" in items[0].reason

    async def test_no_responses_is_not_executed(self):
        """D4 底稿存在但没有核对表响应 ⇒ not_executed（未编制）"""
        # 第三次 execute 才是 checklist_responses 裸 SQL 查询（前两次：wp_index → working_paper）
        gate = ConsistencyGate(_TrimmedThenEmptyDb(rows=[]))  # type: ignore[arg-type]
        items = await gate.check_d4_revenue_hub_checks(uuid4(), 2025)
        assert len(items) == 1
        assert items[0].status == "not_executed"
        assert "未编制" in items[0].reason

    async def test_trimmed_wp_is_not_applicable(self):
        """wp_index 有行但 working_paper 无未删行（已裁剪）⇒ not_applicable（结构性不可用）。

        两步替身：wp_index 命中（对象）→ working_paper 返回 scalar=None。
        """
        seen = {"calls": 0}

        class _TrimmedOnly(_SavepointMixin):
            async def execute(self, *_a, **_k):
                seen["calls"] += 1
                if seen["calls"] == 1:
                    return _FakeResult(scalar=object())
                return _FakeResult(scalar=None)

        gate2 = ConsistencyGate(_TrimmedOnly())  # type: ignore[arg-type]
        items = await gate2.check_d4_revenue_hub_checks(uuid4(), 2025)
        assert len(items) == 1 and items[0].status == "not_applicable"
        assert "已裁剪" in items[0].reason

    async def test_no_wp_index_does_not_block_signoff(self):
        """not_applicable 不是失败：enforce 判据 ``would_block_when_enforced`` 为 False"""
        gate = ConsistencyGate(_NoRowsDb())  # type: ignore[arg-type]
        items = await gate.check_d4_revenue_hub_checks(uuid4(), 2025)
        assert items[0].would_block_when_enforced is False


class _SavepointMixin:
    """``@_guarded`` 打开保存点用：begin_nested 返回 no-op 上下文。"""

    @asynccontextmanager
    async def _nested(self):
        yield None

    def begin_nested(self):
        return self._nested()


class _NoRowsDb(_SavepointMixin):
    """wp_index 查询恒空（项目没有任何 D4 底稿）。"""

    async def execute(self, *_a, **_k):
        return _FakeResult(scalar=None)


class _TrimmedThenEmptyDb(_SavepointMixin):
    """wp_index 命中 → working_paper 命中 → 第三步 checklist_responses 返回 rows（rows=[] = 未编制）。

    生产实现的判据顺序：wp_index 缺 = not_applicable；working_paper 缺 = not_applicable（已裁剪）；
    checklist_responses 空 = not_executed（未编制）。
    """

    def __init__(self, rows):
        self._rows = rows
        self._calls = 0

    async def execute(self, *_a, **_k):
        self._calls += 1
        if self._calls == 1:
            return _FakeResult(scalar=object())
        if self._calls == 2:
            return _FakeResult(scalar=object())
        return _FakeResult(rows=self._rows)
