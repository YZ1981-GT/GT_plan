"""报表 Excel 导出引擎 — 基于致同模板填充

基于 `审计报告模板/{版本}/{范围}/` 下的 xlsx 模板文件，
使用 openpyxl 复制模板后填入数据（保留原有格式/边框/字体/列宽）。

生成 4 个 Sheet：资产负债表、利润表、现金流量表、所有者权益变动表。

Requirements: 3.1-3.15
"""
from __future__ import annotations

import copy
import json
import logging
import os
import re
from dataclasses import dataclass
from decimal import Decimal
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import UUID

from openpyxl import Workbook, load_workbook
from openpyxl.cell.cell import MergedCell
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side, numbers
from openpyxl.utils import get_column_letter
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import Project
from app.models.report_models import FinancialReport, FinancialReportType
from app.services.parent_company_scope import (
    resolve_parent_company_context,
    resolve_parent_standalone_project,
)
from app.services.parent_company_values import load_parent_company_values
from app.services.report_excel_sheet_ops import (
    NOTE_REF_ANY_RE as _NOTE_REF_ANY_RE,
    apply_impairment_closing,
    blank_consolidated_only_formulas,
    fill_formula_rows_without_inputs,
    is_formula_cell,
    normalize_header_years,
    note_ref_warnings,
    render_note_refs,
    resolve_amount,
    row_label_left_of,
)

logger = logging.getLogger(__name__)

# Report type → Chinese sheet name（manifest sheet_aliases 优先，此为回退子串匹配）
# 🔴 减值准备表的报表类型是 ``impairment_provision``（FinancialReportType / 前端勾选键）；
# manifest / cell_mapping.json 历史上用 ``asset_impairment`` 作 sheet 键，二者经
# ``_SHEET_KEY_ALIASES`` 互认。旧实现以 asset_impairment 为键 ⇒ 前端勾选的
# impairment_provision 解析不到 sheet、该表在四个变体都被删除（2026-10-16 实测）。
REPORT_TYPE_SHEET_NAMES: dict[str, str] = {
    "balance_sheet": "资产负债表",
    "income_statement": "利润表",
    "cash_flow_statement": "现金流量表",
    "equity_statement": "所有者权益变动表",
    "impairment_provision": "资产减值准备情况表",
}

#: 回退子串匹配的多关键词（上市版权益表叫「股东权益变动表」/「（或所有者）权益变动表」）
_SHEET_HINTS: dict[str, tuple[str, ...]] = {
    "balance_sheet": ("资产负债表",),
    "income_statement": ("利润表",),
    "cash_flow_statement": ("现金流量表",),
    "equity_statement": ("所有者权益变动表", "股东权益变动表", "权益变动表"),
    "impairment_provision": ("资产减值准备情况表", "减值准备情况表"),
}

#: manifest / cell_mapping.json 的历史 sheet 键 ↔ 报表类型
_SHEET_KEY_ALIASES: dict[str, str] = {
    "impairment_provision": "asset_impairment",
    "asset_impairment": "impairment_provision",
}


def normalize_report_types(report_types: list[str] | None) -> list[str]:
    """归一导出报表类型：``asset_impairment`` → ``impairment_provision``，去重保序。"""
    src = report_types or list(REPORT_TYPE_SHEET_NAMES.keys())
    out: list[str] = []
    for rt in src:
        key = "impairment_provision" if rt == "asset_impairment" else rt
        if key not in out:
            out.append(key)
    return out

# Amount number format
AMOUNT_FORMAT = '#,##0.00'
NEGATIVE_FORMAT = '#,##0.00;[Red](#,##0.00)'

# Font for amounts
AMOUNT_FONT = Font(name="Arial Narrow", size=10)
BOLD_AMOUNT_FONT = Font(name="Arial Narrow", size=10, bold=True)

# Indentation: 2 Chinese character widths per level ≈ 4 regular chars
INDENT_CHARS_PER_LEVEL = 4

# Inline placeholder patterns (design §6 双轨填充)
#   {{row:BS-002:current}} / {{row:BS-002:prior}}
#   {{row:BS-002:current:parent}} / {{row:BS-002:prior:parent}}（母公司个别列）
_ROW_PLACEHOLDER_RE = re.compile(
    r"\{\{row:([^:}]+):(current|prior)(?::(parent))?\}\}"
)
#   {{note_ref:BS-002}}
_NOTE_REF_RE = re.compile(r"\{\{note_ref:([^}]+)\}\}")
#   {{imp:IMP-001:opening_balance}} — 资产减值表二维占位
_IMP_PLACEHOLDER_RE = re.compile(
    r"\{\{imp:([^:}]+):([^}]+)\}\}"
)
#   {{eq:EQ-001:current_year:share_capital}} — 权益变动表三维占位
#   （行=变动项目 row_code × 年度 year_key × 列=权益构成科目 col_key）
_EQ_PLACEHOLDER_RE = re.compile(
    r"\{\{eq:([^:}]+):(current_year|prior_year):([^}]+)\}\}"
)
#   header placeholders embedded in text: {{company_full_name}} 等
_HEADER_PLACEHOLDER_RE = re.compile(r"\{\{([a-zA-Z_][a-zA-Z0-9_]*)\}\}")

# 有分公司时母公司汇总上年数尚无同口径结转：必须强制留空，不能被 fill_empty_as=zero 复活
_PARENT_PRIOR_FORCE_BLANK = "_force_blank_prior"
_PARENT_PRIOR_BLANK_REASON = "_prior_blank_reason"
_PARENT_PRIOR_DEFAULT_REASON = "母公司汇总上年数未结转"

# Header placeholder keys handled by header replacement track
_HEADER_KEYS = frozenset(
    {"company_full_name", "period_end_date", "audit_year", "currency_unit"}
)


@lru_cache(maxsize=1)
def _load_cell_mapping() -> dict[str, Any]:
    """加载 ``cell_mapping.json``（resolve 相对模板 data 目录）.

    结构::

        {"version", "variants": {variant_key: {"headers": {...}, "rows": {...}}}}
    """
    from app.services.template_manifest_loader import resolve_template_base_dir

    path = resolve_template_base_dir() / "cell_mapping.json"
    if not path.is_file():
        logger.info("cell_mapping.json not found at %s", path)
        return {}
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("Failed to load cell_mapping.json: %s", e)
        return {}


@lru_cache(maxsize=1)
def _load_note_ref_mapping() -> dict[str, dict[str, dict]]:
    """加载 ``report_row_note_mapping.json``（row_code → section_code 映射）.

    返回结构: {variant_key: {row_code: {"section_code": "八、1", ...}}}
    """
    from app.services.template_manifest_loader import resolve_template_base_dir

    path = resolve_template_base_dir() / "report_row_note_mapping.json"
    if not path.is_file():
        logger.info("report_row_note_mapping.json not found at %s", path)
        return {}
    try:
        with path.open(encoding="utf-8") as f:
            return json.load(f)
    except Exception as e:  # pragma: no cover - defensive
        logger.warning("Failed to load report_row_note_mapping.json: %s", e)
        return {}


def resolve_fs_template_path(template_key: str) -> Path | None:
    """变体键（``soe_standalone``）→ 财务报表 xlsx 模板路径；模板缺失 / 未登记返回 ``None``。

    模板定位只在本模块经 manifest 做（``report_template_binding`` 等报表域模块经此取路径，不各自依赖 manifest）。
    """
    from app.services.template_manifest_loader import get_template_manifest_loader

    parts = (template_key or "").split("_", 1)
    if len(parts) != 2:
        return None
    try:
        entry = get_template_manifest_loader().resolve_financial_statements(parts[0], parts[1])
    except KeyError:
        return None
    return Path(entry.abs_path) if entry.exists else None


class ReportExcelExporter:
    """报表 Excel 导出引擎

    Design decision D2: 基于模板复制填充（非从零生成）。
    致同模板格式复杂（合并单元格/条件格式/打印设置），从零生成无法完美复现。
    如果模板文件不存在，则从零生成（fallback）。
    """

    def __init__(self, db: AsyncSession):
        self.db = db
        #: 最近一次 export 的模板行绑定结果（诊断 / 测试用）
        self.binding = None
        #: 最近一次 export 的导出提醒（中文，路由回传给交付中心，不阻断导出）
        self.export_warnings: list[str] = []
        #: 附注列未取到编号的占位 (sheet, 行号, 模板编码, 行名)，用于导出提醒
        self._note_ref_misses: list[tuple[str, int, str, str]] = []
        #: 最近一次绑定所用的模板出现位（导出提醒按同一份模板读行名）
        self._template_slots = None

    async def _build_note_ref_plan(
        self,
        project_id: UUID,
        year: int,
        template_type: str,
        report_scope: str,
        template_key: str,
    ):
        """附注列编号方案；附注模板缺失或出错返回 ``None``（回退静态映射）。"""
        try:
            from app.services.note_deliverable_outline import build_fs_note_ref_plan

            variant = _load_note_ref_mapping().get(template_key, {})
            hints = {
                code: (str(info.get("section_code") or ""), str(info.get("section_title") or ""))
                for code, info in (variant.items() if isinstance(variant, dict) else [])
                if isinstance(info, dict) and info.get("section_code")
            }
            # SAVEPOINT：读失败只回滚自身，不毒化导出会话（PG 首条失败会使整个事务 aborted）
            async with self.db.begin_nested():
                return await build_fs_note_ref_plan(
                    self.db,
                    project_id,
                    year,
                    template_type=template_type,
                    report_scope=report_scope,
                    hints=hints,
                )
        except Exception:  # noqa: BLE001 — fail-open：回退按静态映射填附注列
            logger.warning("附注列编号方案生成失败，回退静态映射 project=%s", project_id, exc_info=True)
            return None

    def _bind_to_template(
        self,
        template_key: str,
        report_data: dict[str, list[dict]],
        parent_row_index: dict[str, dict] | None,
        *,
        wb: Workbook | None = None,
    ):
        """按模板行名绑定本项目与母公司个别报表行；任一步失败返回 ``(None, None)``（旧口径）。

        ``wb`` 为即将填充的模板工作簿（未填充）时，出现位从它扫描 —— 与实际填充的文件同源；
        否则按变体读 manifest 登记的模板（差异检测重算口径）。
        """
        self._template_slots = None
        try:
            from app.services.report_template_binding import (
                bind_index,
                bind_rows_to_template,
                load_template_slots,
                scan_workbook_slots,
            )

            slots = scan_workbook_slots(wb) if wb is not None else load_template_slots(template_key)
            if slots is None:
                return None, None
            self._template_slots = slots
            rows = [r for rs in report_data.values() for r in rs]
            binding = bind_rows_to_template(rows, slots)
            parent_binding = bind_index(parent_row_index, slots) if parent_row_index else None
            logger.info(
                "报表模板行绑定 %s：绑定 %d / 未绑定 %d / 编码冲突 %d / 方法 %s",
                template_key,
                len(binding.by_slot),
                len(binding.unresolved),
                len(binding.conflicts),
                dict(binding.methods),
            )
            return binding, parent_binding
        except Exception:  # noqa: BLE001 — fail-open：回退按编码直取
            logger.warning("报表模板行绑定失败，回退按编码取数 template=%s", template_key, exc_info=True)
            return None, None

    async def export(
        self,
        project_id: UUID,
        year: int,
        mode: str = "audited",
        report_types: list[str] | None = None,
        include_prior_year: bool = True,
        flatten_formulas: bool = False,
    ) -> BytesIO:
        """导出报表 Excel

        Args:
            project_id: 项目 ID
            year: 年度
            mode: "audited" 或 "unadjusted"
            report_types: 指定导出哪些报表（默认全部 4 张）
            include_prior_year: 是否包含上年对比列
            flatten_formulas: 交付导出契约（Req 18.2/18.3）。为 True 时在写出前把
                工作簿中残留的可重算公式（模板 / 从零生成的 ``=SUM()`` 小计）就地
                解析为静态数值，使交付产物不含可被下游重新求值的公式表达式；悬空
                引用以最近计算值降级导出并记入导出日志。默认 False 以保持模板填充
                路径「不覆盖模板公式」的既有行为不变。

        Returns:
            BytesIO containing the xlsx file
        """
        # 1. Load project info
        project = await self._get_project(project_id)
        # 编制单位用公司全称 client_name（project.name 带 _年度 后缀不适合填报表表头）
        company_name = "未知公司"
        if project:
            company_name = (
                getattr(project, "client_name", None)
                or getattr(project, "name", None)
                or "未知公司"
            )

        # 2. Determine template key
        template_type = getattr(project, "template_type", None) or "soe"
        report_scope = getattr(project, "report_scope", None) or "standalone"
        template_key = f"{template_type}_{report_scope}"

        # 3. Determine which report types to export（asset_impairment 归一为 impairment_provision）
        types_to_export = normalize_report_types(report_types)

        # 4. Load report data（审定读库；未审动态计算四表未审数 + 权益矩阵）
        report_data = await self._load_report_data(
            project_id, year, types_to_export, mode=mode,
        )

        # 4b. Load parent (母公司个别) report data for consolidated :parent columns.
        #     读**同企业代码、同年度、standalone 口径**的兄弟项目（母公司单体）的报表行，
        #     按 row_code 建索引；定位不到则留空（不崩）。详见 _load_parent_row_index。
        parent_row_index = await self._load_parent_row_index(
            project, year, types_to_export, mode=mode,
        )

        # 4c. 模板行绑定（spec deliverable-trio-generation-accuracy §1.1）：库内 report_config
        #     与模板占位是两套编号，按模板行名绑定后才填数；绑定失败回退旧的按编码直取。
        #     出现位从即将填充的工作簿扫描（未填充前），与实际填充文件同源。
        wb = self._load_template(template_key)
        binding, parent_binding = (
            self._bind_to_template(template_key, report_data, parent_row_index, wb=wb)
            if wb is not None
            else (None, None)
        )
        self.binding = binding

        # 4d. 附注列编号方案（spec §1.4）：按附注模板轮廓 + 本项目附注「有数据」口径求交付件
        #     实际显示的编号（单体国企「八、10」显示为「七、N」，无数据的节不占号）。
        note_plan = await self._build_note_ref_plan(
            project_id, year, template_type, report_scope, template_key,
        )
        self._note_ref_misses: list[tuple[str, int, str, str]] = []

        # 5. Template loaded above; fallback to programmatic generation
        if wb is None:
            # Fallback: generate from scratch
            wb = self._create_workbook_from_scratch(
                types_to_export, report_data, company_name, year,
                include_prior_year, mode,
            )
        else:
            # Fill template with data
            wb = self._fill_template(
                wb,
                types_to_export,
                report_data,
                company_name,
                year,
                include_prior_year,
                mode,
                template_key=template_key,
                parent_row_index=parent_row_index,
                binding=binding,
                parent_binding=parent_binding,
                period_end=getattr(project, "audit_period_end", None),
                note_plan=note_plan,
            )

        # 6. 交付导出契约（Req 18.2/18.3）：公式解析为静态值，产物不留可重算表达式
        if flatten_formulas:
            from app.services.formula_management.delivery_export import (
                flatten_workbook_formulas,
            )

            flatten_workbook_formulas(wb, log=logger)

        # 6b. 导出提醒（不阻断）：不平衡 / 合计不一致 / 未绑定有金额 / 过期 / 无上期来源等
        try:
            from app.services.report_export_checks import collect_report_export_warnings

            self.export_warnings = await collect_report_export_warnings(
                self.db,
                project_id=project_id,
                year=year,
                mode=mode,
                wb=wb,
                report_data=report_data,
                binding=binding,
                template_key=template_key,
                formulas_flattened=flatten_formulas,
                slots=getattr(self, "_template_slots", None),
            )
        except Exception:  # noqa: BLE001 — 提醒失败不影响导出
            logger.warning("报表导出提醒生成失败", exc_info=True)
            self.export_warnings = []
        self.export_warnings.extend(note_ref_warnings(note_plan, self._note_ref_misses, binding, report_data))

        # 7. Write to BytesIO
        output = BytesIO()
        wb.save(output)
        output.seek(0)
        return output

    # -----------------------------------------------------------------------
    # Private helpers
    # -----------------------------------------------------------------------

    async def _get_project(self, project_id: UUID) -> Any:
        """Load project from DB."""
        result = await self.db.execute(
            select(Project).where(Project.id == project_id)
        )
        return result.scalar_one_or_none()

    async def _load_report_data(
        self,
        project_id: UUID,
        year: int,
        report_types: list[str],
        *,
        mode: str = "audited",
    ) -> dict[str, list[dict]]:
        """加载报表行：审定从 financial_report；未审从四表未审数动态计算。"""
        if mode == "unadjusted":
            from app.services.report_engine import ReportEngine

            engine = ReportEngine(self.db)
            return await engine.get_unadjusted_export_data(
                project_id, year, report_types,
            )

        data: dict[str, list[dict]] = {}
        for rt in report_types:
            try:
                report_type_enum = FinancialReportType(rt)
            except ValueError:
                continue

            result = await self.db.execute(
                select(FinancialReport)
                .where(
                    FinancialReport.project_id == project_id,
                    FinancialReport.year == year,
                    FinancialReport.report_type == report_type_enum,
                    FinancialReport.is_deleted == False,  # noqa: E712
                )
                .order_by(FinancialReport.row_code)
            )
            from app.services.report_layout_order import order_report_rows
            rows = await order_report_rows(self.db, project_id, result.scalars().all(), report_type=report_type_enum)
            data[rt] = [
                {
                    "row_code": r.row_code,
                    "row_name": r.row_name or "",
                    "current_period_amount": r.current_period_amount,
                    "prior_period_amount": r.prior_period_amount,
                    "indent_level": r.indent_level,
                    "is_total_row": r.is_total_row,
                    "formula_used": r.formula_used,
                    "source_accounts": r.source_accounts,
                }
                for r in rows
            ]
        if "equity_statement" in data and data["equity_statement"]:
            from app.services.report_engine import ReportEngine

            engine = ReportEngine(self.db)
            data["equity_statement"] = await engine.enrich_equity_statement_rows(
                project_id, year, data["equity_statement"],
            )
        return data

    async def _load_parent_row_index(
        self, project: Any, year: int, report_types: list[str], *, mode: str = "audited",
    ) -> dict[str, dict]:
        """加载母公司个别报表行索引（``:parent`` 占位/``current_parent`` 坐标用）.

        母公司个别数（公司列）= **编制合并报表那家公司自己的单体数**，即与合并项目
        **同企业代码、同年度、口径为 standalone** 的兄弟项目（唯一真源
        :func:`app.services.parent_company_scope.resolve_parent_standalone_project`）
        的 ``FinancialReport`` 行，按 ``row_code`` 建索引。

        「同代码 standalone 兄弟」≠「``parent_company_code`` 指向的上级公司」
        --------------------------------------------------------------------
        ``projects`` 有三个企业代码：``company_code``（本企业）/
        ``parent_company_code``（**上级公司，代码不同的另一家公司**）/
        ``ultimate_company_code``（最终）。母公司个别列要的是前者的 standalone 口径，
        与上级公司是两件事。原实现按 ``Project.company_code ==
        project.parent_company_code`` 定位（即取**上级公司**的报表），且查询只过滤
        ``company_code`` + ``is_deleted``、**缺 ``report_scope`` 与 ``audit_year``** ——
        同代码同时存在合并与单体两条项目时 ``.first()`` 可能把**合并数**当母公司个别数
        写进导出报表，还会跨年度串数。改用 helper 后三个条件（``company_code`` /
        ``audit_year`` / ``report_scope='standalone'``）齐备，两个缺口一并消除。

        fail-open 为何留在本层
        ----------------------
        ``parent_company_scope`` 模块**有意不做 fail-open**（DB 异常原样抛出、命中多条
        抛 ``AssertionError``），否则「函数名写错 / 接线错」会被伪装成「本项目无母公司
        单体」。fail-open 的取舍由调用方决定：报表导出是交付件生成路径，母公司列取不到
        数不应让整份报表导出失败，故本层用 ``except Exception`` 兜住（含
        ``AssertionError``）→ WARNING → 返回空 dict，该列留空不崩（需求 9.3）。

        ``year`` 形参与 ``project.audit_year`` 的分歧处置
        ------------------------------------------------
        helper 按 ``consol_project.audit_year`` 定位兄弟项目，而本函数另有 ``year``
        形参用于读取 ``FinancialReport``。两者不一致时**不静默继续**：按 ``year``
        （用户请求导出的年度）为准，若 ``project.audit_year`` 与之分歧则记 WARNING 并
        返回空 dict、该列留空。理由 —— 唯一索引是
        ``(company_code, audit_year, report_scope)``，此时 helper 定位到的是 **另一个
        年度** 的 standalone 项目，再拿它去读 ``year`` 年度的报表行正是需求 9.2 要消除
        的「跨年度串数」；宁可留空也不把错年度的数字写进交付件。``audit_year`` 为 NULL
        时 helper 自身即判定「定位字段不齐」返回 None，同样留空。

        Returns:
            ``{row_code: row_dict}``；定位不到母公司单体项目时为空 dict
            （占位与坐标语义不变，导出时该列留空）。
        """
        if project is None:
            return {}
        try:
            project_audit_year = getattr(project, "audit_year", None)
            if project_audit_year is not None and project_audit_year != year:
                logger.warning(
                    "母公司个别列留空：导出年度 %s 与项目 %s 的 audit_year=%s 分歧，"
                    "按导出年度为准；helper 会按 audit_year 定位到另一年度的 standalone "
                    "项目，填入即为跨年度串数",
                    year,
                    getattr(project, "id", None),
                    project_audit_year,
                )
                return {}
            parent_project = await resolve_parent_standalone_project(self.db, project)
        except Exception as e:  # pragma: no cover - defensive (fail-open，见 docstring)
            logger.warning(
                "母公司单体项目定位失败（project=%s year=%s）：%s；"
                "公司(母公司个别) columns will be left blank",
                getattr(project, "id", None),
                year,
                e,
            )
            return {}
        if parent_project is None:
            logger.info(
                "未定位到母公司单体项目（project=%s year=%s）；"
                "公司(母公司个别) columns will be left blank",
                getattr(project, "id", None),
                year,
            )
            return {}

        try:
            context = await resolve_parent_company_context(
                self.db, project, standalone_project=parent_project
            )
            if context.has_branches:
                return await self._load_parent_aggregate_row_index(
                    project, year, report_types, context, mode=mode
                )
        except Exception as e:  # 企业树/汇总口径失败：宁可留空，不回落本部制造错数
            logger.warning(
                "母公司汇总节点解析失败（project=%s year=%s）：%s；母公司列留空",
                getattr(project, "id", None),
                year,
                e,
            )
            return {}

        # P13：无直属分公司严格保留原 standalone 报表读取路径
        parent_data = await self._load_report_data(
            parent_project.id, year, report_types, mode=mode,
        )
        index: dict[str, dict] = {}
        for _rt, rows in parent_data.items():
            for r in rows:
                code = r.get("row_code")
                if code:
                    index[code] = r
        return index

    async def _load_parent_aggregate_row_index(
        self,
        project: Any,
        year: int,
        report_types: list[str],
        context: Any,
        *,
        mode: str,
    ) -> dict[str, dict]:
        """有分公司时对 ``{根代码}:parent`` 科目金额只求值一次，再映射成报表行。

        先聚合科目、后求报表公式，保证非线性公式仍正确；审定数含已审批母分差额，
        未审数只含本部与分公司。上年同口径结转不在本轮，逐行打强制留空标记，
        后续两条模板填充路径均据此跳过 ``fill_empty_as=zero`` 并写 Excel 批注。
        """
        from app.services.consol_report_values import (
            load_report_rows,
            report_values,
            resolve_consol_standard,
        )

        values = await load_parent_company_values(
            self.db, project.id, year, context
        )
        amounts = values.unadjusted if mode == "unadjusted" else values.audited
        standard = await resolve_consol_standard(self.db, project.id)
        rows = await load_report_rows(self.db, standard)
        evaluated = await report_values(rows, amounts, categories=values.categories)
        wanted = set(report_types)
        index: dict[str, dict] = {}
        for row in rows:
            if row.report_type not in wanted:
                continue
            value = evaluated[row.row_code]
            index[row.row_code] = {
                "row_code": row.row_code,
                "row_name": row.row_name,
                "current_period_amount": value.amount,
                "prior_period_amount": None,
                "blank_reason": value.reason,
                "source_node_key": values.parent_node_key,
                _PARENT_PRIOR_FORCE_BLANK: True,
                _PARENT_PRIOR_BLANK_REASON: _PARENT_PRIOR_DEFAULT_REASON,
            }
        return index

    def _load_template(self, template_key: str) -> Workbook | None:
        """从 ``TemplateManifestLoader`` 加载 xlsx 模板；缺失时返回 None."""
        from app.services.template_manifest_loader import get_template_manifest_loader

        parts = template_key.split("_", 1)
        if len(parts) != 2:
            logger.warning("Invalid template_key %s", template_key)
            return None
        template_type, report_scope = parts
        loader = get_template_manifest_loader()
        try:
            entry = loader.resolve_financial_statements(template_type, report_scope)
        except KeyError:
            logger.info("No manifest entry for template_key %s", template_key)
            return None
        if not entry.exists:
            logger.info("Template file missing: %s", entry.abs_path)
            return None
        try:
            wb = load_workbook(str(entry.abs_path))
            logger.info("Loaded template from %s", entry.abs_path)
            return wb
        except Exception as e:
            logger.warning("Failed to load template %s: %s", entry.abs_path, e)
            return None

    def _resolve_sheet(
        self, wb: Workbook, report_type: str, template_key: str
    ):
        """按 manifest sheet_aliases 或中文子串匹配定位 worksheet（返回第一个）."""
        sheets = self._resolve_sheets(wb, report_type, template_key)
        return sheets[0] if sheets else None

    def _resolve_sheets(
        self, wb: Workbook, report_type: str, template_key: str
    ) -> list:
        """按 manifest sheet_aliases 或中文子串匹配定位所有关联 worksheet.

        资产负债表有主表+续表（负债权益），alias 为列表时遍历全部匹配。
        """
        from app.services.template_manifest_loader import get_template_manifest_loader

        aliases = get_template_manifest_loader().get_sheet_aliases(template_key)
        alias = aliases.get(report_type) or aliases.get(_SHEET_KEY_ALIASES.get(report_type, ""))
        matched: list = []
        if alias:
            names = alias if isinstance(alias, list) else [alias]
            for name in names:
                if name in wb.sheetnames:
                    matched.append(wb[name])
        if matched:
            return matched
        # Fallback: 中文子串匹配（多关键词：上市版权益表为「股东权益变动表」等）
        key = "impairment_provision" if report_type == "asset_impairment" else report_type
        hints = _SHEET_HINTS.get(key) or (
            (REPORT_TYPE_SHEET_NAMES[key],) if key in REPORT_TYPE_SHEET_NAMES else ()
        )
        for name in wb.sheetnames:
            if any(h in name for h in hints) and wb[name] not in matched:
                matched.append(wb[name])
        return matched

    def _fill_template(
        self,
        wb: Workbook,
        types_to_export: list[str],
        report_data: dict[str, list[dict]],
        company_name: str,
        year: int,
        include_prior_year: bool,
        mode: str,
        *,
        template_key: str = "soe_standalone",
        parent_row_index: dict[str, dict] | None = None,
        binding: Any = None,
        parent_binding: Any = None,
        period_end: Any = None,
        note_plan: Any = None,
    ) -> Workbook:
        """按 design §6「双轨填充」填充模板工作簿，保留模板格式.

        填充顺序（每个 sheet）：
          1. 扫描内联 ``{{row:CODE:current/prior}}`` / ``{{note_ref:CODE}}`` 占位符
             → 有模板行绑定时按出现位（sheet!行!编码）取绑定行，否则按 ``row_code`` 直取。
          2. 表头 ``{{company_full_name}}`` 等占位符替换（合并格写左上角）；
             ``{{period_end_date}}`` 按 sheet 族替换（资产负债表 = 截止日，其余 = 年度）。
          3. 若 sheet 无内联 ``{{row:}}`` 占位符 → 回退 ``cell_mapping.json`` 坐标。
          4. 全程跳过公式格（``data_type=='f'`` 或值以 ``=`` 开头）。
          5. ``fill_empty_as``：无数据时 ``blank`` 留空 / ``zero`` 填 0。
        """
        header_values = self._build_header_values(company_name, year, mode, period_end=period_end)
        parent_index = parent_row_index or {}

        # Build {row_code: row} index across all report types for O(1) lookup
        row_index: dict[str, dict] = {}
        for _rt, _rows in report_data.items():
            for r in _rows:
                code = r.get("row_code")
                if code:
                    row_index[code] = r

        # Build note_ref index: {row_code: "八、1"} for this template variant
        note_ref_index = self._build_note_ref_index(template_key)

        fill_empty_map = self._build_fill_empty_map(template_key)

        # 模板自算行回填用：同名行里最可信的一份（与绑定同口径）；sheet → 编码族
        best_by_key: dict = {}
        parent_best_by_key: dict = {}
        sheet_family: dict[str, str] = {}
        if binding is not None:
            from app.services.report_template_binding import best_rows_by_key

            best_by_key = best_rows_by_key(r for rs in report_data.values() for r in rs)
            if parent_index:
                parent_best_by_key = best_rows_by_key(
                    {**r, "row_code": r.get("row_code") or c} for c, r in parent_index.items()
                )
            slots = getattr(self, "_template_slots", None)
            sheet_family = dict(getattr(slots, "sheet_family", {}) or {})

        for rt in types_to_export:
            rows = report_data.get(rt, [])
            sheets = self._resolve_sheets(wb, rt, template_key)

            if not sheets:
                # Sheet not in template → create from scratch (only if we have data)
                if not rows:
                    continue
                fallback_title = REPORT_TYPE_SHEET_NAMES.get(rt, rt)
                ws = wb.create_sheet(title=fallback_title)
                self._write_sheet_from_scratch(
                    ws, rows, company_name, year, include_prior_year, mode, rt
                )
                continue

            # 遍历所有匹配 sheet（如资产负债表主表+续表负债权益）
            any_found_inline = False
            for ws in sheets:
                # Track 1+2: inline placeholders + header replacement
                sheet_headers = dict(header_values)
                if rt != "balance_sheet":
                    # 利润表 / 现金流量表 / 权益表 / 减值表是期间报表：表头为「YYYY年度」
                    sheet_headers["period_end_date"] = f"{year}年度"
                found_inline = self._fill_by_placeholders(
                    ws, row_index, sheet_headers, include_prior_year, fill_empty_map,
                    parent_index, note_ref_index,
                    binding=binding,
                    parent_binding=parent_binding,
                    parent_sheet="母公司" in ws.title,
                    note_plan=note_plan,
                )
                if binding is not None:
                    is_parent_ws = "母公司" in ws.title and parent_binding is not None
                    fill_formula_rows_without_inputs(
                        ws,
                        parent_best_by_key if is_parent_ws else best_by_key,
                        sheet_family.get(ws.title, ""),
                    )
                    if template_key.endswith("_standalone") and rt in ("balance_sheet", "income_statement"):
                        blank_consolidated_only_formulas(ws)
                normalize_header_years(ws, year)
                if rt == "impairment_provision":
                    apply_impairment_closing(ws, binding, parent_binding)
                if found_inline:
                    any_found_inline = True

            # Track 3: fallback to cell_mapping coordinates when no inline placeholders
            # (仅当所有 sheet 都无内联占位符时才回退 cell_mapping)
            if not any_found_inline:
                for ws in sheets:
                    self._fill_by_cell_mapping(
                        ws,
                        rt,
                        template_key,
                        row_index,
                        header_values,
                        include_prior_year,
                        fill_empty_map,
                        parent_index,
                    )

        # Remove sheets not in export list（_resolve_sheets 已含别名与多关键词回退）
        sheets_to_keep = set()
        for rt in types_to_export:
            for ws in self._resolve_sheets(wb, rt, template_key):
                sheets_to_keep.add(ws.title)
            # 模板缺该表而从零补建的 sheet（标题 = REPORT_TYPE_SHEET_NAMES）同样保留
            sn = REPORT_TYPE_SHEET_NAMES.get(rt, "")
            if sn and sn in wb.sheetnames:
                sheets_to_keep.add(sn)

        # Don't remove sheets if we couldn't match any (safety)
        if sheets_to_keep:
            for name in list(wb.sheetnames):
                if name not in sheets_to_keep:
                    del wb[name]

        return wb

    # -----------------------------------------------------------------------
    # Placeholder / cell_mapping driven fill (design §6 双轨填充)
    # -----------------------------------------------------------------------

    def _build_header_values(
        self, company_name: str, year: int, mode: str, *, period_end: Any = None,
    ) -> dict[str, str]:
        """构建表头占位符 → 值映射（``period_end_date`` 为资产负债表截止日口径）。

        截止日取项目审计期末（同年度时），缺省为 ``{year}年12月31日``；
        期间报表在 `_fill_template` 里按 sheet 改为 ``{year}年度``。
        """
        end_text = f"{year}年12月31日"
        if period_end is not None and getattr(period_end, "year", None) == year:
            end_text = f"{period_end.year}年{period_end.month}月{period_end.day}日"
        return {
            "company_full_name": company_name,
            "period_end_date": end_text,
            "audit_year": str(year),
            "currency_unit": "人民币元",
        }

    def _build_fill_empty_map(self, template_key: str) -> dict[str, str]:
        """从 cell_mapping 读取每个 row_code 的 ``fill_empty_as``（默认 blank）."""
        mapping = _load_cell_mapping()
        variant = mapping.get("variants", {}).get(template_key, {})
        result: dict[str, str] = {}
        for code, info in variant.get("rows", {}).items():
            if isinstance(info, dict):
                result[code] = info.get("fill_empty_as", "blank")
        return result

    @staticmethod
    def _build_note_ref_index(template_key: str) -> dict[str, str]:
        """构建 {row_code: section_code} 映射，用于 ``{{note_ref:CODE}}`` 填充.

        从 ``report_row_note_mapping.json`` 读取对应 variant 的映射。
        返回如 ``{"BS-002": "八、1", "BS-005": "八、2"}``。
        """
        mapping = _load_note_ref_mapping()
        variant = mapping.get(template_key, {})
        if not isinstance(variant, dict):
            return {}
        return {
            code: info["section_code"]
            for code, info in variant.items()
            if isinstance(info, dict) and "section_code" in info
        }

    #: 公式格判定（实现见 ``report_excel_sheet_ops.is_formula_cell``）
    _is_formula_cell = staticmethod(is_formula_cell)

    def _resolve_amount(self, row: dict | None, period: str) -> float | None:
        """取 current/prior 金额（float 或 None）；实现见 ``report_excel_sheet_ops.resolve_amount``."""
        return resolve_amount(row, period)

    @staticmethod
    def _parent_prior_blank_reason(row: dict | None) -> str | None:
        if row and row.get(_PARENT_PRIOR_FORCE_BLANK):
            return str(row.get(_PARENT_PRIOR_BLANK_REASON) or _PARENT_PRIOR_DEFAULT_REASON)
        return None

    @staticmethod
    def _mark_parent_prior_blank(cell: Any, reason: str) -> None:
        """强制清空并用批注明示原因（不能只留日志，交付件必须可见溯源）。"""
        if cell is None:
            return
        cell.value = None
        cell.comment = Comment(reason, "系统")

    def _resolve_fill_value(
        self,
        row: dict | None,
        period: str,
        row_code: str,
        fill_empty_map: dict[str, str],
    ):
        """解析回填值，应用 ``fill_empty_as``.

        返回 ``(should_write, value)``；should_write=False 表示留空（blank）。
        """
        if period == "prior" and self._parent_prior_blank_reason(row):
            return False, None
        amount = self._resolve_amount(row, period)
        if amount is not None:
            return True, amount
        # No data → honor fill_empty_as
        mode = fill_empty_map.get(row_code, "blank")
        if mode == "zero":
            return True, 0
        return False, None  # blank → clear placeholder, leave cell empty

    def _resolve_imp_value(self, row: dict | None, col_key: str) -> float | None:
        """从减值表行的 source_accounts JSONB 取多列数据.

        减值表每行在 FinancialReport.source_accounts 存储各列金额：
        {"opening_balance": 1000, "provision": 200, "reversal": 50, ...}

        若 source_accounts 无该列，尝试从 current_period_amount 回退
        （col_key 为 closing_balance 时取 current_period_amount）。
        """
        if not row:
            return None
        # 优先从 source_accounts JSONB 取分列数据
        source = row.get("source_accounts")
        if isinstance(source, dict):
            val = source.get(col_key)
            if val is not None:
                try:
                    return float(val)
                except (TypeError, ValueError):
                    pass
        # 回退：closing_balance → current_period_amount
        if col_key == "closing_balance":
            amt = row.get("current_period_amount")
            if amt is not None:
                try:
                    return float(amt)
                except (TypeError, ValueError):
                    pass
        # opening_balance → prior_period_amount
        if col_key == "opening_balance":
            amt = row.get("prior_period_amount")
            if amt is not None:
                try:
                    return float(amt)
                except (TypeError, ValueError):
                    pass
        return None

    def _resolve_eq_value(
        self, row: dict | None, year_key: str, col_key: str
    ) -> float | None:
        """从权益变动表行的 source_accounts JSONB 取二维矩阵单元值.

        权益变动表是「行=变动项目（EQ-xxx）× 列=权益构成科目（col_key）×
        年度（current_year/prior_year）」的二维矩阵。每行在
        ``FinancialReport.source_accounts`` 以如下契约存储分列数据::

            {
              "eq_matrix": {
                "current_year": {"share_capital": 1000, "capital_reserve": 200, ...},
                "prior_year":   {"share_capital":  900, ...}
              }
            }

        取数优先级：
        1. ``source_accounts.eq_matrix[year_key][col_key]``（标准契约）。
        2. 兼容扁平结构 ``source_accounts[col_key]``（仅 current_year，
           上游尚未分年存储时的过渡）。
        无数据返回 ``None`` → 清空占位符（N 列合计由模板 ``=SUM()`` 自算）。
        """
        if not row:
            return None
        source = row.get("source_accounts")
        if not isinstance(source, dict):
            return None

        # 标准契约：eq_matrix[year_key][col_key]
        matrix = source.get("eq_matrix")
        if isinstance(matrix, dict):
            year_block = matrix.get(year_key)
            if isinstance(year_block, dict):
                val = year_block.get(col_key)
                if val is not None:
                    try:
                        return float(val)
                    except (TypeError, ValueError):
                        return None

        # 过渡兼容：扁平 source_accounts[col_key]（仅本年）
        if year_key == "current_year":
            val = source.get(col_key)
            if val is not None:
                try:
                    return float(val)
                except (TypeError, ValueError):
                    return None
        return None

    def _fill_by_placeholders(
        self,
        ws,
        row_index: dict[str, dict],
        header_values: dict[str, str],
        include_prior_year: bool,
        fill_empty_map: dict[str, str],
        parent_row_index: dict[str, dict] | None = None,
        note_ref_index: dict[str, str] | None = None,
        *,
        binding: Any = None,
        parent_binding: Any = None,
        parent_sheet: bool = False,
        note_plan: Any = None,
    ) -> bool:
        """扫描 sheet 内联占位符并回填；返回是否发现 ``{{row:}}``/``{{note_ref:}}``/``{{imp:}}``/``{{eq:}}`` 占位符.

        - ``{{row:CODE:current/prior}}`` → 按 row_code 取值写入该格（替换占位文本）。
        - ``{{row:CODE:current/prior:parent}}`` → 取母公司个别（公司列）值写入。
        - ``{{note_ref:CODE}}`` / ``{{note_ref:CODE:parent}}``（可多个同格，如合并模板
          ``{{note_ref:X}};{{note_ref:X:parent}}``）→ 有编号方案时按行名找附注节、写交付件
          显示编号（如单体国企「七、9」），无方案时按静态映射写章节编码。
        - ``{{imp:CODE:col_key}}`` → 资产减值表多列取数（从 source_accounts JSONB）。
        - ``{{eq:CODE:year_key:col_key}}`` → 权益变动表二维矩阵取数
          （year_key=current_year/prior_year，col_key=权益构成科目；从
          source_accounts.eq_matrix JSONB）。
        - 表头 ``{{key}}`` → 子串替换（合并格非锚点成员 value 为 None 自动跳过）。
        """
        parent_index = parent_row_index or {}
        note_refs = note_ref_index or {}
        found_inline = False
        amount_formats: dict[int, str] = {}
        general_cells: list[Any] = []

        def _lookup(code: str, *, use_parent: bool, row_no: int) -> dict | None:
            """有绑定按出现位取绑定行（未绑定 = 不取数），无绑定按编码直取（旧口径）。"""
            if use_parent:
                if parent_binding is not None:
                    return parent_binding.lookup(ws.title, row_no, code)
                return parent_index.get(code)
            if binding is not None:
                return binding.lookup(ws.title, row_no, code)
            return row_index.get(code)

        for row in ws.iter_rows():
            for cell in row:
                val = cell.value
                if not isinstance(val, str) or "{{" not in val:
                    continue
                if self._is_formula_cell(cell):
                    continue

                stripped = val.strip()

                # --- Track 1a: row placeholder (whole-cell) ---
                m_row = _ROW_PLACEHOLDER_RE.fullmatch(stripped)
                if m_row:
                    found_inline = True
                    code, period, is_parent = (
                        m_row.group(1),
                        m_row.group(2),
                        m_row.group(3),
                    )
                    if period == "prior" and not include_prior_year:
                        cell.value = None
                        continue
                    source_row = _lookup(code, use_parent=bool(is_parent), row_no=cell.row)
                    if cell.number_format and cell.number_format != "General":
                        amount_formats.setdefault(cell.column, cell.number_format)
                    else:
                        general_cells.append(cell)
                    prior_reason = self._parent_prior_blank_reason(source_row) if is_parent and period == "prior" else None
                    if prior_reason:
                        self._mark_parent_prior_blank(cell, prior_reason)
                        continue
                    should_write, value = self._resolve_fill_value(
                        source_row, period, code, fill_empty_map
                    )
                    cell.value = value if should_write else None
                    continue

                # --- Track 1b: note_ref placeholder（整格或同格多个）---
                if "{{note_ref:" in stripped and "{{" not in _NOTE_REF_ANY_RE.sub("", stripped):
                    found_inline = True
                    cell.value = self._render_note_refs(ws, cell, stripped, note_refs, note_plan)
                    continue

                # --- Track 1c: imp placeholder (资产减值表多列) ---
                m_imp = _IMP_PLACEHOLDER_RE.fullmatch(stripped)
                if m_imp:
                    found_inline = True
                    imp_code, col_key = m_imp.group(1), m_imp.group(2)
                    imp_row = _lookup(imp_code, use_parent=parent_sheet, row_no=cell.row)
                    imp_value = self._resolve_imp_value(imp_row, col_key)
                    cell.value = imp_value
                    continue

                # --- Track 1d: eq placeholder (权益变动表二维矩阵) ---
                m_eq = _EQ_PLACEHOLDER_RE.fullmatch(stripped)
                if m_eq:
                    found_inline = True
                    eq_code, year_key, col_key = (
                        m_eq.group(1),
                        m_eq.group(2),
                        m_eq.group(3),
                    )
                    if year_key == "prior_year" and not include_prior_year:
                        cell.value = None
                        continue
                    eq_row = _lookup(eq_code, use_parent=parent_sheet, row_no=cell.row)
                    cell.value = self._resolve_eq_value(eq_row, year_key, col_key)
                    continue

                # --- Track 2: header placeholder(s) embedded in text ---
                if _HEADER_PLACEHOLDER_RE.search(val):
                    new_val = self._replace_header_placeholders(val, header_values)
                    if new_val != val:
                        cell.value = new_val

        # 占位格为 General 的金额格（如国企 BS 的 C33/D33）套用同列 / 同表金额格式
        if general_cells and amount_formats:
            fallback_fmt = next(iter(amount_formats.values()))
            for c in general_cells:
                if isinstance(c.value, (int, float)):
                    c.number_format = amount_formats.get(c.column, fallback_fmt)

        return found_inline

    def _render_note_refs(self, ws, cell, text: str, note_refs: dict[str, str], note_plan: Any) -> str | None:
        """替换格内 ``{{note_ref:…}}``（``report_excel_sheet_ops.render_note_refs``）；取不到编号的记入导出提醒。"""
        label = row_label_left_of(ws, cell.row, cell.column)
        value, missed = render_note_refs(text, label, note_refs, note_plan)
        self._note_ref_misses.extend((ws.title, cell.row, code, label) for code in missed)
        return value

    @staticmethod
    def _replace_header_placeholders(text: str, header_values: dict[str, str]) -> str:
        """替换文本中的表头占位符 ``{{key}}``；未知 key 原样保留."""

        def _sub(match: re.Match) -> str:
            key = match.group(1)
            if key in header_values:
                return str(header_values[key])
            return match.group(0)

        return _HEADER_PLACEHOLDER_RE.sub(_sub, text)

    def _fill_by_cell_mapping(
        self,
        ws,
        report_type: str,
        template_key: str,
        row_index: dict[str, dict],
        header_values: dict[str, str],
        include_prior_year: bool,
        fill_empty_map: dict[str, str],
        parent_row_index: dict[str, dict] | None = None,
    ) -> None:
        """回退：按 ``cell_mapping.json`` 坐标填充（无内联占位符的 sheet）."""
        parent_index = parent_row_index or {}
        mapping = _load_cell_mapping()
        variant = mapping.get("variants", {}).get(template_key, {})
        if not variant:
            return

        # Headers block: {report_type: {field: cellref}}
        headers = variant.get("headers", {}).get(report_type, {})
        for field, coord in headers.items():
            if field in header_values:
                self._write_header_cell(ws, coord, header_values[field])

        # Rows block: {code: {sheet, current, prior, current_parent,
        #                      prior_parent, fill_empty_as, ...}}
        for code, info in variant.get("rows", {}).items():
            if not isinstance(info, dict):
                continue
            if info.get("sheet") != report_type:
                continue
            row = row_index.get(code)
            parent_row = parent_index.get(code)

            cur_ref = info.get("current")
            if cur_ref:
                should_write, value = self._resolve_fill_value(
                    row, "current", code, fill_empty_map
                )
                self._write_mapped_cell(ws, cur_ref, value if should_write else None)

            cur_parent_ref = info.get("current_parent")
            if cur_parent_ref:
                should_write, value = self._resolve_fill_value(
                    parent_row, "current", code, fill_empty_map
                )
                self._write_mapped_cell(
                    ws, cur_parent_ref, value if should_write else None
                )

            if include_prior_year:
                prior_ref = info.get("prior")
                if prior_ref:
                    should_write, value = self._resolve_fill_value(
                        row, "prior", code, fill_empty_map
                    )
                    self._write_mapped_cell(
                        ws, prior_ref, value if should_write else None
                    )

                prior_parent_ref = info.get("prior_parent")
                if prior_parent_ref:
                    prior_reason = self._parent_prior_blank_reason(parent_row)
                    if prior_reason:
                        cell = self._anchor_cell(ws, prior_parent_ref)
                        if cell is not None and not self._is_formula_cell(cell):
                            self._mark_parent_prior_blank(cell, prior_reason)
                    else:
                        should_write, value = self._resolve_fill_value(
                            parent_row, "prior", code, fill_empty_map
                        )
                        self._write_mapped_cell(
                            ws, prior_parent_ref, value if should_write else None
                        )

    def _write_mapped_cell(self, ws, coord: str, value) -> None:
        """按坐标写入数据格，跳过公式格与合并格非锚点成员（仅写左上角）."""
        cell = self._anchor_cell(ws, coord)
        if cell is None:
            return
        if self._is_formula_cell(cell):
            return
        cell.value = value

    def _write_header_cell(self, ws, coord: str, value) -> None:
        """写入表头格（合并格写左上角锚点，跳过公式格）."""
        cell = self._anchor_cell(ws, coord)
        if cell is None:
            return
        if self._is_formula_cell(cell):
            return
        cell.value = value

    @staticmethod
    def _anchor_cell(ws, coord: str):
        """返回坐标对应的可写单元格；若是合并格非锚点成员则返回左上角锚点."""
        try:
            cell = ws[coord]
        except (ValueError, KeyError):
            return None
        if isinstance(cell, MergedCell):
            for rng in ws.merged_cells.ranges:
                if coord in rng:
                    return ws.cell(rng.min_row, rng.min_col)
            return None
        return cell

    def _create_workbook_from_scratch(
        self,
        types_to_export: list[str],
        report_data: dict[str, list[dict]],
        company_name: str,
        year: int,
        include_prior_year: bool,
        mode: str,
    ) -> Workbook:
        """Generate workbook from scratch when template is not available."""
        wb = Workbook()
        # Remove default sheet
        if "Sheet" in wb.sheetnames:
            del wb["Sheet"]

        for rt in types_to_export:
            sheet_name = REPORT_TYPE_SHEET_NAMES.get(rt)
            if not sheet_name:
                continue

            ws = wb.create_sheet(title=sheet_name)
            rows = report_data.get(rt, [])
            self._write_sheet_from_scratch(
                ws, rows, company_name, year, include_prior_year, mode, rt
            )

        return wb

    def _write_sheet_from_scratch(
        self,
        ws,
        rows: list[dict],
        company_name: str,
        year: int,
        include_prior_year: bool,
        mode: str,
        report_type: str,
    ) -> None:
        """Write a complete sheet from scratch with proper formatting."""
        # 资产负债表使用左右两栏结构（左资产/右负债+权益）
        if report_type == "balance_sheet":
            self._write_balance_sheet_two_column(ws, rows, company_name, year, mode)
            return

        # --- Header rows ---
        # Row 1: Company name (centered, bold)
        ws.cell(1, 1).value = company_name
        ws.cell(1, 1).font = Font(name="宋体", size=14, bold=True)
        ws.cell(1, 1).alignment = Alignment(horizontal="center")
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=3 if include_prior_year else 2)

        # Row 2: Report period (centered)
        if report_type == "balance_sheet":
            period_text = f"{year}年12月31日"
        else:
            period_text = f"{year}年度"
        ws.cell(2, 1).value = period_text
        ws.cell(2, 1).font = Font(name="宋体", size=11)
        ws.cell(2, 1).alignment = Alignment(horizontal="center")
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=3 if include_prior_year else 2)

        # Row 3: Amount unit (right-aligned)
        mode_label = "未审数" if mode == "unadjusted" else "审定数"
        ws.cell(3, 1).value = f"单位：人民币元（{mode_label}）"
        ws.cell(3, 1).font = Font(name="宋体", size=9)
        ws.cell(3, 1).alignment = Alignment(horizontal="right")
        ws.merge_cells(start_row=3, start_column=1, end_row=3, end_column=3 if include_prior_year else 2)

        # Row 4: Column headers
        header_row = 4
        ws.cell(header_row, 1).value = "项　　目"
        ws.cell(header_row, 1).font = Font(bold=True)
        ws.cell(header_row, 1).alignment = Alignment(horizontal="center")

        ws.cell(header_row, 2).value = "期末余额" if report_type == "balance_sheet" else "本期金额"
        ws.cell(header_row, 2).font = Font(bold=True)
        ws.cell(header_row, 2).alignment = Alignment(horizontal="center")

        if include_prior_year:
            ws.cell(header_row, 3).value = "期初余额" if report_type == "balance_sheet" else "上期金额"
            ws.cell(header_row, 3).font = Font(bold=True)
            ws.cell(header_row, 3).alignment = Alignment(horizontal="center")

        # --- Data rows ---
        data_start = 5
        total_row_indices: list[int] = []  # Track total rows for SUM formulas
        child_start_map: dict[int, int] = {}  # total_row_excel_idx → first_child_excel_idx

        # Track children for SUM formula generation
        current_children_start = data_start

        for i, row in enumerate(rows):
            r = data_start + i

            # Column A: row name with indentation
            indent_level = row.get("indent_level", 0)
            indent_str = "　" * indent_level  # Full-width space
            ws.cell(r, 1).value = indent_str + row.get("row_name", "")

            # Apply indent via alignment
            ws.cell(r, 1).alignment = Alignment(
                indent=indent_level * 2,  # 2 units per level
                vertical="center",
            )

            is_total = row.get("is_total_row", False)

            # Column B: current period amount
            amount = row.get("current_period_amount")
            if is_total and i > 0:
                # Use SUM formula for total rows
                child_start = current_children_start
                child_end = r - 1
                if child_end >= child_start:
                    col_letter = get_column_letter(2)
                    ws.cell(r, 2).value = f"=SUM({col_letter}{child_start}:{col_letter}{child_end})"
                elif amount is not None:
                    ws.cell(r, 2).value = float(amount)
                # Reset children start for next group
                current_children_start = r + 1
            elif amount is not None:
                ws.cell(r, 2).value = float(amount)

            self._apply_amount_format(ws.cell(r, 2), is_total)

            # Column C: prior period amount
            if include_prior_year:
                prior = row.get("prior_period_amount")
                if is_total and i > 0:
                    child_start = child_start_map.get(r, data_start)
                    child_end = r - 1
                    if child_end >= data_start:
                        col_letter = get_column_letter(3)
                        ws.cell(r, 3).value = f"=SUM({col_letter}{child_start}:{col_letter}{child_end})"
                    elif prior is not None:
                        ws.cell(r, 3).value = float(prior)
                elif prior is not None:
                    ws.cell(r, 3).value = float(prior)

                self._apply_amount_format(ws.cell(r, 3), is_total)

            # Total row styling
            if is_total:
                self._apply_total_row_style(ws, r, 3 if include_prior_year else 2)
                total_row_indices.append(r)

            # Row name font
            if is_total:
                ws.cell(r, 1).font = Font(bold=True)

        # --- Column widths ---
        ws.column_dimensions["A"].width = 40  # Project name column
        ws.column_dimensions["B"].width = 18  # Amount column
        if include_prior_year:
            ws.column_dimensions["C"].width = 18

        # --- Print settings ---
        ws.print_area = f"A1:{get_column_letter(3 if include_prior_year else 2)}{data_start + len(rows) - 1}"
        ws.page_setup.orientation = "portrait"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0

    def _apply_amount_format(self, cell, is_total: bool = False) -> None:
        """Apply amount formatting to a cell."""
        cell.number_format = NEGATIVE_FORMAT
        cell.alignment = Alignment(horizontal="right", vertical="center")
        if is_total:
            cell.font = BOLD_AMOUNT_FONT
        else:
            cell.font = AMOUNT_FONT

    @staticmethod
    def _safe_set_value(ws, row: int, col: int, value) -> None:
        """Safely set cell value, skipping MergedCell objects."""
        cell = ws.cell(row, col)
        if isinstance(cell, MergedCell):
            return
        cell.value = value

    def _apply_total_row_style(self, ws, row_idx: int, max_col: int) -> None:
        """Apply total row styling: bold font + top border."""
        thin_border_top = Border(
            top=Side(style="thin"),
        )
        for col in range(1, max_col + 1):
            cell = ws.cell(row_idx, col)
            # Merge existing border with top border
            existing = cell.border
            cell.border = Border(
                top=Side(style="thin"),
                bottom=existing.bottom if existing else None,
                left=existing.left if existing else None,
                right=existing.right if existing else None,
            )
            if col == 1:
                cell.font = Font(bold=True)

    def _write_balance_sheet_two_column(
        self,
        ws,
        rows: list[dict],
        company_name: str,
        year: int,
        mode: str,
    ) -> None:
        """资产负债表左右两栏结构：左侧=资产，右侧=负债+权益。

        布局（参照致同国企版模板）：
        - Row 1: 公司名称（跨全列居中）
        - Row 2: 期间（yyyy年12月31日）
        - Row 3: 单位/审计模式
        - Row 4: 列标题行
          左栏：A=资产项目 | B=期末余额 | C=期初余额
          右栏：E=负债和所有者权益项目 | F=期末余额 | G=期初余额
        - Row 5+: 数据行（左右并排）
        """
        total_cols = 7  # A~G

        # --- Header ---
        ws.cell(1, 1).value = company_name
        ws.cell(1, 1).font = Font(name="宋体", size=14, bold=True)
        ws.cell(1, 1).alignment = Alignment(horizontal="center")
        ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_cols)

        ws.cell(2, 1).value = f"资产负债表"
        ws.cell(2, 1).font = Font(name="宋体", size=12, bold=True)
        ws.cell(2, 1).alignment = Alignment(horizontal="center")
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=total_cols)

        ws.cell(3, 1).value = f"编制日期：{year}年12月31日"
        ws.cell(3, 1).font = Font(name="宋体", size=9)
        ws.cell(3, 1).alignment = Alignment(horizontal="left")
        mode_label = "未审数" if mode == "unadjusted" else "审定数"
        ws.cell(3, total_cols).value = f"单位：人民币元（{mode_label}）"
        ws.cell(3, total_cols).font = Font(name="宋体", size=9)
        ws.cell(3, total_cols).alignment = Alignment(horizontal="right")

        # --- Column headers (Row 4) ---
        header_row = 4
        headers_left = ["资　　产", "期末余额", "期初余额"]
        headers_right = ["负债和所有者权益", "期末余额", "期初余额"]

        for i, h in enumerate(headers_left):
            c = ws.cell(header_row, i + 1)
            c.value = h
            c.font = Font(bold=True)
            c.alignment = Alignment(horizontal="center", vertical="center")

        # Column D = separator (空列)
        ws.column_dimensions["D"].width = 2

        for i, h in enumerate(headers_right):
            c = ws.cell(header_row, i + 5)  # E, F, G
            c.value = h
            c.font = Font(bold=True)
            c.alignment = Alignment(horizontal="center", vertical="center")

        # --- Separate rows into assets vs liabilities+equity ---
        # Split by row_code prefix: BS-001~BS-039 = 资产, BS-040+ = 负债+权益
        # Or by section: rows before "资产合计" are assets, after are liabilities+equity
        asset_rows: list[dict] = []
        liability_rows: list[dict] = []

        from app.services.bs_total_rows import is_assets_total_label

        is_liability_section = False
        for row in rows:
            row_name = row.get("row_name", "")
            row_code = row.get("row_code", "")
            # 资产总计行是资产最后一行（只认「资产总计」：子串「资产合计」会在「流动资产合计」就切到右栏）
            if is_assets_total_label(row_name):
                asset_rows.append(row)
                is_liability_section = True
                continue
            if is_liability_section:
                liability_rows.append(row)
            else:
                asset_rows.append(row)

        # 如果没有通过行名分区成功（所有行都在一侧），则按 row_code 数字分
        if not liability_rows and rows:
            asset_rows = []
            liability_rows = []
            for row in rows:
                code = row.get("row_code", "")
                # BS-039 以下为资产，BS-040 及以上为负债+权益
                try:
                    num = int(code.split("-")[-1]) if "-" in code else 999
                except (ValueError, IndexError):
                    num = 999
                if num <= 39:
                    asset_rows.append(row)
                else:
                    liability_rows.append(row)

        # --- Write data rows side by side ---
        data_start = 5
        max_rows = max(len(asset_rows), len(liability_rows))

        for i in range(max_rows):
            r = data_start + i

            # 左栏：资产
            if i < len(asset_rows):
                arow = asset_rows[i]
                indent_level = arow.get("indent_level", 0)
                indent_str = "　" * indent_level
                is_total = arow.get("is_total_row", False)

                ws.cell(r, 1).value = indent_str + arow.get("row_name", "")
                ws.cell(r, 1).alignment = Alignment(indent=indent_level * 2, vertical="center")
                if is_total:
                    ws.cell(r, 1).font = Font(bold=True)

                amount = arow.get("current_period_amount")
                if amount is not None:
                    ws.cell(r, 2).value = float(amount)
                self._apply_amount_format(ws.cell(r, 2), is_total)

                prior = arow.get("prior_period_amount")
                if prior is not None:
                    ws.cell(r, 3).value = float(prior)
                self._apply_amount_format(ws.cell(r, 3), is_total)

                if is_total:
                    self._apply_total_row_style(ws, r, 3)

            # 右栏：负债+权益
            if i < len(liability_rows):
                lrow = liability_rows[i]
                indent_level = lrow.get("indent_level", 0)
                indent_str = "　" * indent_level
                is_total = lrow.get("is_total_row", False)

                ws.cell(r, 5).value = indent_str + lrow.get("row_name", "")
                ws.cell(r, 5).alignment = Alignment(indent=indent_level * 2, vertical="center")
                if is_total:
                    ws.cell(r, 5).font = Font(bold=True)

                amount = lrow.get("current_period_amount")
                if amount is not None:
                    ws.cell(r, 6).value = float(amount)
                self._apply_amount_format(ws.cell(r, 6), is_total)

                prior = lrow.get("prior_period_amount")
                if prior is not None:
                    ws.cell(r, 7).value = float(prior)
                self._apply_amount_format(ws.cell(r, 7), is_total)

                if is_total:
                    for col in range(5, 8):
                        cell = ws.cell(r, col)
                        existing = cell.border
                        cell.border = Border(
                            top=Side(style="thin"),
                            bottom=existing.bottom if existing else None,
                        )
                    ws.cell(r, 5).font = Font(bold=True)

        # --- Column widths ---
        ws.column_dimensions["A"].width = 32
        ws.column_dimensions["B"].width = 16
        ws.column_dimensions["C"].width = 16
        ws.column_dimensions["E"].width = 32
        ws.column_dimensions["F"].width = 16
        ws.column_dimensions["G"].width = 16

        # --- Print settings ---
        last_data_row = data_start + max_rows - 1
        ws.print_area = f"A1:G{last_data_row}"
        ws.page_setup.orientation = "landscape"
        ws.page_setup.fitToWidth = 1
        ws.page_setup.fitToHeight = 0
