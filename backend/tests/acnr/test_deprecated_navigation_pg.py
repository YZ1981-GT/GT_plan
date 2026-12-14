"""T10（pg_only、只读回滚）：停用条目导航仍可达（design §3.3 / §3.4）。

- 未删项目里的 K14~K18 底稿经 `resolve_instance` 可达，`full_resolve` 带项目上下文时
  仍标停用、带 replaced_by，并附上项目实例 wp_id；
- 孤儿 cell 的父 sheet（I6-7 等 5 张补登 sheet）在有 wp_index 实例的项目里经 `resolve_instance` 可达。
项目与实例由真库现查（不写死 id，也**不写死数量**——项目增删属环境事实不是缺陷），
K14~K18 五个编码都还须有实例（缺任一即红），整库无业务数据即显式 skip（防空转）。
"""
from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.services.acnr.resolver import full_resolve, resolve_instance

pytestmark = [pytest.mark.pg_only]

_K = ("K14", "K15", "K16", "K17", "K18")
_PLATFORM = ("I6-7", "J2-5", "J3-4", "J3-5", "M6-5")
_PARENT = {"I6-7": "I6", "J2-5": "J2", "J3-4": "J3", "J3-5": "J3", "M6-5": "M6"}


async def _with_session(fn):
    eng = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    try:
        async with async_sessionmaker(eng, expire_on_commit=False)() as s:
            await s.execute(text("SET TRANSACTION READ ONLY"))
            try:
                return await fn(s)
            finally:
                await s.rollback()
    finally:
        await eng.dispose()


async def _require_business_data(s) -> bool:
    """空库（CI bootstrap：迁移后无业务数据）显式 skip —— 环境事实而非掩盖失败。

    🔴 2026-11-24：CI backend-tests 连的是一次性空库（无项目/无底稿），
    本文件两条判据按「真库有 19 条 K14~K18 实例」设计，空库下断言 (0,0) 必红。
    与 tests/four_table 连库守卫的空库 skip 同口径。
    """
    n = (await s.execute(text(
        "SELECT count(*) FROM wp_index w JOIN projects p ON p.id = w.project_id "
        "WHERE COALESCE(p.is_deleted, false) = false AND COALESCE(w.is_deleted, false) = false"
    ))).scalar()
    if not n:
        pytest.skip("bootstrap 空库：wp_index/projects 无业务数据 —— 真库判据待有数据的环境")
    return True


async def _instances(s, codes) -> list[tuple[str, str, str]]:
    rows = (await s.execute(text(
        "SELECT w.project_id::text, w.wp_code, w.id::text FROM wp_index w JOIN projects p ON p.id = w.project_id "
        "WHERE w.wp_code = ANY(:codes) AND COALESCE(p.is_deleted, false) = false "
        "AND COALESCE(w.is_deleted, false) = false ORDER BY 1, 2"), {"codes": list(codes)})).all()
    return [tuple(r) for r in rows]


@pytest.mark.asyncio
async def test_k14_k18_reachable_and_marked_deprecated():
    async def run(s):
        await _require_business_data(s)
        inst = await _instances(s, _K)
        # 🔴 判据不钉死项目数/实例数（2026-12-14 修）：原断言 `== 4 项目 / == 19 实例` 是
        # 2026-11-25 提交时点的共享库快照，此后【测试】安徽链路复刻与首汽租车两项目被删
        # ⇒ 现库 2 项目 / 10 实例，钉死数字的项目增删必红，而那不是 ACNR 缺陷。
        # 改为校验与项目存亡无关的**结构性不变量**，项目/实例数由真库现算并如实回传：
        #   ① 每个 K 码至少有一个未删项目实例（五个停用编码都仍在用，否则目录停用登记失去对象）
        #   ② 逐实例可达 + 标停用 + 带 replaced_by + wp_id 与 resolve_instance 一致（原核心判据不变）
        # 空实例集已由 _require_business_data 的整库判据兜住；此处再卡 K 码专属下限防空转。
        by_code: dict[str, set[str]] = {}
        for pid, code, _ in inst:
            by_code.setdefault(code, set()).add(pid)
        missing = [c for c in _K if c not in by_code]
        assert not missing, f"K14~K18 中这些编码在未删项目里已无底稿实例：{missing}"
        for pid, code, _ in inst:
            ri = await resolve_instance(db=s, project_id=uuid.UUID(pid), parent_wp_code=code, sheet_code=code)
            assert ri.found and ri.wp_id, (pid, code, ri.error)
            r = await full_resolve(addr_id=f"{code}/{code}", project_id=pid, db=s)
            assert r.found and r.deprecated is True and r.replaced_by, (pid, code)
            assert r.wp_id == str(ri.wp_id), (pid, code, r.wp_id, ri.wp_id)
        return len(inst), len(by_code)

    n_inst, n_projects = await _with_session(run)
    assert n_inst >= len(_K) and n_projects >= 1, (n_inst, n_projects)


@pytest.mark.asyncio
async def test_orphan_parent_sheets_reachable_in_projects_with_instances():
    async def run(s):
        await _require_business_data(s)
        inst = await _instances(s, _PLATFORM)
        assert {c for _, c, _ in inst} == set(_PLATFORM), inst
        for pid, code, _ in inst:
            ri = await resolve_instance(db=s, project_id=uuid.UUID(pid), parent_wp_code=_PARENT[code], sheet_code=code)
            assert ri.found and ri.wp_id, (pid, code, ri.error)
        return len(inst)

    assert await _with_session(run) >= 5
