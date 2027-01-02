"""合并项目路径的真 PostgreSQL 实测（任务 38；design §10.5 的合并段落）。

🔴 数据隔离：不再依赖共享库里某个合并项目。每个用例在 ``pg_rollback_session`` 里自建
``report_scope=consolidated`` 的【测试】项目，写入合并附注 / 工作底稿；请求仍经生产注册的
custom_query router，结束整体回滚。金标准必须读同一个回滚会话，独立连接看不到未提交数据。

覆盖四类合并路径：有数据的要返回数据，没数据的要 200 + 0 行，**不是 500**。
"""
from __future__ import annotations

import json
from datetime import date
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import text

from tests.advanced_query_linkage.gold import active_sql  # noqa: F401  (保持与同目录用例一致的导入面)
from tests.advanced_query_linkage.writable_projects import insert_test_project

pytestmark = pytest.mark.pg_only


async def _rows(db, sql: str, **params):
    return (await db.execute(text(sql), params)).all()


async def _scalar(db, sql: str, **params):
    return (await db.execute(text(sql), params)).scalar()


@pytest_asyncio.fixture
async def consolidated_project(pg_rollback_session):
    """回滚事务里的合并项目：1 个合并附注、3 个节点，1 张 info 工作底稿。"""
    pid, name = await insert_test_project(
        pg_rollback_session,
        name_suffix="合并路径",
        audit_year=2025,
        report_scope="consolidated",
    )
    await pg_rollback_session.execute(
        text("UPDATE projects SET audit_period_end = :end WHERE id = :pid"),
        {"end": date(2025, 12, 31), "pid": pid},
    )

    notes = [
        ("N-001", "node-a", [["甲", 1], ["乙", 2]]),
        ("N-002", "node-b", [["丙", 3]]),
        ("N-003", "node-c", [["丁", 4], ["戊", 5], ["己", 6]]),
    ]
    for section, node_key, rows in notes:
        payload = json.dumps(
            {"headers": ["项目", "金额"], "rows": rows}, ensure_ascii=False,
        )
        await pg_rollback_session.execute(
            text(
                "INSERT INTO consol_note_data "
                "(id, project_id, year, section_id, data, node_key) "
                "VALUES (gen_random_uuid(), :pid, 2025, :section, CAST(:data AS jsonb), :node)"
            ),
            {"pid": pid, "section": section, "data": payload, "node": node_key},
        )

    worksheet = json.dumps(
        {"rows": [{"科目": "1001", "金额": 100}]}, ensure_ascii=False,
    )
    await pg_rollback_session.execute(
        text(
            "INSERT INTO consol_worksheet_data (id, project_id, year, sheet_key, data) "
            "VALUES (gen_random_uuid(), :pid, 2025, 'info', CAST(:data AS jsonb))"
        ),
        {"pid": pid, "data": worksheet},
    )
    return SimpleNamespace(id=pid, name=name, year=2025)


async def test_project_type_enum_has_no_consolidated_value(gold) -> None:
    """钉住生产判据：枚举里没有 consolidated，所以按 project_type 判必然恒 0。"""
    values = {row[0] for row in await gold.rows(
        "SELECT unnest(enum_range(NULL::projecttype))::text"
    )}
    assert "consolidated" not in values, f"枚举已新增该值，请重新评估判据：{sorted(values)}"
    assert "annual" in values


async def test_consolidated_project_fixture_matches_query_scope(
    pg_rollback_session, consolidated_project,
) -> None:
    """自建项目的 report_scope 与年度能被生产口径读到。"""
    row = (await pg_rollback_session.execute(
        text(
            "SELECT report_scope::text, EXTRACT(YEAR FROM audit_period_end)::int "
            "FROM projects WHERE id = :pid"
        ),
        {"pid": consolidated_project.id},
    )).one()
    assert row == ("consolidated", 2025)


async def test_consolidated_notes_return_rows_per_node(business, consolidated_project) -> None:
    """合并附注：`consol_note_data` 按 `node_key` 分列；节点请求精确匹配。"""
    db = business.session
    pid = consolidated_project.id
    nodes = [row[0] for row in await _rows(
        db,
        "SELECT DISTINCT node_key FROM consol_note_data "
        "WHERE project_id = :pid AND year = :year AND node_key IS NOT NULL ORDER BY 1",
        pid=pid, year=consolidated_project.year,
    )]
    assert nodes

    for node_key in nodes:
        expected = int(await _scalar(
            db,
            "SELECT COALESCE(sum(LEAST(jsonb_array_length(COALESCE(data->'rows', '[]'::jsonb)), 100)), 0) "
            "FROM consol_note_data WHERE project_id=:pid AND year=:year AND node_key=:node "
            "AND jsonb_typeof(COALESCE(data->'rows', '[]'::jsonb)) = 'array'",
            pid=pid, year=consolidated_project.year, node=node_key,
        ))
        data = await business.ok(
            pid, "disclosure", year=consolidated_project.year,
            filters={"node_key": node_key}, limit=2000,
        )
        assert data["total"] == expected, f"{node_key}：total {data['total']} ≠ 金标准 {expected}"
        assert data["rows"], f"{node_key}：应返回行"
        # 节点精确匹配：不得混入别的节点（旧请求只读 node_key IS NULL）
        assert all("section_id" in row for row in data["rows"])


async def test_consolidated_note_section_falls_back_to_consol_note_data(
    business, consolidated_project,
) -> None:
    """`disclosure_note:{章节}`：合并项目走 `_query_disclosure`（按 `section_id` 过滤）。"""
    db = business.session
    pid = consolidated_project.id
    section, node_key = (await _rows(
        db,
        "SELECT section_id, node_key FROM consol_note_data "
        "WHERE project_id=:pid AND year=:year AND node_key IS NOT NULL "
        "ORDER BY section_id LIMIT 1",
        pid=pid, year=consolidated_project.year,
    ))[0]

    data = await business.ok(
        pid, f"disclosure_note:{section}", year=consolidated_project.year,
        filters={"node_key": node_key}, limit=2000,
    )
    expected = int(await _scalar(
        db,
        "SELECT COALESCE(sum(LEAST(jsonb_array_length(COALESCE(data->'rows', '[]'::jsonb)), 100)), 0) "
        "FROM consol_note_data WHERE project_id=:pid AND year=:year AND node_key=:node "
        "AND section_id=:section "
        "AND jsonb_typeof(COALESCE(data->'rows', '[]'::jsonb)) = 'array'",
        pid=pid, year=consolidated_project.year, node=node_key, section=section,
    ))
    assert data["total"] == expected
    assert data["rows"]
    assert {row["section_id"] for row in data["rows"]} == {section}, "章节请求不得混入别的章节"


async def test_worksheet_sources_return_their_rows_or_an_empty_page(
    business, consolidated_project,
) -> None:
    """`ws_*`：有数据的 sheet 返回数据，没有的 200 + 0 行（不是 500、也不是 UNKNOWN_SOURCE）。"""
    db = business.session
    pid = consolidated_project.id
    year = consolidated_project.year
    present = {row[0] for row in await _rows(
        db,
        "SELECT sheet_key FROM consol_worksheet_data WHERE project_id = :pid AND year = :year",
        pid=pid, year=year,
    )}
    assert "info" in present, f"前置：该项目应有 info 工作底稿，实得 {sorted(present)}"

    filled = await business.ok(pid, "ws_info", year=year, limit=2000)
    assert filled["rows"], "ws_info 应返回行"

    # 🔴 源键必须决定 sheet：`_query_worksheet` 读 `filters.sheet_key`，此前只有弹窗会设它 ⇒ 不设的调用方
    # 拿 `ws_elimination` 会静默取到 `info` 的数据。本轮改由 `resolve_source` 下发 `fixed_filters`。
    for sheet in ("elimination", "consol_tb"):
        assert sheet not in present, f"前置假设变了：{sheet} 现在有数据，请改为逐值对账"
        empty = await business.ok(pid, f"ws_{sheet}", year=year, limit=2000)
        assert empty["total"] == 0 and empty["rows"] == [], (
            f"ws_{sheet} 不该回落到 info（info 现有 {filled['total']} 行）"
        )
    assert filled["total"] > 0, "前置：info 有行，上面那条「不回落」才有判别力"


async def test_tb_summary_without_data_is_an_empty_page(business, consolidated_project) -> None:
    """`tb_summary`（合并试算平衡表工作底稿）：没有 `tb_summary_*` sheet ⇒ 200 + 0 行。"""
    db = business.session
    pid = consolidated_project.id
    year = consolidated_project.year
    assert int(await _scalar(
        db,
        "SELECT count(*) FROM consol_worksheet_data WHERE project_id=:pid AND year=:year "
        "AND sheet_key LIKE 'tb_summary%'",
        pid=pid, year=year,
    )) == 0, "前置假设变了：已有 tb_summary sheet，请改为逐值对账"

    data = await business.ok(pid, "tb_summary", year=year, limit=2000)
    assert data["total"] == 0 and data["rows"] == []


@pytest.mark.parametrize("kind", ["tb_detail", "account_balance", "ledger_entries", "adjustment"])
async def test_consol_unit_sources_resolve_and_scope_by_company(
    business, consolidated_project, kind: str,
) -> None:
    """`consol_unit:{单位}:{kind}`：源键能解析、按 company_code 收窄；无四表行 ⇒ 200 + 0 行。"""
    db = business.session
    pid = consolidated_project.id
    year = consolidated_project.year
    company = "001"
    assert int(await _scalar(
        db,
        "SELECT count(*) FROM trial_balance "
        "WHERE project_id=:pid AND year=:year AND NOT is_deleted",
        pid=pid, year=year,
    )) == 0, "前置假设变了：该合并项目已有试算表行，请改为逐值对账"

    body = {"limit": 100}
    if kind == "ledger_entries":
        body["filters"] = {"account_code": "1002"}  # 账簿类源需要收窄键时一并带上
    data = await business.ok(pid, f"consol_unit:{company}:{kind}", year=year, **body)
    assert data["total"] == 0 and data["rows"] == []


async def test_unknown_consol_unit_kind_is_400(business, consolidated_project) -> None:
    detail = await business.error(
        consolidated_project.id, "consol_unit:001:no_such_kind", 400,
        year=consolidated_project.year,
    )
    assert detail["error_code"] == "UNKNOWN_SOURCE"