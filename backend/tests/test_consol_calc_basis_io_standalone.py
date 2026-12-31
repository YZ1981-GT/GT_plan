# -*- coding: utf-8 -*-
"""合并计算口径伴生模块 ``consol_calc_basis_io`` 不依赖宿主往它的 globals 注入名字。

原实现：伴生模块函数体直接用宿主的 ``TbRow`` / ``data_leaves`` / ``records_from_entries`` 等
17 个名字，靠宿主 ``consol_calc_basis`` 在文件末尾 ``_calc_io.X = X`` 注入，外加模块级
``__getattr__`` 兜属性访问。后果：

* ruff 看不到这些名字 ⇒ F821 17 条，``check_ruff_ratchet.py`` 的「F821 必须为 0」一直红；
* 函数体里的裸名查找不走模块 ``__getattr__`` ⇒ 只 import 伴生模块、没 import 宿主就调用，
  直接 ``NameError``（2026-12-31 实测 ``account_options`` 报 ``_canonical_tb_rows`` 未定义）。

现在类型注解走 ``TYPE_CHECKING``、运行时名字在函数体内按需 import。本文件在**新解释器**里
只 import 伴生模块再调用，证明不再依赖注入。
"""

from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
from pathlib import Path

_BACKEND = Path(__file__).resolve().parents[1]
_IO = _BACKEND / "app" / "services" / "consol_calc_basis_io.py"
_HOST = _BACKEND / "app" / "services" / "consol_calc_basis.py"

_PROBE = r"""
import json, sys
from decimal import Decimal
from uuid import uuid4
sys.path.insert(0, sys.argv[1])
import app.services.consol_calc_basis_io as io
from app.services.consol_group_tree import TreeNode
host_loaded_before_call = "app.services.consol_calc_basis" in sys.modules
pid = uuid4()
leaf = TreeNode(project_id=pid, company_code="C1", company_name="子公司", parent_company_code=None,
                ultimate_company_code=None, consol_level=1, node_key="C1")
# 宿主尚未加载时先调一次：旧注入模型在这里就 NameError（注入发生在宿主加载时）。
empty = io.account_options(leaf, [], [])
from app.services.consol_calc_basis import TbRow
rows = [TbRow(pid, "1122", "应收账款", None, Decimal("10"), "C1"),
        TbRow(pid, "2202", "应付账款", None, Decimal("5"), "C1")]
options = io.account_options(leaf, rows, [])
print(json.dumps({
    "host_loaded_before_call": host_loaded_before_call,
    "empty": empty,
    "codes": [o["account_code"] for o in options],
    "directions": [o["direction"] for o in options],
    "diagnostics": len(io.orphan_diagnostics([])),
}))
"""


def test_companion_works_without_host_injection() -> None:
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    env.setdefault("DATABASE_URL", "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/gt_nonexistent_db")
    proc = subprocess.run(
        [sys.executable, "-c", _PROBE, str(_BACKEND)],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=env, timeout=300,
    )
    assert proc.returncode == 0, proc.stderr[-2000:]
    result = json.loads(proc.stdout.strip().splitlines()[-1])
    assert result["host_loaded_before_call"] is False, "前提不成立：只 import 伴生模块时宿主已被加载"
    assert result["empty"] == []
    assert result["codes"] == ["1122", "2202"]
    assert result["directions"] == ["debit", "credit"]
    assert result["diagnostics"] == 0


def test_companion_has_no_injection_or_module_getattr() -> None:
    """伴生模块不能再有模块级 ``__getattr__``，宿主也不能再往伴生模块写属性。"""
    io_tree = ast.parse(_IO.read_text(encoding="utf-8"))
    top_defs = {node.name for node in io_tree.body if isinstance(node, ast.FunctionDef)}
    assert "__getattr__" not in top_defs
    host_tree = ast.parse(_HOST.read_text(encoding="utf-8"))
    injected = [
        ast.unparse(target)
        for node in ast.walk(host_tree)
        if isinstance(node, ast.Assign)
        for target in node.targets
        if isinstance(target, ast.Attribute)
        and isinstance(target.value, ast.Name)
        and target.value.id == "_calc_io"
    ]
    assert injected == [], f"宿主仍往伴生模块注入名字: {injected}"
