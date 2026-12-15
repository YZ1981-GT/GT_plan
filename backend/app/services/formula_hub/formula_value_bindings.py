"""公式中心通用值绑定（spec formula-center-generalization-and-coverage C4，R3.1 / R3.2 / R3.4）。

每个科目在自己的模块登记 ``SubjectBindings``（「元数据 id ↔ 值来源键」唯一登记），经 :mod:`formula_subjects`
懒加载；本模块提供绑定类型与两个视图：``(条目, 字段)`` → ``(元数据 id, 段号)``（来源标签反查）与
元数据 id → 绑定（公式中心取值）。

值来源键 = ``wp:{wp_id}:{item}:{row}:{field}``。``row`` 四种：``"_aggregate"``（聚合器单值）、含 ``"{k}"`` 的模板
（``{k}`` = 实例键）、``"*"``（逐行，任意 row）、``"{前缀}*"``（逐行，只匹配以该前缀开头的 row，如 ``"net-*"``）。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_subjects`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from typing import Literal

from app.services.formula_hub import formula_subjects

AGGREGATE_ROW = "_aggregate"
EACH_ROW = "*"

ValueShape = Literal["single", "parts", "rows", "none"]


@dataclass(frozen=True)
class Binding:
    meta_id: str
    #: checklist 条目
    item: str
    #: ``"_aggregate"`` | 含 ``"{k}"`` 的模板 | ``"*"`` / ``"{前缀}*"``（逐行）
    row: str
    #: 原样保存，不做大小写归一（D1-adj-rows 用 ``current-unadj``）
    field: str
    #: 元数据 ``name`` 按「 / 」拆分的段号（一条元数据并列登记两个值时用）
    part: int | None = None
    #: 多段显示名覆盖（如 d1-13 三个例外率共用一个 name）
    label: str | None = None
    #: False：来源标签由写入方自拼（如 D1-adj-rows），不参与 :func:`label_ref`
    labels_source: bool = True
    #: 值的显示单位：None = 金额（默认）；``"ratio"`` = 比率（前端显示百分比）；``"bool"`` = 1/0 判定（前端显示是 / 否）；
    #: ``"count"`` = 笔数（前端按整数千分位显示，不带小数）
    unit: str | None = None


#: :attr:`Binding.unit` 的合法取值（守卫断言登记只用这些）
UNITS = frozenset({"ratio", "bool", "count"})


@dataclass(frozen=True)
class SubjectBindings:
    bindings: tuple[Binding, ...]
    #: 元数据 id → 勾稽标识
    check_bindings: Mapping[str, str] = field(default_factory=dict)
    #: 元数据 id → 后端不出值的理由（各科目 ``REALTIME``）；公式中心对没有值的条目据此说明原因
    realtime: Mapping[str, str] = field(default_factory=dict)


LabelIndex = dict[tuple[str, str], tuple[str, int | None]]
MetaIndex = dict[str, tuple[Binding, ...]]


def is_each_row(row: str) -> bool:
    """逐行形状：``"*"`` 或 ``"{前缀}*"``（不含 ``{k}`` 模板）。"""
    return row.endswith(EACH_ROW) and "{k}" not in row


def row_prefix(row: str) -> str:
    """逐行绑定匹配的 row 前缀（``"*"`` → ``""``，``"net-*"`` → ``"net-"``）。"""
    return row[: -len(EACH_ROW)]


def row_matches(pattern: str, row: str) -> bool:
    """逐行 pattern 是否匹配某个 row（聚合行 ``_aggregate`` 不算逐行）。"""
    return is_each_row(pattern) and row != AGGREGATE_ROW and bool(row) and row.startswith(row_prefix(pattern))


def build_indexes(bindings: Iterable[Binding]) -> tuple[LabelIndex, MetaIndex]:
    """由绑定表构建两个视图：``(条目, 字段)`` → ``(元数据 id, 段号)``（只收 ``labels_source``）与 元数据 id → 绑定。"""
    label_index: LabelIndex = {}
    by_meta: MetaIndex = {}
    for b in bindings:
        if b.labels_source:
            label_index[(b.item, b.field)] = (b.meta_id, b.part)
        by_meta[b.meta_id] = (*by_meta.get(b.meta_id, ()), b)
    return label_index, by_meta


#: 科目代号 → (登记对象, 两个视图)；登记对象换了（测试替换）就重建
_INDEX_CACHE: dict[str, tuple[SubjectBindings, LabelIndex, MetaIndex]] = {}


def subject_bindings(subject: str) -> SubjectBindings:
    """科目的值绑定登记；科目未登记或没登记绑定 ⇒ 空登记。"""
    spec = formula_subjects.SUBJECTS.get(subject)
    if spec is None or not spec.bindings:
        return SubjectBindings(())
    return formula_subjects.resolve(spec.bindings)


def _indexes(subject: str) -> tuple[LabelIndex, MetaIndex]:
    sb = subject_bindings(subject)
    hit = _INDEX_CACHE.get(subject)
    if hit is None or hit[0] is not sb:
        hit = (sb, *build_indexes(sb.bindings))
        _INDEX_CACHE[subject] = hit
    return hit[1], hit[2]


def label_ref(subject: str, item: str, field: str) -> tuple[str, int | None] | None:
    """来源标签反查：``(条目, 字段)`` → ``(元数据 id, 段号)``；只看 ``labels_source`` 条目，没登记返回 None。"""
    return _indexes(subject)[0].get((item, field))


def bindings_for(subject: str, meta_id: str) -> tuple[Binding, ...]:
    """一条元数据登记的全部值绑定（按登记顺序）；没登记返回空元组。"""
    return _indexes(subject)[1].get(meta_id, ())


def shape_of(bindings: tuple[Binding, ...]) -> ValueShape:
    """含逐行绑定 → rows；恰好一条非逐行 → single；≥2 条非逐行 → parts；没登记 → none。"""
    if not bindings:
        return "none"
    if any(is_each_row(b.row) for b in bindings):
        return "rows"
    return "single" if len(bindings) == 1 else "parts"


def value_shape(subject: str, meta_id: str) -> ValueShape:
    return shape_of(bindings_for(subject, meta_id))


def check_bindings(subject: str) -> Mapping[str, str]:
    return subject_bindings(subject).check_bindings


def realtime_reason(subject: str, meta_id: str) -> str | None:
    """后端不出值的理由（科目 ``REALTIME`` 登记）；没登记返回 None。"""
    return subject_bindings(subject).realtime.get(meta_id)


def row_pattern_matches(pattern: str, row: str) -> bool:
    """绑定的 row 形状是否匹配值来源键里的 row：``"_aggregate"`` 精确相等；``{k}`` 模板要求 ``{k}`` 处非空；
    ``"*"`` / ``"{前缀}*"`` 同 :func:`row_matches`。"""
    head, sep, tail = pattern.partition("{k}")
    if sep:
        return len(row) > len(head) + len(tail) and row.startswith(head) and row.endswith(tail)
    if is_each_row(pattern):
        return row_matches(pattern, row)
    return pattern == row


def split_wp_value_key(key: str) -> tuple[str, str, str] | None:
    """``wp:{wp_id}:{item}:{row}:{field}`` → ``(item, row, field)``；不是这个形状（如只到条目）返回 None。"""
    parts = key.split(":")
    if len(parts) < 5 or parts[0] != "wp":
        return None
    return parts[2], ":".join(parts[3:-1]), parts[-1]


#: 科目代号 → (登记对象, ``(条目, 字段)`` → 绑定)；登记对象换了（测试替换）就重建
_UNIT_CACHE: dict[str, tuple[SubjectBindings, dict[tuple[str, str], tuple[Binding, ...]]]] = {}


def unit_for_value_key(key: str) -> str | None:
    """值来源键 → 显示单位（:attr:`Binding.unit`）：条目按 ``item_prefixes`` 找科目，再按 ``(条目, 字段)`` 与 row
    形状找绑定（按登记顺序取第一条匹配）；没绑定 / 金额 / 键形状不对都返回 None。"""
    parsed = split_wp_value_key(key)
    if parsed is None:
        return None
    item, row, fld = parsed
    subject = formula_subjects.subject_for_item(item)
    if subject is None:
        return None
    sb = subject_bindings(subject)
    hit = _UNIT_CACHE.get(subject)
    if hit is None or hit[0] is not sb:
        by_pair: dict[tuple[str, str], tuple[Binding, ...]] = {}
        for b in sb.bindings:
            by_pair[(b.item, b.field)] = (*by_pair.get((b.item, b.field), ()), b)
        hit = (sb, by_pair)
        _UNIT_CACHE[subject] = hit
    for b in hit[1].get((item, fld), ()):
        if row_pattern_matches(b.row, row):
            return b.unit
    return None


def cross_subject_collisions(subjects_bindings: Mapping[str, Iterable[Binding]],
                             ) -> list[tuple[str, str, tuple[str, ...]]]:
    """不同科目登记了相同 ``(条目, 字段)`` 的全部交集项：``[(条目, 字段, (科目…))]``（按条目、字段排序）。"""
    owners: dict[tuple[str, str], set[str]] = {}
    for subject, bindings in subjects_bindings.items():
        for b in bindings:
            owners.setdefault((b.item, b.field), set()).add(subject)
    return sorted((item, fld, tuple(sorted(subs))) for (item, fld), subs in owners.items() if len(subs) > 1)
