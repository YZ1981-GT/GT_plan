"""附注公式运行记录的逐格失败明细（spec formula-push-note-lock-and-diagnosability R2）。

`note_formula_run` 原先只有计数列：`failed_count=8` 无从回溯是哪 8 格、为什么。`error_summary` 只在
执行体抛异常时写（那条记录 status 恒 `failed`），`partial` 行里结构性恒 NULL。本守卫钉住：
真失败进明细、设计性跳过不进（否则真失败被淹没）、超限截断如实标注、没有真失败时列留空。
"""
from __future__ import annotations

import pytest

from app.services.note_formula_provenance import (
    FAILED_DETAIL_CAP,
    _DESIGN_SKIPPED_REASONS,
    _append_failed_item,
    failed_details_payload,
)


def _collect(rows: list[dict]) -> tuple[dict | None, int]:
    """复刻 execute_with_run 的统计分支（同一判据，只是不连库）。"""
    from app.services.note_formula_provenance import _is_design_skip_reason

    failed = 0
    items: list[dict] = []
    for item in rows:
        status = item.get("status")
        if status in {"failed", "error"}:
            failed += 1
            _append_failed_item(items, item, status)
        elif status == "skipped":
            reason = str(item.get("reason") or "")
            if not (reason in _DESIGN_SKIPPED_REASONS or _is_design_skip_reason(reason)):
                failed += 1
                _append_failed_item(items, item, status)
    return failed_details_payload(items, failed), failed


def test_unknown_reason_skip_enters_details():
    """未知 reason 的跳过按保守口径计失败，必须能说出是哪一格、什么原因。"""
    payload, failed = _collect([
        {"cell": "0:3:2", "status": "skipped", "reason": "某个新加的原因还没进枚举"},
    ])
    assert failed == 1
    assert payload == {
        "items": [{"cell": "0:3:2", "status": "skipped", "reason": "某个新加的原因还没进枚举"}],
        "total": 1, "listed": 1,
    }


def test_design_skips_never_enter_details():
    """设计性跳过是预期行为；进明细会把真失败淹没（真库一节几千格里大半是它们）。"""
    rows = [{"cell": f"0:{i}:1", "status": "skipped", "reason": reason}
            for i, reason in enumerate(sorted(_DESIGN_SKIPPED_REASONS))]
    payload, failed = _collect(rows)
    assert failed == 0 and payload is None, "全是设计性跳过 ⇒ failed_details 留空"


def test_design_skip_prefix_reasons_not_in_details():
    """前缀型设计性 reason（「章节没有第 N 张表」「取不到 X」）同样不进明细。"""
    payload, failed = _collect([
        {"cell": "1:0:0", "status": "skipped", "reason": "章节没有第 3 张表"},
        {"cell": "1:0:1", "status": "skipped", "reason": "取不到 八、5 的合计行"},
    ])
    assert failed == 0 and payload is None


def test_real_failure_status_enters_details():
    payload, failed = _collect([{"cell": "0:1:1", "status": "failed", "reason": "回填失败"}])
    assert failed == 1 and payload["items"][0]["status"] == "failed"


def test_truncation_reports_total_and_listed():
    """超过上限只列前 N 条，但 total 必须是真实失败数，并标 truncated —— 否则读的人以为就这些。"""
    rows = [{"cell": f"0:{i}:1", "status": "failed", "reason": "坏了"} for i in range(FAILED_DETAIL_CAP + 7)]
    payload, failed = _collect(rows)
    assert failed == FAILED_DETAIL_CAP + 7
    assert payload["listed"] == FAILED_DETAIL_CAP
    assert payload["total"] == FAILED_DETAIL_CAP + 7
    assert payload["truncated"] is True


def test_no_truncation_flag_when_all_listed():
    payload, _ = _collect([{"cell": "0:1:1", "status": "failed", "reason": "x"}])
    assert "truncated" not in payload, "没截断就不该有这个标记"


def test_reason_is_capped():
    payload, _ = _collect([{"cell": "0:1:1", "status": "failed", "reason": "很长" * 500}])
    assert len(payload["items"][0]["reason"]) == 300


def test_mixed_batch_only_real_failures_listed():
    """混批：设计性跳过与真失败同在时，明细只列真失败、total 只算真失败。"""
    payload, failed = _collect([
        {"cell": "0:0:0", "status": "skipped", "reason": "审核类公式不回填单元格"},
        {"cell": "0:1:0", "status": "skipped", "reason": "枚举外的新原因"},
        {"cell": "0:2:0", "status": "skipped", "reason": "目标行超出表格"},
    ])
    assert failed == 1
    assert [i["cell"] for i in payload["items"]] == ["0:1:0"]


def test_production_statistics_branch_is_the_one_under_test():
    """🔴 上面的 `_collect` 是复刻；这里钉住生产 `execute_with_run` 真的把明细写进 run 行。

    不钉这一条，复刻与生产脱节时全部用例照样绿（守卫测的是拷贝）。
    """
    import ast
    import inspect

    from app.services import note_formula_provenance as prov

    src = inspect.getsource(prov.execute_with_run)
    tree = ast.parse(src.lstrip())
    assigned = {
        node.targets[0].attr for node in ast.walk(tree)
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Attribute)
    }
    assert "failed_details" in assigned, "execute_with_run 没有给 run.failed_details 赋值"
    called = {
        node.func.id for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }
    assert "failed_details_payload" in called, "生产路径没有调 failed_details_payload（复刻与生产会脱节）"
    assert "_append_failed_item" in called, "生产路径没有调 _append_failed_item"


@pytest.mark.asyncio
async def test_execute_with_run_writes_details_end_to_end():
    """端到端：真调 `execute_with_run`，未知 reason 的跳过 ⇒ status=partial 且明细带该格。"""
    from app.models.note_formula_models import NoteFormulaRun
    from app.services import note_formula_provenance as prov

    run_holder: dict[str, NoteFormulaRun] = {}

    class _Db:
        bind = type("B", (), {"dialect": type("D", (), {"name": "sqlite"})()})()

        def add(self, obj):
            run_holder["run"] = obj

        async def flush(self):
            return None

        async def execute(self, *a, **kw):  # advisory 锁在 sqlite 上 no-op，不该被调到
            raise AssertionError("SQLite 方言不该发 advisory 锁 SQL")

    async def _body(db, pid, year, section, **kw):
        return {"executed": 3, "updated": 1, "results": [
            {"cell": "0:0:0", "status": "ok"},
            {"cell": "0:1:0", "status": "skipped", "reason": "审核类公式不回填单元格"},
            {"cell": "0:2:0", "status": "skipped", "reason": "枚举外的新原因"},
        ]}

    import uuid

    async def _always_available(*a, **kw):
        return True

    original = prov.table_available
    original_col = prov.run_column_available
    prov.table_available = _always_available  # type: ignore[assignment]
    prov.run_column_available = _always_available  # type: ignore[assignment]
    try:
        result = await prov.execute_with_run(
            _body, _Db(), uuid.uuid4(), 2025, "八、5",
            affected_addr_ids=None, cross_data=None, regenerate=False,
            triggered_by=None, trigger="manual",
        )
    finally:
        prov.table_available = original  # type: ignore[assignment]
        prov.run_column_available = original_col  # type: ignore[assignment]

    run = run_holder["run"]
    assert run.failed_count == 1 and run.skipped_count == 1
    assert run.status == "partial"
    assert run.failed_details["items"] == [
        {"cell": "0:2:0", "status": "skipped", "reason": "枚举外的新原因"}
    ]
    assert result["skipped"] == 1


@pytest.mark.asyncio
async def test_missing_column_does_not_break_execution():
    """🔴 V294 未落库（列不存在）时只是不写明细，**不得**让整节公式执行失败。

    真库实测：首版无此保护，V294 未落共享库时附注公式四个章节全崩
    （`UndefinedColumnError: column "failed_details" ... does not exist`，flush 时抛）。
    平台铁律「开发服务器热重载不跑迁移」⇒ 这种时间窗一定会出现。
    """
    import uuid

    from app.models.note_formula_models import NoteFormulaRun
    from app.services import note_formula_provenance as prov

    holder: dict[str, NoteFormulaRun] = {}

    class _Db:
        bind = type("B", (), {"dialect": type("D", (), {"name": "sqlite"})()})()

        def add(self, obj):
            holder["run"] = obj

        async def flush(self):
            return None

    async def _body(db, pid, year, section, **kw):
        return {"executed": 1, "updated": 0,
                "results": [{"cell": "0:1:0", "status": "failed", "reason": "坏了"}]}

    async def _yes(*a, **kw):
        return True

    async def _no_column(*a, **kw):
        return False

    orig_tbl, orig_col = prov.table_available, prov.run_column_available
    prov.table_available = _yes  # type: ignore[assignment]
    prov.run_column_available = _no_column  # type: ignore[assignment]
    try:
        await prov.execute_with_run(
            _body, _Db(), uuid.uuid4(), 2025, "八、5",
            affected_addr_ids=None, cross_data=None, regenerate=False,
            triggered_by=None, trigger="manual",
        )
    finally:
        prov.table_available, prov.run_column_available = orig_tbl, orig_col  # type: ignore[assignment]

    run = holder["run"]
    assert run.failed_count == 1 and run.status == "partial", "计数与状态照常"
    assert getattr(run, "failed_details", None) is None, "列不可用时不得赋值（否则 flush 报 UndefinedColumn）"


def test_model_column_exists_and_nullable():
    """列必须可空：没有真失败时留 NULL（历史 partial 行也无源可回填）。"""
    from app.models.note_formula_models import NoteFormulaRun

    col = NoteFormulaRun.__table__.c["failed_details"]
    assert col.nullable is True


@pytest.mark.parametrize("name", ["V294__note_formula_run_failed_details.sql",
                                  "R294__rollback_note_formula_run_failed_details.sql"])
def test_migration_pair_present(name: str):
    """V/R 配对，且 ALTER 带 IF NOT EXISTS / IF EXISTS（平台迁移铁律）。"""
    from pathlib import Path

    path = Path(__file__).resolve().parents[2] / "migrations" / name
    assert path.is_file(), f"缺迁移 {name}"
    sql = path.read_text(encoding="utf-8")
    assert "note_formula_run" in sql
    assert ("IF NOT EXISTS" in sql) if name.startswith("V") else ("IF EXISTS" in sql)
