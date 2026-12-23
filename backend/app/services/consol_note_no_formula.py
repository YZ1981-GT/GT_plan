"""合并附注「按公式填入」遇到没有合并附注公式的章节（PHASE3A 报告 C2 (a)，2026-12-22）。

缺陷：本次一个公式格都没有时，``fill_by_formula`` 照样打 ``_last_write_source='formula'``、清待更新、用空快照覆盖
``last_formula_value`` 并回报 persisted ⇒ 种子被删之前旧公式写下的数，每次推送都被标成「已刷新」；``retired_cells``
只认「上次快照里有、这次没有」的格，快照早已是空的，也清不掉（重庆医药集团 20 个章节，11 个与合并数不一致）。

现行：本次没有公式格、也没有已撤销公式要清理（``retired`` 为空）⇒ ``skip_no_formula`` 返回 ``skipped_no_formula``：
不改行数据、不打来源标记、不覆盖公式值快照、没有已保存行时不建行；只按已保存内容定待更新状态 ——

- 有与模板不同、又不是人工保护格的数值格 ⇒ 置待更新，原因 ``no_formula``（「本章节没有合并附注公式，现有数字未随合并
  刷新」）。人工保护格（``manual_cells`` / ``locked_cells``）是用户自己录的数，同有公式章节「保留手工值、照样清待更新」的
  口径；而且手工保存不清待更新（``save_scoped_note_record`` 只改 data），算进来会让手工录数的章节每次推送后永远待更新；
- 只有模板内容 ⇒ 照旧清待更新（推送先把全部行标了待更新，空表不该一直挂着）；
- 从单体附注拉来的行（``PULLED_SOURCES``）不动：数字随重新汇总更新，不归公式管。后台刷新在更早的 ``kept_pulled``
  分支就返回了，这里只会遇到手动「按公式填入」。

章节咨询锁（``_lock_note_section``，事务级）由调用方在读记录前取得，随调用方事务结束释放；本模块只 flush 不 commit，
只经 ``consol_note_stale_state`` 改传入记录的待更新三列，由已登记的写入方 ``fill_by_formula`` 调用。
"""

from __future__ import annotations

import copy
from collections.abc import Collection, Mapping, Sequence
from typing import Any
from uuid import UUID

NO_FORMULA_STATUS = "skipped_no_formula"
_REASON = "本章节没有合并附注公式，未刷新"


def has_numbers_beyond_template(
    rows: Sequence[Any], template_rows: Sequence[Any], width: int, protected: Collection[tuple[int, int]] = (),
) -> bool:
    """已保存行里有没有与模板不同的数值格（第 0 列是行名、``protected`` 里的已保存坐标，都不看）。

    行按项目名对到模板行（``row_correspondence``：同名按出现次序，对不上按位置）；模板里没有对应行的已保存行（插入的行）
    每个数值格都算不同。数值格 = ``to_decimal`` 认得出金额（「X.XX」「xx」「—」这类占位与文字不算），与模板同格按分比较
    （``amount_equal``）。
    shortcut: 单元格先经 ``_row_to_list`` 转成文本，带元数据的 dict 单元格认不出金额、按非数值处理；合并附注行现只存文本
    单元格，若改存 dict 单元格须改为直接读原值。
    """
    from app.services.consol_note_formula_service import _row_to_list
    from app.services.consol_note_table_totals import amount_equal, row_correspondence, to_decimal

    template = [_row_to_list(row, width) for row in template_rows]
    stored = [_row_to_list(row, width) for row in rows]
    template_of = {saved: i for i, saved in row_correspondence([t[0] if t else "" for t in template], stored).items()}
    blank = [""] * width
    for j, row in enumerate(stored):
        base = template[template_of[j]] if j in template_of else blank
        if any((j, c) not in protected and to_decimal(row[c]) is not None and not amount_equal(row[c], base[c])
               for c in range(1, width)):
            return True
    return False


async def skip_no_formula(
    db: Any, record: Any, data: Mapping[str, Any], table: Mapping[str, Any], breakdown: Mapping[str, Any],
    project_id: UUID, section_id: str, node_key: str | None,
) -> dict:
    """没有合并附注公式的章节：不填数，只按已保存内容定待更新状态（见模块说明）。返回值与 ``fill_by_formula`` 同形。"""
    from app.services.consol_note_formula_service import PULLED_SOURCES, record_write_source
    from app.services.consol_note_protection import protected_cells
    from app.services.consol_note_stale_state import ConsolNoteStaleSource, clear_stale, mark_stale

    headers = data.get("headers") or table.get("headers") or []
    rows = data.get("rows") if isinstance(data.get("rows"), list) and data.get("rows") else table.get("rows") or []
    marked = False
    if record is not None and record_write_source(record) not in PULLED_SOURCES:
        protected = protected_cells(record, data)   # 调用方已按同一份 data 解析过，不会再抛元数据错误
        if has_numbers_beyond_template(rows, table.get("rows") or [], len(headers), protected):
            mark_stale(record, ConsolNoteStaleSource.NO_FORMULA)
            marked = True
        else:
            clear_stale(record)
        await db.flush()
    node = getattr(record, "node_key", node_key)
    return {
        "project_id": str(project_id),
        "year": breakdown["year"],
        "section_id": section_id,
        "node_key": node,
        "legacy_null": node is None,
        "template_type": breakdown["template_type"],
        "status": NO_FORMULA_STATUS,
        "record_id": str(record.id) if record is not None and record.id else None,
        "reason": _REASON + ("；表内有与模板不同的数字，已标待更新" if marked else ""),
        "stale_marked": marked,
        "filled": [],
        "kept_manual": [],
        "kept_manual_count": 0,
        "blank": [],
        "cleared": [],
        "is_stale": bool(getattr(record, "is_stale", False)),
        # 没有已保存行时 headers / rows 来自模板缓存（consol_note_tables 不许调用方改返回值）⇒ 交出副本
        "data": {**data, "headers": copy.deepcopy(headers), "rows": copy.deepcopy(rows)},
    }


__all__ = ["NO_FORMULA_STATUS", "has_numbers_beyond_template", "skip_no_formula"]
