"""底稿表级裁剪的显示判定（spec c-class-one-click-trim R4 / R5）。

- 页签标记：表级记录 / 程序行粗裁（带「随程序行 X 裁剪」）/ 子程序表按组首码判定；未裁的页签不加字段；
- 程序表投影：引用的表全裁且行待执行 ⇒ 不适用 + 前缀理由；已开始编制、用户自己裁的行不动；条件不成立按前缀复原；
  引用了清单外编码的行不派生；程序行键（K8A#6）；
- 读库：已删除的记录不算；读取失败只记 warning、不污染外层事务；路由只在 ``trim_state=1`` 时标记。
"""
from __future__ import annotations

import logging
import uuid
from types import SimpleNamespace

import pytest
import sqlalchemy as sa
from sqlalchemy.dialects.sqlite.base import SQLiteTypeCompiler
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

SQLiteTypeCompiler.visit_JSONB = SQLiteTypeCompiler.visit_JSON

import app.models  # noqa: E402, F401
import app.routers._wp_gate as wp_gate  # noqa: E402
from app.models.base import Base, ProjectStatus  # noqa: E402
from app.models.core import Project  # noqa: E402
from app.models.procedure_models import ProcedureInstance, WorkpaperSheetTrim  # noqa: E402
from app.routers import wp_render_config as rc  # noqa: E402
from app.services import sheet_trim_state as sts  # noqa: E402
from app.services.c_class_trim_profile import load_profile  # noqa: E402
from app.services.procedure_scope_retention import TrimmedScope  # noqa: E402

REASON = "C 类业务按简化方案裁剪"


def _state(sheet_reasons=None, rows=(), row_reasons=None) -> sts.SheetTrimState:
    return sts.SheetTrimState(load_profile(), dict(sheet_reasons or {}), TrimmedScope.from_rows(rows),
                              dict(row_reasons or {}))


def _sheets(*names: str) -> list[dict]:
    return [{"sheet_name": n, "componentType": "x", "schema": None, "html_data": None, "cross_refs": []}
            for n in names]


# ─── 页签标记 ────────────────────────────────────────────────────────────────


def test_annotate_marks_sheet_records_coarse_rows_and_subprograms():
    state = _state({"D2-5": REASON, "D2-9": ""}, rows=[("D2-6至D2-13", "not_applicable"), ("E1-26至E1-32", "skip")],
                   row_reasons={"D2-6至D2-13": "无业务"})
    sheets = _sheets("审定表D2-1", "周转率分析D2-5", "检查表D2-7", "坏账测算D2-9", "货币资金实质性程序表E26A", "说明")
    assert sts.annotate_render_sheets(state, sheets) == 4
    by = {s["sheet_name"]: s for s in sheets}
    assert by["周转率分析D2-5"]["trimmed"] is True and by["周转率分析D2-5"]["trim_reason"] == REASON
    assert by["检查表D2-7"]["trim_reason"] == "随程序行 D2-6至D2-13 裁剪：无业务"
    assert by["坏账测算D2-9"]["trim_reason"] == "已裁剪"  # 表级记录理由为空
    # 子程序表按组首码判定：E26A 的组首码是 E1-26，按编码层级推不到（D4-22A 去掉 A 就能推到，测不出）
    assert by["货币资金实质性程序表E26A"]["trim_reason"].startswith("随程序行 E1-26至E1-32 裁剪")
    assert "trimmed" not in by["审定表D2-1"] and "trim_reason" not in by["说明"]


def test_annotate_executing_rows_are_not_trimmed():
    state = _state(rows=[("D2-6至D2-13", "execute")])
    sheets = _sheets("检查表D2-7")
    assert sts.annotate_render_sheets(state, sheets) == 0 and "trimmed" not in sheets[0]


# ─── 程序表投影 ──────────────────────────────────────────────────────────────


def _row(no, refs, status="pending", reason=None) -> dict:
    row = {"program_no": no, "status": status, "linked_workpapers": refs}
    if reason is not None:
        row["trim_reason"] = reason
    return row


def test_project_derives_when_all_refs_trimmed():
    state = _state({"D2-5": REASON, "D2-9": REASON})
    rows = [_row(1, "D2-5、D2-9"), _row(2, "D2-5/D2-1"), _row(3, "D2-5", status=""), _row(4, "")]
    assert sts.project_program_trims(state, rows, "D2A") is True
    assert rows[0]["status"] == "not_applicable" and rows[0]["trim_reason"] == "随底稿表裁剪：D2-5、D2-9"
    assert rows[1]["status"] == "pending" and "trim_reason" not in rows[1]  # D2-1 未裁
    assert rows[2]["status"] == "not_applicable"  # 空状态同样投影
    assert rows[3]["status"] == "pending"  # 没写关联底稿不派生


def test_project_leaves_started_and_user_trimmed_rows():
    state = _state({"D2-5": REASON})
    rows = [_row(1, "D2-5", status="completed"), _row(2, "D2-5", status="in_progress"),
            _row(3, "D2-1", status="not_applicable", reason="用户自己裁的")]
    assert sts.project_program_trims(state, rows, "D2A") is False
    assert [r["status"] for r in rows] == ["completed", "in_progress", "not_applicable"]
    assert rows[2]["trim_reason"] == "用户自己裁的"


def test_project_reverts_by_prefix_and_refreshes_reason():
    state = _state({"D2-9": REASON})
    rows = [_row(1, "D2-5", status="not_applicable", reason="随底稿表裁剪：D2-5"),
            _row(2, "D2-9", status="not_applicable", reason="随底稿表裁剪：D2-9、旧"),
            _row(6, "", status="not_applicable", reason="随 C 类一键裁剪：IPO 专项")]
    assert sts.project_program_trims(state, rows, "K8A") is True
    assert rows[0]["status"] == "pending" and "trim_reason" not in rows[0]
    assert rows[1]["status"] == "not_applicable" and rows[1]["trim_reason"] == "随底稿表裁剪：D2-9"
    assert rows[2]["status"] == "pending" and "trim_reason" not in rows[2]  # K8A#6 记录已撤销


def test_project_ignores_rows_with_codes_outside_profile():
    # A1-15 本身按粗裁已裁，但不在清单（只覆盖 D~N）里 ⇒ 无从判断，整行不派生
    state = _state({"D2-5": REASON}, rows=[("T1", "not_applicable"), ("A1-15", "not_applicable")])
    assert state.is_trimmed("A1-15")
    rows = [_row(1, "D2-5、T1"), _row(2, "D2-5，A1-15"), _row(3, "1122")]
    assert sts.project_program_trims(state, rows, "D2A") is False
    assert all(r["status"] == "pending" for r in rows)


@pytest.mark.parametrize("no", [6, 6.0, "6"])
def test_project_program_row_key(no):
    state = _state({"K8A#6": REASON})
    rows = [_row(no, "K8-1"), _row(7, "")]
    assert sts.project_program_trims(state, rows, "k8a") is True
    assert rows[0]["status"] == "not_applicable" and rows[0]["trim_reason"].startswith(sts.DERIVED_ROW_PREFIX)
    assert rows[1]["status"] == "pending"
    assert sts.project_program_trims(state, [_row(no, "")], "K9A") is False  # 别的程序表同号不算


def test_parse_ref_codes():
    assert sts.parse_ref_codes(" d2-5 / D2-5、E 1-14；\nK8-1 ") == ["D2-5", "E1-14", "K8-1"]
    assert sts.parse_ref_codes(None) == []


# ─── 读库与路由 ──────────────────────────────────────────────────────────────


@pytest.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", poolclass=StaticPool)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest.mark.asyncio
async def test_annotate_render_result_reads_active_records(db):
    project = Project(id=uuid.uuid4(), name="【测试】表级裁剪显示", client_name="【测试】表级裁剪显示",
                      status=ProjectStatus.execution, template_type="soe", report_scope="standalone", audit_year=2025)
    db.add(project)
    await db.flush()
    db.add_all([
        WorkpaperSheetTrim(project_id=project.id, trim_key="D2-5", kind="sheet", account_code="D2", reason=REASON),
        WorkpaperSheetTrim(project_id=project.id, trim_key="D1-6", kind="sheet", account_code="D1", reason=REASON,
                           is_deleted=True),
        ProcedureInstance(project_id=project.id, audit_cycle="D", procedure_code="D2-6至D2-13", wp_code="D2-6至D2-13",
                          procedure_name="检查", status="not_applicable", skip_reason="无业务"),
    ])
    await db.flush()
    result = {"project_id": str(project.id), "sheets": _sheets("周转率分析D2-5", "检查表D2-7", "函证D1-6", "审定表D2-1")}
    assert await sts.annotate_render_result(db, result) == 2
    by = {s["sheet_name"]: s for s in result["sheets"]}
    assert by["周转率分析D2-5"]["trim_reason"] == REASON
    assert by["检查表D2-7"]["trim_reason"] == "随程序行 D2-6至D2-13 裁剪：无业务"
    assert "trimmed" not in by["函证D1-6"] and "trimmed" not in by["审定表D2-1"]
    assert result["c_class_trim_active"] is True


@pytest.mark.asyncio
async def test_c_class_flag_needs_active_c_class_record(db):
    """顶层 c_class_trim_active：只有粗裁、或 C 类裁剪已撤销的项目照样标页签，但不算有生效的 C 类裁剪（不默认隐藏）。"""
    project = Project(id=uuid.uuid4(), name="【测试】只有粗裁", client_name="【测试】只有粗裁",
                      status=ProjectStatus.execution, template_type="soe", report_scope="standalone", audit_year=2025)
    db.add(project)
    await db.flush()
    db.add_all([
        WorkpaperSheetTrim(project_id=project.id, trim_key="D1-6", kind="sheet", account_code="D1", reason=REASON,
                           is_deleted=True),
        ProcedureInstance(project_id=project.id, audit_cycle="D", procedure_code="D2-6至D2-13", wp_code="D2-6至D2-13",
                          procedure_name="检查", status="not_applicable", skip_reason="无业务"),
    ])
    await db.flush()
    result = {"project_id": str(project.id), "sheets": _sheets("检查表D2-7", "函证D1-6")}
    assert await sts.annotate_render_result(db, result) == 1
    assert result["c_class_trim_active"] is False
    other = {"project_id": str(project.id), "sheets": []}
    await sts.annotate_render_result(db, other)
    assert "c_class_trim_active" not in other  # 没有页签不加字段


@pytest.mark.asyncio
async def test_state_is_read_once_per_session_until_cleared(db, monkeypatch):
    project = Project(id=uuid.uuid4(), name="【测试】读取缓存", client_name="【测试】读取缓存",
                      status=ProjectStatus.execution, template_type="soe", report_scope="standalone", audit_year=2025)
    db.add(project)
    await db.flush()
    calls: list[uuid.UUID] = []
    real = sts.load_sheet_trim_state

    async def _count(session, pid, profile=None):
        calls.append(pid)
        return await real(session, pid, profile)

    monkeypatch.setattr(sts, "load_sheet_trim_state", _count)
    first = await sts.try_load_sheet_trim_state(db, project.id)
    assert await sts.try_load_sheet_trim_state(db, str(project.id)) is first and calls == [project.id]
    assert not first.is_trimmed("D2-5")
    db.add(WorkpaperSheetTrim(project_id=project.id, trim_key="D2-5", kind="sheet", account_code="D2", reason=REASON))
    await db.flush()
    db.info.pop(sts.STATE_CACHE_KEY, None)  # C 类执行写完记录后同样清缓存
    assert (await sts.try_load_sheet_trim_state(db, project.id)).is_trimmed("D2-5") and len(calls) == 2


@pytest.mark.asyncio
async def test_read_failure_degrades_without_poisoning_transaction(db, monkeypatch, caplog):
    nested: list[bool] = []

    async def _boom(*_args, **_kwargs):
        nested.append(db.in_nested_transaction())  # PG 上失败语句会中止整个事务，只有保存点能兜住
        await db.execute(sa.text("SELECT * FROM no_such_table"))

    monkeypatch.setattr(sts, "load_sheet_trim_state", _boom)
    result = {"project_id": str(uuid.uuid4()), "sheets": _sheets("周转率分析D2-5")}
    with caplog.at_level(logging.WARNING, logger=sts.__name__):
        assert await sts.annotate_render_result(db, result) == 0
    assert nested == [True]
    assert "trimmed" not in result["sheets"][0] and "按未裁剪显示" in caplog.text
    assert (await db.execute(sa.text("SELECT 1"))).scalar() == 1
    assert await sts.try_load_sheet_trim_state(db, None) is None
    assert await sts.annotate_render_result(db, {"project_id": "x", "sheets": []}) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("trim_state, called", [(True, 1), (False, 0), (None, 0)])
async def test_route_annotates_only_with_param(monkeypatch, trim_state, called):
    calls: list[dict] = []
    payload = {"project_id": "p", "sheets": []}

    async def _no_gate(*_args, **_kwargs):
        return None

    async def _impl(*_args, **_kwargs):
        return payload

    async def _annotate(_db, result):
        calls.append(result)
        return 0

    monkeypatch.setattr(wp_gate, "enforce_wp_gate", _no_gate)
    monkeypatch.setattr(rc, "_get_render_config_impl", _impl)
    monkeypatch.setattr(sts, "annotate_render_result", _annotate)
    kwargs = {} if trim_state is None else {"trim_state": trim_state}  # None = 直接调用拿到 Query 默认对象
    got = await rc.get_render_config(wp_id=uuid.uuid4(), sheet_name=None, component_type=None, db=None,
                                     current_user=SimpleNamespace(id=uuid.uuid4()), share_html_data=False, **kwargs)
    assert got is payload and len(calls) == called


# ─── 程序表渲染接线 ──────────────────────────────────────────────────────────


@pytest.mark.asyncio
async def test_program_console_hook_reads_project_trims(db):
    from app.routers.wp_render_strategies._a_program import project_sheet_trims

    project = Project(id=uuid.uuid4(), name="【测试】程序表投影", client_name="【测试】程序表投影",
                      status=ProjectStatus.execution, template_type="soe", report_scope="standalone", audit_year=2025)
    db.add(project)
    await db.flush()
    db.add(WorkpaperSheetTrim(project_id=project.id, trim_key="K8A#6", kind="program_row", account_code="K8",
                              reason=REASON))
    await db.flush()
    html = {"programs": [_row(6, ""), _row(7, "")]}
    assert await project_sheet_trims(SimpleNamespace(db=db, project_id=project.id), html, "K8A") is True
    assert [r["status"] for r in html["programs"]] == ["not_applicable", "pending"]
    assert await project_sheet_trims(SimpleNamespace(db=None, project_id=None), {"programs": [_row(6, "")]},
                                     "K8A") is False
    assert await project_sheet_trims(SimpleNamespace(db=db, project_id=project.id), {}, "K8A") is False


def test_program_console_render_calls_projection_on_both_paths():
    """持久化路径与生成路径都要在细裁投影之后接表级裁剪投影（AST，不看注释）。"""
    import ast
    import inspect

    from app.routers.wp_render_strategies import _a_program

    tree = ast.parse(inspect.getsource(_a_program.render))
    awaits = sorted((n for n in ast.walk(tree) if isinstance(n, ast.Await) and isinstance(n.value, ast.Call)
                     and isinstance(n.value.func, ast.Name)), key=lambda n: (n.lineno, n.col_offset))
    calls = [n.value.func.id for n in awaits]
    assert calls.count("project_sheet_trims") == 2
    assert calls.count("project_row_applicability") == 2
    pairs = [(a, b) for a, b in zip(calls, calls[1:]) if a == "project_row_applicability"]
    assert pairs == [("project_row_applicability", "project_sheet_trims")] * 2


# ─── 前后端口径 ──────────────────────────────────────────────────────────────


def _frontend(rel: str) -> str:
    from pathlib import Path

    root = Path(__file__).resolve().parents[3]
    return (root / "audit-platform" / "frontend" / "src" / rel).read_text(encoding="utf-8")


def test_frontend_derived_prefixes_match_backend():
    """前端按派生前缀隐藏「恢复执行」：两端前缀必须逐字一致。"""
    import re

    src = _frontend("components/workpaper/composables/trimRowVisibility.ts")
    m = re.search(r"DERIVED_TRIM_PREFIXES\s*=\s*\[([^\]]*)\]", src)
    assert m, "trimRowVisibility.ts 找不到 DERIVED_TRIM_PREFIXES"
    assert tuple(re.findall(r"'([^']*)'", m.group(1))) == sts.DERIVED_PREFIXES


def test_frontend_sheet_code_regex_matches_backend():
    """底稿目录按页签名取编码置灰：前端正则与后端清单键正则同一口径。"""
    import re

    from app.services import c_class_trim_profile as prof

    src = _frontend("composables/trimmedSheets.ts")
    m = re.search(r"const CODE_IN_NAME = /(.+)/g", src)
    assert m, "trimmedSheets.ts 找不到 CODE_IN_NAME"
    assert m.group(1) == prof._CODE


@pytest.mark.asyncio
async def test_audit_flow_graph_projects_on_copy(db):
    from app.routers.wp_audit_flow_graph import get_audit_flow_graph, project_flow_graph_trims

    project = Project(id=uuid.uuid4(), name="【测试】流程图投影", client_name="【测试】流程图投影",
                      status=ProjectStatus.execution, template_type="soe", report_scope="standalone", audit_year=2025)
    db.add(project)
    await db.flush()
    db.add(WorkpaperSheetTrim(project_id=project.id, trim_key="K8A#6", kind="program_row", account_code="K8",
                              reason=REASON))
    await db.flush()
    stored = [_row(6, ""), _row(7, "K8-1"), "坏数据"]
    out = await project_flow_graph_trims(db, project.id, stored, "实质性程序表K8A", "K8")
    assert out[0]["status"] == "not_applicable" and out[1]["status"] == "pending" and out[2] == "坏数据"
    assert stored[0]["status"] == "pending", "只改副本，不改已存数据"
    assert await project_flow_graph_trims(None, project.id, stored, "实质性程序表K8A", "K8") is stored
    import inspect

    assert "await project_flow_graph_trims(" in inspect.getsource(get_audit_flow_graph)


# ─── 底稿工作台行级标记（annotate_wp_code_rows） ────────────────────────────


@pytest.mark.asyncio
async def test_annotate_wp_code_rows_marks_whole_workpaper_codes(db):
    """整张底稿：打开后显示的页签全部已裁才打标（spec trim-refresh-sampling-defect-closure R1）；
    表级键与底稿编码同号不算（E1-11 整册含审定表）；粗裁（TrimmedScope）照认；空编码跳过。"""
    from app.models.workpaper_models import WorkpaperSheetClassification as Cls

    sts.reset_workbook_cache()
    project = Project(id=uuid.uuid4(), name="【测试】工作台行标记", client_name="【测试】工作台行标记",
                      status=ProjectStatus.execution, template_type="soe", report_scope="standalone", audit_year=2025)
    db.add(project)
    await db.flush()
    db.add_all([
        WorkpaperSheetTrim(project_id=project.id, trim_key="E1-11", kind="sheet", account_code="E1", reason=REASON),
        WorkpaperSheetTrim(project_id=project.id, trim_key="F1-6", kind="sheet", account_code="F1", reason=REASON),
        ProcedureInstance(project_id=project.id, audit_cycle="D", procedure_code="D2-6至D2-13", wp_code="D2-6至D2-13",
                          procedure_name="检查", status="not_applicable", skip_reason="无业务"),
        Cls(wp_code="E1-11", sheet_name="货币资金审定表E1-1"), Cls(wp_code="E1-11", sheet_name="银行账户情况承诺E1-11"),
        Cls(wp_code="F1-6", sheet_name="关联方及交易检查表F1-6"), Cls(wp_code="F1-6", sheet_name="底稿目录"),
    ])
    await db.flush()
    rows = [{"wp_code": "E1-11"}, {"wp_code": "F1-6"}, {"wp_code": "D2-7"}, {"wp_code": ""}, {"wp_code": None}]
    assert await sts.annotate_wp_code_rows(db, project.id, rows) == 2
    assert rows[0]["trimmed"] is False and "trim_reason" not in rows[0]
    assert rows[1]["trimmed"] is True and rows[1]["trim_reason"] == REASON
    assert rows[2]["trimmed"] is True and rows[2]["trim_reason"].startswith("随程序行 D2-6至D2-13 裁剪")


@pytest.mark.asyncio
async def test_annotate_wp_code_rows_fail_open_on_read_error(db, monkeypatch):
    """裁剪状态读取失败（表未迁移等）⇒ 不打标不抛错，列表照常返回（fail-open）。"""
    project = Project(id=uuid.uuid4(), name="【测试】行标记降级", client_name="【测试】行标记降级",
                      status=ProjectStatus.execution, template_type="soe", report_scope="standalone", audit_year=2025)
    db.add(project)
    await db.flush()

    async def _boom(*a, **k):
        raise RuntimeError("boom")

    monkeypatch.setattr(sts, "load_sheet_trim_state", _boom)
    rows = [{"wp_code": "E1-11"}]
    assert await sts.annotate_wp_code_rows(db, project.id, rows) == 0
    assert "trimmed" not in rows[0]
