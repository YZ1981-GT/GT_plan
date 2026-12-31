"""设计形态 B 前缀守卫（spec b60-bulk-package-b-cycle）。

清单见 ``tests/_ie_prefix_shape_b.py``。判据与 ``test_ie_prefix_reachability`` 同源：运行期路由表，
不 grep 源码。
"""

from __future__ import annotations

from tests._ie_prefix_shape_b import SHAPE_B_BASELINE, SHAPE_B_BY_DESIGN_PREFIXES
from tests.test_ie_prefix_reachability import (  # noqa: F401  real_paths 是 fixture，需在本模块命名空间
    _ACTIONS,
    NON_PATH_FORM_PREFIXES,
    _registry_prefixes,
    real_paths,
)


def test_shape_b_list_within_baseline() -> None:
    """新增设计形态 B 前缀须有 spec 裁定（先在 ``SHAPE_B_BASELINE`` 登记依据）。"""
    added = sorted(SHAPE_B_BY_DESIGN_PREFIXES - SHAPE_B_BASELINE)
    assert not added, f"设计形态 B 前缀新增了 {added} ⇒ 须有 spec 裁定该前缀只走形态 B，并登记依据"
    assert SHAPE_B_BY_DESIGN_PREFIXES <= NON_PATH_FORM_PREFIXES, (
        "设计形态 B 前缀必须并进 NON_PATH_FORM_PREFIXES（否则不受「禁挂 dropdown」守卫约束）"
    )


def test_shape_b_prefixes_in_registry_with_shape_b_endpoints(real_paths: set[str]) -> None:  # noqa: F811
    """清单里的前缀必须确实在前端 registry 里，且三态 ``/api/{prefix}/{wp_id}/{三态}`` 齐全、无形态 A。

    比 ``test_non_path_prefixes_have_alternative_endpoints`` 严：那条只认 ``/api/{prefix}/`` 开头且含动作名。
    """
    registry = set(_registry_prefixes())
    for prefix in sorted(SHAPE_B_BY_DESIGN_PREFIXES):
        assert prefix in registry, f"{prefix} 登记为设计形态 B，但前端 registry 里没有它 ⇒ 清单 stale，应移除"
        missing = [a for a in _ACTIONS if f"/api/{prefix}/{{wp_id}}/{a}" not in real_paths]
        assert not missing, f"{prefix} 的形态 B 端点缺 {missing}"
        shape_a = [a for a in _ACTIONS if f"/api/workpapers/{{wp_id}}/{prefix}/{a}" in real_paths]
        assert not shape_a, f"{prefix} 已有形态 A 端点 {shape_a} ⇒ 不再是设计形态 B，应移出清单并允许挂 dropdown"
