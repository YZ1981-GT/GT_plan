"""通用守卫骨架 ``meta_parity_skeleton`` 中尚无科目守卫调用的判据用例（spec formula-center-generalization-and-coverage
C7，任务 6.1；R6.1 / R6.4）。D1 守卫已调用的判据由 ``test_d1_surfaced_catalog_parity.py`` 及其变异检验覆盖。

全部是内存数据（虚构科目 X9），不读磁盘上的元数据。用例名不含「d1」，不改变 ``-k d1`` 的用例集合。
"""
from __future__ import annotations

from pathlib import Path

from app.services.formula_hub.formula_value_bindings import Binding, SubjectBindings
from tests.formula_management import meta_parity_skeleton as sk

_META = [{"id": "x9.a", "sheets": ["X9-1"]}, {"id": "x9.b", "sheets": ["X9-1"]},
         {"id": "x9.c", "sheets": ["X9-2"]}, {"id": "x9.d", "sheets": ["附注甲"]}]
_BINDINGS = SubjectBindings((Binding("x9.a", "X9-rows", "_aggregate", "total"),), {"x9.b": "x9.gap"})


def _cfg(**kw) -> sk.SubjectGuardConfig:
    base = dict(subject="X9", workpaper_dir=sk.WORKPAPER_DIR, sheet_tab={"X9A": "", "X9-1": "", "X9-2": "",
                                                                         "附注甲": "", "附注乙": ""},
                host="", shared_modules=frozenset(), cross_table_containers=frozenset(),
                no_computation={"X9A": "程序表"}, shared_sheets={"附注乙": "附注甲"}, declaration_file=None)
    return sk.SubjectGuardConfig(**{**base, **kw})


def test_binding_completeness_accepts_value_check_and_realtime():
    assert sk.binding_completeness_problems("X9", _META, {"x9.c": "只在前端算", "x9.d": "页面现算"},
                                            bindings=_BINDINGS) == []


def test_binding_completeness_names_unbound_and_stale_entries():
    problems = sk.binding_completeness_problems(
        "X9", _META, {"x9.a": "已绑定还登记", "x9.gone": "id 已删", "x9.d": " "}, bindings=_BINDINGS)
    text = "\n".join(problems)
    assert "X9 的 x9.c：既无值绑定" in text
    assert "Realtime_Registry 的 x9.a 已有值绑定" in text
    assert "Realtime_Registry 的 x9.gone 不在 X9 元数据里" in text
    assert "Realtime_Registry 的 x9.d 没写理由" in text
    assert len(problems) == 4


def test_binding_completeness_flags_realtime_entry_with_check_binding():
    problems = sk.binding_completeness_problems("X9", _META, {"x9.b": "勾稽已登记", "x9.c": "r", "x9.d": "r"},
                                                bindings=_BINDINGS)
    assert problems == ["Realtime_Registry 的 x9.b 已有勾稽绑定（过期登记，删掉）"]


def test_sheet_coverage_names_uncovered_and_contradictions():
    assert sk.sheet_coverage_problems(_cfg(), _META) == []
    text = "\n".join(sk.sheet_coverage_problems(_cfg(sheet_tab={"X9-1": "", "X9-3": ""}, no_computation={"X9-2": "r"},
                                                     shared_sheets={"附注乙": "附注丙"}), _META))
    assert "共用表 附注乙 指向的 附注丙 没有元数据条目" in text
    assert "['X9-3']" in text
    assert "登记「无计算」的表却有元数据条目：['X9-2']" in text


def test_declaration_problems_without_declaration_file():
    assert sk.declaration_problems(_cfg(), _META, {}) == []
    assert sk.declaration_problems(_cfg(), _META, {"x9.a": "理由"}) == ["X9 没有声明文件，DECLARATION_REGISTRY 却登记了 x9.a"]


def test_pin_coverage_problems_reports_threshold():
    meta = [{"id": "p", "category": "计算", "formula": "甲 ÷ 乙"}, {"id": "q", "category": "计算", "formula": "甲 + 乙"}]
    assert sk.pin_coverage_problems(meta, {"p": [], "q": []}, {}, minimum=0.9) == []
    problems = sk.pin_coverage_problems(meta, {"p": []}, {}, minimum=0.9)
    assert problems[0].startswith("FORMULA_PIN 覆盖率 0.500 < 0.9") and "q：含运算的公式" in problems[1]


def test_no_computation_excludes_cross_table_containers(tmp_path: Path):
    """跨表容器里引用共享函数不算「无计算」表在算（容器被每张表共用）；页面自身引用即红。"""
    wp = tmp_path / "workpaper"
    (wp / "x9").mkdir(parents=True)
    shared = wp / "engine.ts"
    shared.write_text("export function sumAll() {}\n", "utf-8")
    (wp / "cross.ts").write_text("import { sumAll } from './engine'\nsumAll()\n", "utf-8")
    page = wp / "x9" / "Proc.vue"
    page.write_text("<script>import { c } from '../cross'</script>\n", "utf-8")
    cfg = _cfg(workpaper_dir=wp, sheet_tab={"X9A": "x9/Proc.vue"}, shared_modules=frozenset({shared}),
               cross_table_containers=frozenset({"cross.ts"}))
    assert sk.no_computation_hits(cfg, "X9A") == []
    assert sk.no_computation_hits(cfg, "X9A", read=lambda p: sk.read_text(p) + ("sumAll()" if p == page.resolve()
                                                                                 else "")) == ["sumAll"]
    assert sk.no_computation_hits(_cfg(workpaper_dir=wp, sheet_tab={"X9A": "x9/Proc.vue"},
                                       shared_modules=frozenset({shared})), "X9A") == ["sumAll"]
