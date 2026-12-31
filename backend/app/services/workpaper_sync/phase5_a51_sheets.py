# -*- coding: utf-8 -*-
"""A5-1 现金流量表审计 —— 受管 sheet 层声明。

spec: a-cycle-sync-foundation-and-first-canary · Task 12/13

═══ A5-1 册几何（openpyxl 逐格实测）═══

册 `A/A5-1 现金流量表审计.xlsx`（60,894 B）· 9 sheets：
  1. 表头（请先填写）          — 填写基本信息（客户名称/期间/编制人/日期）
  2. A5-1现金流量审计程序       — 程序表（21 步骤 Y/N/NA + 执行人 + 说明 + 索引号）
  3. A5-1-1…现金及现金等价物   — 审定表（R7~R14 共 8 行：五个加减项 / 余额 / 减上年余额 / 净增加额）
  4. A5-1-3…勾稽关系核对       — 4 组报表勾稽（销售收现 / 购货付现 / 职工薪酬 / 各项税金，各含明细+合计+报表数+差异）
  5. A5-1-4现金流量核查         — 核查-子公司（两卡片：取得/处置子公司 + 本年变动）
  6. A5-1-5现金流量核查         — 核查-明细（10 行差异分析 + 2 个合计行）
  7. A5-1-6其他现金流量         — 3 类收支（经营/投资/筹资，各含收到+支付）
  8. 会计提示                   — 静态指引文本（不受管）
  9. GT_Custom                  — 隐藏（不受管）

═══ store 模型 ═══

A5-1 的 HTML 侧持久化走 `checklist_responses`，每个字段是独立 `item_id`，值存 `remark`
（前端 `useA51CashflowAudit.setField` 的写法）：
  - `a51-program-step-1.conclusion` / `.executor` / `.description` / `.index_ref`
  - `a51-audit-1.unadjusted` / `.adjustment` / `.explanation` / `.remark`
  - `a51-reconcile-1-{item}.amount` / `.remark` / `.index_ref`
  - ...

这是**逐字段纯文本 item**（非行表型），每个受管字段在 Excel 里有固定格。契约只管审定表的
24 个可编辑格（item_id 就是契约的 stable_field_key），两方向的读写见伴生模块 `phase5_a51_store`。
"""
from __future__ import annotations

from typing import Any, Final, Sequence

from app.services.workpaper_sync.sheet_geometry import col_index

# ═══════════════════════════════════════════════════════════════════════════
# 冻结常量
# ═══════════════════════════════════════════════════════════════════════════

ENTRY_ID: Final[str] = "xlsx/gt-a51-cashflow-audit"
ADAPTER_ID: Final[str] = "a51.cashflow_audit"
#: 🔴 **只有 `A5-1`**；`A51C` 是幻影码，已收窄。三条实测依据：
#:
#: 1. 真库现查 `wp_index`：`A5-1` **3 行**、`A51C` **0 行** ⇒ `A51C` 当 matcher 域用时
#:    恒空命中（它是 manifest `wp_code_patterns` 从宿主 Vue 文件名
#:    `GtA51CashflowAudit.vue` CamelCase 反推的产物）。
#: 2. `backend/data/workpaper_sync_entry_wp_code_adjudication.json` 的 `basis_rule`：
#:    wp_code 的真源是契约里**冻结**的 `template.relative_path` 的文件名前缀 ——
#:    `A/A5-1 现金流量表审计.xlsx` ⇒ `A5-1`（该字段进了 contract sha256，改不了）。
#: 3. 现扫确认无任何测试/守卫依赖 `A51C`（其余出现处只有 manifest / slice 两份数据文件
#:    与 A spec 的说明文字，全是「第二 pattern」这一事实陈述，不是判据）。
#:
#: 🔴 **注意**：该裁决表**尚无**本 entry 的条目（现有 36 条覆盖 B60/D/F/G/H/L，A 与 C
#: 循环整类未裁决）⇒ 这里不是「照抄裁决值」，而是按表自己声明的 `basis_rule` 现算。
#: Task 76 的宿主解析走裁决表且 fail-closed（不回落启发式），故本 entry 在裁决条目补上
#: 之前仍报 `unresolved` —— 那是独立的待裁决欠账，不在本模块可修范围内。
WP_CODES: Final[frozenset[str]] = frozenset({"A5-1"})

TEMPLATE_RELATIVE_PATH: Final[str] = "A/A5-1 现金流量表审计.xlsx"
TEMPLATE_SHA256: Final[str] = (
    "9999f5b6511c5230e52732c10bf2eef86ee1238b9e0678e498ed2fffda9f503d"
)
TEMPLATE_SIZE: Final[int] = 46790

# ─── 受管 sheet 声明 ───────────────────────────────────────────────────

#: Sheet 3: A5-1-1 审定表（8 行固定，列 D=年初/E=调整/F=说明/G=审定数/H=备注）
MANAGED_SHEET_AUDIT: Final[str] = "A5-1-1列示于现金流量表的现金及现金等价物"
SHEET_KEY_AUDIT: Final[str] = "a511-audit"

#: Sheet 4: A5-1-3 勾稽核对（4 组，含合计公式 SUM + 差异公式）
MANAGED_SHEET_RECONCILE: Final[str] = "A5-1-3相关报表勾稽关系核对"
SHEET_KEY_RECONCILE: Final[str] = "a513-reconcile"

#: Sheet 5: A5-1-4 核查-子公司
MANAGED_SHEET_CHECK4: Final[str] = "A5-1-4现金流量核查"
SHEET_KEY_CHECK4: Final[str] = "a514-check-subsidiary"

#: Sheet 6: A5-1-5 核查-明细
MANAGED_SHEET_CHECK5: Final[str] = "A5-1-5现金流量核查"
SHEET_KEY_CHECK5: Final[str] = "a515-check-detail"

#: Sheet 7: A5-1-6 其他现金流量
MANAGED_SHEET_OTHER: Final[str] = "A5-1-6其他现金流量"
SHEET_KEY_OTHER: Final[str] = "a516-other-cashflow"

#: 不受管的 sheet（会计提示 + GT_Custom + 程序表 + 表头）
UNMANAGED_SHEETS: Final[tuple[str, ...]] = (
    "表头（请先填写）",
    "A5-1现金流量审计程序",
    "会计提示",
    "GT_Custom",
)

# ═══════════════════════════════════════════════════════════════════════════
# 审定表字段映射（A5-1-1 sheet）
# ═══════════════════════════════════════════════════════════════════════════
#
# Excel 几何（openpyxl 读权威模板逐格核对，2026-12-31）：
#   R6: 表头（项目 / 未审金额 / 审计调整 / 调整说明 / 审定数 / 备注）
#   R7~R11: HTML 审定表第 1~5 行（D/E/F/H 可编辑，G = D+E）
#   R12: 现金及现金等价物余额（D/E/G 三列都是公式）—— HTML 第 6 行，前端现算
#   R13: 减：上年末现金及现金等价物余额（HTML 第 7 行，D/E/F/H 可编辑，G = D+E）
#   R14: 净增加额（D/E/G 三列都是公式）—— HTML 第 8 行，前端现算
#   R15: 「审计说明：」标签（不受管）
#
# 🔴 此前本段写的是「R7 表头、R8~R15 数据行」，与模板整体差一行：HTML 第 1 行落到模板的
#    受限存款行，第 5、7 行的未审数 / 调整额落进模板公式格 D12/E12、D14/E14。模板自 2026-05
#    入库起就是 R6 表头（git 历史两版一致），是映射写错，不是模板改过。

#: HTML 审定表行号（前端 `useA51CashflowAudit.AUDIT_ROWS[].id`）→ 模板行号与行名。
_AUDIT_ROWS: Final[tuple[tuple[str, int, str], ...]] = (
    ("1", 7, "货币资金"),
    ("2", 8, "减：使用受到限制的存款"),
    ("3", 9, "减：其他扣减项"),
    ("4", 10, "加：持有期限不超过三个月的国债投资"),
    ("5", 11, "加：其他加项"),
    ("7", 13, "减：上年末现金及现金等价物余额"),
)
#: HTML 字段名 → 模板列与列名（G 审定数是公式，不在这里）。
_AUDIT_COLUMNS: Final[tuple[tuple[str, str, str], ...]] = (
    ("unadjusted", "D", "未审金额"),
    ("adjustment", "E", "审计调整"),
    ("explanation", "F", "调整说明"),
    ("remark", "H", "备注"),
)

#: (item_id 后缀, 列, 行, mode, 说明)；后缀就是 HTML store 的 item_id 去掉 `a51-audit-` 前缀。
AUDIT_FIELD_MAP: Final[tuple[tuple[str, str, int, str, str], ...]] = tuple(
    (f"{html_row}.{field}", col, excel_row, "editable", f"{label}·{col_label}")
    for html_row, excel_row, label in _AUDIT_ROWS
    for field, col, col_label in _AUDIT_COLUMNS
)

#: 审定表的公式格（与模板逐格一致，守卫 `test_phase1_a51_fixed_text_store` 读模板核对）。
AUDIT_FORMULA_CELLS: Final[tuple[tuple[str, int, str], ...]] = (
    ("G", 7, "=D7+E7"),
    ("G", 8, "=D8+E8"),
    ("G", 9, "=D9+E9"),
    ("G", 10, "=D10+E10"),
    ("G", 11, "=D11+E11"),
    ("D", 12, "=D7-D8-D9+D10+D11"),
    ("E", 12, "=E7-E8-E9+E10+E11"),
    ("G", 12, "=G7-G8-G9+G10+G11"),
    ("G", 13, "=D13+E13"),
    ("D", 14, "=D12-D13"),
    ("E", 14, "=E12-E13"),
    ("G", 14, "=G12-G13"),
)

# ═══════════════════════════════════════════════════════════════════════════
# 勾稽核对字段映射（A5-1-3 sheet）
# ═══════════════════════════════════════════════════════════════════════════

#: 四组的合计 / 差异公式（模板逐格核对；此前组 3 / 组 4 写成 B50 / B52 / B56，模板里那几格
#: 是空的明细格或「……」标签，真公式在 B43 / B45 / B52 / B54）。
RECONCILE_FORMULA_CELLS: Final[tuple[tuple[str, int, str], ...]] = (
    # 组 1：销售商品、提供劳务收到的现金（R8~R17 明细，R19 报表数）
    ("B", 18, "=SUM(B8:B17)"),
    ("B", 20, "=B18-B19"),
    # 组 2：购买商品、接受劳务支付的现金（R24~R33 明细，R35 报表数）
    ("B", 34, "=SUM(B24:B33)"),
    ("B", 36, "=B34-B35"),
    # 组 3：支付给职工以及为职工支付的现金（R40~R42 明细，R44 报表数）
    ("B", 43, "=SUM(B40:B42)"),
    ("B", 45, "=B43-B44"),
    # 组 4：支付的各项税金（R49~R51 明细，R53 报表数）
    ("B", 52, "=SUM(B49:B51)"),
    ("B", 54, "=B52-B53"),
)

# ═══════════════════════════════════════════════════════════════════════════
# 汇总：全部受管 sheet 清单
# ═══════════════════════════════════════════════════════════════════════════

MANAGED_SHEETS: Final[tuple[str, ...]] = (
    MANAGED_SHEET_AUDIT,
    MANAGED_SHEET_RECONCILE,
    MANAGED_SHEET_CHECK4,
    MANAGED_SHEET_CHECK5,
    MANAGED_SHEET_OTHER,
)

ALL_SHEET_KEYS: Final[tuple[str, ...]] = (
    SHEET_KEY_AUDIT,
    SHEET_KEY_RECONCILE,
    SHEET_KEY_CHECK4,
    SHEET_KEY_CHECK5,
    SHEET_KEY_OTHER,
)

# store item id 前缀（扁平键值对型，非行表型）
STORE_ITEM_PREFIX: Final[str] = "a51-"

# ═══════════════════════════════════════════════════════════════════════════
# 辅助函数
# ═══════════════════════════════════════════════════════════════════════════


def all_managed_sheet_names() -> tuple[str, ...]:
    return MANAGED_SHEETS


def all_sheet_keys() -> tuple[str, ...]:
    return ALL_SHEET_KEYS

# ═══════════════════════════════════════════════════════════════════════════
# 静态受管区几何（spec workpaper-sync-static-cell-sheet-writeback）
# ═══════════════════════════════════════════════════════════════════════════
#
# A5-1 是**纯静态 entry**：5 张受管 sheet 全固定行，**0 个动态行表**（实测 60 份契约里
# 唯一如此的 reviewed 契约）。归档 spec `workpaper-sync-static-cell-sheet-writeback`
# 的 **DEC-3 明确否决**「给纯静态 sheet 注入退化动态表当载体」⇒ 这里**不造**行表 /
# UUID 列 / footer 锚点，只声明 workbook-scope definedName 区域锚点
# （`region_kind="static"`，引擎侧路径见 `excel_extract._resolve_static_region` /
#  `excel_materialize._plan_static_writes`）。
#
# 🔴 区域范围一律**由字段映射现算**（`_minimal_managed_ref`），不手写死值：手写值与
#    `AUDIT_FIELD_MAP` / `*_FORMULA_CELLS` 脱钩时没有任何判据能发现（区域只会「大一点/
#    小一点」，不会报错），而区域小了就是静默丢格。
#
# 受管区只覆盖**契约声明了 cell 的那两张 sheet**（A5-1-1 审定表 / A5-1-3 勾稽核对）。
# 另三张（A5-1-4 / A5-1-5 / A5-1-6）在 `MANAGED_SHEETS` 里登记为「册内受管面」，但
# **没有任何字段映射** ⇒ 契约里也没有它们的 sheet ⇒ 现在给不出「覆盖全部受管 cell 的
# 最小矩形」。为它们编一个范围就是伪造声明，故此处如实留空；补齐它们要先补字段映射。


def _minimal_managed_ref(cells: Sequence[tuple[str, int]]) -> str:
    """覆盖 `cells` 全部坐标的最小矩形（`$C$R:$C$R` 形态，照 D4-33 `MANAGED_REF_D433`）。

    列跨度按 A1 列序（`col_index`）取 min/max，而不是按字母序 —— 字母序在跨 `Z` 之后
    与真实列序不一致（`AA` < `B`），本册虽只到 H 列，但判据不能依赖「恰好没跨 Z」。
    """
    if not cells:
        raise ValueError("_minimal_managed_ref: cells 不得为空（纯静态区必须有受管 cell）")
    cols = sorted({c for c, _r in cells}, key=col_index)
    rows = sorted({r for _c, r in cells})
    return f"${cols[0]}${rows[0]}:${cols[-1]}${rows[-1]}"


# ─── A5-1-1 审定表 ────────────────────────────────────────────────────

TEMPLATE_ID_AUDIT: Final[str] = "A511"
DEFINED_NAME_AUDIT: Final[str] = f"GT_MANAGED_REGION_{TEMPLATE_ID_AUDIT}"
TABLE_KEY_AUDIT: Final[str] = "a51_audit_table"
#: 表头行（契约 table `anchor` = `A{HEADER_ROW}`，`header_rows=1`）。
HEADER_ROW_AUDIT: Final[int] = 6
FORMULA_MASK_AUDIT: Final[tuple[str, ...]] = tuple(
    f"{col}{row}" for col, row, _f in AUDIT_FORMULA_CELLS
)
#: 受管 cell = 24 个 editable（D/E/F/H × 6 个数据行）+ 12 个 formula（G 列 + 两个合计行的 D/E）。
MANAGED_CELLS_AUDIT: Final[tuple[tuple[str, int], ...]] = (
    *((col, row) for _s, col, row, _m, _d in AUDIT_FIELD_MAP),
    *((col, row) for col, row, _f in AUDIT_FORMULA_CELLS),
)
MANAGED_REF_AUDIT: Final[str] = _minimal_managed_ref(MANAGED_CELLS_AUDIT)

# ─── A5-1-3 勾稽核对 ──────────────────────────────────────────────────

TEMPLATE_ID_RECONCILE: Final[str] = "A513"
DEFINED_NAME_RECONCILE: Final[str] = f"GT_MANAGED_REGION_{TEMPLATE_ID_RECONCILE}"
TABLE_KEY_RECONCILE: Final[str] = "a51_reconcile_table"
#: 组 1 的表头行（项目 / 金额 / 备注；R6 是组标题）。
HEADER_ROW_RECONCILE: Final[int] = 7
FORMULA_MASK_RECONCILE: Final[tuple[str, ...]] = tuple(
    f"{col}{row}" for col, row, _f in RECONCILE_FORMULA_CELLS
)
#: 受管 cell 全是 formula（4 组合计 / 差异），无 editable ⇒ 区域首行 18 与表头行 7
#: **不相邻**（明细行 8~17 不受管）。审定表那张相邻（受管首行 7 = 表头 6 + 1）。
MANAGED_CELLS_RECONCILE: Final[tuple[tuple[str, int], ...]] = tuple(
    (col, row) for col, row, _f in RECONCILE_FORMULA_CELLS
)
MANAGED_REF_RECONCILE: Final[str] = _minimal_managed_ref(MANAGED_CELLS_RECONCILE)


def static_region_declarations() -> tuple[dict[str, Any], ...]:
    """两张静态受管区的声明（sheet 层单一真源，供契约 / instrumentation / binding 共用）。

    三处消费方（`build_contract_payload` 的 `region_boundary_locator`、instrumentation
    的 `static_sheets`、`ExcelIdentityBinding`）必须读同一份声明 —— 各自手写一份时
    definedName 或 range 漂了没有判据能发现（三者都「自洽」，只是指向不同区域）。
    """
    return (
        {
            "sheet_key": SHEET_KEY_AUDIT,
            "excel_name": MANAGED_SHEET_AUDIT,
            "template_id": TEMPLATE_ID_AUDIT,
            "defined_name": DEFINED_NAME_AUDIT,
            "managed_ref": MANAGED_REF_AUDIT,
            "table_key": TABLE_KEY_AUDIT,
            "header_row": HEADER_ROW_AUDIT,
            "formula_mask": FORMULA_MASK_AUDIT,
        },
        {
            "sheet_key": SHEET_KEY_RECONCILE,
            "excel_name": MANAGED_SHEET_RECONCILE,
            "template_id": TEMPLATE_ID_RECONCILE,
            "defined_name": DEFINED_NAME_RECONCILE,
            "managed_ref": MANAGED_REF_RECONCILE,
            "table_key": TABLE_KEY_RECONCILE,
            "header_row": HEADER_ROW_RECONCILE,
            "formula_mask": FORMULA_MASK_RECONCILE,
        },
    )


#: 顶层 `template_id`（instrumentation / template definition 的 payload 字段）。
#: 取第一张静态区的 id，与平台多 sheet 构建器 `build_instrumentation_payload_for_sheets`
#: 「顶层 template_id 取 specs[0]」同一口径。
TEMPLATE_ID: Final[str] = TEMPLATE_ID_AUDIT
