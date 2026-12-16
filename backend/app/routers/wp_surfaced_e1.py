"""E1 货币资金运行时动态公式条目（spec formula-center-subject-rollout 批 2 退役后仅剩此职责）。

旧静态目录（E1_SHEET_FORMULAS / E1_1_FORMULAS / TB 核对）已随元数据化退役：公式中心读
``backend/data/formula_meta/e1.json``（含 e1-1.tb-check，56 条）。本模块只保留唯一没有元数据
对应的运行时动态条目——四表库叶子取数（1001/1002/1012 各叶子科目，与底稿四表来源面板同源）。
"""
from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any
from uuid import UUID

logger = logging.getLogger(__name__)

#: 四表库叶子取数按 sheet 归属（与底稿四表来源面板 ftSources 同口径）：
#: cash(1001) → E1-2 现金明细；bank(1002) → E1-3 明细 + E1-10 账户核对；
#: other(1012) → E1-3 明细 → 前端按选中 sheet 过滤，避免每个 sheet 显示同一份全量。
_LEAF_GROUP_SHEETS = {
    "cash": ["E1-2"],
    "bank": ["E1-3", "E1-10"],
    "other": ["E1-3"],
}


async def e1_leaf_surfaced_rows(db: Any, wp: Any, year_of: Callable[[Any, UUID], Awaitable[int | None]]) -> list[dict]:
    """E1 四表库叶子取数动态条目；``year_of(db, project_id)`` 取项目审计年度。"""
    out: list[dict] = []
    try:
        # 🔴 历史上 import 的 `_build_four_table_prefill` 早已改名 `_build_four_table_extraction`（返回值包一层），
        #   改调现名并取 four_table_prefill（2026-12-15 修复，test_lazy_import_resolvability 基线已删该条）。
        from app.routers.wp_render_strategies._e1_monetary_fund import _build_four_table_extraction
        year = await year_of(db, wp.project_id)
        if year:
            # 同 e1_detail_seed._Ctx：取数只用 db / project_id / wp_id / year 四个属性
            _ctx = SimpleNamespace(db=db, project_id=wp.project_id, wp_id=wp.id, year=int(year))
            async with db.begin_nested():  # 取数查询失败只回滚保存点，不让本次 GET 的会话进入 aborted
                extraction = await _build_four_table_extraction(_ctx, int(year))
            prefill = extraction.get("four_table_prefill") or {}
            for gkey, glabel in (("cash", "库存现金"), ("bank", "银行存款"), ("other", "其他货币资金")):
                for r in prefill.get(gkey, []) or []:
                    code = r.get("code") or ""
                    out.append({
                        "id": f"E1-surfaced-leaf-{code}", "readonly": True,
                        "sheet_codes": _LEAF_GROUP_SHEETS.get(gkey, []),
                        "row_code": code, "row_name": f"{glabel} · {r.get('name', '')}".strip(" ·"),
                        "formula": r.get("formula") or f"TB('{code}','期末余额')",
                        "formula_category": "取数",
                        "formula_description": f"四表库叶子取数（{r.get('source', code)}），供货币资金明细/审定表取数",
                        "formula_source": "四表库(tb_balance 叶子)",
                    })
    except Exception as e:  # noqa: BLE001 — 叶子提取失败返回空列表（不阻断）
        logger.warning("E1 surfaced 叶子提取失败 wp=%s: %s", wp.id, e)
    return out
