"""推送独占锚点（spec d1-formula-management-and-save-integrity-closure R2）。

全部 Tier A 锚点（试算平衡表数核对标量）都是公式推送 system 规则的独占键：推送值落库后
render 种子「手工优先」跳过、推送用自己的表达式 ⇒ 在底稿节点改 Tier A 公式不生效。
这里把这类锚点的表达式换成本项目**有效**推送公式（含全局 / 本项目改写）并标只读，
GET 显示与 render 种子同口径；改写入口只有「公式推送」页。

原在 ``d_cycle_extraction.presets``；那里属四表域，四表域不得依赖公式域（docs/architecture/domain-boundaries.json），
读推送规则的逻辑归公式域，2026-12-14 移到这里（公式域可依赖四表域，取 ``SOURCE_DISABLED``）。
"""
from __future__ import annotations

import logging
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.services.d_cycle_extraction.presets import SOURCE_DISABLED

logger = logging.getLogger(__name__)

SOURCE_PUSH = "push"


def push_owned_rule_id(wp_code: str | None, anchor: str) -> str | None:
    """该锚点由哪条推送规则（来源为公式）写入；不是推送独占锚点 → None。``wp_code=None`` = 任一底稿。"""
    from app.services.formula_push.engine import load_push_rules

    for rule in load_push_rules():
        t = rule.target
        if (wp_code is None or rule.wp_code == wp_code) and t.domain == "workpaper" and t.item_id == anchor \
                and rule.source.kind == "formula":
            return rule.rule_id
    return None


async def apply_push_ownership(db: AsyncSession, project_id: UUID | str, wp_code: str,
                               bindings: list[dict]) -> list[dict]:
    """对 ``presets.resolve_effective`` 的结果套推送独占：独占锚点换成本项目有效推送公式并标只读。

    GET 公式列表与 render 种子都在 ``resolve_effective`` 之后调用本函数（同一口径）；
    非独占锚点原样返回。规则停用 / 失效 ⇒ ``source=disabled``（种子跳过、GET 不求值）。
    """
    effective = {b.get("anchor"): b for b in bindings}
    owned = {a: rid for a in effective if a and (rid := push_owned_rule_id(wp_code, a))}
    if not owned:
        return list(bindings)
    by_id: dict[str, Any] = {}
    try:
        from app.services.formula_settings.push_settings import effective_push_rules

        rules, _ = await effective_push_rules(db, _as_uuid(project_id))
        by_id = {r.rule_id: r for r in rules}
    except Exception as e:  # noqa: BLE001 — 读有效定义失败：按规则清单（系统预设）显示，仍只读
        logger.warning("d_cycle 推送有效公式读取失败（按系统预设显示）: %s", e)
        from app.services.formula_push.engine import load_push_rules

        by_id = {r.rule_id: r for r in load_push_rules()}
    for anchor, rid in owned.items():
        b = dict(effective[anchor])
        rule = by_id.get(rid)
        active = rule is not None and rule.status == "active"
        b.update(
            expression=(rule.source.expression or "").strip() if rule is not None else b.get("expression", ""),
            source=SOURCE_PUSH if active else SOURCE_DISABLED,
            readonly=True, push_rule_id=rid, push_status=rule.status if rule is not None else "missing",
            # 推送状态表的目标地址：公式管理点这一行即可在「数据链路」页签查来源（formula-hub §8.6）
            push_addr_id=_push_addr_id(rule),
        )
        effective[anchor] = b
    return [effective[b.get("anchor")] for b in bindings]


def _push_addr_id(rule: Any) -> str | None:
    target = getattr(rule, "target", None)
    if target is None or getattr(target, "domain", None) != "workpaper":
        return None
    from app.services.formula_push.rules import workpaper_addr_id

    return workpaper_addr_id(target.wp_code, target.sheet_code, target.item_id)


def _as_uuid(value: UUID | str) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))
