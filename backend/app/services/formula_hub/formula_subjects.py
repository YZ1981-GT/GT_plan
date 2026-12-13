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
    #: 与另一张表共用条目的表映射
    shared_sheets: str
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
