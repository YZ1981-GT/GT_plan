"""一致性门禁科目响应装配：科目主底稿 + 同组件子底稿的历史数据，只读。

各循环门禁伴生模块的 ``_load_entries`` 都调 :func:`load_subject_entries`，口径与写入方一致
（``wp_account_host``：同组件子底稿打开即转主底稿，自动写入只落主底稿）。
"""
from __future__ import annotations

from typing import Any, Mapping
from uuid import UUID

import sqlalchemy as sa


def _is_merged_sub(sub_code: str, code: str, overrides: Mapping[str, str]) -> bool:
    """子底稿的数据是否算本科目的：同科目、与主底稿同一组件、不是按页签各存一张底稿的整册。"""
    from app.services.c_class_trim_profile import account_of_table
    from app.services.wp_account_host import is_per_sheet_bundle, same_account_component

    return (account_of_table(sub_code) == code
            and same_account_component(sub_code, code, dict(overrides))
            and not is_per_sheet_bundle(sub_code, dict(overrides)))


async def load_subject_entries(
    db: Any, project_id: UUID, code: str,
) -> tuple[Mapping[str, Any] | None, str]:
    """读取科目 ``code`` 的 checklist 响应 ``{item_id: remark}``；返回 ``(entries, reason)``。

    - 主底稿：同项目、``wp_code = code``、未删除、最近更新的一张（与 ``wp_account_host._host_id`` 同口径）；
    - 子底稿：``code-%`` 里与主底稿同组件、非整册、未整张裁剪的，只补主底稿没有的键（子底稿打开即转主底稿
      之前写下的历史数据；不同组件的子底稿如 F2 监盘册各按自己的数据渲染，不并入）。没有主底稿时写入方
      ``host_workpaper_id`` 原样写子底稿、页面也不转 ⇒ 这些子底稿的数据照样算本科目的。

    reason 文案是 ``_impl`` 分支判定的契约（结构性不可用以「底稿」/「已裁剪或删除」结尾）：
    ``本项目没有 {code} 底稿`` / ``{code} 底稿已裁剪或删除`` / ``{code} 底稿还没有任何核对表响应（未编制）``。
    """
    from app.services.sheet_trim_state import try_load_workpaper_trim_judge
    from app.services.wp_code_override_loader import load_wp_code_overrides

    papers = (await db.execute(sa.text(
        "WITH ranked AS ("
        " SELECT wp.id, upper(wi.wp_code) AS wp_code,"
        " row_number() OVER (PARTITION BY upper(wi.wp_code)"
        "  ORDER BY wp.updated_at DESC NULLS LAST, wp.id DESC) AS rn"
        " FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id"
        " WHERE wp.project_id = :pid AND wi.project_id = :pid"
        " AND COALESCE(wp.is_deleted, false) = false AND COALESCE(wi.is_deleted, false) = false"
        " AND (upper(wi.wp_code) = :code OR upper(wi.wp_code) LIKE :prefix)"
        ") SELECT id, wp_code FROM ranked WHERE rn = 1"
    ), {"pid": str(project_id), "code": code, "prefix": f"{code}-%"})).all()
    main = next((str(wp_id) for wp_id, wp_code in papers if wp_code == code), None)
    overrides = load_wp_code_overrides()
    subs = sorted((wp_code, str(wp_id)) for wp_id, wp_code in papers
                  if wp_code != code and _is_merged_sub(wp_code, code, overrides))
    # 整张裁剪判定与 QC / 归档同一口径（sheet_trim_state.trimmed_workpaper_ids 的按编码版）；判定对象按会话缓存，
    # 每个科目不再多一次查询。读不到判定按未裁剪（不少报）
    judge = await try_load_workpaper_trim_judge(db, project_id) if (main or subs) else None

    def trimmed(wp_code: str) -> bool:
        return judge is not None and judge.is_trimmed(wp_code)

    kept = [wp_id for wp_code, wp_id in subs if not trimmed(wp_code)]
    if main is not None and trimmed(code):
        return None, f"{code} 底稿已裁剪或删除"
    if main is None and not kept:
        has_index = subs or (await db.execute(sa.text(
            "SELECT 1 FROM wp_index WHERE project_id = :pid AND COALESCE(is_deleted, false) = false"
            " AND upper(wp_code) = :code LIMIT 1"
        ), {"pid": str(project_id), "code": code})).scalar_one_or_none()
        return (None, f"{code} 底稿已裁剪或删除") if has_index else (None, f"本项目没有 {code} 底稿")

    entries: dict[str, Any] = {}
    for wp_id in [*kept, *([main] if main else [])]:  # 主底稿最后写，同键覆盖
        rows = (await db.execute(sa.text(
            "SELECT item_id, remark FROM checklist_responses WHERE wp_id = :wp_id"
        ), {"wp_id": wp_id})).all()
        entries.update({r.item_id: r.remark for r in rows if r.remark is not None})
    if not entries:
        return None, f"{code} 底稿还没有任何核对表响应（未编制）"
    return entries, ""
