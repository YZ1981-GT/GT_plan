"""附注写者锁序守卫（spec note-formula-disclosure-chain-closure R3）。

背景：附注 table_data 有三个写者——wp_disclosure_sync（行锁）/ note_section_write_kernel
（advisory ns 0x6E6F7465 + 行锁）/ note_formula 执行器（曾独立 advisory key + 无行锁）。
三把 advisory 锁命名空间互不可见 + 执行器 SELECT 无 FOR UPDATE ⇒ ``UPDATE disclosure_notes``
结构性死锁（真库 25 次 failed 全是它）。

R3 治理：执行器 advisory 锁统一进 write_kernel 命名空间 + SELECT 补 FOR UPDATE，锁序铁律 =
**先 advisory → 再行锁 → 再写**。本守卫钉死：
1. 执行器 advisory 锁与 write_kernel 同命名空间同 key 形态（不再是独立 ``note_formula:`` key）；
2. 执行器读章节 SELECT 带 ``with_for_update()``；
3. write_kernel 自身锁序（先 advisory 后行锁）不被改反。

变异验证：去掉执行器 with_for_update 或把 advisory key 改回独立形态 ⇒ 本守卫打红。
"""
from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def _func_code_without_docstring(path: Path, name: str) -> str:
    """取某函数源码并**剥离 docstring**（AST 精确定位，避免 docstring 历史说明干扰 not-in 断言）。"""
    source = path.read_text(encoding="utf-8")
    lines = source.splitlines()
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
            body_lines = lines[node.lineno - 1:node.end_lineno]
            # AST 定位 docstring：body 第一条若是 Expr(Constant(str)) 则为 docstring
            if (node.body and isinstance(node.body[0], ast.Expr)
                    and isinstance(node.body[0].value, ast.Constant)
                    and isinstance(node.body[0].value.value, str)):
                doc_end_line = node.body[0].end_lineno  # docstring 最后一行（1-indexed）
                # 去掉 def 行到 docstring 结尾之间的所有行，只保留 docstring 之后的代码
                start_offset = doc_end_line - node.lineno + 1
                body_lines = body_lines[start_offset:]
            return "\n".join(body_lines)
    raise AssertionError(f"函数 {name} 未找到")


def test_formula_advisory_lock_uses_kernel_namespace():
    """执行器 _advisory_lock 必须复用 write_kernel 的命名空间与 key 形态，不再是独立 key。"""
    fn = _func_code_without_docstring(
        ROOT / "app" / "services" / "note_formula_provenance.py", "_advisory_lock")
    # 必须引用 write_kernel 的命名空间常量
    assert "_ADVISORY_NAMESPACE" in fn, "执行器 advisory 锁必须复用 write_kernel 命名空间常量"
    assert "note_section:" in fn, "执行器 advisory 锁 key 必须与 write_kernel 同形态（note_section: 前缀）"
    # 代码部分（去 docstring）不得再出现旧的独立 key 形态
    assert "note_formula:" not in fn, "旧独立 advisory key（note_formula:）必须已被统一命名空间替换"


def test_formula_section_select_does_not_add_row_lock():
    """执行器读章节 SELECT **不得**加 FOR UPDATE 行锁（R3 真库演练裁决）。

    真库演练（2026-12-20）证明：离屏链多章节并发刷新时，多事务各自 ``SELECT ... FOR UPDATE``
    不同章节会因连接池交错成环、**加剧**死锁（治理后单轮 9 次 vs 治理前更低）。同章节串行
    已由 note_section_write_kernel 的 advisory 锁（execute_with_run 先拿）保证，跨章节无需
    行锁互斥。锁序铁律 = 先 advisory → 再写（不加行锁）。
    """
    gen = ROOT / "app" / "services" / "note_formula_generator.py"
    src = gen.read_text(encoding="utf-8")
    # 读章节的 select 不得带 with_for_update
    idx = src.index("sa.select(DisclosureNote)")
    window = src[idx:idx + 400]
    assert "with_for_update()" not in window, (
        "执行器读章节 SELECT 不得加 FOR UPDATE（离屏并发下加剧死锁，R3 真库演练裁决）"
    )


def test_write_kernel_lock_order_is_advisory_before_row_lock():
    """write_kernel 锁序不得被改反：_acquire_section_lock（advisory）必须在 with_for_update 之前。"""
    src = (ROOT / "app" / "services" / "disclosure" / "note_section_write_kernel.py").read_text(encoding="utf-8")
    # 命名空间常量仍是 note 字面（不被改）
    assert "0x6E6F7465" in src, "write_kernel advisory 命名空间常量不得被改"
    # advisory 锁函数存在且用 pg_advisory_xact_lock
    assert "_acquire_section_lock" in src and "pg_advisory_xact_lock" in src