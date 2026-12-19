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


def test_split_trailing_symbols_matches_frontend_rule():
    """与前端 ``splitDescription`` 同规则：结尾一组、每段都是 ASCII 标识符才拆。"""
    assert sk.split_trailing_symbols("按种类小计（calcA、calcB）") == ("按种类小计", ["calcA", "calcB"])
    assert sk.split_trailing_symbols("借贷平衡（a，b / c,d）") == ("借贷平衡", ["a", "b", "c", "d"])
    for s in ("取自明细（readX，经 readY 合并）", "合计（calcA）；后缀", "合计（A、）", "无括号 calcA"):
        assert sk.split_trailing_symbols(s) == (s, [])


def test_source_identifier_problems_names_ids_and_allows_terms():
    meta = [
        {"id": "x9.ok", "source": "模板 I20 = I18 − I19；TB 与 AJE/RJE 核对，CAS 22，ECL（calcA、calcB）"},
        {"id": "x9.sum", "source": "模板 K = B + SUM(F:G) − SUM(H:J)（calcEnd）"},
        {"id": "x9.mid", "source": "取自明细（readX，经 readY 合并）"},
        {"id": "x9.tail", "source": "同式（calcRate）；变动率高亮"},
        {"id": "x9.top", "source": "明细 Top5 聚合（buildTop）"},
        {"id": "x9.none", "source": None},
    ]
    problems = sk.source_identifier_problems(meta)
    assert [p.split("：", 1)[0] for p in problems] == ["x9.mid", "x9.tail", "x9.top"]
    assert "['readX', 'readY']" in problems[0] and "['calcRate']" in problems[1] and "['Top5']" in problems[2]


def test_source_identifier_problems_mutation_identifier_back_in_sentence():
    """变异：往一条干净的 source 句中塞回函数名 ⇒ 红；只加白名单术语 / 单元格地址 ⇒ 不红。"""
    clean = {"id": "x9.m", "source": "审定合计与 TB 核对，容差 0.005（trialBalanceDiff）"}
    assert sk.source_identifier_problems([clean]) == []
    mutated = {**clean, "source": "审定合计与 TB 核对（trialBalanceDiff，容差 0.005）"}
    assert sk.source_identifier_problems([mutated]) == [
        "x9.m：说明正文里有英文标识符 ['trialBalanceDiff']（挪到说明末尾的「（A、B）」组里）"]
    terms = {**clean, "source": "MUS 抽样，UUID / API / PDF / SQL / LLM，模板 A28:E31（trialBalanceDiff）"}
    assert sk.source_identifier_problems([terms]) == []
# ── 后端实现条目判据（spec d3-formula-center-onboarding-pilot C7，R8.3）────────

_META_BE = [
    {"id": "x9.ok", "sheets": ["X9-1"], "symbol": "plan", "owner": "backend:app.services.formula_hub.d3_adjustment_bringin"},
    {"id": "x9.nope", "sheets": ["X9-1"], "symbol": "plan", "owner": "backend:app.services.formula_hub.d3_adjustment_bringin"},
    {"id": "x9.attr", "sheets": ["X9-1"], "symbol": "plan", "owner": "backend:app.services.formula_hub.d3_adjustment_bringin"},
    {"id": "x9.reason", "sheets": ["X9-1"], "symbol": "plan", "owner": "backend:app.services.formula_hub.d3_adjustment_bringin"},
    {"id": "x9.owner", "sheets": ["X9-1"], "symbol": "plan", "owner": "useX9Detail"},
    {"id": "x9.cited", "sheets": ["X9-1"], "symbol": "plan", "owner": "backend:app.services.formula_hub.d3_adjustment_bringin"},
]
_BE_REGISTRY = {
    "x9.ok": ("app.services.formula_hub.d3_adjustment_bringin:plan", "统一刷新时带入调整"),
    "x9.nope": ("app.services.formula_hub.no_such_module_xyz:plan", "理由"),
    "x9.attr": ("app.services.formula_hub.d3_adjustment_bringin:no_such_attr_xyz", "理由"),
    "x9.reason": ("app.services.formula_hub.d3_adjustment_bringin:plan", "  "),
    "x9.owner": ("app.services.formula_hub.d3_adjustment_bringin:plan", "理由"),
    "x9.gone": ("app.services.formula_hub.d3_adjustment_bringin:plan", "理由"),
}


def test_backend_owned_valid_entry_passes_and_empty_registry_is_silent():
    assert sk.backend_owned_problems(_META_BE, {"x9.ok": _BE_REGISTRY["x9.ok"]}) == []
    assert sk.backend_owned_problems(_META_BE, {}) == []
    saved = dict(sk.BACKEND_OWNED)
    sk.BACKEND_OWNED.clear()
    try:
        assert sk.backend_owned_problems(_META_BE) == []
    finally:
        sk.BACKEND_OWNED.update(saved)


def test_backend_owned_names_each_violation_by_id():
    problems = sk.backend_owned_problems(_META_BE, _BE_REGISTRY)
    text = "\n".join(problems)
    assert "BACKEND_OWNED 登记的 x9.gone 不在元数据里" in text
    assert "x9.nope：后端模块 app.services.formula_hub.no_such_module_xyz 无法导入" in text
    assert "x9.attr：后端模块 app.services.formula_hub.d3_adjustment_bringin 没有属性 no_such_attr_xyz" in text
    assert "BACKEND_OWNED 的 x9.reason 没写理由" in text
    assert "x9.owner：owner「useX9Detail」不以 backend: 开头" in text
    assert len(problems) == 5


def test_backend_owned_skips_frontend_judgments_for_registered_ids():
    """已登记 id：cited_symbol_problems / owner_problems 跳过；未登记条目照查。"""
    owned = {"x9.cited": _BE_REGISTRY["x9.ok"]}
    assert sk.cited_symbol_problems(_cfg(), _META_BE[5], read=lambda p: "", backend_owned=owned) == []
    assert sk.owner_problems(_cfg(), _META_BE[5], read=lambda p: "", backend_owned=owned) == []
    # 未登记的条目：owner 指向 backend: 前缀，前端找不到模块，判据照旧报错（不是假绿）
    assert sk.owner_problems(_cfg(), _META_BE[5], read=lambda p: "")
    assert sk.cited_symbol_problems(
        _cfg(sheet_tab={"X9-1": "composables/d3FormulaDeclarations.ts"}, host="composables/d3FormulaDeclarations.ts"),
        {"id": "x9.c", "sheets": ["X9-1"], "symbol": "calcX", "source": None},
        read=lambda p: "", backend_owned=owned)


def test_declaration_problems_skips_backend_owned_ids():
    """声明文件里 @owner backend:… 条目：BACKEND_OWNED 登记的 id 不要求进 DECLARATION_REGISTRY。"""
    cfg = _cfg(declaration_file="audit-platform/frontend/src/components/workpaper/composables/x9Declarations.ts")
    meta = [{"id": "x9.ok", "sheets": ["X9-1"], "file": cfg.declaration_file}]
    text = "/**\n * @id x9.ok\n */\n"
    assert sk.declaration_problems(cfg, meta, {}, read=lambda p: text) == [
        "声明文件文本里有 x9.ok，但未登记在 DECLARATION_REGISTRY（能挂到执行代码上就迁过去，不能迁就登记理由）",
        "元数据 file 指向声明文件的条目里有 x9.ok，但未登记在 DECLARATION_REGISTRY（能挂到执行代码上就迁过去，不能迁就登记理由）",
    ]
    assert sk.declaration_problems(cfg, meta, {}, read=lambda p: text,
                                   backend_owned={"x9.ok": ("m:plan", "r")}) == []


def test_pending_tag_migration_is_falsifiable(tmp_path: Path):
    """第四态「待搬标签」双向可证伪：登记待搬的表闭包必须命中计算函数（没命中=登记失实）；
    sheet_coverage 里待搬表有条目 / 不在待搬与无计算之外裸奔也要点名。"""
    wp = tmp_path / "workpaper"
    (wp / "x9").mkdir(parents=True)
    shared = wp / "engine.ts"
    shared.write_text("export function sumAll() {}\nexport function parseNum() {}\n", "utf-8")
    page = wp / "x9" / "Calc.vue"
    page.write_text("<script>import { sumAll } from '../engine'\nsumAll()\n</script>\n", "utf-8")
    idle = wp / "x9" / "Idle.vue"
    idle.write_text("<script>const a = 1</script>\n", "utf-8")
    cfg = _cfg(workpaper_dir=wp, sheet_tab={"X9-1": "x9/Calc.vue", "X9-2": "x9/Idle.vue"},
               shared_modules=frozenset({shared}), no_computation={}, cross_table_containers=frozenset(),
               pending_tag_migration={"X9-1": "标签未搬", "X9-2": "失实登记"})
    problems = sk.coverage_problems(cfg, [])
    assert any("X9-2" in p and "没引用共享计算函数" in p for p in problems), problems
    assert not any("X9-1" in p for p in problems), problems

    # 搬完标签生成条目后：待搬登记必须移除，否则点名「已有条目请移出」
    problems2 = sk.sheet_coverage_problems(cfg, [{"id": "x9.new", "sheets": ["X9-1"]}])
    assert any("X9-1" in p and "移出待搬清单" in p for p in problems2), problems2

    # 元组宿主（多宿主科目）：一层闭包并集挂每张表
    cfg_t = _cfg(workpaper_dir=wp, sheet_tab={"X9-1": "x9/Calc.vue"},
                 host=("H1.vue", "H2.vue"), shared_modules=frozenset({shared}),
                 cross_table_containers=frozenset())
    (wp / "H1.vue").write_text("export const H1Sym = sumAll\n", "utf-8")
    (wp / "H2.vue").write_text("export const H2Sym = 1\n", "utf-8")
    files = sk.sheet_files(cfg_t, "X9-1")
    assert (wp / "H1.vue").resolve() in files and (wp / "H2.vue").resolve() in files
