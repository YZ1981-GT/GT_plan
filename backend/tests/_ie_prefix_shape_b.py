"""设计上只走形态 B 的导入导出前缀（spec b60-bulk-package-b-cycle）。

形态 B = ``/api/{prefix}/{wp_id}/{export-template|export-data|import-data}``，没有形态 A
（``/api/workpapers/{wp_id}/{prefix}/*``）。前端导入导出 registry 由 catalog 派生，catalog 一登记
这类前缀，registry 就会带上它，而 ``CycleImportExportDropdown`` 只会拼形态 A ⇒ 挂上必 404。

这不是「路径形态没注册」的缺陷（那类是 ``test_ie_prefix_reachability`` 的 h5 / n4，只许缩小），
是 spec 定的路由形态，故单列：并进 ``NON_PATH_FORM_PREFIXES``（``.vue`` 挂载点扫描同样禁止挂 dropdown），
但不计入 h5 / n4 的上限。前端镜像 ``ieWiringIntegrity.spec.ts`` 只比 h5 / n4：该文件 1859 行已超前端
1500 行门且不在白名单，碰一行就被 pre-commit 拦下。新增须有 spec 裁定，并在 ``SHAPE_B_BASELINE`` 登记依据。

- ``b60-hour-budget``：spec b60-hour-budget-excel-roundtrip 定的路由；B60-1 进 catalog 供批量包使用，
  前端入口是 ``b60/useB601HourBudgetIo.ts``。
"""

from __future__ import annotations

SHAPE_B_BY_DESIGN_PREFIXES: frozenset[str] = frozenset({"b60-hour-budget"})

#: 只许按 spec 裁定扩充（每个前缀都要在上面的模块说明里写依据）
SHAPE_B_BASELINE: frozenset[str] = frozenset({"b60-hour-budget"})
