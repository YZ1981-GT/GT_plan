# -*- coding: utf-8 -*-
"""附注 Word 导出模式只在 ``note_export_mode`` 判定（spec note-word-export-entry-unification R1.3）。

改造前交付中心与一键生成全套各写了一份 ``"template" if settings.USE_TEMPLATE_FILL_SERVICE else
"programmatic"``，另外 4 个入口干脆不传模式、落到 ``NoteWordExporter.export`` 的默认值 programmatic，
同一份附注从不同入口导出得到两种排版。本守卫钉住两件事：

1. 除 ``note_export_mode.py`` 外，任何语句不得同时读开关并写出字面量 ``"programmatic"``；
2. 生产代码里凡是实例化 ``NoteWordExporter`` 出整份文档的模块，都必须调用 ``resolve_note_export_mode``。
"""
from __future__ import annotations

import ast
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
OWNER = APP / "services" / "note_export_mode.py"

#: 实例化 NoteWordExporter 但不出整份文档的模块（只借用表格渲染等能力），不要求调用判定函数
NOT_A_WHOLE_DOCUMENT_EXPORT = {
    # 交付件增量刷新：只用 `_render_table` / `_effective_table_data` 重建单个章节块，排版沿用原交付件
    "services/deliverable_refresh_service.py",
}

_NODE_TYPES = (ast.If, ast.IfExp, ast.Assign, ast.AnnAssign, ast.Return, ast.BoolOp, ast.Call, ast.keyword)


def _inline_derivations(tree: ast.AST) -> list[int]:
    """同时读 ``USE_TEMPLATE_FILL_SERVICE`` 且写出字面量 ``"programmatic"`` 的语句 / 表达式行号。"""
    hits: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, _NODE_TYPES):
            continue
        sub = list(ast.walk(node))
        reads_flag = any(
            (isinstance(n, ast.Attribute) and n.attr == "USE_TEMPLATE_FILL_SERVICE")
            or (isinstance(n, ast.Name) and n.id == "USE_TEMPLATE_FILL_SERVICE")
            for n in sub
        )
        names_mode = any(isinstance(n, ast.Constant) and n.value == "programmatic" for n in sub)
        if reads_flag and names_mode:
            hits.append(getattr(node, "lineno", 0))
    return hits


def _calls(tree: ast.AST, name: str) -> bool:
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            fn = node.func
            if (isinstance(fn, ast.Name) and fn.id == name) or (isinstance(fn, ast.Attribute) and fn.attr == name):
                return True
    return False


def _app_modules() -> list[tuple[str, ast.AST]]:
    out = []
    for path in sorted(APP.rglob("*.py")):
        rel = path.relative_to(APP).as_posix()
        out.append((rel, ast.parse(path.read_text(encoding="utf-8"), filename=str(path))))
    return out


def test_no_module_derives_the_mode_from_the_switch_on_its_own() -> None:
    offenders = [
        f"{rel}:{line}"
        for rel, tree in _app_modules()
        if APP / rel != OWNER
        for line in _inline_derivations(tree)
    ]
    assert not offenders, (
        "这些位置根据 USE_TEMPLATE_FILL_SERVICE 自行推算了附注导出模式，"
        f"改为调用 note_export_mode.resolve_note_export_mode：{offenders}"
    )


def test_every_whole_document_exporter_uses_the_resolver() -> None:
    missing = [
        rel
        for rel, tree in _app_modules()
        if rel != "services/note_word_exporter.py"
        and rel not in NOT_A_WHOLE_DOCUMENT_EXPORT
        and _calls(tree, "NoteWordExporter")
        and not _calls(tree, "resolve_note_export_mode")
    ]
    assert not missing, (
        "这些模块实例化了 NoteWordExporter 却没有调用 resolve_note_export_mode，"
        f"会落到 export() 的默认值 programmatic：{missing}"
    )


# ─── 判据自检：守卫在真实写法上必须能报出来，否则上面两条是恒绿 ───────────────


def test_detector_flags_the_old_inline_writing() -> None:
    old = 'export_mode = "template" if settings.USE_TEMPLATE_FILL_SERVICE else "programmatic"'
    block = 'if settings.USE_TEMPLATE_FILL_SERVICE:\n    m = "template"\nelse:\n    m = "programmatic"'
    assert _inline_derivations(ast.parse(old))
    assert _inline_derivations(ast.parse(block))


def test_detector_ignores_unrelated_reads_of_the_switch() -> None:
    other = "if settings.USE_TEMPLATE_FILL_SERVICE:\n    return await fill_report_body()"
    assert not _inline_derivations(ast.parse(other))


def test_owner_module_really_holds_the_derivation() -> None:
    """反向断言：唯一的判定确实在 note_export_mode 里（被删掉时第一条守卫会恒绿）。"""
    assert _inline_derivations(ast.parse(OWNER.read_text(encoding="utf-8")))


def test_allowlist_entries_still_instantiate_the_exporter() -> None:
    trees = dict(_app_modules())
    stale = [rel for rel in NOT_A_WHOLE_DOCUMENT_EXPORT if rel not in trees or not _calls(trees[rel], "NoteWordExporter")]
    assert not stale, f"豁免条目已不再实例化 NoteWordExporter，应从清单删除：{stale}"
