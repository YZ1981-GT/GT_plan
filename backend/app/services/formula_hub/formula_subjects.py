"""公式中心科目（Subject）登记（spec formula-center-generalization-and-coverage C1，R2.1 / R4.1 / R5.1）。

每个接入公式元数据机制的科目登记一项 :class:`SubjectSpec`，各层实现用「模块路径:属性名」字符串登记、用时经
:func:`resolve` 懒加载：``formula_push.rules`` 与 ``checklist_*`` 都会 import 本模块，不能在 import 时拉起实例服务。

本模块只依赖标准库与同包纯标准库模块 :mod:`formula_meta`（守卫 ``test_formula_subjects_registry`` 用 ast 断言）。
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from app.services.formula_hub import formula_meta

_HUB = "app.services.formula_hub"


@dataclass(frozen=True)
class SubjectSpec:
    #: 科目代号（= 底稿编码 = 元数据文件名去扩展名的大写）
    code: str
    #: 页签名 → 本科目子表编码
    sheet_resolver: str
    #: 与另一张表共用条目的表映射（无共用登记填 ``""``）
    shared_sheets: str = ""
    #: 展开插件（``@expand`` 名 → 插件）
    expand_plugins: tuple[str, ...] = ()
    #: 读 checklist 后算插件所需事实；None = 不读 checklist
    facts_loader: str | None = None
    #: 本科目值绑定（``formula_value_bindings.SubjectBindings``）
    bindings: str = ""
    #: 勾稽产出 ``subject_checks(entries, tb_rows)``；None = 本科目无勾稽
    check_producer: str | None = None
    #: 本科目值来源条目前缀（来源标签按前缀找科目；守卫用来查跨科目撞键）
    item_prefixes: tuple[str, ...] = ()
    #: 在公式中心单独成节点的非编码表（不归审定表 ``{code}-1``）；全册顺序排在编码表之后、其余非编码表之前，
    #: 之间按本元组顺序。这些是页面自带页签、不在底稿页签清册里 ⇒ 实例清单视为始终可见（不按清册过滤）
    own_node_sheets: tuple[str, ...] = ()


#: D2「截止测试」页签单独成节点（用户 2026-12-14 决定）；它是宿主自带的 HTML 页签、不在底稿页签清册里，
#: 实例清单不按清册过滤这类表（``formula_instance._canonical_sheets``）
D2_OWN_NODE_SHEETS: tuple[str, ...] = ("截止测试",)


SUBJECTS: dict[str, SubjectSpec] = {
    "D1": SubjectSpec(
        code="D1",
        sheet_resolver=f"{_HUB}.d1_formula_instance:resolve_d1_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d1:D1_SHARED_SHEETS",
        expand_plugins=(f"{_HUB}.d1_formula_instance:NOTE_TYPE_PLUGIN", f"{_HUB}.d1_formula_instance:AGING_PLUGIN"),
        facts_loader=f"{_HUB}.d1_formula_instance:facts_loader",
        bindings=f"{_HUB}.d1_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d1_disclosure_extract:subject_checks",
        item_prefixes=("D1-",),
    ),
    # spec formula-center-generalization-and-coverage 任务 15.1：D2 无展开维度、不读 checklist
    "D2": SubjectSpec(
        code="D2",
        sheet_resolver=f"{_HUB}.d2_formula_instance:resolve_d2_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D2_SHARED_SHEETS",
        bindings=f"{_HUB}.d2_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d2_extra_checks:subject_checks",
        item_prefixes=("D2-",),
        own_node_sheets=D2_OWN_NODE_SHEETS,
    ),
    # spec d3-value-coverage-and-crosscheck 任务 3：D3 已登记账龄↔试算表结构化勾稽（方向 a，两侧同源已核实）；
    # 无展开维度、不读 checklist
    "D3": SubjectSpec(
        code="D3",
        sheet_resolver=f"{_HUB}.d3_formula_instance:resolve_d3_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D3_SHARED_SHEETS",
        bindings=f"{_HUB}.d3_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d3_aging_tb_check:subject_checks",
        item_prefixes=("D3-",),
    ),
    # spec formula-center-subject-rollout 批 1：D6/D7 无展开维度、不读 checklist；
    # D4 / D5 的勾稽产出见 spec d4-formula-second-tier / P1a（d4_extra_checks / d5_extra_checks）；
    # D6 勾稽产出见 spec d6-value-coverage-and-crosscheck R1（d6_extra_checks）
    "D4": SubjectSpec(
        code="D4",
        sheet_resolver=f"{_HUB}.d4_formula_instance:resolve_d4_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D4_SHARED_SHEETS",
        bindings=f"{_HUB}.d4_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d4_extra_checks:subject_checks",
        item_prefixes=("D4-",),
    ),
    "D5": SubjectSpec(
        code="D5",
        sheet_resolver=f"{_HUB}.d5_formula_instance:resolve_d5_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D5_SHARED_SHEETS",
        bindings=f"{_HUB}.d5_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d5_extra_checks:subject_checks",
        item_prefixes=("D5-",),
    ),
    # spec d6-value-coverage-and-crosscheck R1：D6 已登记六条结构化勾稽（d6_extra_checks，warn=False 留痕级）；
    # D7 无勾稽产出（后端没有与页面同口径的核对结果）
    "D6": SubjectSpec(
        code="D6",
        sheet_resolver=f"{_HUB}.d6_formula_instance:resolve_d6_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D6_SHARED_SHEETS",
        bindings=f"{_HUB}.d6_value_bindings:SUBJECT_BINDINGS",
        check_producer=f"{_HUB}.d6_extra_checks:subject_checks",
        item_prefixes=("D6-",),
    ),
    "D7": SubjectSpec(
        code="D7",
        sheet_resolver=f"{_HUB}.d7_formula_instance:resolve_d7_sheet_code",
        shared_sheets="app.routers.wp_surfaced_d:D7_SHARED_SHEETS",
        bindings=f"{_HUB}.d7_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("D7-",),
    ),
    # spec formula-center-subject-rollout 批 2：E1 / F1~F5 无展开维度、不读 checklist、无勾稽产出。
    # E1 另有运行时动态条目（TB 核对 / 四表叶子取数）与 F2 灰度动态条目，接线保留在
    # wp_formula._build_surfaced_formulas（META_SUBJECTS 分支追加，不整段短路）。
    "E1": SubjectSpec(
        code="E1",
        sheet_resolver=f"{_HUB}.e1_formula_instance:resolve_e1_sheet_code",
        bindings=f"{_HUB}.e1_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("E1-",),
    ),
    "F1": SubjectSpec(
        code="F1",
        sheet_resolver=f"{_HUB}.f1_formula_instance:resolve_f1_sheet_code",
        bindings=f"{_HUB}.f1_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("F1-",),
    ),
    # F2 元数据无附注条目、旧目录的 F2-4/6/8/9→F2-3 等共用映射在元数据里没有对应表 ⇒ 无 shared 登记
    "F2": SubjectSpec(
        code="F2",
        sheet_resolver=f"{_HUB}.f2_formula_instance:resolve_f2_sheet_code",
        bindings=f"{_HUB}.f2_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("F2-",),
    ),
    "F3": SubjectSpec(
        code="F3",
        sheet_resolver=f"{_HUB}.f3_formula_instance:resolve_f3_sheet_code",
        shared_sheets="app.routers.wp_surfaced_f:F3_SHARED_SHEETS",
        bindings=f"{_HUB}.f3_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("F3-",),
    ),
    # F4 两版附注计算不同（上市按性质、国企按账龄），各有条目、不共用
    "F4": SubjectSpec(
        code="F4",
        sheet_resolver=f"{_HUB}.f4_formula_instance:resolve_f4_sheet_code",
        bindings=f"{_HUB}.f4_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("F4-",),
    ),
    # F5 没有附注页签
    "F5": SubjectSpec(
        code="F5",
        sheet_resolver=f"{_HUB}.f5_formula_instance:resolve_f5_sheet_code",
        bindings=f"{_HUB}.f5_value_bindings:SUBJECT_BINDINGS",
        item_prefixes=("F5-",),
    ),
}

#: 读元数据生成物的科目
META_SUBJECTS = frozenset(SUBJECTS)


def meta_path(code: str) -> Path:
    """科目元数据生成物路径（委托 :func:`formula_meta.meta_path`）。"""
    return formula_meta.meta_path(code)


@lru_cache(maxsize=None)
def resolve(dotted: str) -> Any:
    """``"模块路径:属性名"`` → 对象；路径写错抛 ``ImportError`` / ``AttributeError`` / ``ValueError``。"""
    module, sep, attr = dotted.partition(":")
    if not sep or not module or not attr:
        raise ValueError(f"登记路径须为「模块路径:属性名」：{dotted!r}")
    return getattr(importlib.import_module(module), attr)


def subject_for_item(item: str) -> str | None:
    """值来源条目 → 科目代号（按 ``item_prefixes`` 最长前缀匹配）；都不匹配返回 None。"""
    best: tuple[int, str] | None = None
    for code, spec in SUBJECTS.items():
        for prefix in spec.item_prefixes:
            if item.startswith(prefix) and (best is None or len(prefix) > best[0]):
                best = (len(prefix), code)
    return best[1] if best else None
