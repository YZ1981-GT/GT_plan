"""Task 9: PostgreSQL duplicate-entry parity evidence."""
from __future__ import annotations

from types import SimpleNamespace
from typing import Any
from uuid import UUID

from fastapi import FastAPI
import httpx
import pytest

from tests.checklist_response_pg_world import checklist_response_pg_world
from tests.test_checklist_response_writer_task8_pg import _Upload, _xlsx
from tests.test_checklist_response_writer_task9_pg import (
    _stored_payload,
    _titled_xlsx,
    _values_for_headers,
)

pytestmark = [pytest.mark.asyncio, pytest.mark.pg_only]


async def test_n3_router_service_storage_and_business_parity_on_pg() -> None:
    from app.routers import n3_deferred_tax_liabilities as router_module
    from app.services import n3_deferred_tax_liabilities_service as service_module

    shared = {
        "项目名称": "任务9-N3",
        "应纳税暂时性差异项目": "任务9-N3",
        "分类": "一般项目",
        "序号": 1,
        "账面价值": 100,
        "计税基础": 80,
        "应纳税暂时性差异": 20,
        "适用税率": 0.25,
        "期初递延税负债": 5,
        "本期确认": 5,
        "本期转回": 1,
        "期末递延税负债": 9,
        "是否特殊项": "否",
        "特殊项类型": "",
        "不确认原因": "",
        "备注": "N3 parity",
    }
    router_headers = router_module._SHEET_HEADERS["N3-2"]
    service_config = service_module._SHEET_CONFIGS["N3-2"]

    async with checklist_response_pg_world() as world:
        router_result = await router_module.n3_import_data(
            str(world.wp_a),
            sheet="N3-2",
            file=_Upload(
                _xlsx(
                    [
                        (
                            "N3-2",
                            router_headers,
                            [_values_for_headers(router_headers, shared)],
                        )
                    ]
                )
            ),
            db=world.session,
            current_user=SimpleNamespace(id=world.actor_id),
        )
        service_result = await service_module.import_data(
            str(world.wp_a2),
            _xlsx(
                [
                    (
                        service_config["title"],
                        service_config["headers"],
                        [_values_for_headers(service_config["headers"], shared)],
                    )
                ]
            ),
            world.session,
            sheet="N3-2",
        )
        await world.session.commit()
        assert router_result["imported_count"] == service_result["imported_count"] == 1

        router_db, router_payload = await _stored_payload(
            world, world.wp_a, "N3-detail-rows"
        )
        service_db, service_payload = await _stored_payload(
            world, world.wp_a2, "N3-N3-2-rows"
        )
        router_normalized = {
            "name": router_payload["projectName"],
            "book": router_payload["bookValue"],
            "tax_base": router_payload["taxBase"],
            "rate": router_payload["taxRate"],
            "opening": router_payload["openingDtl"],
            "recognized": router_payload["currentRecognized"],
            "reversed": router_payload["currentReversed"],
            "remark": router_payload["remark"],
        }
        service_normalized = {
            "name": service_payload["itemName"],
            "book": service_payload["bookValue"],
            "tax_base": service_payload["taxBase"],
            "rate": service_payload["taxRate"],
            "opening": service_payload["beginDtl"],
            "recognized": service_payload["periodRecognized"],
            "reversed": service_payload["periodReversed"],
            "remark": service_payload["remark"],
        }
        assert router_normalized == service_normalized
        assert {key: value for key, value in router_payload.items() if key != "rowId"} == {
            "projectName": "任务9-N3",
            "category": "一般项目",
            "bookValue": 100.0,
            "taxBase": 80.0,
            "taxRate": 0.25,
            "openingDtl": 5.0,
            "currentRecognized": 5.0,
            "currentReversed": 1.0,
            "remark": "N3 parity",
        }
        assert {key: value for key, value in service_payload.items() if key != "rowId"} == {
            "seq": "1",
            "itemName": "任务9-N3",
            "bookValue": 100.0,
            "taxBase": 80.0,
            "taxableDiff": 20.0,
            "taxRate": 0.25,
            "beginDtl": 5.0,
            "periodRecognized": 5.0,
            "periodReversed": 1.0,
            "endDtl": 9.0,
            "isSpecial": "否",
            "specialType": "",
            "nonRecognitionReason": "",
            "remark": "N3 parity",
        }
        assert router_db["item_id"] == "N3-detail-rows"
        assert service_db["item_id"] == "N3-N3-2-rows"
        assert router_db["project_id"] == service_db["project_id"] == world.project_a
        assert "rowId" in router_payload and "rowId" in service_payload


async def test_l6_router_service_common_payload_parity_on_pg() -> None:
    from app.routers import l6_special_payables as router_module
    from app.services import l6_special_payables_service as service_module

    values = {
        "专项项目": "任务9-L6",
        "拨款来源": "财政专项",
        "批文号": "批文-9",
        "用途": "技术改造",
        "批准用途": "技术改造",
        "期初余额": 100,
        "本期拨入": 20,
        "本期使用": 30,
        "本期结转": 5,
        "期末余额": 85,
        "实际用途": "技术改造",
        "结余处理方式": "下年使用",
        "结余处理": "下年使用",
        "备注": "L6 parity",
    }
    router_config = router_module._SHEET_CONFIGS["L6-2"]
    service_config = service_module._SHEET_CONFIGS["L6-2"]

    async with checklist_response_pg_world() as world:
        router_result = await router_module.l6_import_data(
            str(world.wp_a),
            sheet="L6-2",
            file=_Upload(
                _xlsx(
                    [
                        (
                            router_config["title"],
                            router_config["headers"],
                            [_values_for_headers(router_config["headers"], values)],
                        )
                    ]
                )
            ),
            db=world.session,
            current_user=SimpleNamespace(id=world.actor_id),
        )
        service_result = await service_module.import_data(
            str(world.wp_a2),
            _xlsx(
                [
                    (
                        service_config["title"],
                        service_config["headers"],
                        [_values_for_headers(service_config["headers"], values)],
                    )
                ]
            ),
            world.session,
            sheet="L6-2",
        )
        await world.session.commit()
        assert router_result["imported_count"] == service_result["imported_count"] == 1
        router_db, router_payload = await _stored_payload(
            world, world.wp_a, "L6-L6-2-rows"
        )
        service_db, service_payload = await _stored_payload(
            world, world.wp_a2, "L6-L6-2-rows"
        )
        router_normalized = {
            "name": router_payload["projectName"],
            "source": router_payload["fundSource"],
            "approval": router_payload["approvalNo"],
            "purpose": router_payload["purpose"],
            "begin": router_payload["beginBalance"],
            "income": router_payload["periodGranted"],
            "used": router_payload["periodUsed"],
            "transfer": router_payload["periodCarryover"],
            "end": router_payload["endBalance"],
            "actual": router_payload["actualUsage"],
            "surplus": router_payload["surplusHandling"],
            "remark": router_payload["remark"],
        }
        service_normalized = {
            "name": service_payload["projectName"],
            "source": service_payload["fundSource"],
            "approval": service_payload["approvalNo"],
            "purpose": service_payload["approvedPurpose"],
            "begin": service_payload["beginBalance"],
            "income": service_payload["periodIncome"],
            "used": service_payload["periodUsed"],
            "transfer": service_payload["periodTransfer"],
            "end": service_payload["endBalance"],
            "actual": service_payload["actualPurpose"],
            "surplus": service_payload["surplusHandling"],
            "remark": service_payload["remark"],
        }
        assert router_normalized == service_normalized
        assert router_db["item_id"] == service_db["item_id"] == "L6-L6-2-rows"
        assert router_db["project_id"] == service_db["project_id"] == world.project_a
        assert set(router_payload) == {"rowId", *router_config["fields"]}
        assert set(service_payload) == {"rowId", *service_config["fields"]}


async def test_h5_legacy_and_registered_paths_have_semantic_pg_parity(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from app.routers import h5_oil_gas_assets as live
    from app.routers import _wp_gate
    from app.routers.wp_render_strategies import _h5_import_export as legacy
    from app.services.bulk_tab import _kfgh_cycle_adapters as _registration
    from app.services.bulk_tab.single_tab_adapter import import_tab

    assert _registration is not None
    marker = "任务9-H5"
    legacy_values = {
        "序号": 1,
        "项目名称": marker,
        "期初余额": 100,
        "本期增加": 20,
        "本期减少": 5,
        "期末余额": 115,
        "备注": "H5 parity",
    }
    live_values = {
        "资产分类": "油气资产",
        "资产名称": marker,
        "油田": "甲油田",
        "区块": "A区块",
        "期初原值": 100,
        "本期增加": 20,
        "本期减少": 5,
        "期初折耗": 10,
        "本期计提": 2,
        "本期转回": 1,
        "备注": "H5 parity",
    }
    async with checklist_response_pg_world() as world:
        legacy_result = await import_tab(
            world.session,
            str(world.wp_a),
            "h5",
            "H5-2",
            _titled_xlsx(
                legacy._SPECS["H5-2"]["title"],
                legacy._DETAIL_HEADERS,
                _values_for_headers(legacy._DETAIL_HEADERS, legacy_values),
            ),
            "overwrite",
        )
        assert legacy_result.status == "success"

        async def allow(*_args: Any, **_kwargs: Any) -> None:
            return None

        monkeypatch.setattr(live, "authorize_wp_edit", allow)
        monkeypatch.setattr(
            _wp_gate,
            "enforce_edit_lock_for_content_write",
            allow,
        )

        async def provide_db():
            yield world.session

        async def provide_user() -> SimpleNamespace:
            return SimpleNamespace(id=world.actor_id)

        app = FastAPI()
        app.include_router(live.router)
        app.dependency_overrides[live.get_db] = provide_db
        app.dependency_overrides[live.get_current_user] = provide_user
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://task9.local",
        ) as client:
            response = await client.post(
                "/api/h5/import-data",
                data={"wp_id": str(world.wp_a2), "sheet": "H5-2"},
                files={
                    "file": (
                        "h5-live.xlsx",
                        _xlsx(
                            [
                                (
                                    "H5-2",
                                    live._SHEET_HEADERS["H5-2"],
                                    [
                                        _values_for_headers(
                                            live._SHEET_HEADERS["H5-2"],
                                            live_values,
                                        )
                                    ],
                                )
                            ]
                        ),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
        assert response.status_code == 200
        live_result = response.json()
        assert live_result["imported_count"] == 1

        legacy_db, legacy_payload = await _stored_payload(
            world, world.wp_a, "H5-2-rows"
        )
        live_db, live_payload = await _stored_payload(
            world, world.wp_a2, "H5-2-rows"
        )
        assert {
            "name": legacy_payload["itemName"],
            "begin": legacy_payload["beginBalance"],
            "increase": legacy_payload["increase"],
            "decrease": legacy_payload["decrease"],
            "remark": legacy_payload["remark"],
        } == {
            "name": live_payload["name"],
            "begin": live_payload["originalCostBegin"],
            "increase": live_payload["originalCostIncrease"],
            "decrease": live_payload["originalCostDecrease"],
            "remark": live_payload["remark"],
        }
        UUID(legacy_payload["id"])
        assert legacy_payload == {
            "id": legacy_payload["id"],
            "seq": 1.0,
            "itemName": "任务9-H5",
            "beginBalance": 100.0,
            "increase": 20.0,
            "decrease": 5.0,
            "endBalance": 115.0,
            "remark": "H5 parity",
        }
        assert live_payload == {
            "rowId": "imported-1",
            "category": "油气资产",
            "name": "任务9-H5",
            "oilField": "甲油田",
            "block": "A区块",
            "originalCostBegin": 100.0,
            "originalCostIncrease": 20.0,
            "originalCostDecrease": 5.0,
            "accDepletionBegin": 10.0,
            "accDepletionProvision": 2.0,
            "accDepletionReversal": 1.0,
            "remark": "H5 parity",
        }
        assert legacy_db["item_id"] == live_db["item_id"] == "H5-2-rows"
        assert legacy_db["project_id"] == live_db["project_id"] == world.project_a
        assert set(legacy_payload) == {"id", *legacy._DETAIL_KEYS}
        assert set(live_payload) == {"rowId", *live._FIELD_MAPS["H5-2"].values()}
