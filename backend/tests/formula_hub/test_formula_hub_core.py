"""公式管理数据中枢核心（spec formula-hub-data-chain-closure R1 / R3 / R5）：纯逻辑 + 端点鉴权。"""
from __future__ import annotations

import uuid

import pytest

from app.models.base import UserRole
from app.services.formula_hub import refresh as hub_refresh
from app.services.formula_hub import table_linkage as tl
from app.services.formula_hub.source_service import upstream_nodes

H1 = tl.load_registry()["H1"]
COST = H1["blocks"][0]


def _detail(*rows):
    return [dict(r) for r in rows]


# ── R5 表间关联 ──────────────────────────────────────────────────────────────


def test_link_adds_missing_group_and_fills_empty_rows():
    detail = _detail(
        {"rowId": "a1", "category": "运输工具", "name": "货车", "originalCostBegin": 100, "originalCostEnd": 120,
         "costEndAud": 118},
        {"rowId": "a2", "category": "房屋及建筑物", "name": "厂房", "originalCostBegin": 1000, "originalCostEnd": 1000},
    )
    audited = [{**H1["row_template"], "rowId": "row-c-房屋及建筑物", "category": "房屋及建筑物"}]
    rows, members = tl.link_block(H1, COST, audited, detail)
    by_cat = {r["category"]: r for r in rows}
    # 「运输工具」归一为「运输设备」并补行（动态行）
    assert set(by_cat) == {"房屋及建筑物", "运输设备"}
    car = by_cat["运输设备"]
    assert car["rowId"] == "row-c-运输设备"
    assert car["unadjusted"] == 120 and car["beginBalance"] == 100  # 空行用明细补
    assert car["audited"] == 120 and car["detailAudited"] == 118 and car["detailDiff"] == 2
    assert [m["rowId"] for m in members["运输设备"]] == ["a1"]


def test_link_never_overwrites_values_and_marks_missing_groups():
    detail = _detail({"category": "机器设备", "originalCostEnd": 500})
    audited = [
        {**H1["row_template"], "rowId": "row-c-机器设备", "category": "机器设备", "unadjusted": 480, "aje": 20},
        {**H1["row_template"], "rowId": "row-c-其他设备", "category": "其他设备", "unadjusted": 30},
    ]
    rows, _ = tl.link_block(H1, COST, audited, detail)
    machine, other = rows
    assert machine["unadjusted"] == 480 and machine["aje"] == 20  # 有数据的行不覆盖
    assert machine["audited"] == 500 and machine["detailDiff"] == 0
    assert other["detailMissing"] is True and other["unadjusted"] == 30  # 明细里没有：只标记、不删行
    assert "detailDiff" not in other


def test_link_skips_total_rows_and_is_idempotent():
    detail = _detail({"category": "办公设备", "originalCostEnd": 10}, {"name": "合计", "originalCostEnd": 10})
    first, _ = tl.link_block(H1, COST, None, detail)
    second, _ = tl.link_block(H1, COST, first, detail)
    assert first == second
    assert len(first) == 1 and first[0]["detailUnadjusted"] == 10


def test_i1_keeps_subtotal_rows_and_groups_like_frontend():
    """I1 的行清单里存着小计行：原样保留，新分组插在小计之前；分类缺失取 type，再缺取「其他」（同 fillFromDetail）。"""
    i1 = tl.load_registry()["I1"]
    cost = i1["blocks"][0]
    detail = _detail(
        {"rowId": "x1", "category": "软件", "costBegin": 10, "costIncrease": 5, "costDecrease": 1, "costEnd": 14},
        {"rowId": "x2", "type": "专利权", "costEnd": 7},
        {"rowId": "x3", "costEnd": 2},
    )
    audited = [
        {**i1["row_template"], "rowId": "row-c-软件", "category": "软件"},
        {**i1["row_template"], "rowId": "row-c-subtotal", "category": "无形资产-原值小计", "isSubtotal": True},
    ]
    rows, _ = tl.link_block(i1, cost, audited, detail)
    assert [r["category"] for r in rows] == ["软件", "专利权", "其他", "无形资产-原值小计"]
    soft = rows[0]
    assert (soft["beginBalance"], soft["increase"], soft["decrease"], soft["endBalance"], soft["unadjusted"]) == (10, 5, 1, 14, 14)
    assert rows[-1] == audited[-1]  # 小计行不动


@pytest.mark.parametrize(("raw", "expected"), [
    ("电子设备", "办公设备"), ("其他", "其他设备"), ("运输工具", "运输设备"), ("生产线", "机器设备"),
    ("房屋及建筑物", "房屋及建筑物"), ("", "其他设备"), ("土地使用权", "房屋及建筑物"),
])
def test_fa_category_normalizer_matches_frontend_rules(raw, expected):
    assert tl.normalize_fa_category(raw) == expected


def test_registry_entries_are_wellformed():
    for code, entry in tl.load_registry().items():
        assert all(i.startswith(f"{code}-") for i in tl.detail_items(entry) + tl.audited_items(entry))
        if "handler" in entry:  # 专用处理器：能导入、可调用
            assert callable(tl._handler(entry["handler"]))
            continue
        for block in entry["blocks"]:
            assert block["item_id"].startswith(f"{code}-") and block["sums"]
            for target, source in (block.get("fill_empty") or {}).items():
                assert source in block["sums"], f"{code} {block['item_id']}.{target} 补值来源未定义"


# ── R1 统一刷新编排 ───────────────────────────────────────────────────────────


def test_resolve_steps_adds_dependencies_in_order():
    assert hub_refresh.resolve_steps(["generate_notes"]) == ["recalc_tb", "generate_reports", "generate_notes"]
    with pytest.raises(hub_refresh.RefreshRequestError):
        hub_refresh.resolve_steps(["no_such_step"])


class _Session:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *exc):
        return False

    async def commit(self):
        pass


@pytest.mark.asyncio
async def test_failed_step_skips_only_its_dependents():
    calls: list[str] = []

    def ok(name):
        async def run(db, pid, year, ctx):
            calls.append(name)
            return {"done": name}
        return run

    async def boom(db, pid, year, ctx):
        calls.append("generate_reports")
        raise RuntimeError("报表生成故障")

    fns = {s: ok(s) for s in hub_refresh.STEPS}
    fns["generate_reports"] = boom
    progress: list[tuple[int, str]] = []

    async def report(cur, total, msg, stage):
        progress.append((cur, stage))
        return True

    result = await hub_refresh.run_refresh(
        project_id=uuid.uuid4(), year=2025, actor_id=uuid.uuid4(),
        steps=["recalc_tb", "generate_reports", "generate_notes", "push_formulas"],
        progress=report, session_factory=_Session, step_fns=fns,
    )
    steps = result["steps"]
    assert steps["generate_reports"]["status"] == "failed" and "报表生成故障" in steps["generate_reports"]["error"]
    assert steps["generate_notes"]["status"] == "skipped"  # 依赖报表
    assert steps["push_formulas"]["status"] == "completed"  # 报表失败与底稿关联无关
    assert calls == ["recalc_tb", "generate_reports", "push_formulas"]
    assert result["status"] == "partially_failed"
    assert [p[1] for p in progress] == ["recalc_tb", "generate_reports", "generate_notes", "push_formulas"]


@pytest.mark.asyncio
async def test_linkage_conflict_skips_push_and_disclosure_refresh():
    calls: list[str] = []

    def ok(name):
        async def run(db, pid, year, ctx):
            calls.append(name)
            return {"done": name}
        return run

    async def conflict(db, pid, year, ctx):
        calls.append("link_workpapers")
        return {"linked_codes": 2, "counts": {"conflict": 1, "linked": 1}, "results": [
            {"wp_code": "D1", "status": "conflict", "reason": "CAS 冲突"},
            {"wp_code": "D2", "status": "linked"},
        ]}

    fns = {step: ok(step) for step in hub_refresh.STEPS}
    fns["link_workpapers"] = conflict
    result = await hub_refresh.run_refresh(
        project_id=uuid.uuid4(), year=2025, actor_id=uuid.uuid4(),
        steps=["link_workpapers", "push_formulas", "refresh_notes"], step_fns=fns,
    )

    steps = result["steps"]
    assert steps["link_workpapers"]["status"] == "partially_failed"
    assert steps["link_workpapers"]["summary"]["blocking_wp_codes"] == ["D1"]
    assert steps["push_formulas"]["status"] == "skipped"
    assert steps["refresh_notes"]["status"] == "skipped"
    assert calls == ["recalc_tb", "link_workpapers"]
    assert result["status"] == "partially_failed"


@pytest.mark.asyncio
async def test_cancelled_lease_stops_remaining_steps():
    async def noop(db, pid, year, ctx):
        return {}

    async def report(cur, total, msg, stage):
        return cur == 0

    result = await hub_refresh.run_refresh(
        project_id=uuid.uuid4(), year=2025, actor_id=uuid.uuid4(),
        steps=["link_workpapers", "push_formulas", "refresh_notes"],
        progress=report, session_factory=_Session, step_fns={s: noop for s in hub_refresh.STEPS},
    )
    steps = result["steps"]
    assert steps["recalc_tb"]["status"] == "completed"
    assert steps["link_workpapers"]["status"] == "cancelled"
    assert steps["push_formulas"]["status"] == "pending"
    assert steps["refresh_notes"]["status"] == "pending"


@pytest.mark.asyncio
async def test_push_skip_count_is_not_a_skipped_step():
    """公式推送摘要里的 ``skipped`` 是跳过的格数：跑完了就是「完成」；只有声明 ``skipped: True`` 的步骤才算跳过。"""
    async def push(db, pid, year, ctx):
        return {"written": 12, "skipped": 95}

    async def runtime(db, pid, year, ctx):
        return {"skipped": True, "reason": "未勾选公式运行时范围"}

    async def report(cur, total, msg, stage):
        return True

    fns = {s: push for s in hub_refresh.STEPS}
    fns["apply_runtime"] = runtime
    result = await hub_refresh.run_refresh(
        project_id=uuid.uuid4(), year=2025, actor_id=uuid.uuid4(), steps=["recalc_tb", "push_formulas", "apply_runtime"],
        progress=report, session_factory=_Session, step_fns=fns,
    )
    assert result["steps"]["push_formulas"]["status"] == "completed"
    assert result["steps"]["apply_runtime"]["status"] == "skipped"
    assert result["steps"]["apply_runtime"]["reason"] == "未勾选公式运行时范围"


# ── R3 上游节点 ──────────────────────────────────────────────────────────────


def test_upstream_nodes_map_each_input_kind():
    prov = {"applied_attempt": {"inputs": [
        {"kind": "TB", "key": "1122|期末余额", "value": "10", "source_ref": "trial_balance:1122"},
        {"kind": "TB", "key": "1122|未审数", "value": "8", "source_ref": "trial_balance:1122"},
        {"kind": "TB_BALANCE", "key": "C1122 应收", "value": "8", "source_ref": "tb_balance:C1122"},
        {"kind": "ADJUSTMENT", "key": "AJE-1", "value": "2", "source_ref": "adjustment_group:g1"},
        {"kind": "TB_COMPONENT", "key": "审计调整", "value": "2", "source_ref": "adjustment:002:1122:aje"},
    ]}}
    nodes = upstream_nodes(prov, company_of={"1122": "002"})
    assert [(n["domain"], n["key"], n["drillable"]) for n in nodes] == [
        ("tb", "tb:002:1122:audited", True),
        ("tb", "tb:002:1122:unadjusted", True),
        ("four_table", "C1122", False),
        ("adjustment_group", "g1", False),
        ("adjustment", "adjustment:002:1122:aje", True),
    ]


# ── 端点鉴权（真判定链，只替换当前用户与会话） ──────────────────────────────────


@pytest.mark.asyncio
@pytest.mark.parametrize(("who", "status"), [("non_member", 403), ("readonly", 200)])
async def test_refresh_steps_requires_membership(monkeypatch, who, status):
    import app.routers.formula_hub as hub_router
    from tests.authz_world import TARGET_PROJECT_ID, sqlite_world

    async with sqlite_world(monkeypatch) as world:
        user = (await world.user(UserRole.auditor) if who == "non_member"
                else (await world.member("readonly", "auditor")).user)
        async with world.client(hub_router.router, user=user) as client:
            resp = await client.get(f"/api/projects/{TARGET_PROJECT_ID}/formula-hub/refresh/steps")
    assert resp.status_code == status, resp.text


@pytest.mark.asyncio
@pytest.mark.parametrize(("level", "status"), [("readonly", 403), ("edit", 200)])
async def test_submit_refresh_requires_edit_member(monkeypatch, level, status):
    import app.routers.formula_hub as hub_router
    from app.models.platform_job_models import PlatformJob, PlatformJobAttempt
    from tests.authz_world import TARGET_PROJECT_ID, sqlite_world

    async with sqlite_world(monkeypatch, extra_tables=(PlatformJob.__table__, PlatformJobAttempt.__table__)) as world:
        user = (await world.member(level, "auditor")).user
        async with world.client(hub_router.router, user=user) as client:
            resp = await client.post(f"/api/projects/{TARGET_PROJECT_ID}/formula-hub/refresh",
                                     json={"year": 2025, "steps": ["push_formulas"]})
    assert resp.status_code == status, resp.text
    if status == 200:
        body = resp.json()
        body = body.get("data", body)
        assert body["steps"] == ["recalc_tb", "push_formulas"] and body["job_id"]


# ── R5.5 关联清单棘轮 ────────────────────────────────────────────────────────

#: 只许升：已登记明细表 → 审定表关联的 D~N 主编码数
LINKED_FLOOR = 3
#: 只许降：后端读不到审定合计（前端没持久化）的主编码数
UNAVAILABLE_CEILING = 9


def test_linkage_inventory_is_current_and_ratchets():
    import importlib.util
    from pathlib import Path

    root = Path(__file__).resolve().parents[2]
    spec = importlib.util.spec_from_file_location("gen_inv", root / "scripts/gen/gen_wp_table_linkage_inventory.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    data = mod.build()
    committed = mod.OUT.read_bytes().decode("utf-8").replace("\r\n", "\n")
    assert committed == mod.render(data), "清单过期：重跑 gen_wp_table_linkage_inventory.py"
    assert data["counts"]["linked"] >= LINKED_FLOOR
    assert data["counts"]["audited_unavailable"] <= UNAVAILABLE_CEILING
    linked = {e["wp_code"] for e in data["entries"] if e["linked"]}
    assert linked == set(tl.linked_codes()), "注册表里的码必须都是公式推送登记的 D~N 主编码"
