"""通用序时账条件查询服务 — LedgerSamplingService

被截止测试和未来 voucher-sampling-engine 共享。
内置 get_active_filter 调用，外部调用者无需关心 dataset 可见性。
所有方法设计为静态方法，无状态，便于复用。

核心规范：
- asyncpg 不支持 IN tuple 参数，必须用 = ANY(:list) + list 类型
- service 只 flush 不 commit（调用者控制事务）
- 金额使用 Decimal 精度，序列化为字符串避免浮点损失
"""

from __future__ import annotations

import hashlib
import json
import logging
from datetime import date
from decimal import Decimal
from typing import Literal, Optional
from uuid import UUID, uuid4

import sqlalchemy as sa
from pydantic import BaseModel, Field
from sqlalchemy import Select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.elements import ColumnElement

from app.models.audit_platform_models import TbAuxLedger, TbLedger, WorkpaperExtractionLog
from app.services.dataset_query import get_active_filter
from app.services.sampling_batch_service import SAMPLING_BATCH_STATUSES
from app.services.voucher_identity import (
    VoucherKey,
    fingerprint_lines,
    group_by_voucher_key,
    legacy_voucher_nos_condition,
    norm_text,
    parse_voucher_keys,
    side_of,
    voucher_key_sql,
    voucher_keys_in,
    voucher_keys_not_in,
)
from app.services.voucher_pairing import LINE_LIMIT, counterpart_label, pair_voucher
from app.services.voucher_sampling_algorithms import SamplingMethod, SamplingParams, line_selection_points


def derive_idempotency_key(
    workpaper_id: UUID,
    extraction_type: str,
    fill_mode: str,
    filled: list[str],
    *,
    phase: str | None = None,
    population_mode: str | None = None,
) -> str:
    """派生稳定幂等键：同一底稿 + 类型 + 模式 + 相同回填集合（+ 阶段 + 年审口径）→ 同一键。

    回填集合是分录指纹（新日志 ``filled_line_fps``；没有指纹时凭证键 ``filled_voucher_keys``）；
    旧日志只有凭证号时用凭证号，且不带阶段与口径 —— 旧日志派生出的键与改造前逐字相同。
    集合排序后参与哈希，顺序无关。
    同一批分录在预审与年审、或按两种年审口径各回填一次，是不同批次（键不同）。
    """
    body: dict = {
        "wp": str(workpaper_id),
        "type": extraction_type or "",
        "mode": fill_mode or "",
        "vouchers": sorted(filled or []),
    }
    if phase:
        body["phase"] = phase
    if population_mode:
        body["population_mode"] = population_mode
    payload = json.dumps(body, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()

logger = logging.getLogger(__name__)


def _escape_like_pattern(keyword: str) -> str:
    """转义 LIKE 元字符使关键词按字面量匹配（配合 ilike(..., escape='\\')）。

    顺序固定：先转义反斜杠自身，再转义 % 与 _，避免二次转义。
    """
    return (
        keyword.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    )


# ─── 辅助维度补全（往来单位名称）────────────────────────────────────────────
#
# 背景（2026-08-04 实测）：抽凭回填后底稿的「客户名称」列恒空，因为 `tb_ledger`
# 没有往来单位字段。而 `tb_aux_ledger`（辅助明细账）有 `aux_name`，且带
# `voucher_no` / `voucher_date` / `account_code` / 借贷金额 → 可按凭证行精确关联。
#
# 🔴 匹配键必须含金额：只用 (凭证号, 日期, 科目) 时该项目 52.8 万个键组里有
# 1293 组对应多个 aux_name（同一凭证同一科目挂了多个客户）；补上借贷金额后
# 实测 2203 科目 170/170 全部唯一命中。歧义组一律**不猜**（留空由审计师填），
# 「填错客户」比「留空」严重得多。
#
# 只补 `tb_ledger` 里根本没有的字段，不覆盖任何既有字段（加法式，零回归）。

AUX_PARTY_TYPES: tuple[str, ...] = ("客户", "供应商", "往来单位", "职员")
"""可作为「往来单位名称」的辅助维度类型（按优先级）。

不含「成本中心」「业态」「税率」等 —— 那些是分摊/分类维度，不是交易对手方，
放进来会把「重庆区域」这类值填进客户名称列。
"""


def _aux_match_key(vk: VoucherKey, account_code: str | None, debit, credit) -> tuple:
    """辅助明细账 ↔ 序时账的行级匹配键：凭证键 + 科目 + 借贷金额。

    金额归一为 2 位小数字符串：两表都是 numeric，但精度声明可能不同
    （如 12.10 vs 12.1），直接用 Decimal 比较会漏匹配。
    """
    def _amt(v) -> str:
        if v is None:
            return ""
        return f"{Decimal(str(v)):.2f}"

    return (vk, (account_code or "").strip(), _amt(debit), _amt(credit))


async def enrich_items_with_aux_party(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    items: list[dict],
) -> list[dict]:
    """给样本行补 `party_name` / `party_aux_type`（原地写入并返回同一列表）。

    - 命中唯一 → 写入名称与维度类型
    - 一键多名（歧义）→ **不写**，只在 `party_ambiguous` 标 True 供前端提示
    - 查不到 / 查询失败 → 字段缺省（fail-open + WARNING，绝不阻断抽样）

    不修改 items 里任何既有字段。
    """
    if not items:
        return items

    # 缺省先声明，保证「查询失败」与「本项目无辅助明细」对前端表现一致
    for it in items:
        it.setdefault("party_name", None)
        it.setdefault("party_aux_type", None)
        it.setdefault("party_ambiguous", False)

    try:
        keys = {
            VoucherKey.from_row(it, year=year)
            for it in items
            if norm_text(it.get("voucher_no")) and it.get("voucher_date")
        }
        if not keys:
            return items

        # 按凭证键取（日期收窄，同日同号的别种凭证字不混进来），且只读当前账套：
        # 旧版本账套的行 is_deleted 也是 false，裸按项目 + 年度会把重导前的往来单位一起读进来。
        aux = TbAuxLedger.__table__
        pid = project_id if isinstance(project_id, UUID) else UUID(str(project_id))
        active_filter = await get_active_filter(db, aux, pid, year)
        stmt = sa.select(
            aux.c.year,
            aux.c.company_code,
            aux.c.voucher_date,
            aux.c.voucher_type,
            aux.c.voucher_no,
            aux.c.account_code,
            aux.c.debit_amount,
            aux.c.credit_amount,
            aux.c.aux_type,
            aux.c.aux_name,
        ).where(
            active_filter,
            aux.c.aux_type.in_(list(AUX_PARTY_TYPES)),
            aux.c.aux_name.isnot(None),
            aux.c.aux_name != "",
            voucher_keys_in(aux, keys),
        )
        rows = (await db.execute(stmt)).mappings().all()
        if not rows:
            return items

        # key → {(aux_type, aux_name)}；集合大小 >1 即歧义
        buckets: dict[tuple, set[tuple[str, str]]] = {}
        for r in rows:
            key = _aux_match_key(
                VoucherKey.from_row(r), r["account_code"], r["debit_amount"], r["credit_amount"]
            )
            buckets.setdefault(key, set()).add(
                ((r["aux_type"] or "").strip(), (r["aux_name"] or "").strip())
            )

        for it in items:
            if not (norm_text(it.get("voucher_no")) and it.get("voucher_date")):
                continue
            key = _aux_match_key(
                VoucherKey.from_row(it, year=year),
                it.get("account_code"),
                it.get("debit_amount"),
                it.get("credit_amount"),
            )
            cand = buckets.get(key)
            if not cand:
                continue
            if len(cand) > 1:
                it["party_ambiguous"] = True
                continue
            aux_type, aux_name = next(iter(cand))
            it["party_name"] = aux_name
            it["party_aux_type"] = aux_type
    except Exception as exc:  # noqa: BLE001 — 补全是增强，绝不阻断抽样
        logger.warning(
            "辅助维度往来单位补全失败（不影响抽样）：project=%s year=%s err=%s",
            project_id, year, exc,
        )
    return items


def _ledger_row_to_item(row) -> dict:
    """TbLedger ORM 实例 → dict（金额序列化为字符串）。

    execute_with_stats 与 fetch_by_unit_ids 共用，保证样本行结构一致（零回归）。
    """
    return {
        "id": str(row.id),
        "voucher_date": row.voucher_date.isoformat() if row.voucher_date else None,
        "voucher_no": row.voucher_no,
        "account_code": row.account_code,
        "account_name": row.account_name,
        "voucher_type": row.voucher_type,
        "debit_amount": str(row.debit_amount) if row.debit_amount is not None else None,
        "credit_amount": str(row.credit_amount) if row.credit_amount is not None else None,
        "counterpart_account": row.counterpart_account,
        "counterpart_account_name": None,  # 由 enrich_voucher_context 补全
        "summary": row.summary,
        "entry_seq": row.entry_seq,
        "accounting_period": row.accounting_period,
        "preparer": row.preparer,
        "company_code": row.company_code,
        "currency_code": row.currency_code,
    }


async def enrich_voucher_context(
    db: AsyncSession,
    project_id: UUID,
    year: int,
    items: list[dict],
) -> list[dict]:
    """给样本行补凭证上下文：凭证键、借贷栏、分录指纹、整张凭证分录与对方科目（需求 2.2）。

    按样本的**凭证键**取整张凭证（键里有日期，不再按凭证号取全年，也不把同日同号的别种
    凭证字并进来），在 Python 端给整张凭证编分录指纹，样本行按行 id 认领自己的指纹。
    每条样本行补：``voucher_key`` / ``side`` / ``line_fp`` / ``voucher_entries``（每条分录带
    ``side`` 与 ``line_fp``）/ ``pairing``（多借多贷精确配对，见 voucher_pairing，需求 3）。

    旧字段 ``counterpart_account`` 由配对结果给出：对方只有一个科目时填该科目，否则填
    「多科目」（详情看 ``pairing``，整张凭证在 ``voucher_entries``）。源数据已带对方科目的不改。

    与 enrich_items_with_aux_party 同范式：fail-open，补全失败不阻断抽样。
    """
    if not items:
        return items

    keys: dict[VoucherKey, None] = {}
    for it in items:
        if norm_text(it.get("voucher_no")) and it.get("voucher_date"):
            vk = VoucherKey.from_row(it, year=year)
            it["voucher_key"] = vk.to_str()
            it["side"] = side_of(it.get("debit_amount"), it.get("credit_amount"))
            keys[vk] = None
    if not keys:
        return items

    try:
        tbl = TbLedger.__table__
        active_filter = await get_active_filter(db, tbl, project_id, year)
        stmt = (
            sa.select(
                tbl.c.id, tbl.c.year, tbl.c.company_code, tbl.c.voucher_date, tbl.c.voucher_type,
                tbl.c.voucher_no, tbl.c.account_code, tbl.c.account_name,
                tbl.c.debit_amount, tbl.c.credit_amount, tbl.c.summary,
            )
            .where(active_filter, voucher_keys_in(tbl, keys))
            .order_by(tbl.c.voucher_date, tbl.c.voucher_no, tbl.c.account_code, tbl.c.id)
        )
        rows = (await db.execute(stmt)).mappings().all()

        fp_by_id: dict[str, str] = {}
        entries_by_key: dict[str, list[dict]] = {}
        for vk, lines in group_by_voucher_key(rows, year=year).items():
            entries = entries_by_key.setdefault(vk.to_str(), [])
            for line, fp in zip(lines, fingerprint_lines(lines, year=year)):
                fp_by_id[str(line["id"])] = fp
                entries.append({
                    "account_code": norm_text(line["account_code"]),
                    "account_name": norm_text(line["account_name"]),
                    "debit_amount": str(line["debit_amount"]) if line["debit_amount"] is not None else None,
                    "credit_amount": str(line["credit_amount"]) if line["credit_amount"] is not None else None,
                    "summary": line["summary"] or "",
                    "side": side_of(line["debit_amount"], line["credit_amount"]),
                    "line_fp": fp,
                })

        pairing_by_key = {key: pair_voucher(entries) for key, entries in entries_by_key.items()}
        for it in items:
            if not it.get("voucher_key"):
                continue
            entries = entries_by_key.get(it["voucher_key"], [])
            # 超过配对上限的大凭证（华氏一张 19,546 行）不随样本带整张分录：同一凭证抽中几笔就重复几份，
            # 响应成倍膨胀；底稿行只挂对侧汇总（pairing.counterpart_summary）与查看入口（需求 4.8）
            it["voucher_entries"] = entries if len(entries) <= LINE_LIMIT else []
            if len(entries) > LINE_LIMIT:
                it["voucher_entries_omitted"] = True
                it["voucher_line_count"] = len(entries)
            it["line_fp"] = fp_by_id.get(str(it.get("id") or ""))
            it["pairing"] = pairing_by_key.get(it["voucher_key"], {}).get(it["line_fp"] or "")
            label = counterpart_label(it["pairing"])
            if label and not it.get("counterpart_account"):  # 源数据已带对方科目代码的不改
                it["counterpart_account"], it["counterpart_account_name"] = label
    except Exception as exc:  # noqa: BLE001 — 补全是增强，绝不阻断抽样
        logger.warning(
            "凭证上下文补全失败（不影响抽样）：project=%s year=%s err=%s",
            project_id, year, exc,
        )
    return items


# ─── Pydantic Models ──────────────────────────────────────────────────────────


class LedgerQueryFilters(BaseModel):
    """通用序时账查询过滤条件（被截止测试和抽凭引擎共享）"""

    date_start: date
    date_end: date
    account_codes: list[str]  # 前缀匹配列表
    amount_threshold: Decimal = Decimal("0")
    # 金额上限（None=不限）。比较式与 amount_threshold 同一口径，见 amount_basis。
    amount_max: Optional[Decimal] = None
    # signed：有符号较大者（截止测试默认；与高级查询「大额」预置一致，红字不进大额）。
    # magnitude：max(|借|, |贷|)（抽凭）。否则负借方 / 负贷方整行被阈值滤成不存在。
    amount_basis: Literal["signed", "magnitude"] = "signed"
    # 离散会计月份 1-12（空=不按月份过滤）；用于「选 1 月和 12 月」不被扩为 1~12 连续区间
    months: list[int] = Field(default_factory=list)
    direction_filter: str = "all"  # "debit" | "credit" | "all"
    voucher_type_filter: list[str] = Field(default_factory=list)  # 空=不限
    summary_keyword: str = ""
    # 已抽排除（voucher_sampling_exclusion.collect_exclusions 给出）：
    # - exclude_voucher_keys：凭证键串，整张凭证排除（行值 NOT IN）
    # - exclude_line_ids：当前账套分录行 id（分录指纹经 resolve_line_fps 映射而来）
    # - exclude_voucher_nos / exclude_unit_ids：只兼容旧日志（凭证号整张排除 / 旧行 id）
    exclude_voucher_keys: list[str] = Field(default_factory=list)
    exclude_line_ids: list[str] = Field(default_factory=list)
    exclude_voucher_nos: list[str] = Field(default_factory=list)
    exclude_unit_ids: list[str] = Field(default_factory=list)
    # 范围过滤（ledger_scope_filters）：同凭证有这些科目（客户本年利润码）分录即整张排除；
    # include_voucher_keys：None = 不限，[] = 空抽（锚点行没有往来单位）
    exclude_closing_codes: list[str] = Field(default_factory=list)
    include_voucher_keys: Optional[list[str]] = None


class StatsResult(BaseModel):
    """查询统计摘要"""

    total_count: int
    debit_total: Decimal
    credit_total: Decimal
    # 全量总体代表金额：SUM(GREATEST(|debit|, |credit|))，不受分页/max_total 截断影响。
    # 供抽凭引擎的覆盖率分母与 MUS 抽样间隔使用（避免用截断后的 items 重算导致失真）。
    amount_total: Decimal = Decimal("0")
    by_voucher_type: dict[str, int]
    truncated: bool


class ExtractionLogCreate(BaseModel):
    """提取日志创建模型"""

    project_id: UUID
    workpaper_id: UUID
    user_id: UUID
    extraction_type: str = "cutoff"
    extraction_criteria: dict
    total_matched: int
    filled_count: int
    fill_mode: str  # "append" | "replace" | "merge"
    before_data: Optional[list[dict]] = None
    # ── 批次治理（V123 / Task 7 激活）──
    # idempotency_key: 稳定幂等键（同一回填重复提交去重）；None 则由 record_extraction_log 派生
    idempotency_key: Optional[str] = None
    # batch_id: 本次回填批次标识；None 则自动生成 uuid4
    batch_id: Optional[UUID] = None
    # status: 批次状态（draft/confirmed/filled/undone）；回填落库直接为 filled
    status: str = "filled"


class CutoffExtractRequest(BaseModel):
    """截止测试提取请求"""

    cutoff_date: date
    days_before: int = Field(default=5, ge=0, le=60)
    days_after: int = Field(default=5, ge=0, le=60)  # 前后默认各 5 天（R4.4，原后 10 天）
    window_side: Literal["pre", "post", "both"] = "both"  # 取侧（ADR-8）：pre 截止日前 N 天~当天，post 次日~后 M 天
    exclude_closing: bool = True  # 排除结转损益凭证（R4.2）；item_id = 页面对应的一键抽凭截止表（ADR-13）
    item_id: Optional[str] = None
    amount_threshold: Decimal = Decimal("0")
    account_codes: list[str]
    direction_filter: str = "all"
    voucher_type_filter: list[str] = Field(default_factory=list)
    summary_keyword: str = ""
    exclude_extracted: bool = True
    workpaper_id: UUID
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=50, ge=1, le=100)


# ─── Service ──────────────────────────────────────────────────────────────────


def ledger_line_amount(table: sa.Table) -> ColumnElement:
    """序时账单行金额：借方与贷方金额取较大者，并保留原 Numeric 类型。

    ``type_`` 不能省略：该表达式登记为高级查询条件列后，值转换依赖
    ``python_type``；NullType 会让字符串阈值以 varchar 绑定并在 PG 上报类型错误。
    """
    return sa.func.greatest(
        sa.func.coalesce(table.c.debit_amount, 0),
        sa.func.coalesce(table.c.credit_amount, 0),
        type_=table.c.debit_amount.type,
    )


def ledger_line_magnitude(table: sa.Table) -> ColumnElement:
    """抽凭单行代表金额：借方、贷方各自取绝对值后再取较大者。

    红字与正数同一权重。高级查询的 line_amount 仍用 ``ledger_line_amount``
    （有符号较大者），不在这里改。
    """
    return sa.func.greatest(
        sa.func.abs(sa.func.coalesce(table.c.debit_amount, 0)),
        sa.func.abs(sa.func.coalesce(table.c.credit_amount, 0)),
        type_=table.c.debit_amount.type,
    )


class LedgerSamplingService:
    """通用序时账条件查询服务

    被截止测试和未来 voucher-sampling-engine 共享。
    内置 get_active_filter 调用，外部调用者无需关心 dataset 可见性。
    设计为无状态静态方法，便于复用。
    """

    @staticmethod
    async def build_ledger_query(
        db: AsyncSession,
        project_id: UUID,
        year: int,
        filters: LedgerQueryFilters,
        strict: bool = False,
    ) -> Select:
        """构建带条件的 SQLAlchemy Select 对象（strict 交给 get_active_filter：查不到当前账套时报错不退化）

        内部调用 get_active_filter 确保只查询 active dataset。
        必须包含 project_id + year 安全隔离条件。

        Args:
            db: 数据库会话
            project_id: 项目 ID（安全隔离）
            year: 年度（安全隔离）
            filters: 过滤条件

        Returns:
            SQLAlchemy Select 对象，可继续链式操作或直接执行
        """
        # 基础安全隔离：get_active_filter 内含 project_id + year + dataset 可见性
        active_filter = await get_active_filter(
            db, TbLedger.__table__, project_id, year, strict=strict
        )

        # 起始查询：始终包含安全隔离条件
        stmt = sa.select(TbLedger).where(active_filter)

        # 日期范围条件
        stmt = stmt.where(
            TbLedger.voucher_date >= filters.date_start,
            TbLedger.voucher_date <= filters.date_end,
        )

        # 科目前缀匹配：account_code LIKE ANY('{1122%,6001%}')
        # 使用 OR 构造多个 like 条件（兼容 asyncpg）
        if filters.account_codes:
            prefixes = [f"{code}%" for code in filters.account_codes]
            # 使用 sa.or_ + like 组合替代 LIKE ANY，因为 SQLAlchemy ORM 层
            # 对 any_ 结合 like 的支持因驱动而异；OR 方式最可靠
            prefix_conditions = [
                TbLedger.account_code.like(prefix) for prefix in prefixes
            ]
            stmt = stmt.where(sa.or_(*prefix_conditions))

        # 抽凭用代表金额（含红字）；截止测试保持有符号较大者。
        amount_expr = (
            ledger_line_magnitude(TbLedger.__table__)
            if filters.amount_basis == "magnitude"
            else ledger_line_amount(TbLedger.__table__)
        )

        # 方向过滤。magnitude 下「借方栏非零」含红字借方（负借方仍记在借方栏）。
        if filters.direction_filter == "debit":
            if filters.amount_basis == "magnitude":
                stmt = stmt.where(sa.func.abs(sa.func.coalesce(TbLedger.debit_amount, 0)) > 0)
            else:
                stmt = stmt.where(TbLedger.debit_amount > 0)
        elif filters.direction_filter == "credit":
            if filters.amount_basis == "magnitude":
                stmt = stmt.where(sa.func.abs(sa.func.coalesce(TbLedger.credit_amount, 0)) > 0)
            else:
                stmt = stmt.where(TbLedger.credit_amount > 0)

        if filters.amount_threshold > 0:
            stmt = stmt.where(amount_expr >= filters.amount_threshold)

        if filters.amount_max is not None and filters.amount_max > 0:
            stmt = stmt.where(amount_expr <= filters.amount_max)

        # 离散会计月份过滤：EXTRACT(MONTH FROM voucher_date) IN (months)
        # 在 date_start/date_end 范围内进一步按离散月份收窄，避免「1 月+12 月」被误扩为 1~12。
        if filters.months:
            valid_months = [m for m in filters.months if 1 <= int(m) <= 12]
            if valid_months:
                stmt = stmt.where(
                    sa.extract("month", TbLedger.voucher_date).in_(valid_months)
                )

        # 摘要关键词模糊匹配：转义 LIKE 元字符（\ % _）使其按字面量匹配，
        # 避免用户搜索含 %/_/\ 的摘要时被当作通配符误匹配/漏匹配。
        if filters.summary_keyword:
            escaped = _escape_like_pattern(filters.summary_keyword)
            stmt = stmt.where(
                TbLedger.summary.ilike(f"%{escaped}%", escape="\\")
            )

        # 凭证类型过滤
        if filters.voucher_type_filter:
            # asyncpg 不支持 IN tuple，使用 = ANY + list
            stmt = stmt.where(
                TbLedger.voucher_type.in_(filters.voucher_type_filter)
            )

        # 已抽排除：凭证键整张排除；旧日志只有凭证号的按旧口径整张排除（会连带同号别日凭证）
        exclude_keys = parse_voucher_keys(filters.exclude_voucher_keys)
        if exclude_keys:
            stmt = stmt.where(voucher_keys_not_in(TbLedger.__table__, exclude_keys))
        if filters.exclude_voucher_nos:
            stmt = stmt.where(
                legacy_voucher_nos_condition(TbLedger.voucher_no, filters.exclude_voucher_nos, exclude=True)
            )

        # 分录行排除：指纹解析出的当前行 id + 旧日志的行 id。非法 UUID 静默跳过。
        line_ids = [*filters.exclude_line_ids, *filters.exclude_unit_ids]
        if line_ids:
            valid_ids = []
            for raw in line_ids:
                try:
                    valid_ids.append(UUID(str(raw)))
                except (ValueError, AttributeError, TypeError):
                    continue
            if valid_ids:
                stmt = stmt.where(TbLedger.id.notin_(valid_ids))

        from app.services.ledger_scope_filters import apply_scope_filters  # 伴生模块反向依赖本模块
        return apply_scope_filters(stmt, TbLedger.__table__, filters, active_filter)

    @staticmethod
    async def execute_with_stats(
        db: AsyncSession,
        query: Select,
        page: int,
        page_size: int,
        max_total: int = 500,
        *, skip_truncated_rows: bool = False,
    ) -> tuple[list[dict], StatsResult]:
        """执行查询并返回分页数据+统计摘要

        - 分页返回（默认 page_size=50）
        - 统计：总匹配笔数、借贷合计、按凭证类型分类
        - 超过 max_total 时标记 truncated=true
        - 金额使用 Decimal 精度，序列化为字符串

        Args:
            db: 数据库会话
            query: build_ledger_query 返回的 Select 对象
            page: 页码（1-based）
            page_size: 每页条数
            max_total: 最大返回总数（超过时 truncated=True）

        Returns:
            (items, stats) — items 为 dict 列表（金额序列化为字符串），
            stats 为 StatsResult 统计摘要
        """
        # 构建子查询用于聚合计算
        subq = query.subquery()

        # 1. COUNT(*) 获取总匹配数
        total_count = 0

        # 2. 聚合查询：SUM(debit_amount)、SUM(credit_amount)、
        #    SUM(GREATEST(|debit|, |credit|))（全量总体代表金额，同一次往返算出，
        #    供抽凭覆盖率分母/MUS 间隔使用，不受 max_total 截断影响）
        agg_stmt = sa.select(
            subq.c.voucher_type, sa.func.count(),
            sa.func.coalesce(sa.func.sum(subq.c.debit_amount), 0),
            sa.func.coalesce(sa.func.sum(subq.c.credit_amount), 0),
            sa.func.coalesce(
                sa.func.sum(
                    sa.func.greatest(
                        sa.func.abs(sa.func.coalesce(subq.c.debit_amount, 0)),
                        sa.func.abs(sa.func.coalesce(subq.c.credit_amount, 0)),
                    )
                ),
                0,
            ),
        ).select_from(subq)
        debit_total = credit_total = amount_total = Decimal('0')

        # 3. GROUP BY voucher_type 统计各类型笔数
        grouped = await db.execute(agg_stmt.group_by(subq.c.voucher_type))
        by_voucher_type: dict[str, int] = {}
        for kind, count, debit, credit, magnitude in grouped:
            key = kind if kind is not None else '未分类'
            by_voucher_type[key] = by_voucher_type.get(key, 0) + count
            total_count += count
            debit_total += Decimal(str(debit))
            credit_total += Decimal(str(credit))
            amount_total += Decimal(str(magnitude))

        # 4. 判断是否截断
        truncated = total_count > max_total
        # 7. 构建 StatsResult
        stats = StatsResult(
            total_count=total_count, debit_total=debit_total, credit_total=credit_total,
            amount_total=amount_total, by_voucher_type=by_voucher_type, truncated=truncated,
        )
        if not total_count or (truncated and skip_truncated_rows):
            return [], stats

        # 5. 分页查询获取实际数据行
        # 排序：voucher_date, voucher_no 确保稳定分页
        data_query = query.order_by(
            TbLedger.voucher_date,
            TbLedger.voucher_no,
            TbLedger.id,
        )

        if truncated:
            # 超过 max_total 时限制总返回量
            data_query = data_query.limit(max_total)
        else:
            # 正常分页
            offset = (page - 1) * page_size
            data_query = data_query.offset(offset).limit(page_size)

        data_result = await db.execute(data_query)
        rows = data_result.scalars().all()

        # 6. ORM 实例 → dict，Decimal 金额序列化为字符串
        items: list[dict] = [_ledger_row_to_item(row) for row in rows]

        return items, stats

    @staticmethod
    async def record_extraction_log(
        db: AsyncSession,
        log_data: ExtractionLogCreate,
    ) -> dict:
        """记录提取日志到 workpaper_extraction_log

        Args:
            db: 数据库会话
            log_data: 提取日志创建模型

        Returns:
            dict 含 id 和 created_at
        """
        # ── 批次治理（V123 激活）：状态校验 + 幂等键 + 批次号 ──
        status = log_data.status or "filled"
        if status not in SAMPLING_BATCH_STATUSES:
            raise ValueError(f"非法的抽样批次状态：{status}")

        # 幂等键：优先用调用方传入，否则从回填样本身份稳定派生 —— 分录指纹，没有指纹时凭证键
        # （截止测试按整张凭证回填），都没有的旧日志用凭证号
        idem_key = log_data.idempotency_key
        if not idem_key:
            crit = log_data.extraction_criteria if isinstance(log_data.extraction_criteria, dict) else {}
            raw_fps, raw_keys, raw_nos = (
                crit.get("filled_line_fps"), crit.get("filled_voucher_keys"), crit.get("filled_voucher_nos"),
            )
            fps = [str(v) for v in raw_fps if v] if isinstance(raw_fps, list) else []
            keys = [str(v) for v in raw_keys if v] if isinstance(raw_keys, list) else []
            ident = fps or keys
            # 旧日志：与改造前逐字同口径（凭证号列表原样参与派生，不带阶段与口径）
            nos = [str(v) for v in raw_nos] if isinstance(raw_nos, list) and not ident else []
            # 都没有时不设幂等键（key 为 NULL，不参与去重，保持向后兼容）
            if ident or nos:
                idem_key = derive_idempotency_key(
                    log_data.workpaper_id,
                    log_data.extraction_type,
                    log_data.fill_mode,
                    ident or nos,
                    phase=crit.get("phase") if ident else None,
                    population_mode=crit.get("final_population_mode") if ident else None,
                )

        # 幂等去重：同一底稿+幂等键已有未撤销记录 → 直接返回既有（幂等 no-op，不重复落库）
        if idem_key:
            existing = (
                await db.execute(
                    sa.select(WorkpaperExtractionLog)
                    .where(
                        WorkpaperExtractionLog.workpaper_id == log_data.workpaper_id,
                        WorkpaperExtractionLog.idempotency_key == idem_key,
                        WorkpaperExtractionLog.is_undone == sa.false(),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()
            if existing is not None:
                return {
                    "id": str(existing.id),
                    "created_at": existing.created_at.isoformat(),
                    # 🔴 幂等重放也必须回报 batch_id：调用方要用它做批次留痕
                    # （抽样方法学 bar 的「批次号」列）。此前只有首次插入路径返回该键，
                    # 幂等重放时调用方拿不到批次号 → 留痕字段静默为空。
                    "batch_id": str(existing.batch_id) if existing.batch_id else None,
                    "idempotent": True,
                }

        record = WorkpaperExtractionLog(
            project_id=log_data.project_id,
            workpaper_id=log_data.workpaper_id,
            user_id=log_data.user_id,
            extraction_type=log_data.extraction_type,
            extraction_criteria=log_data.extraction_criteria,
            total_matched=log_data.total_matched,
            filled_count=log_data.filled_count,
            fill_mode=log_data.fill_mode,
            before_data=log_data.before_data,
            batch_id=log_data.batch_id or uuid4(),
            idempotency_key=idem_key,
            status=status,
        )
        db.add(record)
        try:
            await db.flush()
        except IntegrityError:
            # 并发竞态：唯一约束命中 → 回滚本次插入，返回既有记录（幂等）
            await db.rollback()
            if idem_key:
                existing = (
                    await db.execute(
                        sa.select(WorkpaperExtractionLog)
                        .where(
                            WorkpaperExtractionLog.workpaper_id == log_data.workpaper_id,
                            WorkpaperExtractionLog.idempotency_key == idem_key,
                            WorkpaperExtractionLog.is_undone == sa.false(),
                        )
                        .limit(1)
                    )
                ).scalar_one_or_none()
                if existing is not None:
                    return {
                        "id": str(existing.id),
                        "created_at": existing.created_at.isoformat(),
                        # 与上方幂等分支同口径：并发竞态回退时同样回报 batch_id
                        "batch_id": str(existing.batch_id) if existing.batch_id else None,
                        "idempotent": True,
                    }
            raise
        return {
            "id": str(record.id),
            "created_at": record.created_at.isoformat(),
            "batch_id": str(record.batch_id) if record.batch_id else None,
        }

    @staticmethod
    async def get_extraction_history(
        db: AsyncSession,
        workpaper_id: UUID,
        extraction_type: str | None = None,
    ) -> list[dict]:
        """获取指定底稿的提取历史（按 created_at DESC）

        不返回 before_data（可能很大），仅返回摘要信息。

        Args:
            db: 数据库会话
            workpaper_id: 底稿 ID
            extraction_type: 可选提取类型过滤（如 "cutoff"）；缺省不过滤，向后兼容。
                截止测试历史应传 "cutoff" 以避免混入其它抽样日志。

        Returns:
            按时间倒序的历史记录列表
        """
        conds = [WorkpaperExtractionLog.workpaper_id == workpaper_id]
        if extraction_type:
            conds.append(WorkpaperExtractionLog.extraction_type == extraction_type)
        stmt = (
            sa.select(WorkpaperExtractionLog)
            .where(*conds)
            .order_by(WorkpaperExtractionLog.created_at.desc())
        )
        result = await db.execute(stmt)
        rows = result.scalars().all()

        return [
            {
                "id": str(row.id),
                "created_at": row.created_at.isoformat(),
                "user_id": str(row.user_id),
                "extraction_type": row.extraction_type,
                "extraction_criteria": row.extraction_criteria,
                "total_matched": row.total_matched,
                "filled_count": row.filled_count,
                "fill_mode": row.fill_mode,
                "is_undone": row.is_undone,
            }
            for row in rows
        ]

    @staticmethod
    async def undo_extraction(
        db: AsyncSession,
        log_id: UUID,
        workpaper_id: UUID,
        extraction_type: str | None = None,
    ) -> dict:
        """撤销指定提取记录，返回 before_data

        仅允许撤销最近一次非撤销记录。

        Args:
            db: 数据库会话
            log_id: 要撤销的日志记录 ID
            workpaper_id: 底稿 ID（安全校验）
            extraction_type: 可选提取类型过滤（如 "cutoff"）；缺省不过滤，向后兼容。
                传入时"最近一次"仅在同类型日志范围内判定，避免跨类型误判最新。

        Returns:
            {"success": True, "before_data": [...]}

        Raises:
            ValueError: 记录不存在 / 无权操作 / 非最新记录
        """
        # 1. 加载记录
        stmt = sa.select(WorkpaperExtractionLog).where(
            WorkpaperExtractionLog.id == log_id
        )
        result = await db.execute(stmt)
        record = result.scalar_one_or_none()

        if record is None:
            raise ValueError("提取记录不存在")

        # 2. 安全校验：workpaper_id 归属
        if record.workpaper_id != workpaper_id:
            raise ValueError("无权操作此记录")

        # 3. 验证是最新非撤销记录（可按 extraction_type 限定范围）
        latest_conds = [
            WorkpaperExtractionLog.workpaper_id == workpaper_id,
            WorkpaperExtractionLog.is_undone == False,  # noqa: E712
        ]
        if extraction_type:
            latest_conds.append(
                WorkpaperExtractionLog.extraction_type == extraction_type
            )
        latest_stmt = (
            sa.select(WorkpaperExtractionLog)
            .where(*latest_conds)
            .order_by(WorkpaperExtractionLog.created_at.desc())
            .limit(1)
        )
        latest_result = await db.execute(latest_stmt)
        latest = latest_result.scalar_one_or_none()

        if latest is None or latest.id != log_id:
            raise ValueError("仅可撤销最近一次操作")

        # 4. 标记撤销（status='undone' 使 V123 部分唯一索引强制"同批次至多撤销一次"）
        record.is_undone = True
        record.status = "undone"
        await db.flush()

        # 5. 返回 before_data（None 视为空列表）
        before_data = record.before_data if record.before_data is not None else []
        return {"success": True, "before_data": before_data}

    # ─── 全量抽样框：两阶段"标识抽样 + 按标识取回"（voucher-sampling-hardening Task 2/3）──

    @staticmethod
    async def select_line_ids(
        db: AsyncSession, query: Select, method: SamplingMethod, params: SamplingParams,
        seed: int | None, count: int, amount: Decimal,
    ) -> tuple[list[str], int]:
        points, used = line_selection_points(method, params, seed, count, amount)
        source = query.subquery()
        order = (source.c.voucher_date, source.c.voucher_no, source.c.id)
        position = sa.func.row_number().over(order_by=order, rows=(None, 0)).label('pos')
        columns = [source.c.id, position]
        if method == 'mus':
            weight = ledger_line_magnitude(source)
            cumulative = sa.func.sum(weight).over(order_by=order, rows=(None, 0))
            columns.extend([weight.label('weight'), cumulative.label('cumulative')])
        frame = sa.select(*columns).order_by(*order).limit(count + 1).subquery().c
        if method == 'random':
            hit = frame.pos.in_(points)
        else:
            thresholds = sa.literal(points, type_=sa.ARRAY(sa.Numeric()))
            hit = (sa.func.width_bucket(frame.cumulative, thresholds)
                   > sa.func.width_bucket(frame.cumulative - frame.weight, thresholds))
            if points and points[0] == 0:
                hit = sa.or_(hit, frame.pos == 1)
        stmt = sa.select(frame.id, frame.pos, hit.label('hit'))
        if method == 'mus':
            stmt = stmt.add_columns(frame.cumulative)
        rows = (await db.execute(stmt.where(sa.or_(hit, frame.pos >= count)).order_by(frame.pos))).all()
        if not rows or rows[-1].pos != count or (method == 'mus' and rows[-1].cumulative != amount):
            raise ValueError('抽样总体已变化，请重新预检')
        selected = {row.pos: str(row.id) for row in rows if row.hit}
        if method == 'random':
            return [selected[pos] for pos in points], used
        return list(selected.values()), used

    @staticmethod
    async def locate_sampling_units(
        db: AsyncSession,
        query: Select,
        unit: str = "ledger_line",
        max_units: int | None = None,
        min_greatest: Optional[Decimal] = None,
    ) -> list[dict]:
        """阶段 A：全量定位——对满足过滤的**全部**总体返回抽样所需最小投影。

        不受 execute_with_stats 的 max_total（完整行内存）限制：仅取标识 + 代表金额，
        使随机 / 系统 / MUS 抽样可覆盖全总体，高值必选可在全量上识别。

        Args:
            db: 会话
            query: build_ledger_query 返回的 Select（含全部过滤 + 安全隔离）
            unit: 'ledger_line'（分录行，unit_id=ledger id）或 'voucher'（整张凭证，unit_id=voucher_no）
            max_units: 可选硬上限（极端超大总体保护）；命中则截断并标记
            min_greatest: 可选 GREATEST 阈值（P2 性能）——仅用于 specific_item（高值全选，
                确定性、无种子）：在 DB 侧过滤 GREATEST(|debit|,|credit|) >= 阈值，避免把
                低于阈值的行全部物化进内存。等价于 canonical specific_item 在合成总体上的
                过滤（合成金额即 DB abs-greatest），非 specific_item 方法禁止传入。

        Returns:
            list[dict]，每项 {unit_id, voucher_no, voucher_date, greatest_amount}；
            voucher 单位下 greatest_amount 为该凭证内各行 GREATEST(|debit|,|credit|) 之和。
        """
        proj = LedgerSamplingService._build_locate_projection(
            query.subquery(), unit, min_greatest
        )
        if max_units is not None:
            proj = proj.limit(max_units)

        result = await db.execute(proj)
        units: list[dict] = []
        for row in result.all():
            if unit == "voucher":  # unit_id = 凭证键串（同号别日、同日同号别凭证字是不同单位）
                vk = VoucherKey.of(
                    year=row.year, company_code=row.company_code, voucher_date=row.voucher_date,
                    voucher_type=row.voucher_type, voucher_no=row.voucher_no,
                )
                unit_id = vk.to_str()
            else:
                unit_id = str(row.unit_id)
            units.append(
                {
                    "unit_id": unit_id,
                    "voucher_no": row.voucher_no,
                    "voucher_date": (
                        row.voucher_date.isoformat() if row.voucher_date else None
                    ),
                    "greatest_amount": (
                        Decimal(str(row.greatest_amount))
                        if row.greatest_amount is not None
                        else Decimal("0")
                    ),
                }
            )
        return units

    @staticmethod
    def _build_locate_projection(
        subq, unit: str, min_greatest: Optional[Decimal] = None
    ) -> Select:
        """构建阶段 A 最小投影 Select（不执行）——供 locate_sampling_units 与单测复用。

        - ledger_line：select id/voucher_no/voucher_date/greatest_line，按日期+凭证号排序。
        - voucher：按凭证键（年度、主体、日期、凭证字、号）分组，金额=Σ行 GREATEST；
          unit_id 由 locate_sampling_units 拼成凭证键串。
        - min_greatest（P2，仅 specific_item）：ledger_line 用 WHERE、voucher 用 HAVING
          在 DB 侧过滤 GREATEST >= 阈值。
        """
        greatest_line = sa.func.greatest(
            sa.func.abs(sa.func.coalesce(subq.c.debit_amount, 0)),
            sa.func.abs(sa.func.coalesce(subq.c.credit_amount, 0)),
        )
        if unit == "voucher":
            voucher_greatest = sa.func.coalesce(sa.func.sum(greatest_line), 0)
            company, vdate, vtype, vno = voucher_key_sql(subq)
            stmt = (
                sa.select(
                    subq.c.year.label("year"),
                    company.label("company_code"),
                    vdate.label("voucher_date"),
                    vtype.label("voucher_type"),
                    vno.label("voucher_no"),
                    voucher_greatest.label("greatest_amount"),
                )
                .select_from(subq)
                .group_by(subq.c.year, company, vdate, vtype, vno)
                .order_by(vdate, vno, vtype, company)
            )
            if min_greatest is not None:
                stmt = stmt.having(voucher_greatest >= min_greatest)
            return stmt
        stmt = (
            sa.select(
                subq.c.id.label("unit_id"),
                subq.c.voucher_no.label("voucher_no"),
                subq.c.voucher_date.label("voucher_date"),
                greatest_line.label("greatest_amount"),
            )
            .select_from(subq)
            .order_by(subq.c.voucher_date, subq.c.voucher_no, subq.c.id)
        )
        if min_greatest is not None:
            stmt = stmt.where(greatest_line >= min_greatest)
        return stmt

    @staticmethod
    async def fetch_by_unit_ids(
        db: AsyncSession,
        query: Select,
        unit: str,
        unit_ids: list[str],
    ) -> list[dict]:
        """阶段 B：按阶段 A 命中的抽样单位标识取回完整样本行（与 execute_with_stats item 同结构）。

        - ledger_line：按 TbLedger.id ∈ unit_ids 取回（每单位一行）。
        - voucher：unit_ids 是凭证键串，按凭证键在过滤范围内取回该凭证全部分录行。

        保持过滤范围（复用传入 query 的 WHERE），不越过原过滤取数。
        """
        if not unit_ids:
            return []

        subq = query.subquery()
        base = sa.select(TbLedger).select_from(
            TbLedger.__table__.join(
                subq, TbLedger.id == subq.c.id
            )
        )
        # 上述 join 等价于"在过滤结果内"，再按单位键过滤
        if unit == "voucher":
            keys = parse_voucher_keys(unit_ids)
            if not keys:
                return []
            stmt = base.where(voucher_keys_in(TbLedger.__table__, keys)).order_by(
                TbLedger.voucher_date, TbLedger.voucher_no, TbLedger.voucher_type,
                TbLedger.entry_seq, TbLedger.id,
            )
        else:
            # 分录行：unit_id 是 ledger id（字符串）→ 直接按 id 过滤
            stmt = base.where(
                sa.cast(TbLedger.id, sa.String).in_([str(u) for u in unit_ids])
            ).order_by(TbLedger.voucher_date, TbLedger.voucher_no, TbLedger.id)

        result = await db.execute(stmt)
        rows = result.scalars().all()
        return [_ledger_row_to_item(row) for row in rows]
