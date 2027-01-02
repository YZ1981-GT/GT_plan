"""B60-1 工时表进底稿批量导入导出包（spec b60-bulk-package-b-cycle）。

真 SQLite + 真 SQL（夹具与 ``test_b60_hour_budget_io`` 同一份）：批量适配器直调服务层，按批量对话框的
三种冲突策略导入；目录登记、清单目标底稿、对话框循环项用真目录与真解析函数。
"""
from __future__ import annotations

import json
from uuid import UUID

import pytest
import sqlalchemy as sa

from app.services import b60_hour_budget_io as io_svc
from app.services.bulk_tab import IE_ADAPTER_REGISTRY, export_tab, import_tab
from app.services.bulk_tab._b_cycle_adapters import B601_API_PREFIX
from app.services.bulk_tab.xlsx_content_hash import xlsx_content_sha256
from tests.test_b60_hour_budget_io import ROWS, T7, T9, _edit, _make_wp, _seed, _stored  # noqa: F401

pytest_plugins = ["tests.test_b60_hour_budget_io"]

PREFIX = B601_API_PREFIX


def _rows(stored) -> list[dict]:
    return json.loads(stored.remark)


# ─── 登记 ─────────────────────────────────────────────────────────────────


def test_catalog_registers_b601_and_adapter_exists():
    from app.services.acnr.catalog import list_sheets

    b = [s for s in list_sheets(cycle="B", import_export_only=True)]
    assert [(s["addr_id"], s["import_export"]["api_prefix"], s["import_export"]["item_id"]) for s in b] == [
        ("B60/B60-1", PREFIX, io_svc.STORE_ITEM_ID)
    ]
    assert PREFIX in IE_ADAPTER_REGISTRY


def test_importing_bulk_package_alone_registers_b601():
    """生产路径只导入 ``app.services.bulk_tab`` 包：新进程里只导入包，B60-1 适配器就得在（本文件直接导入了适配器模块，测不到）。"""
    import subprocess
    import sys
    from pathlib import Path

    code = (
        "import sys, app.services.bulk_tab as b; "
        "sys.exit(0 if 'b60-hour-budget' in b.IE_ADAPTER_REGISTRY else 3)"
    )
    r = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr[-800:]


def test_dialog_offers_b_with_chinese_name():
    from app.services.bulk_tab.manifest_builder import supported_cycles
    from app.services.bulk_tab.scenario_registry import cycle_options_for_ui

    assert "B" in supported_cycles()
    b = next(o for o in cycle_options_for_ui() if o["code"] == "B")
    assert b == {"code": "B", "name": "初步业务", "supported": True, "unsupportedReason": ""}


# ─── 导出 ─────────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_bulk_export_matches_page_export(db, wp):
    await _seed(db, wp.id, ROWS)
    data = await export_tab(db, wp.id, PREFIX, "B60-1", "data")
    assert xlsx_content_sha256(data) == xlsx_content_sha256(await io_svc.export_data(db, wp.id))
    template = await export_tab(db, wp.id, PREFIX, "B60-1", "template")
    assert xlsx_content_sha256(template) == xlsx_content_sha256(await io_svc.export_template(db, wp.id))


# ─── 导入：三种策略 ─────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_overwrite_merges_like_page_import(db, wp):
    await _seed(db, wp.id, ROWS)
    content = _edit(await io_svc.export_data(db, wp.id), {"C9": 45, "B8": "赵六"})
    result = await import_tab(db, wp.id, PREFIX, "B60-1", content, "overwrite")
    assert (result.status, result.rows_imported, result.errors) == ("success", 2, [])
    rows = _rows(await _stored(db, wp.id))
    assert rows[1]["budget_execution_hours"] == 45 and rows[3]["member_name"] == "赵六"


@pytest.mark.asyncio
async def test_unchanged_file_does_not_write(db, wp):
    await _seed(db, wp.id, ROWS)
    before = await _stored(db, wp.id)
    result = await import_tab(db, wp.id, PREFIX, "B60-1", await io_svc.export_data(db, wp.id), "reject")
    assert (result.status, result.rows_imported) == ("success", 0)  # 不改动 ⇒ reject 也照常成功
    assert await _stored(db, wp.id) == before


@pytest.mark.asyncio
async def test_fill_empty_only_fills_blank_cells(db, wp):
    await _seed(db, wp.id, ROWS)
    # 张三那行：执行工时已有 8（不动），实际复核工时空（填）；新行赵六照建
    content = _edit(await io_svc.export_data(db, wp.id), {"C7": 99, "H7": 1.5, "B8": "赵六", "C8": 4})
    result = await import_tab(db, wp.id, PREFIX, "B60-1", content, "fill-empty")
    assert result.status == "success"
    rows = _rows(await _stored(db, wp.id))
    assert rows[0]["budget_execution_hours"] == "8" and rows[0]["actual_review_hours"] == 1.5
    assert rows[0]["variance_note"] == ""  # 空串原样（文件里也空）
    assert rows[3]["member_name"] == "赵六" and rows[3]["budget_execution_hours"] == 4


@pytest.mark.asyncio
async def test_reject_refuses_when_store_has_data(db, wp):
    await _seed(db, wp.id, ROWS)
    before = await _stored(db, wp.id)
    content = _edit(await io_svc.export_data(db, wp.id), {"C9": 45})
    result = await import_tab(db, wp.id, PREFIX, "B60-1", content, "reject")
    assert result.status == "failed" and "遇已有数据拒绝" in result.errors[0]
    assert await _stored(db, wp.id) == before


@pytest.mark.asyncio
async def test_reject_writes_when_store_is_empty(db, wp):
    content = _edit(await io_svc.export_template(db, wp.id), {"B7": "张三", "C7": 8})
    result = await import_tab(db, wp.id, PREFIX, "B60-1", content, "reject")
    assert (result.status, result.rows_imported) == ("success", 1)
    assert _rows(await _stored(db, wp.id))[0]["rowUuid"] == T7


@pytest.mark.asyncio
async def test_unknown_strategy_is_refused(db, wp):
    with pytest.raises(ValueError, match="不支持的导入策略"):
        await io_svc.import_data(db, wp.id, await io_svc.export_template(db, wp.id), strategy="merge")


# ─── 失败不写库 ─────────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_bad_file_and_wrong_workpaper_fail_without_writing(db, wp):
    await _seed(db, wp.id, ROWS)
    before = await _stored(db, wp.id)
    bad = _edit(await io_svc.export_data(db, wp.id), {"B5": "名字"})
    result = await import_tab(db, wp.id, PREFIX, "B60-1", bad, "overwrite")
    assert result.status == "failed" and "表头" in result.errors[0]
    assert await _stored(db, wp.id) == before

    b60 = await _make_wp(db, "B60")
    result = await import_tab(db, b60.id, PREFIX, "B60-1", await io_svc.export_data(db, wp.id), "overwrite")
    assert result.status == "failed" and "这张底稿是 B60" in result.errors[0]
    count = (await db.execute(sa.text("SELECT count(*) FROM checklist_responses WHERE wp_id = :w"), {"w": b60.id})).scalar()
    assert count == 0


# ─── 清单目标底稿：B60-1 自己，不换成 B60 ───────────────────────────────────


@pytest.mark.asyncio
async def test_manifest_targets_b601_itself(db, wp, monkeypatch):
    """清单的目标底稿 = B60-1 自己：页签编码解析到 B60-1，真 ``host_workpaper_id`` 按整册登记不换成 B60。

    ``resolve_instance`` 走 ORM 全列模型，这里只替它返回「按 wp_code 找到的那张」（真实现只按
    ``wp_code == sheet_code`` 查）；主底稿换算用真函数、真 SQL。
    """
    from app.services.acnr import manifest as acnr_manifest

    await db.execute(sa.text("ALTER TABLE wp_index ADD COLUMN is_deleted BOOLEAN NOT NULL DEFAULT 0"))
    await db.execute(sa.text("ALTER TABLE working_paper ADD COLUMN updated_at TIMESTAMP"))
    # 同项目建一张 B60 主底稿：去掉整册登记时 _locate_host 就会把 B60-1 换成它（变异据此打红）
    b60_index, b60_id = str(UUID(int=0xB60)), str(UUID(int=0xB600))
    await db.execute(sa.text("INSERT INTO wp_index (id, wp_code) VALUES (:i, 'B60')"), {"i": b60_index})
    await db.execute(
        sa.text("INSERT INTO working_paper (id, project_id, wp_index_id, is_deleted, updated_at) "
                "VALUES (:id, :p, :i, false, CURRENT_TIMESTAMP)"),
        {"id": b60_id, "p": wp.project_id, "i": b60_index},
    )
    await db.commit()
    seen: list[tuple[str, str]] = []

    class _Found:
        found, wp_id, jump_route = True, UUID(wp.id), "/x"

    async def _resolve(**kw):
        seen.append((kw["parent_wp_code"], kw["sheet_code"]))
        return _Found()

    monkeypatch.setattr(acnr_manifest, "resolve_instance", _resolve)
    entries = await acnr_manifest.list_import_export(db, UUID(wp.project_id), cycle="B")
    assert seen == [("B60", "B60-1")]
    assert [(e["sheet_code"], e["api_prefix"], e["wp_id"], e["resolved_wp_id"]) for e in entries] == [
        ("B60-1", PREFIX, wp.id, wp.id)
    ]
    assert b60_id not in {e["wp_id"] for e in entries}
