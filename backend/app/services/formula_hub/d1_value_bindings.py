"""D1 应收票据：「公式元数据 id ↔ 值来源键」的唯一登记（spec d1-formula-center-value-and-binding-closure R3 / C3）。

两个消费方都从这里派生，不再各写一份：

* 检查表来源标签（``checklist_aggregates._field_label``）用 :func:`label_ref` 反查 ``(条目, 字段)`` → 元数据 id 与段号，
  标签里的项目名取元数据 ``name``；
* 公式中心实例清单（``d1_formula_instance._value_key``）用 :func:`bindings_for` / :func:`value_shape` 取当前值的键。

值来源键 = ``wp:{wp_id}:{item}:{row}:{field}``。``row`` 四种：``"_aggregate"``（聚合器单值）、含 ``"{k}"`` 的模板
（``{k}`` = 实例键，即票据种类 slug）、``"*"``（逐行，每行一个值）、``"{前缀}*"``（只匹配该前缀的逐行，如 ``"net-*"``）。
登记以写入方实际产出为准（任务 4.1 对 ``wp:449c1fc8…`` 下全部 ``item:row:field`` 逐条核对，见
``tmp_d1_value_binding/keys.txt``；spec formula-center-generalization-and-coverage 任务 8.2 补 C9 A / B 类，键取任务 8.1
写入方）。只在页面算、后端不出值的元数据 id 登记在 :data:`REALTIME`。

行内录入原值（不是计算结果）不进这里，保留字段名的理由登记在守卫 ``test_d1_formula_text_single_source.LABEL_FIELDS_KEPT``。
本模块只依赖标准库与同包纯标准库模块 :mod:`formula_value_bindings`（守卫用 ast 断言）。

spec formula-center-generalization-and-coverage C4：``Binding`` 类型与两个视图移到通用模块
:mod:`formula_value_bindings`，本模块留 D1 登记数据（:data:`SUBJECT_BINDINGS`，经 ``formula_subjects`` 懒加载），
旧函数是 ``subject="D1"`` 的包装、签名不变。
"""
from __future__ import annotations

from typing import Iterable

from app.services.formula_hub import formula_value_bindings as _fvb
from app.services.formula_hub.formula_value_bindings import (
    AGGREGATE_ROW,
    EACH_ROW,
    UNITS,
    Binding,
    LabelIndex,
    MetaIndex,
    SubjectBindings,
    ValueShape,
    build_indexes,
)

__all__ = [
    "ADJ_ROWS_KEY", "AGGREGATE_ROW", "BINDINGS", "Binding", "CHECK_BINDINGS", "EACH_ROW", "LabelIndex", "MetaIndex",
    "REALTIME", "SUBJECT", "SUBJECT_BINDINGS", "UNITS", "ValueShape", "bindings_for", "build_indexes", "label_ref",
    "value_shape",
]

SUBJECT = "D1"

#: 审定表持久行条目（守卫断言 == ``linkage_d1.ADJ_ROWS_KEY``；这里不 import 以保持只依赖标准库）
ADJ_ROWS_KEY = "D1-adj-rows"


def _rows(meta_id: str, items: tuple[str, ...], field: str, *, labels_source: bool = True) -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, item, EACH_ROW, field, labels_source=labels_source) for item in items)


_ECL_ITEMS = ("D1-ecl-individual-rows", "D1-ecl-portfolio-rows")
#: 任务 8.1 写入方的条目（字面量同 ``d1_value_sources`` / ``linkage_d1``；本模块只依赖标准库，不 import）
CAT_ROWS_KEY = "D1-cat-rows"
_BD_ITEMS = ("D1-bd-individual-rows", "D1-bd-portfolio-rows")
SUMMARY_KEY = "D1-adj-summary"
BD_TOTAL_KEY = "D1-bd-total"
BD_NOTETYPE_KEY = "D1-bd-notetype"
ENDORSE_TOTAL_KEY = "D1-endorse-total"
CUST_ROWS_KEY = "D1-cust-rows"
#: 一行的 期初 / 期末 × 未审 / 审计调整 / 重分类调整 / 审定 八个字段（``d1_value_sources._amount_records``）
_AMOUNT_FIELDS = tuple(f"{p}-{part}" for p in ("prior", "current") for part in ("unadj", "aje", "rje", "aud"))
#: 合计 / 小计在公式中心显示的三段（C9：期初未审 / 期末未审 / 期末审定）
_TOTAL_PARTS = (("prior-unadj", "期初未审"), ("current-unadj", "期末未审"), ("current-aud", "期末审定"))


def _total_parts(meta_id: str, item: str, row: str) -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, item, row, f, label=label, labels_source=False) for f, label in _TOTAL_PARTS)

BINDINGS: tuple[Binding, ...] = (
    # D1-1 审定表：按票据种类从 D1-2 / D1-4 带入的期末未审数（来源标签由 d1_value_sources 自拼）
    Binding("d1-1.gross-from-d1-2", ADJ_ROWS_KEY, "gross-{k}", "current-unadj", labels_source=False),
    Binding("d1-1.bad-debt-from-d1-4", ADJ_ROWS_KEY, "bd-{k}", "current-unadj", labels_source=False),
    # D1-5 调整分录
    Binding("d1-5.debit-credit-total", "D1-entry-rows", AGGREGATE_ROW, "debitTotal", part=0),
    Binding("d1-5.debit-credit-total", "D1-entry-rows", AGGREGATE_ROW, "creditTotal", part=1),
    Binding("d1-5.balance-check", "D1-entry-rows", AGGREGATE_ROW, "isBalanced", unit="bool"),
    Binding("d1-5.aje-rje-total", "D1-entry-rows", AGGREGATE_ROW, "ajeTotal", part=0),
    Binding("d1-5.aje-rje-total", "D1-entry-rows", AGGREGATE_ROW, "rjeTotal", part=1),
    # D1-7 备查簿（逐行）
    *_rows("d1-7.opening-balance", ("D1-memo-rows",), "beginningBalance"),
    *_rows("d1-7.current-received", ("D1-memo-rows",), "currentReceived"),
    *_rows("d1-7.ending-balance", ("D1-memo-rows",), "endingBalance"),
    *_rows("d1-7.unexpired-endorsed-discounted", ("D1-memo-rows",), "unexpiredEndorsedDiscounted"),
    # D1-9 贴息（逐行）
    *_rows("d1-9.discount-days", ("D1-interest-rows",), "discountDays"),
    *_rows("d1-9.discount-interest", ("D1-interest-rows",), "calculatedInterest"),
    *_rows("d1-9.interest-difference", ("D1-interest-rows",), "difference"),
    # D1-12 质押
    Binding("d1-12.totals", "D1-pledge-rows", AGGREGATE_ROW, "noteAmountTotal", part=0),
    Binding("d1-12.totals", "D1-pledge-rows", AGGREGATE_ROW, "pledgeAmountTotal", part=1),
    Binding("d1-12.pledge-ratio", "D1-pledge-rows", AGGREGATE_ROW, "pledgeRatio", unit="ratio"),
    Binding("d1-12.pledge-warning", "D1-pledge-rows", AGGREGATE_ROW, "isPledgeWarning", unit="bool"),
    # D1-13 抽凭例外占比（三类共用一个 name，段名用 label 覆盖）
    *(Binding("d1-13.exception-rate", "D1-sampling-vouching-rows", AGGREGATE_ROW, f"{kind}ExceptionRate",
              label=label, unit="ratio")
      for kind, label in (("existence", "存在性"), ("accuracy", "准确性"), ("appropriateness", "记录恰当性"))),
    # D1-15 ECL（单项 / 组合两张表逐行）
    *_rows("d1-15.should-provision", _ECL_ITEMS, "shouldProvision"),
    *_rows("d1-15.difference", _ECL_ITEMS, "difference"),
    # ── spec formula-center-generalization-and-coverage C9 A / B 类（任务 8.2；键为任务 8.1 写入方的实际产出）──
    # 写入方 d1_value_sources / d1_note_value_sources 自拼来源标签 ⇒ labels_source=False；检查表合计（checklist_*）
    # 的标签取元数据 name，只有 name 按「 / 」能拆出单值名的才 labels_source=True，其余见守卫 LABEL_FIELDS_KEPT。
    # D1-1 审定表（A：逐行审定；B：净值 / 区块小计 / 变动额）
    *(Binding("d1-1.audited", ADJ_ROWS_KEY, row, f, labels_source=False)
      for row in ("gross-*", "bd-*") for f in ("prior-aud", "current-aud")),
    *(Binding("d1-1.net-value", SUMMARY_KEY, "net-*", f, labels_source=False) for f in ("prior-aud", "current-aud")),
    *(Binding("d1-1.section-subtotal", SUMMARY_KEY, "total-*", f, labels_source=False) for f in _AMOUNT_FIELDS),
    *(Binding("d1-1.change-amount", item, EACH_ROW, "change", labels_source=False) for item in (SUMMARY_KEY, ADJ_ROWS_KEY)),
    # D1-2 原值明细（逐行 row = 期末未审，与 d1_value_sources.detail_records 同一记录）
    *_rows("d1-2.prior-audited", (CAT_ROWS_KEY,), "prior-aud", labels_source=False),
    *_rows("d1-2.current-unadjusted", (CAT_ROWS_KEY,), "row", labels_source=False),
    *_rows("d1-2.current-audited", (CAT_ROWS_KEY,), "current-aud", labels_source=False),
    *_total_parts("d1-2.total", CAT_ROWS_KEY, AGGREGATE_ROW),
    # D1-4 坏账准备明细
    *_rows("d1-4.prior-audited", _BD_ITEMS, "prior-aud", labels_source=False),
    *_rows("d1-4.current-unadjusted", _BD_ITEMS, "row", labels_source=False),
    *_rows("d1-4.current-audited", _BD_ITEMS, "current-aud", labels_source=False),
    *_total_parts("d1-4.subtotal", BD_TOTAL_KEY, AGGREGATE_ROW),
    *_total_parts("d1-4.note-type-subtotal", BD_NOTETYPE_KEY, "{k}"),
    Binding("d1-4.net-provision", BD_TOTAL_KEY, AGGREGATE_ROW, "net-provision", labels_source=False),
    # D1-7 备查簿 S / T / U 列（A；一条元数据合写三列，标签仍取字段中文名表）
    *_rows("d1-7.status-movements", ("D1-memo-rows",), "currentEndorsed", labels_source=False),
    *_rows("d1-7.status-movements", ("D1-memo-rows",), "currentMatured", labels_source=False),
    *_rows("d1-7.status-movements", ("D1-memo-rows",), "currentDiscounted", labels_source=False),
    # D1-8 贴现背书（背书区合计与「已背书转让未到期合计」同一个值，标签来源登记在后者）
    Binding("d1-8.section-totals", ENDORSE_TOTAL_KEY, AGGREGATE_ROW, "discountTotal", part=0),
    Binding("d1-8.section-totals", ENDORSE_TOTAL_KEY, AGGREGATE_ROW, "endorseTransferTotal", part=1,
            labels_source=False),
    Binding("d1-8.discount-not-derecognized", ENDORSE_TOTAL_KEY, AGGREGATE_ROW, "discountNotDerecognized"),
    Binding("d1-8.endorsed-transfer-total", ENDORSE_TOTAL_KEY, AGGREGATE_ROW, "endorseTransferTotal"),
    # D1-9 合计与差异统计（name 不分段，段名用 label；有差异笔数按笔数显示）
    *(Binding("d1-9.totals", "D1-interest-rows", AGGREGATE_ROW, f, label=label, labels_source=False,
              unit="count" if f == "diffCount" else None)
      for f, label in (("noteAmountTotal", "票面金额合计"), ("interestTotal", "应计利息合计"),
                       ("bookInterestTotal", "账面利息合计"), ("differenceTotal", "差异合计"),
                       ("diffCount", "有差异笔数"), ("maxAbsDiff", "最大单笔差异（绝对值）"))),
    # D1-10 账面余额 = D1-1 原值期末审定合计
    Binding("d1-10.book-balance", SUMMARY_KEY, "total-gross", "current-aud", labels_source=False),
    # D1-13 已核对笔数 / 金额
    Binding("d1-13.checked", "D1-sampling-vouching-rows", AGGREGATE_ROW, "checkedCount", part=0, unit="count"),
    Binding("d1-13.checked", "D1-sampling-vouching-rows", AGGREGATE_ROW, "checkedAmountTotal", part=1),
    # D1-15 合计（name「合计」不分段）
    *(Binding("d1-15.total", "D1-ecl-total", AGGREGATE_ROW, f, label=label, labels_source=False)
      for f, label in (("shouldProvision", "应计提合计"), ("actualProvision", "期末坏账准备账面余额合计"),
                       ("difference", "差异合计"))),
    # D1-16 转回合计 / 原计提合计 / 核销合计
    *(Binding("d1-16.totals", "D1-writeoff-total", AGGREGATE_ROW, f, part=i)
      for i, f in enumerate(("reversalTotal", "priorProvisionTotal", "writeoffTotal"))),
    # 附注（只写本项目模板那一版，d1_note_value_sources）
    *(Binding("note.category-summary", "D1-note-category-summary", EACH_ROW, f, labels_source=False)
      for f in ("endBalance", "endProvision", "endBookValue", "priorBalance", "priorProvision", "priorBookValue")),
    *(Binding("note.class-derived-columns", item, EACH_ROW, f, unit=unit, labels_source=False)
      for item in ("D1-note-class-end-rows", "D1-note-class-prior-rows")
      for f, unit in (("ratio", "ratio"), ("lossRate", "ratio"), ("bookValue", None))),
    *_rows("note.movement-ending", ("D1-note-movement-rows",), "endBalance", labels_source=False),
    *(Binding("note.subtotals", item, AGGREGATE_ROW, f, label=label, labels_source=False)
      for item, f, label in (("D1-note-pledged-rows", "pledgedAmount", "期末已质押金额"),
                             ("D1-note-endorsed-rows", "derecognizedAmount", "期末终止确认金额"),
                             ("D1-note-endorsed-rows", "notDerecognizedAmount", "期末未终止确认金额"),
                             ("D1-note-transfer-rows", "transferAmount", "期末转应收账款金额"))),
    # ── 2026-12-15：原登记「只在页面算」的条目补后端值（写入方 d1_value_sources.customer_records / checklist_d1_details /
    #    d1_note_value_sources.soe_portfolio_records，计算与勾稽共用 d1_extra_checks）──
    # D1-1 变动率（逐行；期初为 0 等算不出的行不记）
    *(Binding("d1-1.change-rate", item, EACH_ROW, "change-rate", unit="ratio", labels_source=False)
      for item in (SUMMARY_KEY, ADJ_ROWS_KEY)),
    # D1-3 按客户明细（逐行四列 + 小计四段；来源标签由写入方自拼）
    *_rows("d1-3.prior-audited", (CUST_ROWS_KEY,), "prior-aud", labels_source=False),
    *_rows("d1-3.closing-balance", (CUST_ROWS_KEY,), "current-balance", labels_source=False),
    *_rows("d1-3.current-unadjusted", (CUST_ROWS_KEY,), "current-unadj", labels_source=False),
    *_rows("d1-3.current-audited", (CUST_ROWS_KEY,), "current-aud", labels_source=False),
    *(Binding("d1-3.subtotal", CUST_ROWS_KEY, AGGREGATE_ROW, f, label=label, labels_source=False)
      for f, label in (("prior-aud", "期初审定数"), ("current-balance", "期末余额"), ("current-unadj", "期末未审数"),
                       ("current-aud", "期末审定数"))),
    # D1-10 监盘金额合计
    Binding("d1-10.count-total", "D1-inventory-rows", AGGREGATE_ROW, "sumAmount"),
    # D1-11 关联方：逐行期末余额 / 账面价值 + 合计七段
    *_rows("d1-11.closing-balance", ("D1-rp-rows",), "closingBalance"),
    *_rows("d1-11.book-value", ("D1-rp-rows",), "bookValue"),
    *(Binding("d1-11.total", "D1-rp-rows", AGGREGATE_ROW, f, label=label, labels_source=False)
      for f, label in (("openingBalance", "期初余额"), ("debitOccurrence", "借方"), ("creditOccurrence", "贷方"),
                       ("closingBalance", "期末余额"), ("badDebtProvision", "坏账准备"), ("bookValue", "账面价值"),
                       ("postHonored", "期后已兑现"))),
    # D1-13 检查比例（借 / 贷 / 期末三向；账面为 0 的方向不记）
    *(Binding("d1-13.inspection-ratios", "D1-sampling-vouching-rows", AGGREGATE_ROW, f, label=label,
              labels_source=False, unit="ratio")
      for f, label in (("debitInspectionRatio", "本期借方"), ("creditInspectionRatio", "本期贷方"),
                       ("endingInspectionRatio", "期末余额"))),
    # D1-15 从 D1-4 取数：按债务人名匹配到的 D1-4 行期末审定（两张表逐行）
    *_rows("d1-15.pull-from-d1-4", _ECL_ITEMS, "pulledFromD14"),
    # 附注（国企）④组合计提明细小计与合计（逐行）
    *(Binding("note.soe-portfolio-subtotals", "D1-note-soe-portfolio-rows", EACH_ROW, f, unit=unit,
              labels_source=False)
      for f, unit in (("balance", None), ("provision", None), ("lossRate", "ratio"))),
)

#: Realtime_Registry（R8.4 / R6.4）：只在页面实时计算、后端不出值的元数据 id → 理由（宁缺勿造，后端不另写一份）。
#: 守卫 ``binding_completeness_problems`` 断言 D1 每条元数据要么有值 / 勾稽绑定，要么登记在这里。
_TEXT = "结论是文字判定，只在页面"
#: 2026-12-15 起 D1-1 变动率、D1-3、D1-10、D1-11、D1-13 检查比例、D1-15 取数与 ④ 核对、D1-12 ↔ D1-7、D1-16 超原计提、
#: 国企④小计已补后端值或勾稽（见上方绑定与 CHECK_BINDINGS），这里只剩确实不在后端算的
REALTIME: dict[str, str] = {
    "d1-6.business-mode": f"四问业务模式判定，{_TEXT}",
    "d1-6.report-item": f"列报项目判定，{_TEXT}",
    "d1-7.derecognition-suggestion": f"终止确认建议，{_TEXT}",
    "d1-7.credit-rating-suggestion": f"信用评级建议，{_TEXT}；银行名单在前端常量",
    "note.internal-checks": "多条表内勾稽在 d1DisclosureConsistency.ts，后端未移植",
    "note.soe-portfolio-aging": "账龄段明细行按段名对应只在页面（buildD1SoeAgingRows）；小计与合计已由后端记录",
}

#: 元数据 id → 勾稽标识（R6 / C6）；值是 ``d1_disclosure_extract.CHECK_*`` 常量的字面量（本模块只依赖标准库，
#: 守卫断言两边相等）。``d1.provision_gap`` 对 ``d1-1.bad-debt-vs-d1-4``：两侧都是「审定表坏账准备合计 vs D1-4
#: 全部行合计」、同一减法方向；``d1-4.note-type-check`` 是 D1-4 表内「按票据种类小计 vs 本表小计」，不含审定表的
#: 人工覆盖，口径不同。``d1.prior_adjustment_not_rolled`` 没有对应元数据条目，不登记。
CHECK_BINDINGS: dict[str, str] = {
    "d1-1.bad-debt-vs-d1-4": "d1.provision_gap",
    "d1-16.writeoff-diff": "d1.writeoff_d14_vs_d16",
    # spec formula-center-generalization-and-coverage C9 的 C 类（warn=False；diff 与元数据公式同向，左 − 右）
    "d1-1.gross-vs-d1-2": "d1.gross_vs_d1_2",
    "d1-1.tb-check-current": "d1.tb_check_current",
    "d1-1.tb-check-prior": "d1.tb_check_prior",
    "d1-4.note-type-check": "d1.note_type_vs_subtotal",
    "d1-4.ecl-difference": "d1.ecl_vs_d1_4",  # D1-4 页与 D1-15 页同一减法（ECL 应计提 − D1-4 期末审定）
    "d1-15.ecl-vs-d1-4": "d1.ecl_vs_d1_4",
    "d1-13.exceeds-tolerance": "d1.sampling_exceeds_tolerance",
    "d1-16.reversal-diff": "d1.reversal_vs_d1_4",
    "d1-16.writeoff-exceeds-provision": "d1.writeoff_vs_provision",
    # 2026-12-15：明细 / 检查表勾稽（字面量 = ``d1_extra_checks.CHECK_*``，守卫断言两边相等）
    "d1-3.vs-d1-2": "d1.customer_vs_category",
    "d1-10.count-difference": "d1.inventory_vs_book",
    "d1-11.vs-adjudication": "d1.related_party_vs_adjudication",
    "d1-12.vs-memo": "d1.pledge_vs_memo",
    "d1-15.provision-vs-d1-4": "d1.ecl_actual_vs_d1_4",
    "d1-16.reversal-exceeds-provision": "d1.reversal_exceeds_provision",
    # 2026-12-16：备查簿核对 / 未到期背书贴现终止确认 / ECL 超重要性
    "d1-7.memo-vs-ledger": "d1.memo_vs_ledger",
    "d1-7.unexpired-vs-derecognized": "d1.unexpired_vs_derecognition",
    "d1-15.exceeds-materiality": "d1.exceeds_materiality",
}

#: D1 登记（``formula_subjects.SUBJECTS["D1"].bindings`` 指向这里）
SUBJECT_BINDINGS = SubjectBindings(BINDINGS, CHECK_BINDINGS, REALTIME)


def label_ref(item: str, field: str, *, bindings: Iterable[Binding] | None = None,
              ) -> tuple[str, int | None] | None:
    """来源标签反查：``(条目, 字段)`` → ``(元数据 id, 段号)``；只看 ``labels_source`` 条目，没登记返回 None。

    ``bindings`` 缺省用 D1 登记（``subject="D1"``）；传入时对给定表现建索引（性质测试用）。
    """
    if bindings is None:
        return _fvb.label_ref(SUBJECT, item, field)
    return build_indexes(bindings)[0].get((item, field))


def bindings_for(meta_id: str, *, bindings: Iterable[Binding] | None = None) -> tuple[Binding, ...]:
    """一条元数据登记的全部值绑定（按登记顺序）；没登记返回空元组。``bindings`` 同 :func:`label_ref`。"""
    if bindings is None:
        return _fvb.bindings_for(SUBJECT, meta_id)
    return build_indexes(bindings)[1].get(meta_id, ())


def value_shape(meta_id: str) -> ValueShape:
    """含逐行绑定 → rows；恰好一条非逐行 → single；≥2 条非逐行 → parts；没登记 → none。"""
    return _fvb.value_shape(SUBJECT, meta_id)
