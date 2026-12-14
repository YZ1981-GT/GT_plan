"""``GET /formulas`` 的独立节点声明 ``own_nodes`` / ``own_node_current``（spec formula-center-generalization-and-coverage
任务 15.3 前置：D2「截止测试」在公式中心左树单独成节点，用户 2026-12-14 决定）。

被测：``wp_surfaced_presets.own_nodes_block``（纯函数）与 ``wp_formula.list_formulas`` 的接线。
前端只认这里声明的节点建左树（``components/formula/ownSheetNodes.ts``），不写死表名。
"""
from __future__ import annotations

import ast
from pathlib import Path

from fastapi import Query

from app.services.formula_hub import formula_instance as fi
from app.services.formula_hub.formula_subjects import SUBJECTS, meta_path
from app.services.formula_management.wp_surfaced_presets import own_nodes_block

ROUTER = Path(__file__).resolve().parents[2] / "app" / "routers" / "wp_formula.py"


def _d2_static() -> list[dict]:
    """D2 元数据原样条目（真 d2.json；sheet_codes 取节点本身，不查 ACNR）。"""
    meta = fi.load_meta(meta_path("D2"))
    return fi.static_entries(SUBJECTS["D2"], meta, sheet_codes_of=lambda t: [t])


def test_d2_declares_cutoff_node_from_real_meta():
    entries = _d2_static()
    cut = [e for e in entries if e["sheet_codes"] == ["截止测试"]]
    assert len(cut) == 5
    assert own_nodes_block("D2", None, entries) == {"own_nodes": [{"sheet_code": "截止测试", "label": "截止测试"}]}


def test_current_resolved_by_subject_sheet_resolver():
    entries = _d2_static()
    # 页签名经 resolve_d2_sheet_code：含「截止」即落到截止测试（与宿主页面分发同口径）
    for name in ("截止测试", "应收账款截止测试", " 截止性测试 "):
        assert own_nodes_block("D2", name, entries)["own_node_current"] == "截止测试", name
    for name in ("坏账准备D2-3", "目录", "附注披露信息(上市公司)", "", "   "):
        assert "own_node_current" not in own_nodes_block("D2", name, entries), name


def test_query_default_object_is_not_a_sheet_name():
    """路由被直接调用时 sheet_name 是 Query 默认对象：只声明节点、不定位。"""
    out = own_nodes_block("D2", Query(None), _d2_static())
    assert out == {"own_nodes": [{"sheet_code": "截止测试", "label": "截止测试"}]}


def test_no_declaration_without_entries_or_registration():
    no_cut = [e for e in _d2_static() if e["sheet_codes"] != ["截止测试"]]
    assert own_nodes_block("D2", "截止测试", no_cut) == {}
    assert own_nodes_block("D2", "截止测试", None) == {}
    # D1 未登记独立节点、E1 / 空编码不是元数据科目 ⇒ 响应不加键
    entries = [{"sheet_codes": ["截止测试"]}]
    for code in ("D1", "E1", "", None):
        assert own_nodes_block(code, "截止测试", entries) == {}, code


def test_sheet_level_wp_code_maps_to_subject():
    assert own_nodes_block("D2-1", "截止测试", [{"sheet_codes": ["截止测试"]}])["own_node_current"] == "截止测试"


def test_list_formulas_wires_sheet_name_and_block():
    """接线：``list_formulas`` 收 ``sheet_name`` 查询参数并把声明并进响应（删掉任一处即红）。"""
    tree = ast.parse(ROUTER.read_text(encoding="utf-8"))
    fn = next(n for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef) and n.name == "list_formulas")
    assert "sheet_name" in [a.arg for a in fn.args.args + fn.args.kwonlyargs]
    calls = [n for n in ast.walk(fn) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
             and n.func.attr == "own_nodes_block"]
    assert len(calls) == 1
    assert [getattr(a, "id", None) for a in calls[0].args] == ["wp_code", "sheet_name", "surfaced"]
