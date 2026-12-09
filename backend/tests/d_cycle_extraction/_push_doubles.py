"""推送独占锚点用例的替身：把本项目有效推送规则换成指定状态 / 表达式（不连库）。

spec: d1-formula-management-and-save-integrity-closure R2
"""
from __future__ import annotations

import dataclasses


def patch_effective_push(monkeypatch, *, wp_code: str, anchor: str,
                         status: str | None = None, expression: str | None = None) -> None:
    """``effective_push_rules`` 返回规则清单，只把 (wp_code, anchor) 那条改成给定状态 / 表达式。"""
    from app.services.formula_push.engine import load_push_rules

    out = []
    for r in load_push_rules():
        if r.wp_code == wp_code and r.target.item_id == anchor:
            if status is not None:
                r = dataclasses.replace(r, status=status)
            if expression is not None:
                r = dataclasses.replace(r, source=dataclasses.replace(r.source, expression=expression))
        out.append(r)
    rules = tuple(out)

    async def _effective(db, project_id, **kw):
        return rules, []

    monkeypatch.setattr("app.services.formula_settings.push_settings.effective_push_rules", _effective)
