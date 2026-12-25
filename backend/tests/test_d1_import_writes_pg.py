"""D1 Excel 导入写库在真 PG 上（spec consol-note-d1-refresh-integrity 收尾）。

SQLite 测不出这一类：SQLite 弱类型，PG 上 ``checklist_responses.project_id`` NOT NULL 无默认、先校验待插入元组
再判 ``ON CONFLICT``（漏写时新行、已有行都报 NotNullViolation），``updated_at`` 是 timestamptz。在
``DATABASE_URL`` 指向的库里建临时 schema 跑（同 ``tests/formula_runtime/test_workpaper_adapter_pg.py``），跑完删掉；
跑时把 ``DATABASE_URL`` 指向一次性空库（``CREATE DATABASE`` → 跑 → ``DROP DATABASE … WITH (FORCE)``），不碰共享库。
"""
from __future__ import annotations

import json

import pytest
import sqlalchemy as sa
from openpyxl import Workbook

from tests.checklist_response_pg_world import checklist_response_pg_world

pytestmark = pytest.mark.pg_only

_HEADERS = ["行键", "项目", "期初未审", "期初AJE", "期初RJE", "期末未审", "期末AJE", "期末RJE", "原因分析"]


async def test_upsert_new_and_existing_rows_on_pg():
    """原写法在这里新行、已有行都报 NotNullViolation；现在两种都写成，版本 1 → 2。"""
    from app.routers.wp_render_strategies._d1_import_export._d1_cells import upsert_d1_response

    async with checklist_response_pg_world() as world:
        db, pid, wp = world.session, world.project_a, world.wp_a
        await upsert_d1_response(db, str(wp), "D1-cat-rows", remark="[]")
        await db.commit()
        first = await world.response(wp, "D1-cat-rows")
        await upsert_d1_response(
            db,
            str(wp),
            "D1-cat-rows",
            remark='[{"rowId": "fixed-bank"}]',
        )
        await upsert_d1_response(
            db,
            str(wp),
            "D1-policy-change-flag",
            conclusion="否",
            remark=None,
        )
        await db.commit()
        second = await world.response(wp, "D1-cat-rows")
        flag = await world.response(wp, "D1-policy-change-flag")
    assert first is not None and second is not None and flag is not None
    assert (first["project_id"], first["remark"], first["content_version"]) == (
        pid,
        "[]",
        1,
    )
    assert (second["remark"], second["content_version"]) == (
        '[{"rowId": "fixed-bank"}]',
        2,
    )
    assert (flag["project_id"], flag["conclusion"], flag["remark"]) == (
        pid,
        "否",
        None,
    )


async def test_d1_1_import_on_pg_writes_row_array_and_zero_mark():
    """D1-1 整条导入（行数组经 CAS 写入方 + 原因分析 + 确认无业务标记）在 PG 上写成、提交。"""
    from app.routers.wp_render_strategies._d1_import_export._impl import _import_d1_1_data

    async with checklist_response_pg_world() as world:
        db, pid, wp = world.session, world.project_a, world.wp_a
        await db.execute(
            sa.text(
                "INSERT INTO checklist_responses "
                "(project_id, wp_id, item_id, remark) "
                "VALUES (:p, :w, 'D1-adj-rows', :r)"
            ),
            {
                "p": pid,
                "w": wp,
                "r": json.dumps(
                    [
                        {
                            "rowId": "bd-bank",
                            "label": "银行承兑汇票",
                            "source": "manual",
                            "prior-unadj": 10,
                            "current-unadj": 20,
                        }
                    ]
                ),
            },
        )
        await db.commit()
        wb = Workbook()
        ws = wb.active
        ws.append(_HEADERS)
        ws.append(["bd-bank", "坏账准备-银行承兑汇票", None, None, None, 25, -3, None, "单项计提"])
        ws.append(["zero-confirmed", "本期确认无业务", None, None, None, None, None, None, "是"])
        result = await _import_d1_1_data(
            str(wp), ws, list(_HEADERS), db, confirmed_by="编制人乙"
        )
        rows = await world.response(wp, "D1-adj-rows")
        reason = await world.response(wp, "D1-adj-bd-bank-reason")
        zero = await world.response(wp, "D1-1-zero-confirmed")
        wb.close()
    assert rows is not None and reason is not None and zero is not None
    assert result["ok"] and result["field_count"] == 2 and result["zero_confirmed"] is True
    bd = next(r for r in json.loads(rows["remark"]) if r["rowId"] == "bd-bank")
    assert (bd["prior-unadj"], bd["current-unadj"], bd["current-aje"]) == (10, 25, -3)
    assert rows["content_version"] == 2
    assert (reason["project_id"], reason["remark"]) == (pid, "单项计提")
    assert zero["project_id"] == pid and json.loads(zero["remark"])["confirmed"] is True
