"""引用提取正则 ↔ AST 内核 的对拍守卫（spec 收口，2026-12-06）。

修的是什么
----------
L1 AST 词法器从 ``formula-management-deep-optimization P2-8`` 起就接受双引号字符串
（``formula_ast_parse`` 的 ``DSTRING`` 分支），即 ``ROW("BS-002")`` 是**合法公式**、
能正常求值。但公式域的**扫描层**（只做引用提取、不参与求值）长期只认单引号：

* ``formula_grammar`` 的 ``ROW_PATTERN`` / ``SUM_ROW_PATTERN`` / ``TB_PATTERN`` 等求值
  token 正则 —— 被 ``propagation.report_closure``（全局公式变更后的行闭包）、
  ``report_row_compute`` / ``report_eval_order`` / ``consol_report_values`` 使用。
  漏识别 ⇒ **行闭包算不出该引用 ⇒ 全局公式变更后这行不标过期 ⇒ 报表显示旧数且无
  stale 标记**（静默旧数，比报错严重）。
* ``formula_ref_preload._Q``（复用给 PREV / AUX / ROW / SUM_ROW / REPORT / NOTE）
  —— 严格代入路径；漏识别 ⇒ 表间审核 / 底稿可编辑公式取不到数。
* ``formula_preloader`` 的扫描正则 —— 统一预载层；漏识别 ⇒ 预载缺数。

现状数据全是单引号（``backend/data`` 现算 0 处双引号 ``ROW(``），所以这是**潜伏缺陷**
而非现行错数 —— 与 ``SUM_TB`` 当年「取了列名却丢弃」同型：任何用户手写双引号公式
即触发，且三个扫描层不会报错、只是静默少算。

判据
----
1. 对每个输入，正则提取的参数 == **显式期望值**（不从 AST 反向推导 —— 单参 ROW 在
   AST 里是 ``ASTRowRef`` 而非 ``ASTFuncCall``，反向推导会随语义化细节漂移）。
2. 该表达式在 L1 AST 里**确实可解析**（``parse_to_ast`` 不抛）—— 证明「正则漏掉的
   是被内核认可的合法写法」，而不是宽容地接受了非法写法。
3. 三处实现（grammar / ref_preload / preloader）在同族函数上提取结果一致。
4. 变异证明：退回只认单引号时本守卫必须失败。
"""
from __future__ import annotations

import re

import pytest

from app.services.formula_ast_parse import parse_to_ast
from app.services.formula_grammar import (
    NOTE_PATTERN,
    ROW_PATTERN,
    SUM_ROW_PATTERN,
    TB_PATTERN,
)

# 每个用例：(表达式, 期望的正则提取结果)。正则应提取到的值一律手工写死 —— 判据
# 不依赖 AST 内部表示，AST 只用来证明「这写法合法」。
ROW_CASES = [
    ("ROW('BS-002')", ["BS-002"]),
    ('ROW("BS-002")', ["BS-002"]),
    ("ROW( 'BS-002' )", ["BS-002"]),
    ('ROW( "BS-002" )', ["BS-002"]),
    ("ROW('BS 002')", ["BS 002"]),
    ('ROW("BS 002")', ["BS 002"]),
]

SUM_ROW_CASES = [
    ("SUM_ROW('BS-001','BS-010')", [("BS-001", "BS-010")]),
    ('SUM_ROW("BS-001","BS-010")', [("BS-001", "BS-010")]),
    ('SUM_ROW( "BS-001" , "BS-010" )', [("BS-001", "BS-010")]),
    # 混合引号：两侧各自独立
    ("SUM_ROW('BS-001',\"BS-010\")", [("BS-001", "BS-010")]),
]

TB_CASES = [
    ("TB('1012','期末余额')", [("1012", "期末余额")]),
    ('TB("1012","期末余额")', [("1012", "期末余额")]),
    ('TB( "1012" , "期末余额" )', [("1012", "期末余额")]),
    ("TB('1012',\"期末余额\")", [("1012", "期末余额")]),
]

NOTE_CASES = [
    ("NOTE('五、1','合计','期末')", [("五、1", "合计", "期末")]),
    ('NOTE("五、1","合计","期末")', [("五、1", "合计", "期末")]),
    ("NOTE('五、1',\"合计\",'期末')", [("五、1", "合计", "期末")]),
]


class TestRegexSeesWhatKernelAccepts:
    """判据 1 + 2：正则提取 == 显式期望；且 AST 认可该写法。"""

    @pytest.mark.parametrize("expression,expected", ROW_CASES)
    def test_row(self, expression: str, expected: list[str]) -> None:
        assert ROW_PATTERN.findall(expression) == expected
        parse_to_ast(expression)  # 不抛即证明这是内核认可的合法写法

    @pytest.mark.parametrize("expression,expected", SUM_ROW_CASES)
    def test_sum_row(self, expression: str, expected: list[tuple[str, str]]) -> None:
        assert SUM_ROW_PATTERN.findall(expression) == expected
        parse_to_ast(expression)

    @pytest.mark.parametrize("expression,expected", TB_CASES)
    def test_tb(self, expression: str, expected: list[tuple[str, str]]) -> None:
        assert TB_PATTERN.findall(expression) == expected
        parse_to_ast(expression)

    @pytest.mark.parametrize("expression,expected", NOTE_CASES)
    def test_note(self, expression: str, expected: list[tuple[str, str, str]]) -> None:
        assert NOTE_PATTERN.findall(expression) == expected
        parse_to_ast(expression)


class TestThreeImplementationsAgree:
    """判据 3：grammar / ref_preload / preloader 三处口径一致（现在各写一套正则）。"""

    @pytest.mark.parametrize("expression,expected", ROW_CASES)
    def test_row_three_way(self, expression: str, expected: list[str]) -> None:
        from app.services.formula_preloader import _scan_refs
        from app.services.formula_ref_preload import ROW_RE

        assert [m.group(1) for m in ROW_RE.finditer(expression)] == expected
        # 预载层只问「有没有 ROW 调用」（决定要不要读本年度报表），不提取参数
        assert _scan_refs([expression])["report_refs"], "预载层没识别出 ROW 调用"

    @pytest.mark.parametrize("expression,expected", SUM_ROW_CASES)
    def test_sum_row_three_way(self, expression: str, expected: list[tuple[str, str]]) -> None:
        from app.services.formula_ref_preload import SUM_ROW_RE
        from app.services.formula_preloader import _scan_refs

        assert [m.groups() for m in SUM_ROW_RE.finditer(expression)] == expected
        assert _scan_refs([expression])["report_refs"], "预载层没识别出 SUM_ROW 调用"

    @pytest.mark.parametrize("expression,expected", TB_CASES)
    def test_tb_preloader_agrees(self, expression: str, expected: list[tuple[str, str]]) -> None:
        from app.services.formula_preloader import _scan_refs

        assert _scan_refs([expression])["tb_codes"], f"预载层没扫出 TB 科目：{expression!r}"

    @pytest.mark.parametrize("expression,expected", NOTE_CASES)
    def test_note_ref_preload_agrees(self, expression: str, expected: list[tuple[str, str, str]]) -> None:
        from app.services.formula_ref_preload import NOTE_RE, note_refs_in

        assert [m.groups() for m in NOTE_RE.finditer(expression)] == expected
        assert note_refs_in(expression) == expected

    def test_aux_ref_preload_double_quote(self) -> None:
        from app.services.formula_ref_preload import parse_aux_refs

        refs = parse_aux_refs('AUX("1002","银行","工行","期末余额")')
        assert len(refs) == 1, f"AUX 四参双引号写法没识别：{refs!r}"
        assert refs[0].account.strip() == "1002"
        assert refs[0].args == ("银行", "工行", "期末余额")


class TestGuardDetectsRegression:
    """判据 4：变异证明 —— 正则退回只认单引号时本守卫必须失败。"""

    @pytest.mark.parametrize("factory", [
        lambda: re.compile(r"ROW\(\s*'([^']+)'\s*\)"),
        lambda: re.compile(r"SUM_ROW\(\s*'([^']+)'\s*,\s*'([^']+)'\s*\)"),
    ], ids=["row", "sum_row"])
    def test_single_quote_only_regex_fails_on_double_quote(self, factory) -> None:  # type: ignore[no-untyped-def]
        old = factory()
        assert old.findall('ROW("BS-002")' if "ROW" in old.pattern and "SUM" not in old.pattern
                          else 'SUM_ROW("A","B")') == [], (
            "变异注入失效：只认单引号的正则竟然匹配到双引号输入"
        )
        # 对照组：生产正则可以
        prod = ROW_PATTERN if "SUM" not in old.pattern else SUM_ROW_PATTERN
        sample = 'ROW("BS-002")' if "SUM" not in old.pattern else 'SUM_ROW("A","B")'
        assert prod.findall(sample), "生产正则未覆盖双引号 —— 本测试就是它的失败信号"


class TestCiSelectionCoversNoteFormulaTests:
    """判据 5（Task 1）：CI formula-tests 选集覆盖附注公式测试。

    防「用文件名 glob 圈域、域内命名不统一就漏」—— formula-tests job 诞生时正是因此
    让公式用例长期没在 CI 跑过（`pytest -x` 在第 310 例撞上别的域的预存红就整进程退出）。
    """

    CI_SELECTION_DIRS = (
        "formula_grammar",
        "formula_hub",
        "formula_management",
        "formula_runtime",
        "formula_settings",
        "formula_writer_ownership",
        "d_cycle_extraction",
        "f2_extraction",
    )

    TOP_LEVEL_PREFIXES = (
        "test_formula_",
        "test_note_formula_",
        "test_disclosure_note_formula_",
    )
    TOP_LEVEL_EXACT = ("test_consol_note_formulas.py",)
    SERVICES_PREFIXES = (
        "test_note_formula_",
        "test_consol_note_formula_",
        "test_disclosure_note_formula_",
    )
    ACNR_EXACT = ("test_pbt_note_formula_roundtrip.py",)

    def _covered(self, path, root) -> bool:  # type: ignore[no-untyped-def]
        rel = path.relative_to(root).as_posix()
        if rel.split("/", 1)[0] in self.CI_SELECTION_DIRS:
            return True
        if path.parent == root:
            return path.name.startswith(self.TOP_LEVEL_PREFIXES) or path.name in self.TOP_LEVEL_EXACT
        if path.parent.name == "services":
            return path.name.startswith(self.SERVICES_PREFIXES)
        if path.parent.name == "acnr":
            return path.name in self.ACNR_EXACT
        return False

    def test_all_note_formula_tests_are_covered(self) -> None:
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]  # tests/
        note_files = [p for p in root.rglob("*note_formula*.py") if "__pycache__" not in str(p)]
        note_files += list(root.rglob("test_consol_note_formulas.py"))
        note_files = [p for p in note_files if "__pycache__" not in str(p)]
        assert note_files, "分母为空：没找到任何附注公式测试文件"
        uncovered = [p.relative_to(root).as_posix() for p in sorted(set(note_files))
                     if not self._covered(p, root)]
        assert not uncovered, (
            "以下附注公式测试不在 CI formula-tests 选集内（只会陪跑全量 -x）：\n  "
            + "\n  ".join(uncovered)
        )

    def test_selection_rule_matches_ci_yml(self) -> None:
        """CI 的 glob 写法必须在本守卫的覆盖规则里有对应分支（防两边漂移）。"""
        from pathlib import Path

        ci = Path(__file__).resolve().parents[3] / ".github" / "workflows" / "ci.yml"
        if not ci.exists():  # pragma: no cover - 导出树
            pytest.skip("ci.yml 不存在（导出树）")
        text = ci.read_text(encoding="utf-8")
        assert "test_note_formula_*.py" in text, (
            "ci.yml 的 formula-tests 选集缺少 test_note_formula_*.py glob"
        )
        assert "tests/services/test_note_formula_*.py" in text, (
            "ci.yml 的 formula-tests 选集缺少 tests/services 的附注公式文件"
        )
