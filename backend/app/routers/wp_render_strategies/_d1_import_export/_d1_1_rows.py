"""D1-1 审定表 Excel 导入导出：读写行数组 ``D1-adj-rows``（与页面、统一刷新同一份数据）。

原实现按逐格键 ``D1-adj-{行}-{字段}`` 读写。页面早已改存行数组（逐格键只读回落、不再写），真库逐格键 0 条 ⇒
导出金额全 0，导入写了也不生效。现在：

* 导出：先按统一刷新的同一规则同步明细（:func:`linkage_d1.sync_derived_into_rows`，不落库），再按票据种类逐行写出
  （原值区各种类 → 坏账区各种类），与打开页面看到的一致；「原因分析」是文本，仍存逐格键（不随行落库）。
* 导入：只改文件里填了值的格，空格不动；有明细的种类未审数跟随 D1-2 / D1-4（D-3），导入值不写并逐格提示；
  「试算平衡表数」是统一刷新从试算表取数的推送键，导入不写；写入走底稿 CAS 写入方，读后有人改过 ⇒ 409。
"""
from __future__ import annotations

import uuid
from typing import Any, Mapping, Sequence

from fastapi import HTTPException

from app.services.formula_hub import linkage_d1 as m

#: (区块, 「项目」列前缀, 明细表)
SECTIONS: tuple[tuple[str, str, str], ...] = (("gross", "原值", "D1-2"), ("bd", "坏账准备", "D1-4"))
TB_LABEL = "试算平衡表数"
TB_NOTICE = "「试算平衡表数」由统一刷新从试算表取数，导入值未写入"
Fields = Sequence[tuple[str, str, bool]]


def reason_key(row_id: str) -> str:
    return f"{m.ADJ_PREFIX}-{row_id}-reason"


def synced_view(responses: m.Responses) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """统一刷新同一规则同步明细后的条目视图与审定表行（只在内存里，不落库）。"""
    raw = m.sync_derived_into_rows(responses)
    if raw is None:
        return dict(responses), m.read_adj_rows(responses)
    return {**responses, m.ADJ_ROWS_KEY: {**(responses.get(m.ADJ_ROWS_KEY) or {}), "remark": raw}}, m.deserialize_rows(raw)


def category_rows(view: m.Responses) -> list[tuple[str, str, str, str, str]]:
    """``(行键, 「项目」列文字, 区块, 种类 slug, 种类名)``：原值区各种类 → 坏账区各种类（与页面同序）。"""
    cats = m.read_categories(view)
    return [(f"{section}-{c['slug']}", f"{prefix}-{c['label']}", section, c["slug"], c["label"])
            for section, prefix, _sheet in SECTIONS for c in cats]


def export_values(view: m.Responses, rows: list[dict[str, Any]], fields: Fields) -> list[list[Any]]:
    by_id = {r["rowId"]: r for r in rows}
    out: list[list[Any]] = []
    for row_id, label, *_rest in category_rows(view):
        row = by_id.get(row_id) or {"rowId": row_id}
        # 金额按分写出：明细按 JS 同口径浮点相加，会带 20209198.17999999 这类尾差（读回时差额在容差内，不会误写）
        out.append([row_id, label, *[m.read_raw(view, reason_key(row_id)) if is_text
                                     else round(m.read_field_with_fallback(row, view, field), 2)
                                     for field, _h, is_text in fields]])
    return out


def _num(value: Any) -> tuple[float | None, bool]:
    """``(数值, 是否合法)``：空格 ⇒ ``(None, True)``（不改）；写了但不是数字 ⇒ ``(None, False)``。"""
    if value is None or (isinstance(value, str) and not value.strip()):
        return None, True
    if isinstance(value, bool):
        return None, False
    try:
        return float(str(value).replace(",", "").strip()), True
    except ValueError:
        return None, False


def _fmt(value: float) -> str:
    return f"{value:,.2f}"


def plan_import(view: m.Responses, rows: list[dict[str, Any]], parsed: list[Mapping[str, Any]], fields: Fields,
                tb_keys: Mapping[str, str]) -> dict[str, Any]:
    """纯函数：文件各行落到哪些格。返回 ``{"rows", "field_count", "applied_rows", "reasons", "notices"}``。

    ``rows`` 为改后的审定表行（没有金额要改时为 ``None``）；``reasons`` 为要改的原因分析 ``{条目: 文本}``。
    """
    targets = {row_id: rest for row_id, *rest in category_rows(view)}
    by_label = {label: row_id for row_id, (label, *_r) in targets.items()}
    slugs = m.detail_slugs(view)
    by_id = {r["rowId"]: dict(r) for r in rows}
    notices: list[str] = []
    reasons: dict[str, str] = {}
    applied: set[str] = set()
    field_count = 0
    for item in parsed:
        key, label, line = str(item.get("rowKey") or ""), str(item.get("label") or ""), item.get("excel_row")
        if key == "tb" or (not key and label == TB_LABEL):
            changed = any((v := _num(item.get(f))[0]) is not None and abs(v - m.read_num(view, k)) > m.TOLERANCE
                          for f, k in tb_keys.items())
            if changed and TB_NOTICE not in notices:
                notices.append(TB_NOTICE)
            continue
        row_id = key if key in targets else by_label.get(label)
        if row_id is None:
            notices.append(f"第 {line} 行「{label or key}」不是本底稿的票据种类（D1-2 没有该种类），已跳过")
            continue
        item_label, section, slug, cat_label = targets[row_id]
        row = by_id.setdefault(row_id, {"rowId": row_id, "label": cat_label, "source": "manual"})
        for field, header, is_text in fields:
            if is_text:
                text = str(item.get(field) or "").strip()
                if text and text != m.read_raw(view, reason_key(row_id)):
                    reasons[reason_key(row_id)] = text
                    applied.add(row_id)
                continue
            value, ok = _num(item.get(field))
            if not ok:
                notices.append(f"第 {line} 行「{header}」不是数字，已跳过")
                continue
            if value is None:
                continue
            current = m.read_field_with_fallback(row, view, field)
            if abs(value - current) <= m.TOLERANCE:
                continue
            if m.follows_detail(section, slug, field, slugs):
                sheet = next(s for sec, _p, s in SECTIONS if sec == section)
                notices.append(f"「{item_label}」{header}跟随 {sheet} 明细（{_fmt(current)}），"
                               f"导入值 {_fmt(value)} 未写入，如需调整请改 {sheet}")
                continue
            row[field] = value
            applied.add(row_id)
            field_count += 1
    return {"rows": list(by_id.values()) if field_count else None, "field_count": field_count,
            "applied_rows": len(applied), "reasons": reasons, "notices": notices}


async def import_rows(db, wp_id: str, parsed: list[Mapping[str, Any]], fields: Fields,
                      tb_keys: Mapping[str, str]) -> dict[str, Any]:
    """读当前条目 → :func:`plan_import` → 经底稿 CAS 写入方写回（只 flush，提交由调用方负责）。"""
    from app.services.formula_runtime.adapters.workpaper import (
        RAW_CELL, OwnershipViolation, VersionConflict, WorkpaperMutationAdapter, _version_from_timestamp,
    )
    from app.services.formula_runtime.contracts import CanonicalFormulaTarget, FormulaMutation
    from app.routers.wp_render_strategies._d1_import_export._d1_cells import wp_project_id

    wp = uuid.UUID(str(wp_id))
    project_id = uuid.UUID(str(await wp_project_id(db, wp)))
    responses = await m._read_responses(db, wp)
    view, rows = synced_view(responses)
    plan = plan_import(view, rows, parsed, fields, tb_keys)
    writes = dict(plan["reasons"])
    final = view
    if plan["rows"] is not None:
        writes[m.ADJ_ROWS_KEY] = m.serialize_rows(plan["rows"], view)
        final = {**view, m.ADJ_ROWS_KEY: {"remark": writes[m.ADJ_ROWS_KEY], "conclusion": None}}
    if writes:
        # 底稿条目写入不按年度定位（适配器只校验底稿归属），year 记 0
        mutations = [FormulaMutation(
            target=CanonicalFormulaTarget(
                domain="workpaper", project_id=project_id, year=0, addr_id=f"D1/D1-1/{item}", wp_id=wp,
                locator={"wp_id": str(wp), "item": item, "cell": RAW_CELL, "storage_field": "remark"}),
            before_value=(responses.get(item) or {}).get("remark"), after_value=after,
            expected_version=(responses.get(item) or {}).get("version") or _version_from_timestamp(None),
        ) for item, after in writes.items()]
        try:
            await WorkpaperMutationAdapter(db).apply_many(mutations)
        except VersionConflict as exc:
            raise HTTPException(409, "D1-1 审定表刚被其他人修改，请刷新页面后重新导入") from exc
        except OwnershipViolation as exc:
            raise HTTPException(404, "底稿不存在") from exc
    notices = [*plan["notices"], *(m.replaced_notices(responses, final) if plan["rows"] is not None else [])]
    return {"applied_rows": plan["applied_rows"], "field_count": plan["field_count"], "notices": notices}
