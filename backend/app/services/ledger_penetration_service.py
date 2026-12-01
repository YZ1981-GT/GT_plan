"""穿透查询服务 — 高性能四表联查

核心优化：
1. CTE 一次性查询多层级数据，减少 DB 往返
2. Redis 缓存（TTL=5min），数据变更时主动失效
3. 游标分页（keyset pagination）替代 OFFSET，大数据量不退化
4. 只返回必要字段，减少网络传输

联查链路：
  科目余额表 → 序时账（按科目） → 凭证分录（按凭证号）
  科目余额表 → 辅助余额（按科目） → 辅助明细（按维度）

Validates: Requirements 15.1-15.4
"""

from __future__ import annotations

import hashlib
import json
from datetime import date, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.audit_platform_models import (
    TbAuxBalance,
    TbAuxLedger,
    TbBalance,
    TbLedger,
)
from app.services.dataset_query import get_active_filter
from app.services.voucher_identity import (
    annotate_lines,
    company_code_condition,
    single_voucher_lines,
    voucher_type_condition,
)
from app.services.voucher_pairing import annotate_pairing


def _stable_ledger_order(tbl) -> tuple:
    """序时账分页稳定排序：同凭证多行须用 id 打破并列，否则 OFFSET 分页会漏/重行。"""
    return (tbl.c.voucher_date, tbl.c.voucher_no, tbl.c.id)


_SYSTEM_KEY_PREFIX = "_"  # 系统标记统一 _ 前缀


def _attach_extra_fields(rows: list[dict]) -> list[dict]:
    """将每行 dict 的 raw_extra 展开为 extra_fields（过滤 _ 前缀系统标记），
    并移除原始 raw_extra 键。就地修改并返回同一列表。

    - raw_extra 为 None / 空 / 非 dict / 仅含 _ 前缀键 → extra_fields = {}
    - 业务键值原样保留、保持 dict 迭代顺序（Python3.7+ 插入序 = 导入列序）
    """
    for row in rows:
        raw = row.pop("raw_extra", None)
        if isinstance(raw, dict):
            row["extra_fields"] = {
                k: v for k, v in raw.items() if not k.startswith(_SYSTEM_KEY_PREFIX)
            }
        else:
            row["extra_fields"] = {}
    return rows


class DecimalEncoder(json.JSONEncoder):
    """JSON encoder that handles Decimal and date types."""
    def default(self, o: Any) -> Any:
        if isinstance(o, Decimal):
            return float(o)
        if hasattr(o, 'isoformat'):
            return o.isoformat()
        return super().default(o)


def _get_parent_code(code: str) -> str | None:
    """获取科目的父编码。

    点号分隔：1002.001 → 1002
    纯数字：4位为一级无父，6位→前4位，8位→前6位
    """
    if not code:
        return None
    if "." in code:
        last_dot = code.rfind(".")
        return code[:last_dot] if last_dot > 0 else None
    if len(code) > 6:
        return code[:6]
    if len(code) > 4:
        return code[:4]
    return None


def _is_child_of(child_code: str, parent_code: str) -> bool:
    """判断 child_code 是否是 parent_code 的直接或间接子级"""
    if not child_code or not parent_code:
        return False
    if child_code == parent_code:
        return False
    if "." in parent_code or "." in child_code:
        return child_code.startswith(parent_code + ".")
    return child_code.startswith(parent_code) and len(child_code) > len(parent_code)


def _get_level(code: str) -> int:
    """推断科目级次"""
    if "." in code:
        return len(code.split("."))
    if len(code) <= 4:
        return 1
    if len(code) <= 6:
        return 2
    return 3


def _parse_cursor_date(value: str) -> date | str:
    """把游标中的日期串解析成 Python date 对象。

    游标 WHERE 比较 voucher_date(date 列) 时，必须绑定 date 对象——
    不能用 SQL CAST(literal AS Date)：
    - PG 下 `date > 'str'` 报 "operator does not exist: date > character varying"；
    - SQLite 下 CAST('2025-01-05' AS DATE) 走 NUMERIC affinity 变成 2025，
      text>numeric 恒真 → 游标失效（每页都从头返回，死循环）。
    绑定 Python date 对象后 SQLAlchemy 按各方言正确序列化，两边都对。
    解析失败则原样返回字符串（调用方 try/except 兜底）。
    """
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(value, fmt).date()
        except ValueError:
            continue
    return value


class LedgerPenetrationService:
    """穿透查询服务"""

    def __init__(self, db: AsyncSession, redis: Any = None, cache_manager: Any = None):
        self.db = db
        self.redis = redis
        self._cache = cache_manager  # CacheManager instance (preferred)
        # TODO F41: 渐进迁移——未来 __init__ 应接收 current_user_id 参数，
        # 传递给 get_active_filter 做项目权限校验。当前所有调用保持
        # current_user_id=None（由路由层 require_project_access 保障权限）。

    # ------------------------------------------------------------------
    # 核心穿透查询（无缓存版）
    # ------------------------------------------------------------------

    async def get_balance_summary(
        self, project_id: UUID, year: int,
        account_code: str | None = None,
    ) -> list[dict]:
        """第一层：科目余额汇总（自动补齐缺失的父级汇总行）"""
        tbl = TbBalance.__table__
        active_filter = await get_active_filter(self.db, tbl, project_id, year)
        stmt = (
            sa.select(
                tbl.c.account_code,
                tbl.c.account_name,
                tbl.c.level,
                tbl.c.opening_balance,
                tbl.c.debit_amount,
                tbl.c.credit_amount,
                tbl.c.closing_balance,
                tbl.c.opening_direction,
                tbl.c.closing_direction,
            )
            .where(active_filter)
            .order_by(tbl.c.account_code)
        )
        if account_code:
            stmt = stmt.where(tbl.c.account_code == account_code)

        result = await self.db.execute(stmt)
        rows = [dict(r._mapping) for r in result.fetchall()]

        # 自动补齐缺失的父级汇总行
        return self._fill_parent_levels(rows)

    @staticmethod
    def _fill_parent_levels(rows: list[dict]) -> list[dict]:
        """补齐缺失的父级科目汇总行。

        规则：
        - 点号分隔：1002.001 的父级是 1002
        - 纯数字：4位为一级，6位为二级（前4位是父），8位为三级（前6位是父）
        - 父级行的金额 = 所有直接子级金额之和
        """
        if not rows:
            return rows

        existing_codes = {r["account_code"] for r in rows}
        code_to_row: dict[str, dict] = {r["account_code"]: r for r in rows}

        # 收集所有需要补齐的父级编码
        parents_needed: dict[str, set] = {}  # parent_code → set of child_codes

        for row in rows:
            code = row["account_code"]
            parent = _get_parent_code(code)
            while parent and parent not in existing_codes:
                if parent not in parents_needed:
                    parents_needed[parent] = set()
                parents_needed[parent].add(code)
                existing_codes.add(parent)  # 避免重复处理
                code = parent
                parent = _get_parent_code(code)

        if not parents_needed:
            return rows

        # 为每个缺失的父级生成汇总行
        from decimal import Decimal

        def _sum_children(parent_code: str) -> dict:
            """递归汇总所有以 parent_code 为前缀的子级金额"""
            opening = Decimal(0)
            debit = Decimal(0)
            credit = Decimal(0)
            closing = Decimal(0)

            for r in rows:
                child_code = r["account_code"]
                if _is_child_of(child_code, parent_code):
                    opening += Decimal(str(r.get("opening_balance") or 0))
                    debit += Decimal(str(r.get("debit_amount") or 0))
                    credit += Decimal(str(r.get("credit_amount") or 0))
                    closing += Decimal(str(r.get("closing_balance") or 0))

            # 推断科目名称：取第一个子级名称的公共前缀部分
            child_names = [
                r.get("account_name", "")
                for r in rows
                if _is_child_of(r["account_code"], parent_code)
            ]
            name = child_names[0].split("_")[0] if child_names else parent_code

            # 方向：取第一个有方向的子级（同一父级下子科目方向一致）
            child_rows = [r for r in rows if _is_child_of(r["account_code"], parent_code)]
            open_dir = next((r.get("opening_direction") for r in child_rows if r.get("opening_direction")), None)
            close_dir = next((r.get("closing_direction") for r in child_rows if r.get("closing_direction")), None)

            level = _get_level(parent_code)
            return {
                "account_code": parent_code,
                "account_name": name,
                "level": level,
                "opening_balance": float(opening) if opening else None,
                "debit_amount": float(debit) if debit else None,
                "credit_amount": float(credit) if credit else None,
                "closing_balance": float(closing) if closing else None,
                "opening_direction": open_dir,
                "closing_direction": close_dir,
                "_is_synthetic": True,  # 标记为合成行
            }

        for parent_code in parents_needed:
            code_to_row[parent_code] = _sum_children(parent_code)

        # 合并并按科目编码排序
        all_rows = list(code_to_row.values())
        all_rows.sort(key=lambda r: r["account_code"])
        return all_rows

    async def get_account_opening_balance(
        self, project_id: UUID, year: int, account_code: str,
    ) -> Decimal:
        """获取科目期初余额（用于序时账 running_balance 计算）。

        前缀查询时（如 1122*），汇总所有匹配科目的期初余额。
        """
        tbl = TbBalance.__table__
        if account_code.endswith('*'):
            prefix = account_code[:-1]
            code_filter = tbl.c.account_code.like(prefix + '%')
        else:
            code_filter = (tbl.c.account_code == account_code)

        active_filter = await get_active_filter(self.db, tbl, project_id, year)
        stmt = sa.select(sa.func.coalesce(sa.func.sum(tbl.c.opening_balance), 0)).where(
            active_filter,
            code_filter,
        )
        result = await self.db.execute(stmt)
        return result.scalar() or Decimal(0)

    async def get_all_ledger_entries(
        self, project_id: UUID, year: int,
        date_from: str | None = None, date_to: str | None = None,
        page: int = 1, page_size: int = 2000,
    ) -> dict:
        """全量序时账分录（不限科目）— 供 C24 会计分录细节测试

        返回 {items, total, page, page_size}。不筛科目，返回全年全部分录。
        优化：page > 1 时跳过 COUNT 查询（前端使用首页返回的 total）。
        """
        tbl = TbLedger.__table__
        active_filter = await get_active_filter(self.db, tbl, project_id, year)
        base = (
            sa.select(
                tbl.c.id, tbl.c.voucher_date, tbl.c.voucher_no,
                tbl.c.account_code, tbl.c.account_name,
                tbl.c.debit_amount, tbl.c.credit_amount,
                tbl.c.summary, tbl.c.preparer,
                tbl.c.raw_extra,
            )
            .where(active_filter)
        )
        if date_from:
            base = base.where(tbl.c.voucher_date >= date_from)
        if date_to:
            base = base.where(tbl.c.voucher_date <= date_to)

        # 总数 — 仅首页查询（后续页前端已缓存 total，跳过避免重复 COUNT）
        total = 0
        if page <= 1:
            count_stmt = sa.select(sa.func.count()).select_from(base.subquery())
            total = (await self.db.execute(count_stmt)).scalar() or 0

        # 分页
        offset = (page - 1) * page_size
        data_stmt = (
            base.order_by(*_stable_ledger_order(tbl))
            .offset(offset).limit(page_size)
        )
        result = await self.db.execute(data_stmt)
        items = [dict(r._mapping) for r in result.fetchall()]
        items = _attach_extra_fields(items)

        return {"items": items, "total": total, "page": page, "page_size": page_size}

    async def get_ledger_entries(
        self, project_id: UUID, year: int, account_code: str,
        date_from: str | None = None, date_to: str | None = None,
        page: int = 1, page_size: int = 100,
    ) -> dict:
        """第二层：序时账明细（按科目穿透）

        account_code 支持前缀匹配：传 "1002*" 查询所有 1002 开头的末级科目明细
        """
        tbl = TbLedger.__table__

        # 判断是否前缀查询
        if account_code.endswith('*'):
            prefix = account_code[:-1]
            code_filter = tbl.c.account_code.like(prefix + '%')
        else:
            code_filter = (tbl.c.account_code == account_code)

        active_filter = await get_active_filter(self.db, tbl, project_id, year)
        base = (
            sa.select(
                tbl.c.id, tbl.c.voucher_date, tbl.c.voucher_no,
                tbl.c.account_code, tbl.c.account_name,
                tbl.c.debit_amount, tbl.c.credit_amount,
                tbl.c.counterpart_account, tbl.c.summary, tbl.c.voucher_type, tbl.c.company_code,
                tbl.c.raw_extra,
            )
            .where(active_filter, code_filter)
        )
        if date_from:
            base = base.where(tbl.c.voucher_date >= date_from)
        if date_to:
            base = base.where(tbl.c.voucher_date <= date_to)

        # 总数
        count_stmt = sa.select(sa.func.count()).select_from(base.subquery())
        total = (await self.db.execute(count_stmt)).scalar() or 0

        # 分页
        offset = (page - 1) * page_size
        data_stmt = (
            base.order_by(*_stable_ledger_order(tbl))
            .offset(offset).limit(page_size)
        )
        result = await self.db.execute(data_stmt)
        items = [dict(r._mapping) for r in result.fetchall()]
        items = _attach_extra_fields(items)

        return {"items": items, "total": total, "page": page, "page_size": page_size}

    async def get_voucher_entries(
        self, project_id: UUID, year: int, voucher_no: str,
        *,
        month: int | None = None,
        voucher_date: str | None = None,
        voucher_type: str | None = None,
        company_code: str | None = None,
    ) -> list[dict]:
        """第三层：一张凭证的分录明细（按凭证键穿透：主体 + 日期 + 凭证字 + 号）。

        🔴 凭证号单独不唯一（单号最多对应 83 个日期），同日同号也不唯一：四川物流、宜宾临港、
        辽宁卫生分别有 167 / 118 / 1,247 组同日同号混了 2~5 种凭证字（2025-01-07 的 FY-0003
        与 ZZ-0003）。「(日期, 号) 借贷 100% 平衡」证明不了唯一 —— 两张各自平衡的凭证并在
        一起照样平衡。命中多张凭证时抛 VoucherKeyAmbiguous（409 + 候选），不合并分录。
        每行带 voucher_key / side / line_fp / pairing（多借多贷精确配对，voucher_pairing）。

        Args:
            month: 月份过滤（1~12），只在不给日期时用。
            voucher_date: 凭证日期（YYYY-MM-DD）。
            voucher_type: 凭证字；空串 = 凭证字为空的那张，None = 不限。
            company_code: 主体编码；None / 空串 = 不限（一套账两个主体同日同号时命中两张，409 + 候选）。
        """
        tbl = TbLedger.__table__
        active_filter = await get_active_filter(self.db, tbl, project_id, year)
        conditions = [active_filter, tbl.c.voucher_no == voucher_no]
        if voucher_date:
            # 🔴 asyncpg 不做隐式 str→date cast，必须转为 date 对象
            from datetime import date as _date
            parsed = _date.fromisoformat(str(voucher_date)[:10]) if isinstance(voucher_date, str) else voucher_date
            conditions.append(tbl.c.voucher_date == parsed)
        elif month is not None:
            conditions.append(sa.extract("month", tbl.c.voucher_date) == month)
        if voucher_type is not None:
            conditions.append(voucher_type_condition(tbl, voucher_type))
        company_cond = company_code_condition(tbl, company_code)
        if company_cond is not None:
            conditions.append(company_cond)
        stmt = (
            sa.select(
                tbl.c.id, tbl.c.year, tbl.c.company_code, tbl.c.voucher_date,
                tbl.c.voucher_type, tbl.c.voucher_no,
                tbl.c.account_code, tbl.c.account_name,
                tbl.c.debit_amount, tbl.c.credit_amount,
                tbl.c.summary,
                tbl.c.raw_extra,
            )
            .where(*conditions)
            .order_by(tbl.c.account_code, tbl.c.id)
        )
        result = await self.db.execute(stmt)
        rows = single_voucher_lines([dict(r._mapping) for r in result.fetchall()], year=year)
        return _attach_extra_fields(annotate_pairing(annotate_lines(rows, year=year)))

    async def get_all_aux_balance(
        self, project_id: UUID, year: int,
    ) -> list[dict]:
        """全量辅助余额（所有科目，含原始维度组合字符串）"""
        tbl = TbAuxBalance.__table__
        active_filter = await get_active_filter(self.db, tbl, project_id, year)
        stmt = (
            sa.select(
                tbl.c.account_code, tbl.c.account_name,
                tbl.c.aux_type, tbl.c.aux_code, tbl.c.aux_name,
                tbl.c.opening_balance, tbl.c.debit_amount,
                tbl.c.credit_amount, tbl.c.closing_balance,
                tbl.c.aux_dimensions_raw,
            )
            .where(active_filter)
            .order_by(tbl.c.account_code, tbl.c.aux_type, tbl.c.aux_code)
        )
        result = await self.db.execute(stmt)
        return [dict(r._mapping) for r in result.fetchall()]

    async def get_aux_balance(
        self, project_id: UUID, year: int, account_code: str,
        aux_type: str | None = None,
    ) -> list[dict]:
        """辅助余额（按科目穿透到辅助维度）

        🔴 一级科目码按**前缀**匹配（`1123` → `1123.01` / `1123.03` …），
        含点号的子科目码按精确等值。

        依据（三方一致，本方法此前是唯一的例外）：
        - `four_table/aux_aggregation.py` 铁律 3 —— 「账套里科目通常落在子科目，
          故用前缀匹配而非精确等值」
        - 同族端点 `GET /ledger/aux-balance-detail` 早已是这个判据（逐字同款表达式）
        - 全库实测（2026-08-04）：`tb_aux_balance` 落在子科目的 **810,884 行**，
          落在精确四位码的仅 **1,507 行** → 精确等值漏掉 99.8% 的数据

        修复前的实证后果：`1123`/`2202`/`1503`/`1519`/`2101` 等一级码在多数项目
        **一条都查不到**（该项目 1123 只有 `1123.01`/`1123.03`），四个前端消费方
        （F0-5/F0-6 替代程序 aux 精确余额 + G8/G9/G10 辅助核算取数）全部静默取空。
        """
        tbl = TbAuxBalance.__table__
        active_filter = await get_active_filter(self.db, tbl, project_id, year)
        code_predicate = (
            tbl.c.account_code == account_code
            if "." in account_code
            else tbl.c.account_code.like(account_code + "%")
        )
        stmt = (
            sa.select(
                tbl.c.aux_type, tbl.c.aux_code, tbl.c.aux_name,
                tbl.c.opening_balance, tbl.c.debit_amount,
                tbl.c.credit_amount, tbl.c.closing_balance,
                tbl.c.account_code,
            )
            .where(active_filter, code_predicate)
            .order_by(tbl.c.aux_type, tbl.c.aux_code)
        )
        if aux_type:
            stmt = stmt.where(tbl.c.aux_type == aux_type)

        result = await self.db.execute(stmt)
        return [dict(r._mapping) for r in result.fetchall()]

    async def get_aux_ledger_entries(
        self, project_id: UUID, year: int, account_code: str,
        aux_type: str | None = None, aux_code: str | None = None,
        page: int = 1, page_size: int = 100,
    ) -> dict:
        """辅助明细账（按辅助维度穿透）"""
        tbl = TbAuxLedger.__table__
        active_filter = await get_active_filter(self.db, tbl, project_id, year)
        base = (
            sa.select(
                tbl.c.id, tbl.c.voucher_date, tbl.c.voucher_no,
                tbl.c.account_code, tbl.c.aux_type, tbl.c.aux_code,
                tbl.c.aux_name, tbl.c.debit_amount, tbl.c.credit_amount,
                tbl.c.summary, tbl.c.voucher_type, tbl.c.company_code,
                tbl.c.raw_extra,
            )
            .where(active_filter, tbl.c.account_code == account_code)
        )
        if aux_type:
            base = base.where(tbl.c.aux_type == aux_type)
        if aux_code:
            base = base.where(tbl.c.aux_code == aux_code)

        count_stmt = sa.select(sa.func.count()).select_from(base.subquery())
        total = (await self.db.execute(count_stmt)).scalar() or 0

        offset = (page - 1) * page_size
        data_stmt = (
            base.order_by(*_stable_ledger_order(tbl))
            .offset(offset).limit(page_size)
        )
        result = await self.db.execute(data_stmt)
        items = [dict(r._mapping) for r in result.fetchall()]
        items = _attach_extra_fields(items)

        return {"items": items, "total": total, "page": page, "page_size": page_size}

    # ------------------------------------------------------------------
    # S6-8: 三元组穿透（account_code + aux_type + aux_code 精确定位）
    # ------------------------------------------------------------------

    async def get_aux_by_triplet(
        self,
        project_id: UUID,
        year: int,
        account_code: str,
        aux_type: str,
        aux_code: str | None = None,
        *,
        page: int = 1,
        page_size: int = 100,
    ) -> dict:
        """三元组精确穿透：同时返回辅助余额 + 辅助明细账。

        解决"税率"等维度类型跨科目重名场景：用户点科目 6001.14.02 下的
        "客户:041108,重庆医药..." 时，能用 (6001.14.02, 客户, 041108)
        精确定位，不受"税率"等重名维度干扰。

        Returns:
            {
                "account": {account_code, account_name},
                "aux": {aux_type, aux_code, aux_name},
                "balance": {opening_balance, debit_amount, credit_amount, closing_balance},
                "ledger": {items: [...], total, page, page_size}
            }
        """
        bal_tbl = TbAuxBalance.__table__
        led_tbl = TbAuxLedger.__table__

        bal_filter = await get_active_filter(self.db, bal_tbl, project_id, year)
        led_filter = await get_active_filter(self.db, led_tbl, project_id, year)

        # 1. 辅助余额（唯一行）
        bal_stmt = (
            sa.select(
                bal_tbl.c.account_code, bal_tbl.c.account_name,
                bal_tbl.c.aux_type, bal_tbl.c.aux_code, bal_tbl.c.aux_name,
                bal_tbl.c.opening_balance, bal_tbl.c.debit_amount,
                bal_tbl.c.credit_amount, bal_tbl.c.closing_balance,
            )
            .where(
                bal_filter,
                bal_tbl.c.account_code == account_code,
                bal_tbl.c.aux_type == aux_type,
            )
        )
        if aux_code is not None:
            bal_stmt = bal_stmt.where(bal_tbl.c.aux_code == aux_code)
        bal_result = await self.db.execute(bal_stmt)
        bal_rows = [dict(r._mapping) for r in bal_result.fetchall()]

        # 2. 辅助明细账分页
        led_base = (
            sa.select(
                led_tbl.c.id, led_tbl.c.voucher_date, led_tbl.c.voucher_no,
                led_tbl.c.account_code, led_tbl.c.account_name,
                led_tbl.c.aux_type, led_tbl.c.aux_code, led_tbl.c.aux_name,
                led_tbl.c.debit_amount, led_tbl.c.credit_amount,
                led_tbl.c.summary, led_tbl.c.aux_dimensions_raw,
            )
            .where(
                led_filter,
                led_tbl.c.account_code == account_code,
                led_tbl.c.aux_type == aux_type,
            )
        )
        if aux_code is not None:
            led_base = led_base.where(led_tbl.c.aux_code == aux_code)

        count_stmt = sa.select(sa.func.count()).select_from(led_base.subquery())
        total = (await self.db.execute(count_stmt)).scalar() or 0

        offset = (page - 1) * page_size
        data_stmt = (
            led_base.order_by(*_stable_ledger_order(led_tbl))
            .offset(offset).limit(page_size)
        )
        led_result = await self.db.execute(data_stmt)
        led_items = [dict(r._mapping) for r in led_result.fetchall()]

        # 聚合返回结构
        account_info = (
            {"account_code": bal_rows[0]["account_code"],
             "account_name": bal_rows[0]["account_name"]}
            if bal_rows else
            {"account_code": account_code, "account_name": None}
        )
        aux_info = {"aux_type": aux_type, "aux_code": aux_code, "aux_name": None}
        balance_data = {}
        if bal_rows:
            # 多条余额行（不同 aux_code）求和
            from decimal import Decimal

            def _sum(field: str) -> Decimal:
                return sum((Decimal(str(r[field] or 0)) for r in bal_rows), Decimal(0))

            balance_data = {
                "opening_balance": _sum("opening_balance"),
                "debit_amount": _sum("debit_amount"),
                "credit_amount": _sum("credit_amount"),
                "closing_balance": _sum("closing_balance"),
                "aux_code_count": len({r["aux_code"] for r in bal_rows}),
            }
            if len(bal_rows) == 1:
                aux_info["aux_name"] = bal_rows[0]["aux_name"]

        return {
            "account": account_info,
            "aux": aux_info,
            "balance": balance_data,
            "ledger": {
                "items": led_items,
                "total": total,
                "page": page,
                "page_size": page_size,
            },
        }

    # ------------------------------------------------------------------
    # 游标分页（keyset pagination）
    # ------------------------------------------------------------------

    async def get_ledger_entries_cursor(
        self, project_id: UUID, year: int, account_code: str,
        cursor: str | None = None, limit: int = 100,
        date_from: str | None = None, date_to: str | None = None,
    ) -> dict:
        """序时账游标分页 — 基于 (voucher_date, id) 的 keyset pagination。

        比 OFFSET 分页在大数据量（10万+行）下性能稳定，不随页码增大退化。
        返回 running_balance（累计余额）和 total（总行数）。
        """
        tbl = TbLedger.__table__

        # 判断是否前缀查询
        if account_code.endswith('*'):
            prefix = account_code[:-1]
            code_filter = tbl.c.account_code.like(prefix + '%')
        else:
            code_filter = (tbl.c.account_code == account_code)

        where_clauses = [
            await get_active_filter(self.db, tbl, project_id, year),
            code_filter,
        ]
        if date_from:
            where_clauses.append(tbl.c.voucher_date >= date_from)
        if date_to:
            where_clauses.append(tbl.c.voucher_date <= date_to)

        # 首次请求时查总数（后续翻页不重复查）
        total = None
        if cursor is None:
            count_base = sa.select(sa.func.count()).select_from(
                sa.select(tbl.c.id).where(*where_clauses).subquery()
            )
            total = (await self.db.execute(count_base)).scalar() or 0

        opening = await self.get_account_opening_balance(project_id, year, account_code)
        opening_val = float(opening)

        order_date = tbl.c.voucher_date
        order_id_str = sa.cast(tbl.c.id, sa.String)
        running_balance_expr = (
            sa.literal(opening_val)
            + sa.func.coalesce(
                sa.func.sum(sa.func.coalesce(tbl.c.debit_amount, 0)).over(
                    order_by=(order_date, order_id_str),
                ),
                0,
            )
            - sa.func.coalesce(
                sa.func.sum(sa.func.coalesce(tbl.c.credit_amount, 0)).over(
                    order_by=(order_date, order_id_str),
                ),
                0,
            )
        ).label("running_balance")

        ledger_sq = (
            sa.select(
                tbl.c.id, tbl.c.voucher_date, tbl.c.voucher_no,
                tbl.c.account_code, tbl.c.account_name,
                tbl.c.debit_amount, tbl.c.credit_amount,
                tbl.c.counterpart_account, tbl.c.summary,
                tbl.c.accounting_period, tbl.c.voucher_type, tbl.c.company_code,  # 主体：行上凭证键（已挂标识）
                tbl.c.raw_extra,  # passthrough 列，不参与 window/游标排序
                running_balance_expr,
            )
            .where(*where_clauses)
            .order_by(order_date, order_id_str)
            .subquery("ledger_with_rb")
        )

        # 解析游标: "date|id" 格式（在含 running_balance 的子查询上过滤）
        outer_clauses: list = []
        if cursor:
            try:
                parts = cursor.split("|", 1)
                cursor_date = parts[0]
                cursor_id = parts[1] if len(parts) > 1 else ""
                cursor_date_val = _parse_cursor_date(cursor_date)
                outer_clauses.append(
                    sa.or_(
                        ledger_sq.c.voucher_date > cursor_date_val,
                        sa.and_(
                            ledger_sq.c.voucher_date == cursor_date_val,
                            sa.cast(ledger_sq.c.id, sa.String) > cursor_id,
                        ),
                    )
                )
            except (ValueError, IndexError):
                pass

        stmt = (
            sa.select(ledger_sq)
            .where(*outer_clauses)
            .order_by(ledger_sq.c.voucher_date, sa.cast(ledger_sq.c.id, sa.String))
            .limit(limit + 1)
        )

        result = await self.db.execute(stmt)
        rows = [dict(r._mapping) for r in result.fetchall()]

        has_more = len(rows) > limit
        items = rows[:limit]

        next_cursor = None
        if has_more and items:
            last = items[-1]
            vd = last.get("voucher_date")
            vd_str = vd.isoformat() if hasattr(vd, "isoformat") else str(vd)
            next_cursor = f"{vd_str}|{last['id']}"

        items = _attach_extra_fields(items)

        resp = {"items": items, "next_cursor": next_cursor, "has_more": has_more, "limit": limit}
        if total is not None:
            resp["total"] = total
        return resp

    async def get_aux_ledger_entries_cursor(
        self, project_id: UUID, year: int, account_code: str,
        cursor: str | None = None, limit: int = 100,
        aux_type: str | None = None, aux_code: str | None = None,
    ) -> dict:
        """辅助明细账游标分页"""
        tbl = TbAuxLedger.__table__

        where_clauses = [
            await get_active_filter(self.db, tbl, project_id, year),
            tbl.c.account_code == account_code,
        ]
        if aux_type:
            where_clauses.append(tbl.c.aux_type == aux_type)
        if aux_code:
            where_clauses.append(tbl.c.aux_code == aux_code)

        if cursor:
            try:
                parts = cursor.split("|", 1)
                cursor_date = parts[0]
                cursor_id = parts[1] if len(parts) > 1 else ""
                # voucher_date 是 date 列：绑定 Python date 对象（同主序时账游标）。
                cursor_date_val = _parse_cursor_date(cursor_date)
                where_clauses.append(
                    sa.or_(
                        tbl.c.voucher_date > cursor_date_val,
                        sa.and_(
                            tbl.c.voucher_date == cursor_date_val,
                            sa.cast(tbl.c.id, sa.String) > cursor_id,
                        ),
                    )
                )
            except (ValueError, IndexError):
                pass

        # 首次请求时查总数（后续翻页不重复查）—— 与主序时账游标同口径；原先这里没有 total。
        total = None
        if cursor is None:
            total = (await self.db.execute(
                sa.select(sa.func.count()).select_from(
                    sa.select(tbl.c.id).where(*where_clauses).subquery())
            )).scalar() or 0

        stmt = (
            sa.select(
                tbl.c.id, tbl.c.voucher_date, tbl.c.voucher_no,
                tbl.c.account_code, tbl.c.aux_type, tbl.c.aux_code,
                tbl.c.aux_name, tbl.c.debit_amount, tbl.c.credit_amount,
                tbl.c.summary, tbl.c.voucher_type, tbl.c.company_code,  # 凭证字 / 主体：行上凭证键
                tbl.c.raw_extra,
            )
            .where(*where_clauses)
            # 同主序时账游标：ORDER BY 与 tiebreaker 用同一 cast(id, String) 表达式。
            .order_by(tbl.c.voucher_date, sa.cast(tbl.c.id, sa.String))
            .limit(limit + 1)
        )

        result = await self.db.execute(stmt)
        rows = [dict(r._mapping) for r in result.fetchall()]

        has_more = len(rows) > limit
        items = rows[:limit]

        next_cursor = None
        if has_more and items:
            last = items[-1]
            vd = last.get("voucher_date")
            vd_str = vd.isoformat() if hasattr(vd, "isoformat") else str(vd)
            next_cursor = f"{vd_str}|{last['id']}"

        items = _attach_extra_fields(items)

        resp = {"items": items, "next_cursor": next_cursor, "has_more": has_more, "limit": limit}
        if total is not None:
            resp["total"] = total
        return resp

    # ------------------------------------------------------------------
    # 一次性穿透（CTE 多层级）
    # ------------------------------------------------------------------

    async def penetrate(
        self, project_id: UUID, year: int,
        account_code: str | None = None,
        drill_level: str = "all",
        date_from: str | None = None,
        date_to: str | None = None,
        page: int = 1, page_size: int = 100,
    ) -> dict:
        """统一穿透查询入口

        drill_level: total / ledger / voucher / aux / all
        """
        result: dict[str, Any] = {}

        if drill_level in ("total", "all"):
            result["total"] = await self.get_balance_summary(
                project_id, year, account_code
            )

        if drill_level in ("ledger", "all") and account_code:
            result["ledger"] = await self.get_ledger_entries(
                project_id, year, account_code,
                date_from=date_from, date_to=date_to,
                page=page, page_size=page_size,
            )

        if drill_level in ("aux", "all") and account_code:
            result["aux_balance"] = await self.get_aux_balance(
                project_id, year, account_code
            )

        return result

    # ------------------------------------------------------------------
    # Redis 缓存版
    # ------------------------------------------------------------------

    def _cache_key(self, project_id: UUID, year: int, **kwargs: Any) -> str:
        """生成缓存键（不含 namespace 前缀，CacheManager 自动加）"""
        params = json.dumps(
            {"project_id": str(project_id), "year": year, **kwargs},
            sort_keys=True,
        )
        h = hashlib.md5(params.encode()).hexdigest()[:12]
        return f"{project_id}:{year}:{h}"

    async def penetrate_cached(
        self, project_id: UUID, year: int,
        account_code: str | None = None,
        drill_level: str = "all",
        date_from: str | None = None,
        date_to: str | None = None,
        page: int = 1, page_size: int = 100,
    ) -> dict:
        """带缓存的穿透查询（优先 CacheManager，降级 raw Redis）"""
        cache_key = self._cache_key(
            project_id, year,
            account_code=account_code, drill_level=drill_level,
            date_from=date_from, date_to=date_to,
            page=page, page_size=page_size,
        )

        # 尝试缓存读取
        if self._cache:
            try:
                cached = await self._cache.get("ledger", cache_key)
                if cached is not None:
                    return cached
            except Exception:
                pass
        elif self.redis:
            try:
                cached = await self.redis.get(f"penetrate:{cache_key}")
                if cached:
                    return json.loads(cached)
            except Exception:
                pass  # Redis 不可用时降级

        # 查询
        result = await self.penetrate(
            project_id, year, account_code, drill_level,
            date_from, date_to, page, page_size,
        )

        # 写入缓存
        if self._cache:
            try:
                await self._cache.set("ledger", cache_key, result)
            except Exception:
                pass
        elif self.redis:
            try:
                await self.redis.setex(
                    f"penetrate:{cache_key}", 300,
                    json.dumps(result, cls=DecimalEncoder),
                )
            except Exception:
                pass

        return result

    async def invalidate_cache(self, project_id: UUID, year: int) -> int:
        """失效指定项目年度的所有穿透缓存"""
        if self._cache:
            return await self._cache.invalidate_namespace("ledger")

        if not self.redis:
            return 0
        pattern = f"penetrate:{project_id}:{year}:*"
        try:
            keys = []
            async for key in self.redis.scan_iter(match=pattern):
                keys.append(key)
            if keys:
                await self.redis.delete(*keys)
            return len(keys)
        except Exception:
            return 0
