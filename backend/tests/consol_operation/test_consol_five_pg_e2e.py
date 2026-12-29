"""spec consol-five-feature-closure 任务 13：两层树一次性 PG 库端到端。

一次性库（``CREATE DATABASE`` → 全量 ORM 建表 → 跑 → ``DROP DATABASE … WITH (FORCE)``），不碰共享库。
链路：内部现金流抵消表 → 服务端预览（差异须确认）→ 生成草稿 → 审批 → 计算口径（试算现金流量表三列）→
正式运行（根节点 + 中间层合并户）→ 节点正式视图 / 报表 Excel / 根节点合并底稿导出 →
子企业审定数变化 ⇒ 运行过期：仍可查看、导出被拒。
"""
from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

Y = 2025
D = Decimal
CF = "cash_flow_statement"


def _head() -> str | None:
    from app.core.config import settings

    url = settings.DATABASE_URL
    return url.rsplit("/", 1)[0] if url.startswith("postgresql") else None


@asynccontextmanager
async def _throwaway():
    import importlib
    import pkgutil

    import app.models as models_pkg
    from app.models.base import Base

    for info in pkgutil.walk_packages(models_pkg.__path__, "app.models."):
        try:
            importlib.import_module(info.name)
        except Exception:  # noqa: BLE001 —— 个别模型模块导入失败不影响本用例所需表
            pass
    head = _head()
    tmp = f"gt_c5_{uuid.uuid4().hex[:10]}"
    admin = create_async_engine(head + "/postgres", poolclass=NullPool, isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as c:
            await c.exec_driver_sql(f'CREATE DATABASE "{tmp}"')
    except Exception as exc:  # noqa: BLE001
        await admin.dispose()
        pytest.skip(f"PG 不可用：{exc}")
    eng = create_async_engine(head + "/" + tmp, poolclass=NullPool)
    try:
        async with eng.begin() as conn:
            try:
                await conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
            except Exception:  # noqa: BLE001
                pass
        async with eng.begin() as conn:
            enums = {
                col.type.name: col.type
                for table in Base.metadata.sorted_tables for col in table.columns
                if isinstance(col.type, sa.Enum) and col.type.name
            }
            for enum in enums.values():
                await conn.run_sync(lambda sc, e=enum: e.create(sc, checkfirst=True))
            await conn.run_sync(Base.metadata.create_all)
        yield async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    finally:
        await eng.dispose()
        async with admin.connect() as c:
            await c.exec_driver_sql(f'DROP DATABASE IF EXISTS "{tmp}" WITH (FORCE)')
        await admin.dispose()


def _project(code, scope, parent=None, name=None):
    from app.models.base import ProjectStatus
    from app.models.core import Project

    return Project(
        name=f"【测试】{name or code}_{scope}", client_name=name or code, status=ProjectStatus.execution,
        company_code=code, report_scope=scope, audit_year=Y, parent_company_code=parent,
        relation_to_parent="subsidiary" if parent else None, template_type="soe",
    )


CONFIG = [
    # (报表, 行次, 行名, 行号, 公式, 合计)
    ("balance_sheet", "BS-002", "货币资金", 1, "TB('1001','期末余额')", False),
    (CF, "CFS-002", "销售商品、提供劳务收到的现金", 1, None, False),
    (CF, "CFS-005", "经营活动现金流入小计", 2, "ROW('CFS-002')", True),
    (CF, "CFS-006", "购买商品、接受劳务支付的现金", 3, None, False),
    (CF, "CFS-010", "经营活动现金流出小计", 4, "ROW('CFS-006')", True),
    (CF, "CFS-011", "经营活动产生的现金流量净额", 5, "ROW('CFS-005') - ROW('CFS-010')", False),
]


async def _seed(session: AsyncSession) -> dict:
    from app.models.audit_platform_models import AccountCategory, TrialBalance
    from app.models.consol_worksheet_data_models import ConsolWorksheetData
    from app.models.report_models import FinancialReport, FinancialReportType, ReportConfig
    from app.services import group_links

    p = {
        "g_c": _project("G", "consolidated", name="集团"), "g_s": _project("G", "standalone", name="集团"),
        "a_c": _project("A", "consolidated", "G", "甲公司"), "a_s": _project("A", "standalone", "G", "甲公司"),
        "l": _project("L", "standalone", "A", "丙公司"), "s": _project("S", "standalone", "G", "乙公司"),
    }
    session.add_all(p.values())
    await session.flush()
    for key, amount in (("g_s", "100"), ("a_s", "50"), ("l", "30"), ("s", "20")):
        session.add(TrialBalance(
            project_id=p[key].id, year=Y, company_code=p[key].company_code, standard_account_code="1001",
            account_name="货币资金", account_category=AccountCategory.asset, audited_amount=D(amount),
        ))
    for std in ("soe_consolidated", "soe_standalone"):
        for rt, code, name, number, formula, total in CONFIG:
            session.add(ReportConfig(
                report_type=FinancialReportType(rt), row_code=code, row_name=name, row_number=number,
                formula=formula, applicable_standard=std, is_total_row=total,
            ))
    # 单体现金流量表测试数（真实项目单体现金流全 0，用户 2026-12-29 同意用测试数验证）
    for key, inflow, outflow in (("l", "300", "200"), ("s", "500", "400"), ("a_s", "80", "60")):
        for code, name, amount in (("CFS-002", "销售商品、提供劳务收到的现金", inflow),
                                   ("CFS-006", "购买商品、接受劳务支付的现金", outflow)):
            session.add(FinancialReport(
                project_id=p[key].id, year=Y, report_type=FinancialReportType.cash_flow_statement,
                row_code=code, row_name=name, current_period_amount=D(amount),
            ))
    session.add(ConsolWorksheetData(
        project_id=p["g_c"].id, year=Y, sheet_key="internal_cashflow", version=1,
        data={"rows": [{
            "payerCompany": "乙公司", "receiverCompany": "甲公司", "payerItemCode": "CFS-006",
            "payerItem": "购买商品、接受劳务支付的现金", "payerAmount": 50,
            "receiverItemCode": "CFS-002", "receiverItem": "销售商品、提供劳务收到的现金", "receiverAmount": 40,
        }]},
    ))
    await session.commit()
    await group_links.sync_group_links(session, Y)
    await session.commit()
    return {k: v.id for k, v in p.items()}


@pytest.mark.asyncio
async def test_two_layer_tree_full_chain_on_pg(tmp_path: Path):
    if _head() is None:
        pytest.skip("需要 PostgreSQL")
    from app.models.consol_operation_models import ConsolOperation
    from app.models.consolidation_models import EliminationEntry, ReviewStatusEnum
    from app.models.report_generation_models import ReportGenerationRun
    from app.schemas.consol_context import ConsolContext
    from app.services import consol_artifact_service as artifacts
    from app.services.consol_calc_basis import load_calc_basis, load_calc_basis_pair
    from app.services.consol_context_service import context_from_tree
    from app.services.consol_report_run_service import (
        materialize_consol_report_run,
        published_report_payload,
        reserve_consol_report_run,
    )
    from app.services.consol_report_values import load_report_rows
    from app.services.consol_report_view_service import trial_view
    from app.services.consol_tree_service import build_tree
    from app.services.consol_worksheet_generation_service import (
        WorksheetGenerationError,
        generate_from_server_worksheets,
        preview_generation,
    )
    from app.services.group_links import _mark_consol_reports_stale

    async with _throwaway() as factory:
        async with factory() as db:
            ids = await _seed(db)
            g = ids["g_c"]

            # ── 内部现金流：预览 → 差异未确认 428 → 确认后生成 → 审批 ──
            preview = await preview_generation(
                db, project_id=g, year=Y, source_sheet_keys=["internal_cashflow"],
                expected_versions={"internal_cashflow": 1},
            )
            diffs = preview["source_summary"]["cashflow_diffs"]
            assert [d["used_amount"] for d in diffs] == ["40.00"]
            with pytest.raises(WorksheetGenerationError) as err:
                await generate_from_server_worksheets(
                    db, project_id=g, year=Y, source_sheet_keys=["internal_cashflow"],
                    expected_versions={"internal_cashflow": 1}, preview_token=preview["preview_token"], user_id=None,
                )
            assert err.value.status == 428
            await db.rollback()
            await generate_from_server_worksheets(
                db, project_id=g, year=Y, source_sheet_keys=["internal_cashflow"],
                expected_versions={"internal_cashflow": 1}, preview_token=preview["preview_token"],
                user_id=None, confirm_diffs=True,
            )
            await db.commit()
            entry = (await db.execute(sa.select(EliminationEntry))).scalar_one()
            assert entry.entry_type.value == "internal_cashflow" and entry.review_status == ReviewStatusEnum.draft

            tree = await build_tree(db, g)
            rows = await load_report_rows(db, "soe_consolidated", g)
            approved, drafts = await load_calc_basis_pair(db, g, Y, tree=tree)
            view = await trial_view(approved, rows, report_type=CF, draft_basis=drafts)
            by = {r["row_code"]: r for r in view["rows"]}
            assert by["CFS-002"]["individual"] == "880.00" and by["CFS-002"]["consolidated"] == "880.00"
            assert by["CFS-002"]["consolidated_with_drafts"] == "840.00", "草稿只进含草稿预览列"

            entry.review_status = ReviewStatusEnum.approved
            await db.commit()
            basis = await load_calc_basis(db, g, Y, tree=tree)
            view = await trial_view(basis, rows, report_type=CF)
            by = {r["row_code"]: r for r in view["rows"]}
            assert by["CFS-002"]["elim_trade"] == "-40.00" and by["CFS-002"]["consolidated"] == "840.00"
            assert by["CFS-006"]["elim_trade"] == "-40.00" and by["CFS-006"]["consolidated"] == "620.00"
            assert by["CFS-011"]["consolidated"] == "220.00"
            bs = await trial_view(basis, rows, report_type="balance_sheet")
            assert bs["rows"][0]["consolidated"] == "200.00", "资产负债表不受现金流抵销影响"
            mid = await trial_view(basis, rows, report_type=CF, node_key="A:consol")
            assert {r["row_code"]: r["individual"] for r in mid["rows"]}["CFS-002"] == "380.00"

            # ── 正式运行：根节点 + 中间层合并户 ──
            now = datetime.now(timezone.utc)
            vector = {k: c * 64 for k, c in zip(
                ("tree_fingerprint", "tb_digest", "elimination_digest", "formula_digest",
                 "note_mapping_digest", "template_digest"), "abcdef")}
            op = ConsolOperation(
                id=uuid.uuid4(), project_id=g, year=Y, operation_type="refresh_all",
                idempotency_key=str(uuid.uuid4()), idempotency_keys={}, request_hash="9" * 64,
                request_payload={}, context_json={}, version_vector=vector, status="running", revision=1,
                attempt=1, lease_owner=uuid.uuid4(), lease_expires_at=now + timedelta(minutes=5),
                trigger_source="manual", steps=[], errors=[], result_refs={}, metrics={},
            )
            db.add(op)
            await db.commit()
            ctx = context_from_tree(g, Y, tree, seed=ConsolContext(project_id=g, year=Y, run_id=op.id))
            await reserve_consol_report_run(
                db, g, Y, operation_id=op.id, operation_revision=1, trigger="manual", triggered_by=None,
                context=ctx, tree=tree, input_version_vector=vector,
            )
            result = await materialize_consol_report_run(
                db, g, Y, operation_id=op.id, operation_revision=1, trigger="manual", triggered_by=None,
                context=ctx, tree=tree, basis=basis, applicable_standard="soe_consolidated",
                input_version_vector=vector,
            )
            assert set(result.node_run_ids) == {"A:consol"}
            op.status = "succeeded"
            op.lease_owner = None
            op.lease_expires_at = None
            op.result_refs = {
                "report_run_id": str(result.run_id), "report_run_ids": {str(g): str(result.run_id)},
                "node_report_run_ids": {str(g): dict(result.node_run_ids)},
            }
            await db.commit()

            run, cf_rows, state = await published_report_payload(db, g, Y, CF, node_key="A:consol")
            assert state["stale"] is False
            assert {r["row_code"]: r["current_period_amount"] for r in cf_rows}["CFS-002"] == "380.00"
            _root, root_cf, _ = await published_report_payload(db, g, Y, CF)
            assert {r["row_code"]: r["current_period_amount"] for r in root_cf}["CFS-002"] == "840.00"

            with patch.object(artifacts, "artifact_root", return_value=tmp_path):
                art, should = await artifacts.reserve_artifact(
                    db, g, Y, report_run_id=run.id, kind="report_excel", node_key=None, created_by=None,
                )
                await db.commit()
                ready = await artifacts.generate_reserved_artifact(db, art.id, root=tmp_path)
                await db.commit()
                assert should and ready.status == "ready" and ready.node_key == "A:consol"
                with pytest.raises(artifacts.ArtifactError):
                    await artifacts.reserve_artifact(
                        db, g, Y, report_run_id=run.id, kind="consol_workpaper", node_key=None, created_by=None,
                    )

            # ── 子企业审定数变化 ⇒ 全部运行过期：可看不可导出 ──
            await _mark_consol_reports_stale(db, {g}, Y)
            await db.commit()
            statuses = (await db.execute(sa.select(ReportGenerationRun.status))).scalars().all()
            assert set(statuses) == {"stale"}
            _run, rows_after, state = await published_report_payload(db, g, Y, CF, node_key="A:consol")
            assert state["stale"] is True and state["download_allowed"] is False and rows_after
            with pytest.raises(artifacts.ArtifactError):
                await artifacts.reserve_artifact(
                    db, g, Y, report_run_id=result.run_id, kind="report_excel", node_key=None, created_by=None,
                )
