"""底稿导入不再按行数截断（app.core.import_limits）。

原先约 40 个导入 / 导出模块各自写死 ``_ROW_LIMIT = 500``，超出的行静默丢弃。守卫：
* 行数上限常量（``ROW_LIMIT`` / ``_ROW_LIMIT`` / ``MAX_IMPORT_ROWS``）在 ``app`` 下只能引用 ``IMPORT_ROW_LIMIT``，
  写成数字字面量的只允许下面登记的例外（登记要写理由，只许删）；
* ``IMPORT_ROW_LIMIT`` 真的不截断；通用导入 ``import_rows_generic`` 解析 1200 行全部保留。
"""
from __future__ import annotations

import ast
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[1] / "app"
NAMES = {"ROW_LIMIT", "_ROW_LIMIT", "MAX_IMPORT_ROWS"}

#: 仍保留数字上限的模块 → 理由（不是底稿明细导入）
ALLOWED_LITERAL = {
    "services/batch_project_workbook.py": "批量建项：一次建项数量的业务上限（另有 5MB 上传上限），不是底稿明细导入",
    "routers/wp_render_strategies/_c24_import_export.py": "C24 序时账分录导入 20000 行上限，待用户另定（不是 500 行那批）",
}


def _literal_limits() -> dict[str, list[tuple[str, int]]]:
    found: dict[str, list[tuple[str, int]]] = {}
    for p in APP.rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for node in tree.body:
            targets = node.targets if isinstance(node, ast.Assign) else (
                [node.target] if isinstance(node, ast.AnnAssign) else [])
            value = getattr(node, "value", None)
            for t in targets:
                if isinstance(t, ast.Name) and t.id in NAMES and isinstance(value, ast.Constant) \
                        and isinstance(value.value, int):
                    rel = p.relative_to(APP).as_posix()
                    found.setdefault(rel, []).append((t.id, value.value))
    return found


def test_row_limit_constants_reference_unbounded_limit():
    found = _literal_limits()
    unexpected = {k: v for k, v in found.items() if k not in ALLOWED_LITERAL}
    assert unexpected == {}, f"导入模块又写死了行数上限（改为引用 app.core.import_limits.IMPORT_ROW_LIMIT）：{unexpected}"


def test_allowed_literal_entries_still_exist():
    found = _literal_limits()
    stale = [k for k in ALLOWED_LITERAL if k not in found]
    assert stale == [], f"例外登记已失效，请删除：{stale}"


def test_lifted_modules_really_reference_the_shared_constant():
    users = [p for p in APP.rglob("*.py") if "IMPORT_ROW_LIMIT" in p.read_text(encoding="utf-8")]
    assert len(users) >= 40, f"引用 IMPORT_ROW_LIMIT 的模块只有 {len(users)} 个，有模块退回了自写上限"


def test_import_row_limit_is_unbounded():
    from app.core.import_limits import IMPORT_ROW_LIMIT

    assert IMPORT_ROW_LIMIT == sys.maxsize


def test_generic_import_keeps_every_row():
    from app.routers.wp_render_strategies._cycle_import_export_common import import_rows_generic

    rows = [(f"单位{i}", float(i)) for i in range(1200)]
    out, truncated = import_rows_generic(rows, ["名称", "金额"], ["name", "amount"])
    assert truncated is False
    assert len(out) == 1200 and out[-1]["name"] == "单位1199"
