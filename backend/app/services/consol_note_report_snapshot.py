"""合并附注重汇总：报表行值的「一次算好、按章节复用」快照。

spec ``consol-note-reaggregate-perf`` P0-2。

## 为什么需要

``note_cell_values``（``consol_note_formula_service``）原先每个章节都把
``[*report_rows, *note_rows(formulas)]`` 送一遍 ``node_report``（5 个度量）+
每个子节点一遍 ``report_values`` ⇒ **每章节 9 遍全量报表行**。

实测（``【测试】公式同步集团有限公司_2025`` / 422 章节 / 260 报表行 / 5 节点树）：

| 指标 | 实测 |
| --- | --- |
| ``report_values`` 调用 | 225 |
| 总行实例 | 58,765 |
| 不同 ``row_code`` | 281 |
| 平均重复度 | **209×** |
| ``node_report`` 的 measures 指纹 | **唯一 1 种**（45 次调用完全相同） |

``self.view.rows`` 与 ``self.measures[node_key]`` 在 ``_Run`` 生命周期内恒定
⇒ **报表行的值与章节无关**，可以只算一次。

## 本模块的边界

只负责**报表行**（``report_rows``）；附注行由调用方传进 ``note_cell_values``。
两者都经 :class:`~app.services.consol_report_values._Pass` 求值，附注行用
:func:`~app.services.consol_report_values.report_values` 的 ``seed`` 参数拿到报表行值
（``REPORT('BS-002')`` 取数的等价来源）。

🔴 **依赖顺序不变**：报表行先算完 ⇒ 其 ``row_code`` 进 ``done`` ⇒ 附注行求值时
``REPORT()`` 可解析。反序会让所有 ``REPORT()`` 报「引用的行不存在或尚未计算」。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping, Sequence

from app.services.consol_report_values import (
    MEASURES,
    ReportRow,
    RowValue,
    node_report,
    report_values,
)


@dataclass
class HoistedReportValues:
    """报表行 + 子节点的求值结果（一次运行一份，跨章节复用）。

    ``by_measure``：``{度量: {row_code: RowValue}}``（``node_report`` 的返回形态）。
    ``per_child``：``{子节点 key: {row_code: RowValue}}``（``require_linear=True``）。
    """

    by_measure: dict[str, dict[str, RowValue]] = field(default_factory=dict)
    per_child: dict[str, dict[str, RowValue]] = field(default_factory=dict)

    # ── 供 note_cell_values 用：把报表行值转成附注行求值的种子 ──

    def seed_for(self, measure: str) -> dict[str, Any]:
        """某度量下「有金额的报表行」⇒ ``{row_code: Decimal}``，作为附注行求值的 seed。

        只取 ``amount is not None`` 的行：留空的行不能当 0 喂给 ``REPORT()``，
        否则会把「缺数」静默算成 0（既有语义：留空行报「引用的行 … 留空」）。
        留空行由 :meth:`blank_for` 单独提供 —— 两者**必须都传**，否则「留空」会被误报成「不存在」。
        """
        out: dict[str, Any] = {}
        for code, value in (self.by_measure.get(measure) or {}).items():
            if value is not None and value.amount is not None:
                out[code] = value.amount
        return out

    def blank_for(self, measure: str) -> set[str]:
        """某度量下「算过但留空」的报表行码 ⇒ 让 ``REPORT()`` 报「留空」而非「不存在」。"""
        return {
            code for code, value in (self.by_measure.get(measure) or {}).items()
            if value is None or value.amount is None
        }

    def merged(self, measure: str, note_values: Mapping[str, RowValue]) -> dict[str, RowValue]:
        """报表行值 + 本批附注行值 ⇒ 与「一次性全量求值」同形态的 ``{row_code: RowValue}``。"""
        out = dict(self.by_measure.get(measure) or {})
        out.update(note_values)
        return out

    def child_amount(self, child_key: str, code: str) -> Any:
        """某子节点在某行上的金额（附注单元格的 ``children`` 字段取值）。"""
        return (self.per_child.get(child_key) or {}).get(code)

    def child_seed(self, child_key: str) -> dict[str, Any]:
        """某子节点的报表行值 ⇒ ``{row_code: Decimal}``（附注行求子节点度量时的 seed）。"""
        out: dict[str, Any] = {}
        for code, value in (self.per_child.get(child_key) or {}).items():
            if value is not None and value.amount is not None:
                out[code] = value.amount
        return out

    def child_blank(self, child_key: str) -> set[str]:
        """某子节点下「算过但留空」的报表行码。"""
        return {
            code for code, value in (self.per_child.get(child_key) or {}).items()
            if value is None or value.amount is None
        }


async def build_hoisted(
    report_rows: Sequence[ReportRow],
    measures: Mapping[str, Mapping[str, Any]],
    *,
    children: Sequence[tuple[str, Mapping[str, Any]]] = (),
    categories: Mapping[str, Any] | None = None,
) -> HoistedReportValues:
    """对**报表行**跑 5 个度量 + 每个子节点一遍，共 ``len(MEASURES) + len(children)`` 次。

    ``measures``：``{度量: {科目: Decimal}}``（``node_measures`` 的节点度量）。
    ``children``：``(子节点 key, 该子节点的合并数度量)`` —— **必须传各自的科目金额**，
    不能统一用本节点的；子节点的行值与原路径一样按它自己的金额取数（实测踩过：统一用主表
    金额会让附注行的 ``children`` 列变成主表值）。子节点按 ``require_linear=True`` 求值。
    """
    rows = list(report_rows)
    snap = HoistedReportValues()
    snap.by_measure = await node_report(rows, measures, categories=categories)
    for key, values in children:
        snap.per_child[key] = await report_values(
            rows, values, categories=categories, require_linear=True,
        )
    return snap


__all__ = ["HoistedReportValues", "build_hoisted", "MEASURES"]

async def hoist_for_node(
    cached: HoistedReportValues | None,
    view: Any,
    measures: Mapping[str, Mapping[str, Any]],
    node_key: str,
    children: Sequence[tuple[str, Any]] = (),
) -> HoistedReportValues | None:
    """惰性构造 + 复用：``cached`` 已存在直接返回，否则按本节点度量算一次。

    ``view`` 为 ``None``（装载失败）时返回 ``None`` —— 调用方走原路径报错，不静默。
    纯计算：**不读库、不碰底稿披露表**（requirements §5.3）。
    """
    if cached is not None:
        return cached
    if view is None:
        return None
    return await build_hoisted(
        view.rows,
        measures.get(node_key) or {},
        children=children,
        categories=view.basis.categories,
    )
