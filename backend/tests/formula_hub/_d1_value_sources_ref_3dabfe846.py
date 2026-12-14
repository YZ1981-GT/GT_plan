# 参考副本：原样取自基准提交 3dabfe846 的 backend/app/services/formula_hub/d1_value_sources.py
# （git show 3dabfe846:backend/app/services/formula_hub/d1_value_sources.py，改动前实现）。只用于 test_d1_value_sources_superset_properties.py 的
# Property 9 对照，不得被生产代码引用、不得随实现同步修改；除本段注释与下文 2 处内部 import 改指参考副本外与该提交逐字节一致。
# 原文 sha256 = bfae1ea49b19cb1979420434389d3bf0d531b72e351e4fd5c723c52a326e4d1d
# ---- 以下为原文 ----
"""D1 应收票据：底稿各值的来源记录（spec formula-hub-data-chain-closure §8.6）。

记录的链路（每一级都能在公式管理「数据链路」页签逐级追溯）：

* D1-2 原值明细 / D1-4 坏账明细的每一行 ← 四表叶子科目（行内容与本次四表种子相同）或手工录入 / 导入；
* D1-1 审定表每个票据种类的 期初 / 期末 未审 ← D1-2 / D1-4 明细行（跟随明细）或审定表人工覆盖；
* 期末审计调整 / 重分类调整 ← 已审批调整分录组（台账 ``D1-adj-central-applied`` 记录的带入）+ 手工录入的差额；
* 期初 / 期末审定 = 未审 + 审计调整 + 重分类调整（三个分量可再追溯）。

值键 ``wp:{wp_id}:{条目}:{行}:{字段}``（:func:`value_provenance.wp_value_key`）；附注主表推送的输入引用
``…:D1-adj-rows:{gross|bd}-{种类}:{prior|current}-aud``，从附注一路追到四表。纯函数，写库在 :func:`save`。
"""
from __future__ import annotations

import json
import logging
import uuid
from collections.abc import Mapping
from typing import Any

from app.services.formula_hub import linkage_d1 as m

logger = logging.getLogger(__name__)

BD_INDIVIDUAL_KEY = m.BD_INDIVIDUAL_KEY
BD_PORTFOLIO_KEY = m.BD_PORTFOLIO_KEY
DETAIL_FIELD = "row"
ITEM_LABELS = {
    m.CAT_ROWS_KEY: "D1-2 原值明细", BD_INDIVIDUAL_KEY: "D1-4 单项计提", BD_PORTFOLIO_KEY: "D1-4 按组合计提",
    m.ADJ_ROWS_KEY: "D1-1 审定表",
}
SECTION_LABELS = {"gross": "原值", "bd": "坏账准备"}
PERIOD_LABELS = {"prior": "期初", "current": "期末"}
PART_LABELS = {"unadj": "未审", "aje": "审计调整", "rje": "重分类调整", "aud": "审定"}
_CAMEL = {"unadj": "Unadjusted", "aje": "Aje", "rje": "Rje", "aud": "Audited"}

#: 一条记录 = (值键, 值, 输入原子, 展示名, 口径说明)
Record = tuple[str, float, list[dict[str, Any]], str, str]


def adj_value_key(wp_id: Any, section: str, slug: str, period: str, part: str) -> str:
    """审定表某格的值键（附注推送输入与本模块记录共用这一处拼法）。"""
    from app.services.formula_hub.value_provenance import wp_value_key

    return wp_value_key(wp_id, m.ADJ_ROWS_KEY, f"{section}-{slug}", f"{period}-{part}")


def _wp_ref(wp_id: Any, item: str, row_id: str, field: str) -> str:
    from app.services.formula_hub.value_provenance import wp_value_key

    return wp_value_key(wp_id, item, row_id, field)


def _manual(label: str, value: float) -> dict[str, Any]:
    return {"kind": "MANUAL", "key": label, "value": round(value, 2), "source_ref": None}


def _same_row(current: Mapping[str, Any], seeded: Mapping[str, Any]) -> bool:
    return m.seed_canonical(json.dumps([current])) == m.seed_canonical(json.dumps([seeded]))


def _leaf_atoms(leaves: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    return [{
        "kind": "TB_BALANCE", "key": f"{lf.get('code') or ''} {lf.get('name') or ''}".strip() or "余额表叶子科目",
        "value": {"期初余额": round(float(lf.get("opening") or 0), 2), "借方发生额": round(float(lf.get("debit") or 0), 2),
                  "贷方发生额": round(float(lf.get("credit") or 0), 2), "期末余额": round(float(lf.get("closing") or 0), 2)},
        "source_ref": f"tb_balance:{lf.get('code') or ''}",
    } for lf in leaves]


def _detail_value(item: str, raw: Mapping[str, Any]) -> float:
    if item == m.CAT_ROWS_KEY:
        return m._n(raw.get("priorUnadjusted")) + m._n(raw.get("currentIncrease")) - m._n(raw.get("currentDecrease"))
    return m.bad_debt_row_amounts(raw)["currentUnadjusted"]


def detail_records(wp_id: Any, responses: m.Responses, seeds: Mapping[str, Mapping[str, Any]]) -> list[Record]:
    """明细行：与本次四表种子相同 ⇒ 叶子科目；否则手工录入 / 导入。"""
    out: list[Record] = []
    for item in (m.CAT_ROWS_KEY, BD_INDIVIDUAL_KEY, BD_PORTFOLIO_KEY):
        for raw in m._json_array(responses, item):
            if not isinstance(raw, dict) or not m._js_str(raw.get("rowId")):
                continue
            value = round(_detail_value(item, raw), 2)
            seeded = (seeds.get(item) or {}).get(m._js_str(raw.get("rowId")))
            from_tb = seeded is not None and _same_row(raw, seeded["row"])
            if not from_tb and abs(value) < m.TOLERANCE:
                continue  # 全零的手工 / 骨架行不记
            name = m._js_str(raw.get("category") if item == m.CAT_ROWS_KEY else raw.get("label")).strip() or "明细行"
            inputs = _leaf_atoms(seeded["leaves"]) if from_tb else [_manual(f"{ITEM_LABELS[item]}手工录入或导入", value)]
            rule = ("期末未审 = 期初未审 + 本期增加 − 本期减少" if item == m.CAT_ROWS_KEY
                    else "期末未审 = 期初未审 + 计提 − 收回 − 转回 − 核销 + 其他")
            rule += "；取自四表叶子科目（与本次四表种子相同）" if from_tb else "；手工录入或导入"
            out.append((_wp_ref(wp_id, item, m._js_str(raw.get("rowId")), DETAIL_FIELD), value, inputs,
                        f"{ITEM_LABELS[item]} · {name} · 期末未审", rule))
    return out


def _members(responses: m.Responses) -> dict[str, dict[str, list[tuple[str, dict[str, Any]]]]]:
    """``{section: {slug: [(明细条目, 明细行)]}}``：原值 ← D1-2 同种类行；坏账 ← D1-4 明细行按所属票据种类。"""
    categories, with_balance = m.read_categories(responses), m.categories_with_balance(responses)
    out: dict[str, dict[str, list[tuple[str, dict[str, Any]]]]] = {"gross": {}, "bd": {}}
    for raw in m._json_array(responses, m.CAT_ROWS_KEY):
        if isinstance(raw, dict) and (slug := m.category_slug(m._js_str(raw.get("rowId")), m._js_str(raw.get("category")))):
            out["gross"].setdefault(slug, []).append((m.CAT_ROWS_KEY, raw))
    for item in (BD_INDIVIDUAL_KEY, BD_PORTFOLIO_KEY):
        for raw in m._json_array(responses, item):
            if isinstance(raw, dict) and (slug := m.resolve_bad_debt_row_category(raw, categories, with_balance)["slug"]):
                out["bd"].setdefault(slug, []).append((item, raw))
    return out


def _detail_period_value(item: str, raw: Mapping[str, Any], period: str) -> float:
    return m._n(raw.get("priorUnadjusted")) if period == "prior" else _detail_value(item, raw)


def adjudication_records(wp_id: Any, responses: m.Responses, groups: list[Mapping[str, Any]]) -> list[Record]:
    """审定表各票据种类：期初 / 期末的未审、调整、审定。"""
    from app.services.formula_hub import d1_adjustment_bringin as bringin
    from tests.formula_hub._d1_disclosure_extract_ref_3dabfe846 import adjudication_totals

    from tests.formula_hub._d1_disclosure_extract_ref_3dabfe846 import provision_gap

    totals = adjudication_totals(responses)
    derived = {"gross": m.read_category_amounts(responses), "bd": m.read_bad_debt_by_note_type(responses)}
    members = _members(responses)
    ledger = bringin.read_ledger(responses)
    by_group = {str(g.get("group_id")): g for g in groups}
    existing = {r["rowId"] for r in m.read_adj_rows(responses)}
    # 公式中心按这些种类展开条目（实例服务 note_kinds 同源）：展开了就写，全 0 也写（R5.1，区分「是 0」与「没算」）
    expanded = {c["slug"] for c in m.read_categories(responses) if c["slug"]}
    gap = provision_gap(responses)
    out: list[Record] = []
    for section, amounts_by_slug in (("gross", totals["gross"]), ("bd", totals["provision"])):
        for cat in totals["categories"]:
            slug, amounts = cat["slug"], amounts_by_slug[cat["slug"]]
            row_key = f"{section}-{slug}"
            head = f"{ITEM_LABELS[m.ADJ_ROWS_KEY]} · {SECTION_LABELS[section]} · {cat['label']}"
            for period in ("prior", "current"):
                values = {p: round(m._n(amounts[f"{period}{c}"]), 2) for p, c in _CAMEL.items()}
                # 全零、审定表没有这一行、也不是展开种类才不记；有行或已展开的全零格也记
                # （附注 / 合计 / 公式中心引用它，点开要能看到「为什么是 0」）
                if (all(abs(v) < m.TOLERANCE for v in values.values()) and row_key not in existing
                        and slug not in expanded):
                    continue
                parts: dict[str, list[dict[str, Any]]] = {}
                rows = members[section].get(slug, [])
                follows = rows and m._eq(values["unadj"], round(m._n(derived[section].get(slug, {}).get(f"{period}Unadjusted")), 2))
                parts["unadj"] = ([{
                    "kind": "WP_ROW", "value": round(_detail_period_value(item, raw, period), 2),
                    "key": f"{ITEM_LABELS[item]} · {(m._js_str(raw.get('category') if item == m.CAT_ROWS_KEY else raw.get('label')) or '明细行')[:200]}",
                    "source_ref": _wp_ref(wp_id, item, m._js_str(raw.get("rowId")), DETAIL_FIELD),
                } for item, raw in rows] if follows else
                    [_manual("审定表人工录入（未跟随明细表）", values["unadj"])] if abs(values["unadj"]) >= m.TOLERANCE else [])
                if section == "bd" and gap and not rows:  # 坏账为 0 的原因：D1-4 明细行判不出票据种类
                    parts["unadj"].append({"kind": "HINT", "key": gap[:500], "value": None, "source_ref": None})
                for part in ("aje", "rje"):
                    atoms: list[dict[str, Any]] = []
                    if period == "current":
                        for gid, entry in ledger.items():
                            if entry.get("rowKey") == row_key and entry.get("field") == f"current-{part}":
                                g = by_group.get(gid) or {}
                                how = "后台自动带入" if entry.get("by") == "backend" else "「带入调整」手工分配"
                                atoms.append({"kind": "ADJUSTMENT", "value": round(m._n(entry.get("amount")), 2),
                                              "key": f"{g.get('no') or gid[:8]} 已审批调整分录（{how}）",
                                              "source_ref": f"adjustment_group:{gid}"})
                    rest = values[part] - sum(a["value"] for a in atoms)
                    if abs(rest) >= m.TOLERANCE:
                        atoms.append(_manual("审定表手工录入的调整", rest))
                    parts[part] = atoms
                for part in ("unadj", "aje", "rje"):
                    if part != "unadj" and abs(values[part]) < m.TOLERANCE:
                        continue
                    label = f"{head} · {PERIOD_LABELS[period]}{PART_LABELS[part]}"
                    out.append((adj_value_key(wp_id, section, slug, period, part), values[part], parts[part], label,
                                f"{PERIOD_LABELS[period]}{PART_LABELS[part]}"))
                aud_inputs = [{"kind": "WP_ROW", "key": f"{PERIOD_LABELS[period]}{PART_LABELS[p]}", "value": values[p],
                               "source_ref": adj_value_key(wp_id, section, slug, period, p)}
                              for p in ("unadj", "aje", "rje") if p == "unadj" or abs(values[p]) >= m.TOLERANCE]
                out.append((adj_value_key(wp_id, section, slug, period, "aud"), values["aud"], aud_inputs,
                            f"{head} · {PERIOD_LABELS[period]}审定", "审定 = 未审 + 审计调整 + 重分类调整"))
    return out


def all_records(wp_id: Any, responses: m.Responses, seeds: Mapping[str, Mapping[str, Any]],
                groups: list[Mapping[str, Any]]) -> list[Record]:
    return detail_records(wp_id, responses, seeds) + adjudication_records(wp_id, responses, groups)


async def save(db, project_id: uuid.UUID, year: int, wp_id: uuid.UUID, responses: m.Responses,
               triggered_by: uuid.UUID | None) -> int:
    """取本次四表种子来源与已审批分录组，组记录后批量写入；失败只记日志（来源记录不影响关联写入）。"""
    from types import SimpleNamespace

    from app.core.config import settings
    from app.services.formula_hub import d1_adjustment_bringin as bringin
    from app.services.formula_hub.value_provenance import (
        _create_run, _existing, build_record, prune_wp_values, upsert_values, wp_value_key,
    )
    from app.services.formula_provenance import definition_identity

    try:
        async with db.begin_nested():
            seeds: dict[str, Any] = {}
            if settings.D_CYCLE_FOUR_TABLE_EXTRACTION_ENABLED and settings.D_CYCLE_DETAIL_SEED_ENABLED:
                from app.services.d_cycle_extraction.d1_detail_seed import seed_sources

                seeds = await seed_sources(SimpleNamespace(db=db, project_id=project_id, year=year, wp_id=wp_id))
            records = all_records(wp_id, responses, seeds, await bringin.load_approved_groups(db, project_id, year))
            # 本次不再产生的旧记录（调整撤回 / 明细删行 / 金额变 0）一并删掉，来源清单与表上一致
            await prune_wp_values(db, project_id, year, [
                wp_value_key(wp_id, item) + ":" for item in (m.ADJ_ROWS_KEY, m.CAT_ROWS_KEY, BD_INDIVIDUAL_KEY,
                                                             BD_PORTFOLIO_KEY)], {r[0] for r in records})
            if not records:
                return 0
            prior = await _existing(db, project_id, year, [r[0] for r in records])
            run_id = await _create_run(db, project_id, year, "wp", "table_linkage", triggered_by,
                                       {"wp_code": "D1", "values": len(records)})
            built = [build_record(
                key, key.rsplit(":", 1)[-1], value, inputs, prior.get(key), run_id=run_id, computed_by=triggered_by,
                domain="wp", identity=definition_identity(
                    version=1, layer="system", kind="wp_linkage", source_id="wp_table_linkage:D1",
                    snapshot={"wp_code": "D1", "label": label, "rule": rule},
                ),
            ) for key, value, inputs, label, rule in records]
            return await upsert_values(db, project_id, year, run_id, built)
    except Exception as exc:  # noqa: BLE001
        logger.warning("D1 来源记录失败: %s", exc)
        return 0
