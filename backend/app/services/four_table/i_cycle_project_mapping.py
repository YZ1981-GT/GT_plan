"""I 类项目级报表行映射读取。

``account_mapping`` 把客户原始科目归一为标准科目，``report_line_mapping`` 再把本项目
标准科目归到报表行（带加减方向）。报表生成只按 ``report_config`` 公式取数，试算表按报表行
汇总也是公式优先、公式为空的行才按行名用映射补位；I 类底稿同此口径（见 ``i_cycle_accounts``）。
映射的 ``report_line_code`` 来自映射种子、与 ``report_config`` 行次不是一套编号，只能按行名认。

本模块只做 IO、去重和语义行选择；I1~I6 的分段规则在 ``i_cycle_segment_claim``。
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass

import sqlalchemy as sa

from app.models.audit_platform_models import ReportLineMapping, ReportType

logger = logging.getLogger(__name__)

REPORT_TYPE_BY_WP: dict[str, ReportType] = {
    "I1": ReportType.balance_sheet,
    "I2": ReportType.balance_sheet,
    "I3": ReportType.balance_sheet,
    "I4": ReportType.balance_sheet,
    "I5": ReportType.balance_sheet,
    "I6": ReportType.income_statement,
}


@dataclass(frozen=True)
class ProjectReportAccount:
    """一条已确认的“标准科目 → 项目报表行”映射。"""

    standard_code: str
    report_line_code: str
    report_line_name: str
    report_type: str
    mapping_sign: str

    @property
    def sign(self) -> int:
        return -1 if self.mapping_sign == "subtract" else 1

    def as_dict(self) -> dict:
        return asdict(self)


def _text(value) -> str:
    return str(value or "").strip()


def _semantic_name(value: str) -> str:
    return "".join(_text(value).split())


def _name_matches(row_name: str, expected_names) -> bool:
    name = _semantic_name(row_name)
    return bool(name) and any(
        _semantic_name(keyword) in name
        for keyword in expected_names or ()
        if _semantic_name(keyword)
    )


async def load_confirmed_project_report_accounts(
    ctx,
    wp_code: str,
    expected_names,
) -> tuple[list[ProjectReportAccount], list[dict]]:
    """读取并选择本循环唯一语义报表行的已确认映射。

    返回空列表表示没有可用项目映射，调用方应继续走 ``report_config``。查询异常、
    多个同名目标行等情况均 fail-open 到空列表，但会返回结构化诊断。

    查询放在 SAVEPOINT 里：PostgreSQL 上失败的语句会让整个事务进入 aborted，
    只吞异常不回滚到保存点，后面的 report_config / 四表取数会全部连带失败（取数恒空）。
    """
    code = _text(wp_code).upper()
    report_type = REPORT_TYPE_BY_WP.get(code)
    if report_type is None:
        return [], [{"kind": "unknown_i_cycle", "wp_code": code}]

    try:
        async with ctx.db.begin_nested():
            result = await ctx.db.execute(
                sa.select(ReportLineMapping).where(
                    ReportLineMapping.project_id == ctx.project_id,
                    ReportLineMapping.report_type == report_type,
                    ReportLineMapping.is_confirmed == sa.true(),
                    ReportLineMapping.is_deleted == sa.false(),
                ).order_by(
                    ReportLineMapping.report_line_code,
                    ReportLineMapping.report_line_name,
                    ReportLineMapping.standard_account_code,
                    ReportLineMapping.mapping_sign,
                    ReportLineMapping.id,
                )
            )
            records = list(result.scalars().all())
    except Exception as exc:  # noqa: BLE001 — 项目映射不可用时退回既有公式链
        logger.warning("I 类项目报表行映射查询失败 project=%s wp=%s: %s", ctx.project_id, code, exc)
        return [], [{"kind": "project_mapping_query_failed", "message": str(exc)}]

    rows: list[ProjectReportAccount] = []
    diagnostics: list[dict] = []
    seen: set[tuple[str, str, str, str]] = set()
    for record in records:
        row = ProjectReportAccount(
            standard_code=_text(record.standard_account_code),
            report_line_code=_text(record.report_line_code),
            report_line_name=_text(record.report_line_name),
            report_type=report_type.value,
            mapping_sign=(
                "subtract" if _text(record.mapping_sign).lower() == "subtract" else "add"
            ),
        )
        if not row.standard_code or not _name_matches(row.report_line_name, expected_names):
            continue
        key = (
            row.standard_code,
            row.report_line_code,
            _semantic_name(row.report_line_name),
            row.mapping_sign,
        )
        if key in seen:
            diagnostics.append({"kind": "duplicate_project_mapping", **row.as_dict()})
            continue
        seen.add(key)
        rows.append(row)
    line_groups = {
        (row.report_line_code, _semantic_name(row.report_line_name))
        for row in rows
    }
    if len(line_groups) > 1:
        diagnostics.append({
            "kind": "ambiguous_project_report_lines",
            "wp_code": code,
            "lines": [
                {"report_line_code": line_code, "report_line_name": name}
                for line_code, name in sorted(line_groups)
            ],
        })
        return [], diagnostics

    # 同一标准码不能同时既加又减；这种数据若继续使用会让金额方向不可判。
    signs_by_code: dict[str, set[str]] = {}
    for row in rows:
        signs_by_code.setdefault(row.standard_code, set()).add(row.mapping_sign)
    conflicting = sorted(code for code, signs in signs_by_code.items() if len(signs) > 1)
    if conflicting:
        diagnostics.append({
            "kind": "ambiguous_project_mapping_sign",
            "standard_codes": conflicting,
        })
        rows = [row for row in rows if row.standard_code not in conflicting]

    return rows, diagnostics


__all__ = [
    "ProjectReportAccount",
    "REPORT_TYPE_BY_WP",
    "load_confirmed_project_report_accounts",
]
