"""D3 Task 5：性能基线 + adapter_registered 现状登记（判据脚本，非生产代码）。

spec: d3-sync-coverage-via-row-table-engine · Task 5
Requirements: 6.1, 6.4, 7.3

本脚本现测两件事：
1. 真栈三端点（pending-mutations / store-projection / materialize）与整册 materialize
   是否可跑 —— 依赖 `_registration()`（`wp_sync_router.py`）成功解析 D3 的 adapter。
   若不可跑，如实记录失败原因，并给出**引擎层**（跳过 adapter 分派）的合成基线替代口径。
2. `store_field_count` / `field_count` 的实测值（引擎层，非端点层——端点层因①不可达）。

🔴 不得用 store_field_count 与 field_count 作差推断数据丢失（两者口径不同，
   `store_field_count` 是纯 store payload 现算字段数，`field_count` 是叠加 published
   substrate 基线脚手架之后的字段数，差值主要是脚手架占位字段，不是「丢数据」）。

用法（仓库根，需要真库 `audit-postgres` 可连，不需要真后端进程）::

    python -m pytest backend/tests/workpaper_sync/test_task5_d3_performance_baseline.py -v -s
"""
from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest

_REPO = Path(__file__).resolve().parents[3]
_BACKEND = _REPO / "backend"
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))
os.environ.setdefault("DB_DISABLE_SSL", "True")

D3_ENTRY_ID = "xlsx/gt-d3-prepaid-accounts"


# ═══════════════════════════════════════════════════════════════════════════
# 1. 真栈三端点 + 整册 materialize —— 实测尝试（预期因 adapter 未注册而不可达）
# ═══════════════════════════════════════════════════════════════════════════


@pytest.mark.pg_only  # 连真库：没有可用 PG 时跳过而不是红在连库上
async def test_real_registration_path_completes_but_d3_stays_unregistered() -> None:
    """真实生产路径：`_attach_pilot_adapters` 等价调用（`register_from_manifest`）。

    这是 `store-projection` / `pending-mutations` / `materialize` 三端点共同的唯一前置门
    （`wp_sync_router._registration()`）。本判据只记录「现状跑不跑得到 D3」，不断言应该修好
    （那是 provisioning / 契约重发布的范围，不在本 spec）。

    🔴 2026-10-10 现状更新（spec d2-online-edit-platform-closure）：原判据断言全量注册
    **会抛**（当时 D3 轮次之前的 entry 契约漂移会先炸）。此后两件事让这个前提不再成立：
    ① spec workpaper-sync-registration-isolation-and-d2-republish 给 manifest 注册加了逐 entry
    隔离（漂移记进 `failures`，不再上抛）；② 本 spec R1 修好了 N1/N2/N3/N5 调用不存在的
    `_L.attach_adapters`（`AttributeError` 不在隔离范围内，曾把整条注册链打断）。
    现在全量注册跑完，D3 是否被注册由它**自己**的原因决定 —— 见下一条（capability 未启用）。
    """
    from app.core.database import async_session
    from app.services.workpaper_sync.adapters.registry import build_production_registry

    async with async_session() as session:
        registry = build_production_registry()
        outcome = await registry.register_from_manifest(session=session)
    print(
        f"\n[real-stack] register_from_manifest() 完成：registered={len(outcome.registered_entry_ids)} "
        f"reasons={len(outcome.reasons)} failures={len(outcome.failures)}"
    )
    if D3_ENTRY_ID in outcome.registered_entry_ids:
        assert D3_ENTRY_ID not in outcome.failures
    else:
        assert D3_ENTRY_ID in outcome.reasons or D3_ENTRY_ID in outcome.failures, (
            "D3 既没注册也没给原因 ⇒ 被静默跳过（AC 5.12 的记账等式被破坏）"
        )


async def test_d3_isolated_attach_follows_the_landed_capability_gate(monkeypatch) -> None:
    """D3 已按第一期证据终裁双向：capability 门打开，且门本身还能拒绝未终裁的清册。

    2026-12-11 以前本测试钉的是「capability 未启用 ⇒ attach 在查库前返回 ()」。
    2027-01-01 任务 12 终裁之后那条短路不再是现状。新判据：
    现册 capability / adapter / 三份证据成立；把 capability 或 adapter 改掉后门关闭；
    门开着时 attach 会去问可见 representation，问不到就不注册空壳 adapter。
    """
    from app.services.workpaper_sync.adapters.registry import WorkpaperSyncAdapterRegistry
    from app.services.workpaper_sync.entry_profile import (
        load_entry_manifest,
        manifest_entries_by_id,
    )
    from app.services.workpaper_sync.phase5_d3_prepaid_receipts import (
        ADAPTER_ID,
        attach_pilot_adapters as attach_d3_pilot_adapters,
        manifest_capability_enabled,
    )
    from tests.workpaper_sync.test_phase1_adjudication_evidence import evidence_problems

    raw_manifest = load_entry_manifest()
    entries = manifest_entries_by_id(raw_manifest)
    d3_entry = entries.get(D3_ENTRY_ID)
    assert d3_entry is not None, "manifest 必须含 D3 entry，否则连判定对象都没有"
    assert d3_entry.get("capability") == "bidirectional"
    assert d3_entry.get("adapter_id") == ADAPTER_ID
    assert d3_entry.get("adjudication_source") == "reviewed_overlay"
    assert evidence_problems(D3_ENTRY_ID, d3_entry) == []
    assert manifest_capability_enabled() is True

    blocked = json.loads(json.dumps(raw_manifest))
    for row in blocked["entries"]:
        if row["entry_id"] == D3_ENTRY_ID:
            row["capability"] = None
            row["adjudication_state"] = "pending"
    assert manifest_capability_enabled(manifest=blocked) is False
    wrong_adapter = json.loads(json.dumps(raw_manifest))
    for row in wrong_adapter["entries"]:
        if row["entry_id"] == D3_ENTRY_ID:
            row["adapter_id"] = "d3.other"
    assert manifest_capability_enabled(manifest=wrong_adapter) is False

    seen: list[str] = []

    async def _no_representation(session, *, entry_id):  # noqa: ANN001
        seen.append(entry_id)
        return None

    monkeypatch.setattr(
        "app.services.workpaper_sync.projection_target_resolution.resolve_visible_current_representation_id",
        _no_representation,
    )
    registry = WorkpaperSyncAdapterRegistry(manifest=raw_manifest)
    ids = await attach_d3_pilot_adapters(registry, session=object())
    assert seen == [D3_ENTRY_ID], seen
    assert ids == (), ids


# ═══════════════════════════════════════════════════════════════════════════
# 2. 合成基线替代口径 —— 引擎层耗时（跳过 adapter 分派，不冒充真栈）
# ═══════════════════════════════════════════════════════════════════════════


def _d3_contract() -> Any:
    from app.services.workpaper_sync.phase5_d3_prepaid_receipts import (
        assert_contract_file_matches_source,
    )

    return assert_contract_file_matches_source()


def _synthetic_rows(n: int) -> str:
    """构造 n 行 D3-2 明细表的合成 JSON payload（字段形状仿真实 rowId+业务字段）。"""
    rows = [
        {
            "rowId": f"GTROW-D32-SYNTH-{i:06d}",
            "customerName": f"synthetic-customer-{i}",
            "openingBalanceCredit": 1000.0 + i,
            "currentCreditAmount": 500.0 + i,
            "currentDebitAmount": 200.0 + i,
            "closingBalanceCredit": 1300.0 + i,
            "agingWithinYear": 800.0 + i,
            "aging1to2Years": 300.0 + i,
            "aging2to3Years": 150.0 + i,
            "agingOver3Years": 50.0 + i,
            "remark": f"synth-remark-{i}",
        }
        for i in range(n)
    ]
    return json.dumps(rows, ensure_ascii=False)


@pytest.mark.parametrize("n_rows", [1, 10, 50, 200])
def test_synthetic_engine_layer_baseline_build_store_projection(n_rows: int) -> None:
    """引擎层耗时基线：`build_store_projection`（跳过 adapter 分派 + DB + HTTP）。

    🔴 这不是端到端真栈耗时——不含 HTTP 往返 / guard / registration / materialize 写盘 /
    OnlyOffice room。只测「provider 把 store payload 现算成 projection」这一段纯函数耗时，
    作为 adapter_registered 解除之前唯一可离线现测的替代信号。
    """
    from app.services.workpaper_sync.phase5_d3_prepaid_receipts import (
        build_store_projection,
    )

    contract = _d3_contract()
    payload = _synthetic_rows(n_rows)
    started = time.perf_counter()
    projection = build_store_projection(payload, contract=contract)
    elapsed_ms = (time.perf_counter() - started) * 1000
    field_count = len(projection.values)
    print(
        f"\n[synthetic-engine] n_rows={n_rows} store_field_count(values)={field_count} "
        f"elapsed_ms={elapsed_ms:.3f}"
    )
    assert field_count > 0, "合成 payload 非空时投影不得为空"


@pytest.mark.pg_only  # 连真库：没有可用 PG 时跳过而不是红在连库上
async def test_real_db_payload_engine_layer_store_field_count() -> None:
    """用真库现有的 1 行真实 D3-det-rows 载荷（59 字节）现测 store_field_count。

    这是「引擎层」口径（`len(store_projection.values)`），与端点层 `store-projection` 返回的
    `store_field_count` 定义逐字相同（`store_projection_response.py:234`
    `store_field_count = len(store_projection.values)`），区别只是本判据跳过了
    `_overlay_with_published_substrate`（那一步需要 `_registration()` 先成功，不可达）。

    🔴 环境注意（Windows only）：本文件前两个用例已用 `async_session()` 跨越了 pytest-asyncio
    的函数级事件循环边界，模块级 `engine` 连接池里可能残留绑定在**已关闭**循环上的连接
    （`ProactorEventLoop` + asyncpg 已知交互问题，非本判据的产品代码缺陷）。显式
    `await engine.dispose()` 清空池，强制本测试用当前循环重新建连接。
    """
    from app.core.database import async_session, engine
    import sqlalchemy as sa

    from app.services.workpaper_sync.phase5_d3_prepaid_receipts import (
        STORE_ITEM_ID,
        build_store_projection,
    )

    await engine.dispose()
    async with async_session() as session:
        row = (
            await session.execute(
                sa.text(
                    "SELECT remark FROM checklist_responses WHERE item_id = :item LIMIT 1"
                ),
                {"item": STORE_ITEM_ID},
            )
        ).scalar_one_or_none()
        payload = str(row) if row is not None else None
    assert payload is not None, f"真库应有 {STORE_ITEM_ID} 至少一行（Task 1 证据已确认）"
    contract = _d3_contract()
    started = time.perf_counter()
    projection = build_store_projection(payload, contract=contract)
    elapsed_ms = (time.perf_counter() - started) * 1000
    store_field_count = len(projection.values)
    print(
        f"\n[real-db-payload] item={STORE_ITEM_ID!r} payload_bytes={len(payload)} "
        f"store_field_count={store_field_count} elapsed_ms={elapsed_ms:.3f}"
    )
    print(
        "[real-db-payload] 🔴 本值是「引擎层 store_field_count」（跳过 substrate overlay），"
        "不等于端点层 field_count（那个会再叠加 published 基线脚手架字段）——两者不同口径，"
        "不得作差推断丢失字段。"
    )
    assert store_field_count > 0
