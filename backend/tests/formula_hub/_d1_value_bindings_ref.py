# 参考副本：原样取自基准提交 3dabfe846 的 backend/app/services/formula_hub/d1_value_bindings.py
# （git show 3dabfe846:backend/app/services/formula_hub/d1_value_bindings.py，改动前实现）。只用于 test_d1_instance_equivalence_properties.py 的
# Property 3 对照，不得被生产代码引用、不得随实现同步修改；除本段注释外与该提交逐字节一致。
# 原文 sha256 = 04436cec7e5410d519556f9d32d1bc4822dd3db0612b7a5476cd4668384f4346
# ---- 以下为原文 ----
"""D1 应收票据：「公式元数据 id ↔ 值来源键」的唯一登记（spec d1-formula-center-value-and-binding-closure R3 / C3）。

两个消费方都从这里派生，不再各写一份：

* 检查表来源标签（``checklist_aggregates._field_label``）用 :func:`label_ref` 反查 ``(条目, 字段)`` → 元数据 id 与段号，
  标签里的项目名取元数据 ``name``；
* 公式中心实例清单（``d1_formula_instance._value_key``）用 :func:`bindings_for` / :func:`value_shape` 取当前值的键。

值来源键 = ``wp:{wp_id}:{item}:{row}:{field}``。``row`` 三种：``"_aggregate"``（聚合器单值）、含 ``"{k}"`` 的模板
（``{k}`` = 实例键，即票据种类 slug）、``"*"``（逐行，每行一个值）。登记以共享库已有键为准（任务 4.1 对
``wp:449c1fc8…`` 下全部 ``item:row:field`` 逐条核对，见 ``tmp_d1_value_binding/keys.txt``）。

行内录入原值（不是计算结果）不进这里，保留字段名的理由登记在守卫 ``test_d1_formula_text_single_source.LABEL_FIELDS_KEPT``。
本模块只依赖标准库（守卫用 ast 断言）。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Literal

#: 审定表持久行条目（守卫断言 == ``linkage_d1.ADJ_ROWS_KEY``；这里不 import 以保持只依赖标准库）
ADJ_ROWS_KEY = "D1-adj-rows"

AGGREGATE_ROW = "_aggregate"
EACH_ROW = "*"

ValueShape = Literal["single", "parts", "rows", "none"]


@dataclass(frozen=True)
class Binding:
    meta_id: str
    #: checklist 条目
    item: str
    #: ``"_aggregate"`` | 含 ``"{k}"`` 的模板 | ``"*"``（逐行）
    row: str
    #: 原样保存，不做大小写归一（D1-adj-rows 用 ``current-unadj``）
    field: str
    #: 元数据 ``name`` 按「 / 」拆分的段号（一条元数据并列登记两个值时用）
    part: int | None = None
    #: 多段显示名覆盖（如 d1-13 三个例外率共用一个 name）
    label: str | None = None
    #: False：来源标签由 ``d1_value_sources`` 自拼（D1-adj-rows），不参与 :func:`label_ref`
    labels_source: bool = True
    #: 值的显示单位：None = 金额（默认）；``"ratio"`` = 比率（前端显示百分比）；``"bool"`` = 1/0 判定（前端显示是 / 否）
    unit: str | None = None


#: :attr:`Binding.unit` 的合法取值（守卫断言登记只用这些）
UNITS = frozenset({"ratio", "bool"})


def _rows(meta_id: str, items: tuple[str, ...], field: str) -> tuple[Binding, ...]:
    return tuple(Binding(meta_id, item, EACH_ROW, field) for item in items)


_ECL_ITEMS = ("D1-ecl-individual-rows", "D1-ecl-portfolio-rows")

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
)

#: 元数据 id → 勾稽标识（R6 / C6）；值是 ``d1_disclosure_extract.CHECK_*`` 常量的字面量（本模块只依赖标准库，
#: 守卫断言两边相等）。``d1.provision_gap`` 对 ``d1-1.bad-debt-vs-d1-4``：两侧都是「审定表坏账准备合计 vs D1-4
#: 全部行合计」、同一减法方向；``d1-4.note-type-check`` 是 D1-4 表内「按票据种类小计 vs 本表小计」，不含审定表的
#: 人工覆盖，口径不同。``d1.prior_adjustment_not_rolled`` 没有对应元数据条目，不登记。
CHECK_BINDINGS: dict[str, str] = {
    "d1-1.bad-debt-vs-d1-4": "d1.provision_gap",
    "d1-16.writeoff-diff": "d1.writeoff_d14_vs_d16",
}

LabelIndex = dict[tuple[str, str], tuple[str, int | None]]
MetaIndex = dict[str, tuple[Binding, ...]]


def build_indexes(bindings: Iterable[Binding]) -> tuple[LabelIndex, MetaIndex]:
    """由绑定表构建两个视图：``(条目, 字段)`` → ``(元数据 id, 段号)``（只收 ``labels_source``）与 元数据 id → 绑定。"""
    label_index: LabelIndex = {}
    by_meta: MetaIndex = {}
    for b in bindings:
        if b.labels_source:
            label_index[(b.item, b.field)] = (b.meta_id, b.part)
        by_meta[b.meta_id] = (*by_meta.get(b.meta_id, ()), b)
    return label_index, by_meta


_LABEL_INDEX, _BY_META = build_indexes(BINDINGS)


def label_ref(item: str, field: str, *, bindings: Iterable[Binding] | None = None,
              ) -> tuple[str, int | None] | None:
    """来源标签反查：``(条目, 字段)`` → ``(元数据 id, 段号)``；只看 ``labels_source`` 条目，没登记返回 None。

    ``bindings`` 缺省用模块级 :data:`BINDINGS`；传入时对给定表现建索引（性质测试用）。
    """
    index = _LABEL_INDEX if bindings is None else build_indexes(bindings)[0]
    return index.get((item, field))


def bindings_for(meta_id: str, *, bindings: Iterable[Binding] | None = None) -> tuple[Binding, ...]:
    """一条元数据登记的全部值绑定（按登记顺序）；没登记返回空元组。``bindings`` 同 :func:`label_ref`。"""
    index = _BY_META if bindings is None else build_indexes(bindings)[1]
    return index.get(meta_id, ())


def value_shape(meta_id: str) -> ValueShape:
    """含逐行绑定 → rows；恰好一条非逐行 → single；≥2 条非逐行 → parts；没登记 → none。"""
    bindings = bindings_for(meta_id)
    if not bindings:
        return "none"
    if any(b.row == EACH_ROW for b in bindings):
        return "rows"
    return "single" if len(bindings) == 1 else "parts"
