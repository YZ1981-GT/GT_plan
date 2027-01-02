"""spec consol-five-feature-closure R1 / R2：中间层节点正式运行与过期结果只读查看。"""
from __future__ import annotations

import ast
import uuid
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
import sqlalchemy as sa

from app.models.report_generation_models import ReportGenerationRun
from app.models.report_models import FinancialReport, FinancialReportType
from app.services.consol_artifact_service import ArtifactError, reserve_artifact
from app.services.consol_node_report_run import publishable_nodes
from app.services.consol_report_run_service import (
    materialize_consol_report_run,
    published_report_payload,
    report_row_digest,
    reserve_consol_report_run,
    resolve_published_operation_run,
    resolve_published_run,
)
from app.services.consol_report_values import ReportRow
from tests.consol_operation.test_report_run_and_artifact import (
    VECTOR, YEAR, context, operation, project, results,
)

pytest_plugins = ["tests.consol_operation.test_report_run_and_artifact"]

BACKEND = Path(__file__).resolve().parents[2]


def _node(key: str, kind: str, children: list | None = None) -> SimpleNamespace:
    return SimpleNamespace(node_key=key, kind=kind, children=children or [], display_name=key, company_name=key)


def two_layer_tree(pid: uuid.UUID) -> SimpleNamespace:
    mid = _node("MID:consol", "aggregate", [
        _node("MID:parent", "data"), _node("LEAF:subsidiary", "data"), _node("MID:consol_elim", "elim"),
    ])
    root = _node("RUN:consol", "aggregate", [_node("RUN:parent", "data"), mid, _node("RUN:consol_elim", "elim")])
    root.project_id = pid
    return root


class Basis:
    def __init__(self, tree):
        self.tree = tree
        self.year = YEAR
        self.categories = {"1001": "asset"}


MEASURES = {
    "RUN:consol": {"consolidated": {"1001": Decimal("300.00")}},
    "MID:consol": {"consolidated": {"1001": Decimal("120.00")}},
}
ROWS = [ReportRow("balance_sheet", "BS-002", "货币资金", 2, "TB('1001','期末余额')")]


def test_publishable_nodes_skip_root_leaves_and_single_layer():
    pid = uuid.uuid4()
    tree = two_layer_tree(pid)
    assert [n.node_key for n in publishable_nodes(tree)] == ["MID:consol"]
    single = _node("RUN:consol", "aggregate", [_node("RUN:parent", "data"), _node("A:subsidiary", "data")])
    assert publishable_nodes(single) == []
    assert publishable_nodes(SimpleNamespace(node_key="X")) == []


async def _materialize(db, p, op, basis):
    ctx = context(p.id, op.id)
    await reserve_consol_report_run(
        db, p.id, YEAR, operation_id=op.id, operation_revision=1, trigger="manual",
        triggered_by=None, context=ctx, tree=basis.tree, input_version_vector=VECTOR,
    )

    async def fake_generate(service, project_id, year, standard, **kwargs):
        db.add(FinancialReport(
            project_id=project_id, year=year, report_type=FinancialReportType.balance_sheet,
            row_code="BS-002", row_name="货币资金", current_period_amount=Decimal("300.00"),
        ))
        await db.flush()
        return results("300.00")

    async def no_prior(*_a, **_k):
        return None, "合并上期留空：没有上年合并项目"

    async def fake_rows(*_a, **_k):
        return ROWS

    with patch("app.services.consol_calc_basis.validate_calc_basis", return_value=None), \
         patch("app.services.consol_calc_basis.node_measures", return_value=MEASURES), \
         patch("app.services.consol_report_values.load_report_rows", new=fake_rows), \
         patch("app.services.consol_report_view_service.load_prior_view_context", new=no_prior), \
         patch("app.services.consol_report_service.ConsolReportService.generate_consol_reports", new=fake_generate):
        return await materialize_consol_report_run(
            db, p.id, YEAR, operation_id=op.id, operation_revision=1, trigger="manual",
            triggered_by=None, context=ctx, tree=basis.tree, basis=basis,
            applicable_standard="soe_consolidated", input_version_vector=VECTOR,
        )


def _publish(op, result):
    op.status = "succeeded"
    op.lease_owner = None
    op.lease_expires_at = None
    op.finished_at = datetime.now(timezone.utc)
    op.result_refs = {
        "report_run_id": str(result.run_id),
        "report_run_ids": {str(result.project_id): str(result.run_id)},
        "node_report_run_ids": {str(result.project_id): dict(result.node_run_ids)},
    }


@pytest.mark.asyncio
async def test_two_layer_tree_materializes_node_run_without_touching_financial_report(db):
    p = project()
    op = operation(p.id)
    db.add_all([p, op])
    await db.commit()
    basis = Basis(two_layer_tree(p.id))

    result = await _materialize(db, p, op, basis)

    assert set(result.node_run_ids) == {"MID:consol"}
    node_run = await db.get(ReportGenerationRun, uuid.UUID(result.node_run_ids["MID:consol"]))
    assert node_run.status == "succeeded" and node_run.node_key == "MID:consol"
    row = node_run.rows_json["balance_sheet"][0]
    assert row["current_period_amount"] == "120.00"
    assert row["prior_blank_reason"] == "合并上期留空：没有上年合并项目"
    assert node_run.row_digest == report_row_digest(node_run.rows_json)
    assert node_run.provenance["node_scope"] == "intermediate"
    # 项目级当前槽位只代表根节点
    amounts = (await db.execute(sa.select(FinancialReport.current_period_amount))).scalars().all()
    assert amounts == [Decimal("300.00")]

    # 同 revision 重试：节点运行复用，不重复建行
    again = await _materialize(db, p, op, basis)
    assert again.node_run_ids == result.node_run_ids
    count = (await db.execute(sa.select(sa.func.count()).select_from(ReportGenerationRun))).scalar_one()
    assert count == 2

    _publish(op, result)
    await db.flush()
    root = await resolve_published_run(db, p.id, YEAR)
    assert root is not None and str(root.id) == str(result.run_id), "不给节点仍取根运行"
    mid = await resolve_published_run(db, p.id, YEAR, node_key="MID:consol")
    assert mid is not None and str(mid.id) == result.node_run_ids["MID:consol"]
    # operation 没引用节点运行（旧结果）⇒ 节点取不到
    op.result_refs = {"report_run_id": str(result.run_id)}
    await db.flush()
    assert await resolve_published_run(db, p.id, YEAR, node_key="MID:consol") is None


@pytest.mark.asyncio
async def test_single_layer_tree_creates_no_extra_run(db):
    p = project()
    op = operation(p.id)
    db.add_all([p, op])
    await db.commit()
    single = _node("RUN:consol", "aggregate", [_node("RUN:parent", "data"), _node("A:subsidiary", "data")])
    single.project_id = p.id
    result = await _materialize(db, p, op, Basis(single))
    assert result.node_run_ids == {}
    count = (await db.execute(sa.select(sa.func.count()).select_from(ReportGenerationRun))).scalar_one()
    assert count == 1


async def _published_node_world(db):
    p = project()
    op = operation(p.id)
    db.add_all([p, op])
    await db.commit()
    result = await _materialize(db, p, op, Basis(two_layer_tree(p.id)))
    _publish(op, result)
    await db.commit()
    return p, op, result


@pytest.mark.asyncio
async def test_stale_run_is_viewable_but_not_strictly_published(db):
    p, op, result = await _published_node_world(db)
    root_run = await db.get(ReportGenerationRun, result.run_id)
    root_run.status = "stale"
    await db.commit()

    assert await resolve_published_run(db, p.id, YEAR) is None, "导出 / 签字等严格口径不接受过期"
    viewed = await resolve_published_operation_run(db, p.id, YEAR, allow_stale=True)
    assert viewed is not None and viewed[1].id == root_run.id
    run, rows, state = await published_report_payload(db, p.id, YEAR, "balance_sheet")
    assert run.id == root_run.id and rows
    assert state["stale"] is True and state["download_allowed"] is False
    assert state["stale_reason"]

    # 运行中 / 失败的运行仍不可看
    root_run.status = "failed"
    await db.commit()
    assert await resolve_published_operation_run(db, p.id, YEAR, allow_stale=True) is None


@pytest.mark.asyncio
async def test_node_payload_and_missing_node_message(db):
    p, op, result = await _published_node_world(db)
    run, rows, state = await published_report_payload(db, p.id, YEAR, "balance_sheet", node_key="MID:consol")
    assert rows[0]["current_period_amount"] == "120.00" and state["stale"] is False
    from app.services.consol_report_run_service import NODE_RUN_MISSING_MESSAGE, ReportRunError

    with pytest.raises(ReportRunError) as err:
        await published_report_payload(db, p.id, YEAR, "balance_sheet", node_key="OTHER:consol")
    assert err.value.message == NODE_RUN_MISSING_MESSAGE


@pytest.mark.asyncio
async def test_artifacts_for_node_runs_and_stale_runs(db):
    p, op, result = await _published_node_world(db)
    node_id = uuid.UUID(result.node_run_ids["MID:consol"])
    artifact, should = await reserve_artifact(
        db, p.id, YEAR, report_run_id=node_id, kind="report_excel", node_key=None, created_by=None,
    )
    assert should and artifact.node_key == "MID:consol"
    with pytest.raises(ArtifactError) as wp:
        await reserve_artifact(
            db, p.id, YEAR, report_run_id=node_id, kind="consol_workpaper", node_key=None, created_by=None,
        )
    assert wp.value.code == "NON_ROOT_ARTIFACT_UNSUPPORTED"
    # 根运行仍可导出合并底稿
    root_wp, _ = await reserve_artifact(
        db, p.id, YEAR, report_run_id=result.run_id, kind="consol_workpaper", node_key=None, created_by=None,
    )
    assert root_wp.node_key == "RUN:consol"
    # 过期运行不能导出
    (await db.get(ReportGenerationRun, node_id)).status = "stale"
    await db.flush()
    with pytest.raises(ArtifactError) as stale:
        await reserve_artifact(
            db, p.id, YEAR, report_run_id=node_id, kind="report_excel", node_key=None, created_by=None,
        )
    assert stale.value.code == "REPORT_RUN_NOT_PUBLISHED"


@pytest.mark.asyncio
async def test_compensate_marks_node_runs_stale(db):
    from app.services.consol_operation_stale_service import compensate

    p, op, result = await _published_node_world(db)
    refs = dict(op.result_refs)
    await compensate(db, project_id=p.id, year=YEAR, result_refs=refs, changed_keys={"tb_digest"})
    node_run = await db.get(ReportGenerationRun, uuid.UUID(result.node_run_ids["MID:consol"]))
    await db.refresh(node_run)
    assert node_run.status == "stale"


def test_allow_stale_true_only_in_published_view():
    """``allow_stale=True`` 全仓只允许出现在正式视图取数一处（导出 / 签字 / 就绪度 / 归档保持严格）。"""
    hits: list[str] = []
    for path in (BACKEND / "app").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        parents: dict[ast.AST, ast.AST] = {}
        for node in ast.walk(tree):
            for child in ast.iter_child_nodes(node):
                parents[child] = node
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            for kw in node.keywords:
                if kw.arg == "allow_stale" and not (isinstance(kw.value, ast.Constant) and kw.value.value is False):
                    owner = node
                    while owner in parents and not isinstance(owner, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        owner = parents[owner]
                    name = getattr(owner, "name", "<module>")
                    hits.append(f"{path.relative_to(BACKEND).as_posix()}::{name}")
    assert hits == ["app/services/consol_report_published_view.py::published_report_payload"], hits


@pytest.mark.asyncio
async def test_note_export_node_scope_validates_node_and_reads_node_records():
    """附注 Word 中间层导出：只认企业树上的中间层汇总节点，按该节点范围读、不走根节点旧数据兜底。"""
    from app.services import consol_note_export_adapter as adapter

    pid = uuid.uuid4()
    tree = two_layer_tree(pid)
    tree.role = "consol"
    seen: dict = {}

    async def fake_template(*_a, **_k):
        return "soe"

    async def fake_build_tree(*_a, **_k):
        return tree

    async def fake_scope(_db, _pid, _year, node_key):
        return SimpleNamespace(node_key=node_key, is_root_consol=node_key == tree.node_key)

    async def fake_records(_db, scope, *, allow_root_legacy_fallback):
        seen["scope"] = scope.node_key
        seen["fallback"] = allow_root_legacy_fallback
        return [SimpleNamespace(section_id="五、1")]

    with patch("app.services.consol_note_formula_service.resolve_note_template_type", new=fake_template), \
         patch("app.services.consol_tree_service.build_tree", new=fake_build_tree), \
         patch("app.services.consol_node_scope.resolve_node_scope", new=fake_scope), \
         patch("app.services.consol_node_scope.load_scoped_note_records", new=fake_records):
        loaded = await adapter.load_root_consol_records(None, pid, YEAR, node_key="MID:consol")
        assert loaded.node_key == "MID:consol" and seen == {"scope": "MID:consol", "fallback": False}
        root = await adapter.load_root_consol_records(None, pid, YEAR)
        assert root.node_key == "RUN:consol" and seen["fallback"] is True
        with pytest.raises(adapter.ConsolNoteExportError) as err:
            await adapter.load_root_consol_records(None, pid, YEAR, node_key="LEAF:subsidiary")
        assert err.value.code == "CONSOL_NOTE_NODE_INVALID"


def test_workpaper_worksheet_sheets_are_structured_not_raw_json():
    """R4.2：编制表按页签输出结构化表格（中文列头、列表字段展开、金额数字格式），不再写原始 JSON。"""
    import io

    import openpyxl

    from app.services.consol_artifact_service import build_consol_workpaper_bytes

    payload = {
        "manifest": {"report_run_id": "r1"}, "tree": {"node_key": "G:consol", "children": []},
        "worksheets": [
            {"sheet_key": "internal_cashflow", "version": 3, "digest": "d" * 64, "data": {"rows": [
                {"payerCompany": "甲", "receiverCompany": "乙", "payerItemCode": "CFS-006", "payerAmount": 50,
                 "receiverItemCode": "CFS-002", "receiverAmount": 40},
            ]}},
            {"sheet_key": "internal_arap", "version": 1, "digest": "e" * 64, "data": {"rows": [
                {"localCompany": "甲", "localAmounts": [10, None, 5]},
            ]}},
            {"sheet_key": "equity_sim", "version": 1, "digest": "f" * 64, "data": {"rows": {"direct": [
                {"subject": "长期股权投资", "values": [1]},
            ]}}},
            {"sheet_key": "capital", "version": 0, "digest": "0" * 64, "data": {}},
        ],
        "entries": [], "trial": [], "reconciliation": {}, "reports": {}, "notes": [],
    }
    book = openpyxl.load_workbook(io.BytesIO(build_consol_workpaper_bytes(payload)))
    overview = [[c.value for c in row] for row in book["编制表"].iter_rows()]
    assert overview[0] == ["工作表", "表名", "版本", "行数", "内容摘要", "明细 sheet"]
    assert overview[1][:4] == ["internal_cashflow", "内部现金流抵消", 3, 1]
    assert overview[-1][-1] == "（无数据）"
    cf = book["编制-内部现金流抵消"]
    assert [c.value for c in cf[1]] == ["付款方", "收款方", "付款方行次", "付款方金额", "收款方行次", "收款方金额"]
    assert cf["D2"].value == 50 and cf["D2"].number_format == "#,##0.00"
    arap = book["编制-内部往来抵消"]
    assert [c.value for c in arap[1]] == ["本方企业", "本方金额1", "本方金额2", "本方金额3"]
    assert book["编制-模拟权益法"]["A1"].value == "分组：direct"
    assert [c.value for c in book["编制-模拟权益法"][2]] == ["科目", "金额1"]
    assert not any("{" in str(c.value or "") for row in book["编制表"].iter_rows() for c in row)
