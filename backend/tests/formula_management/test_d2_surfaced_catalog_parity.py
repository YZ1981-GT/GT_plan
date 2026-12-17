"""D2 公式元数据 ↔ 前端 D2 页面实际计算的一致性守卫。

数据源：生成物 ``backend/data/formula_meta/d2.json``（公式文字只写在前端声明旁的 JSDoc 标签里，
``scripts/gen/gen_formula_meta.py --subject D2`` 扫描生成），经 ``meta_parity_skeleton.load_meta("D2")``
（即 ``formula_instance.load_meta``）读取 —— 与公式中心实际读的是同一份（spec formula-center-generalization-and-coverage
C8 第 7 步，任务 15.2；旧静态目录 ``CATALOG["D2"]`` 已在任务 15.1 退役）。

承接 2026-12-12 D2 收口的四条判据（当时逐条现读前端实现，抓到 D2-7 三条全错：跨期判定引了截止测试的函数、
``autoMarkCutoff`` 全仓不存在、「抽样进度」指标页面上根本没有）：

1. 函数在用：说明（``source``）里的驼峰标识符与条目 ``symbol``，必须在该表页面（页面组件 + import 闭包 + 宿主一层）
   里被引用；只在 D2 共享计算模块里「定义」而页面没引用的不算在用。
2. 算式钉住：``FORMULA_PIN`` 按元数据 id 登记（同名函数 recalcRow / importFromDetail / totalRow 分属不同表，
   旧版因此按「文件 + 符号」定位；现在元数据 ``file`` 已给出定义文件，按 id 登记即可精确定位）。代码片段取函数
   **实现**（剔注释），目录片段取同 id 元数据 ``formula`` 的短片段；任一侧改了而另一侧没跟着改 ⇒ 红。
3. 表全覆盖：``d2SheetLabels.D2_SHEET_LABEL_MAP`` 每张表都有元数据条目，或登记在 ``D2_NO_COMPUTATION``，
   或共用别的表的条目（``D2_SHARED_SHEETS``）。
4. 「无计算」可证伪：其页面闭包（不含宿主与跨表容器）不得引用 D2 共享计算模块的导出函数。

另加两条（R6.3 / R6.4）：PIN 覆盖率（候选 = 「计算」/「logic_check」且 formula 含运算符，阈值同 D1 0.9）与
绑定完备性（每条元数据有值 / 勾稽绑定，或登记在 ``d2_value_bindings.REALTIME``）。判据实现在通用骨架
``meta_parity_skeleton.py``，本文件只留 D2 的数据表与用例外壳。
"""
from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.routers.wp_surfaced_d import D2_SHARED_SHEETS
from tests.formula_management import meta_parity_skeleton as sk
# 「无计算」登记在共享非测试模块里（D0 函证豁免守卫也读），本守卫只引用
from tests.formula_management.subject_guard_registry import D2_NO_COMPUTATION

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "audit-platform/frontend/src"
WP = SRC / "components/workpaper"
COMPOSABLES = WP / "composables"

#: D2 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useD2FormulaEngine.ts",
    COMPOSABLES / "templateChangeRate.ts",
    COMPOSABLES / "d2AdjudicationModel.ts",
    COMPOSABLES / "useSamplingAlgorithms.ts",
}

#: sheet → 页面组件（D2TabIndex 按 currentSheet 分发；截止测试由宿主单独挂 D2TabCutoff）
SHEET_TAB = {
    "D2A": "d2/D2TabProcedure.vue",
    "D2-1": "d2/D2TabAdjudication.vue",
    "D2-2": "d2/D2TabDetail.vue",
    "D2-3": "d2/D2TabBadDebt.vue",
    "D2-4": "d2/D2TabAdjustment.vue",
    "D2-5": "d2/D2TabAnalysis.vue",
    "D2-6": "d2/D2TabRelatedParty.vue",
    "D2-7": "d2/D2TabVoucherCheck.vue",
    "D2-8": "d2/D2TabPolicyCheck.vue",
    "D2-9": "d2/D2TabEcl.vue",
    "D2-10": "d2/D2TabEcl.vue",
    "D2-11": "d2/D2TabWriteoffCheck.vue",
    "D2-12": "d2/D2TabPledgeCheck.vue",
    "D2-13": "d2/D2TabBizModel.vue",
    "附注上市": "d2/D2TabDisclosure.vue",
    "附注国企": "d2/D2TabDisclosure.vue",
    "截止测试": "d2/D2TabCutoff.vue",
}
HOST = "GtD2AccountsReceivable.vue"

#: 跨表容器：宿主与 crossSheet 被**每张**表共用，把它们算进单表闭包会让「无计算」判据恒假
#: （D2-8 政策检查只用 useD2PolicyCheck，却因宿主 → useD2CrossSheet 被判「引用了共享计算」）。
#: 「函数在用」判据仍含它们（页面确实经宿主拿 crossSheet 的数据），只有「无计算」证伪用它排除。
CROSS_TABLE_CONTAINERS = frozenset({HOST, "composables/useD2CrossSheet.ts"})

_ENGINE = "audit-platform/frontend/src/components/workpaper/composables/useD2FormulaEngine.ts"
_ADJ = "audit-platform/frontend/src/components/workpaper/composables/useD2Adjudication.ts"
_TEMPLATE_CR = "audit-platform/frontend/src/components/workpaper/composables/templateChangeRate.ts"

#: 元数据 id → [(元数据 formula 必含片段, 代码必含片段, 代码所在符号)]。第三项缺省 = 该条目的 symbol，在条目
#: ``file`` 里找；写符号名 = 条目 ``file`` 里的另一个符号；写 (符号, 仓库根相对文件) = 算式在别的文件里。
#: 代码片段沿用 2026-12-12 守卫的 42 个钉（原按文件 + 符号登记，现按元数据 id 归位），另补任务 15.2 的新钉；
#: 规范化后比较（去空白、÷→/、−→-）。
FORMULA_PIN: dict[str, list[tuple[str, str, str | tuple[str, str] | None]]] = {
    # ── D2-1 审定表 ──
    "d2-1.audited": [("+账项调整(AJE)+重分类调整(RJE)", "return unadjusted + aje + rje", None)],
    "d2-1.total": [("Σ（单项计提+账龄组合+客户类型组合）", "dataRows.reduce((s, r) => s + r.currentAudited, 0)", None)],
    "d2-1.change-rate": [
        ("÷期初审定", "return calcTemplateChangeRate(prior, audited)", None),
        ("(期末审定−期初审定)÷期初审定", "return (current - prior) / prior", ("calcTemplateChangeRate", _TEMPLATE_CR)),
        # 高亮阈值只写在说明（source）里，formula 不含 30%；目录片段取公式主体
        ("÷期初审定", "Math.abs(changeRate) > 0.3", ("isChangeRateWarning", _ADJ)),
    ],
    "d2-1.tb-check": [("−试算平衡表数(1122)", "Math.abs(diff) < 0.005", None)],
    "d2-1.vs-d2-2": [("−D2-2明细审定合计", "r.currentUnadjusted + r.currentAje + r.currentRje", None)],
    "d2-1.bad-debt-vs-d2-9": [("D2-3坏账准备合计−D2-9应计提合计", "bdTotal - eclTotal", None)],
    # ── D2-2 明细表 ──
    "d2-2.prior-audited": [("期初未审+期初AJE+期初RJE", "return unadjusted + aje + rje", None)],
    "d2-2.closing-balance": [("期初未审+借方发生−贷方发生",
                              "parseNum(row.priorUnadjusted) + parseNum(row.debitOccurrence) - parseNum(row.creditOccurrence)",
                              None)],
    "d2-2.current-unadjusted": [("期末余额+被审计单位重分类", "row.endBalance + parseNum(row.reclassification)", None)],
    "d2-2.current-audited": [("+账项调整(Z)+重分类调整(AA)", "return unadjusted + aje + rje", None)],
    "d2-2.related-party-match": [("否则非关联方", "return '非关联方'", None)],
    # ── D2-3 坏账准备 ──
    "d2-3.prior-audited": [("期初未审+期初AJE+期初RJE",
                            "row.priorAudited = getAuditedAmount(parseNum(row.priorUnadjusted), parseNum(row.priorAje),"
                            " parseNum(row.priorRje))", None)],
    "d2-3.current-unadjusted": [
        ("+计提", "+ parseNum(row.currentProvision)", None),
        ("+其他增加", "+ parseNum(row.currentOtherIncrease)", None),
        ("−转回", "- parseNum(row.currentReversal)", None),
        ("−核销", "- parseNum(row.currentWriteOff)", None),
        ("−其他减少", "- parseNum(row.currentOtherDecrease)", None),
    ],
    "d2-3.current-audited": [("期末未审+期末AJE+期末RJE", "return unadjusted + aje + rje", None)],
    "d2-3.section-subtotal": [("Σ该分类子行", "rows.filter(r => r.isSubRow)", None)],
    "d2-3.ecl-difference": [("坏账准备合计审定数−D2-9ECL测算总额",
                             "totalRow.value.currentAudited - eclTestTotal.value", None)],
    # ── D2-4 调整分录汇总 ──
    "d2-4.debit-total": [("Σ各分录借方金额", "entries.value.reduce((sum, e) => sum + parseNum(e.debitAmount), 0)", None)],
    "d2-4.credit-total": [("Σ各分录贷方金额", "entries.value.reduce((sum, e) => sum + parseNum(e.creditAmount), 0)", None)],
    "d2-4.balance-check": [
        ("<0.005", "Math.abs(balanceDiff.value) < BALANCE_TOLERANCE", None),
        ("<0.005", "const BALANCE_TOLERANCE = 0.005", "BALANCE_TOLERANCE"),
    ],
    # ── D2-5 分析程序 ──
    "d2-5.turnover-rate": [("营业收入÷平均应收账款", "return revenue / avgReceivable", None)],
    "d2-5.turnover-days": [("365÷周转率", "return 365 / turnoverRate", None)],
    "d2-5.bad-debt-rate": [("坏账准备余额÷应收账款合计", "totalReceivable === 0 ? 0 : badDebtBalance / totalReceivable", None)],
    "d2-5.top5-concentration": [("÷客户审定总额", "return top5 / total", None)],
    "d2-5.turnover-days-warning": [
        (">30%", "Math.abs(change) > TURNOVER_DAYS_WARNING_THRESHOLD", None),
        (">30%", "const TURNOVER_DAYS_WARNING_THRESHOLD = 0.3", "TURNOVER_DAYS_WARNING_THRESHOLD"),
    ],
    # ── D2-6 关联方 ──
    "d2-6.import-related-parties": [("≠非关联方", "rel !== '非关联方'", None)],
    "d2-6.total": [("逐列Σ", "NUMERIC_SUM_FIELDS", None)],
    # ── D2-7 抽凭 / 方法学 ──
    "d2-7.voucher-zone": [("凭证日期≤资产负债表日→本期区", "return voucherDate <= bsDate ? 'current' : 'post'", None)],
    "d2-7.abnormal-rate": [("÷已检查笔数×100%", "(abnormalCount / checkedCount) * 100", None)],
    "d2-7.coverage-ratio": [("÷1122本期借方发生额×100%", "(checkedAmount / occurrenceAmount) * 100", None)],
    "d2-7.mus-sample-size": [
        ("可容忍错报÷可靠性系数=抽样间隔", "const interval = tolerableMisstatement / reliabilityFactor_", None),
        ("⌈总体金额÷抽样间隔⌉", "return Math.ceil(populationAmount / interval)", None),
    ],
    "d2-7.random-sample-size": [
        ("最近邻", "if (dist < bestDist)", None),
        ("按总体规模查置信度表", "if (populationSize <= entry.maxPop)", None),
    ],
    "d2-7.sample-size-deviation": [("用户样本量<推荐样本量→below", "return userSize < recommendedSize ? 'below' : 'ok'", None)],
    # ── D2-8 政策检查 ──
    "d2-8.historical-loss-rate": [
        ("该行损失额÷余额", "return balance === 0 ? 0 : loss / balance", "calcLossRate"),
        ("大于0的年份求平均", ".filter(r => r > 0)", None),
        ("求平均", "rates.reduce((a, b) => a + b, 0) / rates.length", None),
    ],
    "d2-8.migration-expected-loss": [
        ("Σ(第1~3年迁徙率)÷3", "return rates.reduce((a, b) => a + b, 0) / 3", None),
        ("三段平均连乘", "expectedLossRate: calculateExpectedLossRate(chain)", None),
    ],
    "d2-8.non-compliant": [("任一段结论为N", "paragraphs.value.some(p => p.conclusion === 'N')", None)],
    # ── D2-9 / D2-10 ECL ──
    "d2-9.provision": [("审定余额×预期信用损失率", "return balance * lossRate", None)],
    "d2-9.difference": [("应计提−期末坏账准备账面余额", "return should - actual", None)],
    "d2-9.actual-from-d2-3": [("固定行审定数合计", "r.isFixed", None)],
    "d2-9.import-single-items": [("信用风险组合方式=单项计提", "=== '单项计提'", None)],
    "d2-10.avg-migration": [("AVG(第1年,第2年,第3年迁徙率)", "rates.reduce((a, b) => a + b, 0) / rates.length", None)],
    "d2-10.expected-loss-rate": [("后续各段平均迁徙率连乘", "migrationRates.reduce((acc, rate) => acc * rate, 1)", None)],
    "d2-10.discounted-loss-rate": [("1−Σ(情景现值×概率)÷余额", "1 - totalPV / row.balance", None)],
    "d2-10.migration-change-warning": [(">50%", "change > 0.5", None)],
    # ── D2-11 转回核销 ──
    "d2-11.reversal-total": [("Σ转回区各行金额", "reversalRows.value.reduce((sum, r) => sum + r.amount, 0)", None)],
    "d2-11.reversal-provision-total": [("Σ转回区各行「收回或转回前累计已计提」",
                                        "reversalRows.value.reduce((sum, r) => sum + r.cumulativeProvision, 0)", None)],
    "d2-11.writeoff-total": [("Σ核销区各行金额", "writeoffRows.value.reduce((sum, r) => sum + r.amount, 0)", None)],
    "d2-11.reversal-vs-d2-3": [("|差|>0.005告警", "Math.abs(diff) > 0.005", None)],
    # ── D2-12 质押保理 ──
    "d2-12.pledge-ratio": [("质押总额÷应收账款审定总额", "return pledged / total", None)],
    "d2-12.pledge-ratio-warning": [
        (">50%", "pledgeRatio.value > PLEDGE_RATIO_WARNING", None),
        (">50%", "const PLEDGE_RATIO_WARNING = 0.5", "PLEDGE_RATIO_WARNING"),
    ],
    "d2-12.derecognition": [
        ("风险已转移→终止", "if (riskTransferred) return '终止确认'", None),
        ("风险未转移∧未保留控制→终止", "if (!riskTransferred && !controlRetained) return '终止确认'", None),
    ],
    # ── D2-13 业务模式 ──
    "d2-13.business-model": [
        ("SPPI不满足(Q4=N)→FVTPL", "if (answers['q4'] === 'N')", None),
        ("仅收取(Q1=Y∧Q2=N∧Q3=N)→摊余成本", "if (answers['q1'] === 'Y' && answers['q2'] === 'N' && answers['q3'] === 'N')", None),
        ("兼有(Q3=Y)→FVOCI", "if (answers['q3'] === 'Y')", None),
    ],
    # ── 附注 ──
    "note.disclosure-amounts": [("取自D2-1审定表各分类", "readD2AdjudicationTotals", None)],
    "note.aging-distribution": [("从D2-2明细聚合", "sumAgingBySegments(rows", None)],
    # ── 截止测试（任务 14.2 补的 5 条）──
    "d2-cutoff.judgment": [
        ("收入日期或资产负债表日为空", "if (!bsDateStr || !row.revenueDate)", None),
        ("收入日期>资产负债表日→跨期", "return rev > bs", ("determineCutoff", _ENGINE)),
        ("日期无效→正常", "if (isNaN(rev.getTime()) || isNaN(bs.getTime())) return false", ("determineCutoff", _ENGINE)),
    ],
    "d2-cutoff.auto-extract": [
        ("借方金额>0取借方，否则取−贷方", "const amount = debit > 0 ? debit : -credit", None),
        ("提取面板结论为「可能跨期」", "isCutoff: voucher.cutoffStatus === '可能跨期'", None),
    ],
    "d2-cutoff.count": [("跨期判定为「跨期」的样本笔数", "samples.value.filter(s => s.isCutoff).length", None)],
    "d2-cutoff.total-amount": [("Σ跨期判定为「跨期」的样本金额",
                                "samples.value.filter(s => s.isCutoff).reduce((sum, s) => sum + s.amount, 0)", None)],
    "d2-cutoff.issue-alert": [("跨期笔数>0", "return cutoffCount.value > 0", None)],
}

#: 覆盖率下限：候选中被 FORMULA_PIN 钉住的比例（同 D1 R6.2 的 0.9）
PIN_COVERAGE_MIN = 0.9

#: 候选但不钉的元数据 id → 理由。任务 15.2 逐条读代码后 47 个候选都找到了实现片段，故为空。
PIN_EXEMPT: dict[str, str] = {}

#: D2 没有声明文件（任务 14.2 全部条目都挂在执行代码的声明上），登记表必须为空
DECLARATION_REGISTRY: dict[str, str] = {}

#: 2026-12-12 抓到的形态：目录写了全仓不存在的函数名。守卫钉住它不回来。
GHOST_FUNCTIONS = ("autoMarkCutoff",)

#: 本科目守卫配置（判据实现在 :mod:`meta_parity_skeleton`）
CFG = sk.SubjectGuardConfig(
    subject="D2",
    workpaper_dir=WP,
    sheet_tab=SHEET_TAB,
    host=HOST,
    shared_modules=frozenset(SHARED),
    cross_table_containers=CROSS_TABLE_CONTAINERS,
    no_computation=D2_NO_COMPUTATION,
    shared_sheets=D2_SHARED_SHEETS,
    declaration_file=None,
)


def _read(path: Path) -> str:
    """守卫读前端文件的唯一入口：变异检验替换本函数，骨架经 ``read=_read`` 读到变异文本。"""
    return sk.read_text(path)


def _meta() -> list[dict]:
    """生成物条目（与公式中心同一读取入口；每次现读）。"""
    return sk.load_meta("D2")


def _meta_by_id() -> dict[str, dict]:
    return {e["id"]: e for e in _meta()}


def _meta_ids() -> list[str]:
    return [e["id"] for e in _meta()]


def test_meta_is_what_formula_manager_serves():
    """D2 只读元数据：旧静态目录不再服务 D2，元数据生成物非空且在 D2 登记的路径上。"""
    from app.routers.wp_surfaced_formulas import CYCLE_SHEET_FORMULAS
    from app.services.formula_hub.formula_subjects import meta_path

    assert "D2" not in CYCLE_SHEET_FORMULAS
    assert meta_path("D2").name == "d2.json"
    assert _meta(), "d2.json 没有条目（读取路径或生成物变了）"


# ── 判据 1：函数在用 ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("meta_id", _meta_ids())
def test_cited_symbols_are_used_by_that_sheet(meta_id):
    e = _meta_by_id()[meta_id]
    problems = sk.cited_symbol_problems(CFG, e, read=_read)
    assert not problems, f"「{e['name']}」({meta_id})：" + "；".join(problems)


def test_source_text_shows_no_identifier_outside_trailing_group():
    """公式中心「说明」列只把结尾的「（A、B）」挪进悬浮；句中的函数名审计员会直接看到。"""
    problems = sk.source_identifier_problems(_meta())
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("meta_id", _meta_ids())
def test_symbol_lives_in_owner_module(meta_id):
    """``@symbol`` 必须出现在 ``@owner`` 模块的代码里（剔注释与 import；同 D1 守卫）。``@owner`` 只能写一个模块名。"""
    problems = sk.owner_problems(CFG, _meta_by_id()[meta_id], read=_read)
    assert not problems, "\n".join(problems)


@pytest.mark.parametrize("owner", ["useD2Adjudication", "useD2Adjudication / useD2CrossSheet", "useD2PledgeCheck"])
def test_owner_check_rejects_wrong_owner(owner):
    """变异：d2-1.audited 的 owner 改成只 import 不调用的模块、两个模块并写、不调用该函数的别的表模块 ⇒ 判据报错。
    （判据只查「symbol 在 owner 代码里」：useD2Detail 也调用 getAuditedAmount，所以写成它查不出，属判据边界。）"""
    entry = _meta_by_id()["d2-1.audited"]
    assert not sk.owner_problems(CFG, entry, read=_read)
    assert sk.owner_problems(CFG, {**entry, "owner": owner}, read=_read), owner


def test_ghost_functions_are_not_cited_anywhere_in_d2_meta():
    for e in _meta():
        for g in GHOST_FUNCTIONS:
            text = " ".join(str(e.get(k) or "") for k in ("formula", "source", "symbol", "owner"))
            assert g not in text, f"{e['id']}「{e['name']}」引用了不存在的 {g}"


# ── 判据 2：文字 = 代码 ───────────────────────────────────────────────────────


def test_pinned_formulas_still_match_code():
    """算式改了而标签没跟着改 ⇒ 红（逐条报出是哪个 id、哪个文件哪个函数的哪个片段丢了）；
    PIN 里的 id 在元数据里不存在也报（失效登记）。"""
    problems = sk.pin_fragment_problems(CFG, _meta_by_id(), FORMULA_PIN, read=_read)
    assert not problems, "\n".join(problems)


def test_formula_pin_covers_candidates():
    candidates = sk.pin_candidates(_meta())
    assert candidates, "元数据里没有 PIN 候选（读取路径或分类口径变了）"
    problems = sk.pin_coverage_problems(_meta(), FORMULA_PIN, PIN_EXEMPT, minimum=PIN_COVERAGE_MIN)
    assert not problems, "\n".join(problems)


def test_declaration_registry_is_empty_without_declaration_file():
    problems = sk.declaration_problems(CFG, _meta(), DECLARATION_REGISTRY, read=_read)
    assert not problems, "\n".join(problems)


# ── 判据 3：表全覆盖 ─────────────────────────────────────────────────────────


def _label_map_sheets() -> set[str]:
    text = _read(COMPOSABLES / "d2SheetLabels.ts")
    block = text[text.index("D2_SHEET_LABEL_MAP"):]
    block = block[block.index("{") + 1:block.index("}")]
    return set(re.findall(r"^\s*'?([^':\s]+)'?\s*:", block, re.M))


def _index_rows_sheets() -> set[str]:
    index_vue = _read(WP / "d2/D2TabIndex.vue")
    block = index_vue[index_vue.index("const indexRows"):index_vue.index("function hasJsonRows")]
    return set(re.findall(r"code:\s*'([^']+)'", block))


def test_every_sheet_has_entries_or_is_declared_without_computation():
    sheets = _label_map_sheets()
    assert len(sheets) == 17, sheets
    # 目录页的 16 张表 + 宿主单独挂的截止测试
    assert _index_rows_sheets() == sheets - {"截止测试"}
    problems = sk.sheet_coverage_problems(CFG, _meta(), sheets)
    assert not problems, "\n".join(problems)
    assert set(SHEET_TAB) == sheets


# ── 判据 4：「无计算」可证伪 ─────────────────────────────────────────────────


@pytest.mark.parametrize("sheet", sorted(D2_NO_COMPUTATION))
def test_no_computation_claim_is_falsifiable(sheet):
    hits = sk.no_computation_hits(CFG, sheet, read=_read)
    assert not hits, f"{sheet} 登记为无计算，但页面引用了共享计算函数 {hits}"


# ── 判据 5：绑定完备性（R6.4）─────────────────────────────────────────────────


def test_every_meta_entry_bound_or_registered_realtime():
    """每条元数据要么有值 / 勾稽绑定，要么在 ``d2_value_bindings.REALTIME`` 写明只在前端算的理由。"""
    from app.services.formula_hub.d2_value_bindings import REALTIME

    problems = sk.binding_completeness_problems("D2", _meta(), REALTIME)
    assert problems == [], "\n".join(problems)


def test_realtime_reasons_are_for_auditors():
    """REALTIME 理由经 value_hint 悬浮显示给审计员：不写档位术语 / 内部模块名 / design 编号 / 键名。"""
    from app.services.formula_hub.d2_value_bindings import REALTIME

    problems = sk.realtime_reason_problems(REALTIME)
    assert not problems, "\n".join(problems)
