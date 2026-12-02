"""合并附注重汇总性能守卫（spec ``consol-note-reaggregate-perf``）。

判据全部是**结构断言 / 调用计数**，禁写耗时断言 —— Windows ``process_time`` 量化
15.6 ms，422 章节累计会虚高（实测单章节 wall 23 ms 而 cpu 报 15.6 ms）。

覆盖：
- P0-1：模板归一化同进程同文件只执行一次；调用方不得污染缓存；mtime 失效
- P0-2：报表行值只算一次（与章节数无关）；``hoisted`` 与原路径逐值相等
- 业务铁律：附注取数来源不得被本改造改变（快照模块是纯计算，不碰底稿披露表 / 不读库）
"""

from __future__ import annotations

import ast
import inspect
from decimal import Decimal
from pathlib import Path

import pytest

from app.services import consol_note_formula_service as FS
from app.services import consol_note_report_snapshot as SNAP
from app.services import consol_report_values as CRV
from app.services.consol_report_values import ReportRow

D = Decimal
SERVICES_DIR = Path(__file__).resolve().parents[1] / "app" / "services"


# ─────────────────────────── 夹具（纯内存，不连库） ───────────────────────────


class _NoteFormula:
    """``note_cell_values`` 只用到 row_index / col_index / formula / source。"""

    def __init__(self, row_index: int, col_index: int, formula: str):
        self.row_index, self.col_index = row_index, col_index
        self.formula, self.source = formula, "seed"


def _report_row(code: str, formula: str, number: int) -> ReportRow:
    return ReportRow(
        report_type="balance_sheet", row_code=code, row_name=code,
        row_number=number, formula=formula,
    )


def _rows(n: int = 260) -> list[ReportRow]:
    """n 个报表行（第一个取数，其余 ROW 递推）—— 数量级对齐真实项目 260 行。"""
    out = [_report_row("BS-000", "TB('1001','期末余额')", 1)]
    for i in range(1, n):
        out.append(_report_row(f"BS-{i:03d}", f"ROW('BS-{i - 1:03d}') + 1", i + 1))
    return out


FORMULAS = [
    _NoteFormula(0, 1, "REPORT('BS-000')"),
    _NoteFormula(1, 1, "REPORT('BS-259')"),
    _NoteFormula(2, 1, "TB('1001','期末余额')"),
]
MEASURES = {
    "individual": {"1001": D("100")}, "adjustment": {},
    "elim_equity": {}, "elim_trade": {}, "consolidated": {"1001": D("100")},
}
CHILDREN = [("childA", {"1001": D("40")}), ("childB", {"1001": D("60")})]


class _Counted:
    """包住 ``report_values`` 统计调用次数与处理的行实例数。"""

    def __init__(self):
        self.calls = 0
        self.row_instances = 0

    def install(self, monkeypatch) -> None:
        orig = CRV.report_values

        async def wrapper(rows, values, **kw):
            self.calls += 1
            self.row_instances += len(rows) if isinstance(rows, list) else len(list(rows))
            return await orig(rows, values, **kw)

        # 三个模块各自 import 了 report_values 名字 ⇒ 都要替换（漏一个会让计数偏低）
        monkeypatch.setattr(CRV, "report_values", wrapper)
        monkeypatch.setattr(FS, "report_values", wrapper)
        monkeypatch.setattr(SNAP, "report_values", wrapper)


# ═════════════════════════ P0-1：模板归一化只执行一次 ═════════════════════════


def test_consol_note_tables_normalized_once(monkeypatch):
    """连续调用 100 次，归一化只执行 1 次（不是 100 次 × 422 项）。"""
    calls = {"normalize": 0, "ensure_row_types": 0}
    orig_norm = FS._normalize_sections
    orig_ert = FS._ensure_row_types

    def norm(sections):
        calls["normalize"] += 1
        return orig_norm(sections)

    def ert(section):
        calls["ensure_row_types"] += 1
        return orig_ert(section)

    monkeypatch.setattr(FS, "_normalize_sections", norm)
    monkeypatch.setattr(FS, "_ensure_row_types", ert)
    FS._tables_cached.cache_clear()

    tables = FS.consol_note_tables("listed")
    first_ert = calls["ensure_row_types"]
    for _ in range(99):
        FS.consol_note_tables("listed")

    assert tables, "listed 模板不应为空（真模板文件缺失会让本守卫失去意义）"
    assert calls["normalize"] == 1, (
        f"模板归一化执行了 {calls['normalize']} 次，应为 1 次（缓存失效）"
    )
    assert calls["ensure_row_types"] == first_ert, (
        "缓存命中后仍在逐个 section 跑 _ensure_row_types "
        f"（首轮 {first_ert}，100 次后 {calls['ensure_row_types']}）"
    )


def test_consol_note_tables_callers_cannot_mutate():
    """调用方 append 到返回值不得污染缓存（缓存内部存 tuple）。"""
    FS._tables_cached.cache_clear()
    first = FS.consol_note_tables("listed")
    baseline = len(first)
    assert baseline > 0

    first.append({"evil": True})
    first[0]["_poisoned"] = True

    second = FS.consol_note_tables("listed")
    assert len(second) == baseline, "调用方 append 污染了缓存（返回长度变了）"
    assert isinstance(second, list), "对外仍须返回 list（既有 10+ 调用方按 list 遍历）"


def test_consol_note_tables_mtime_invalidation(monkeypatch, tmp_path):
    """模板文件被改写（mtime 变）后返回新内容，不是旧缓存。"""
    import json

    path = tmp_path / "consol_note_sections_listed.json"
    path.write_text(json.dumps([{"section_id": "A-1", "headers": ["项目"]}]), encoding="utf-8")
    monkeypatch.setattr(FS, "DATA_DIR", tmp_path)
    FS._tables_cached.cache_clear()

    first = FS.consol_note_tables("listed")
    assert [s["section_id"] for s in first] == ["A-1"]

    path.write_text(
        json.dumps([{"section_id": "A-1", "headers": ["项目"]},
                    {"section_id": "A-2", "headers": ["项目"]}]),
        encoding="utf-8",
    )
    # 确保 mtime 变化（某些文件系统秒级精度）
    import os
    st = path.stat()
    os.utime(path, (st.st_atime + 10, st.st_mtime + 10))

    second = FS.consol_note_tables("listed")
    assert [s["section_id"] for s in second] == ["A-1", "A-2"], "mtime 变化后没有换缓存"


def test_consol_note_tables_missing_file_returns_empty(monkeypatch, tmp_path):
    """文件不存在 ⇒ 返回 []（与改造前一致，不抛错）。"""
    monkeypatch.setattr(FS, "DATA_DIR", tmp_path)
    FS._tables_cached.cache_clear()
    assert FS.consol_note_tables("no_such_template") == []


# ═════════════════════════ P0-2：报表行只算一次 ═════════════════════════


@pytest.mark.asyncio
async def test_consol_note_report_rows_computed_once(monkeypatch):
    """报表行实例总数与章节数**无关**：3 章节与 30 章节的报表行实例数相同。

    🔴 判据用「报表行实例数」而非「report_values 调用次数」：改造后每章节仍要对
    5 个度量 + 子节点各调一次（调用次数不变），但每次只处理 3 个附注行而不是 261 行。
    """
    rows = _rows(260)
    counters = {}
    for n_sections in (3, 30):
        c = _Counted()
        c.install(monkeypatch)
        snap = await SNAP.build_hoisted(rows, MEASURES, children=CHILDREN, categories={})
        build_calls, build_rows = c.calls, c.row_instances
        c.calls, c.row_instances = 0, 0
        for _ in range(n_sections):
            await FS.note_cell_values(rows, FORMULAS, MEASURES, categories={},
                                      children=CHILDREN, hoisted=snap)
        counters[n_sections] = {
            "build_calls": build_calls, "build_rows": build_rows,
            "per_rows": c.row_instances, "per_calls": c.calls,
        }
        monkeypatch.undo()

    assert counters[3]["build_rows"] == counters[30]["build_rows"], (
        "报表行构建开销随章节数变化了（说明报表行被重复计算）"
    )
    # 逐章节只处理 3 个附注行 × 7 次调用（5 度量 + 2 子节点）
    assert counters[30]["per_rows"] == 30 * 3 * 7, (
        f"逐章节处理行了 {counters[30]['per_rows']} 行，应为 30×3×7=630（只算附注行）"
    )
    # 构建一次只有 5 次 report_values 调用（node_report 内 5 度量），子节点各 1 次
    assert counters[30]["build_calls"] == 5 + len(CHILDREN), (
        f"构建调用 {counters[30]['build_calls']} 次，应为 5+{len(CHILDREN)}"
    )


@pytest.mark.asyncio
async def test_consol_note_cell_values_seed_equivalence():
    """``hoisted=None`` 与 ``hoisted=<snapshot>`` 的返回值逐值相等（含 linear/note/children）。"""
    rows = _rows(20)
    formulas = [
        _NoteFormula(0, 1, "REPORT('BS-000')"),
        _NoteFormula(1, 1, "REPORT('BS-005')"),
        _NoteFormula(2, 1, "TB('1001','期末余额')"),
    ]
    baseline = await FS.note_cell_values(rows, formulas, MEASURES,
                                         categories={}, children=CHILDREN)
    snap = await SNAP.build_hoisted(rows, MEASURES, children=CHILDREN, categories={})
    hoisted = await FS.note_cell_values(rows, formulas, MEASURES,
                                        categories={}, children=CHILDREN, hoisted=snap)

    assert baseline == hoisted, "hoisted 路径与原路径结果不等价"
    assert len(baseline) == len(formulas)
    # REPORT() 必须真的取到报表行值（seed 生效，不是 None）
    assert baseline[0]["individual"] is not None
    assert baseline[0]["individual"] == hoisted[0]["individual"]
    # 子节点列也必须一致（踩过：统一用主表金额会让 children 变成主表值）
    assert baseline[0]["children"] == hoisted[0]["children"]
    assert baseline[0]["children"]["childA"] == "40.00", (
        f"子节点金额应来自该子节点自己的科目金额（40），实际 {baseline[0]['children']}"
    )


@pytest.mark.asyncio
async def test_consol_note_children_use_own_values():
    """子节点用**自己的**科目金额，不是主表金额（回归：曾被统一成主表值）。"""
    rows = [_report_row("BS-001", "TB('1001','期末余额')", 1)]
    formulas = [_NoteFormula(0, 1, "REPORT('BS-001')")]
    snap = await SNAP.build_hoisted(
        rows, MEASURES, children=[("small", {"1001": D("7")})], categories={},
    )
    cells = await FS.note_cell_values(rows, formulas, MEASURES, categories={},
                                     children=[("small", {"1001": D("7")})], hoisted=snap)
    assert cells[0]["children"]["small"] == "7.00", (
        f"子节点 small 应得 7（自己的金额），实际 {cells[0]['children']}"
    )
    assert cells[0]["consolidated"] == "100.00", "主表合并数应仍是 100"


@pytest.mark.asyncio
async def test_consol_note_seed_missing_becomes_error_not_zero():
    """种子里缺某行时，``REPORT()`` 必须报错（不是静默 0）。"""
    rows = [_report_row("BS-001", "TB('1001','期末余额')", 1)]
    formulas = [_NoteFormula(0, 1, "REPORT('BS-999')")]   # 不存在
    cells = await FS.note_cell_values(rows, formulas, MEASURES, categories={}, children=[])
    assert cells[0]["consolidated"] is None, "不存在的行被静默算成 0 了"
    assert cells[0]["note"], "缺行必须给原因"


# ═════════════════ 业务铁律：附注取数来源不被本改造改变 ═════════════════

_FORBIDDEN_IN_SNAPSHOT = (
    "sub_table_data", "disclosure_notes", "table_data", "ConsolNoteData",
    "workpaper", "wp_disclosure", "db.execute", "select(",
)


def test_consol_note_report_snapshot_is_pure_compute():
    """快照模块必须是纯计算：不得触碰底稿披露表 / 附注数据 / 数据库。

    依据 requirements §5（用户 2026-12-01：「附注还是要从底稿的披露表来获取值」）：
    本改造只做求值编排复用，**不改变取数来源**。披露表链路是
    底稿 xlsx → sync_from_workpaper → sub_table_data → consol_note_standalone_reader，
    与报表行快照是两条独立路径。
    """
    src = (SERVICES_DIR / "consol_note_report_snapshot.py").read_text(encoding="utf-8")
    # 去掉注释与 docstring 再判（文档里提到这些词是允许的：要说明「不碰」）
    tree = ast.parse(src)
    docstrings = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            doc = ast.get_docstring(node, clean=False)
            if doc:
                docstrings.add(doc)
    code_only = src
    for doc in sorted(docstrings, key=len, reverse=True):
        code_only = code_only.replace(doc, "")
    code_only = "\n".join(
        line.split("#", 1)[0] for line in code_only.splitlines()
    )

    hits = [kw for kw in _FORBIDDEN_IN_SNAPSHOT if kw in code_only]
    assert not hits, (
        f"consol_note_report_snapshot.py 出现禁字 {hits}：该模块必须只做纯计算，"
        "附注取数必须走底稿披露表链路（requirements §5.3）"
    )


def test_note_cell_values_signature_keeps_hoisted_optional():
    """``hoisted`` 必须是可选参数 ⇒ 3 个既有调用方零回归。"""
    sig = inspect.signature(FS.note_cell_values)
    assert "hoisted" in sig.parameters
    assert sig.parameters["hoisted"].default is None, "hoisted 必须有默认值 None"


def test_report_values_seed_is_optional_and_isolated():
    """``seed`` 可选；不传时行为与改造前完全一致。"""
    sig = inspect.signature(CRV.report_values)
    assert "seed" in sig.parameters
    assert sig.parameters["seed"].default is None


@pytest.mark.asyncio
async def test_report_values_seed_does_not_leak_between_calls():
    """种子只作用于本次调用，不残留到下一次（无模块级状态）。"""
    rows = [_report_row("BS-001", "TB('1001','期末余额')", 1)]
    formulas = [_NoteFormula(0, 1, "REPORT('BS-001')")]
    note = FS.note_rows(formulas)

    with_seed = await CRV.report_values(note, {}, categories={},
                                        seed={"BS-001": D("55")})
    without_seed = await CRV.report_values(note, {}, categories={})
    code = FS._cell_code(0, 1)
    assert with_seed[code].amount == D("55.00")
    assert without_seed[code].amount is None, "种子泄漏到了下一次调用"


# ═══════════ 回归（2026-12-02 复盘）：快照必须按差额节点各算一份 ═══════════


@pytest.mark.asyncio
async def test_run_hoist_is_per_elim_node_not_selected_node():
    """``_Run._hoist`` 曾按 ``self.node``（所选汇总节点）算一份给所有差额节点共用。

    真库实测（某测试集团 2098，4 个差额节点）：236 格中 8 格被填成上级合并数。
    本例：所选节点 1001=1000，两个差额节点 1001 分别为 -30 / -70 ⇒ 各自 ``REPORT``
    必须取自己的值，并与不走快照的原路径逐值相等。
    """
    from types import SimpleNamespace

    from app.services.consol_note_subtree_reaggregate import _Run

    rows = _rows(5)
    measures = {
        "root": {m: {"1001": D("1000")} for m in MEASURES},
        "elimA": {m: {"1001": D("-30")} for m in MEASURES},
        "elimB": {m: {"1001": D("-70")} for m in MEASURES},
    }
    run = _Run.__new__(_Run)
    run.node = SimpleNamespace(node_key="root")
    run.view = SimpleNamespace(rows=rows, basis=SimpleNamespace(categories={}))
    run.measures = measures
    run._hoisted = {}
    formulas = [_NoteFormula(0, 1, "REPORT('BS-000')")]
    for key, expect in (("elimA", "-30.00"), ("elimB", "-70.00"), ("elimA", "-30.00")):
        snap = await run._hoist(SimpleNamespace(node_key=key), [])
        got = await FS.note_cell_values(rows, formulas, measures[key], categories={}, hoisted=snap)
        base = await FS.note_cell_values(rows, formulas, measures[key], categories={})
        assert got == base, f"{key}: 快照路径与原路径不等"
        assert got[0]["individual"] == expect, f"{key} 取到了别的节点的值：{got[0]['individual']}"
    assert set(run._hoisted) == {"elimA", "elimB"}, "每个差额节点只算一次快照"
