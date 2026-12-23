"""合并附注重汇总：fill_by_formula 复用预取记录（2026-12-02，平台提速三项之建议 3）。

_Rui._load_records 已把全部 (章节, 节点) 记录一次预取，但 fill_by_formula 仍逐章发
2~3 条 SELECT（13 节点全树一次 463 条 / 372 ms）。修复 = fill_by_formula 加
``_preloaded_records`` 可选参数，子树重汇总传 self.records；预取集命中即不再查库，
未命中（不在预取集 / 其他调用方）保持原查询路径。

守卫：
1. 预取集命中时不再发 SELECT（按调用计数）；
2. 预取集里 legacy NULL 行的语义与原路径一致（根节点复制、非根节点不用 legacy）；
3. 预取集未命中 = 无行 ⇒ 造新行、不再查库（预取集覆盖全部节点与 NULL）；
4. 不传预取集（路由等旧调用方）⇒ 保持逐章查询。

公式格（2026-12-23）：生产里子树重汇总 ``_elim`` 只在本章节有公式时才调 fill_by_formula，传的是
``note_cell_values`` 算好的非空格列表；这里同样传一个公式格（``_cells``）。传空列表时 fill_by_formula 按
「没有合并附注公式」提前返回 ``skipped_no_formula``、不建行（PHASE3A C2 (a)），上面四条就都测不到了。
"""
from __future__ import annotations

import inspect
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock

import pytest

from app.services import consol_note_formula_service as CN

SECTION = "五-1-1"
NODE = "node-a"


def _record(node_key: str | None) -> CN.ConsolNoteData:
    return CN.ConsolNoteData(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(), year=2025, section_id=SECTION, node_key=node_key,
        data={"headers": [], "rows": []}, updated_at=datetime.now(timezone.utc),
    )


def _cells() -> list[dict]:
    """国企 五-1-1「合  计 · 期末余额」一个公式格（形同 note_cell_values 的输出；fill_rows 只读行列号与合并数）。"""
    return [{"row_index": 4, "col_index": 1, "formula": "REPORT('BS-002')", CN.MEASURE_CONSOLIDATED: "100.00"}]


class _FakeResult:
    def __init__(self, value=None):
        self._value = value

    def scalar_one_or_none(self):
        return self._value


@pytest.fixture
def session(monkeypatch):
    s = AsyncMock()
    s.execute = AsyncMock(return_value=_FakeResult(None))
    # 不真的写库；add 只记下对象（预取集未命中要造新行）
    s.flush = AsyncMock()
    s.added = []
    s.add = s.added.append
    monkeypatch.setattr(CN, "_lock_note_section", AsyncMock())
    monkeypatch.setattr(CN, "protected_cells", lambda *_: set())
    return s


def _fill_args(session, preloaded):
    async def call():
        return await CN.fill_by_formula(
            session, uuid.uuid4(), 2025, SECTION, node_key=NODE,
            template_type="soe",
            _precomputed_cells=_cells(), _precomputed_is_root_consol=False,
            _preloaded_records=preloaded,
        )
    return call


@pytest.mark.asyncio
async def test_preloaded_hit_skips_selects(session):
    """预取集命中 (章节,节点) ⇒ 全程零 SELECT。"""
    rec = _record(NODE)
    preloaded = {(SECTION, NODE): rec}
    out = await _fill_args(session, preloaded)()
    assert out["status"] == "persisted" and out["record_id"] == str(rec.id)
    assert session.execute.await_count == 0, f"预取命中仍发了 {session.execute.await_count} 次 SELECT"


@pytest.mark.asyncio
async def test_preloaded_legacy_semantics(session, monkeypatch):
    """预取集里只有 legacy NULL 行：非根节点不用它（record=None 造新行）；根节点必须复制（继承手工格）。"""
    legacy = _record(None)
    legacy.data = {"headers": [], "rows": [], "_cell_modes": {"0": "manual"}}
    preloaded = {(SECTION, None): legacy}
    copied = _record(NODE)
    copy_mock = AsyncMock(return_value=copied)
    monkeypatch.setattr(CN, "_copy_note_data_record", copy_mock)
    # 非根节点：不复制
    await _fill_args(session, preloaded)()
    assert copy_mock.await_count == 0, "非根节点不得复制 legacy 行"
    # 根节点：必须复制
    out = await CN.fill_by_formula(
        session, uuid.uuid4(), 2025, SECTION, node_key=NODE,
        template_type="soe",
        _precomputed_cells=_cells(), _precomputed_is_root_consol=True,
        _preloaded_records=preloaded,
    )
    assert copy_mock.await_count == 1, "根节点必须从 legacy 行复制（继承手工格）"
    assert copy_mock.await_args.kwargs.get("node_key") == NODE
    assert out["status"] == "persisted"


@pytest.mark.asyncio
async def test_preloaded_miss_creates_row_without_query(session):
    """预取集没有目标键 ⇒ 库里就没有该行（预取集覆盖全部节点与 NULL），直接造新行、不再查库。"""
    session.execute = AsyncMock(return_value=_FakeResult(None))
    out = await _fill_args(session, {(SECTION, "other"): _record("other")})()
    assert out["status"] == "persisted"
    assert session.execute.await_count == 0, "预取集语义：未命中 = 无行，不得再查库"
    assert [(r.section_id, r.node_key) for r in session.added] == [(SECTION, NODE)], "未命中必须造新行"


@pytest.mark.asyncio
async def test_no_preload_queries_database(session, monkeypatch):
    """不传 _preloaded_records（路由 / fill_note_sections 等旧调用方）⇒ 保持逐章查询。"""
    rec = _record(NODE)
    session.execute = AsyncMock(return_value=_FakeResult(rec))
    monkeypatch.setattr(CN, "_copy_note_data_record",
                        AsyncMock(side_effect=lambda db, src, **kw: _record(NODE)))
    out = await _fill_args(session, None)()
    assert out["status"] == "persisted" and out["record_id"] == str(rec.id)
    assert session.execute.await_count >= 1, "旧调用方必须照旧查库"


def test_reaggregate_passes_preloaded_records():
    """子树重汇总的 _elim 必须把预取记录传给 fill_by_formula（接线断掉守卫即红）。"""
    import re
    from pathlib import Path

    src = Path(CN.__file__).read_text(encoding="utf-8")
    assert "_preloaded_records" in src
    rea = Path(CN.__file__).with_name("consol_note_subtree_reaggregate.py").read_text(encoding="utf-8")
    m = re.search(r"fill_by_formula\(\n(.*?)\)\n", rea, re.S)
    assert m and "_preloaded_records=self.records" in m.group(1), "重汇总没有传预取记录"
