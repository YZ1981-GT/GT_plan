# -*- coding: utf-8 -*-
"""Excel identity-aware **extractor** 与 materializer/rematerializer 共用 verifier（Task 37）。

spec: workpaper-html-onlyoffice-bidirectional-writeback-closure / Wave 3 Task 37
Requirements: 6.5, 6.6, 6.7, 6.8, 6.9, 6.11, 6.12, 6.15, 6.16, 6.20, 8.11, 14.11, 14.12
Properties: **P23** / **P24** / **P27** / **P29** / **P60** / **P66**

═══ 一、本模块在链条里的位置（以及**不**做什么）═══

Task 36 的 `ExcelEntryDefinitionLoader.load()` 产出 :class:`FrozenEntryDefinitions` ——
本模块的 contract/identity/adapter 身份**只**来自那个 frozen bundle，没有任何 alias
入口，也不按 `entry_id` 反查「现在该用哪个 bundle」。

本模块**先于** Task 38，因此：

* 不 import 任何 materializer/rematerializer 模块（:func:`assert_no_materializer_dependency`
  用**真实 import 图**实测这一点，而不是 grep 源码字符串）；
* 不写任何字节：openpyxl 只以 ``read_only=True`` 打开，zip 只读；
* 不 commit、不递增 revision、不切 pointer —— :class:`ExcelExtractOutcome` 是纯数据。

Task 38 反过来依赖本模块的三个 verifier（:func:`verify_roundtrip_equivalence` /
:func:`verify_formula_regions` / :func:`verify_unmanaged_regions`），并且必须经
:meth:`ExcelVerificationBundle.assert_publishable` 才能交 `ContentMutationService`
（Requirement 8.11：反读不等值或未管理区域异动时 application 失败，projection /
pointer / last-applied / client-confirmed base 一个都不许推进）。

═══ 二、identity 只走 `excel_table_sheet_association` ═══

Task 5 的真实 OO 9.4 黑盒探针**证伪**了两类锚点：``sheet_id``（OO 每次保存按 tab 顺序
重编号 ⇒ 解析到另一张 sheet）与 ``sheet_display_name``（用户可改名）。当前唯一通过的
载体锚点是 Excel Table 与其所属 sheet 的关联关系。

本模块因此：

1. sheet 定位**只**由 `xl/workbook.xml` + `xl/worksheets/*.xml` 的 ``<tableParts>`` →
   `xl/tables/tableN.xml` 关联求解（:func:`resolve_managed_region`），复用
   `excel_structure_fingerprint` 的同一份解析实现，不在这里抄第二份；
2. 运行时反读出的 ``resolved_sheet_by`` 若不是 :data:`TABLE_SHEET_ANCHOR`，抛
   :class:`ForbiddenSheetAnchorError`；
3. 「UUID 列整列被删」必须**先**归类成 :class:`IdentityCarrierMissingError`（
   Requirement 6.15 的「拒绝」形态），**再**判锚点路径 —— 顺序反了会把「列没了」报成
   「锚点用错」，真正的锚点误用分支从此不可分辨（Task 17 已实测过这个坑）。

═══ 三、五类身份/保护异常各有专属、各自可达的判据 ═══

本 spec 已经三次踩到同一个坑：多条判据共用一个 error code / conflict kind 时，靠前的
分支被短路后靠后的分支会抛同一类型把它遮蔽 ⇒ 只断言类型的守卫判 GREEN。所以：

=========================  ===========================================  =====================
形态                       判据                                          出口
=========================  ===========================================  =====================
空 row UUID                :func:`classify_empty_row_identity` 三分类     ``empty_row_identity``
                                                                        或 minted 新 ID
重复 row UUID（值相同）      同 UUID 落在 ≥2 个 Excel 行                   ``duplicate_row_identity``
重复 row UUID（值不同）      同 stable key 在多位置取到不同值                额外 ``multi_location_divergence``
已删除 UUID 复现            UUID ∈ 冻结 tombstone 清册                     ``reused_tombstoned_row_identity``
identity 列/载体缺失         Table 覆盖数据行却读不到一个 UUID               :class:`IdentityCarrierMissingError`
类型规范化失败              `merge.normalize_value` 抛错                   ``type_normalization_failure``
公式/auto-source 被改        与 frozen baseline 比对                       protected 冲突 + 专属 tamper kind
=========================  ===========================================  =====================

「重复 UUID」与「多位置异值」刻意是**两条**：前者是身份问题（复制行），后者是值问题
（连取哪个值都无法决定）。值相同的复制行只触发前者，值不同的同时触发两者，于是两条
判据都可达、都能被变异 falsify。

保护字段的 tamper 走 **projection 值**而不是旁路信号：受保护单元格的 projection 值
= 「若该格是公式则取公式文本，否则取字面量」。于是「把 `=SUM(...)` 敲成一个恰好等于
计算结果的字面量」也会让 incoming ≠ base，Task 14 的 merge 照常生成 protected 冲突
（Property 24），不需要在 merge 之外再开一条能被绕过的通路。:class:`ProtectedCellFinding`
只是把「为什么变了」分类出来供诊断与 :func:`verify_formula_regions` 使用。

═══ 四、流式与预算（Requirement 6.12 / 14.11 / Property 60）═══

* zip/压缩/展开/entry 预算全部委派 Task 11 的 :func:`validate_ooxml_artifact` ——
  它已经是「越界立即中止」的单一实现，本模块不复制阈值数字；
* 行/field 预算由 :class:`StreamingProjectionBudget` 在**每读一行/一字段时**判定，
  不是读完整表再统计：后者在 100000 行的表上已经把内存吃掉了；
* 单表按 :func:`rows_per_chunk` 分块；块大小由 `SyncLimits` 的
  ``peak_memory_budget_bytes // chunk_bytes`` **派生**，本模块不写死数字；
* projection sidecar 走 gzip **流式**写（逐块 flush），不先拼一个完整 JSON 字符串。
"""

from __future__ import annotations

import ast
import contextlib
import contextvars
import gzip
import hashlib
import io
import json
import re
import sys
import tempfile
import zipfile
from dataclasses import dataclass, field as dataclass_field
from enum import Enum
from pathlib import Path
from typing import (
    TYPE_CHECKING,
    Any,
    Final,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
    Union,
)
from xml.etree import ElementTree as ET

from openpyxl.utils import column_index_from_string, get_column_letter

from app.services.excel_metadata_sheet_policy import is_platform_metadata_sheet
from app.services.excel_structure_fingerprint import (
    GT_SYNC_SHEET_NAME,
    FingerprintError,
)
from app.services.excel_structure_fingerprint import (
    _PROTECTED_PART_PATTERNS as PROTECTED_PART_PATTERNS,
)
from app.services.excel_structure_fingerprint import (
    _normalise_part as normalise_part,
)
from app.services.excel_structure_fingerprint import (
    _parse_tables as parse_tables,
)
from app.services.excel_structure_fingerprint import (
    _parse_workbook_xml as parse_workbook_xml,
)
from app.services.workpaper_sync.adapters.base import (
    FieldValue,
    Projection,
    SubstrateRole,
    UnmanagedRegionDriftError,
    UnmanagedRegionReport,
    assert_substrate_usable,
)
from app.services.workpaper_sync.adapters.registry import (
    assert_authority_model_contract_pairing,
    assert_bundle_usable,
    assert_contract_identity_frozen,
)
from app.services.workpaper_sync.conflicts import (
    ConflictKind,
    ConflictRecord,
    SchemaAnomalyKind,
    SuggestedAction,
    ValueEnvelope,
)
from app.services.workpaper_sync.contracts import (
    ExtractCarrierTier,
    FieldMode,
    FieldSpec,
    SyncContract,
    TableSpec,
    ValueType,
    is_template_skeleton_identity,
    parse_a1_range,
)
from app.services.workpaper_sync.definitions import canonical_digest
from app.services.workpaper_sync.excel_entry_gate import (
    EntryIdentityInventory,
    FrozenEntryDefinitions,
    assert_metadata_sheet_excluded,
)

# 🔴 `excel_row_shift` 是**纯函数层**（零 I/O、零写入面、模块级只 import `models`），
#    不在 `FORBIDDEN_DOWNSTREAM_MODULES` 里 ⇒ 本模块可以依赖它而不违反
#    `assert_no_materializer_dependency`（那条禁的是 materializer / rematerializer /
#    adapters.excel 三个**写入侧**模块）。方向是 verifier → 纯函数，不是 verifier → 写入侧。
from app.services.workpaper_sync.excel_row_shift import (
    STRUCTURE_BARE_ROW_ATTRS,
    STRUCTURE_ROW_BEARING_ATTRS,
    STRUCTURE_ROW_BEARING_TEXT_TAGS,
    CompositeRowShift,
    RowShiftPlan,
    remap_a1_rows,
    unextend_total_formula_chain,
)
from app.services.workpaper_sync.formula_recompute_evidence import formula_signature
from app.services.workpaper_sync.limits import SyncLimits, load_limits

if TYPE_CHECKING:  # pragma: no cover - 仅类型；运行期 import 会成环
    # `excel_workbook_row_change` 反向 import 本模块（`_scan_row_identities` 等），
    # 所以删行载体只能做**前向引用**，不能在模块顶层真 import。
    from app.services.workpaper_sync.excel_workbook_row_change import RowDeletionShift
from app.services.workpaper_sync.merge import (
    ContractIndex,
    StructuralAnomaly,
    ValueNormalizationError,
    normalize_value,
)
from app.services.workpaper_sync.models import ArtifactKind, ArtifactState, SyncDomainError
from app.services.workpaper_sync.ooxml_security import validate_ooxml_artifact

__all__ = [
    # 异常
    "ExcelExtractError",
    "IdentityCarrierMissingError",
    "ForbiddenSheetAnchorError",
    "ManagedRegionResolutionError",
    "DynamicColumnBindingMissingError",
    "IdentityRetentionError",
    "RoundtripEquivalenceError",
    "FormulaRegionDriftError",
    "VerificationNotPassedError",
    # 常量
    "TABLE_SHEET_ANCHOR",
    "DISPROVED_SHEET_ANCHORS",
    "UNMANAGED_ASPECTS",
    "DERIVED_PARTS",
    "MINTED_ROW_IDENTITY_PREFIX",
    # 行身份
    "EmptyRowIdentityDisposition",
    "classify_empty_row_identity",
    "mint_row_identity",
    "RowIdentityScan",
    # identity inventory
    "RuntimeIdentityInventory",
    "read_runtime_identity_inventory",
    "read_runtime_binding_pairs",
    "reinject_runtime_binding_from_base_if_needed",
    "assert_identity_carriers_usable",
    "assert_identity_inventory_retained",
    "RETENTION_CHECKED_FIELDS",
    "RETENTION_EXEMPT_FIELDS",
    # 受管区域
    "ManagedRegion",
    "ExcelIdentityBinding",
    "BindingKind",
    "is_static_region",
    "match_workbook_scope_defined_names",
    "resolve_managed_region",
    "managed_tables_of",
    # 预算与分块
    "StreamingProjectionBudget",
    "rows_per_chunk",
    # 未管理区域
    "UnmanagedRegionDigest",
    "unmanaged_region_digest",
    "verify_unmanaged_regions",
    # extract
    "FormulaTamperKind",
    "ProtectedCellFinding",
    "ExtractStats",
    "ExcelExtractOutcome",
    "assert_engine_entry_definitions",
    "extract_projection",
    "workbook_read_scope",
    "release_scoped_workbooks",
    "shared_workbook_from_bytes",
    "write_projection_sidecar",
    "read_projection_sidecar",
    # verifier
    "RoundtripReport",
    "verify_roundtrip_equivalence",
    "assert_roundtrip_equivalent",
    "FormulaRegionReport",
    "verify_formula_regions",
    "assert_formula_regions_intact",
    "protected_conflicts_for_findings",
    "assert_protected_tamper_fully_reported",
    "ExcelVerificationBundle",
    "verify_before_commit",
    "assert_no_materializer_dependency",
]


# ═══════════════════════════════════════════════════════════════════════════
# 0. 常量
# ═══════════════════════════════════════════════════════════════════════════

#: Task 5 唯一通过真实 OO 9.4 探针的载体锚点。
TABLE_SHEET_ANCHOR: Final[str] = "excel_table_sheet_association"

#: Task 5 已**证伪**的两类 sheet 锚点。运行时反读命中任一即 fail closed。
DISPROVED_SHEET_ANCHORS: Final[frozenset[str]] = frozenset(
    {"sheet_id", "sheet_name", "sheet_display_name"}
)

#: minted row identity 的前缀。与 Task 17 的 `GTROW-{template}-{row:04d}` 刻意不同域，
#: 这样「运行期新分配」与「模板预生成」在审计上可分辨。
MINTED_ROW_IDENTITY_PREFIX: Final[str] = "GTROW-MINTED-"

#: 未管理区域的 aspect 顺序（报告「首个差异」时按此序）。最后一项是**catch-all**：
#: 没有它，新出现的部件类别会悄悄不被任何 aspect 覆盖 —— 那正是「只检查了列出来的东西」
#: 这类假绿的入口。
UNMANAGED_ASPECTS: Final[tuple[str, ...]] = (
    "managed_sheet_unmanaged_cells",
    "managed_sheet_structure",
    "other_sheet_parts",
    "protected_parts",
    "shared_strings_prefix",
    "workbook_and_styles",
    "relationships",
    "other_parts",
)

#: 派生缓存部件：Excel / OnlyOffice 每次保存都会重算，逐字节比对必然假红。
#: 刻意用**显式清单**而不是「凡是变了就放过」，加一项就要在这里留痕。
DERIVED_PARTS: Final[frozenset[str]] = frozenset({"xl/calcChain.xml"})

_MAIN_NS: Final[str] = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"

#: `<cols>` 里的单个 `<col .../>` 声明。属性顺序**不作假设**（OOXML 不保证顺序，
#: openpyxl / Excel / OO 三家写出来的顺序各不相同），min/max/hidden 各自单独取。
_COL_ELEMENT_RE: Final[re.Pattern[str]] = re.compile(r"<col\b[^>]*/?>")
_COL_ATTR_RE: Final[re.Pattern[str]] = re.compile(r"\b(?P<key>[A-Za-z]+)=\"(?P<value>[^\"]*)\"")

#: 受管 sheet 上要逐元素锁死的结构块。
#:
#: 前六项是原始清单（merge / 列宽隐藏 / 数据验证 / 条件格式 / 保护 / sheet 属性）。
#:
#: ═══ 后四项：`dimension` / `hyperlinks` / `autoFilter` / `rowBreaks` ══════════
#:
#: 它们在本 spec 之前**不在任何 aspect 里** —— 既不在这六个 tag 内，而受管 sheet part
#: 又被 `_classify_parts` 的 `managed_parts` 整件排除。后果不是「它们被允许改」，而是
#: 「改了没人看」：任何往受管 sheet 里插行的实现都会顺手改动它们（四项全部携带行号），
#: 而 verifier 一声不响 —— 那是假绿的入口，不是通行证。
#:
#: 补进来的顺序是刻意的（spec §Rollout 第 1 步）：**先让它们能红，再让位移函数动它们**。
#: 反过来做就等于「先改后补检查」，中间那段时间的产物无人复核。
#:
#: 实测存在性（`backend/wp_templates/` 权威模板，各自的受管 sheet）：
#:
#:   模板  受管 sheet              sheet part   dimension  hyperlinks  autoFilter  rowBreaks
#:   K11   审定表K11-1              sheet3.xml       1           1          0         0
#:   B60   B60-1工时预算与控制表      sheet2.xml       1           1          0         0
#:   D2    明细表D2-2               sheet8.xml       1           1          0         0
#:   H1    减少检查表H1-8            sheet12.xml      1           1          0         0
#:   G7    附注披露信息（国企）        sheet5.xml       1           0          0         0
#:
#: 🔴 上表 K11 一行**首版记错过两处**，已复测更正：受管 sheet 是
#:   `审定表K11-1` = `xl/worksheets/sheet3.xml`（sheet4 是「附注披露信息（上市公司）」，
#:   不是受管 sheet），且它的 `hyperlinks` 实测为 **1** 不是 0。冻结事实写错的代价不是
#:   注释不准，而是会把「该结构需不需要造注入变体」的判断整个带偏。
#:
#: ⇒ `dimension` 五个模板各 1 个、`hyperlinks` 除 G7 外各 1 个 ⇒ 这两项可直接用真实模板
#:   做非空验证；`autoFilter` / `rowBreaks` 在全部实测模板上都是 0，其判据必须用**真实
#:   模板的合法变体**（zip 级注入该元素）验证，不得手搓最小 xlsx —— 那会让判据在空集上恒真。
#:
#: 🔴 扩充本身会改变 `managed_sheet_structure` 的 digest 值与 coverage 计数。这是**预期**：
#:   digest 是比对用的中间值，before/after 两侧同时变化不影响等价性判定；受影响的只有
#:   「断言具体 coverage 数值」的用例（实测恰一处：`test_task42_h1_grouped_dynamic_pilot`
#:   的 `"managed_sheet_structure": 4` → 6）。
#:
#: Spec: excel-structural-row-insertion-and-shift-aware-verification（Requirement 1.3 / 1.4）
_SHEET_STRUCTURE_BLOCKS: Final[tuple[str, ...]] = (
    "sheetPr",
    "cols",
    "mergeCells",
    "dataValidations",
    "conditionalFormatting",
    "sheetProtection",
    # ── 本 spec 新增（Requirement 1.3）────────────────────────────
    "dimension",
    "hyperlinks",
    "autoFilter",
    "rowBreaks",
)


# ═══════════════════════════════════════════════════════════════════════════
# 1. 异常 —— 一条禁令一个类型一个 error_code
# ═══════════════════════════════════════════════════════════════════════════


class ExcelExtractError(SyncDomainError):
    """Task 37 的域基类。"""

    error_code = "excel_extract_failed"


class IdentityCarrierMissingError(ExcelExtractError):
    """identity 载体缺失（UUID 列被删、Table 不在、隐藏 metadata sheet 丢失）。

    Requirement 6.20：instrumented identity 与已验证原生锚点**均**不存在时 extract
    必须 fail closed —— 不得降级到中文标题或单元格位置猜测。
    """

    error_code = "excel_extract_identity_carrier_missing"


class ForbiddenSheetAnchorError(ExcelExtractError):
    """运行时用到了 Task 5 已证伪的 sheet 锚点（`sheet_id` / sheet 展示名）。

    与 :class:`IdentityCarrierMissingError` 严格分开：前者是「载体没了」，后者是
    「载体在但用错了定位路径」。合并成一个类型后，「用户删掉整列 UUID」会被报成锚点
    误用，而真正的锚点误用分支不可分辨（Task 17 实测）。
    """

    error_code = "excel_extract_forbidden_sheet_anchor"


class ManagedRegionResolutionError(ExcelExtractError):
    """受管区域（Table ref / sheet part / 列跨度）解析不出来或与契约不符。"""

    error_code = "excel_extract_managed_region_unresolvable"


class DynamicColumnBindingMissingError(ExcelExtractError):
    """契约声明了 `dynamic_columns` 但调用方没给 `{slot}_{seq}` → Excel 列的实测绑定。

    刻意 fail closed 而不是「按声明列右移一格猜」：猜错会把某公司的金额读到另一家
    名下，而 Requirement 6.4 明令不得用可改 label 或写死列数推 identity。
    """

    error_code = "excel_extract_dynamic_column_binding_missing"


class IdentityRetentionError(ExcelExtractError):
    """运行时 identity inventory 与 representation 冻结的预期不符（Property 66）。"""

    error_code = "excel_extract_identity_not_retained"


class RoundtripEquivalenceError(ExcelExtractError):
    """反读出的受管 projection 与期望 projection 不类型化等值（Property 29 / AC 8.11）。"""

    error_code = "excel_extract_roundtrip_not_equivalent"


class FormulaRegionDriftError(ExcelExtractError):
    """公式 / auto-source 受保护区域被改动（AC 6.6 / Property 24 的 verifier 侧）。"""

    error_code = "excel_extract_formula_region_drift"


class VerificationNotPassedError(ExcelExtractError):
    """三个 verifier 未全过就要求交 commit（AC 8.11：不得推进任何指针）。"""

    error_code = "excel_extract_verification_not_passed"


# ═══════════════════════════════════════════════════════════════════════════
# 2. 行身份：空 UUID 三分类 / 确定性 mint / 扫描结果
# ═══════════════════════════════════════════════════════════════════════════


class EmptyRowIdentityDisposition(str, Enum):
    """Requirement 6.15 对「OO 内新增动态行的空 UUID」的三种 contract 处置。"""

    #: 契约声明了行身份且删除走 tombstone ⇒ 删除被追踪，可安全分配新 ID。
    assign_new_id = "assign_new_id"
    #: 契约声明了行身份但删除策略是 reject ⇒ 该表不接受结构编辑，落结构冲突。
    structural_conflict = "structural_conflict"
    #: 契约没声明行身份（静态表）⇒ 出现空 UUID 本身就是非法 structural edit，拒绝。
    reject = "reject"


def classify_empty_row_identity(table: TableSpec) -> EmptyRowIdentityDisposition:
    """按 **contract** 判定空 row UUID 的处置，不按「看起来合理」猜。

    判据只用契约已有的两个字段（`row_identity` / `delete_policy`），不新增 schema：

    * 有 `row_identity` + `delete_policy=tombstone` → :attr:`assign_new_id`
      （tombstone 意味着删除被登记，新 ID 不可能复用已删 UUID）；
    * 有 `row_identity` + `delete_policy=reject` → :attr:`structural_conflict`
      （该表明确拒绝行级结构变更，交人工裁决）；
    * 无 `row_identity`（静态表）→ :attr:`reject`。

    三条互不重叠且都由真实契约变体触发，因此都可达、都能被变异 falsify。
    """
    if not table.has_dynamic_rows:
        return EmptyRowIdentityDisposition.reject
    if table.delete_policy is None:
        # 契约校验器的 CS-14 已强制「动态行表必须声明 delete_policy」，所以在合法契约上
        # 走不到这里 —— 走到了说明上游被绕过（手工构造的 `TableSpec`）。
        #
        # 🔴 这里**抛**而不是「保守返回 reject」：返回 reject 会让它与上一条
        # `not has_dynamic_rows` 在合法契约上完全等价 ⇒ 把 `has_dynamic_rows` 判据删掉
        # 行为不变 ⇒ 它的变异恒 GREEN（实测 M07 就是这么绿的）。抛异常让两条判据可分辨。
        raise ExcelExtractError(
            f"契约表 {table.table_key!r} 声明了 row_identity 却没有 delete_policy —— "
            "契约校验器的 CS-14 本应拦住；空 row UUID 的处置不得留给运行时猜测"
            "（Requirement 6.9 / 6.15）"
        )
    if table.delete_policy.value == "tombstone":
        return EmptyRowIdentityDisposition.assign_new_id
    return EmptyRowIdentityDisposition.structural_conflict


def mint_row_identity(
    *, table_key: str, artifact_sha256: str, excel_row: int, taken: Iterable[str]
) -> str:
    """为 OO 新增行分配**确定性**新 row identity，且永不与既有/已删 UUID 相同。

    确定性（同一 artifact + 同一行恒得同一 ID）是刻意的：同一个 operation 被 retry 时
    必须得到相同的 projection，否则「重试产生不同结果」这类最难查的问题就出现了。
    盐随碰撞次数递增，所以即使 12 位前缀撞上 `taken`（含 tombstone 清册）也能收敛。
    """
    blocked = {str(item) for item in taken}
    for salt in range(64):
        seed = f"{table_key}|{artifact_sha256}|{excel_row}|{salt}".encode("utf-8")
        candidate = MINTED_ROW_IDENTITY_PREFIX + hashlib.sha256(seed).hexdigest()[:12]
        if candidate not in blocked:
            return candidate
    raise ExcelExtractError(
        f"为 {table_key} 第 {excel_row} 行分配 row identity 连续 64 次撞上已占用集合"
        f"（{len(blocked)} 项）—— 不得复用已删除 UUID，也不得放弃分配"
    )


@dataclass(frozen=True)
class RowIdentityScan:
    """一张受管表的行身份扫描结果。**永不含数组下标**（Requirement 6.5 / Property 23）。"""

    table_key: str
    sheet_name: str
    uuid_column: str
    #: Excel 行号 → row identity（含 minted）。顺序按行号，只用于定位，不作身份。
    row_identity_by_row: Mapping[int, str]
    #: Excel 行号 → minted identity（`row_identity_by_row` 的子集）。
    minted_by_row: Mapping[int, str]
    #: 原本为空、且按契约判为 `structural_conflict` / `reject` 的行号。
    empty_rows: tuple[int, ...]
    #: row identity → 它出现的全部 Excel 行号（长度 >1 即重复）。
    rows_by_identity: Mapping[str, tuple[int, ...]]
    #: 命中冻结 tombstone 清册的 identity。
    reused_tombstones: tuple[str, ...]
    disposition: EmptyRowIdentityDisposition

    @property
    def duplicate_identities(self) -> tuple[str, ...]:
        return tuple(
            sorted(key for key, rows in self.rows_by_identity.items() if len(rows) > 1)
        )

    @property
    def ordered_identities(self) -> tuple[str, ...]:
        """按 Excel 行号排出的 identity 序列（`Projection.row_keys` 用）。

        重复 identity 只保留首次出现，避免 `row_keys` 里出现重复键。
        """
        seen: list[str] = []
        for _, identity in sorted(self.row_identity_by_row.items()):
            if identity not in seen:
                seen.append(identity)
        return tuple(seen)


def _scan_row_identities(
    *,
    table: TableSpec,
    sheet_name: str,
    uuid_column: str,
    raw_by_row: Mapping[int, str],
    artifact_sha256: str,
    tombstoned: Sequence[str],
) -> RowIdentityScan:
    """把「Excel 行号 → UUID 列原始值」投影成 :class:`RowIdentityScan`。

    空值按 :func:`classify_empty_row_identity` 处置；非空值按原值保留（**不 strip 成
    另一个值**、不按位置补齐）。已删除 UUID 的复现独立记录。
    """
    disposition = classify_empty_row_identity(table)
    tombstone_set = {str(item) for item in tombstoned}
    identity_by_row: dict[int, str] = {}
    minted: dict[int, str] = {}
    empty_rows: list[int] = []

    taken = {value for value in raw_by_row.values() if value} | tombstone_set
    for row in sorted(raw_by_row):
        value = raw_by_row[row]
        if value:
            identity_by_row[row] = value
            continue
        if disposition is EmptyRowIdentityDisposition.assign_new_id:
            new_id = mint_row_identity(
                table_key=table.table_key,
                artifact_sha256=artifact_sha256,
                excel_row=row,
                taken=taken,
            )
            taken.add(new_id)
            identity_by_row[row] = new_id
            minted[row] = new_id
        else:
            empty_rows.append(row)

    rows_by_identity: dict[str, list[int]] = {}
    for row, identity in sorted(identity_by_row.items()):
        rows_by_identity.setdefault(identity, []).append(row)

    reused = tuple(sorted(set(identity_by_row.values()) & tombstone_set))
    return RowIdentityScan(
        table_key=table.table_key,
        sheet_name=sheet_name,
        uuid_column=uuid_column,
        row_identity_by_row=dict(sorted(identity_by_row.items())),
        minted_by_row=dict(sorted(minted.items())),
        empty_rows=tuple(empty_rows),
        rows_by_identity={k: tuple(v) for k, v in sorted(rows_by_identity.items())},
        reused_tombstones=reused,
        disposition=disposition,
    )


# ═══════════════════════════════════════════════════════════════════════════
# 3. 受管区域绑定与解析（只走 excel_table_sheet_association）
# ═══════════════════════════════════════════════════════════════════════════


class BindingKind(Enum):
    """受管区绑定的锚点类型 —— 显式分派判据（DEC-6 / Property 5）。

    * :attr:`excel_table` —— 既有默认：Excel Table displayName 锚点 + 隐藏 UUID 列，
      承载动态行区域（D4-1/2/9/34/36…）。
    * :attr:`static_region` —— 本 spec 新增：workbook-scope definedName 锚点，承载
      「只有绝对坐标 static cell、无动态行/无 UUID 列」的纯静态受管区（D4-33/D4-8）。

    🔴 D4-29 转置表**不**在本 enum 里 —— 它不构造 :class:`ExcelIdentityBinding`，而是走
    observer 的 anchor payload 直接标 ``transposed``（另一套机制，语义是「列=entity
    行=字段」）。本 enum 只区分「经 ExcelIdentityBinding 落盘」的两种受管区。

    分派**必须**据 :meth:`ExcelIdentityBinding.kind`（= `defined_name` 字段是否存在），
    **禁止**据「`uuid_column` 是否为空」隐式判断：合法动态 binding 永远有 uuid_column，
    但「按 uuid_column 缺失分派」在未来动态 binding 出现边界态时会误判（Property 5 变异守卫）。
    """

    excel_table = "excel_table"
    static_region = "static_region"


@dataclass(frozen=True)
class ExcelIdentityBinding:
    """representation 固定下来的 Excel identity 绑定。

    这些值属于**表示层身份**（写在 `_GT_SYNC` runtime binding 与 instrumentation
    definition 里），不是语义契约的一部分，所以不放进 `SyncContract`。调用方从
    application/representation 冻结的 bundle 取出后原样传进来 —— 本模块不去 registry
    现查，也不接受「留空就按当前 alias 取」。

    ═══ 两种形态（:attr:`kind` 分派）═══

    * **动态**（:attr:`BindingKind.excel_table`）：`table_name`（Excel Table displayName）
      + `uuid_column`（隐藏 row UUID 列）必填；`defined_name` 必空。
    * **静态**（:attr:`BindingKind.static_region`）：`defined_name`（workbook-scope
      definedName）必填；`table_name` / `uuid_column` 必空（纯静态区无 Excel Table、无
      UUID 列）。

    kind 由 `defined_name` 字段是否存在决定（见 :class:`BindingKind` 的分派铁律）。
    `table_name` / `uuid_column` 的默认值改为 `""` 以允许静态构造省略；动态路径的非空
    强校验从「参数必填」下沉到 :meth:`__post_init__` 的动态分支断言，**校验强度不变**。
    """

    #: 受管表在契约里的 `table_key`。绑定与契约表一一对应。两种形态都必填。
    table_key: str
    #: Excel Table displayName（动态区唯一通过探针的区域边界锚点）。静态区必空。
    table_name: str = ""
    #: 隐藏 row UUID 列列标。静态区必空。
    uuid_column: str = ""
    #: workbook-scope definedName（静态受管区的区域边界锚点，如 GT_MANAGED_REGION_D433）。
    #: 动态区必空。它的存在与否即 :meth:`kind` 分派判据。
    defined_name: str = ""
    metadata_sheet: str = GT_SYNC_SHEET_NAME
    defined_name_prefix: str = "GT_"
    #: 该 entry 已 tombstone 的 row identity 清册（Requirement 6.15：不得复用）。
    tombstoned_row_keys: tuple[str, ...] = ()
    #: `table_key` → (`{slot}_{seq}` → Excel 列标) 的实测绑定。契约声明 dynamic_columns
    #: 的表必须给，否则 :class:`DynamicColumnBindingMissingError`。
    dynamic_column_columns: Mapping[str, Mapping[str, str]] = dataclass_field(
        default_factory=dict
    )

    @property
    def kind(self) -> BindingKind:
        """静态（有 defined_name）/ 动态（无）—— 下游分派唯一判据。"""
        return (
            BindingKind.static_region
            if str(self.defined_name or "").strip()
            else BindingKind.excel_table
        )

    def __post_init__(self) -> None:
        if str(self.defined_name or "").strip():
            # ── 静态分支：defined_name 必填，table_name/uuid_column 必空（防 kind 混填）──
            if str(self.table_name or "").strip() or str(self.uuid_column or "").strip():
                raise ManagedRegionResolutionError(
                    "static ExcelIdentityBinding 不得同时声明 table_name/uuid_column"
                    " —— kind 混填（静态区无 Excel Table、无 UUID 列）"
                )
            for name, value in (
                ("defined_name", self.defined_name),
                ("table_key", self.table_key),
                ("metadata_sheet", self.metadata_sheet),
            ):
                if not str(value or "").strip():
                    raise ManagedRegionResolutionError(
                        f"static ExcelIdentityBinding.{name} 不得为空"
                        " —— frozen identity 必须显式"
                    )
            return
        # ── 动态分支（原样，零改：table_name/uuid_column 强校验保留）──
        for name, value in (
            ("table_name", self.table_name),
            ("uuid_column", self.uuid_column),
            ("table_key", self.table_key),
            ("metadata_sheet", self.metadata_sheet),
        ):
            if not str(value or "").strip():
                raise ManagedRegionResolutionError(
                    f"ExcelIdentityBinding.{name} 不得为空 —— frozen identity 必须显式"
                )
        try:
            column_index_from_string(self.uuid_column)
        except ValueError as exc:
            raise ManagedRegionResolutionError(
                f"ExcelIdentityBinding.uuid_column 形态非法: {self.uuid_column!r}"
            ) from exc


def is_static_region(binding: ExcelIdentityBinding) -> bool:
    """binding 是否为静态受管区（DEC-6 显式判据）。"""
    return binding.kind is BindingKind.static_region


@dataclass(frozen=True)
class ManagedRegion:
    """受管矩形区域 + 它所在的 sheet part。全部由 Table 关联求得，不含展示名判据。"""

    table_key: str
    table_name: str
    sheet_name: str
    sheet_part: str
    table_ref: str
    first_row: int
    last_row: int
    first_column: str
    last_column: str
    uuid_column: str

    @property
    def row_span(self) -> range:
        return range(self.first_row, self.last_row + 1)

    def contains_column(self, column: str) -> bool:
        return (
            column_index_from_string(self.first_column)
            <= column_index_from_string(column)
            <= column_index_from_string(self.last_column)
        )


def _sheet_part_map(zf: zipfile.ZipFile) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """`(sheets, defined_names)` —— 复用 `excel_structure_fingerprint` 的同一份解析。

    不用 openpyxl：这里只要磁盘上的原始 sheet/rel/definedName 事实，openpyxl 会丢属性。
    也不在本模块抄一份 XML 解析 —— 抄一份就是第二真源。

    结果在 :func:`workbook_read_scope` 内按文件身份记忆化：真库 D4 一次 extract 有 78 个
    binding 各调一次 `resolve_managed_region`，每次都重解一遍 `xl/workbook.xml` + rels
    （需求 2.1 说的「同一份字节读一遍就够」）。
    """
    return scoped_parse_memo(
        "workbook_xml", _zip_identity(zf), lambda: parse_workbook_xml(zf)
    )


def _tables_of(zf: zipfile.ZipFile) -> list[dict[str, Any]]:
    """Excel Table 清册 —— 与 :func:`_sheet_part_map` 同一条记忆化理由，量更大。

    `parse_tables` 要把**每一张** sheet part 都读出来找 `<tableParts>`（D4 有 46 张），
    单次 ~30ms；78 个 binding 各调一次 = 实测 cProfile 累计 2.2s。字节不变 ⇒ 结果不变。

    `sheets` 刻意**不**作参数：记忆化键只含 zip 身份，若允许调用方另外递一份 `sheets`
    进来，两个不同的 `sheets` 就会命中同一个缓存项（拿到别人那份的结果）。这里自己从
    :func:`_sheet_part_map` 取（它本身也记忆化 ⇒ 不多付一次解析），把那种误用变成不可能。
    """
    sheets, _ = _sheet_part_map(zf)
    return scoped_parse_memo(
        "tables", _zip_identity(zf), lambda: parse_tables(zf, sheets)
    )


def resolve_managed_region(
    zf: zipfile.ZipFile, *, contract: SyncContract, binding: ExcelIdentityBinding
) -> ManagedRegion:
    """由 **Excel Table ↔ sheet 关联**求受管区域；命中 0 或 >1 个同名 Table 都 fail closed。

    * 0 个 → :class:`IdentityCarrierMissingError`（区域边界锚点没了，禁止按中文表头猜）；
    * >1 个 → :class:`ManagedRegionResolutionError`（同一 displayName 落在多张 sheet 上，
      连「哪一份是受管区域」都无法确定；上游 `identity_inventory` 用 `next(...)` 取第一个
      是 fail-open，本模块不复制那个行为）。

    静态受管区（:attr:`BindingKind.static_region`）走 :func:`_resolve_static_region`
    —— 锚点是 workbook-scope definedName，不经 Excel Table。
    """
    if is_static_region(binding):
        return _resolve_static_region(zf, contract=contract, binding=binding)
    sheets, _ = _sheet_part_map(zf)
    tables = _tables_of(zf)
    matched = [
        t
        for t in tables
        if binding.table_name in (t.get("name"), t.get("display_name"))
    ]
    if not matched:
        raise IdentityCarrierMissingError(
            f"Excel Table {binding.table_name!r} 反读不到（实测 Table: "
            f"{[t.get('display_name') for t in tables]}）—— 它是 sheet 改名后唯一可用的"
            "区域边界锚点，缺它即无锚点可用，extract 必须 fail closed"
            "（Requirement 6.20）"
        )
    if len(matched) > 1:
        raise ManagedRegionResolutionError(
            f"Excel Table {binding.table_name!r} 在 {len(matched)} 张 sheet 上都存在"
            f"（{[t.get('sheet') for t in matched]}）—— 受管区域不唯一，禁止取第一个继续"
        )
    table = matched[0]
    ref = str(table.get("ref") or "")
    if not ref:
        raise ManagedRegionResolutionError(
            f"Excel Table {binding.table_name!r} 没有 ref —— 受管行区间无法确定"
        )
    first_col, first_row, last_col, last_row = parse_a1_range(
        ref, location=f"table[{binding.table_name}].ref"
    )
    sheet_name = str(table.get("sheet") or "")
    sheet = next((s for s in sheets if s["name"] == sheet_name), None)
    if sheet is None:
        raise ManagedRegionResolutionError(
            f"Table {binding.table_name!r} 声明的 sheet {sheet_name!r} 不在 workbook 清册里"
        )
    sheet_part = normalise_part(sheet["rel_target"])
    if sheet_part not in zf.namelist():
        raise ManagedRegionResolutionError(
            f"受管 sheet part {sheet_part!r} 不在 zip 里"
        )
    if is_platform_metadata_sheet(sheet_name):
        raise ManagedRegionResolutionError(
            f"受管 Table 落在平台隐藏 metadata sheet {sheet_name!r} 上 —— "
            "隐藏元数据表永不得作为受管业务 sheet（Requirement 6.13 / 6.17）"
        )
    declared = _contract_table(contract, binding.table_key)
    if declared is None:
        raise ManagedRegionResolutionError(
            f"契约 {contract.contract_id} 没有 table_key={binding.table_key!r} —— "
            "identity 绑定与契约表必须一一对应"
        )
    region = ManagedRegion(
        table_key=binding.table_key,
        table_name=binding.table_name,
        sheet_name=sheet_name,
        sheet_part=sheet_part,
        table_ref=ref,
        first_row=first_row,
        last_row=last_row,
        first_column=first_col,
        last_column=last_col,
        uuid_column=binding.uuid_column,
    )
    if not region.contains_column(binding.uuid_column):
        raise ManagedRegionResolutionError(
            f"隐藏 UUID 列 {binding.uuid_column} 落在 Table ref {ref} 的列跨度之外 —— "
            "identity 列必须被 Table 覆盖，否则插删行时会与数据行错位"
        )
    return region


def _split_defined_name_ref(ref: str) -> tuple[str, str]:
    """把 definedName ref `'工作表'!$C$10:$M$41` 拆成 `(sheet_name, "C10:M41")`。

    definedName 的 ref 带 sheet 前缀（可能加单引号）与 `$` 绝对符，而
    :func:`parse_a1_range` 只吃纯 `C10:M41`。这里做**唯一**一次剥离，不在别处重写。
    """
    raw = str(ref or "").strip()
    if "!" not in raw:
        raise ManagedRegionResolutionError(
            f"静态受管区 definedName ref 缺 sheet 前缀: {ref!r}"
        )
    sheet_part_raw, a1 = raw.rsplit("!", 1)
    sheet_name = sheet_part_raw.strip()
    if sheet_name.startswith("'") and sheet_name.endswith("'"):
        sheet_name = sheet_name[1:-1].replace("''", "'")
    a1_clean = a1.replace("$", "")
    return sheet_name, a1_clean


def match_workbook_scope_defined_names(
    defined_names: Iterable[Mapping[str, Any]], name: str
) -> list[Mapping[str, Any]]:
    """筛出名字匹配的 **workbook-scope** definedName（判据单源）。

    workbook-scope 判据 = `scope is None`（`_parse_workbook_xml` 对 localSheetId 会填
    具体 sheet 名）；名字匹配大小写不敏感（同 D4-29 纪律）。

    只做筛选**不抛异常**：0 命中 / >1 命中各自的语义（缺锚点 vs 锚点不唯一）由调用方
    按自己的错误契约裁决 —— extract 侧抛 :class:`IdentityCarrierMissingError` /
    :class:`ManagedRegionResolutionError`，observer 侧抛 ``ValueError``（被转译为
    ``ObservedIdentityDriftError``）。把抛错留给调用方是为了让这次收口**零行为变化**。

    ⚠️ D4-29 的 `phase5_d4_29_customer_detail.resolve_managed_sheet` 走 openpyxl
    `wb.defined_names` 而不是 `_parse_workbook_xml` 的 dict 清册，形态不同（不是
    `Mapping`），**不**收口进来。
    """
    target = str(name).lower()
    return [
        d
        for d in defined_names
        if str(d.get("name") or "").lower() == target and d.get("scope") is None
    ]


def _resolve_static_region(
    zf: zipfile.ZipFile, *, contract: SyncContract, binding: ExcelIdentityBinding
) -> ManagedRegion:
    """由 **workbook-scope definedName** 求静态受管区（Requirement 2）。

    锚点是磁盘上可校验的 definedName（OO 改 sheet 名不动它），不经 Excel Table、无 UUID 列。
    命中 0 / >1 / 落隐藏 metadata sheet 都 fail-closed，与 Excel Table 分支同构。
    """
    sheets, defined_names = _sheet_part_map(zf)
    # workbook-scope + 大小写不敏感名字匹配的判据单源在 match_workbook_scope_defined_names，
    # 这里只按 extract 侧错误契约裁决 0 / >1 命中。
    matched = match_workbook_scope_defined_names(defined_names, binding.defined_name)
    if not matched:
        raise IdentityCarrierMissingError(
            f"静态受管区 definedName {binding.defined_name!r} 反读不到（实测 workbook-scope "
            f"names: {[d.get('name') for d in defined_names if d.get('scope') is None]}）—— "
            "它是纯静态 sheet 唯一可用的区域边界锚点，缺它即无锚点可用，必须 fail closed"
        )
    if len(matched) > 1:
        raise ManagedRegionResolutionError(
            f"静态受管区 definedName {binding.defined_name!r} 命中 {len(matched)} 个 —— "
            "受管区不唯一，禁止取第一个继续"
        )
    ref = str(matched[0].get("ref") or "")
    if not ref:
        raise ManagedRegionResolutionError(
            f"静态受管区 definedName {binding.defined_name!r} 没有 ref —— 受管区间无法确定"
        )
    sheet_name, a1 = _split_defined_name_ref(ref)
    first_col, first_row, last_col, last_row = parse_a1_range(
        a1, location=f"definedName[{binding.defined_name}].ref"
    )
    sheet = next((s for s in sheets if s["name"] == sheet_name), None)
    if sheet is None:
        raise ManagedRegionResolutionError(
            f"静态受管区 definedName 指向的 sheet {sheet_name!r} 不在 workbook 清册里"
        )
    if is_platform_metadata_sheet(sheet_name):
        raise ManagedRegionResolutionError(
            f"受管静态区落在平台隐藏 metadata sheet {sheet_name!r} 上 —— "
            "隐藏元数据表永不得作为受管业务 sheet"
        )
    sheet_part = normalise_part(sheet["rel_target"])
    if sheet_part not in zf.namelist():
        raise ManagedRegionResolutionError(
            f"受管静态区 sheet part {sheet_part!r} 不在 zip 里"
        )
    if _contract_table(contract, binding.table_key) is None:
        raise ManagedRegionResolutionError(
            f"契约 {contract.contract_id} 没有 table_key={binding.table_key!r} —— "
            "identity 绑定与契约表必须一一对应"
        )
    # 🔴 静态区 uuid_column="" —— 下游按 kind 分派不访问它；不执行 contains_column(uuid) 校验。
    return ManagedRegion(
        table_key=binding.table_key,
        table_name="",
        sheet_name=sheet_name,
        sheet_part=sheet_part,
        table_ref=a1,
        first_row=first_row,
        last_row=last_row,
        first_column=first_col,
        last_column=last_col,
        uuid_column="",
    )


def _contract_table(contract: SyncContract, table_key: str) -> TableSpec | None:
    for sheet in contract.sheets:
        for table in sheet.tables:
            if table.table_key == table_key:
                return table
    return None


def managed_tables_of(
    contract: SyncContract, *, binding: ExcelIdentityBinding
) -> tuple[TableSpec | None, tuple[TableSpec, ...]]:
    """`(动态表, 静态表清册)` —— 都必须落在 `binding.table_key` 所在的那张 sheet 上。

    ═══ 静态受管区（:attr:`BindingKind.static_region`）═══

    纯静态 sheet（D4-33/D4-8）无任何动态行表 —— 本函数对静态 binding 返回
    ``(None, statics)``：动态表位置为 ``None``（静态区无 Excel Table 载体），``statics`` 为
    本 sheet 全部 `has_dynamic_rows == False` 的表。**不执行**动态路径的
    ``if not dynamic.has_dynamic_rows: raise`` —— 那条判据只对动态 binding 成立。
    调用方（`_managed_coordinates` / `_needed_columns_and_rows` / `extract_projection` /
    `plan_managed_writes`）在拿返回值前必须先 :func:`is_static_region` 分派，静态分支不访问
    ``dynamic``（为 ``None``）。

    一份审定表契约通常是「一张动态行表 + 若干静态格块（TB 数据 / 差异 / 合计）」。动态表
    由 Excel Table 锚点定界，静态块靠**同一张 sheet** 上的固定行列定位（它们没有行身份，
    也就不需要 Table 锚点）。

    ═══ 同 sheet 多动态区（D4-1 主营/其他、D4-9 本期/上期）═══

    一张受管 sheet 上可以有 **N 张动态行表**，每张各有**自己的** :class:`ExcelIdentityBinding`
    （Table 名 / UUID 列各异，如 D4-1 主营 UUID 列 W、其他 UUID 列 X）。adapter 层
    (:meth:`ExcelSyncAdapter.extract`) 会 `for binding in self._all_bindings()` **逐 binding
    各调一次** :func:`extract_projection`（内部即调本函数），再 `_merge_projections` 合并 ——
    也就是说本函数**一次只处理一个 binding**，同 sheet 的其它动态表属于**兄弟 binding**，
    会在它们各自那一趟被单独解析。因此：

    * 本 binding 的动态表 = 与 `binding.table_key` 匹配的那张（不变）；
    * 同 sheet 其它**动态**表 = 兄弟 binding 的地盘，**跳过**（既不当本 binding 的表返回，
      也**不再 fail closed**）—— 原实现把兄弟动态表硬判成「未绑定的第二动态表」是错的：
      它其实**已被绑定**，只是在另一趟。

    ═══ fail-closed 迁移到看得见全部 binding 的上游 ═══

    「每张动态表都必须有 binding」这条不变式，本函数（只看一个 binding）**无法**独立校验。
    它由**看得见全部 binding 的上游**保证：`projection_first_publication.
    _align_specs_to_sibling_tables` 强制 `row_oriented_sheets` 的行 table 总数 ==
    `instrumentation_specs` 数（数 table 不数 sheet），并做 spec↔table **双射**校验
    （没有 table 被两个 spec 争用、没有 table 无 spec 认领），任一违背 fail-closed。因此
    「同 sheet 的某张动态表压根没有 binding」在 publish/attach 阶段就已被拒，本函数据此
    可以安全跳过兄弟动态表而不漏掉真正未绑定的表。

    ═══ 静态表归属 ═══

    静态表（无 `row_identity`）不像动态表那样按 binding 一一切分 —— 它们没有行身份，
    每个 binding 都把它们纳入本 sheet 的受管坐标（:func:`_managed_coordinates`）。这是
    **安全方向**：静态格被**每个** binding 都当受管 ⇒ 没有任何一趟会把它误判成 unmanaged
    drift；:func:`_merge_projections` 对相同静态 key 幂等（后写覆盖等值），不会双计。
    D4-1 本 sheet **0 张静态表**（footer 走 tb_check + formula_mask，非 TableSpec），所以
    这条对 D4-1 是空操作；对 D4-9「本期/上期动态 + 合计静态」这类，合计静态被两 binding
    共同持有、既不丢也不漂移。
    """
    sheet = next(
        (
            s
            for s in contract.sheets
            for t in s.tables
            if t.table_key == binding.table_key
        ),
        None,
    )
    if sheet is None:
        raise ManagedRegionResolutionError(
            f"契约 {contract.contract_id} 没有 table_key={binding.table_key!r} —— "
            "identity 绑定与契约表必须一一对应"
        )
    if is_static_region(binding):
        # ── 静态路径：本 sheet 全部静态表都是受管静态块，无动态表 ──
        target = next(t for t in sheet.tables if t.table_key == binding.table_key)
        if target.has_dynamic_rows:
            raise ManagedRegionResolutionError(
                f"static binding.table_key={binding.table_key!r} 指向了动态表（有 "
                "row_identity）—— kind 与契约不符（静态 binding 只能锚定纯静态表）"
            )
        statics = tuple(t for t in sheet.tables if not t.has_dynamic_rows)
        if not statics:
            raise ManagedRegionResolutionError(
                f"static binding.table_key={binding.table_key!r} 所在 sheet 无静态表 —— "
                "kind 与契约不符"
            )
        return None, statics
    dynamic = next(t for t in sheet.tables if t.table_key == binding.table_key)
    if not dynamic.has_dynamic_rows:
        raise ManagedRegionResolutionError(
            f"binding.table_key={binding.table_key!r} 指向的契约表没有 row_identity —— "
            "Excel Table 锚点只用于定界动态行区域"
        )
    statics: list[TableSpec] = []
    for table in sheet.tables:
        if table.table_key == dynamic.table_key:
            continue
        if table.has_dynamic_rows:
            # 同 sheet 的其它动态表属于**兄弟 binding**（各有自己的 Table/UUID 列），
            # 会在 adapter.extract 的另一趟被单独解析 —— 本趟跳过，不当本 binding 的表、
            # 也不 fail closed。「每张动态表都有 binding」由上游 bijection 校验保证
            # （_align_specs_to_sibling_tables：行 table 总数 == specs 数 + spec↔table 双射）。
            continue
        statics.append(table)
    # 其它 sheet 的表由各自 binding / sibling_bindings 覆盖；此处只解析本 sheet。
    return dynamic, tuple(statics)





# ═══════════════════════════════════════════════════════════════════════════
# 4. 运行时 identity inventory 与保留门（Requirement 6.15/6.16/6.20 · Property 66）
# ═══════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class RuntimeIdentityInventory:
    """extract 当次从 artifact 反读出的 identity 清册。

    与 Task 36 的 :class:`EntryIdentityInventory`（representation 冻结的**预期**）同构，
    :func:`assert_identity_inventory_retained` 逐项比对二者 —— 那就是 Property 66 在
    engine 侧的判据：任一载体缺失即阻断 engine gate。
    """

    hidden_sheet_present: bool
    hidden_sheet_is_hidden: bool
    excluded_from_business_enumeration: bool
    defined_names: tuple[str, ...]
    table_present: bool
    table_ref: str
    table_sheet: str
    resolved_sheet_by: str | None
    uuid_column: str
    uuid_column_hidden: bool
    #: Excel 行号（字符串）→ row identity。**与 Task 36
    #: `EntryIdentityInventory.row_uuids` 同向**（行号在键）—— 反向存会让两侧 digest
    #: 永远不可能相等，比对退化成恒不通过。
    row_uuids: Mapping[str, str]
    duplicate_row_uuids: tuple[str, ...]
    empty_row_uuids: tuple[str, ...]
    business_sheets: tuple[str, ...]

    @property
    def digest_input(self) -> Mapping[str, Any]:
        """与 Task 36 `EntryIdentityInventory.inventory_digest_input` **同构**。

        同构不是巧合：representation 上记的 `identity_inventory_sha256` 是用那一份算的，
        运行时若换一种结构算 digest，两边永远不可能相等 ⇒ 比对退化成恒不通过。
        """
        return {
            "defined_names": sorted(self.defined_names),
            "row_uuids": dict(sorted(self.row_uuids.items())),
            "table_ref": self.table_ref,
        }

    @property
    def inventory_digest(self) -> str:
        return canonical_digest(self.digest_input)

    @property
    def identities(self) -> frozenset[str]:
        return frozenset(self.row_uuids.values())


def _hidden_columns_of(zf: zipfile.ZipFile, part: str, *, limits: SyncLimits) -> frozenset[str]:
    """从 sheet part 的 `<cols>` 块读被隐藏的列（有界流式，不建 DOM）。

    `<cols>` 在 `<sheetData>` **之前**，因此按块读到 `<sheetData` 就停 —— 对 100000 行的
    sheet 也只读前几十 KB。读不到 `<cols>` 时返回空集（=「没有隐藏列」），调用方据此
    对「UUID 列未隐藏」fail closed；这条方向是安全的（缺信息 ⇒ 判不通过）。
    """
    prefix = bytearray()
    with zf.open(part, "r") as src:
        while len(prefix) < limits.chunk_bytes * 8:
            chunk = src.read(limits.chunk_bytes)
            if not chunk:
                break
            prefix.extend(chunk)
            if b"<sheetData" in prefix:
                break
    text = prefix.decode("utf-8", errors="replace")
    head = text.split("<sheetData", 1)[0]
    hidden: set[str] = set()
    for element in _COL_ELEMENT_RE.finditer(head):
        attrs = {
            m.group("key"): m.group("value")
            for m in _COL_ATTR_RE.finditer(element.group(0))
        }
        if attrs.get("hidden") not in ("1", "true"):
            continue
        try:
            low = int(attrs["min"])
            high = int(attrs["max"])
        except (KeyError, ValueError):
            continue
        for index in range(low, high + 1):
            hidden.add(get_column_letter(index))
    return frozenset(hidden)


def read_runtime_identity_inventory(
    zf: zipfile.ZipFile,
    *,
    region: ManagedRegion,
    binding: ExcelIdentityBinding,
    raw_uuid_by_row: Mapping[int, str],
    limits: SyncLimits,
) -> RuntimeIdentityInventory:
    """反读三类载体的运行时清册。

    ``resolved_sheet_by`` 恒为 :data:`TABLE_SHEET_ANCHOR` 或 ``None``：本函数结构上
    只有 Table 关联一条求解路径（`region` 已由 :func:`resolve_managed_region` 求出），
    于是「用了被证伪的锚点」在这里**构造上不可能** —— 判据由
    :func:`assert_identity_carriers_usable` 对任意来源的 inventory 施加，那样两条分支
    都可达。
    """
    sheets, defined_names = _sheet_part_map(zf)
    meta = next((s for s in sheets if s["name"] == binding.metadata_sheet), None)
    visible = [s["name"] for s in sheets if s["state"] == "visible"]
    business = tuple(name for name in visible if not is_platform_metadata_sheet(name))
    names = tuple(
        sorted(
            d["name"]
            for d in defined_names
            if str(d["name"]).startswith(binding.defined_name_prefix)
        )
    )
    hidden_cols = _hidden_columns_of(zf, region.sheet_part, limits=limits)
    non_empty = {row: value for row, value in raw_uuid_by_row.items() if value}
    values = list(non_empty.values())
    return RuntimeIdentityInventory(
        hidden_sheet_present=meta is not None,
        hidden_sheet_is_hidden=bool(meta and meta["state"] in ("hidden", "veryHidden")),
        excluded_from_business_enumeration=binding.metadata_sheet not in business,
        defined_names=names,
        table_present=True,
        table_ref=region.table_ref,
        table_sheet=region.sheet_name,
        resolved_sheet_by=TABLE_SHEET_ANCHOR if non_empty else None,
        uuid_column=region.uuid_column,
        uuid_column_hidden=region.uuid_column in hidden_cols,
        row_uuids={str(row): value for row, value in sorted(non_empty.items())},
        duplicate_row_uuids=tuple(
            sorted({v for v in values if values.count(v) > 1})
        ),
        empty_row_uuids=tuple(
            str(row) for row in sorted(raw_uuid_by_row) if not raw_uuid_by_row[row]
        ),
        business_sheets=business,
    )


def assert_identity_carriers_usable(
    inventory: RuntimeIdentityInventory, *, contract: SyncContract, entry_id: str
) -> ExtractCarrierTier:
    """运行时载体准入门，返回 extract 实际用的载体层级（Requirement 6.20）。

    🔴 判定顺序不可交换，理由与 Task 17 `read_back_identity` 同源：

    1. **载体缺失优先**（隐藏 metadata sheet / defined name / Table / UUID 列）——
       这是 Requirement 6.15 的「用户删除 identity 列 ⇒ 拒绝」形态；
    2. **再判锚点路径**：`resolved_sheet_by` 不是 Table 关联即
       :class:`ForbiddenSheetAnchorError`。

    反过来写时，「整列 UUID 被删」（`resolved_sheet_by is None`）会先撞上锚点判据，被报成
    「锚点用错」，于是真正的锚点误用分支不可分辨、它的变异恒 GREEN。
    """
    where = f"entry {entry_id}"
    if not inventory.hidden_sheet_present or not inventory.hidden_sheet_is_hidden:
        raise IdentityCarrierMissingError(
            f"{where}: 隐藏 metadata sheet 反读失败（present="
            f"{inventory.hidden_sheet_present} is_hidden={inventory.hidden_sheet_is_hidden}）"
            " —— instrumented identity 载体缺失，extract fail closed"
        )
    if not inventory.excluded_from_business_enumeration:
        raise IdentityCarrierMissingError(
            f"{where}: 隐藏 metadata sheet 未被业务 sheet 枚举排除（Requirement 6.17）"
        )
    if not inventory.defined_names:
        raise IdentityCarrierMissingError(
            f"{where}: 一个 `{'GT_'}` defined name 都没反读到 —— 区域锚点缺失"
        )
    if not inventory.table_present or not inventory.table_ref:
        raise IdentityCarrierMissingError(
            f"{where}: Excel Table 反读不到（table_ref={inventory.table_ref!r}）"
        )
    dynamic_tables = [
        (sheet.sheet_key, table.table_key)
        for sheet in contract.sheets
        for table in sheet.tables
        if table.has_dynamic_rows
    ]
    if dynamic_tables and inventory.resolved_sheet_by is None:
        # 🔴 **报当前 binding 的真实身份，不报「契约首张表」**。
        #    判定量是本次 `inventory`（单个 binding 的反读结果）；此前这里打印的是
        #    `dynamic_tables[0]` —— D4 契约的第 0 项恒为 `d42-managed/revenue_detail_rows`，
        #    于是**无论哪个 binding 失败，文案都指向 D4-2**。真栈上真正失败的是 D4-1 其他区
        #    （`table_ref='A14:X17' uuid_col='X'`），排查因此先绕去查 D4-2 的 identity 列
        #    （查完是好的），白走一圈。错误信息指错对象，比信息少更贵。
        raise IdentityCarrierMissingError(
            f"{where}: 受管区 sheet={inventory.table_sheet!r} "
            f"table_ref={inventory.table_ref!r} uuid_col={inventory.uuid_column!r} "
            f"在 Table ref 覆盖的行区间内一个 row identity 都没反读到"
            f"（空 UUID 行 {len(inventory.empty_row_uuids)} 个）—— 对应 Requirement 6.15 的"
            "「用户删除 identity 列」形态，contract 处置为拒绝，不得按中文表头或位置猜"
            "（Requirement 6.20）。"
            "⚠️ 也可能是 **Table ref 与实际数据行错位**（同 sheet 多受管区时上区插行后未同步"
            "维护下区 ref），那时 identity 列本身是好的 —— 排查请先比对 ref 区间与真实 UUID 行号，"
            f"不要只看列是否存在。契约声明动态行的表共 {len(dynamic_tables)} 张。"
        )
    if (
        inventory.resolved_sheet_by is not None
        and inventory.resolved_sheet_by != TABLE_SHEET_ANCHOR
    ):
        raise ForbiddenSheetAnchorError(
            f"{where}: UUID 列的 sheet 由 {inventory.resolved_sheet_by!r} 解析 —— "
            f"生产反读只能走 {TABLE_SHEET_ANCHOR}；"
            f"{sorted(DISPROVED_SHEET_ANCHORS)} 已被 Task 5 真实 OO 9.4 探针证伪"
        )
    if dynamic_tables and not inventory.uuid_column_hidden:
        raise IdentityCarrierMissingError(
            f"{where}: row UUID 列 {inventory.uuid_column} 未隐藏 —— 隐藏 identity 列"
            "一旦可见就会被审计师当业务列编辑"
        )
    assert_metadata_sheet_excluded(inventory.business_sheets, where=where)
    return (
        ExtractCarrierTier.instrumented_identity
        if inventory.resolved_sheet_by == TABLE_SHEET_ANCHOR
        else ExtractCarrierTier.native_structural_anchor
    )


def _column_span_of(table_ref: str, *, where: str) -> tuple[str, str]:
    first_col, _, last_col, _ = parse_a1_range(table_ref, location=where)
    return (first_col, last_col)


#: :func:`assert_identity_inventory_retained` 逐条比对的 `EntryIdentityInventory` 字段。
#:
#: 与 :data:`RETENTION_EXEMPT_FIELDS` 的并集**必须**等于 `EntryIdentityInventory` 的全部
#: 字段 —— 守卫据此断言。这样往那个 dataclass 加字段时必须显式裁决「它参不参与保留判据」，
#: 而不是悄悄漏掉一项（「逐条清单漏项」是本模块唯一可能的漏检形态；用一个总 digest 兜底
#: 在**子集语义**下做不到：`expected ⊆ observed` 无法表达成两个 digest 相等，硬写出来
#: 就是与逐条判据同义反复的自证式判据）。
RETENTION_CHECKED_FIELDS: Final[tuple[str, ...]] = (
    "defined_names",
    "table_present",
    "table_ref",
    "row_uuids",
    "hidden_sheet_present",
)

#: 刻意不参与保留判据的字段，每条都写明理由。
RETENTION_EXEMPT_FIELDS: Final[Mapping[str, str]] = {
    "hidden_sheet_is_hidden": (
        "运行时准入门 assert_identity_carriers_usable 已无条件要求它为真；"
        "在保留门里重复一遍会让两处判据互为遮蔽"
    ),
    "excluded_from_business_enumeration": (
        "同上，属运行时准入门；隐藏 metadata sheet 是否被业务枚举排除与「载体有没有丢」无关"
    ),
    "resolved_sheet_by": "属锚点路径判据（ForbiddenSheetAnchorError），不是载体保留",
    "uuid_column_hidden": (
        "同上，属运行时准入门；列是否隐藏是「能不能用」而不是「有没有丢」"
    ),
    "empty_row_uuids": "OO 新增行必然产生空 UUID，是合法输入 ⇒ 走 anomaly 分类而非保留门",
    "duplicate_row_uuids": "复制行产生的重复 UUID 是合法输入 ⇒ 走 anomaly 分类",
}


def assert_identity_inventory_retained(
    *,
    expected: EntryIdentityInventory,
    observed: RuntimeIdentityInventory,
    entry_id: str,
    retired_row_identities: Iterable[str] = (),
) -> None:
    """Property 66：representation 冻结的 identity 预期在 OO 往返后必须仍然成立。

    判据语义是**子集**（`expected ⊆ observed`）而不是相等：OO 合法地插行、排序、复制行
    会新增 identity 并改变行号与 Table ref 的行区间，那些不是漂移 —— Property 23 要求的
    恰恰是「按 identity 而不是位置判定」。因此本门只判「有没有丢」与「列跨度有没有变」，
    行号与行区间一概不进判据；漏项风险由 :data:`RETENTION_CHECKED_FIELDS` /
    :data:`RETENTION_EXEMPT_FIELDS` 的并集守卫兜住。

    `retired_row_identities`：同一次提交里物化计划**写盘前声明**退役的模板骨架身份
    （骨架槽位复用，spec d2-skeleton-slot-reuse-and-writeback-speed）。只豁免其中的骨架身份
    形态 —— 非骨架身份即使被传进来也照样判丢失。
    """
    retired = {
        str(identity)
        for identity in retired_row_identities
        if is_template_skeleton_identity(str(identity))
    }
    where = f"entry {entry_id}"
    lost_names = sorted(set(expected.defined_names) - set(observed.defined_names))
    if lost_names:
        raise IdentityRetentionError(
            f"{where}: OO 往返后丢失 defined name {lost_names} —— identity 载体未保留，"
            "阻断 engine gate（Property 66）"
        )
    if expected.table_present and not observed.table_present:
        raise IdentityRetentionError(
            f"{where}: Excel Table 在 OO 往返后消失 —— 区域边界锚点没了"
        )
    expected_span = _column_span_of(expected.table_ref, where=f"{where}.frozen_table_ref")
    observed_span = _column_span_of(observed.table_ref, where=f"{where}.observed_table_ref")
    if expected_span != observed_span:
        raise IdentityRetentionError(
            f"{where}: Excel Table 列跨度由 {expected_span} 漂到 {observed_span} —— "
            "受管矩形的列边界变了，受管字段不可再按旧列解析"
            "（行区间随插删行变化属合法，不在此判）"
        )
    lost_rows = sorted(set(expected.row_uuids.values()) - observed.identities - retired)
    if lost_rows:
        raise IdentityRetentionError(
            f"{where}: OO 往返后丢失 {len(lost_rows)} 个 row identity，首个 "
            f"{lost_rows[0]!r} —— 原行数据不得按位置串到新行（Property 23 / 66）"
        )
    if expected.hidden_sheet_present and not observed.hidden_sheet_present:
        raise IdentityRetentionError(
            f"{where}: 隐藏 metadata sheet 在 OO 往返后消失"
        )


# ═══════════════════════════════════════════════════════════════════════════
# 5. 流式预算与分块（Requirement 6.12 / 14.11 · Property 60）
# ═══════════════════════════════════════════════════════════════════════════


def rows_per_chunk(limits: SyncLimits) -> int:
    """单表分块的行数，由 `SyncLimits` **派生**而不是写死数字。

    ``peak_memory_budget_bytes // chunk_bytes`` 的语义是「峰值内存预算能装下多少个流式
    读取块」，用它当行块大小的含义是：一块行的驻留量与一次流式读取的驻留量同阶。改预算
    时两者一起动，不会出现「预算调小了但分块还是老样子」的第二真源。
    """
    return max(1, limits.peak_memory_budget_bytes // limits.chunk_bytes)


class StreamingProjectionBudget:
    """Requirement 14.11 的行/field 预算，**边读边判**。

    与 `ooxml_security.assert_projection_budget` 的分工：那一支是「拿到完整 payload 后
    统计」，用于 HTML store 侧的既有载荷；本类是 extract 侧的流式对偶 —— 100000 行的表
    等读完再统计时内存已经吃掉了，Requirement 14.11 要求的是「不得 OOM 或截断」。

    越界立即 `raise BudgetExceededError`（复用 Task 11 的异常与阈值，本类不含任何数字）。
    """

    __slots__ = ("_limits", "_field_count", "_rows")

    def __init__(self, limits: SyncLimits) -> None:
        self._limits = limits
        self._field_count = 0
        self._rows: dict[str, int] = {}

    @property
    def field_count(self) -> int:
        return self._field_count

    @property
    def table_row_counts(self) -> Mapping[str, int]:
        return dict(sorted(self._rows.items()))

    def add_row(self, table_key: str) -> None:
        self._rows[table_key] = self._rows.get(table_key, 0) + 1
        self._limits.assert_table_rows(self._rows[table_key], table_key=table_key)

    def add_field(self, count: int = 1) -> None:
        self._field_count += count
        self._limits.assert_projection_fields(self._field_count)


def _chunked(items: Sequence[Any], size: int) -> Iterator[Sequence[Any]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


# ═══════════════════════════════════════════════════════════════════════════
# 6. 未管理区域 digest 与 verifier（Requirement 6.17 / 8.11）
# ═══════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class UnmanagedRegionDigest:
    """未管理区域的逐 aspect digest + 总 digest。"""

    aspects: Mapping[str, str]
    #: 每个 aspect 覆盖到的部件/单元格计数，用于证明「不是空集恒等」。
    coverage: Mapping[str, int]
    part_count: int

    def __post_init__(self) -> None:
        missing = [name for name in UNMANAGED_ASPECTS if name not in self.aspects]
        if missing:
            raise UnmanagedRegionDriftError(
                f"未管理区域 digest 缺 aspect {missing} —— 缺项等于那一类没被检查"
            )

    @property
    def digest(self) -> str:
        return canonical_digest(
            {
                "schema_version": "excel-unmanaged-region:v1",
                "aspects": dict(sorted(self.aspects.items())),
            }
        )


def deleted_row_coordinates(
    artifact: Path, *, sheet_part: str, deleted_rows: Sequence[int]
) -> frozenset[str]:
    """被删行上的**全部**格坐标（删行**前**口径）。

    spec: workpaper-sync-row-deletion-multi-region-propagation（design 勘误节 E.3 第①类）

    ═══ 为什么需要它：`unshift` 表达不了「这些格不存在了」═══

    删物理行会把那一行上的格**整体删掉**，包括**未管理**列上的格。而
    :func:`_managed_sheet_cell_digest` 的归一化（`row_shift`）只给 **after** 侧、
    且只做行号映射 ⇒ before 侧仍逐格喂那些已经不存在的格 ⇒ 两侧项数与内容都不等
    ⇒ `adapter_unmanaged_region_drift`。

    实测（K11、删 r=20）：`managed_sheet_unmanaged_cells` 的覆盖数 297 → 290，
    消失的 7 个是 `A20`/`B20`/`D20`/`E20`/`F20`/`G20`/`I20`（其中 5 个还带跨 sheet 公式）。
    design「§ 七条欠账逐条」A6 原文只说「未管理的格**行号变了**」，没有描述这一类。

    ═══ 处置：并进 `extra_managed_coords`（两侧对称排除）═══

    `verify_unmanaged_regions` 把 `extra_managed_coords` 传给 **before 与 after 两侧**
    （现读两处调用都传）⇒ 把被删行的坐标并进受管集合，两侧就都不再逐格比它们。
    这不是「只对 after 归一化」的例外（Requirement 6.3 说的是**归一化**），
    而是受管集合的**定义**：那些行本来就是受管数据行，它们非受管列上的格是
    「删一整个受管行」的附带结果。

    Args:
        artifact: **删行前**的 artifact（坐标口径必须与 `deleted_rows` 一致）。
        sheet_part: 受管 sheet 的 zip part。
        deleted_rows: 被删行号（删行前口径）。

    Returns:
        `{"A20", "B20", …}`。`deleted_rows` 为空时返回空集合。
    """
    rows = {int(r) for r in deleted_rows}
    if not rows:
        return frozenset()
    out: set[str] = set()
    with zipfile.ZipFile(artifact) as zf, zf.open(sheet_part, "r") as src:
        for _event, element in ET.iterparse(src, events=("end",)):
            if not element.tag.endswith("}c") and element.tag != "c":
                continue
            ref = element.attrib.get("r", "")
            found = _CELL_COORD_RE.match(ref) if ref else None
            if found is not None and int(found.group("row")) in rows:
                out.add(ref)
            element.clear()
    return frozenset(out)


def collapsed_total_formula_coordinates(
    artifact: Path, *, sheet_part: str, total_formula_rows: Sequence[int]
) -> frozenset[str]:
    """契约声明「携带合计公式」的行上、**带公式**的格坐标（删行前口径）。

    spec: workpaper-sync-row-deletion-multi-region-propagation（design 勘误节 E.6）

    ═══ 🔴 为什么删行侧的合计区间收缩**无法**用行号逆映射还原 ═══

    删行让合计区间**端点塌陷**：受管区 14..21、合计 `SUM(F14:F21)`，删第 21 行后正确产物是
    `SUM(F14:F20)`。归一化要把它还原成 `SUM(F14:F21)`，而 `unshift` 是**存活行之间的双射**
    —— 塌陷后的端点 20 的前像就是 20（行 20 自己存活），不是 21。给 `extend_end_at` 做一次
    末行修正能救回末行，但删**区首行**时同样的问题落在**首行**上
    （`shift_range_start(14)` 保持 14，而 `unshift(14)` 给 15），而
    `_rewrite_formula_refs` **没有** `extend_start_at` 钩子，且 Requirement 10.1 禁止改它。

    ⇒ Requirement 6.4 的「按声明还原该收缩」**不可能**由行号逆映射实现（这是双射性质，
    不是实现缺陷）。诚实的落法是：把这些**契约声明的**合计格从逐格比对里两侧对称排除，
    收缩的正确性改由 **A7 的 footer 两门**直接检查
    （`assert_footer_formula_covers_managed_rows` 用删行后的受管末行求值）——
    那是比 digest 等价**更强**的判据：它检查「区间是否恰好覆盖受管行」，
    而 digest 只检查「文本是否能还原成改前样子」。

    ⚠ 只排除**带公式**的格：同一行上的标签/数值格照旧逐格比对（它们的行号由 `unshift`
    正常归一化），所以「用户偷偷改了合计行的文字」仍然会被发现。

    Args:
        artifact: **删行前**的 artifact。
        sheet_part: 受管 sheet 的 zip part。
        total_formula_rows: 契约声明携带合计公式的行号（删行前口径）。
    """
    rows = {int(r) for r in total_formula_rows}
    if not rows:
        return frozenset()
    out: set[str] = set()
    with zipfile.ZipFile(artifact) as zf, zf.open(sheet_part, "r") as src:
        for _event, element in ET.iterparse(src, events=("end",)):
            if not element.tag.endswith("}c") and element.tag != "c":
                continue
            ref = element.attrib.get("r", "")
            found = _CELL_COORD_RE.match(ref) if ref else None
            if found is not None and int(found.group("row")) in rows:
                has_formula = any(
                    child.tag.rsplit("}", 1)[-1] == "f" and (child.text or "").strip()
                    for child in element
                )
                if has_formula:
                    out.add(ref)
            element.clear()
    return frozenset(out)


def _managed_coordinates(
    *,
    contract: SyncContract,
    region: ManagedRegion,
    binding: ExcelIdentityBinding,
    scan: RowIdentityScan | None,
) -> frozenset[str]:
    """受管单元格坐标集合（`列+行`）。未管理区域 = 受管 sheet 上**除此之外**的格。

    刻意按**单元格**而不是按行排除：按行排除时，同一行里一个未管理格被改动就看不见了。
    """
    coords: set[str] = set()
    if is_static_region(binding):
        # ── 静态区：受管坐标 = 静态表 fields 的绝对坐标集，**不含** uuid_column 幽灵坐标 ──
        _, statics = managed_tables_of(contract, binding=binding)
        for table in statics:
            for spec in table.fields:
                cell = spec.cell
                if cell is None or cell.static_row is None:
                    continue
                column = _resolve_field_column(
                    spec, table=table, region=region, binding=binding
                )
                coords.add(f"{column}{cell.static_row}")
        return frozenset(coords)
    dynamic, statics = managed_tables_of(contract, binding=binding)
    rows = sorted(scan.row_identity_by_row) if scan is not None else list(region.row_span)
    for table in (dynamic, *statics):
        for spec in table.fields:
            cell = spec.cell
            if cell is None:
                continue
            column = _resolve_field_column(
                spec, table=table, region=region, binding=binding
            )
            if cell.row_from == "row_identity":
                for row in rows:
                    coords.add(f"{column}{row}")
            elif cell.static_row is not None:
                coords.add(f"{column}{cell.static_row}")
    for row in region.row_span:
        coords.add(f"{region.uuid_column}{row}")
    for row in rows:
        coords.add(f"{region.uuid_column}{row}")
    return frozenset(coords)


def _iter_zip_chunks(zf: zipfile.ZipFile, name: str, *, limits: SyncLimits) -> Iterator[bytes]:
    with zf.open(name, "r") as src:
        while True:
            chunk = src.read(limits.chunk_bytes)
            if not chunk:
                return
            yield chunk


def _part_digest(zf: zipfile.ZipFile, name: str, *, limits: SyncLimits) -> str:
    digest = hashlib.sha256()
    for chunk in _iter_zip_chunks(zf, name, limits=limits):
        digest.update(chunk)
    return digest.hexdigest()


def _propagation_normalised_digest(
    zf: zipfile.ZipFile, name: str, *, plan: Any, limits: SyncLimits
) -> str:
    """引用侧 sheet 的 **propagation-aware** digest（Requirement 5.1）。

    把计划**声明**的传播条目逐条逆替换回改前口径后再算 digest。于是三条同时成立
    （与 `row_shift` 归一化同一条纪律）：

    * 实测传播 == 声明 ⇒ 逆归一化后与 before 侧逐字节相等 ⇒ 判等价；
    * 实测传播 != 声明 ⇒ 有条目找不到或有残留差异 ⇒ 仍判漂移；
    * 传播之外的任何改动（值 / 样式 / 别的公式）⇒ 逆替换碰不到它们 ⇒ 仍判漂移。

    🔴 归一化的**单一真源**是 N1 的 `normalise_propagated_part` —— 这里不重写一份
    逆替换逻辑。抄第二份必然与执行侧漂移。
    """
    from app.services.workpaper_sync.excel_workbook_row_change import (
        normalise_propagated_part,
    )

    raw = b"".join(_iter_zip_chunks(zf, name, limits=limits))
    text = raw.decode("utf-8", "replace")
    normalised, _reverted = normalise_propagated_part(text, plan, part=name)
    return hashlib.sha256(normalised.encode("utf-8")).hexdigest()


def _sheet_parts(zf: zipfile.ZipFile) -> dict[str, str]:
    """`sheet 名 → sheet part`（含隐藏 sheet）。"""
    sheets, _ = _sheet_part_map(zf)
    out: dict[str, str] = {}
    for sheet in sheets:
        part = normalise_part(sheet["rel_target"])
        if part in zf.namelist():
            out[sheet["name"]] = part
    return out


#: `_GT_SYNC` 的一对 key/value 行（Task 17 `_gt_sync_sheet_xml` 写的 A 列 key、B 列 value）。
#:
#: 🔴 属性段必须**惰性**且不得假设 `r:id` 形如 `rId\d+` —— Task 17 的隐藏 sheet 关系 id 是
#: `rIdGTSYNC`。Task 38 首版在 materializer 里抄了一份 `r:id="(rId\d+)"` 的 sheet 定位，
#: 于是本 sheet 永远定位不到、读出空 dict，`GT_FOOTER_ROW` 被报成「缺冻结预期」——
#: 真因（sheet 定位失败）与表象（缺某个键）完全不同。故此处只经
#: :func:`_sheet_parts`（→ `parse_workbook_xml`）解析关系，不在任何模块里第二次手写。
_GT_PAIR_RE: Final[re.Pattern[str]] = re.compile(
    r'<c r="A(\d+)"(?:\s[^>]*?)?><is><t[^>]*>(?P<key>.*?)</t></is></c>'
    r'<c r="B\1"(?:\s[^>]*?)?><is><t[^>]*>(?P<value>.*?)</t></is></c>',
    re.S,
)


def read_runtime_binding_pairs(
    zf: zipfile.ZipFile, *, metadata_sheet: str = GT_SYNC_SHEET_NAME
) -> Mapping[str, str]:
    """读隐藏 metadata sheet 的 runtime binding `key → value`（Requirement 6.14）。

    这是「instrumentation/representation 冻结了什么」的**唯一**读侧入口。写侧真源是
    Task 17 的 :func:`~app.services.workpaper_sync.excel_instrumentation._gt_sync_sheet_xml`，
    读侧只有本函数 —— Task 38 需要 `GT_FOOTER_ROW` 来判 footer 有没有下移，但它不得在
    materializer 里抄第二份 XML 解析（抄一份就会出现「Task 17 改了载体形态、Task 38 还是
    老正则」的第二真源，且症状是静默读空）。

    三条定位失败**各抛自己的语义**而不是返回空 dict：返回空 dict 会让调用方把「sheet 没
    了 / 关系断了 / 部件缺失」全部误诊成「某个键没写」——那正是 fail-open 最贵的形态。
    """
    parts = _sheet_parts(zf)
    part = parts.get(metadata_sheet)
    if part is None:
        raise IdentityCarrierMissingError(
            f"隐藏 metadata sheet {metadata_sheet!r} 在 workbook 清册里定位不到"
            f"（实测 sheet: {sorted(parts)}）—— runtime binding 是 representation 身份的"
            "一部分，读不到即 fail closed"
        )
    xml = zf.read(part).decode("utf-8", errors="replace")
    pairs = {
        _xml_unescape(m.group("key")): _xml_unescape(m.group("value"))
        for m in _GT_PAIR_RE.finditer(xml)
    }
    if not pairs:
        raise IdentityCarrierMissingError(
            f"隐藏 metadata sheet {metadata_sheet!r}（部件 {part}）里一对 key/value 都读不到"
            " —— 载体形态与 Task 17 写侧不符，不得当成「这份文件没有冻结任何绑定」继续"
        )
    return pairs


def reinject_runtime_binding_from_base_if_needed(
    *,
    incoming: Path,
    base: Path,
    metadata_sheet: str = GT_SYNC_SHEET_NAME,
) -> Path | None:
    """OO→HTML：若 OnlyOffice 掏空了 incoming 的 `_GT_SYNC` runtime binding，从冻结的
    base representation 重注，返回**临时**修复副本路径；binding 完好则返回 ``None``。

    OnlyOffice 保存后常保留 `_GT_SYNC` 隐藏 sheet 的清册项（workbook.xml 的 `<sheet>` 与
    workbook rels 都在），却把该 worksheet part 的 sheetData 清空 —— runtime binding 的
    key/value 行随之消失（:func:`read_runtime_binding_pairs` 抛
    :class:`IdentityCarrierMissingError`）。此时 identity 载体（representation 冻结的绑定）
    丢失，后续 materialize/extract 会把整表当无身份行集合。

    修复策略是**最小手术**：incoming 与 base 由**同一模板**instrumentation 而来
    （Task 17 确定性地放置 `_GT_SYNC` part），二者的 `_GT_SYNC` part 路径、workbook
    `<sheet>` 条目、rels、content-type 完全同构，OnlyOffice 只清空了 part 的**内容**。
    因此只需把 base 的 `_GT_SYNC` worksheet part 字节原样覆盖进 incoming 的同名 part，
    其余部件（业务 sheetData / tables / drawings / sharedStrings …）一字不动 —— durable
    incoming 本体的业务内容不受影响（AC 8.10）。

    仅当 incoming 的 binding 确实缺失/被掏空时才生成副本；完好时不产生任何 IO，返回
    ``None`` 让调用方原样使用 incoming。
    """
    with zipfile.ZipFile(incoming) as zf_in:
        try:
            read_runtime_binding_pairs(zf_in, metadata_sheet=metadata_sheet)
            # binding 完好 —— 无需重注。
            return None
        except IdentityCarrierMissingError:
            pass  # 掏空 / 缺失，落到下方重注分支。
        incoming_names = set(zf_in.namelist())
        incoming_part = _sheet_parts(zf_in).get(metadata_sheet)

    # 从 base 取出完好的 `_GT_SYNC` part 字节与它在 base 里的 part 路径。
    with zipfile.ZipFile(base) as zf_base:
        # 先确认 base 自己的 binding 是完好的 —— base 若也坏了，无从重注，fail closed。
        read_runtime_binding_pairs(zf_base, metadata_sheet=metadata_sheet)
        base_part = _sheet_parts(zf_base).get(metadata_sheet)
        if base_part is None:
            raise IdentityCarrierMissingError(
                f"base representation 里定位不到 `{metadata_sheet}` part —— 无从重注 "
                "runtime binding（base 也缺载体即 fail closed）"
            )
        base_part_bytes = zf_base.read(base_part)

    # incoming 若连 `_GT_SYNC` part 清册项都没了，用 base 的 part 路径落位（同模板同构）。
    target_part = incoming_part or base_part

    tmp = Path(
        tempfile.NamedTemporaryFile(
            suffix=".gtsync-repaired.xlsx", delete=False
        ).name
    )
    # 逐部件复制 incoming，仅把目标 `_GT_SYNC` part 换成 base 的完好字节；其余原样。
    with zipfile.ZipFile(incoming) as zf_in, zipfile.ZipFile(
        tmp, "w", zipfile.ZIP_DEFLATED
    ) as zf_out:
        replaced = False
        for item in zf_in.infolist():
            if item.filename == target_part:
                zf_out.writestr(item, base_part_bytes)
                replaced = True
            else:
                zf_out.writestr(item, zf_in.read(item.filename))
        if not replaced:
            # incoming 完全没有该 part 条目 —— 追加它（清册项已在，仅 part 缺失的罕见形态）。
            zf_out.writestr(target_part, base_part_bytes)

    # 反读自证：修复副本必须能读出完好 binding，否则不得当成已修复继续。
    with zipfile.ZipFile(tmp) as zf_fixed:
        read_runtime_binding_pairs(zf_fixed, metadata_sheet=metadata_sheet)
    _ = incoming_names  # 保留局部以示 incoming 清册已被逐件保留（除目标 part 外未增删）。
    return tmp


def _xml_unescape(text: str) -> str:
    out = text.replace("&lt;", "<").replace("&gt;", ">").replace("&quot;", '"')
    return out.replace("&apos;", "'").replace("&amp;", "&")


#: 单个单元格坐标（`列+行`）。归一化只动行号，列标逐字保留。
_CELL_COORD_RE: Final[re.Pattern[str]] = re.compile(r"^(?P<col>[A-Z]{1,3})(?P<row>\d+)$")


#: 行变更的**位移载体**——三者鸭子兼容（`shift` / `unshift` / `inserted_rows` / `count`）。
#:
#: * :class:`RowShiftPlan`     —— 单趟插行；
#: * :class:`CompositeRowShift` —— 同一 sheet 多趟插行的累积；
#: * `RowDeletionShift`        —— 删行（spec workpaper-sync-row-deletion-…-propagation）。
#:
#: 🔴 写成别名而不是在 7 处各列三个类型：漏改一处就会让删行载体在**那一处**被静态
#: 类型判非法，而运行期照样能跑 ⇒ 「注解与实现不符」这类最难发现的缺陷。
#: 🔴 `RowDeletionShift` 用**字符串**前向引用：`excel_workbook_row_change` 反向 import
#: 本模块的 `_scan_row_identities` 等会成环，不能在模块顶层真 import 它。
RowChangeCarrier = Union[RowShiftPlan, CompositeRowShift, "RowDeletionShift"]


def _is_total_row(
    normalised_ref: str,
    row_shift: RowChangeCarrier,
    total_rows: frozenset[int],
) -> bool:
    """该格（**已归一化**的坐标）是否落在契约声明「携带合计公式」的行上。

    `total_formula_rows` 是位移**前**口径，而归一化后的坐标也是位移前口径 ⇒ 直接比。
    """
    if not total_rows:
        return False
    found = _CELL_COORD_RE.match(normalised_ref)
    return found is not None and int(found.group("row")) in total_rows


def _normalise_cell_ref(
    ref: str,
    *,
    row_shift: RowChangeCarrier,
    inserted: frozenset[int] | range,
) -> str:
    """after 侧格坐标 → before 侧口径。新插入行返回空串（= 调用方跳过它）。"""
    found = _CELL_COORD_RE.match(ref)
    if found is None:
        return ref
    row = int(found.group("row"))
    if row in inserted:
        return ""
    return f"{found.group('col')}{row_shift.unshift(row)}"


COLLAPSED_ENDPOINT_SENTINEL: Final[str] = "«gt-collapsed-endpoint»"
"""区间端点落在被删行上时，两侧结构 digest 里都替换成它（对称排除）。

spec: workpaper-sync-row-deletion-multi-region-propagation（design 勘误节 E.6）

🔴 这是**数学事实**不是实现欠账：删行的前向映射在区间端点上是
`shift_range_end`（`row - |{d ≤ row}|`），它把「被删的端点」与「它上面那个存活行」
**映到同一个值**（D={21}：`21 → 20` 且 `20 → 20`）⇒ 前向非单射 ⇒ **不存在逆映射**，
`unshift` 或任何别的行号重映射都还原不回去。

所以对这一小类项目只能做**两侧对称排除**：排除集
:func:`deletion_collapse_rows` 完全由声明（被删行集合）导出，before / after 两侧
拿到的是**同一个集合**，因此排除是对称的 —— 不会出现「一侧排除一侧不排除」的假绿口子。
补偿控制是 apply 侧 A8 真的把它改对了（`test_row_deletion_apply_propagation.py`
逐值断言收缩后的 `sqref`），以及 A7 的 footer 两门。
"""


def deletion_collapse_rows(row_shift: RowChangeCarrier) -> frozenset[int]:
    """删行载体的「端点塌陷邻域」；插行载体恒返回空集。

    = 被删行集合 D ∪ D 的前向像 `{shift_range_end(d) for d in D}`。

    🔴 为什么要取**并集**而不只取 D（before 侧）或只取像（after 侧）：
    只取 D 时，before 侧的 `A14:A20`（20 ∉ D）会被保留，而它的 after 像
    `shift_range_end(20) = 20` 落在像集合里被排除 ⇒ **一侧排一侧不排 ⇒ 判漂移（假红）**。
    取并集后集合只由载体导出、两侧逐值相同 ⇒ 对称性由构造保证。
    """
    deleted = getattr(row_shift, "deleted_rows", None)
    if not deleted:
        return frozenset()
    rows = set(deleted)
    rows.update(row_shift.shift_range_end(row) for row in deleted)
    return frozenset(rows)


def _referenced_rows(value: str) -> frozenset[int]:
    """`value` 里被 A1 解析器认作行号的全部行。

    🔴 不自己写第二个 A1 正则 —— 直接借 :func:`remap_a1_rows` 走一遍，用一个
    「只记录、不改动」的 remap 探针收集它**实际问过哪些行**。口径与真正改写时逐字一致。
    """
    seen: set[int] = set()

    def _probe(row: int) -> int:
        seen.add(row)
        return row

    remap_a1_rows(value, remap=_probe)
    return frozenset(seen)


def _normalise_structure_element(
    element: Any,
    *,
    row_shift: RowChangeCarrier | None = None,
    collapse_rows: frozenset[int] = frozenset(),
) -> None:
    """把一个结构块元素（含后代）里携带行号的属性/文本**就地**归一化回位移前口径。

    🔴 就地改的是 `ET.iterparse` 产出的**内存中**元素，随后只用于算 digest；
    artifact 字节一个都不动（Requirement 6.7 / Property 19）。

    「哪些属性/文本携带行号」不在本模块手写第二份 —— 三张表由
    `excel_row_shift.ROW_BEARING_STRUCTURES` **派生**，且该模块 import 期自检
    「每一项恰好落进一个归一化桶」。加新结构时不做决定就会打红。

    删行载体上另有一条：端点落进 :func:`deletion_collapse_rows` 的值**不可逆**，
    两侧一起替换成 :data:`COLLAPSED_ENDPOINT_SENTINEL`（对称排除，见其 docstring）。

    Args:
        row_shift: 位移载体；`None` = 只做塌陷排除、不做行号归一化（**before 侧**就是
            这么调的 —— before 侧不能 `unshift`（Requirement 6.3 只许归一化 after），
            但排除必须两侧对称，所以它只收 `collapse_rows`）。
        collapse_rows: 额外的塌陷邻域；给了 `row_shift` 时与其自身导出的邻域取并集。
    """
    if row_shift is not None:
        collapse_rows = collapse_rows | deletion_collapse_rows(row_shift)
        _unshift = row_shift.unshift

        def _remap(row: int) -> int:
            return _unshift(row)

    else:

        def _remap(row: int) -> int:
            return row

    def _normalise_a1(value: str) -> str:
        if collapse_rows and (_referenced_rows(value) & collapse_rows):
            return COLLAPSED_ENDPOINT_SENTINEL
        return remap_a1_rows(value, remap=_remap)

    for node in element.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        for name in STRUCTURE_ROW_BEARING_ATTRS.get(tag, ()):
            value = node.attrib.get(name)
            if value:
                node.attrib[name] = _normalise_a1(value)
        for name in STRUCTURE_BARE_ROW_ATTRS.get(tag, ()):
            value = node.attrib.get(name)
            if value and value.isdigit():
                row = int(value)
                if row in collapse_rows:
                    node.attrib[name] = COLLAPSED_ENDPOINT_SENTINEL
                else:
                    node.attrib[name] = str(_remap(row))
        if tag in STRUCTURE_ROW_BEARING_TEXT_TAGS and node.text:
            node.text = _normalise_a1(node.text)


def _open_sheet_part(
    zf: zipfile.ZipFile, part: str, *, part_bytes: bytes | None
) -> Any:
    """打开受管 sheet part：给了 ``part_bytes`` 就读它（传播逆替换后的字节），否则读 zip。

    只服务于 :func:`_managed_sheet_cell_digest` / :func:`_sheet_structure_digest` 两处，
    让「按声明逆替换后的文本」与「原始字节」走**同一条** iterparse 口径，而不是再抄一份
    digest 逻辑。
    """
    if part_bytes is not None:
        return io.BytesIO(part_bytes)
    return zf.open(part, "r")


def _propagated_managed_sheet_bytes(
    zf: zipfile.ZipFile,
    part: str,
    *,
    propagation: Any | None,
    row_shift: RowChangeCarrier | None,
    limits: SyncLimits,
) -> bytes | None:
    """兄弟受管 sheet 被工作簿级传播**按声明**改写了跨表引用时，逆替换回改前口径的字节。

    spec d2-online-edit-platform-closure R4。真栈形态：D2-2 明细表插行 ⇒ 传播把
    审定表D2-1 上的 `SUMIF('明细表D2-2'!$AI$13:$AI$25,…)` 改成 `…$754`。D2-1 本身是
    受管 sheet（静态区 binding），所以它**不在** `other_sheet_parts` 桶里，那一桶已有的
    传播归一化碰不到它；而它的单元格 digest 只认自身 `row_shift`（恒 None）⇒ 9 格
    「声明内的合法改写」被判 `managed_sheet_unmanaged_cells` 漂移，发布与 materialize
    恒失败。

    三个条件**同时**成立才归一化，否则返回 ``None``（行为与本 spec 之前逐字节相同）：

    1. ``row_shift is None`` —— 有自身行变更的 sheet 走位移归一化（R4.3），两套归一化
       不叠加；
    2. 本 part 不是计划的受管 sheet（自限定引用在计划阶段就已被拒绝，见
       ``build_delete_plan`` 的 ``self_qualified`` 分支）；
    3. 声明里**确有** ``part == 本 part`` 的条目 —— 没声明就不碰。

    🔴 归一化的单一真源仍是 `normalise_propagated_part`：只把声明的 ``ref_after`` 逐条
    换回 ``ref_before``，声明之外的任何字节（值 / 样式索引 ``s`` / 别的公式）原样留下
    ⇒ 照旧判漂移。逆替换处数**不在这里对账**：受管格可能被 materialize 改写，处数与
    声明天然不等；「声明的改动真的发生了」由写盘时的 `assert_matches_plan` 把关。
    与 :func:`_propagation_normalised_digest` 同一口径。
    """
    if propagation is None or row_shift is not None:
        return None
    if part == getattr(propagation, "managed_sheet_part", None):
        return None
    if not any(entry.part == part for entry in propagation.propagations):
        return None
    from app.services.workpaper_sync.excel_workbook_row_change import (
        normalise_propagated_part,
    )

    raw = b"".join(_iter_zip_chunks(zf, part, limits=limits))
    # "replace" 是 fail-closed：before 侧按原始字节解析，替换字符只会让 digest 不等。
    normalised, _reverted = normalise_propagated_part(
        raw.decode("utf-8", "replace"), propagation, part=part
    )
    return normalised.encode("utf-8")


def _managed_sheet_cell_digest(
    zf: zipfile.ZipFile,
    part: str,
    *,
    managed: frozenset[str],
    row_shift: RowChangeCarrier | None = None,
    total_formula_rows: Sequence[int] = (),
    part_bytes: bytes | None = None,
) -> tuple[str, int]:
    """受管 sheet 上**非受管**单元格的 digest（流式 iterparse，逐格喂 hash）。

    只保留 `<c>` 的 `r` / `t` / `s` 属性与 `<v>` / `<f>` 文本 —— 这些就是「这个格是什么」
    的全部；不建整棵 DOM，也不把 sheet 读进一个大字符串。

    ═══ `row_shift`：shift-aware 归一化（Requirement 6.1~6.5）═══

    非空时按 `plan.unshift` 把 after 侧的行号**反向归一化**回位移前口径再喂 hash，于是
    「与声明一致的插行」两侧 digest 相等。三条边界写成代码而不是注释：

    1. **新插入行的格整体跳过** —— 它们属受管区域（Requirement 6.5）。不跳过的后果不是
       「多算一点」：`plan.unshift` 在新行区间上是**恒等映射**，于是新行会与 before 侧
       同号的原始行**别名**，两侧拿同一个行号比不同的内容 ⇒ 必假红。
    2. **`managed` 判定用归一化后的坐标** —— `managed` 是 before 侧口径（由 before 侧的
       region/scan 算出），after 侧的坐标必须先归一化再查表。
    3. **只归一化行号**，`t` / `s` / `f` / `v` 四项照旧逐字喂 hash（Requirement 6.6）——
       归一化救不了「值被改了」「样式被改了」「公式被改了」。

    `row_shift=None` 时行为与本 spec 之前**逐字节相同**（纯增量，Requirement 6.4）。

    ``part_bytes``：已按传播声明逆替换的 part 字节（见
    :func:`_propagated_managed_sheet_bytes`）；``None`` 时读 zip 原始字节。
    """
    digest = hashlib.sha256()
    counted = 0
    inserted = frozenset(row_shift.inserted_rows) if row_shift is not None else frozenset()
    total_rows = frozenset(int(row) for row in total_formula_rows)
    with _open_sheet_part(zf, part, part_bytes=part_bytes) as src:
        for event, element in ET.iterparse(src, events=("end",)):
            if not element.tag.endswith("}c") and element.tag != "c":
                continue
            ref = element.attrib.get("r", "")
            if ref and row_shift is not None:
                ref = _normalise_cell_ref(ref, row_shift=row_shift, inserted=inserted)
            if ref and ref not in managed:
                value = ""
                formula = ""
                for child in element:
                    tag = child.tag.rsplit("}", 1)[-1]
                    if tag == "v":
                        value = child.text or ""
                    elif tag == "f":
                        formula = child.text or ""
                    elif tag == "is":
                        value = "".join(node.text or "" for node in child.iter())
                if formula and row_shift is not None and _is_total_row(ref, row_shift, total_rows):
                    # 🔴 契约授权扩张的合计行：先还原扩张，再按 unshift 归一化行号。
                    #    只 unshift 还原不了扩张 —— 那正是扩张的语义（区间真的变大了）。
                    #    同 sheet 多趟插行（`CompositeRowShift`）时**逆序逐趟**还原：
                    #    每趟的还原是「末行恰好 == insert_at-1+count」的精确逆运算，
                    #    合成一个等效 plan 会让两趟的匹配条件互相污染。
                    formula = unextend_total_formula_chain(formula, shift=row_shift)
                elif formula and row_shift is not None:
                    # 🔴 公式文本里的 A1 **行号**同样要归一化（Requirement 6.2 说的是
                    #    「行号」，不是「`r` 属性」）。位移会把非受管格的公式一起带走 ——
                    #    K11 实测 `C28` 的 `C26-C27` → `C28-C29`、`H26` 的 `G26-D26` →
                    #    `G28-D28`。只归一化 `r` 的话这些格必判漂移，Property 17
                    #    （与计划一致的插行使全部 aspect 判等价）根本不可能成立。
                    #
                    #    归一化走 `excel_row_shift.remap_a1_rows` 这唯一入口 ⇒ 跨 sheet
                    #    引用、带数字函数名、字符串字面量三类不会被误改；列标也不动，
                    #    所以「把 B 列改成 C 列」照旧判漂移（Requirement 6.6）。
                    formula = remap_a1_rows(formula, remap=row_shift.unshift)
                digest.update(
                    "|".join(
                        [
                            ref,
                            element.attrib.get("t", ""),
                            element.attrib.get("s", ""),
                            formula,
                            value,
                        ]
                    ).encode("utf-8")
                )
                counted += 1
            element.clear()
    return digest.hexdigest(), counted


def _sheet_structure_digest(
    zf: zipfile.ZipFile,
    part: str,
    *,
    row_shift: RowChangeCarrier | None = None,
    collapse_rows: frozenset[int] = frozenset(),
    part_bytes: bytes | None = None,
) -> tuple[str, int]:
    """受管 sheet 的结构块（merge / cols / 数据验证 / 条件格式 / 保护 / …）digest。

    `row_shift` 非空时，结构块里携带行号的属性与元素文本先按 `plan.unshift` 归一化再
    序列化（Requirement 6.2）。两者都空时行为逐字节不变。

    `collapse_rows` 用于 **before 侧**的对称排除：删行时端点塌陷不可逆
    （见 :data:`COLLAPSED_ENDPOINT_SENTINEL`），before 侧不做行号归一化、只做排除。

    ``part_bytes`` 与 :func:`_managed_sheet_cell_digest` 同义（传播逆替换后的字节）。
    """
    digest = hashlib.sha256()
    found = 0
    with _open_sheet_part(zf, part, part_bytes=part_bytes) as src:
        for event, element in ET.iterparse(src, events=("end",)):
            tag = element.tag.rsplit("}", 1)[-1]
            if tag in _SHEET_STRUCTURE_BLOCKS:
                if row_shift is not None or collapse_rows:
                    _normalise_structure_element(
                        element, row_shift=row_shift, collapse_rows=collapse_rows
                    )
                digest.update(tag.encode("utf-8"))
                digest.update(ET.tostring(element, encoding="utf-8"))
                found += 1
            if tag == "sheetData":
                # `<sheetData>` 之后只剩尾部元素，但它本身可能极大 —— 清掉以免驻留。
                element.clear()
    return digest.hexdigest(), found


def _shared_strings_prefix_digest(
    zf: zipfile.ZipFile, *, limit_count: int | None
) -> tuple[str, int]:
    """`xl/sharedStrings.xml` 的**前 N 个** `<si>` digest。

    追加新字符串（materialize 写入新文本时必然发生）不算未管理区域异动；改动**已有**条目
    会让既有单元格的显示值变化 ⇒ 必须打红。`limit_count=None` 表示取全部（before 侧）。

    结果在作用域内按 `(文件身份, limit_count)` 记忆化：真库 D4 的 unmanaged 比对逐 binding
    各算一遍，实测 117 次、cProfile 累计 1.5s，而入参字节与 `limit_count` 全同 ⇒ 同一个
    digest 算了 117 遍（需求 2.1）。
    """
    identity = _zip_identity(zf)
    return scoped_parse_memo(
        "shared_strings",
        None if identity is None else (*identity, limit_count),
        lambda: _shared_strings_prefix_digest_uncached(zf, limit_count=limit_count),
    )


def _shared_strings_prefix_digest_uncached(
    zf: zipfile.ZipFile, *, limit_count: int | None
) -> tuple[str, int]:
    """:func:`_shared_strings_prefix_digest` 的本体（无记忆化）。"""
    name = "xl/sharedStrings.xml"
    if name not in zf.namelist():
        return (canonical_digest({"shared_strings": None}), 0)
    digest = hashlib.sha256()
    seen = 0
    with zf.open(name, "r") as src:
        for event, element in ET.iterparse(src, events=("end",)):
            if element.tag.rsplit("}", 1)[-1] != "si":
                continue
            if limit_count is not None and seen >= limit_count:
                element.clear()
                continue
            digest.update("".join(node.text or "" for node in element.iter()).encode("utf-8"))
            digest.update(b"\x00")
            seen += 1
            element.clear()
    return (digest.hexdigest(), seen)


def _classify_parts(
    zf: zipfile.ZipFile,
    *,
    region: ManagedRegion,
    metadata_sheet: str,
    extra_managed_sheet_parts: frozenset[str] | set[str] = frozenset(),
) -> dict[str, list[str]]:
    """把 zip 全部条目分到 aspect 桶里。**最后一个桶是 catch-all**。

    分类顺序即优先级；`DERIVED_PARTS` 与「受管部件」先被摘掉，剩下的必须落进某个桶 ——
    :func:`unmanaged_region_digest` 会断言「已分类 + 已摘除 == 全部条目」，于是新出现的
    部件类别不可能悄悄逃过检查。

    ``extra_managed_sheet_parts``：同 workbook 其它受管 sheet（多 sheet 契约）的 part，
    不得落入 ``other_sheet_parts`` 逐字节比对（那些 sheet 由各自 binding 的
    ``managed_sheet_*`` aspect 检查）。
    """
    sheet_parts = _sheet_parts(zf)
    metadata_part = sheet_parts.get(metadata_sheet)
    managed_parts = {region.sheet_part, *extra_managed_sheet_parts}
    if metadata_part:
        managed_parts.add(metadata_part)

    buckets: dict[str, list[str]] = {name: [] for name in UNMANAGED_ASPECTS}
    other_sheet_parts = {
        part for name, part in sheet_parts.items() if part not in managed_parts
    }
    for name in sorted(zf.namelist()):
        if name.endswith("/"):
            continue
        if name in DERIVED_PARTS or name in managed_parts:
            continue
        if name.startswith("xl/tables/"):
            # Table part 是 identity 载体本体：插删行会合法改 ref ⇒ 由 identity 保留门
            # 判定，不进「逐字节不变」的未管理桶。
            continue
        if name == "xl/sharedStrings.xml":
            buckets["shared_strings_prefix"].append(name)
            continue
        if name in other_sheet_parts:
            buckets["other_sheet_parts"].append(name)
            continue
        if any(pattern.match(name) for pattern in PROTECTED_PART_PATTERNS.values()):
            buckets["protected_parts"].append(name)
            continue
        if name in ("xl/workbook.xml", "xl/styles.xml") or name.startswith("xl/theme/"):
            buckets["workbook_and_styles"].append(name)
            continue
        if name.endswith(".rels"):
            buckets["relationships"].append(name)
            continue
        buckets["other_parts"].append(name)
    return buckets


def unmanaged_region_digest(
    path: Path,
    *,
    contract: SyncContract,
    region: ManagedRegion,
    binding: ExcelIdentityBinding,
    scan: RowIdentityScan | None = None,
    limits: SyncLimits | None = None,
    shared_strings_limit: int | None = None,
    row_shift: RowChangeCarrier | None = None,
    total_formula_rows: Sequence[int] = (),
    propagation: Any | None = None,
    extra_managed_sheet_parts: frozenset[str] | set[str] = frozenset(),
    extra_managed_coords: frozenset[str] | set[str] = frozenset(),
    structure_collapse_rows: frozenset[int] = frozenset(),
) -> UnmanagedRegionDigest:
    """算一份 artifact 的未管理区域 digest（供 rematerialize 前后比对）。

    `shared_strings_limit` 由 before 侧的 `<si>` 计数决定：after 侧只比前 N 个，于是
    「追加新字符串」合法、「改动已有条目」打红。

    `row_shift` 非空时对受管 sheet 的两个 aspect 做 **shift-aware 归一化**
    （逐格坐标 + 结构块里的行号）。它只能给 **after 侧**：before 侧本来就是位移前口径，
    两侧都归一化等于什么都没归一化。

    🔴 **删行载体（`RowDeletionShift`）也走这个入参**（鸭子兼容 `unshift` / `inserted_rows`），
    但它**只能表达行号映射**，表达不了「被删行上的格整体消失」。那一类必须用
    :func:`deleted_row_coordinates` 算出坐标并并进 ``extra_managed_coords``
    （两侧对称排除）—— 见该函数 docstring 与 design 勘误节 E.3 第①类。

    🔴 删行侧还有**第②类表达不了的**：区间端点恰好落在被删行上时前向映射非单射
    （`shift_range_end` 把被删端点与其上一存活行映到同一值）⇒ 不存在逆映射。
    单元格公式那一类用 `extra_managed_coords` 排除（两侧都传）；结构块那一类用
    `structure_collapse_rows` 排除（before 侧传它、after 侧由 `row_shift` 自己导出）。
    见 :data:`COLLAPSED_ENDPOINT_SENTINEL` 与 design 勘误节 E.6。

    `propagation`（`WorkbookRowChangePlan`）非空时对 **`other_sheet_parts`** 桶里被
    传播触及的 part 做 **propagation-aware 归一化**：按计划**声明**的条目逐条逆替换回
    改前口径。同样只给 after 侧。本 binding 的受管 sheet 自身若**无自身行变更**、却被
    别的受管 sheet 的传播改写了跨表引用（D2-1 引用 D2-2），两个 ``managed_sheet_*``
    aspect 也按同一份声明逆替换（见 :func:`_propagated_managed_sheet_bytes`）。

    🔴 没有这个参数时，工作簿级传播会让引用侧 sheet 的字节变化被判成漂移 —— 那不是
    「安全的保守」，而是让传播功能**永远无法通过验证**。而归一化必须按**声明**做，
    不能按观测：见 `normalise_propagated_part` 的 docstring。

    ``extra_managed_coords``：同 sheet **其它受管区**的坐标并集（D4-1 主营/其他、
    D4-9/20/34/36 同形）。逐 binding 校验时本区以外的受管格默认会落进
    ``managed_sheet_unmanaged_cells``；OO→HTML rematerialize 会把那些格从 OO 的
    sharedString / IEEE 浮点口径改回 materialize 的 inlineStr / 规整小数，于是
    **项数对齐但内容不等** 的假漂移（真栈 `adapter_unmanaged_region_drift`，
    coverage 403/403）。并进来后它们按受管格排除，真正的未管理格仍逐字比对。
    """
    lim = limits or load_limits()
    managed_coords = _managed_coordinates(
        contract=contract, region=region, binding=binding, scan=scan
    )
    if extra_managed_coords:
        managed_coords = frozenset(managed_coords | set(extra_managed_coords))
    with zipfile.ZipFile(path) as zf:
        buckets = _classify_parts(
            zf,
            region=region,
            metadata_sheet=binding.metadata_sheet,
            extra_managed_sheet_parts=extra_managed_sheet_parts,
        )
        aspects: dict[str, str] = {}
        coverage: dict[str, int] = {}

        # 兄弟受管 sheet 的跨表引用传播（R4）：按声明逆替换后的字节，两个 managed_sheet_*
        # aspect 共用同一份。不满足条件时为 None ⇒ 两处照旧读 zip 原始字节。
        propagated_sheet = _propagated_managed_sheet_bytes(
            zf,
            region.sheet_part,
            propagation=propagation,
            row_shift=row_shift,
            limits=lim,
        )

        cell_digest, cell_count = _managed_sheet_cell_digest(
            zf,
            region.sheet_part,
            managed=managed_coords,
            row_shift=row_shift,
            total_formula_rows=total_formula_rows,
            part_bytes=propagated_sheet,
        )
        aspects["managed_sheet_unmanaged_cells"] = cell_digest
        coverage["managed_sheet_unmanaged_cells"] = cell_count

        struct_digest, struct_count = _sheet_structure_digest(
            zf,
            region.sheet_part,
            row_shift=row_shift,
            collapse_rows=structure_collapse_rows,
            part_bytes=propagated_sheet,
        )
        aspects["managed_sheet_structure"] = struct_digest
        coverage["managed_sheet_structure"] = struct_count

        shared_digest, shared_count = _shared_strings_prefix_digest(
            zf, limit_count=shared_strings_limit
        )
        aspects["shared_strings_prefix"] = shared_digest
        coverage["shared_strings_prefix"] = shared_count

        # 🔴 归一化必须覆盖计划点名的**每一个** part，不能只覆盖 `other_sheet_parts`。
        #
        #    首版只归一化了引用侧 sheet 那一桶，接到真实入口后 K11 端到端**当场打红**：
        #    definedNames 的传播改的是 `xl/workbook.xml`，它落在 **`workbook_and_styles`**
        #    桶里 ⇒ 那一桶仍按逐字节比对 ⇒ 判漂移。
        #
        #    这个缺口只有在真实入口上才暴露：N1 的 helper 判据只喂引用侧 sheet，
        #    永远碰不到 workbook.xml。
        propagated_parts = (
            {entry.part for entry in propagation.propagations}
            if propagation is not None
            else set()
        )
        for aspect in UNMANAGED_ASPECTS:
            if aspect in aspects:
                continue
            parts = buckets[aspect]
            aspects[aspect] = canonical_digest(
                {
                    part: (
                        _propagation_normalised_digest(
                            zf, part, plan=propagation, limits=lim
                        )
                        if part in propagated_parts
                        else _part_digest(zf, part, limits=lim)
                    )
                    for part in sorted(parts)
                }
            )
            coverage[aspect] = len(parts)

        classified = {p for parts in buckets.values() for p in parts}
        skipped = (
            set(DERIVED_PARTS)
            | {region.sheet_part, *extra_managed_sheet_parts}
            | {
                part
                for name, part in _sheet_parts(zf).items()
                if name == binding.metadata_sheet
            }
            | {n for n in zf.namelist() if n.startswith("xl/tables/")}
        )
        all_entries = {n for n in zf.namelist() if not n.endswith("/")}
        unaccounted = sorted(all_entries - classified - skipped)
        if unaccounted:
            raise UnmanagedRegionDriftError(
                f"未管理区域分类漏了 {len(unaccounted)} 个部件，首个 {unaccounted[0]!r} —— "
                "catch-all 桶必须兜住全部剩余条目，否则新部件类别会悄悄不被检查"
            )
        return UnmanagedRegionDigest(
            aspects=aspects, coverage=coverage, part_count=len(all_entries)
        )


def verify_unmanaged_regions(
    *,
    before: Path,
    after: Path,
    contract: SyncContract,
    region: ManagedRegion,
    binding: ExcelIdentityBinding,
    scan: RowIdentityScan | None = None,
    limits: SyncLimits | None = None,
    row_shift: RowChangeCarrier | None = None,
    total_formula_rows: Sequence[int] = (),
    propagation: Any | None = None,
    extra_managed_sheet_parts: frozenset[str] | set[str] = frozenset(),
    extra_managed_coords: frozenset[str] | set[str] = frozenset(),
) -> UnmanagedRegionReport:
    """Task 38 的 `verify_unmanaged_regions` 的**共用实现**。

    返回 Task 13 的 :class:`UnmanagedRegionReport`（不另立一套报告类型），`equivalent=False`
    时必须给出首个差异位置（该类型的 `__post_init__` 会强制这一点）。

    ═══ `row_shift`：为什么这不是放宽判据（Requirement 6.9）═══

    归一化用的是 **materialize 之前冻结的声明值** `plan.count`，不是从 diff 事后推断出的
    观测值。于是三条同时成立：

    * 实测位移量 == 声明 ⇒ 归一化后行号对得上 ⇒ 判等价；
    * 实测位移量 != 声明 ⇒ 归一化后行号对不上 ⇒ 仍判漂移；
    * 非位移性改动（值 / 样式 / 公式 / 别的部件）⇒ 归一化碰不到它们 ⇒ 仍判漂移。

    事后推断位移量等于让被检查对象自己声明自己合法，那才是放宽（design.md 拒绝方案第 3 条）。
    """
    lim = limits or load_limits()
    # 🔴 before 侧 digest 是**不变量**：它只依赖 before 文件字节 + region/binding/extra 判别
    # 子（不含 after-only 的 row_shift/propagation/shared_strings_limit）。before 是已发布
    # 不可变 substrate，同字节永远算出同 digest。按 before 字节 sha256 + 判别子进程内 LRU
    # 缓存，命中时省掉一次整簿逐 part 字节 digest（materialize 的 verify 每次都重算它）。
    # after 侧照常每次算（它是本次产物，必变）；漂移判定的比较逻辑一字不动 —— 只避免重算
    # 不变量，不弱化任何校验。（spec oo-html-writeback-performance ROI-4）
    #
    # 键用 before 字节 sha256 而非路径/revision：D4-29 的 before-normalization 依赖 after
    # （每次不同），其 before 字节随 after 变 → sha 变 → 自然 miss，无需特判排除，也不会误命中。
    from app.services.workpaper_sync.parse_cache import BEFORE_DIGEST_CACHE

    before_sha = _file_sha256_cached(before, limits=lim)
    # extra_managed_coords 必须进缓存键：同 sheet 兄弟区并集变了就不能复用旧 digest，
    # 否则会把「兄弟受管格」误当成未管理（或反过来）而放行/误杀。
    extra_coords_key = ",".join(sorted(str(c) for c in extra_managed_coords))
    # 🔴 塌陷邻域也必须进缓存键：它会改变 before 侧的结构 digest（把不可逆的端点值换成
    # 哨兵）。不进键就会拿「另一组被删行算出来的 before digest」跟本次 after 比 ——
    # 那是**跨声明串味**，既可能假绿也可能假红。这条与 extra_managed_coords 同理。
    structure_collapse_rows = deletion_collapse_rows(row_shift) if row_shift else frozenset()
    # 🔴 受管坐标集（`_managed_coordinates`）由 region 的行区间 / UUID 列与 scan 行号决定，
    # 而 region 是从 **after** 解析的（插行后 Table ref 变长）⇒ 同一个 before 对不同行数的
    # after 会算出不同的 before digest。这三项不进键时，同进程里先校验 3 行插入、再校验 20 行
    # 插入会命中前一次的 digest ⇒ 假 `adapter_unmanaged_region_drift`（spec
    # d2-skeleton-slot-reuse-and-writeback-speed 真链路实测：632 项 vs 728 项）。
    scan_rows_key = (
        ",".join(str(r) for r in sorted(scan.row_identity_by_row)) if scan is not None else "-"
    )
    before_key = "|".join(
        (
            before_sha,
            str(contract.contract_id),
            str(region.sheet_part),
            str(binding.table_key),
            ",".join(sorted(str(p) for p in extra_managed_sheet_parts)),
            extra_coords_key,
            f"{region.table_ref}@{region.uuid_column}",
            scan_rows_key,
            # 塌陷集合放最后一段：`test_row_deletion_verify_normalisation` 按末段断言它进了键。
            ",".join(str(r) for r in sorted(structure_collapse_rows)),
        )
    )
    base = BEFORE_DIGEST_CACHE.get(before_key)
    if base is None:
        base = unmanaged_region_digest(
            before,
            contract=contract,
            region=region,
            binding=binding,
            scan=scan,
            limits=lim,
            extra_managed_sheet_parts=extra_managed_sheet_parts,
            extra_managed_coords=extra_managed_coords,
            # before 侧**不做**行号归一化（Requirement 6.3），只做对称排除。
            structure_collapse_rows=structure_collapse_rows,
        )
        BEFORE_DIGEST_CACHE.put(before_key, base)
    target = unmanaged_region_digest(
        after,
        contract=contract,
        region=region,
        binding=binding,
        scan=scan,
        limits=lim,
        shared_strings_limit=base.coverage["shared_strings_prefix"],
        # 🔴 只给 after 侧：before 侧本来就是位移前口径。两侧都归一化 = 什么都没归一化。
        row_shift=row_shift,
        # 契约授权扩张的合计行 —— 同样是**写盘之前冻结的声明**，不是从 diff 观测的。
        total_formula_rows=total_formula_rows,
        # 工作簿级传播的**声明**条目 —— 同上，只给 after 侧。
        propagation=propagation,
        extra_managed_sheet_parts=extra_managed_sheet_parts,
        extra_managed_coords=extra_managed_coords,
    )
    for aspect in UNMANAGED_ASPECTS:
        if base.aspects[aspect] != target.aspects[aspect]:
            return UnmanagedRegionReport(
                equivalent=False,
                inspected_aspects=UNMANAGED_ASPECTS,
                first_difference=(
                    f"{aspect}: {base.aspects[aspect][:12]}… → "
                    f"{target.aspects[aspect][:12]}…"
                    f"（before 覆盖 {base.coverage[aspect]} 项，"
                    f"after 覆盖 {target.coverage[aspect]} 项）"
                ),
                details={
                    "before_digest": base.digest,
                    "after_digest": target.digest,
                    "before_coverage": dict(base.coverage),
                    "after_coverage": dict(target.coverage),
                    "managed_sheet": region.sheet_name,
                    "managed_table": region.table_name,
                },
            )
    return UnmanagedRegionReport(
        equivalent=True,
        inspected_aspects=UNMANAGED_ASPECTS,
        details={
            "digest": base.digest,
            "coverage": dict(base.coverage),
            "part_count": base.part_count,
        },
    )


# ═══════════════════════════════════════════════════════════════════════════
# 7. extract（identity-aware，只读）
# ═══════════════════════════════════════════════════════════════════════════


class FormulaTamperKind(str, Enum):
    """受保护单元格（公式 / auto-source）被改动的形态。

    四类各有独立触发条件，因此都可达、都能被变异 falsify。它们**不替代** protected
    冲突：冲突由 Task 14 的 merge 从 projection 值差异生成（Property 24），本枚举只回答
    「为什么变了」，供 :func:`verify_formula_regions` 与 operation error detail 使用。
    """

    #: 公式被替换成字面量（用户直接往公式格里敲了个数）。
    formula_replaced_by_literal = "formula_replaced_by_literal"
    #: 公式文本被改写。
    formula_text_changed = "formula_text_changed"
    #: 原本是 auto-source 字面量的格被写进了公式。
    formula_added_to_literal_cell = "formula_added_to_literal_cell"
    #: auto-source 字面量被改成另一个字面量。
    literal_value_changed = "literal_value_changed"


@dataclass(frozen=True)
class ProtectedCellFinding:
    """一处受保护单元格的篡改观测。"""

    stable_field_key: str
    oo_location: str
    kind: FormulaTamperKind
    baseline: Any
    observed: Any
    row_key: str = ""
    table_key: str | None = None


@dataclass(frozen=True)
class ExtractStats:
    """本次 extract 的可审计观测量（进 operation error detail / evidence trace）。"""

    field_count: int
    table_row_counts: Mapping[str, int]
    chunk_count: int
    rows_per_chunk: int
    archive_bytes: int
    expanded_bytes: int
    carrier_tier: ExtractCarrierTier


@dataclass(frozen=True)
class ExcelExtractOutcome:
    """一次 extract 的全部产物。**纯数据** —— 不含任何写入面。"""

    projection: Projection
    anomalies: tuple[StructuralAnomaly, ...]
    protected_findings: tuple[ProtectedCellFinding, ...]
    identity_inventory: RuntimeIdentityInventory
    unmanaged: UnmanagedRegionDigest
    stats: ExtractStats
    region: ManagedRegion
    scan: RowIdentityScan
    #: stable key → 该受管格当前的**公式文本**。随 representation 持久化后，下一次 extract
    #: 把它当 `baseline_formulas` 传回来，于是「公式被改写成等值字面量」这类值比较看不见的
    #: 篡改也能被 :func:`verify_formula_regions` 抓到。
    formula_inventory: Mapping[str, str] = dataclass_field(default_factory=dict)
    sidecar_path: Path | None = None

    def merge_inputs(self) -> tuple[Projection, tuple[StructuralAnomaly, ...]]:
        """喂给 `merge.merge_projections(incoming=..., structural_anomalies=...)`。"""
        return (self.projection, self.anomalies)

    @property
    def minted_row_identities(self) -> Mapping[int, str]:
        return self.scan.minted_by_row

    def as_dict(self) -> dict[str, Any]:
        return {
            "contract_id": self.projection.contract_id,
            "field_count": self.stats.field_count,
            "table_row_counts": dict(self.stats.table_row_counts),
            "chunk_count": self.stats.chunk_count,
            "rows_per_chunk": self.stats.rows_per_chunk,
            "carrier_tier": self.stats.carrier_tier.value,
            "identity_inventory_sha256": self.identity_inventory.inventory_digest,
            "unmanaged_region_digest": self.unmanaged.digest,
            "unmanaged_region_coverage": dict(self.unmanaged.coverage),
            "formula_inventory_sha256": canonical_digest(
                {
                    "schema_version": "excel-formula-inventory:v1",
                    "formulas": dict(sorted(self.formula_inventory.items())),
                }
            ),
            "formula_inventory_size": len(self.formula_inventory),
            "anomalies": [
                {
                    "kind": a.kind.value,
                    "stable_field_key": a.stable_field_key,
                    "row_key": a.row_key,
                    "table_key": a.table_key,
                    "oo_location": a.oo_location,
                }
                for a in self.anomalies
            ],
            "protected_findings": [
                {
                    "stable_field_key": f.stable_field_key,
                    "kind": f.kind.value,
                    "oo_location": f.oo_location,
                }
                for f in self.protected_findings
            ],
            "minted_row_identities": dict(sorted(self.scan.minted_by_row.items())),
        }


def assert_engine_entry_definitions(definitions: FrozenEntryDefinitions) -> None:
    """engine 入口的 frozen 身份门（design §Extract 第 1 条）。

    三条判据**全部委派**给既有单一真源，本函数只负责「在 extract 入口真的跑一遍」：

    * `assert_bundle_usable` —— bundle 必须 approved、四 slot 齐全（candidate /
      unapproved 在这里就被拒）；
    * `assert_authority_model_contract_pairing` —— `projection_contract` 必须有 approved
      contract child，typed null marker 不得冒充；
    * `assert_contract_identity_frozen` —— contract canonical digest 必须等于 bundle 的
      contract slot digest，并顺带比对 template/instrumentation slot（alias 漂移）。

    委派而不是重写：重写一份会让任一侧被短路都不改变行为 ⇒ 变异检验判 GREEN。
    `bundle is None` 单独拒 —— 那意味着调用方绕过了 Task 36 的 loader 自己拼了一个
    `FrozenEntryDefinitions`。
    """
    if definitions.bundle is None:
        raise ExcelExtractError(
            f"entry {definitions.entry_id}: FrozenEntryDefinitions 没有 frozen definition "
            "bundle —— extract 只接受 Task 36 `ExcelEntryDefinitionLoader.load()` 的产物，"
            "不接受手工拼装的身份（否则 bundle/contract/authority 三向锁死全部落空）"
        )
    assert_bundle_usable(definitions.bundle, entry_id=definitions.entry_id)
    assert_authority_model_contract_pairing(
        authority_model=definitions.bundle.authority_model,
        contract=definitions.contract,
        bundle=definitions.bundle,
        entry_id=definitions.entry_id,
    )
    assert_contract_identity_frozen(
        contract=definitions.contract,
        bundle=definitions.bundle,
        entry_id=definitions.entry_id,
    )


def _instantiate(stable_key: str, row_identity: str) -> str:
    return stable_key.replace("{row_uuid}", row_identity)


def _classify_protected_tamper(
    *,
    stable_key: str,
    oo_location: str,
    observed_value: Any,
    observed_formula: str | None,
    baseline: Projection | None,
    baseline_formulas: Mapping[str, str] | None,
    value_type: ValueType,
    row_identity: str,
    table_key: str | None,
) -> ProtectedCellFinding | None:
    """受保护格的四类篡改分类。**公式层先判、值层后判**，四条互不重叠。

    公式层优先的理由：把 `=SUM(...)` 换成一个恰好等于计算结果的字面量时，值层看不出任何
    差异（这正是最容易被漏掉的形态）；反过来，公式文本没变而缓存值变了只可能是重算结果，
    那才该归到值层。两层都没有 baseline 时返回 `None`（不猜「原本是什么」）。
    """
    base_formula = (baseline_formulas or {}).get(stable_key)
    if baseline_formulas is not None:
        if base_formula and not observed_formula:
            return ProtectedCellFinding(
                stable_field_key=stable_key,
                oo_location=oo_location,
                kind=FormulaTamperKind.formula_replaced_by_literal,
                baseline=base_formula,
                observed=observed_value,
                row_key=row_identity,
                table_key=table_key,
            )
        if base_formula and observed_formula and base_formula != observed_formula:
            return ProtectedCellFinding(
                stable_field_key=stable_key,
                oo_location=oo_location,
                kind=FormulaTamperKind.formula_text_changed,
                baseline=base_formula,
                observed=observed_formula,
                row_key=row_identity,
                table_key=table_key,
            )
        if not base_formula and observed_formula:
            return ProtectedCellFinding(
                stable_field_key=stable_key,
                oo_location=oo_location,
                kind=FormulaTamperKind.formula_added_to_literal_cell,
                baseline=baseline.get(stable_key).value
                if baseline is not None and baseline.get(stable_key) is not None
                else None,
                observed=observed_formula,
                row_key=row_identity,
                table_key=table_key,
            )
    if baseline is None:
        return None
    before = baseline.get(stable_key)
    if before is None:
        return None
    if observed_formula and base_formula == observed_formula:
        # 公式文本未变 ⇒ 缓存值差异只是重算结果，不构成篡改。
        return None
    try:
        unchanged = normalize_value(before.value, value_type) == normalize_value(
            observed_value, value_type
        )
    except ValueNormalizationError:
        unchanged = before.value == observed_value
    if unchanged:
        return None
    return ProtectedCellFinding(
        stable_field_key=stable_key,
        oo_location=oo_location,
        kind=FormulaTamperKind.literal_value_changed,
        baseline=before.value,
        observed=observed_value,
        row_key=row_identity,
        table_key=table_key,
    )


def _resolve_field_column(
    spec: FieldSpec, *, table: TableSpec, region: ManagedRegion, binding: ExcelIdentityBinding
) -> str:
    """受管字段的 Excel 列。动态列必须有**实测绑定**，绝不按声明列右移猜。"""
    cell = spec.cell
    if cell is None:
        raise ManagedRegionResolutionError(
            f"xlsx 受管字段 {spec.stable_field_key!r} 缺 cell 声明 —— 契约校验器本应拦住"
        )
    if table.dynamic_columns is None or spec.column_key is None:
        return cell.column
    bound = binding.dynamic_column_columns.get(table.table_key)
    if not bound:
        raise DynamicColumnBindingMissingError(
            f"契约表 {table.table_key!r} 声明了 dynamic_columns，但 identity binding 未提供"
            "`{slot}_{seq}` → Excel 列的实测绑定 —— 按声明列右移猜会把某单位的金额读到"
            "另一家名下（Requirement 6.4）"
        )
    column = bound.get(spec.column_key)
    if not column:
        raise DynamicColumnBindingMissingError(
            f"契约表 {table.table_key!r} 的动态列 {spec.column_key!r} 没有实测列绑定"
            f"（已绑定 {sorted(bound)}）"
        )
    if not region.contains_column(column):
        raise ManagedRegionResolutionError(
            f"动态列 {spec.column_key!r} 绑定到 {column}，落在 Table ref "
            f"{region.table_ref} 的列跨度之外"
        )
    return column


def _read_cell_view(
    path: Path,
    *,
    sheet_name: str,
    columns: frozenset[str],
    rows: range,
    data_only: bool,
) -> dict[str, Any]:
    """一遍 `read_only` 流式读出需要的格。返回 `{坐标: 值}`（只含非空）。

    ``read_only=True`` 让 openpyxl 逐行流式解析而不建整表对象。两个视图各读一遍：

    * ``data_only=True`` → **缓存/计算值**。它才是 projection 的值（受保护格的值也是它），
      因为 Task 14 的三方 merge 要按 `value_type` 规范化后比较 —— 把公式文本当
      `amount` 值塞进去会让每个公式字段都变成 `type_normalization_failure`
      schema 冲突，protected 冲突（Property 24）永远不可达。
    * ``data_only=False`` → **公式文本**。它进独立的 formula inventory，供
      :func:`verify_formula_regions` 检测「公式被改写 / 被替换成恰好等于计算结果的字面量」
      这类值比较看不见的篡改。

    只读打开，不写任何字节。
    """
    wanted = {column_index_from_string(col) for col in columns}
    out: dict[str, Any] = {}
    with _acquire_read_only_workbook(path, data_only=data_only) as wb:
        if sheet_name not in wb.sheetnames:
            raise IdentityCarrierMissingError(
                f"受管 sheet {sheet_name!r} 打不开（workbook 里有 {wb.sheetnames}）—— "
                "Table 关联指向的 sheet 必须存在"
            )
        ws = wb[sheet_name]
        min_col = min(wanted) if wanted else 1
        max_col = max(wanted) if wanted else 1
        for row_cells in ws.iter_rows(
            min_row=rows.start, max_row=rows.stop - 1, min_col=min_col, max_col=max_col
        ):
            # 🔴 `read_only=True` 下空格是 `EmptyCell`，**没有** `.row` / `.column` 属性。
            # 按位置推列（`min_col + 偏移`）、从任一实格取行号；全空行直接跳过。
            row_number = next(
                (getattr(c, "row", None) for c in row_cells if getattr(c, "row", None)),
                None,
            )
            if row_number is None:
                continue
            for offset, cell in enumerate(row_cells):
                column_index = min_col + offset
                if column_index not in wanted:
                    continue
                value = getattr(cell, "value", None)
                if value is None:
                    continue
                out[f"{get_column_letter(column_index)}{row_number}"] = value
    return out


def _needed_columns_and_rows(
    *,
    contract: SyncContract,
    region: ManagedRegion,
    binding: ExcelIdentityBinding,
) -> tuple[frozenset[str], range]:
    if is_static_region(binding):
        # ── 静态区：columns 起手集合**不含** uuid_column（静态无 UUID 列）──
        _, statics = managed_tables_of(contract, binding=binding)
        columns_static: set[str] = set()
        first = region.first_row
        last = region.last_row
        for table in statics:
            for spec in table.fields:
                columns_static.add(
                    _resolve_field_column(spec, table=table, region=region, binding=binding)
                )
                if spec.cell is not None and spec.cell.static_row is not None:
                    first = min(first, spec.cell.static_row)
                    last = max(last, spec.cell.static_row)
        return frozenset(columns_static), range(first, last + 1)
    dynamic, statics = managed_tables_of(contract, binding=binding)
    columns = {region.uuid_column}
    first = region.first_row
    last = region.last_row
    for table in (dynamic, *statics):
        for spec in table.fields:
            columns.add(
                _resolve_field_column(spec, table=table, region=region, binding=binding)
            )
            if spec.cell is not None and spec.cell.static_row is not None:
                first = min(first, spec.cell.static_row)
                last = max(last, spec.cell.static_row)
    return frozenset(columns), range(first, last + 1)


def extract_projection(
    *,
    artifact: Path,
    definitions: FrozenEntryDefinitions,
    binding: ExcelIdentityBinding,
    substrate_role: SubstrateRole | str,
    artifact_kind: ArtifactKind | str,
    artifact_state: ArtifactState | str,
    baseline: Projection | None = None,
    baseline_formulas: Mapping[str, str] | None = None,
    limits: SyncLimits | None = None,
    sidecar_path: Path | None = None,
    retain_identity_inventory: bool = True,
    retired_row_identities: Iterable[str] = (),
) -> ExcelExtractOutcome:
    """按 representation 固定的 stable identity 反读受管字段。

    `retired_row_identities` 只用于同一次提交里反读刚物化的产物：见
    :func:`assert_identity_inventory_retained`。

    执行顺序即判据（不可交换）：

    1. **substrate 准入**（Task 13 `assert_substrate_usable`）—— quarantined incoming /
       upgrade candidate 在 engine 入口就拒；
    2. **OOXML 安全与容量门**（Task 11 `validate_ooxml_artifact`）—— ZIP magic / entry 名 /
       entry 数 / 压缩体积 / 流式展开量与压缩比，全部在任何解析之前；
    3. **受管区域**由 Excel Table ↔ sheet 关联求解（禁 `sheet_id` / 展示名）；
    4. **identity 扫描**（空 / 重复 / tombstone 复现分类）；
    5. **运行时载体准入 + 保留门**（Property 66，`definitions` 冻结的预期）；
    6. **逐块读受管字段**，行/field 预算边读边判（Property 60）；
    7. **未管理区域 digest**，供 rematerialize 反读比对。

    `baseline` / `baseline_formulas` 给了才计算受保护格的 tamper 分类：没有 baseline 时
    **不猜**「原本是什么」。两条分支都是真实调用点 —— HTML→OO 首次读当前 representation
    无 baseline，OO→HTML 读 incoming 时必然有 client-confirmed base 与它的 formula
    inventory（后者由上一次 extract 产出并随 representation 持久化）。
    """
    lim = limits or load_limits()
    contract = definitions.contract
    entry_id = definitions.entry_id

    assert_engine_entry_definitions(definitions)
    assert_substrate_usable(
        role=substrate_role, artifact_kind=artifact_kind, artifact_state=artifact_state
    )
    ooxml = _validate_ooxml_cached(artifact, document_type="xlsx", limits=lim)

    try:
        with zipfile.ZipFile(artifact) as zf:
            region = resolve_managed_region(zf, contract=contract, binding=binding)
            columns, rows = _needed_columns_and_rows(
                contract=contract, region=region, binding=binding
            )
    except FingerprintError as exc:
        # 窄类型转译：结构采集失败绝不降级成「本项目无此数据」。
        raise IdentityCarrierMissingError(
            f"entry {entry_id}: workbook 结构采集失败，无法定位受管区域: {exc}"
        ) from exc

    if is_static_region(binding):
        return _extract_static_projection(
            artifact=artifact,
            definitions=definitions,
            binding=binding,
            region=region,
            columns=columns,
            rows=rows,
            baseline=baseline,
            baseline_formulas=baseline_formulas,
            limits=lim,
            ooxml=ooxml,
            sidecar_path=sidecar_path,
            retain_identity_inventory=retain_identity_inventory,
            entry_id=entry_id,
        )

    cells = _read_cell_view(
        artifact,
        sheet_name=region.sheet_name,
        columns=columns,
        rows=rows,
        data_only=True,
    )
    formula_cells = {
        coord: str(value)
        for coord, value in _read_cell_view(
            artifact,
            sheet_name=region.sheet_name,
            columns=columns,
            rows=rows,
            data_only=False,
        ).items()
        if isinstance(value, str) and value.startswith("=")
    }
    raw_uuid_by_row = {
        row: str(cells.get(f"{region.uuid_column}{row}") or "").strip()
        for row in region.row_span
    }
    dynamic_table, static_tables = managed_tables_of(contract, binding=binding)
    scan = _scan_row_identities(
        table=dynamic_table,
        sheet_name=region.sheet_name,
        uuid_column=region.uuid_column,
        raw_by_row=raw_uuid_by_row,
        artifact_sha256=_file_sha256_cached(artifact, limits=lim),
        tombstoned=binding.tombstoned_row_keys,
    )

    with zipfile.ZipFile(artifact) as zf:
        inventory = read_runtime_identity_inventory(
            zf,
            region=region,
            binding=binding,
            raw_uuid_by_row=raw_uuid_by_row,
            limits=lim,
        )
    tier = assert_identity_carriers_usable(
        inventory, contract=contract, entry_id=entry_id
    )
    # 多受管 sheet：冻结 inventory 只锁主 binding；sibling 表列跨度不同，不得拿主表期望比对。
    if retain_identity_inventory:
        assert_identity_inventory_retained(
            expected=definitions.identity_inventory,
            observed=inventory,
            entry_id=entry_id,
            retired_row_identities=retired_row_identities,
        )

    budget = StreamingProjectionBudget(lim)
    values: dict[str, FieldValue] = {}
    formula_inventory: dict[str, str] = {}
    formula_signatures: dict[str, str] = {}
    anomalies: list[StructuralAnomaly] = []
    findings: list[ProtectedCellFinding] = []
    chunk_count = 0
    sidecar_writer = (
        _SidecarWriter(sidecar_path, contract=contract, region=region)
        if sidecar_path is not None
        else None
    )

    try:
        # ── 7.1 静态受管块（不按行展开）──────────────────────────────
        for static_table in static_tables:
            _collect_fields(
                specs=[
                    spec for spec in static_table.fields if spec.cell is not None
                ],
                row_identity="",
                excel_rows=(),
                cells=cells,
                formula_cells=formula_cells,
                table=static_table,
                region=region,
                binding=binding,
                values=values,
                formula_inventory=formula_inventory,
                formula_signatures=formula_signatures,
                anomalies=anomalies,
                findings=findings,
                baseline=baseline,
                baseline_formulas=baseline_formulas,
                budget=budget,
                sidecar=sidecar_writer,
            )

        # ── 7.2 行域字段按 identity 分块 ─────────────────────────────
        identities = scan.ordered_identities
        chunk_size = rows_per_chunk(lim)
        for chunk in _chunked(identities, chunk_size):
            chunk_count += 1
            for identity in chunk:
                budget.add_row(dynamic_table.table_key)
                _collect_fields(
                    specs=list(dynamic_table.fields),
                    row_identity=identity,
                    excel_rows=scan.rows_by_identity[identity],
                    cells=cells,
                    formula_cells=formula_cells,
                    table=dynamic_table,
                    region=region,
                    binding=binding,
                    values=values,
                    formula_inventory=formula_inventory,
                    formula_signatures=formula_signatures,
                    anomalies=anomalies,
                    findings=findings,
                    baseline=baseline,
                    baseline_formulas=baseline_formulas,
                    budget=budget,
                    sidecar=sidecar_writer,
                )
        anomalies.extend(
            _identity_anomalies(
                scan=scan, table=dynamic_table, region=region, contract=contract
            )
        )
    except BaseException:
        # 🔴 越界/异常中止时删掉半成品 sidecar：留一个被截断的 gzip 在盘上，就是
        # Requirement 14.11 明令禁止的「静默截断」—— 下游会把它当完整 projection 读。
        if sidecar_writer is not None:
            sidecar_writer.close()
            sidecar_writer = None
            sidecar_path.unlink(missing_ok=True)  # type: ignore[union-attr]
        raise
    finally:
        if sidecar_writer is not None:
            sidecar_writer.close()

    projection = Projection(
        contract_id=contract.contract_id,
        semantic_version=contract.semantic_version,
        document_type=contract.document_type,
        values=values,
        row_keys={dynamic_table.table_key: identities},
        formula_signatures=formula_signatures,
    )
    projection.assert_matches_contract(contract)

    unmanaged = unmanaged_region_digest(
        artifact,
        contract=contract,
        region=region,
        binding=binding,
        scan=scan,
        limits=lim,
    )
    return ExcelExtractOutcome(
        projection=projection,
        anomalies=tuple(anomalies),
        protected_findings=tuple(findings),
        identity_inventory=inventory,
        unmanaged=unmanaged,
        stats=ExtractStats(
            field_count=budget.field_count,
            table_row_counts=budget.table_row_counts,
            chunk_count=chunk_count,
            rows_per_chunk=chunk_size,
            archive_bytes=ooxml.archive_bytes,
            expanded_bytes=ooxml.expanded_bytes,
            carrier_tier=tier,
        ),
        region=region,
        scan=scan,
        formula_inventory=dict(sorted(formula_inventory.items())),
        sidecar_path=sidecar_path,
    )


def _assert_static_anchor_retained(
    *,
    expected: EntryIdentityInventory,
    observed: RuntimeIdentityInventory,
    binding: ExcelIdentityBinding,
    entry_id: str,
) -> None:
    """静态受管区的保留门（Property 4）：只断言 definedName 锚点在往返后仍在。

    静态区无 row UUID 载体，故**不比** row identity 清册（那是动态区判据）；但它的
    workbook-scope definedName 是唯一区域锚点，等价于动态区的 Excel Table —— 缺它必须
    fail-closed。同时 `_GT_SYNC` 隐藏 metadata sheet（runtime binding 载体）也必须保留。
    """
    where = f"entry {entry_id}"
    if binding.defined_name not in set(observed.defined_names):
        raise IdentityRetentionError(
            f"{where}: 静态受管区 definedName {binding.defined_name!r} 在 OO 往返后丢失 —— "
            "区域锚点没了，阻断 engine gate（Property 4 / 66）"
        )
    if binding.defined_name not in set(expected.defined_names):
        raise IdentityRetentionError(
            f"{where}: 冻结 inventory 未记录静态受管区 definedName "
            f"{binding.defined_name!r} —— representation 身份不完整"
        )
    if expected.hidden_sheet_present and not observed.hidden_sheet_present:
        raise IdentityRetentionError(
            f"{where}: 隐藏 metadata sheet 在 OO 往返后消失"
        )


def _extract_static_projection(
    *,
    artifact: Path,
    definitions: FrozenEntryDefinitions,
    binding: ExcelIdentityBinding,
    region: ManagedRegion,
    columns: frozenset[str],
    rows: range,
    baseline: Projection | None,
    baseline_formulas: Mapping[str, str] | None,
    limits: SyncLimits,
    ooxml: Any,
    sidecar_path: Path | None,
    retain_identity_inventory: bool,
    entry_id: str,
) -> ExcelExtractOutcome:
    """静态受管区反读（Requirement 3.4/3.5）：按绝对坐标收字段，跳 identity scan / uuid。

    与 :func:`extract_projection` 动态路径的差别（全部因「无动态行维度」而来）：
    * 不采 `raw_uuid_by_row`、不调 `_scan_row_identities`（`scan=None`）；
    * 不走 7.2 行域 chunk 循环；只走 7.1 静态块按 `static_row` 收字段；
    * identity 保留门用 :func:`_assert_static_anchor_retained`（只断 definedName 锚点，不比 row 清册）；
    * `unmanaged_region_digest(scan=None, row_shift=None)` —— 静态区无插行位移。
    """
    contract = definitions.contract
    _, static_tables = managed_tables_of(contract, binding=binding)

    cells = _read_cell_view(
        artifact,
        sheet_name=region.sheet_name,
        columns=columns,
        rows=rows,
        data_only=True,
    )
    formula_cells = {
        coord: str(value)
        for coord, value in _read_cell_view(
            artifact,
            sheet_name=region.sheet_name,
            columns=columns,
            rows=rows,
            data_only=False,
        ).items()
        if isinstance(value, str) and value.startswith("=")
    }

    with zipfile.ZipFile(artifact) as zf:
        inventory = read_runtime_identity_inventory(
            zf,
            region=region,
            binding=binding,
            raw_uuid_by_row={},  # 静态区无 row UUID
            limits=limits,
        )
    if retain_identity_inventory:
        _assert_static_anchor_retained(
            expected=definitions.identity_inventory,
            observed=inventory,
            binding=binding,
            entry_id=entry_id,
        )

    budget = StreamingProjectionBudget(limits)
    values: dict[str, FieldValue] = {}
    formula_inventory: dict[str, str] = {}
    formula_signatures: dict[str, str] = {}
    anomalies: list[StructuralAnomaly] = []
    findings: list[ProtectedCellFinding] = []
    sidecar_writer = (
        _SidecarWriter(sidecar_path, contract=contract, region=region)
        if sidecar_path is not None
        else None
    )
    try:
        for static_table in static_tables:
            _collect_fields(
                specs=[spec for spec in static_table.fields if spec.cell is not None],
                row_identity="",
                excel_rows=(),
                cells=cells,
                formula_cells=formula_cells,
                table=static_table,
                region=region,
                binding=binding,
                values=values,
                formula_inventory=formula_inventory,
                formula_signatures=formula_signatures,
                anomalies=anomalies,
                findings=findings,
                baseline=baseline,
                baseline_formulas=baseline_formulas,
                budget=budget,
                sidecar=sidecar_writer,
            )
    except BaseException:
        if sidecar_writer is not None:
            sidecar_writer.close()
            sidecar_writer = None
            sidecar_path.unlink(missing_ok=True)  # type: ignore[union-attr]
        raise
    finally:
        if sidecar_writer is not None:
            sidecar_writer.close()

    projection = Projection(
        contract_id=contract.contract_id,
        semantic_version=contract.semantic_version,
        document_type=contract.document_type,
        values=values,
        row_keys={},  # 静态区无行域表
        formula_signatures=formula_signatures,
    )
    projection.assert_matches_contract(contract)

    unmanaged = unmanaged_region_digest(
        artifact,
        contract=contract,
        region=region,
        binding=binding,
        scan=None,
        limits=limits,
    )
    return ExcelExtractOutcome(
        projection=projection,
        anomalies=tuple(anomalies),
        protected_findings=tuple(findings),
        identity_inventory=inventory,
        unmanaged=unmanaged,
        stats=ExtractStats(
            field_count=budget.field_count,
            table_row_counts=budget.table_row_counts,
            chunk_count=0,
            rows_per_chunk=rows_per_chunk(limits),
            archive_bytes=ooxml.archive_bytes,
            expanded_bytes=ooxml.expanded_bytes,
            carrier_tier=ExtractCarrierTier.instrumented_identity,
        ),
        region=region,
        scan=None,
        formula_inventory=dict(sorted(formula_inventory.items())),
        sidecar_path=sidecar_path,
    )


def _file_sha256(path: Path, *, limits: SyncLimits) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(limits.chunk_bytes)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


# ═══════════════════════════════════════════════════════════════════════════
# 按文件内容记忆化的纯文件级 IO（性能，不改判据）
#
# ``sha256`` 与 OOXML 安全门只依赖文件字节：同一物理 artifact 无论被几个 binding
# 反读、无论被同一次 GET 端点请求几次，结果都恒等。多 sheet 大底稿（如 D4-营业收入）
# 的 ``extract`` 会 ``for binding in _all_bindings()`` 逐个 binding 各跑一遍
# ``extract_projection``，其中 ``validate_ooxml_artifact`` 会**流式解压整册**、
# ``_file_sha256`` 会**全量读一遍文件**。N 个 binding = N 次全量解压 + N 次全量哈希，
# 这是 store-projection 端点几十秒耗时的数量级来源。
#
# 缓存键含 (path, mtime_ns, size)：published substrate 运行时不变，命中率高；一旦文件
# 被重写（mtime/size 变）自动失效，绝不会读到旧内容。缓存有上限，满则清空（只读结果、
# 无副作用，重算即可），不会无界增长。
# ═══════════════════════════════════════════════════════════════════════════

_FILE_IO_CACHE_MAX_ENTRIES: Final[int] = 64
_sha256_cache: dict[tuple[str, int, int], str] = {}
_ooxml_cache: dict[tuple[Any, ...], Any] = {}


def _file_cache_key(path: Path) -> tuple[str, int, int] | None:
    """(resolved_path, mtime_ns, size)；无法 stat（文件不存在等）返回 None → 不缓存。"""
    try:
        st = path.stat()
    except OSError:
        return None
    return (str(path.resolve()), st.st_mtime_ns, st.st_size)


def _file_sha256_cached(path: Path, *, limits: SyncLimits) -> str:
    # sha256 只依赖文件字节（limits 仅提供 chunk 读取粒度，不影响结果值），故缓存键不含 limits。
    key = _file_cache_key(path)
    if key is None:
        return _file_sha256(path, limits=limits)
    hit = _sha256_cache.get(key)
    if hit is not None:
        return hit
    value = _file_sha256(path, limits=limits)
    if len(_sha256_cache) >= _FILE_IO_CACHE_MAX_ENTRIES:
        _sha256_cache.clear()
    _sha256_cache[key] = value
    return value


def _ooxml_budget_fingerprint(limits: SyncLimits) -> tuple[Any, ...]:
    """OOXML 门判据依赖的**全部**阈值指纹 —— 任一变化即让缓存失效（不误命中）。

    门的结果取决于这些预算与策略版本；把它们纳入键，才不会出现「宽松 limits 缓存了
    通过的 report，严格 limits 命中缓存跳过应有的 BudgetExceededError」这类安全门被
    静默旁路的错误（test_*_budget_is_wired_into_extract 守护此不变量）。
    """
    return (
        limits.max_compressed_bytes,
        limits.max_expanded_bytes,
        limits.max_zip_entries,
        limits.max_compression_ratio,
        limits.ooxml.policy_version,
    )


def _validate_ooxml_cached(path: Path, *, document_type: str, limits: SyncLimits) -> Any:
    base = _file_cache_key(path)
    if base is None:
        return validate_ooxml_artifact(path, document_type=document_type, limits=limits)
    key = (*base, document_type, *_ooxml_budget_fingerprint(limits))
    hit = _ooxml_cache.get(key)
    if hit is not None:
        return hit
    report = validate_ooxml_artifact(path, document_type=document_type, limits=limits)
    if len(_ooxml_cache) >= _FILE_IO_CACHE_MAX_ENTRIES:
        _ooxml_cache.clear()
    _ooxml_cache[key] = report
    return report


# ═══════════════════════════════════════════════════════════════════════════
# workbook 解析作用域复用（同一 extract 趟内 openpyxl 只解析一次）
#
# 上面两个缓存收掉了「N 个 binding = N 次全量解压 + N 次全量哈希」，但**没有**收
# ``_read_cell_view`` 里的 ``openpyxl.load_workbook``。D4-营业收入实测：39 个 binding ×
# 2 个视图（data_only True/False）= **78 次全簿解析**，cProfile 累计 60.8s（其中
# ``apply_stylesheet`` 22.2s）—— 这是 store-projection 首请求 10s 量级的主项。
# 同一趟 extract 里这 78 次读的是**同一个文件、同一批字节**。
#
# 为什么用「作用域」而不是像上面两个那样挂模块级 dict：
#   * ``load_workbook`` 返回的对象**持有打开的 zip 句柄**。模块级长存 = Windows 上
#     该文件删不掉（staged 产物 / repaired 临时文件都要 ``unlink``），会把一个性能优化
#     变成偶发 PermissionError。
#   * 作用域退出时 ``finally`` 里逐个 ``close()``，句柄生命周期与调用栈严格对齐；
#     作用域之外行为与优化前**逐字节相同**（照旧 load 完即 close）。
#   * ``ContextVar`` 而非全局变量：并发请求各自独立（同一进程里多个 asyncio 任务不串）。
#
# 只改「解析几次」，不改「解析出什么」：read_only workbook 在 openpyxl 下可跨多次
# ``iter_rows``、跨 sheet 重复读，结果恒等（已实证）。
# ═══════════════════════════════════════════════════════════════════════════

_workbook_scope: contextvars.ContextVar[dict[tuple[Any, ...], Any] | None] = (
    contextvars.ContextVar("workpaper_sync_workbook_scope", default=None)
)


@contextlib.contextmanager
def workbook_read_scope() -> Iterator[None]:
    """在本作用域内，同一 ``(文件身份, data_only)`` 的 read_only workbook 只解析一次。

    退出时**无条件**关闭本作用域打开的全部 workbook（含异常路径），因此不会有句柄
    泄漏到作用域之外。嵌套进入时沿用外层缓存（不重复打开、也不提前关闭）。
    """
    if _workbook_scope.get() is not None:
        # 嵌套：外层已建作用域，直接复用（关闭责任留给最外层）。
        yield
        return
    cache: dict[tuple[Any, ...], Any] = {}
    token = _workbook_scope.set(cache)
    try:
        yield
    finally:
        _workbook_scope.reset(token)
        for value in cache.values():
            _close_if_closeable(value)


def _close_if_closeable(value: Any) -> None:
    """关掉持句柄的条目；纯解析结果（:func:`scoped_parse_memo` 的条目）跳过。

    作用域里现在放两类东西：**workbook 对象**（持打开的 zip 句柄，Windows 上不关就删不掉
    文件）与**纯解析结果**（`sheets` / `tables` / digest 元组 —— 没有句柄，也没有 `close`）。
    显式按「有没有 close」分流，而不是靠 `except Exception: pass` 把 `AttributeError`
    一起吞掉：吞掉的话哪天真的关闭失败也看不见。
    """
    closer = getattr(value, "close", None)
    if closer is None:
        return
    try:
        closer()
    except Exception:  # noqa: BLE001 - 关闭失败不得掩盖作用域内的真实异常
        pass


def release_scoped_workbooks(path: Path) -> None:
    """关闭并移出作用域内针对 ``path`` 的全部缓存 workbook。**删该文件之前必须调。**

    🔴 materialize 会造一串临时文件（多趟写的链式中间产物 / `repaired` /
    `g7-noif`），写完就 ``unlink``。这些文件在趟与趟之间会被读（因此会进作用域缓存），
    而缓存持有打开的 zip 句柄 ⇒ Windows 上 ``unlink`` 抛 PermissionError。
    所以「谁删文件，谁先释放句柄」是这条优化的**前置条件**，不是可选的清理动作。

    作用域外调用是安全的空操作（那时本就即用即关）。
    """
    cache = _workbook_scope.get()
    if not cache:
        return
    try:
        target = str(path.resolve())
    except OSError:
        return
    for key in [k for k in cache if isinstance(k[0], tuple) and k[0][0] == target]:
        workbook = cache.pop(key)
        _close_if_closeable(workbook)


@contextlib.contextmanager
def _acquire_read_only_workbook(path: Path, *, data_only: bool) -> Iterator[Any]:
    """拿一个 read_only workbook：作用域内共享，作用域外用完即关。"""
    import openpyxl

    cache = _workbook_scope.get()
    if cache is None:
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=data_only)
        try:
            yield workbook
        finally:
            workbook.close()
        return

    key = (_file_cache_key(path), bool(data_only))
    if key[0] is None:
        # stat 不到（文件不存在等）⇒ 不进缓存，退化成即用即关，交由 openpyxl 抛原生错误。
        workbook = openpyxl.load_workbook(path, read_only=True, data_only=data_only)
        try:
            yield workbook
        finally:
            workbook.close()
        return

    hit = cache.get(key)
    if hit is None:
        hit = openpyxl.load_workbook(path, read_only=True, data_only=data_only)
        cache[key] = hit
    # 作用域持有者负责 close，这里**不**关。
    yield hit


#: 字节身份的作用域键前缀。刻意不是一个路径形态的字符串：
#: :func:`release_scoped_workbooks` 按 ``k[0][0] == str(path.resolve())`` 匹配，
#: 而 `resolve()` 出来的永远是绝对路径 ⇒ 这个 tag 不可能与任何路径相撞，
#: 字节条目因此**不会**被按路径释放误清（也不会反过来遮住某个路径条目）。
_BYTES_SCOPE_TAG: Final[str] = "bytes:sha256"


def _bytes_scope_key(
    data: bytes, *, data_only: bool, read_only: bool
) -> tuple[tuple[Any, ...], bool]:
    """字节身份 + 解析形态 → 作用域键。

    形态（``read_only``）进键而不是被抹掉：``read_only=True`` 的 workbook 不提供
    ``ws._cells`` / ``row_dimensions`` 这些完整 DOM 才有的面，两种解析结果**不可**
    互相冒充（与 ``data_only`` 同一条纪律，design 三点名的那条）。
    """
    identity = (_BYTES_SCOPE_TAG, hashlib.sha256(data).hexdigest(), len(data), read_only)
    return (identity, bool(data_only))


def shared_workbook_from_bytes(
    data: bytes, *, data_only: bool = False, read_only: bool = False
) -> Any:
    """作用域内同一份**字节**的 workbook 只解析一次，返回**共享**对象。

    与 :func:`_acquire_read_only_workbook` 的差别只有「身份怎么算」：那边的输入是
    路径（身份 = 路径 + mtime + size），这边的输入是内存里的字节（身份 = sha256 +
    长度）。缓存**还是同一个** :func:`workbook_read_scope` 的 dict —— 需求 2.2 明令
    不得新引入第二套 workbook 缓存（模块级长存缓存会让 Windows 删不掉临时文件，
    任务 6 已实测：把 `release_scoped_workbooks` 换 no-op 即刻 WinError 32）。

    🔴 **调用方不得改这个 workbook。** 它是完整 DOM（``read_only=False``），因此是可写
    对象，而它被本作用域内后续全部同字节消费方共享：任何就地改动都会串到别人身上。
    需要改的路径（``materialize_transposed_workbook``）必须自己 ``load_workbook``
    一份私有副本 —— 那正是它今天的做法，本函数不给它用。

    「不得改」在实现上不只是口头约定：
    * ``extract_transposed_workbook`` 读格子走 :func:`_cell_ro` 形态的非惰性读取，
      不会往 ``ws._cells`` 里新建空格（openpyxl 的 ``ws.cell()`` 会）；
    * 判据 `test_single_pass_parse_reuse.py` 逐消费方比对共享对象的 ``_cells`` 键集合，
      有人开始就地改就打红。

    作用域之外（cache 为 None）退化成即用即弃的一次性解析 —— 与优化前逐字节相同。
    """
    import openpyxl

    cache = _workbook_scope.get()
    if cache is None:
        return openpyxl.load_workbook(
            io.BytesIO(data), data_only=data_only, read_only=read_only
        )
    key = _bytes_scope_key(data, data_only=data_only, read_only=read_only)
    hit = cache.get(key)
    if hit is None:
        hit = openpyxl.load_workbook(
            io.BytesIO(data), data_only=data_only, read_only=read_only
        )
        cache[key] = hit
    return hit


#: 纯解析结果记忆化条目的键前缀。键形如 `(("parse-memo", kind, identity),)` —— 一元组，
#: 且 `[0][0]` 是这个 tag（不可能等于 `Path.resolve()` 出来的绝对路径）⇒ 与 workbook 条目、
#: 与 `release_scoped_workbooks` 的按路径匹配都不会撞。
_PARSE_MEMO_TAG: Final[str] = "parse-memo"


def _zip_identity(zf: zipfile.ZipFile) -> tuple[str, int, int] | None:
    """一个打开的 ZipFile 的文件身份（路径 + mtime + size），与 workbook 缓存同一口径。

    `BytesIO` 上打开的 zip 没有 `filename` ⇒ 返回 `None`，调用方退化成不记忆化
    （宁可多解析一次，也不拿一个可能撞车的身份去命中缓存）。
    """
    name = getattr(zf, "filename", None)
    if not isinstance(name, str) or not name:
        return None
    return _file_cache_key(Path(name))


def scoped_parse_memo(
    kind: str, identity: tuple[Any, ...] | None, compute: "Any"
) -> Any:
    """作用域内按 ``(kind, identity)`` 记忆化一个**纯解析结果**。

    需求 2 的用户故事原话是「我不希望『读同一个文件三次』这种成本被当成固有成本接受」——
    它不只指 `openpyxl.load_workbook`。真库 D4 的 CPU 段实测同一份产物字节上还有两处
    「每消费方一次」的重复解析：

    * `xl/workbook.xml` + 全部 46 张 sheet 的 `<tableParts>` → `xl/tables/*.xml`
      （`_sheet_part_map` / `parse_tables`）被 78 个 binding 各解析一遍；
    * `xl/sharedStrings.xml` 的前缀 digest 被 117 次 unmanaged 比对各算一遍。

    两者都是**字节的纯函数**（同一份字节 ⇒ 同一个结果），因此可以按文件身份记忆化。

    🔴 **不是第二套缓存**（需求 2.2）：条目挂在**同一个** :func:`workbook_read_scope`
    的 dict 上，作用域退出即全没；这些条目不持任何句柄，因此也不会重演任务 6 那个
    「Windows 删不掉临时文件」的问题。

    ⚠️ 返回的是**共享对象**（list/dict/tuple）。调用方不得就地改它 —— 现有四个消费方
    全是只读（列表推导 / `next(...)` / 取下标），由 `test_single_pass_parse_reuse.py` 的
    「段末重解析一次必须与记忆化的内容相等」判据守着。
    """
    if identity is None:
        return compute()
    cache = _workbook_scope.get()
    if cache is None:
        return compute()
    key = ((_PARSE_MEMO_TAG, kind, identity),)
    if key in cache:
        return cache[key]
    value = compute()
    cache[key] = value
    return value


def _excel_date_serial_as_date(raw: Any, value_type: ValueType) -> Any:
    """`date` 字段上，日期格式的序列值（openpyxl 读成零点 `datetime`）就是那个日期。

    Excel 没有独立的日期类型：日期格 = 序列号 + 日期样式，openpyxl 一律给 `datetime`。
    对 `date` 字段把**零点、无时区**的 `datetime` 还原成 `date`；带时分秒的仍原样交给
    `normalize_value`（它拒绝把时点折叠成日期，记 type_normalization_failure）。
    第一期验收任务 7：D5-4 模板 E12 / F12 的日期格让首版发布基线抽出 `datetime`，
    materialize 规范化失败（`date 字段收到 datetime`）。
    """
    from datetime import datetime, time

    if (
        value_type is ValueType.date
        and isinstance(raw, datetime)
        and raw.tzinfo is None
        and raw.time() == time(0)
    ):
        return raw.date()
    return raw


def _collect_fields(
    *,
    specs: Sequence[FieldSpec],
    row_identity: str,
    excel_rows: Sequence[int],
    cells: Mapping[str, Any],
    formula_cells: Mapping[str, str],
    table: TableSpec,
    region: ManagedRegion,
    binding: ExcelIdentityBinding,
    values: dict[str, FieldValue],
    formula_inventory: dict[str, str],
    formula_signatures: dict[str, str] | None = None,
    anomalies: list[StructuralAnomaly],
    findings: list[ProtectedCellFinding],
    baseline: Projection | None,
    baseline_formulas: Mapping[str, str] | None,
    budget: StreamingProjectionBudget,
    sidecar: "_SidecarWriter | None",
) -> None:
    """把一组受管字段读进 projection，并就地分类结构/保护异常。

    行域字段的 `excel_rows` 可能有多个（复制行造成同 identity 落在多行）：这时逐位置取值，
    **值一致**只留一份、**值不一致**额外记 ``multi_location_divergence`` 并列出全部 OO 地址。
    这两条是不同的事实，故不合并成一条。
    """
    for spec in specs:
        column = _resolve_field_column(
            spec, table=table, region=region, binding=binding
        )
        stable_key = _instantiate(spec.stable_field_key, row_identity)
        if spec.row_scoped:
            coords = [f"{column}{row}" for row in excel_rows]
        else:
            cell = spec.cell
            assert cell is not None and cell.static_row is not None
            coords = [f"{column}{cell.static_row}"]
        observations = [(coord, cells.get(coord)) for coord in coords]
        present = [(coord, value) for coord, value in observations if value is not None]
        if not present:
            # 键缺失即 MISSING（Task 14 用键缺失区分「不存在」与「存在但为空」）。
            continue

        distinct = {_normalised_or_raw(value, spec.value_type) for _, value in present}
        if len(distinct) > 1:
            anomalies.append(
                StructuralAnomaly(
                    kind=SchemaAnomalyKind.multi_location_divergence,
                    stable_field_key=stable_key,
                    detail=(
                        f"同一 stable key 在 {len(present)} 个位置取到不同值 "
                        f"{[coord for coord, _ in present]} —— 连取哪一个都无法决定，"
                        "交人工裁决；不得按第一个位置静默胜出"
                    ),
                    row_key=row_identity,
                    table_key=table.table_key,
                    oo_location=f"{region.sheet_name}!{','.join(c for c, _ in present)}",
                    blocks_stable_keys=(stable_key,),
                )
            )
        coord, raw = present[0]
        oo_location = f"{region.sheet_name}!{coord}"
        observed_formula = formula_cells.get(coord)
        if observed_formula:
            formula_inventory[stable_key] = observed_formula
            if formula_signatures is not None:
                # 公式证据（spec oo-formula-recompute-not-tamper R2）：本行引用归一成 `{r}`；
                # 行域字段再按受管表几何归一他行引用（R6：插行后签名不变）。
                formula_signatures[stable_key] = formula_signature(
                    observed_formula, own_row=int(coord[len(column):]),
                    frame=(region.first_row, region.last_row) if spec.row_scoped else None,
                )

        # 🔴 json：materialize 侧把 value 自身的 JSON 文本落到单元格（见
        #    excel_materialize._normalised_write_value 的对称说明）。extract 必须把这串文本
        #    `json.loads` 解回 Python 对象，projection 才与提交侧持同一形态；否则 raw 字符串
        #    进 `normalize_value` 会被再包一层 `{"v": "<那串>"}` ⇒ Property 65 假红。
        #    解析失败（用户在 OO 里把 JSON 手改坏）→ 保留原串，让下方 normalize 校验记
        #    type_normalization_failure（交人工裁决，绝不静默吞）。
        field_value: Any = _excel_date_serial_as_date(raw, spec.value_type)
        if spec.value_type is ValueType.json and isinstance(raw, str):
            text = raw.strip()
            if text == "":
                field_value = None
            else:
                try:
                    field_value = json.loads(text)
                except (TypeError, ValueError):
                    field_value = raw

        try:
            normalize_value(field_value, spec.value_type)
        except ValueNormalizationError as exc:
            anomalies.append(
                StructuralAnomaly(
                    kind=SchemaAnomalyKind.type_normalization_failure,
                    stable_field_key=stable_key,
                    detail=(
                        f"{oo_location} 的值 {raw!r} 无法按 value_type="
                        f"{spec.value_type.value} 规范化: {exc} —— 保留原值供裁决"
                    ),
                    row_key=row_identity,
                    table_key=table.table_key,
                    oo_location=oo_location,
                    blocks_stable_keys=(stable_key,),
                )
            )

        values[stable_key] = FieldValue(
            stable_key=stable_key,
            value=field_value,
            value_type=spec.value_type,
            mode=spec.mode,
            row_key=row_identity or None,
        )
        budget.add_field()
        if sidecar is not None:
            sidecar.write_field(values[stable_key], oo_location=oo_location)

        if spec.is_protected:
            finding = _classify_protected_tamper(
                stable_key=stable_key,
                oo_location=oo_location,
                observed_value=raw,
                observed_formula=observed_formula,
                baseline=baseline,
                baseline_formulas=baseline_formulas,
                value_type=spec.value_type,
                row_identity=row_identity,
                table_key=table.table_key,
            )
            if finding is not None:
                findings.append(finding)


def _normalised_or_raw(value: Any, value_type: ValueType) -> Any:
    """比较用的键：能规范化就用规范化值，否则退回原值的字符串形态。

    退回**字符串**而不是原对象：`Decimal('1')` 与 `1` 在集合里是同一个元素，但两个无法
    规范化的不同对象可能都不可 hash（如 openpyxl 的 ArrayFormula），直接进集合会抛。
    """
    try:
        normalised = normalize_value(value, value_type)
    except ValueNormalizationError:
        return f"<raw:{value!r}>"
    try:
        hash(normalised)
    except TypeError:  # pragma: no cover - 规范化结果理应可 hash
        return f"<raw:{normalised!r}>"
    return normalised


def _identity_anomalies(
    *,
    scan: RowIdentityScan,
    table: TableSpec,
    region: ManagedRegion,
    contract: SyncContract,
) -> list[StructuralAnomaly]:
    """把行身份扫描结果翻成 :class:`StructuralAnomaly`（Requirement 6.15 三形态）。

    三类各有专属 `SchemaAnomalyKind`，且触发条件互不重叠：

    * 空 UUID 且契约不许分配新 ID → ``empty_row_identity``；
    * 同 UUID 落在 ≥2 行 → ``duplicate_row_identity``（值是否相同都算）；
    * UUID 命中 tombstone 清册 → ``reused_tombstoned_row_identity``。

    第一个受管字段的 stable key 用来给异常挂 locator（merge 侧要能在 contract 里解析），
    因此契约没有字段时直接抛而不是伪造一个 key。
    """
    anchors = [spec for spec in table.fields if spec.row_scoped] or list(table.fields)
    if not anchors:
        raise ManagedRegionResolutionError(
            f"契约表 {table.table_key!r} 一个受管字段都没有 —— 无法为身份异常挂可追溯定位"
        )
    anchor = anchors[0]
    out: list[StructuralAnomaly] = []

    for row in scan.empty_rows:
        out.append(
            StructuralAnomaly(
                kind=SchemaAnomalyKind.empty_row_identity,
                stable_field_key=_instantiate(anchor.stable_field_key, f"row{row}"),
                detail=(
                    f"{region.sheet_name}!{region.uuid_column}{row} 的 row identity 为空，"
                    f"契约处置={scan.disposition.value} —— 不得静默按位置猜行身份，"
                    "也不得复用已删除 UUID（Requirement 6.15）"
                ),
                row_key=f"row{row}",
                table_key=table.table_key,
                oo_location=f"{region.sheet_name}!{region.uuid_column}{row}",
                business_label=f"{table.table_key} 第 {row} 行",
                json_pointer=anchor.json_pointer,
                blocks_row_key=f"row{row}",
            )
        )
    for identity in scan.duplicate_identities:
        rows = scan.rows_by_identity[identity]
        out.append(
            StructuralAnomaly(
                kind=SchemaAnomalyKind.duplicate_row_identity,
                stable_field_key=_instantiate(anchor.stable_field_key, identity),
                detail=(
                    f"row identity {identity!r} 同时出现在 Excel 行 {list(rows)} —— "
                    "复制行产生的重复 UUID 默认为结构冲突，不得按位置拆分"
                ),
                row_key=identity,
                table_key=table.table_key,
                oo_location=(
                    f"{region.sheet_name}!"
                    + ",".join(f"{region.uuid_column}{row}" for row in rows)
                ),
                blocks_row_key=identity,
            )
        )
    for identity in scan.reused_tombstones:
        rows = scan.rows_by_identity.get(identity, ())
        out.append(
            StructuralAnomaly(
                kind=SchemaAnomalyKind.reused_tombstoned_row_identity,
                stable_field_key=_instantiate(anchor.stable_field_key, identity),
                detail=(
                    f"row identity {identity!r} 已在 tombstone 清册中却又出现在 Excel 行 "
                    f"{list(rows)} —— 已删除 UUID 永不复用（Requirement 6.15）"
                ),
                row_key=identity,
                table_key=table.table_key,
                oo_location=(
                    f"{region.sheet_name}!"
                    + ",".join(f"{region.uuid_column}{row}" for row in rows)
                ),
                blocks_row_key=identity,
            )
        )
    return out


# ═══════════════════════════════════════════════════════════════════════════
# 8. projection sidecar（streaming gzip，Requirement 6.12）
# ═══════════════════════════════════════════════════════════════════════════

#: sidecar 的 schema 版本。行式（NDJSON）而不是一个大 JSON 对象：后者必须先在内存里拼出
#: 完整结构才能序列化，正是 Requirement 6.12 要防的「复制多份 866KB+ 结构」。
SIDECAR_SCHEMA_VERSION: Final[str] = "excel-projection-sidecar:v1"


class _SidecarWriter:
    """流式 gzip NDJSON 写出器。逐字段 flush，不在内存里拼完整 JSON。"""

    __slots__ = ("_path", "_raw", "_gz", "_count")

    def __init__(self, path: Path, *, contract: SyncContract, region: ManagedRegion) -> None:
        self._path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self._raw = path.open("wb")
        # `mtime=0` + `filename=""`：sidecar 的字节要可复现。
        # 🔴 只给 `mtime=0` 不够 —— `GzipFile(fileobj=...)` 会把 `fileobj.name`（也就是
        # 落盘路径）写进 gzip 头的 FNAME 字段，于是同一份 projection 导到两个不同文件名下
        # 字节就不同了，evidence digest 随之漂移。
        self._gz = gzip.GzipFile(
            filename="", fileobj=self._raw, mode="wb", mtime=0, compresslevel=9
        )
        self._count = 0
        self._emit(
            {
                "schema_version": SIDECAR_SCHEMA_VERSION,
                "contract_id": contract.contract_id,
                "semantic_version": contract.semantic_version,
                "document_type": contract.document_type,
                "sheet": region.sheet_name,
                "table_key": region.table_key,
                "table_ref": region.table_ref,
            }
        )

    def _emit(self, payload: Mapping[str, Any]) -> None:
        self._gz.write(
            (json.dumps(payload, ensure_ascii=False, sort_keys=True) + "\n").encode("utf-8")
        )

    def write_field(self, value: FieldValue, *, oo_location: str) -> None:
        self._emit(
            {
                "stable_key": value.stable_key,
                "value": value.value if _json_safe(value.value) else repr(value.value),
                "value_type": value.value_type.value,
                "mode": value.mode.value,
                "row_key": value.row_key,
                "oo_location": oo_location,
            }
        )
        self._count += 1
        # 每个字段落一次，峰值驻留 = 一个字段的字节数 + gzip 窗口，而不是整份 projection。
        self._gz.flush()

    def close(self) -> None:
        try:
            self._gz.close()
        finally:
            self._raw.close()


def _json_safe(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def write_projection_sidecar(
    outcome: ExcelExtractOutcome, path: Path, *, region: ManagedRegion | None = None
) -> Path:
    """把已有 :class:`ExcelExtractOutcome` 的 projection 流式写成 gzip sidecar。

    `extract_projection(sidecar_path=...)` 是**边读边写**的首选路径（真正的一次流式）；
    本函数是「已经拿到 outcome 之后再补一份 sidecar」的入口，例如 evidence 归档。
    """
    writer = _SidecarWriter(
        path,
        contract=_contract_stub(outcome.projection),
        region=region or outcome.region,
    )
    try:
        for key in outcome.projection.stable_keys():
            value = outcome.projection.values[key]
            writer.write_field(value, oo_location="")
    finally:
        writer.close()
    return path


@dataclass(frozen=True)
class _ContractStub:
    contract_id: str
    semantic_version: str
    document_type: str


def _contract_stub(projection: Projection) -> Any:
    return _ContractStub(
        contract_id=projection.contract_id,
        semantic_version=projection.semantic_version,
        document_type=projection.document_type,
    )


def read_projection_sidecar(path: Path) -> tuple[Mapping[str, Any], tuple[Mapping[str, Any], ...]]:
    """流式读回 sidecar，返回 `(header, fields)`。守卫用它证明写出的内容可完整还原。"""
    header: Mapping[str, Any] | None = None
    fields: list[Mapping[str, Any]] = []
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            payload = json.loads(line)
            if header is None:
                header = payload
                continue
            fields.append(payload)
    if header is None:
        raise ExcelExtractError(f"projection sidecar 是空文件: {path}")
    if header.get("schema_version") != SIDECAR_SCHEMA_VERSION:
        raise ExcelExtractError(
            f"projection sidecar schema 版本不符: {header.get('schema_version')!r}"
        )
    return header, tuple(fields)


# ═══════════════════════════════════════════════════════════════════════════
# 9. 共用 verifier（Task 38 materialize / rematerialize 的反读门）
# ═══════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class RoundtripReport:
    """反读等值报告（Property 29 / AC 6.11 / AC 8.11）。"""

    equivalent: bool
    compared_keys: tuple[str, ...]
    missing_keys: tuple[str, ...] = ()
    unexpected_keys: tuple[str, ...] = ()
    first_difference: str | None = None

    def __post_init__(self) -> None:
        if not self.equivalent and not (self.first_difference or "").strip():
            raise RoundtripEquivalenceError(
                "RoundtripReport.equivalent=False 时必须给出 first_difference —— "
                "只报「不等值」无法定位（Requirement 6.10）"
            )
        if self.equivalent and (self.first_difference or "").strip():
            raise RoundtripEquivalenceError(
                "RoundtripReport.equivalent=True 时不得同时给出 first_difference"
            )


def verify_roundtrip_equivalence(
    *, expected: Projection, extracted: Projection, contract: SyncContract
) -> RoundtripReport:
    """受管 **editable** 字段逐条类型化比对（Property 29）。

    比较范围刻意只含 `mode=editable`：公式 / auto-source 的值由服务端写、由 OO 重算，
    逐字节相等不是它们的正确性判据（那一格由 :func:`verify_formula_regions` 管）。把它们
    混进来会让 verifier 在真实数据上恒不通过 ⇒ 调用方只能整体关掉它。

    比对用 `merge.normalize_value` 的**同一套**规范化：verifier 与 merge 若各用一套口径，
    「merge 认为等值、verifier 认为不等值」就会变成无法解释的发布失败。
    """
    editable = {
        key
        for key in set(expected.values) | set(extracted.values)
        if _is_editable(key, contract)
    }
    missing = tuple(sorted(k for k in editable if k not in extracted.values))
    unexpected = tuple(sorted(k for k in editable if k not in expected.values))
    first: str | None = None
    if missing:
        first = (
            f"缺失受管 editable 字段 {missing[0]!r} —— materialize 写下去的字段反读不回来"
        )
    elif unexpected:
        first = (
            f"多出受管 editable 字段 {unexpected[0]!r} —— 反读出了期望 projection 里没有的键"
        )
    else:
        for key in sorted(editable):
            want = expected.values[key]
            got = extracted.values[key]
            if not _typed_equal(want, got):
                first = (
                    f"{key}: 期望 {want.value!r}（{want.value_type.value}）"
                    f" != 反读 {got.value!r}（{got.value_type.value}）"
                )
                break
    return RoundtripReport(
        equivalent=first is None,
        compared_keys=tuple(sorted(editable)),
        missing_keys=missing,
        unexpected_keys=unexpected,
        first_difference=first,
    )


def _is_editable(stable_key: str, contract: SyncContract) -> bool:
    """按契约模板判断某个**已实例化**的 key 是否 editable。"""
    for spec in contract.all_fields():
        if spec.mode is not FieldMode.editable:
            continue
        template = spec.stable_field_key
        if template == stable_key:
            return True
        if "{row_uuid}" not in template:
            continue
        expected_parts = template.split("/")
        actual_parts = stable_key.split("/")
        if len(expected_parts) != len(actual_parts):
            continue
        if all(
            exp == act or exp == "{row_uuid}"
            for exp, act in zip(expected_parts, actual_parts)
        ):
            return True
    return False


def _typed_equal(left: FieldValue, right: FieldValue) -> bool:
    if left.value_type is not right.value_type:
        return False
    try:
        return normalize_value(left.value, left.value_type) == normalize_value(
            right.value, right.value_type
        )
    except ValueNormalizationError:
        # 规范化失败时退回**原值**严格相等：不得把「两个都读不懂的值」判成相等。
        return left.value == right.value


def assert_roundtrip_equivalent(
    *, expected: Projection, extracted: Projection, contract: SyncContract
) -> RoundtripReport:
    report = verify_roundtrip_equivalence(
        expected=expected, extracted=extracted, contract=contract
    )
    if not report.equivalent:
        raise RoundtripEquivalenceError(
            f"contract {contract.contract_id}: 反读受管 projection 与期望不等值 —— "
            f"{report.first_difference}；application 必须失败，"
            "HTML projection / current pointer / last-applied / client-confirmed base "
            "一个都不得推进（AC 8.11）"
        )
    return report


@dataclass(frozen=True)
class FormulaRegionReport:
    """公式 / auto-source 受保护区域报告。"""

    intact: bool
    inspected_keys: tuple[str, ...]
    findings: tuple[ProtectedCellFinding, ...] = ()
    first_difference: str | None = None

    def __post_init__(self) -> None:
        if not self.intact and not (self.first_difference or "").strip():
            raise FormulaRegionDriftError(
                "FormulaRegionReport.intact=False 时必须给出 first_difference"
            )


def verify_formula_regions(
    findings: Sequence[ProtectedCellFinding], *, declared_protected_keys: Sequence[str]
) -> FormulaRegionReport:
    """把 extract 的受保护格观测翻成 verifier 报告。

    `declared_protected_keys` 取 `contract.protected_field_keys()`（**契约声明**的模板键，
    不是实际读到的键）：契约没声明受保护字段时 `intact=True` 是正确结论而不是空转；反过来
    「有 finding 却一条声明都没有」是结构性矛盾（extractor 自己算错了受保护集），必须抛。
    """
    declared = tuple(sorted({str(key) for key in declared_protected_keys}))
    if findings and not declared:
        raise FormulaRegionDriftError(
            f"报出了 {len(findings)} 处受保护格篡改，但契约一个受保护字段都没声明 —— "
            "extractor 的受保护集算错了，不得据此给出任何结论"
        )
    if not findings:
        return FormulaRegionReport(intact=True, inspected_keys=declared)
    first = findings[0]
    return FormulaRegionReport(
        intact=False,
        inspected_keys=declared,
        findings=tuple(findings),
        first_difference=(
            f"{first.oo_location} ({first.stable_field_key}) {first.kind.value}: "
            f"{first.baseline!r} → {first.observed!r}"
        ),
    )


def protected_conflicts_for_findings(
    *,
    findings: Sequence[ProtectedCellFinding],
    contract: SyncContract,
    base: Projection,
    current: Projection,
    incoming: Projection,
    existing: Sequence[ConflictRecord] = (),
    label_overrides: Mapping[str, str] | None = None,
) -> tuple[ConflictRecord, ...]:
    """把公式层 tamper 补成 `protected` 冲突（Property 24 的补齐项）。

    ═══ 为什么必须有这一步 ═══

    Task 14 的 merge 只能从 **projection 值**差异推出 protected 冲突。但「把 `=G7-D7`
    改写成 `=G7-D7+1`」在缓存值未重算时**值完全相同** ⇒ merge 看不到任何差异 ⇒ Property 24
    要求的 protected 冲突不会出现。这一类只能由公式 inventory 比对发现，因此在这里补齐。

    只补 `existing` 里**没有**的键：值层已经生成过 protected 冲突的键不再重复，否则
    `ConflictSet` 的 `UNIQUE(stable_field_key,row_key,oo_location)` 会被自己撞破。
    """
    index = ContractIndex(contract, label_overrides=label_overrides)
    seen = {
        (record.locator.stable_field_key, record.locator.row_key)
        for record in existing
        if record.kind is ConflictKind.protected
    }
    out: list[ConflictRecord] = []
    for finding in findings:
        key = (finding.stable_field_key, finding.row_key or "")
        if key in seen:
            continue
        seen.add(key)
        locator = index.resolve(
            finding.stable_field_key,
            declared_row_key=finding.row_key or "",
        )
        out.append(
            ConflictRecord(
                locator=locator,
                kind=ConflictKind.protected,
                base=_envelope_of(base, finding.stable_field_key),
                current=_envelope_of(current, finding.stable_field_key),
                incoming=_envelope_of(incoming, finding.stable_field_key),
                suggested_action=SuggestedAction.keep_current,
                reason=(
                    f"受保护字段（{locator.protection_policy.value}）在 OO 侧被改动："
                    f"{finding.kind.value} @ {finding.oo_location} —— 公式/auto-source 结果"
                    "不得被覆盖（AC 6.6）；incoming 值只用于篡改检测"
                ),
            )
        )
    return tuple(out)


def _envelope_of(projection: Projection, stable_key: str) -> ValueEnvelope:
    field = projection.get(stable_key)
    return ValueEnvelope.absent() if field is None else ValueEnvelope.of(field.value)


def assert_protected_tamper_fully_reported(
    *,
    findings: Sequence[ProtectedCellFinding],
    conflicts: Sequence[ConflictRecord],
) -> None:
    """每一处受保护格 tamper 都必须对应一条 `protected` 冲突（Property 24 的闭合判据）。

    这条判据的价值在于**跨层**：extract 侧发现了 tamper、merge 侧却没有 protected 冲突时
    打红。少了它，「值层看不见的公式改写」会静默通过 —— 而 `verify_formula_regions` 只在
    rematerialize 反读时跑，OO→HTML 这一侧不经过它。
    """
    reported = {
        (record.locator.stable_field_key, record.locator.row_key)
        for record in conflicts
        if record.kind is ConflictKind.protected
    }
    missing = [
        finding
        for finding in findings
        if (finding.stable_field_key, finding.row_key or "") not in reported
    ]
    if missing:
        first = missing[0]
        raise FormulaRegionDriftError(
            f"{len(missing)} 处受保护格篡改没有对应的 protected 冲突，首个 "
            f"{first.stable_field_key!r}（{first.kind.value} @ {first.oo_location}）—— "
            "公式/auto-source 被改动必须进冲突预览交人工裁决（AC 6.6 / Property 24），"
            "不得静默丢弃"
        )


def assert_formula_regions_intact(
    findings: Sequence[ProtectedCellFinding], *, declared_protected_keys: Sequence[str]
) -> FormulaRegionReport:
    report = verify_formula_regions(
        findings, declared_protected_keys=declared_protected_keys
    )
    if not report.intact:
        raise FormulaRegionDriftError(
            f"受保护公式 / auto-source 区域被改动：{report.first_difference} —— "
            "公式结果不得被覆盖（AC 6.6）；rematerialize 后的产物必须与服务端值一致"
        )
    return report


# ═══════════════════════════════════════════════════════════════════════════
# 10. commit 前置门（AC 8.11：未过不得交 ContentMutationService）
# ═══════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class ExcelVerificationBundle:
    """三个 verifier 的合并结论 + 反读出的 outcome。"""

    roundtrip: RoundtripReport
    formulas: FormulaRegionReport
    unmanaged: UnmanagedRegionReport
    extracted: ExcelExtractOutcome

    @property
    def passed(self) -> bool:
        return self.roundtrip.equivalent and self.formulas.intact and self.unmanaged.equivalent

    @property
    def failed_verifiers(self) -> tuple[str, ...]:
        return tuple(
            name
            for name, ok in (
                ("roundtrip", self.roundtrip.equivalent),
                ("formula_regions", self.formulas.intact),
                ("unmanaged_regions", self.unmanaged.equivalent),
            )
            if not ok
        )

    def assert_publishable(self) -> None:
        """未全过即 fail closed。

        三条判据各自抛**自己**的异常类型（而不是统一抛一个 `VerificationNotPassedError`）：
        统一类型会让「反读不等值」「公式被改」「未管理区域异动」在守卫里不可分辨，删掉
        任一条的判定都不会打红。只有「一条都没跑」这种装配错误才归
        :class:`VerificationNotPassedError`。
        """
        if not self.roundtrip.compared_keys and not self.extracted.projection.values:
            raise VerificationNotPassedError(
                "反读出的受管 projection 是空集 —— 「零次比对全部通过」不是通过。"
                "契约声明了受管字段却一个都没读到，说明 identity 定位静默落空或写入根本"
                "没落盘；此时必须 fail closed（AC 6.11 要求的是反读比对，不是跳过比对）"
            )
        if not self.roundtrip.equivalent:
            raise RoundtripEquivalenceError(
                "反读受管 projection 与 merged projection 不等值："
                f"{self.roundtrip.first_difference}"
            )
        if not self.formulas.intact:
            raise FormulaRegionDriftError(
                f"受保护公式 / auto-source 区域被改动：{self.formulas.first_difference}"
            )
        self.unmanaged.assert_equivalent()

    def as_dict(self) -> dict[str, Any]:
        return {
            "passed": self.passed,
            "failed_verifiers": list(self.failed_verifiers),
            "roundtrip": {
                "equivalent": self.roundtrip.equivalent,
                "compared_key_count": len(self.roundtrip.compared_keys),
                "first_difference": self.roundtrip.first_difference,
            },
            "formula_regions": {
                "intact": self.formulas.intact,
                "inspected_key_count": len(self.formulas.inspected_keys),
                "first_difference": self.formulas.first_difference,
            },
            "unmanaged_regions": {
                "equivalent": self.unmanaged.equivalent,
                "inspected_aspects": list(self.unmanaged.inspected_aspects),
                "first_difference": self.unmanaged.first_difference,
            },
            "extract": self.extracted.as_dict(),
        }


def verify_before_commit(
    *,
    expected: Projection,
    staged_result: Path,
    substrate: Path,
    definitions: FrozenEntryDefinitions,
    binding: ExcelIdentityBinding,
    substrate_role: SubstrateRole | str = SubstrateRole.incoming,
    substrate_kind: ArtifactKind | str = ArtifactKind.incoming,
    substrate_state: ArtifactState | str = ArtifactState.durable,
    baseline: Projection | None = None,
    baseline_formulas: Mapping[str, str] | None = None,
    limits: SyncLimits | None = None,
) -> ExcelVerificationBundle:
    """Task 38 保存 staged result 之后调用的**唯一**反读门。

    做三件事，一件都不能省：

    1. 用**同一个 adapter**（本模块）重新 extract staged result，与 `expected`（merged
       projection）逐字段类型化比对（Property 29 / AC 6.11）；
    2. 比对受保护公式 / auto-source 区域是否被改动（AC 6.6 / Property 24）；
    3. 比对未管理区域与 substrate 是否按 policy 不变（AC 8.11 / Requirement 6.17）。

    `staged_result` 是**新产出的 staged 文件**，因此按 `kind=canonical,state=staged` 准入；
    substrate 的 kind/state 由调用方给（OO→HTML 必须是 `incoming/durable`）。
    """
    lim = limits or load_limits()
    # substrate 的准入**先判**：quarantined incoming 不得被任何 engine 读，连「只是拿来
    # 做未管理区域比对」也不行（AC 8.10）。放到反读之后会让隔离样本先被解析一遍。
    assert_substrate_usable(
        role=substrate_role, artifact_kind=substrate_kind, artifact_state=substrate_state
    )
    extracted = extract_projection(
        artifact=staged_result,
        definitions=definitions,
        binding=binding,
        substrate_role=SubstrateRole.staged_result,
        artifact_kind=ArtifactKind.canonical,
        artifact_state=ArtifactState.staged,
        baseline=baseline if baseline is not None else expected,
        baseline_formulas=baseline_formulas,
        limits=lim,
    )
    roundtrip = verify_roundtrip_equivalence(
        expected=expected, extracted=extracted.projection, contract=definitions.contract
    )
    formulas = verify_formula_regions(
        extracted.protected_findings,
        declared_protected_keys=definitions.contract.protected_field_keys(),
    )
    unmanaged = verify_unmanaged_regions(
        before=substrate,
        after=staged_result,
        contract=definitions.contract,
        region=extracted.region,
        binding=binding,
        scan=extracted.scan,
        limits=lim,
    )
    return ExcelVerificationBundle(
        roundtrip=roundtrip,
        formulas=formulas,
        unmanaged=unmanaged,
        extracted=extracted,
    )


# ═══════════════════════════════════════════════════════════════════════════
# 11. 「extractor 不得反向依赖 materializer」的可执行判据
# ═══════════════════════════════════════════════════════════════════════════

#: Task 38 将要落地的 materializer 模块名（本模块**不得**出现在其 import 图里）。
FORBIDDEN_DOWNSTREAM_MODULES: Final[tuple[str, ...]] = (
    "app.services.workpaper_sync.excel_materialize",
    "app.services.workpaper_sync.excel_rematerialize",
    "app.services.workpaper_sync.adapters.excel",
)


def _imported_module_names(source: Path) -> frozenset[str]:
    """一份源码文件的 import 节点名集合（**AST**，不是字符串匹配）。

    AST 与 grep 的差别正是「改个别名就绕过」那条：`import x as y` / `from x import z`
    的模块名都在节点里，而字符串匹配只看得见字面量。
    """
    try:
        tree = ast.parse(source.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return frozenset()
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return frozenset(names)


def _is_downstream_consumer(name: str) -> bool:
    """`name` 是否是**合法下游**（它 import 我们，方向 38 → 37）。

    加这一层的理由（Task 38 落地时实测）：只看 `sys.modules` 会把「同一进程里合法加载了
    Task 38 的 materializer」误判成反向依赖 —— 整个 `workpaper_sync` 测试套件必然同时
    加载两侧，于是判据变成恒红的假红。真正要禁的是**方向反了**，所以：

    * 我们的源码 import 了下游 ⇒ 反向依赖，禁（见 :func:`assert_no_materializer_dependency`
      的第一段判据，走 AST）；
    * 下游 import 了我们 ⇒ 方向正确，放行；
    * 既不 import 我们、又没有源码文件（如手工塞进 `sys.modules` 的桩）⇒ 无法证明方向，
      按 fail closed 判违规。
    """
    module = sys.modules.get(name)
    source = getattr(module, "__file__", None)
    if not source:
        return False
    return __name__ in _imported_module_names(Path(source))


def assert_no_materializer_dependency() -> tuple[str, ...]:
    """实测本模块与 Task 38 materializer 之间的依赖**方向**。

    判据是**真实 import 图**（本模块源码的 AST import 节点 + `sys.modules` 的实际内容），
    不是 grep 源码里有没有出现某个字符串 —— 后者改个别名就能绕过（假绿第②源）。

    两段判据各自可达、各自可被 falsify：

    1. 本模块源码若 import 了 :data:`FORBIDDEN_DOWNSTREAM_MODULES` 任一项 ⇒ 反向依赖，抛；
    2. 已加载的下游模块里，凡是**不能证明它 import 了我们**的（没有源码文件、或源码里
       没有本模块）⇒ 方向不明，抛。

    返回违规模块名，正常情况下是空 tuple。
    """
    own = _imported_module_names(Path(__file__))
    reverse = tuple(name for name in FORBIDDEN_DOWNSTREAM_MODULES if name in own)
    if reverse:
        raise ExcelExtractError(
            f"extractor 的源码直接 import 了 materializer 实现 {list(reverse)} —— "
            "Task 37 先于 Task 38，extract 侧不得依赖写入侧（否则两者的判据互为循环，"
            "「materialize 写错了」会被「extract 读错了」抵消掉）"
        )
    loaded = tuple(name for name in FORBIDDEN_DOWNSTREAM_MODULES if name in sys.modules)
    offenders = tuple(name for name in loaded if not _is_downstream_consumer(name))
    if offenders:
        raise ExcelExtractError(
            f"extractor 反向依赖了 materializer 实现 {list(offenders)} —— Task 37 先于 "
            "Task 38，extract 侧不得依赖写入侧（否则两者的判据互为循环，"
            "「materialize 写错了」会被「extract 读错了」抵消掉）"
        )
    return offenders
