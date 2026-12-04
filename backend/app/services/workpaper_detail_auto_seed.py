"""附注刷新链路里补做「打开底稿时的明细自动归集」（K1-2 / F1-2）。

K1（其他应收款）与 F1（预付款项）的取数级联根是明细表：K1-2 / F1-2 → 审定表的账龄 / 性质 → 附注的
账龄、坏账、前五名。这两张明细表只在**浏览器里打开底稿**时由 ``useK1DetailAutoSeed`` /
``useF1DetailAutoSeed`` 从辅助余额表自动归集落库（空表才归集，手工优先）。附注「🔄 刷新 / 🔁 全部刷新」
与公式管理触发的离屏刷新不打开底稿 ⇒ 没人打开过的底稿明细恒为空，附注里这些表一直是 0。

本模块在附注取数的 ``prepare`` / ``all`` 阶段、离屏披露执行之前，对本次涉及且明细为空的 K1 / F1 底稿做同一次归集：

- 判空口径与前端两个 composable 逐条一致（K1：缺失 / 空数组 / 非数组 / 坏 JSON 都算空；F1：缺失 / ``[]`` /
  ``null`` / ``{}`` / 空数组算空，坏 JSON 保守算非空）；
- 归集本身复用前端调用的同一个端点函数（``k1_import_aux_balance`` / ``f1_import_aux_balance``），merge 语义、
  行结构、关联方标注、截断上限全部同源，不复制实现；
- 端点函数内部会 ``commit``（``upsert_json_payload``）⇒ 必须作为调用方事务里的第一步执行（之前没有待提交写入）；
- fail-open：单张底稿归集失败只记进结果，不阻断附注刷新（与前端「失败静默不打断页面」同口径）。
"""
from __future__ import annotations

import json
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import sqlalchemy as sa

logger = logging.getLogger(__name__)

K1_DETAIL_ITEM_ID = "K1-2-detail-rows"
F1_DETAIL_ITEM_ID = "F1-det-rows"


def k1_detail_is_empty(remark: Any) -> bool:
    """``useK1DetailAutoSeed.shouldAutoSeedK1Detail``：缺失 / 空数组 / 非数组 / 坏 JSON → 空。"""
    if remark is None or remark == "":
        return True
    try:
        parsed = json.loads(remark) if isinstance(remark, str) else remark
    except (TypeError, ValueError):
        return True
    return not isinstance(parsed, list) or len(parsed) == 0


def f1_detail_is_empty(remark: Any) -> bool:
    """``useF1DetailAutoSeed.shouldAutoSeedF1Detail``：空标记 / 空数组 → 空；坏 JSON 保守算非空。"""
    s = "" if remark is None else str(remark).strip()
    if s in ("", "[]", "null", "{}"):
        return True
    try:
        parsed = json.loads(s)
    except ValueError:
        return False
    return isinstance(parsed, list) and len(parsed) == 0


@dataclass(frozen=True)
class SeedSpec:
    wp_code: str
    item_id: str
    is_empty: Callable[[Any], bool]


SEED_SPECS: tuple[SeedSpec, ...] = (
    SeedSpec("K1", K1_DETAIL_ITEM_ID, k1_detail_is_empty),
    SeedSpec("F1", F1_DETAIL_ITEM_ID, f1_detail_is_empty),
)


async def _safe_rollback(db) -> None:
    try:
        await db.rollback()
    except Exception:  # noqa: BLE001 — 回滚失败不再上抛（fail-open）
        logger.warning("明细自动归集：回滚失败", exc_info=True)


async def _import_fn(wp_code: str) -> Callable[..., Awaitable[dict[str, Any]]]:
    if wp_code == "K1":
        from app.routers.wp_render_strategies._k1_import_export import k1_import_aux_balance

        return k1_import_aux_balance
    from app.routers.wp_render_strategies._f1_import_export import f1_import_aux_balance

    return f1_import_aux_balance


async def _candidates(db, project_id: UUID, codes: set[str]) -> list[tuple[SeedSpec, str, Any]]:
    """本项目这些编码的主底稿 id 与明细当前值（未删除）。"""
    specs = [s for s in SEED_SPECS if s.wp_code in codes]
    if not specs:
        return []
    out: list[tuple[SeedSpec, str, Any]] = []  # 按编码逐个查：不同编码的明细键不同
    for spec in specs:
        rows = (await db.execute(
            sa.text(
                "SELECT wp.id, cr.remark "
                "FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id "
                "LEFT JOIN checklist_responses cr ON cr.wp_id = wp.id AND cr.item_id = :item "
                "WHERE wp.project_id = :pid AND wi.project_id = :pid AND wi.wp_code = :code "
                "AND wp.is_deleted = false AND wi.is_deleted = false"
            ),
            {"pid": str(project_id), "code": spec.wp_code, "item": spec.item_id},
        )).all()
        for wp_id, remark in rows:
            out.append((spec, str(wp_id), remark))
    return out


async def _seed_e1(db, project_id: UUID, year: int) -> dict[str, Any]:
    """E1 货币资金明细（现金 / 银行 / 账户清单 / 数字货币）：键缺失才归集。

    与 K1 / F1 的端点函数一样在这里提交：调用方随后的推送若失败回滚，不应连带丢掉已归集的明细。
    """
    from app.services.e1_detail_seed import seed_e1_details

    try:
        out = await seed_e1_details(db, project_id, year)
        if out.get("written"):
            await db.commit()
        return out
    except Exception as exc:  # noqa: BLE001 — fail-open
        logger.warning("E1 明细自动归集失败 project=%s：%s", project_id, exc)
        await _safe_rollback(db)
        return {"wp_code": "E1", "status": "failed", "reason": f"{type(exc).__name__}: {exc}"[:300]}


async def seed_empty_details(
    db, project_id: UUID, wp_codes: Iterable[str], *, year: int | None = None,
) -> list[dict[str, Any]]:
    """对 ``wp_codes`` 里的 K1 / F1 底稿做「明细为空才归集」，返回逐底稿结果（不抛异常）。

    给了 ``year`` 且码集合含 E1 时，另做 E1 明细归集（键缺失才写）；E1 排在 K1 / F1 之后（它们会 commit）。

    🔴 端点函数内部会 ``commit``：调用方必须在**还没有任何待提交写入**时调用（附注取数里是第一步）；
    单张失败时回滚本会话再继续，回滚只丢这一张的半截归集。
    """
    codes = {str(c).strip() for c in wp_codes if c}
    want_e1 = year is not None and "E1" in codes
    if not codes & {s.wp_code for s in SEED_SPECS} and not want_e1:
        return []
    results = await _seed_k1_f1(db, project_id, codes)
    if want_e1:
        results.append(await _seed_e1(db, project_id, year))  # type: ignore[arg-type]
    return results


async def _seed_k1_f1(db, project_id: UUID, codes: set[str]) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []
    if not codes & {s.wp_code for s in SEED_SPECS}:
        return results
    try:
        candidates = await _candidates(db, project_id, codes)
    except Exception as exc:  # noqa: BLE001 — fail-open
        logger.warning("明细自动归集：查询底稿失败 project=%s：%s", project_id, exc)
        await _safe_rollback(db)
        return [{"wp_code": None, "status": "failed", "reason": f"{type(exc).__name__}: {exc}"[:300]}]
    for spec, wp_id, remark in candidates:
        if not spec.is_empty(remark):
            results.append({"wp_code": spec.wp_code, "wp_id": wp_id, "status": "kept", "imported": 0})
            continue
        try:
            fn = await _import_fn(spec.wp_code)
            out = await fn(wp_id, db=db, current_user=None)
            results.append({
                "wp_code": spec.wp_code, "wp_id": wp_id, "status": "seeded",
                "imported": int(out.get("imported_count") or 0),
                "reason": out.get("reason"), "message": out.get("message"),
            })
        except Exception as exc:  # noqa: BLE001 — 单张底稿失败不阻断附注刷新
            logger.warning("明细自动归集失败 %s wp=%s：%s", spec.wp_code, wp_id, exc)
            await _safe_rollback(db)
            results.append({
                "wp_code": spec.wp_code, "wp_id": wp_id, "status": "failed",
                "imported": 0, "reason": f"{type(exc).__name__}: {exc}"[:300],
            })
    return results
