"""附注公式运行记录失败口径分层守卫（spec note-formula-disclosure-chain-closure R2）。

背景：``execute_with_run`` 原把设计性跳过（投影空行 NO_VALUE / 行超界 / 循环引用 /
空行不算比例 / 审核类不回填 / 找不到存储位置等）全计入 ``failed_count``，重药安徽真库
36623 个「失败」单元大半是设计性不产出，与真缺陷混在一起无法治理。

本守卫钉死三件事：
1. ``failed_count`` 只计真缺陷（failed/error + 未知原因 skipped）；设计性跳过计 ``skipped_count``；
2. 设计性跳过 reason 枚举与执行器（note_formula_generator.py / note_formula_tables.py）
   的 reason 字面量一致 —— 执行器加新 reason 不同步枚举 ⇒ 本守卫打红（变异验证）；
3. 迁移 V293/R293 与 ORM ``NoteFormulaRun.skipped_count`` 三层一致。

运行：``python -m pytest backend/tests/formula_hub/test_note_formula_run_skip_taxonomy.py``
（纯逻辑 + AST 守卫，不连库。）
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

from app.services.note_formula_provenance import (
    _DESIGN_SKIPPED_REASONS,
    _is_design_skip_reason,
)

ROOT = Path(__file__).resolve().parents[2]


# ---------------------------------------------------------------------------
# 1. 枚举判定函数本身
# ---------------------------------------------------------------------------

def test_exact_and_prefix_reasons_classified_as_design_skip():
    # 精确枚举
    assert _is_design_skip_reason("公式为空")
    assert _is_design_skip_reason("公式之间循环引用")
    assert _is_design_skip_reason("目标行超出表格")
    assert _is_design_skip_reason("本行金额为空，不算比例")
    assert _is_design_skip_reason("审核类公式不回填单元格")
    assert _is_design_skip_reason("除数为 0")
    assert _is_design_skip_reason("引用的单元格都没有数")
    # 动态 reason 前缀
    assert _is_design_skip_reason("章节没有第 3 张表")
    assert _is_design_skip_reason("取不到 1122、1231-02")
    assert _is_design_skip_reason("底稿披露表的值 5 与预设公式结果 3.00 不一致，保留底稿值")
    assert _is_design_skip_reason("找不到这一格在底稿披露表里的存储位置，未写入")


def test_unknown_reason_not_design_skip():
    assert not _is_design_skip_reason("某个没见过的新原因")
    assert not _is_design_skip_reason("")


# ---------------------------------------------------------------------------
# 2. 枚举与执行器 reason 字面量一致性（变异：执行器加新 reason 不同步 ⇒ 红）
# ---------------------------------------------------------------------------

def _string_constants(source: str) -> list[str]:
    tree = ast.parse(source)
    return [
        node.value for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str)
    ]


def _skipped_branch_reasons(path: Path) -> list[str]:
    """只抽「``status == "skipped"`` 的 dict」里的 reason 字面量（常量 / f-string 前缀）。

    R2 口径分层只关心**真正产出 skipped 状态**的 reason —— 预设公式生成阶段
    （``table_preset_formulas`` 返回的 notes，如「没有金额列」）的 reason 不是 skipped
    分支产物，不能算进设计性跳过枚举（上一版守卫误扫全文 reason 字面量导致误报）。
    """
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    literals: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Dict):
            continue
        mapping: dict = {}
        for k, v in zip(node.keys, node.values):
            if isinstance(k, ast.Constant):
                mapping[k.value] = v
        status = mapping.get("status")
        status_val = status.value if isinstance(status, ast.Constant) else None
        if status_val != "skipped":
            continue
        reason = mapping.get("reason")
        if isinstance(reason, ast.Constant) and isinstance(reason.value, str):
            literals.append(reason.value)
        elif isinstance(reason, ast.JoinedStr):
            for part in reason.values:
                if isinstance(part, ast.Constant) and isinstance(part.value, str):
                    literals.append(part.value)
                    break
    return literals


def _evaluate_reasons(path: Path) -> list[str]:
    """抽 ``evaluate()`` 求值失败返回的 reason 字面量（``return None, "..."`` 形态）。"""
    source = path.read_text(encoding="utf-8")
    tree = ast.parse(source)
    literals: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Tuple):
            elts = node.value.elts
            if len(elts) == 2 and isinstance(elts[0], ast.Constant) and elts[0].value is None:
                if isinstance(elts[1], ast.Constant) and isinstance(elts[1].value, str):
                    literals.append(elts[1].value)
                elif isinstance(elts[1], ast.JoinedStr):
                    for part in elts[1].values:
                        if isinstance(part, ast.Constant) and isinstance(part.value, str):
                            literals.append(part.value)
                            break
    return literals


def test_design_skip_enum_covers_all_executor_reason_literals():
    """执行器**真正产出 skipped / 求值失败**的 reason 必须被设计性枚举覆盖（精确或前缀）。

    判据收窄到两类真实来源（不再误扫全文 reason 字面量）：
    1. generator 里 ``status="skipped"`` 的 dict 的 reason（「没有金额列」等生成阶段 notes 不算）；
    2. tables.evaluate() 求值失败返回的 reason（``return None, "..."``）。
    执行器加新 reason 不同步枚举 ⇒ 本守卫打红（变异验证）。
    """
    generator = ROOT / "app" / "services" / "note_formula_generator.py"
    tables = ROOT / "app" / "services" / "note_formula_tables.py"
    uncovered: list[str] = []
    for lit in _skipped_branch_reasons(generator):
        if lit in _DESIGN_SKIPPED_REASONS or _is_design_skip_reason(lit):
            continue
        uncovered.append(f"generator skipped 分支: {lit[:60]!r}")
    for lit in _evaluate_reasons(tables):
        # 「公式为空」等已在枚举；evaluate 的长文案允许全文匹配
        if lit in _DESIGN_SKIPPED_REASONS or _is_design_skip_reason(lit):
            continue
        uncovered.append(f"tables evaluate: {lit[:60]!r}")
    assert not uncovered, f"执行器有跳过类 reason 未进设计性枚举（执行器加新 reason 须同步枚举）：{uncovered}"


def test_design_skip_enum_does_not_over_cover_non_skip_reasons():
    """反向自检：枚举里的前缀不得误把「非 skipped」的正常语义 reason 吞进来。

    「这一格由公式推送…」「当前值不是本执行器上次写入值…」是 kept_push / skipped_manual
    的 reason（正常保护语义），不应被设计性枚举的前缀匹配命中。
    """
    assert not _is_design_skip_reason("这一格由公式推送按试算表审定数写入，预设公式不改写")
    assert not _is_design_skip_reason("当前值不是本执行器上次写入值，按人工值保留")


# ---------------------------------------------------------------------------
# 3. 三层一致：迁移 V293/R293 + ORM
# ---------------------------------------------------------------------------

def test_migration_and_orm_have_skipped_count():
    migration = (ROOT / "migrations" / "V293__note_formula_run_skipped_count.sql").read_text(encoding="utf-8")
    rollback = (ROOT / "migrations" / "R293__rollback_note_formula_run_skipped_count.sql").read_text(encoding="utf-8")
    assert "ADD COLUMN IF NOT EXISTS skipped_count" in migration
    assert "DROP COLUMN IF EXISTS skipped_count" in rollback
    from app.models.note_formula_models import NoteFormulaRun
    assert "skipped_count" in NoteFormulaRun.__table__.columns


# ---------------------------------------------------------------------------
# 4. 统计逻辑口径（对 execute_with_run 的 failed/skipped 分支做源码级断言）
# ---------------------------------------------------------------------------

def test_execute_with_run_counts_failed_and_skipped_separately():
    source = (ROOT / "app" / "services" / "note_formula_provenance.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    fn = next(
        node for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "execute_with_run"
    )
    # 函数体里必须同时出现 failed 与 skipped 两个计数变量，且都赋给 run 的对应列
    assigns = {
        (node.targets[0].id if isinstance(node.targets[0], ast.Name) else None): node.value
        for node in ast.walk(fn) if isinstance(node, ast.Assign)
    }
    attr_writes = {
        node.attr for node in ast.walk(fn)
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "run"
    }
    assert "failed_count" in attr_writes, "execute_with_run 必须写 run.failed_count"
    assert "skipped_count" in attr_writes, "execute_with_run 必须写 run.skipped_count（R2 口径分层）"
    # 旧口径残留检测：不得再有「skipped 且 reason != 审核类」整段计入 failed 的写法
    assert 'item.get("reason") != "审核类公式不回填单元格"' not in source, (
        "旧口径（skipped 整段计 failed）必须已被 R2 分层替换"
    )