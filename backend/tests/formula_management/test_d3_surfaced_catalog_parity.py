# -*- coding: utf-8 -*-
"""D3 预收账款公式元数据 parity 守卫（spec d3-formula-center-onboarding-pilot 任务 6.2，改写自 2026-12-12
的静态目录版）。

改写要点（与 D2 15.2 同范式）：
1. **读元数据**：条目来自 ``backend/data/formula_meta/d3.json``（``sk.load_meta("D3")``），不再读
   ``wp_surfaced_d.CATALOG["D3"]``（任务 6.3 已退役：旧目录键已删，退役由
   ``tests/formula_hub/test_d3_instance_catalog_switch.py`` 钉）；
2. **判据调骨架**：函数在用（cited）→ owner 模块（owner 判据，后端实现条目经 ``BACKEND_OWNED`` 跳过）→
   算式钉住（``FORMULA_PIN`` 按元数据 id 登记，目录侧片段取同 id 的 ``formula`` 短片段）→ PIN 覆盖率
   （阈值 0.9）→ 表全覆盖（``d3SheetLabels.D3_INDEX_ROWS``）→「无计算」可证伪 → 绑定完备性
   （值 / 勾稽绑定 ∪ ``d3_value_bindings.REALTIME``，R6.4）；
3. **后端实现条目**：``d3-3.approved-adjustment-bringin`` 登记进 ``BACKEND_OWNED``（owner
   ``backend:app.services.formula_hub.d3_adjustment_bringin``，统一刷新时带入；前端无挂点）；
4. **声明文件**：``d3FormulaDeclarations.ts`` 承载该后端实现条目的 JSDoc 标签，
   ``DECLARATION_REGISTRY`` 登记其 id 与理由。

历史背景（2026-12-12 D3 巡检抓到的三类缺陷，本守卫钉住它们不回来）：
  - **幽灵条目**：旧目录 D3-3 写 ``adjustmentTotals``（该 computed 已从 ``useD3CrossSheet`` 删除）；真实
    链路是后端 ``d3_adjustment_bringin`` ⇒ 现登记为后端实现条目；
  - **覆盖缺口**：D3-4 分析表有真实计算却曾无条目 ⇒ 元数据已补（d3-4.* 六条）；
  - **O 列起算**：``calcEndBalance`` 形参 ``priorUnadjusted``（不是期初审定）⇒ PIN 钉死（见
    ``d3-2.end-balance``）。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest
from app.routers.wp_surfaced_d import D3_SHARED_SHEETS
from tests.formula_management import meta_parity_skeleton as sk

# 「无计算」登记在共享非测试模块里（D0 函证豁免守卫也读），本守卫只引用
from tests.formula_management.subject_guard_registry import D3_NO_COMPUTATION

REPO = Path(__file__).resolve().parents[3]
WP = REPO / "audit-platform/frontend/src/components/workpaper"
COMPOSABLES = WP / "composables"
#: 仓库根相对路径前缀（骨架 definition_block 与元数据 file 同格式）
PREFIX = "audit-platform/frontend/src/components/workpaper/"
#: D3 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useD3FormulaEngine.ts",
    COMPOSABLES / "templateChangeRate.ts",
    COMPOSABLES / "natureAgingDiff.ts",
    COMPOSABLES / "d3NatureCategories.ts",
}
#: sheet → 页面组件（GtD3PrepaidAccounts 按 currentSheet 分发）
SHEET_TAB = {
    "D3A": "d3/D3TabProcedure.vue",
    "D3-1": "d3/D3TabAdjudication.vue",
    "D3-2": "d3/D3TabDetail.vue",
    "D3-3": "d3/D3TabAdjustment.vue",
    "D3-4": "d3/D3TabAnalysis.vue",
    "D3-5": "d3/D3TabLongTerm.vue",
    "D3-6": "d3/D3TabRelatedParty.vue",
    "D3-7": "d3/D3TabVoucherCheck.vue",
    "附注上市": "d3/D3TabDisclosureListed.vue",
    "附注国企": "d3/D3TabDisclosureSoe.vue",
}
HOST = "GtD3PrepaidAccounts.vue"
#: 跨表容器：宿主与 crossSheet 被**每张**表共用，算进单表闭包会让「无计算」判据恒假
CROSS_TABLE_CONTAINERS = frozenset({HOST, "composables/useD3CrossSheet.ts"})
#: 后端实现条目（C7 / R8.3）：id → ("模块:属性", 理由)。骨架校验 importlib 可解析与 owner 前缀
BACKEND_OWNED: dict[str, tuple[str, str]] = {
    "d3-3.approved-adjustment-bringin": (
        "app.services.formula_hub.d3_adjustment_bringin:plan",
        "统一刷新时按客户名把已审批 2203 调整带入 D3-2 客户行，前端无挂点；带入结果由明细行记录追溯",
    ),
}
#: 声明文件（D3-3 后端实现条目的 JSDoc 标签在这里；生成器从这里扫描）
_DECLARATION_FILE = "audit-platform/frontend/src/components/workpaper/composables/d3FormulaDeclarations.ts"
#: 声明登记表：id → 理由（声明文件里已写理由的照抄）
DECLARATION_REGISTRY: dict[str, str] = {
    "d3-3.approved-adjustment-bringin": "已审批 2203 调整按客户名带入 D3-2 期末账项/重分类调整",
}
#: 2026-12-12 抓到的幽灵符号（旧目录引用已删 computed / 全仓不存在的函数），元数据不得复活
GHOST_SYMBOLS = ("adjustmentTotals", "autoMarkCutoff")
#: 本科目守卫配置（判据实现 :mod:`meta_parity_skeleton`）
CFG = sk.SubjectGuardConfig(
    subject="D3",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=D3_NO_COMPUTATION,
    shared_sheets=D3_SHARED_SHEETS,
    declaration_file=_DECLARATION_FILE,
)

_ENGINE = PREFIX + "composables/useD3FormulaEngine.ts"
_ADJ = PREFIX + "composables/useD3Adjudication.ts"
_NAD = PREFIX + "composables/natureAgingDiff.ts"

#: 算式钉：id → [(formula 片段, 代码片段, 代码定位)]。定位缺省 = 元数据 ``file`` + ``symbol``。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── D3-1 审定表 ──
    "d3-1.audited": [("+账项调整(AJE) + 重分类调整(RJE)", "return unadjusted + aje + rje", None)],
    "d3-1.total": [("Σ 各行", "values.reduce((sum, v) => sum + v, 0)", None)],
    "d3-1.change-amount": [("期末审定 − 期初审定", "return current - prior", None)],
    "d3-1.change-rate": [
        ("÷ 期初审定", "return calcTemplateChangeRate(prior, current)", None),
        ("(期末审定 − 期初审定) ÷ 期初审定", "return (current - prior) / prior",
         ("calcTemplateChangeRate", PREFIX + "composables/templateChangeRate.ts")),
    ],
    "d3-1.contract-liability-hint": [(">0", "natureAggregation.value['其他']", None)],
    "d3-1.nature-aging-diff": [
        # 差额阈值：代码 0.005（分位以内不算差；Q5 文字写 0.01 两者在显示到分时等价，PIN 钉代码值）。
        # 定义在 natureAgingDiff.ts（标签挂在 useD3Adjudication.ts，生成器 file 指标签文件）⇒ 显式定位
        ("≥ 0.01", "Math.abs(diff) < 0.005", ("natureAgingDiffWarning", _NAD)),
    ],
    "d3-1.tb-diff": [("试算平衡表数(2203)", "agingSubtotal.currentAudited - trialBalanceAmount.value", None)],
    "d3-1.tb-diff-prior": [("期初试算平衡表数(2203)", "agingSubtotal.priorAudited - tb", None)],
    # ── D3-2 明细表（🔴 O 以期初未审 E 起算，不是期初审定 H）──
    "d3-2.prior-audited": [("期初未审(E)", "return unadjusted + adjustment + reclass", None)],
    "d3-2.end-balance": [("期初未审(E) + 贷方发生(N) − 借方发生(M)",
                          "return priorUnadjusted + credit - debit", None)],
    "d3-2.end-unadjusted": [("期末余额(O) + 被审计单位重分类(P)", "return endBalance + entityReclass", None)],
    "d3-2.end-audited": [("期末未审(Q) + 期末账项调整(R) + 期末重分类调整(S)",
                          "return endUnadjusted + endAje + endRje", None)],
    "d3-2.recalc-row": [
        ("H/O/Q/T", "calcPriorAudited(row.priorUnadjusted, row.priorAdjustment, row.priorReclass)", None),
        ("H/O/Q/T", "calcEndBalance(row.priorUnadjusted, row.credit, row.debit)", None),
        ("H/O/Q/T", "calcEndUnadjusted(O, row.entityReclass)", None),
        ("H/O/Q/T", "calcEndAudited(Q, row.endAje, row.endRje)", None),
    ],
    # ── D3-3 调整分录 ──
    "d3-3.debit-credit-balance": [("Σ 借方调整金额 = Σ 贷方调整金额", "debitTotal === creditTotal", None)],
    # ── D3-4 分析表 ──
    "d3-4.debit-split-total": [("Σ 借方发生额分拆行金额", "calcSubtotal(debitRows.value.map(r => r.amount))", ("sections", PREFIX + "composables/useD3Analysis.ts"))],
    "d3-4.credit-split-total": [("Σ 贷方发生额分拆行金额", "calcSubtotal(creditRows.value.map(r => r.amount))", ("sections", PREFIX + "composables/useD3Analysis.ts"))],
    "d3-4.split-diff": [("试算表发生额总计 − 分拆合计", "tbDebitTotal.value - debitTotal.amount", None)],
    "d3-4.top5": [("按期末审定降序取前 5 名", "const top5Raw = sorted.slice(0, 5)", ("computeTop5", PREFIX + "composables/useD3Analysis.ts"))],
    "d3-4.top5-change-amount": [("期末审定 − 期初审定", "calcChangeAmount(r.endAudited, prior)", ("computeTop5", PREFIX + "composables/useD3Analysis.ts"))],
    "d3-4.top5-change-rate": [("(期末 − 期初) ÷ 期初", "calcChangeRate(prior, r.endAudited)", ("computeTop5", PREFIX + "composables/useD3Analysis.ts"))],
    "d3-4.concentration-warning": [
        ("> 50%", "return computeTop5(rows).concentrationWarning", ("top5ConcentrationWarning", PREFIX + "composables/useD3Analysis.ts")),
        ("> 50%", "top5Total / totalEndAudited > 0.5", ("computeTop5", PREFIX + "composables/useD3Analysis.ts")),
    ],
    # ── D3-6 / D3-7 ──
    "d3-6.related-party-end-balance": [("期初 + 贷方发生 − 借方发生", "return prior + credit - debit", None)],
    "d3-7.anomaly-rate": [("÷ 已检查笔数 × 100%", "calcAnomalyRate(anomalyCount, rows.length)", None)],
    "d3-7.cross-period": [("凭证日期早于收入确认日", "return voucherDate < revenueDate", None)],
    "d3-7.anomaly-summary": [("/", "count", None)],
    "d3-7.coverage-feedback": [("÷ 目标样本量", "(checkedCount / target) * 100", None)],
}

#: 覆盖率下限：候选（计算 / logic_check 且 formula 含运算符）中被钉住的比例
PIN_COVERAGE_MIN = 0.9
#: 候选但不钉的 id → 理由（取数类聚合无算式常量、后端实现条目）。
#: 2026-12-14 Q4/Q5 收口：候选实测 25 条已全部钉住（覆盖率 25/25），过期豁免项清零。
PIN_EXEMPT: dict[str, str] = {}


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _meta() -> list[dict]:
    """生成物条目（与公式中心同一读取入口；每次现读）。"""
    return sk.load_meta("D3")


def _meta_by_id() -> dict[str, dict]:
    return {e["id"]: e for e in _meta()}


def _meta_ids() -> list[str]:
    return [e["id"] for e in _meta()]


def test_meta_is_what_formula_manager_serves():
    """D3 走元数据机制：登记在 SUBJECTS、元数据生成物非空（旧静态目录退役由任务 6.3 的开关用例钉）。"""
    from app.services.formula_hub.formula_subjects import SUBJECTS, meta_path

    assert meta_path("D3").name == "d3.json"
    assert _meta(), "d3.json 没有条目（读取路径或生成物变了）"
    assert SUBJECTS["D3"].sheet_resolver.endswith("d3_formula_instance:resolve_d3_sheet_code")


# ── 判据 1：函数在用 ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("meta_id", _meta_ids())
def test_cited_symbols_are_used_by_that_sheet(meta_id):
    e = _meta_by_id()[meta_id]
    problems = sk.cited_symbol_problems(CFG, e, read=_read, backend_owned=BACKEND_OWNED)
    assert not problems, f"「{e['name']}」({meta_id})：" + "；".join(problems)


def test_source_text_shows_no_identifier_outside_trailing_group():
    """公式中心「说明」列句中不露函数名（句中标识符进悬浮，2026-12-14 复盘 F 系列）。

    后端实现条目（``BACKEND_OWNED``）跳过：其说明里的模块名是可发现性线索、且声明文件逐字比对钉着，
    生成器不能单方面去掉（2026-12-17 D3 source 清理时定）。D3 现无豁免：两条残留已改平实中文。"""
    problems = sk.source_identifier_problems(_meta(), skip_ids=frozenset(BACKEND_OWNED))
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("meta_id", [i for i in _meta_ids() if i not in BACKEND_OWNED])
def test_symbol_lives_in_owner_module(meta_id):
    """``@symbol`` 必须出现在 ``@owner`` 模块的代码里（剔注释与 import）。后端实现条目跳过。"""
    problems = sk.owner_problems(CFG, _meta_by_id()[meta_id], read=_read, backend_owned=BACKEND_OWNED)
    assert not problems, "\n".join(problems)


def test_ghost_symbols_are_not_cited_anywhere_in_d3_meta():
    for e in _meta():
        for g in GHOST_SYMBOLS:
            text = " ".join(str(e.get(k) or "") for k in ("formula", "source", "symbol", "owner"))
            assert g not in text, f"{e['id']}「{e['name']}」引用了不存在的 {g}"


# ── 判据 2：文字 = 代码 ───────────────────────────────────────────────────────


def test_pinned_formulas_still_match_code():
    """算式改了而元数据没跟着改 ⇒ 红（逐条报出是哪个 id、哪个文件哪个函数的哪个片段丢了）。"""
    problems = sk.pin_fragment_problems(CFG, _meta_by_id(), FORMULA_PIN, read=_read)
    assert not problems, "\n".join(problems)


def test_formula_pin_covers_candidates():
    candidates = sk.pin_candidates(_meta())
    assert candidates, "元数据里没有 PIN 候选（读取路径或分类口径变了）"
    problems = sk.pin_coverage_problems(_meta(), FORMULA_PIN, PIN_EXEMPT, minimum=PIN_COVERAGE_MIN)
    assert not problems, "\n".join(problems)


def test_backend_owned_entries_are_valid():
    """后端实现条目登记逐条校验（模块可导入 / 属性存在 / 理由非空 / owner 是 backend: 前缀）。"""
    problems = sk.backend_owned_problems(_meta(), BACKEND_OWNED)
    assert not problems, "\n".join(problems)


def test_declaration_registry_matches_file():
    """声明文件 ↔ 登记表 ↔ 元数据三方一致（后端实现条目的 JSDoc 标签在 d3FormulaDeclarations.ts）。"""
    problems = sk.declaration_problems(CFG, _meta(), DECLARATION_REGISTRY, read=_read,
                                       backend_owned=BACKEND_OWNED)
    assert not problems, "\n".join(problems)


# ── 判据 3：表全覆盖 ─────────────────────────────────────────────────────────


def _label_index_sheets() -> set[str]:
    text = _read(COMPOSABLES / "d3SheetLabels.ts")
    block = text[text.index("D3_INDEX_ROWS"):text.index("D3_PROC_INDEX_SHEET_MAP")]
    return set(re.findall(r"code:\s*'([^']+)'", block))


def _meta_sheets() -> set[str]:
    return {s for e in _meta() for s in e.get("sheets") or []}


def test_every_sheet_has_entries_or_is_declared_without_computation():
    sheets = _label_index_sheets()
    assert len(sheets) == 10, sheets
    problems = sk.sheet_coverage_problems(CFG, _meta(), sheets)
    assert not problems, "\n".join(problems)
    assert set(SHEET_TAB) == sheets


# ── 判据 4：「无计算」可证伪 ─────────────────────────────────────────────────


@pytest.mark.parametrize("sheet", sorted(D3_NO_COMPUTATION))
def test_no_computation_claim_is_falsifiable(sheet):
    hits = sk.no_computation_hits(CFG, sheet, read=_read)
    assert not hits, f"{sheet} 登记为无计算，但页面引用了共享计算函数 {hits}"


# ── 判据 5：绑定完备性（R6.4）─────────────────────────────────────────────────


def test_every_meta_entry_bound_or_registered_realtime():
    """每条元数据要么有值 / 勾稽绑定，要么在 ``d3_value_bindings.REALTIME`` 写明只在前端算的理由。"""
    from app.services.formula_hub.d3_value_bindings import REALTIME

    problems = sk.binding_completeness_problems("D3", _meta(), REALTIME)
    assert problems == [], "\n".join(problems)


def test_realtime_reasons_are_for_auditors():
    """REALTIME 理由经 value_hint 悬浮显示给审计员：不写档位术语 / 内部模块名 / design 编号 / 键名。"""
    from app.services.formula_hub.d3_value_bindings import REALTIME

    problems = sk.realtime_reason_problems(REALTIME)
    assert not problems, "\n".join(problems)


# ── 判据 6：O 列起算口径（历史缺陷回归）──────────────────────────────────────


def test_detail_end_balance_starts_from_unadjusted_not_audited():
    """D3-2 O 列以期初未审起算：元数据 formula、引擎形参、唯一调用方三者同口径（2026-12-12 巡检钉住）。"""
    e = _meta_by_id()["d3-2.end-balance"]
    assert "期初未审(E)" in e["formula"], f"元数据 formula 变了：{e['formula']}"
    engine = _read(REPO / _ENGINE)
    sig = engine[engine.index("export function calcEndBalance"):]
    assert "priorUnadjusted" in sig[:200], "calcEndBalance 形参不再是 priorUnadjusted（O 的起算口径变了）"
    caller = sk.definition_block(CFG, "recalcRowFormulas", PREFIX + "composables/useD3Detail.ts", read=_read)
    assert "calcEndBalance(row.priorUnadjusted" in caller, "recalcRowFormulas 不再以期初未审起算 O 列"


# ── 变异：改过的登记必须被检出（进程内替换 / 构造，不动磁盘） ─────────────────


def test_mutation_pin_threshold_changed_is_detected():
    """变异：natureAgingDiff 阈值 0.005 改 0.05（代码侧）⇒ PIN 红。"""
    mutated = _read(COMPOSABLES / "natureAgingDiff.ts").replace("0.005", "0.05")

    def read(path: Path) -> str:
        return mutated if path.name == "natureAgingDiff.ts" else _read(path)

    problems = sk.pin_fragment_problems(CFG, _meta_by_id(), FORMULA_PIN, read=read)
    assert any("natureAgingDiffWarning" in p and "0.005" in p for p in problems), problems[:4]


def test_mutation_top5_threshold_changed_is_detected():
    """变异：集中度阈值 0.5 改 0.8（代码侧）⇒ PIN 红。"""
    src = _read(COMPOSABLES / "useD3Analysis.ts")
    mutated = src.replace("0.5", "0.8")

    def read(path: Path) -> str:
        return mutated if path.name == "useD3Analysis.ts" else _read(path)

    problems = sk.pin_fragment_problems(CFG, _meta_by_id(), FORMULA_PIN, read=read)
    assert any("d3-4.concentration-warning" in p for p in problems), problems[:4]


def test_mutation_no_computation_registers_computed_sheet_is_detected():
    """变异：把有计算的 D3-1 登记进「无计算」⇒ 证伪判据红。"""
    bad_cfg = sk.SubjectGuardConfig(**{**CFG.__dict__, "no_computation": {**D3_NO_COMPUTATION, "D3-1": "错登"}})
    hits = sk.no_computation_hits(bad_cfg, "D3-1", read=_read)
    assert hits, "D3-1 有计算，登记「无计算」却没被证伪"


def test_mutation_realtime_entries_removed_or_colliding_is_detected():
    """变异：REALTIME 删一条（完备性红）或把已绑定 id 放进 REALTIME（重叠红）。"""
    from app.services.formula_hub.d3_value_bindings import BINDINGS, REALTIME

    meta = _meta()
    thin = {k: v for k, v in REALTIME.items() if k != "d3-4.top5"}
    assert sk.binding_completeness_problems("D3", meta, thin), "删掉一条 REALTIME 没报未覆盖"
    colliding = {**REALTIME, "d3-1.audited": "已绑定却重复登记"}
    assert sk.binding_completeness_problems("D3", meta, colliding), "已绑定 id 进 REALTIME 没报重叠"


def test_mutation_pin_deleted_below_coverage_is_detected():
    """变异：PIN 删到覆盖率 < 0.9 ⇒ 覆盖率判据红并点名缺口。"""
    thin = dict(FORMULA_PIN)
    for meta_id in ("d3-1.change-amount", "d3-2.recalc-row", "d3-4.top5-change-rate",
                    "d3-6.related-party-end-balance", "d3-7.anomaly-rate"):
        thin.pop(meta_id, None)
    problems = sk.pin_coverage_problems(_meta(), thin, PIN_EXEMPT, minimum=PIN_COVERAGE_MIN)
    assert problems, "PIN 删了 5 条覆盖率跌破 0.9 却没报"


def test_mutation_backend_owned_wrong_module_is_detected():
    """变异：BACKEND_OWNED 登记的模块写错 / 属性不存在 ⇒ backend_owned_problems 红并点名。"""
    bad = {"d3-3.approved-adjustment-bringin": ("app.services.formula_hub.d3_adjustment_bringin:planX", "理由")}
    problems = sk.backend_owned_problems(_meta(), bad)
    assert any("planX" in p for p in problems), problems[:3]
