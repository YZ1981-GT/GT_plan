# -*- coding: utf-8 -*-
"""8 家 sync provider 的 golden digest 基线 —— 行表引擎抽取前后逐字节零回归门。

spec: d1-sync-row-table-engine-and-d1-coverage · Task 1 · Requirements 4.1 / 4.2 / 4.5

═══ 这条基线钉的是什么 ═══

本 spec 要把「一底稿一份 900 行 provider」收敛成「框架层单一引擎 + 声明」。收敛的安全性来源
是：抽取前后，8 个已交付 contract 的三段 canonical JSON **逐字节不变**。本脚本在抽取**前**先
取 24 个 digest 存盘（此时必绿，是**基线**不是判据），抽取**后**每家过一次门；任一 digest 变
即打印 `disk vs source` 并 exit 1，供落全量 diff 排查（Requirement 4.2）。

三段 digest（每家取三个 canonical JSON 的 sha256）：
  1. `build_contract_payload()`      —— per-entry 契约 canonical payload
  2. `build_store_projection(合成 payload)` —— HTML store → Projection 的投影结果
  3. `instrumentation_spec(s)()`      —— Excel 注入几何声明

🔴 合成 payload（Requirement 4.5）：D3/D5/D6 的 store item 真库 0 行，**不得**因无数据而跳过
该 contract；本脚本用「每家两行、字段全填占位值」的合成 payload 驱动 build_store_projection，
确保投影路径被真实走过。合成 payload 由 `_synthetic_rows()` 按各家 field_specs 现造，不手抄。

🔴 provider 命名差异（照实处理，不强行统一）：
  * B60（`pilot_simple_checklist`）是 simple_checklist 形态，**无** `build_store_projection`
    （它的 store 不是行数组投影）⇒ 第 2 段记 `null` 并注明「不适用」，不假造 digest。
  * D2（`pilot_d2_large_json`）用 `PILOT_ADAPTER_ID`；其余六家用 `ADAPTER_ID`。
  * D4 有 `instrumentation_specs()`（复数，多受管 sheet）⇒ 第 3 段取复数；其余取单数。

🔴 为什么落 `backend/scripts/check/` 而不是只放 pytest：`tests/workpaper_sync/` 有大量与本
spec 无关的既存失败，在那个分母上「pytest 红了」不是可归因信号。本门禁可独立红、可独立归因
（照 `check_store_item_ids_fully_wired.py` 已验证的口径）。

用法：
  取基线（首次，抽取前）：  python backend/scripts/check/check_sync_provider_golden_digest.py --update
  过门（抽取后每家）：      python backend/scripts/check/check_sync_provider_golden_digest.py
  写报告：                  ... --json <path>

digest 存 `backend/scripts/check/_sync_provider_golden_digest.json`（同目录，随代码入库）。
自测：`backend/tests/scripts/test_check_sync_provider_golden_digest.py`。
"""
from __future__ import annotations

import argparse
import hashlib
import importlib
import inspect
import json
import os
import sys
from pathlib import Path
from typing import Any, Callable

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
    except Exception:  # pragma: no cover
        pass

_REPO = Path(__file__).resolve().parents[3]
_BACKEND = _REPO / "backend"
_DIGEST_PATH = Path(__file__).resolve().parent / "_sync_provider_golden_digest.json"


#: 8 家已交付 provider 的模块名 + adapter_id 常量名（照实登记命名差异，不强行统一）。
#: (标签, 模块名, adapter_id 常量名, 是否有 build_store_projection, instrumentation 复数否)
PROVIDERS: tuple[tuple[str, str, str, bool, bool], ...] = (
    ("b60", "pilot_simple_checklist", "PILOT_ADAPTER_ID", False, False),
    # 🔴 D1/D3/D5/D6/D7 同 D2 切复数（2026-09-26）：这五家的
    #    `instrumentation_definition_payload()` 已改走 `build_instrumentation_payload_for_sheets
    #    (specs=instrumentation_specs())`，注册路径读的是**复数**。`plural_instr` 留 False 会
    #    让本判据只核主 sheet 单 spec ⇒ 扩容面（行表 sibling + 审定表 static_sheets）对判据
    #    完全不可见，正是 D2 注释警告的那种假绿：真实发布的 instrumentation 变了而门不红。
    ("d1", "phase5_d1_notes_receivable", "ADAPTER_ID", True, True),
    # 🔴 D2 已切多 sheet 复数 instrumentation（d22 + 灰度控 d23 双区 + d21 静态区，spec
    #    workpaper-sync-registration-isolation-and-d2-republish）——`plural_instr=True` 才能
    #    让本判据核到真实注册路径用的 `instrumentation_specs()`（含 d21 static_sheets），
    #    否则只核 d22 单 spec，republish 后的扩容面对判据不可见（假绿）。
    ("d2", "pilot_d2_large_json", "PILOT_ADAPTER_ID", True, True),
    ("d3", "phase5_d3_prepaid_receipts", "ADAPTER_ID", True, True),
    ("d4", "phase5_d4_revenue_detail", "ADAPTER_ID", True, True),
    ("d5", "phase5_d5_receivables_financing", "ADAPTER_ID", True, True),
    ("d6", "phase5_d6_contract_assets", "ADAPTER_ID", True, True),
    ("d7", "phase5_d7_contract_liabilities", "ADAPTER_ID", True, True),
    # 🔴 E1（2026-09-26 纳入）：spec e1-sync-coverage-and-first-canary 交付的第 9 个 contract。
    #    它是**引擎落地后新建的第一个 entry** ⇒ 把它纳入零回归门，可在后续引擎改动时立刻发现
    #    「薄转发层」是否被破坏（它的投影/合并全是 ≤3 行转发，任何 digest 漂移都来自引擎本身）。
    #    instrumentation 取复数（两个受管 sheet：e12-managed / e14-managed）。
    ("e1", "phase5_e1_monetary_fund", "ADAPTER_ID", True, True),
    # ── F1 canary（spec: f1-sync-coverage-and-first-canary）──────
    ("f1", "phase5_f1_prepayment", "ADAPTER_ID", True, True),
    # ── G2 canary（spec: g-cycle-sync-foundation-and-first-canary · Task 14）──
    #    🔴 G 循环**首条**纳入零回归门的 provider。`plural_instr=True`：它的
    #    `instrumentation_definition_payload()` 走
    #    `build_instrumentation_payload_for_sheets(specs=instrumentation_specs())`，
    #    注册路径读的是**复数**。留 False 会让本判据只核主 sheet 单 spec ⇒
    #    将来灰度开关打开 G2-3/G2-5/G2-6/G2-8 时扩容面对判据完全不可见（D2 注释警告过的假绿）。
    ("g2", "phase5_g2_interest_receivable", "ADAPTER_ID", True, True),
    # ── H9 canary（spec: h-cycle-sync-foundation-and-first-canary · Task 20）──
    #    🔴 H 循环**首条**纳入零回归门的 provider。`plural_instr=True`：它的
    #    `instrumentation_definition_payload()` 走 `build_instrumentation_payload_for_sheets`，
    #    注册路径读的是**复数**。留 False 会让本判据只核主 sheet 单 spec ⇒
    #    将来打开 H9-1/H9-3/H9-4 等灰度开关时扩容面对判据完全不可见（D2 注释警告过的假绿）。
    #    🔴 H9 是首个 `header_rows` 域扩容（3→4）之后落地的契约 —— 它本身是 2 级，
    #    但同循环的 H2/H4/H5/H7/H8 是 4 级；本门的 digest 会在扩容被回退时打红。
    ("h9", "phase5_h9_lease_liabilities", "ADAPTER_ID", True, True),
    # ── 覆盖面补齐（2026-09-30，spec h-cycle-sync-foundation-and-first-canary）──────
    #    🔴 缘起：翻 H 的 capability 前置第⑤项「golden digest 覆盖且零漂移」现算只覆盖
    #    h9 一家。把台账（51 条 / 48 family）与本表（当时 24 家）对一遍，发现**24 个
    #    family 从未进过基线** —— 门对它们恒绿，因为没有东西可比。这与 f1 曾被 `[SKIP]`
    #    吞掉是同类不同机制：f1 是「登记了但跑挂被跳过」，这些是「**压根没登记**」，
    #    连 stderr 都不会有一行。详见 `test_golden_digest_coverage_ratchet.py`。
    #
    #    🔴 本批先补 **已上线 bidirectional 却在门外**的两家 + H 循环 8 家：
    #    `g7` / `h1` 是早期 pilot（`pilot_*` 命名），当初按 `phase5_*` 收录时漏掉，
    #    而它们**正在被用户使用**，优先级高于尚未翻门的 H。
    #
    #    五元组按**现场 introspect** 定，不照抄不靠猜（`inspect.signature` 实打实看过）：
    #      · `g7`/`h1` 用 `PILOT_ADAPTER_ID`，且只有 `instrumentation_spec`（单数）
    #        ⇒ `plural_instr=False`；
    #      · H 八家用 `ADAPTER_ID`，都有 `instrumentation_specs`（复数）⇒ `True`
    #        （H2/H4/H5/H7/H8 是四级表头，留 False 会让扩容面对本门不可见）。
    #
    #    🔴 `g7` 的 `has_projection=False` 是**照脚本自己的处置说明**关掉那一段，不是偷懒：
    #    `pilot_g7_two_level_dynamic` 既无 `MANAGED_FIELD_SPECS` 也无
    #    `managed_row_table_specs()`，`_synthetic_rows()` 造不出合成 payload 而**直接抛**
    #    RuntimeError（它刻意不返回空清单 —— 空清单会让 digest 算得出来却什么都没覆盖到）。
    #    文件头注释写明：真不适用某一段就关那一段的开关（B60 同样处理），
    #    不要让它整家抛异常然后被跳过。g7 仍核 contract + instrumentation 两段。
    ("g7", "pilot_g7_two_level_dynamic", "PILOT_ADAPTER_ID", False, False),
    ("h1", "pilot_h1_grouped_dynamic", "PILOT_ADAPTER_ID", True, False),
    ("h2", "phase5_h2_construction_in_progress", "ADAPTER_ID", True, True),
    ("h3", "phase5_h3_investment_property", "ADAPTER_ID", True, True),
    ("h4", "phase5_h4_engineering_materials", "ADAPTER_ID", True, True),
    ("h5", "phase5_h5_oil_gas_assets", "ADAPTER_ID", True, True),
    ("h6", "phase5_h6_asset_disposal_clearing", "ADAPTER_ID", True, True),
    ("h7", "phase5_h7_biological_assets", "ADAPTER_ID", True, True),
    ("h8", "phase5_h8_right_of_use_assets", "ADAPTER_ID", True, True),
    ("h10", "phase5_h10_asset_disposal_income", "ADAPTER_ID", True, True),
    # ── G9（spec: g-cycle-single-region-detail-lanes · Task 8 / C-5）────────
    #    🔴 全库**首个「一个 store 键 × 三个受管区」** provider：`明细表G9-2` 的
    #    R12-16 / R19-23 / R26-28 三区行都存在同一个 `G9-detail-rows` 数组里，区归属由
    #    行的 `section` 字段表达（引擎 `row_section_field`）。
    #    `plural_instr=True` 是**硬要求**（不是像 G2 那样的前瞻性）：它的
    #    `instrumentation_specs()` 恒返 3 条（逐区不同 `uuid_col` AC/AD/AE 与
    #    `template_id` G92R1/R2/R3）；留 False 只核第一条 ⇒ 区②③的 definedName
    #    与 UUID 列声明对本门完全不可见。
    #    `has_projection=True`：`build_store_projection` 缺省合并三段（见 provider
    #    docstring —— 只投区①会让 digest 算得出来却漏掉三分之二的行，假绿）。
    ("g9", "phase5_g9_other_noncurrent", "ADAPTER_ID", True, True),
    # ── G10（spec: g-cycle-single-region-detail-lanes · Task 9 / C-7）───────
    #    单区（`明细表G10-2` R11-R20）⇒ `instrumentation_specs()` 恒返 1 条，但
    #    `plural_instr=True` 仍是**必需**的：provider 的
    #    `instrumentation_definition_payload()` 走
    #    `build_instrumentation_payload_for_sheets(specs=…)`，注册路径读的是复数形态；
    #    留 False 会让本门按单 spec 口径现算，digest 与注册路径实际用的那份不同源
    #    （形态同 G2 —— 单 sheet 也走复数 API）。
    ("g10", "phase5_g10_trading_liabilities", "ADAPTER_ID", True, True),
    # ── G8（spec: g-cycle-single-region-detail-lanes · Task 9b / C-8）────────
    #    与 G10 同形（单区 + 复数 instrumentation API）⇒ 两个 True 同理。
    #    🔴 本条的 digest 会在「R/T 两列被误改回 mode=formula」时变动 —— 那种改动会让
    #    `excel_materialize` 在 R13-R20/R12 上抛 ProtectedRegionWriteError（模板那几格
    #    没有公式），本门先一步把它拦在 digest 漂移上。
    ("g8", "phase5_g8_other_equity", "ADAPTER_ID", True, True),
    # ── G14（spec: g-cycle-single-region-detail-lanes · Task 10 / C-9）───────
    #    与 G8/G10 同形（单区 + 复数 instrumentation API）⇒ 两个 True 同理。
    #    🔴 本条的 projection digest 会在两种误改上打红：① 行身份被从 `rowKey` 改成
    #    `rowId`（`_synthetic_rows` 现取 `spec.row_identity_key` 造行）② `L` 列的
    #    `value_type` 被从 boolean 改回 amount（裁决 G1R-H4 的布尔列会退化成数值列）。
    ("g14", "phase5_g14_credit_impairment", "ADAPTER_ID", True, True),
    # ── G11（spec: g-cycle-single-region-detail-lanes · Task 11 / C-10）──────
    #    🔴 本条的 contract digest 会在三种误改上打红：① `header_rows` 从 **1** 被改成 2
    #    （G11 是九条唯一的单级表头，R8 是段标题不是组行）② `G`/`K` 从 `auto_source` 被改回
    #    `formula`（受管表自带 44 格裸 IF，中性化后那两列无公式 ⇒ materialize 会抛
    #    `ProtectedRegionWriteError`，本门先一步拦在 digest 漂移上）③ 行身份从 `id` 改成 `rowId`。
    ("g11", "phase5_g11_investment_income", "ADAPTER_ID", True, True),
    # ── G13（spec: g-cycle-single-region-detail-lanes · Task 12 / C-11）───────
    #    🔴 本条的 contract digest 会在四种误改上打红：① store item 从
    #    `G13-detail-skeleton` 被改回工具明细键 `G13-detail-rows`（接错载体 ⇒ 模板固定
    #    10 行会按序吃到动态工具行，产出错数）② `header_rows` 从 **2** 被改成 1
    #    ③ `B`/`C` 从 `editable` 被改成 `formula`（两列只有父行 R11/R14/R17 三格有公式，
    #    判 formula 会让 materialize 对其余 7 格抛 `ProtectedRegionWriteError`）
    #    ④ 行身份从 `rowKey` 改成 `rowId`。
    ("g13", "phase5_g13_fair_value_changes", "ADAPTER_ID", True, True),
    # ── G12（spec: g-cycle-single-region-detail-lanes · Task 13 / C-12）───────
    #    🔴 本条的 contract digest 会在五种误改上打红：① `header_rows` 从 **2** 被改回 0/1
    #    （spec 原文的「无表头行」前提已被 Task 2 实测推翻 —— R7/R8 是两级表头）
    #    ② `formula_mask` 从**空**变成非空（数据区没有任何一列每行都有公式：`G` 只 R9 一格、
    #    `I` 只 R9/R10 两格 ⇒ 判 formula 会让 materialize 抛）③ `G` 从 `editable+boolean`
    #    被改成 `formula` ④ `uuid_col` 从 **K** 变成 `P`（有效列 10 < max_column=15，
    #    按有效列右移一列取；取 P 会把 5 个空尾列圈进受管区）⑤ 行身份从 `rowId` 改成 `rowKey`。
    ("g12", "phase5_g12_net_hedge_gains", "ADAPTER_ID", True, True),
    # ── G1（spec: g-cycle-single-region-detail-lanes · Task 14 / C-13，九条最后一条）──
    #    🔴 **三区**共用一个 store 键（`row_section_field="acctClass"`）⇒ 契约里三条
    #    `tables[]`、instrumentation 三条。本条的 digest 会在五种误改上打红：
    #    ① 三区共用一份 `formula_columns`（区① 多一个跨表 `T`，引 `公允价值测试表G1-6!H10..H14`；
    #    区②③ 的 `T` 整格无公式 ⇒ 判 formula 会让 materialize 在那 8 格抛）—— 这正是判据 P6
    #    要断言的「G1 ≠ G9」唯一不等点 ② 三区 `uuid_col` 撞同一格（AB/AC/AD 必须互不相同）
    #    ③ `header_rows` 从 2 被改 ④ payload 列从 `conclusion` 被改成 `remark`
    #    ⑤ 新补的模板 `AA`（是否函证）列被删回去。
    ("g1", "phase5_g1_trading_financial_assets", "ADAPTER_ID", True, True),
    ("g3", "phase5_g3_dividend_receivable", "ADAPTER_ID", True, True),
    ("g4", "phase5_g4_bond_investment", "ADAPTER_ID", True, True),
    ("g6", "phase5_g6_other_bond", "ADAPTER_ID", True, True),
    ("g5", "phase5_g5_long_term_receivable", "ADAPTER_ID", True, True),
    # ── F 循环（spec: f3/f4/f5-sync-coverage-and-first-canary）──────────────
    #    🔴 三家都有 `instrumentation_specs`（复数）⇒ `plural_instr=True`。
    #    `build_store_projection` 的 `store_item_id` 是 KEYWORD_ONLY ⇒ 不触发
    #    首位位置参数分派（只有 f1 是 POSITIONAL_OR_KEYWORD）。
    ("f3", "phase5_f3_notes_payable", "ADAPTER_ID", True, True),
    ("f4", "phase5_f4_accounts_payable", "ADAPTER_ID", True, True),
    ("f5", "phase5_f5_cost_of_sales", "ADAPTER_ID", True, True),
    # ── L1 / J1（manifest 已翻 bidirectional ⇒ `test_golden_digest_coverage_ratchet` 要求必须在门内）──
    #    两家都单受管 sheet，但 instrumentation 走复数 API（`instrumentation_specs()`），同 G10 口径。
    ("l1", "phase5_l1_short_term_loans", "ADAPTER_ID", True, True),
    #    🔴 J1 行身份 = 模板骨架行身份 `GTROW-J16S-*`（修行翻倍）；本门 digest 会在
    #    `row_identity_key` / `uuid_col` / 骨架行区间被误改时打红。
    ("j1", "phase5_j1_employee_compensation", "ADAPTER_ID", True, True),
    # ── N4 canary（spec: n-cycle-sync-foundation-and-first-canary · Task 7）──
    #    4556dca19 因 phase5_n4 当时未入库暂移，现已入库 ⇒ 按原注释补回。
    #    🔴 N 循环**首条**纳入零回归门的 provider。`plural_instr=True`：它的
    #    `instrumentation_definition_payload()` 走 phase5_l_cycle_common 的
    #    `build_instrumentation_payload_for_sheets(specs=instrumentation_specs())`，
    #    注册路径读的是**复数**。留 False 会让本门只核单 spec ⇒ 将来打开 N4-1/N4-3
    #    等灰度开关时扩容面对判据完全不可见（D2 注释警告过的假绿）。
    #    `has_projection=True`：薄转发框架层 `build_store_projection`，任何 digest 漂移
    #    都来自引擎本身。本条的 contract digest 会在误改上打红：① `header_rows` 从 **1**
    #    被改成 2（N4-2 是单级表头）② `formula_mask` 的 E/I/K 三列被改 ③ 行身份从
    #    `rowKey` 改成 `rowId`（同税种可多行，熵键是本 entry 的有意选择）。
    ("n4", "phase5_n4_taxes_and_surcharges", "ADAPTER_ID", True, True),
)


def _canonical_sha256(payload: Any) -> str:
    """canonical JSON（sort_keys + 紧凑分隔符 + 非 ASCII 原样）的 sha256。"""
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _import_provider(module_name: str) -> Any:
    if str(_BACKEND) not in sys.path:
        sys.path.insert(0, str(_BACKEND))
    os.environ.setdefault("DB_DISABLE_SSL", "True")
    # 🔴 事故教训（2026-09-26）：实测一次 `--update` 曾在 __pycache__ 存在过期/竞态 .pyc 时
    # 读到与当前源码不一致的 build_contract_payload 输出（D2-3 双区开关那次改动一度被漏掉，
    # 直接 `python -c "import ...; m.build_contract_payload()"` 验证是正常的，但本脚本走
    # importlib 却报 NameError）。手动清空 __pycache__ 后复现消失、结果与直接 import 一致。
    # 为避免复发，本函数在同进程重复调用时强制 reload；调用方（run()）额外建议先手动清一次缓存。
    module = f"app.services.workpaper_sync.{module_name}"
    if module in sys.modules:
        importlib.reload(sys.modules[module])
        return sys.modules[module]
    return importlib.import_module(module)


def _field_specs_and_row_key(mod: Any) -> tuple[tuple, str]:
    """取该 provider 的字段清单与行身份键，**兼容两种形态**。

    * **未声明化 / 部分声明化的家**（D1/D2/D5/D6/D7/D4）：模块级 `MANAGED_FIELD_SPECS`
      （6 或 7 元组）+ `ROW_IDENTITY_STORE_KEY`。
    * **引擎落地后新建的家**（E1）：没有那两个模块级常量 —— 字段在 `RowTableSheetSpec` 上。
      从 `managed_row_table_specs()` 取第一个受管 spec（= `STORE_ITEM_ID` 对应的 canary），
      用引擎的 `managed_field_specs()` 展开。

    🔴 不用 `hasattr` 试探链而是**按形态二分**：前者有 MANAGED_FIELD_SPECS 就一定是前者，
       没有就必须能给出 spec —— 两者都拿不到时显式抛，不静默返回空清单（空清单会让合成
       payload 变成「只有 rowId 的行」，digest 照样算得出来却什么都没覆盖到）。
    """
    specs = getattr(mod, "MANAGED_FIELD_SPECS", None)
    if specs:
        return tuple(specs), getattr(mod, "ROW_IDENTITY_STORE_KEY", "rowId"), {}

    get_specs = getattr(mod, "managed_row_table_specs", None)
    if callable(get_specs):
        row_specs = get_specs()
        if row_specs:
            from app.services.workpaper_sync.phase5_row_table_sheet import (
                managed_field_specs,
            )

            target_item = getattr(mod, "STORE_ITEM_ID", None)
            spec = next(
                (s for s in row_specs if s.store_item_id == target_item), row_specs[0]
            )
            # 🔴 分段受管（`row_section_field`，G9 首例）：合成行必须带上段标记，否则
            #    引擎的 `iter_store_rows` 会把每一行都当「不属本段」过滤掉 ⇒ projection
            #    为空、digest 照样算得出来却什么都没覆盖到（本函数 docstring 警告的假绿
            #    的另一种形态）。段值从 spec 现取，不按 provider 名硬编码。
            stamp: dict[str, Any] = {}
            section_field = getattr(spec, "row_section_field", "") or ""
            if section_field:
                stamp[section_field] = getattr(spec, "row_section_value", "")
            return managed_field_specs(spec), spec.row_identity_key, stamp

    raise RuntimeError(
        f"{mod.__name__} 既无 MANAGED_FIELD_SPECS 也无 managed_row_table_specs() 受管清单 —— "
        "无法造合成 payload；空清单会让 digest 算得出来却什么都没覆盖到（假绿）"
    )


def _synthetic_rows(mod: Any) -> list[dict[str, Any]]:
    """按 provider 的字段清单现造两行合成载荷（不手抄，字段全填占位值）。

    field_specs 第 4 列是 store json 键/路径（camelCase 或 nested `a/b`）。text/enum
    填字符串占位，amount/integer 填数值占位；nested 路径逐级建 dict。每行带稳定行身份。
    """
    specs, row_key, stamp = _field_specs_and_row_key(mod)
    rows: list[dict[str, Any]] = []
    for i in range(2):
        row: dict[str, Any] = {row_key: f"synthetic-{i}", **stamp}
        for spec in specs:
            # spec: (column_key, column, mode, value_type, json_key/path, header_text[, group])
            value_type = spec[3]
            json_path = spec[4]
            val: Any = (i + 1) * 100 if value_type in {"amount", "integer"} else f"v{i}"
            parts = str(json_path).split("/")
            cursor = row
            for seg in parts[:-1]:
                nxt = cursor.get(seg)
                if not isinstance(nxt, dict):
                    nxt = {}
                    cursor[seg] = nxt
                cursor = nxt
            cursor[parts[-1]] = val
        rows.append(row)
    return rows


def _digests_for(label: str, module_name: str, adapter_const: str,
                 has_projection: bool, plural_instr: bool) -> dict[str, Any]:
    mod = _import_provider(module_name)
    adapter_id = getattr(mod, adapter_const)

    # 1. contract payload（整体 digest + 🔴 per-sheet 粒度 digest）
    contract_payload = mod.build_contract_payload()
    contract_digest = _canonical_sha256(contract_payload)
    # 🔴 P1-4 复盘修复：sheet 粒度 digest —— 扩容一张 sheet 只应改动那一张的 digest，
    # 其余 sheet（如 D2-2）逐字节不变才是 Q1 的干净证明。整体 digest 无法区分「扩容
    # 新 sheet」与「改动已有 sheet」，sheet 粒度才能。
    sheet_digests = {
        str(s.get("sheet_key") or s.get("excel_name") or i): _canonical_sha256(s)
        for i, s in enumerate(contract_payload.get("sheets") or [])
    }

    # 2. store projection（合成 payload 驱动；B60 无该路径 ⇒ null）
    if has_projection:
        from app.services.workpaper_sync.contracts import parse_contract

        contract = parse_contract(contract_payload, adapter_id=adapter_id)
        rows = _synthetic_rows(mod)
        # 🔴 f1 的签名多一个**首位位置参数** `store_item_id`。此前门按其余家的形态调它
        #    ⇒ TypeError ⇒ 被 `run()` 的 except 吞成 `[SKIP] f1`，而 `[SKIP]` 只打到 stderr
        #    且**不影响退出码** ⇒ **f1 整家从未进过基线**（2026-09-30 现算：登记 24 家 /
        #    基线 23 家，f1 的 contract、sheet、instrumentation 三段全缺）。
        #    照本门既有的「provider 命名差异照实处理、不强行统一」原则（D2 用
        #    `PILOT_ADAPTER_ID`、D4 取复数 instrumentation），按签名分派而不是改 f1 的公开签名。
        #
        # 🔴 分派条件必须看参数的 **kind**，不能只看名字在不在：现算 24 家里有 **15 家**
        #    把 `store_item_id` 声明为 **KEYWORD_ONLY**（`(payload, *, contract, limits,
        #    store_item_id)`），它们本来就该按 `(rows, contract=…)` 调。首版用
        #    `"store_item_id" in parameters` 判 ⇒ 给那 15 家多传了一个位置参数，
        #    当场把 8 家打成 TypeError。**f1 是唯一**把它放在首位位置的那一家。
        _params = inspect.signature(mod.build_store_projection).parameters
        _positional = [
            n
            for n, p in _params.items()
            if p.kind in (p.POSITIONAL_ONLY, p.POSITIONAL_OR_KEYWORD)
        ]
        if _positional[:1] == ["store_item_id"]:
            projection = mod.build_store_projection(
                mod.STORE_ITEM_ID, rows, contract=contract
            )
        else:
            projection = mod.build_store_projection(rows, contract=contract)
        # Projection 的 canonical 形态：按 stable_key 排序的 (key, value, value_type, mode, row_key)
        proj_canonical = {
            "contract_id": projection.contract_id,
            "semantic_version": projection.semantic_version,
            "document_type": projection.document_type,
            "values": sorted(
                (
                    [
                        k,
                        (fv.value if (fv := projection.get(k)) else None),
                        (fv.value_type if fv else None),
                        (fv.mode if fv else None),
                        (fv.row_key if fv else None),
                    ]
                    for k in projection.stable_keys()
                ),
                key=lambda e: e[0],
            ),
            "row_keys": {k: list(v) for k, v in sorted(projection.row_keys.items())},
        }
        # 🔴 合成 payload 投影为空 ⇒ digest 算得出来却什么都没覆盖（docstring 警告的假绿，原先只防了「空字段清单」）。
        #    spec oo-writeback-template-parity-closure R3 批 B3 现算：基线里 g1 / g3 / g4 / g5 / g6 五家都是**空投影**的
        #    digest —— G1 区归属字段受管、被合成占位值盖掉 ⇒ 三区都过滤空；G3~G6 门面借自 G9、按 G9 的 spec 投影。
        #    抛出 ⇒ 记为 skip ⇒ `main()` 判失败。
        if not projection.values:
            raise RuntimeError(
                f"{label} 的合成 payload（{len(rows)} 行）投影为空 —— digest 什么都没覆盖（门对它不生效）"
            )
        projection_digest: str | None = _canonical_sha256(proj_canonical)
    else:
        projection_digest = None

    # 3. instrumentation spec(s)
    if plural_instr and hasattr(mod, "instrumentation_specs"):
        specs = mod.instrumentation_specs()
        instr_canonical = [_instr_to_dict(s) for s in specs]
    else:
        instr_canonical = _instr_to_dict(mod.instrumentation_spec())
    instr_digest = _canonical_sha256(instr_canonical)

    return {
        "label": label,
        "adapter_id": adapter_id,
        "contract_payload_sha256": contract_digest,
        "sheet_digests": sheet_digests,
        "store_projection_sha256": projection_digest,
        "instrumentation_sha256": instr_digest,
    }


def _instr_to_dict(spec: Any) -> dict[str, Any]:
    """ExcelInstrumentationSpec → 稳定 dict（按其 dataclass 字段名，缺则跳过）。"""
    fields = (
        "entry_id", "template_id", "template_relative_path", "managed_sheet",
        "sheet_key", "table_key", "first_data_row", "last_data_row", "footer_row",
        "header_row", "managed_last_col", "uuid_col", "table_name",
        # 🔴 静态区寄生声明（D2-1 的 `static_sheets`）也必须进 digest —— 否则 D2-1 扩容面
        #    对判据不可见（假绿）。值本身是 list[dict]，canonical_sha256 会稳定序列化。
        "static_sheets",
    )
    out: dict[str, Any] = {}
    for f in fields:
        if hasattr(spec, f):
            v = getattr(spec, f)
            # static_sheets 是 tuple → 转 list 保证 JSON 稳定；None/() 一律省略保持向后兼容。
            if f == "static_sheets":
                if not v:
                    continue
                v = [dict(s) for s in v]
            out[f] = v
    return out


def run() -> dict[str, Any]:
    entries: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for (label, mod, const, hp, pl) in PROVIDERS:
        try:
            entries.append(_digests_for(label, mod, const, hp, pl))
        except Exception as exc:  # noqa: BLE001
            # 🔴 skip 不再只打 stderr 就算完（2026-09-30 修）：原来 `print("[SKIP] …")` + `continue`
            #    让 f1 **整家**从基线里消失了，而门照样 exit 0 —— `_compare` 只遍历
            #    `current["providers"]`，某家缺失时它的基线条目根本不会被比对，
            #    「登记了 24 家」与「实际核了 23 家」的差被吞掉。
            #    现在把 skip 带进结果，由 `main()` 判为**失败**（见那里的理由）。
            import sys

            print(f"[SKIP] {label}: {exc}", file=sys.stderr)
            skipped.append({"label": label, "error": f"{type(exc).__name__}: {exc}"})
            continue
    # digest 总数：每家 contract + instrumentation（必有）+ projection（B60 无）
    #   + 🔴 P1-4 sheet 粒度 digest（第二轮复盘问题 5 修复：此前 sheet_digests 字段已被
    #     _compare 消费用于判定漂移，但从未计入 digest_count/--update 打印摘要，数字失真、
    #     低估了本判据实际覆盖的判据面）。
    total = sum(
        1  # contract
        + 1  # instrumentation
        + (1 if e["store_projection_sha256"] is not None else 0)
        + len(e.get("sheet_digests") or {})
        for e in entries
    )
    return {"digest_count": total, "providers": entries, "skipped": skipped}


def _load_baseline() -> dict[str, Any] | None:
    if not _DIGEST_PATH.exists():
        return None
    return json.loads(_DIGEST_PATH.read_text(encoding="utf-8"))


def _compare(current: dict[str, Any], baseline: dict[str, Any]) -> list[dict[str, str]]:
    drift: list[dict[str, str]] = []
    base_by_label = {p["label"]: p for p in baseline.get("providers", [])}
    for cur in current["providers"]:
        base = base_by_label.get(cur["label"])
        if base is None:
            drift.append({"label": cur["label"], "field": "*", "disk": "<缺基线>", "source": "<新增>"})
            continue
        for field in ("store_projection_sha256", "instrumentation_sha256"):
            if cur.get(field) != base.get(field):
                drift.append({
                    "label": cur["label"],
                    "field": field,
                    "disk": str(base.get(field)),
                    "source": str(cur.get(field)),
                })
        # 🔴 P1-4：contract 整体 digest 变化时，用 sheet 粒度定位 —— 只对**已有 sheet 被改动**
        # 报 drift；新增 sheet（base 无该 key）是 additive，不算回归（扩容的预期形态）。
        base_sheets = base.get("sheet_digests") or {}
        cur_sheets = cur.get("sheet_digests") or {}
        for sk, base_sd in base_sheets.items():
            cur_sd = cur_sheets.get(sk)
            if cur_sd is None:
                drift.append({"label": cur["label"], "field": f"sheet[{sk}]", "disk": str(base_sd), "source": "<被删>"})
            elif cur_sd != base_sd:
                drift.append({"label": cur["label"], "field": f"sheet[{sk}]", "disk": str(base_sd), "source": str(cur_sd)})
    return drift


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--update", action="store_true", help="把当前 digest 写为新基线（抽取前首次）")
    parser.add_argument("--json", type=str, default=None, help="把报告写到该路径")
    args = parser.parse_args()

    current = run()
    if args.json:
        Path(args.json).write_text(
            json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    if args.update:
        # 契约 / instrumentation 变了的 provider：已发布的在线编辑版本冻结的是旧 digest，
        # 运行时会 fail-closed（界面「在线编辑不可用」）⇒ 提示重发布，不连库
        old = {p["label"]: p for p in ((_load_baseline() or {}).get("providers") or [])}
        changed = sorted(
            p["label"] for p in current["providers"]
            if p["label"] in old and any(
                p.get(k) != old[p["label"]].get(k)
                for k in ("contract_payload_sha256", "instrumentation_sha256")
            )
        )
        _DIGEST_PATH.write_text(
            json.dumps(current, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print(f"✅ 已写基线：{current['digest_count']} 个 digest → {_DIGEST_PATH.name}")
        for p in current["providers"]:
            print(f"   {p['label']:>4}  contract={p['contract_payload_sha256'][:12]} "
                  f"projection={(p['store_projection_sha256'] or 'N/A')[:12]:>12} "
                  f"instr={p['instrumentation_sha256'][:12]}")
        if changed:
            print(f"⚠ 契约或 instrumentation 有变化：{changed} —— 已发布的在线编辑版本会失效，需重发布：")
            print("   python backend/scripts/e2e/verify_bidirectional_roundtrip.py --pg --json <报告>")
            print("   python backend/scripts/fix/republish_entry_from_template.py --from-report <报告> --check")
        return 0

    baseline = _load_baseline()
    if baseline is None:
        print("❌ 未找到基线文件 —— 请先 --update 取抽取前基线")
        return 1

    # ── 🔴 两道「覆盖面」判据（2026-09-30 新增）──────────────────────────────
    #
    # 缘起：`[SKIP] f1` 长期打在 stderr 上而**不影响退出码** ⇒ f1 整家从未进过基线
    #（现算当时：登记 24 家 / 基线 23 家 / f1 的 contract、sheet、instrumentation 三段全缺）。
    # `_compare` 只遍历 `current["providers"]`，某家缺失时它的基线条目根本不会被比对，
    # 于是「门是绿的」与「门在核 24 家」是两回事 —— 这正是本仓反复登记的
    #「门在但对某一家不生效」。下面两条把覆盖面本身变成会打红的事实。
    #
    # 刻意**不设** skip 白名单：白名单只需要加一行就能让下一个签名漂移的 provider 隐身。
    # provider 真的不适用某一段时，正确做法是在 `PROVIDERS` 里把那一段的开关关掉
    #（`has_projection=False`，B60 就是这么处理的），而不是让它整家抛异常然后被跳过。
    if current.get("skipped"):
        print("❌ 有 provider 被跳过 —— 它们的 digest **一个都没核**（门对它们不生效）：")
        for s in current["skipped"]:
            print(f"   [{s['label']}] {s['error']}")
        print(
            "\n处置：修调用/签名让它能跑；若某一段真的不适用，"
            "在 PROVIDERS 里关掉那一段的开关（如 has_projection=False），不要让它整家抛异常。"
        )
        return 1

    registered = {p[0] for p in PROVIDERS}
    measured = {e["label"] for e in current["providers"]}
    in_baseline = {p["label"] for p in baseline.get("providers", [])}
    if registered != measured:
        print(
            f"❌ 登记 {len(registered)} 家、实际算出 {len(measured)} 家 —— "
            f"差集 {sorted(registered ^ measured)}"
        )
        return 1
    if not registered <= in_baseline:
        print(
            f"❌ 以下已登记 provider 在**基线里没有条目** ⇒ 它们的漂移永远不会被发现："
            f"{sorted(registered - in_baseline)}\n"
            "   处置：确认它们现在能算出 digest 后 `--update` 补进基线。"
        )
        return 1

    drift = _compare(current, baseline)
    if not drift:
        print(
            f"✅ golden digest 零回归：{current['digest_count']} 个 digest 逐个不变"
            f"（覆盖 {len(measured)} 家，零跳过）"
        )
        return 0

    print("❌ golden digest 发生漂移（引擎抽取改变了已交付 contract 的行为，"
          "或基线取样时间点落后于并发改动 —— 两种情况都要先排查是哪个）：")
    for d in drift:
        print(f"   [{d['label']}] {d['field']}: 基线={d['disk'][:16]} 现算={d['source'][:16]}")
    print("\n排查顺序：")
    print("  1. 🔴 查的是**整个 import 闭包**，不是 PROVIDERS 里登记的那一个模块文件：")
    print("     `git status --porcelain -- backend/app/services/workpaper_sync/`")
    print("     —— 实测教训（2026-09-30）：`[d4] sheet[d44-managed]` 漂移时，登记模块")
    print("        `phase5_d4_revenue_detail.py` **无任何未提交改动**，真因在它 import 的")
    print("        兄弟模块 `phase5_d4_adjustment_sheet.py`（`FOOTER_MARKER_D44` 从前缀")
    print("        改成完整文本）。只查登记模块会得出「它没改 ⇒ 走第 2 条 ⇒ 这是真实回归」")
    print("        的错误结论。按 sheet_key 反查产出它的模块：")
    print("        `grep -rn '<该 sheet_key>' backend/app/services/workpaper_sync/`")
    print("  2. 若闭包内有非你本次改动的未提交改动（并发会话），基线本身已过期 ——")
    print("     该改动的作者负责 `--update`；**你不要替他们更新**（那会把未提交状态固化")
    print("     进基线，他们回退时门会反向打红且归因丢失）。")
    print("  3. 要证明「我的改动与本漂移无因果」，用行级 trace 而不是看文件名：")
    print("     `sys.settrace` 包住 build_contract_payload/instrumentation_specs，")
    print("     断言你改的那个文件**零行被执行**（import 过不算 —— lazy import 会把它")
    print("     装进 sys.modules 造成假阳）。")
    print("  4. 若该 provider 的闭包正是你本次改动的对象，落全量 diff 排查：对比抽取前后的")
    print("     build_contract_payload/build_store_projection/instrumentation_spec 输出")
    print("     （Requirement 4.2）—— 这才是真实回归。")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
