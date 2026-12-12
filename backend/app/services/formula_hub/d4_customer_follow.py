"""D4-9 重要客户结构分析跟随四表（spec d3-d4-formula-hub-linkage 续）。

D4-9 原来全靠手填；D4-10「从 D4-9 导入客户」读的却是 D4-2 的**产品**名（``useD4CrossSheet.customerStructureData``）。
统一刷新时按辅助余额表主营业务收入（6001）「客户」维度的本期贷方发生额取前 10 名客户，本期销售总额取试算表 6001
本期发生额，写进 ``D4-9-data`` 的本期区：

* 本期区还没有客户名（初始 10 行空行）⇒ 整区换成前 10 名；
* 已有客户行：同名客户金额等于上次自动写入的值（种子记录 ``D4-9-seed-meta``）或还是 0 ⇒ 换成新金额，改过的保留；
  上次自动带入、这次跌出前 10 且没人改过的行去掉；新进前 10 的客户追加（落过种子又不在表里 = 人删的，不补回）；
* 销售数量、上期排名、上期区不动（辅助余额表没有数量，上年明细不在本年数据集）。
"""
from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

logger = logging.getLogger(__name__)

DATA_ITEM = "D4-9-data"
META_ITEM = "D4-9-seed-meta"
TOP_N = 10
TOTAL_KEY = "__total__"
TOLERANCE = 0.005


def _num(v: Any) -> float:
    try:
        return float(v or 0)
    except (TypeError, ValueError):
        return 0.0


async def top_customers(db, project_id: uuid.UUID, year: int) -> list[tuple[str, float]] | None:
    """辅助余额表 6001「客户」维度按客户名归集本期贷方发生额，降序；没有客户维度返回 None。"""
    from app.services.formula_hub.detail_seed import side_session_call

    async def read(session):
        import sqlalchemy as sa

        from app.models.audit_platform_models import TbAuxBalance
        from app.services.dataset_query import get_active_filter

        active = await get_active_filter(session, TbAuxBalance.__table__, project_id, year)
        amount = sa.func.coalesce(sa.func.sum(TbAuxBalance.credit_amount), 0)
        return (await session.execute(sa.select(TbAuxBalance.aux_name, amount.label("amt")).where(
            active, TbAuxBalance.account_code.like("6001%"), TbAuxBalance.aux_type == "客户",
        ).group_by(TbAuxBalance.aux_name).order_by(amount.desc()))).all()

    try:
        rows = await side_session_call(db, read)
    except Exception as exc:  # noqa: BLE001
        logger.warning("D4-9 读取客户辅助余额失败: %s", exc)
        return None
    out = [(str(name).strip(), round(float(amt or 0), 2)) for name, amt in rows if str(name or "").strip()]
    return out or None


def _row(name: str, amount: float) -> dict[str, Any]:
    return {"rowId": str(uuid.uuid4()), "name": name, "amount": amount, "quantity": 0, "priorRank": ""}


def plan(raw: Any, meta_raw: Any, customers: Sequence[tuple[str, float]], total: float | None
         ) -> tuple[dict[str, str], list[str]]:
    """``({item: remark}, 人工改过未跟随的客户)``；``customers`` 已降序。"""
    try:
        data = json.loads(raw) if isinstance(raw, str) and raw else {}
    except ValueError:
        return {}, []
    data = data if isinstance(data, dict) else {}
    try:
        meta = json.loads(meta_raw) if isinstance(meta_raw, str) and meta_raw else {}
    except ValueError:
        meta = {}
    meta = meta if isinstance(meta, dict) else {}
    current = dict(data.get("current") or {})
    rows = [dict(r) for r in current.get("rows") or [] if isinstance(r, dict)]
    fresh = dict(customers[:TOP_N])
    new_meta: dict[str, float] = {}
    manual: list[str] = []
    named = [r for r in rows if str(r.get("name") or "").strip()]
    if not named:
        rows = [_row(n, a) for n, a in customers[:TOP_N]]
        new_meta.update(fresh)
    else:
        kept: list[dict[str, Any]] = []
        present = set()
        for r in rows:
            name = str(r.get("name") or "").strip()
            if not name:
                kept.append(r)
                continue
            present.add(name)
            amount = _num(r.get("amount"))
            auto = name in meta and abs(amount - _num(meta[name])) < TOLERANCE
            if name in fresh:
                if auto or abs(amount) < TOLERANCE or abs(amount - fresh[name]) < TOLERANCE:
                    r["amount"] = fresh[name]
                    new_meta[name] = fresh[name]
                else:
                    manual.append(name)
                    if name in meta:
                        new_meta[name] = meta[name]
                kept.append(r)
            elif auto:
                continue  # 上次自动带入、这次跌出前 10、没人改过 ⇒ 去掉
            else:
                kept.append(r)
        for name, amount in customers[:TOP_N]:
            if name in present:
                continue
            if name in meta:  # 落过种子又不在表里 = 人删的：不补回，记住它
                new_meta[name] = meta[name]
                continue
            kept.append(_row(name, amount))
            new_meta[name] = amount
        rows = kept
    if total is not None:
        cur_total = _num(current.get("totalAmount"))
        old_total = meta.get(TOTAL_KEY)
        if abs(cur_total) < TOLERANCE or (old_total is not None and abs(cur_total - _num(old_total)) < TOLERANCE):
            current["totalAmount"] = total
            new_meta[TOTAL_KEY] = total
        elif abs(cur_total - total) < TOLERANCE:
            new_meta[TOTAL_KEY] = total
        else:
            manual.append("本期销售总额")
            if old_total is not None:
                new_meta[TOTAL_KEY] = old_total
    current["rows"] = rows
    current.setdefault("totalQuantity", 0)
    # 没存过的上期区与页面默认一致：10 行空行（rowId 稳定，在线编辑按行身份投影）
    prior = data.get("prior") or {"rows": [_row("", 0) for _ in range(TOP_N)], "totalAmount": 0, "totalQuantity": 0}
    new_data = {**data, "current": current, "prior": prior}
    writes: dict[str, str] = {}
    if new_data != data:
        writes[DATA_ITEM] = json.dumps(new_data, ensure_ascii=False, separators=(",", ":"))
    if new_meta != meta:
        writes[META_ITEM] = json.dumps(new_meta, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return writes, manual


async def writes(db, project_id: uuid.UUID, year: int, remarks: Mapping[str, Any], total: float | None
                 ) -> tuple[dict[str, str], list[str]]:
    customers = await top_customers(db, project_id, year)
    if not customers:
        return {}, []
    return plan(remarks.get(DATA_ITEM), remarks.get(META_ITEM), customers, total)
