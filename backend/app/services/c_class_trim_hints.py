"""C 类一键裁剪按项目数据给建议（spec trim-refresh-sampling-defect-closure R4）。

C 类清单按「一般业务」默认裁掉利息测算、计价测试、减值测算等专项表；项目实际有借款、存货重要、有减值准备时
这些表仍是主要证据。这里按试算表 / 余额表给出「建议保留」的表与理由（弹窗里默认不勾选，用户仍可改），并标出
期初期末余额与本期发生额全为 0 的科目（只提示可在程序裁剪页整科目裁剪）。

有无数据沿用程序裁剪的同一判定（:func:`trim_subject_scope.evaluate_subjects`：按科目名逐项目定位、含本期发生额）；
减值准备按试算表科目名判定（各项目科目表编码不一，如存货跌价准备有 1416 / 1461 两种）。
只读；任何一步取不到数都只是不给建议，不影响弹窗。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from decimal import Decimal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.trim_subject_scope import (
    AMOUNT_EPSILON,
    STATE_NO_DATA,
    STATE_WITH_DATA,
    SubjectEvidence,
    TbRow,
    normalize_account_name,
)

logger = logging.getLogger(__name__)

#: 借款类科目：底稿主码 → 名称、对应专项表、表的内容
LOANS = (
    ("L1", "短期借款", ("L1-5", "L1-6"), "利息测算、贷款合同检查"),
    ("L3", "长期借款", ("L3-5", "L3-6", "L3-7"), "利息测算、贷款合同检查、逾期贷款检查"),
    ("L4", "应付债券", ("L4-5", "L4-6", "L4-8"), "权益与负债划分、初始计量、账面核对"),
)
CREDIT_REPORT_KEYS = ("E1-18", "E1-19")
#: 存货组成科目（报表「存货」项目的借方组成，不含跌价准备、商品进销差价、材料成本差异）
INVENTORY_NAMES = ("材料采购", "在途物资", "原材料", "库存商品", "自制半成品", "发出商品", "委托加工物资",
                   "周转材料", "包装物", "低值易耗品", "消耗性生物资产", "合同履约成本")
VALUATION_KEYS = ("F2-38", "F2-39", "F2-40")
#: 成本计价附表：只对有生产环节的企业适用（试算表有这些科目余额）
PRODUCTION_KEYS = ("F2-41", "F2-42", "F2-43", "F2-44")
PRODUCTION_NAMES = ("生产成本", "制造费用", "自制半成品", "原材料")
PROVISION_KEYS = ("K5-4", "K5-5")
#: 减值准备科目名 → 减值测算表
IMPAIRMENTS = (
    ("固定资产减值准备", "H1-14"),
    ("无形资产减值准备", "I1-12"),
    ("长期股权投资减值准备", "G7-17"),
)


@dataclass
class TrimHints:
    #: 页签键 → 建议保留的理由
    keep: dict[str, str] = field(default_factory=dict)
    #: 科目主码 → 期初期末余额与本期发生额是否全为 0（判定不了的科目不在里面）
    all_zero: dict[str, bool] = field(default_factory=dict)
    #: 无法判断的说明（如未录入整体重要性）
    notes: list[str] = field(default_factory=list)

    def add(self, keys: tuple[str, ...], reason: str) -> None:
        for key in keys:
            self.keep.setdefault(key, reason)


def _money(value: float) -> str:
    return f"{value:,.2f}"


def _has_data(evidence: dict[str, SubjectEvidence], code: str) -> bool:
    ev = evidence.get(code)
    return ev is not None and ev.state == STATE_WITH_DATA


def _outermost(rows: list[TbRow]) -> list[TbRow]:
    """试算表同时有上级行与下级行（1231 / 1231-02、2221 / 222102）：上级行已含下级，求和只取最外层。"""
    return [r for r in rows if not any(o.code != r.code and r.code.startswith(o.code) for o in rows)]


def _named(tb_rows: list[TbRow], names: tuple[str, ...]) -> list[TbRow]:
    wanted = [normalize_account_name(n) for n in names]
    return [r for r in tb_rows if any(w and w in normalize_account_name(r.name) for w in wanted)
            and (abs(r.closing) >= AMOUNT_EPSILON or abs(r.opening) >= AMOUNT_EPSILON)]


def _inventory_closing(tb_rows: list[TbRow]) -> float:
    """存货期末余额（不含跌价准备、进销差价等备抵）：按存货组成科目名在试算表上求和。

    不用程序裁剪的 F2 科目口径：它按「存货 / 材料采购 / 原材料 / 库存商品」定位，漏掉发出商品等组成科目；
    也不按编码：各项目科目表同一编码含义不同（1407 有的是发出商品、有的是商品进销差价）。
    """
    wanted = {normalize_account_name(n) for n in INVENTORY_NAMES}
    rows = [r for r in tb_rows if normalize_account_name(r.name) in wanted]
    return sum(r.closing for r in _outermost(rows))


def build_hints(
    evidence: dict[str, SubjectEvidence],
    tb_rows: list[TbRow],
    overall_materiality: float | None,
) -> TrimHints:
    """纯函数：全部输入由调用方取齐。"""
    hints = TrimHints()
    loans = [label for code, label, _keys, _what in LOANS if _has_data(evidence, code)]
    if loans:
        hints.add(CREDIT_REPORT_KEYS, f"有{'、'.join(loans)}余额或发生额：企业信用报告查询与核对建议保留（借款、担保完整性）")
    for code, label, keys, what in LOANS:
        if _has_data(evidence, code):
            hints.add(keys, f"{label}有余额或发生额：{what}建议保留")

    inventory = _inventory_closing(tb_rows)
    if abs(inventory) >= AMOUNT_EPSILON:
        if overall_materiality is None or overall_materiality <= 0:
            hints.notes.append(f"项目未录入整体重要性，存货期末 {_money(inventory)} 元是否重要无法判断，"
                               "计价测试（F2-38~F2-44）是否保留请自行确认")
        elif inventory >= overall_materiality:
            base = f"存货期末 {_money(inventory)} 元，达到整体重要性 {_money(overall_materiality)} 元"
            hints.add(VALUATION_KEYS, f"{base}：计价测试建议保留")
            production = _named(tb_rows, PRODUCTION_NAMES)
            if production:
                names = "、".join(sorted({r.name for r in production}))
                hints.add(PRODUCTION_KEYS, f"{base}，且有{names}余额：成本计价附表建议保留")

    if _has_data(evidence, "K5"):
        hints.add(PROVISION_KEYS, "预计负债有余额或发生额：确认是否含产品质量保证、弃置费用，有则保留对应检查表")

    for name, key in IMPAIRMENTS:
        rows = _outermost(_named(tb_rows, (name,)))
        if rows:
            closing = sum(r.closing for r in rows)
            opening = sum(r.opening for r in rows)
            hints.add((key,), f"{name}期初 {_money(opening)} 元、期末 {_money(closing)} 元：减值测算建议保留")

    for code, ev in evidence.items():
        if ev.state in (STATE_WITH_DATA, STATE_NO_DATA):
            hints.all_zero[code] = ev.state == STATE_NO_DATA
    return hints


async def _project_year(db: AsyncSession, project_id: UUID) -> int | None:
    from app.models.core import Project

    row = (await db.execute(sa.select(Project.audit_year, Project.audit_period_end)
                            .where(Project.id == project_id))).first()
    if row is None:
        return None
    return int(row[0]) if row[0] else (row[1].year if row[1] else None)


async def _overall_materiality(db: AsyncSession, project_id: UUID, year: int) -> float | None:
    from app.models.audit_platform_models import Materiality

    async with db.begin_nested():
        value = (await db.execute(sa.select(Materiality.overall_materiality).where(
            Materiality.project_id == project_id, Materiality.year == year,
            Materiality.is_deleted == sa.false()))).scalar_one_or_none()
    return float(Decimal(str(value))) if value is not None else None


async def load_trim_hints(db: AsyncSession, project_id: UUID) -> TrimHints | None:
    """取不到年度 / 试算表 / 其他任何数据 ⇒ None（弹窗不显示建议，照常可用）。"""
    from app.services.trim_subject_scope import evaluate_subjects, fetch_tb_rows

    try:
        year = await _project_year(db, project_id)
        if year is None:
            return None
        availability = await evaluate_subjects(db, project_id, year)
        tb_rows = await fetch_tb_rows(db, project_id, year)
        overall = await _overall_materiality(db, project_id, year)
        return build_hints(availability.evidence, tb_rows, overall)
    except Exception:  # noqa: BLE001 — 建议只是参考，取数失败不影响弹窗
        logger.warning("C 类裁剪建议计算失败 project=%s", project_id, exc_info=True)
        return None
