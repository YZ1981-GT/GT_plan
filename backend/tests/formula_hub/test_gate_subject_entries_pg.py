"""门禁科目响应统一装配（spec formula-management-p0-followup-closure R3）：真 PG，``pg_tx`` 回滚。

口径与写入方 ``wp_account_host`` 一致：主底稿（最近更新的一张）为准；只合并同组件、非整册、未整张裁剪的
子底稿，主底稿同键覆盖；reason 三种文案是 ``_impl`` 分支判定的契约。
"""
from __future__ import annotations

import sqlalchemy as sa
import pytest

from tests.formula_hub.gate_fixtures import seed_test_project
from tests.procedure_delegation_visibility._factories import mk_wp_index, mk_working_paper

pytestmark = [pytest.mark.pg_only, pytest.mark.asyncio]


async def _paper(db, pid, code: str, items: dict[str, str | None], *, deleted: bool = False):
    index = await mk_wp_index(db, pid, wp_code=code)
    paper = await mk_working_paper(db, pid, index.id, is_deleted=deleted)
    for item_id, remark in items.items():
        await db.execute(sa.text(
            "INSERT INTO checklist_responses (project_id, wp_id, item_id, remark) VALUES (:p, :w, :i, :r)"),
            {"p": pid, "w": paper.id, "i": item_id, "r": remark})
    await db.flush()
    return index, paper


def _trimmed(monkeypatch, codes: set[str], seen: list) -> None:
    """整张裁剪判定替身：``codes`` 里的编码算整张裁剪；``seen`` 记录被问过的编码。"""
    from app.services import sheet_trim_state

    class _Judge:
        def is_trimmed(self, wp_code):
            seen.append(wp_code)
            return wp_code in codes

    async def fake(_db, _pid):
        return _Judge()

    monkeypatch.setattr(sheet_trim_state, "try_load_workpaper_trim_judge", fake)


async def test_merges_same_component_subs_only_and_main_wins(pg_tx, monkeypatch):
    from app.services.consistency_gate._subject_entries import load_subject_entries

    pid, _ = await seed_test_project(pg_tx, name="【测试】FH-gate-subject-merge")
    # uq_wp_index_project_code / uq_working_paper_project_index：同一项目同一编码只有一张底稿
    await _paper(pg_tx, pid, "F2", {"a": "主", "shared": "主"})
    await _paper(pg_tx, pid, "F2-1", {"b": "同组件子底稿", "shared": "子", "blank": None})
    await _paper(pg_tx, pid, "F2-22", {"c": "监盘册（不同组件）"})
    await _paper(pg_tx, pid, "F2-3", {"d": "已裁剪子底稿"})
    seen: list = []
    _trimmed(monkeypatch, {"F2-3"}, seen)

    entries, reason = await load_subject_entries(pg_tx, pid, "F2")
    assert reason == ""
    assert entries == {"a": "主", "shared": "主", "b": "同组件子底稿"}
    assert sorted(seen) == ["F2", "F2-1", "F2-3"], "F2-22 不同组件不该进裁剪判定"


async def test_per_sheet_bundle_sub_is_not_merged(pg_tx, monkeypatch):
    from app.services.consistency_gate._subject_entries import load_subject_entries

    _trimmed(monkeypatch, set(), [])
    pid, _ = await seed_test_project(pg_tx, name="【测试】FH-gate-subject-bundle")
    await _paper(pg_tx, pid, "B60", {})
    await _paper(pg_tx, pid, "B60-1", {"hours": "工时表各存自己名下"})
    assert await load_subject_entries(pg_tx, pid, "B60") == (None, "B60 底稿还没有任何核对表响应（未编制）")


async def test_reason_contract(pg_tx, monkeypatch):
    """三种原因：没有底稿 / 已裁剪或删除（主底稿删除或整张裁剪）/ 未编制（无行或值全空）。"""
    from app.services.consistency_gate._subject_entries import load_subject_entries

    pid, _ = await seed_test_project(pg_tx, name="【测试】FH-gate-subject-reason")
    seen: list = []
    _trimmed(monkeypatch, set(), seen)
    assert await load_subject_entries(pg_tx, pid, "H1") == (None, "本项目没有 H1 底稿")

    # 没有主底稿：写入方原样写在子底稿上 ⇒ 同组件子底稿的数据照样算；没数据 ⇒ 未编制；全部裁剪 ⇒ 已裁剪
    await _paper(pg_tx, pid, "H1-1", {"x": "只有子底稿"})
    assert await load_subject_entries(pg_tx, pid, "H1") == ({"x": "只有子底稿"}, "")
    await _paper(pg_tx, pid, "F5-1", {})
    assert await load_subject_entries(pg_tx, pid, "F5") == (None, "F5 底稿还没有任何核对表响应（未编制）")
    _trimmed(monkeypatch, {"H1-1"}, seen)
    assert await load_subject_entries(pg_tx, pid, "H1") == (None, "H1 底稿已裁剪或删除")
    _trimmed(monkeypatch, set(), seen)
    await _paper(pg_tx, pid, "F2-22", {"c": "监盘册"})            # 只有不同组件子底稿 ⇒ 没有 F2 底稿
    assert await load_subject_entries(pg_tx, pid, "F2") == (None, "本项目没有 F2 底稿")

    await _paper(pg_tx, pid, "D1", {"x": "删掉的主底稿"}, deleted=True)
    assert await load_subject_entries(pg_tx, pid, "D1") == (None, "D1 底稿已裁剪或删除")

    await _paper(pg_tx, pid, "E1", {"x": None})
    assert await load_subject_entries(pg_tx, pid, "E1") == (None, "E1 底稿还没有任何核对表响应（未编制）")

    await _paper(pg_tx, pid, "D4", {"x": "整张裁剪的主底稿"})
    _trimmed(monkeypatch, {"D4"}, seen)
    assert await load_subject_entries(pg_tx, pid, "D4") == (None, "D4 底稿已裁剪或删除")


async def test_all_cycle_loaders_delegate(pg_tx, monkeypatch):
    """九处门禁伴生模块的 loader 都走统一装配（同组件子底稿的数据在每个循环都看得到）。"""
    from app.services.consistency_gate import (
        _d1_checks, _d4_checks, _d_cycle_checks, _e1_cycle_checks, _f_cycle_checks, _g_checks, _h_checks,
        _i_checks, _jk_checks, _l_checks, _m_checks, _n_checks,
    )

    _trimmed(monkeypatch, set(), [])
    pid, _ = await seed_test_project(pg_tx, name="【测试】FH-gate-subject-delegate")
    codes = {"D1": _d1_checks, "D4": _d4_checks, "D2": _d_cycle_checks, "E1": _e1_cycle_checks,
             "F1": _f_cycle_checks, "G1": _g_checks, "H1": _h_checks, "I1": _i_checks, "K1": _jk_checks,
             "L1": _l_checks, "M6": _m_checks, "N4": _n_checks}
    for code in codes:
        await _paper(pg_tx, pid, code, {f"{code}-main": "主"})
        await _paper(pg_tx, pid, f"{code}-1", {f"{code}-sub": "子"})
    from app.services.wp_code_override_loader import load_wp_code_overrides
    from app.services.wp_account_host import same_account_component

    overrides = load_wp_code_overrides()
    for code, module in codes.items():
        if code == "D1":
            got = await module._load_d1_entries(pg_tx, pid)
        elif code == "D4":
            got = await module._load_d4_entries(pg_tx, pid)
        else:
            got = await module._load_entries(pg_tx, pid, code)
        assert same_account_component(f"{code}-1", code, overrides), f"{code}-1 不再是同组件，换一个子编码"
        assert got == ({f"{code}-main": "主", f"{code}-sub": "子"}, ""), code
