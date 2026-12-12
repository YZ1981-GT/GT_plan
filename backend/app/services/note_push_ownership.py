"""附注主表格的权威源交接：公式推送写过的格，披露同步写入后保持推送值（spec note-pull-followup-closure R3 / ADR-3）。

披露同步（底稿披露 Tab → ``sync-from-workpaper`` / HTML 入口）按表整表替换行，公式推送按格写，原先后写的赢：先推送、
再保存底稿披露 Tab，试算表审定数就被披露 Tab 里发布前的底稿数覆盖，下一次推送又改回来（来回翻）。交接规则：

- 推送最近一次写入 / 核对一致（推送状态 ``auto``、有推送值）的格归推送：同步写入后恢复推送值，逐格回报 ``push_kept``
  （前端提示「以试算表审定数为准」）；
- 合计格分两种（与引擎同口径）：表里还有推送写的数据格 ⇒ 合计是推送按本表重算的，只在本次恢复了数据格时按本表重算
  （``note_writer.total_formula``，与 ``_push_note_total`` 同一函数，按 ``note_total_terms`` 构成：「小计 − 减：坏账准备」）；
  表里只有合计格是推送写的 ⇒ 合计行兜底写入的科目合计，与数据格一样恢复推送值；推送写了「小计」（账龄段空时兜底写的
  科目余额）⇒ 小计与数据格一样恢复，合计构成里直接用这一格、不按空的账龄段重算；
- 整节人工覆盖（``_manual_override``）不动；规则已删除 / 本项目停用的推送状态不认（2026-10-27 删除的子表规则在真库留有
  状态）；同一期间对应多个字段的规则（D1 主表六字段）无法从地址还原字段，不恢复；同名行有两行以上、找不到行的不恢复。

只改调用方传入的 ``table_data``，不提交。
"""
from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Iterable
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.formula_push import note_writer
from app.services.formula_push.policy import values_equal
from app.services.formula_push.rules import NOTE_FIELD_SEP

__all__ = ["note_addr_field", "parse_note_addr", "period_fields", "reapply_pushed_cells"]


def note_addr_field(addr: str) -> str | None:
    """多列规则地址带的字段（``…/合计.end#end_provision`` → ``end_provision``）；不带 ⇒ None。"""
    if not isinstance(addr, str) or NOTE_FIELD_SEP not in addr:
        return None
    return addr.split(NOTE_FIELD_SEP, 1)[1] or None


def period_fields(rule: Any, period: str, addr: str) -> list[str]:
    """推送状态这一格对应的规则字段：地址带字段 ⇒ 就是它；否则该期间的全部字段（多于一个 ⇒ 无法还原）。"""
    field = note_addr_field(addr)
    fields = [f for f in rule.target.fields if note_writer.NOTE_FIELDS.get(f, ("", ""))[1] == period]
    return [field] if field in fields else ([] if field else fields)


def parse_note_addr(addr: str) -> tuple[str, str, str, str] | None:
    """``note://五、1/货币资金/库存现金.end`` → (章节, 表名, 行名, 期间)；不是附注地址返回 None。"""
    if not isinstance(addr, str) or not addr.startswith("note://"):
        return None
    addr = addr.split(NOTE_FIELD_SEP, 1)[0]  # 多列规则的字段后缀见 note_addr_field
    body, _, period = addr[len("note://"):].rpartition(".")
    section, _, rest = body.partition("/")
    table, _, label = rest.rpartition("/")
    if not (section and table and period in ("end", "prior")):
        return None
    return section, table, label, period


def _note_table(table_data: dict, table: str) -> note_writer.NoteTable | None:
    """与推送写入同一张表视图（``note_writer.locate_table``）：列键 + 规则字段 → 实际列的映射（``field_keys``）。

    🔴 原先只取 ``_sub_table_columns`` 的键、按规则字段名（``end_amount``）直接读写：子表列是中文键（「期末余额」）时
    读到 None、恢复值写进编辑器不显示的 ``end_amount``，表里看得见的合计仍是底稿披露表的 0 ⇒ 下一次推送又写一遍
    （统一刷新每次重写约 48 个附注合计格；spec d5-d6-d7-formula-hub-linkage §10）。
    """
    nt, _reason = note_writer.locate_table(table_data, table, exact=True)
    return nt


def _cell_key(nt: note_writer.NoteTable, field: str) -> str | None:
    return note_writer.cell_key(nt, field)


def _is_total(row: Any) -> bool:
    return isinstance(row, dict) and bool(row.get("is_total") or row.get("row_type") == "total")


def _is_subtotal(row: Any) -> bool:
    return isinstance(row, dict) and (row.get("row_type") == "subtotal" or "小计" in _norm(note_writer.row_label(row)))


def _norm(text: Any) -> str:
    return "".join(str(text or "").split())


def _locate(rows: list, label: str) -> int | None:
    """推送地址里的行名 → 行号。合计行按去空白的行名唯一对上（「合  计」与「合计」）；数据行与引擎找行同一函数。"""
    totals = [i for i, r in enumerate(rows) if _is_total(r) and _norm(note_writer.row_label(r)) == _norm(label)]
    if len(totals) == 1:
        return totals[0]
    return note_writer.find_row(rows, [label]) if label else None


def _sub_table_key(table_data: Mapping[str, Any], sub: Mapping[str, Any], table: str, rule_id: str) -> str:
    """推送地址表名 → 章节里实际的子表键，与 ``note_writer.locate_table`` 同口径：精确命中优先；主表规则再按
    ``_main_sub_table_name`` 映射；子表规则（``.note.subtable_``）只认精确同名。"""
    if table in sub or ".note.subtable_" in str(rule_id):
        return table
    return note_writer._main_sub_table_name(table_data, sub, table) or table


async def _owned_states(db: AsyncSession, project_id: UUID, year: int, section: str | None) -> list[Any]:
    """推送写定（状态 auto、有推送值）的附注格；``section=None`` 取本项目年度全部章节（批量写入一次查完）。"""
    from app.models.formula_push_models import FormulaPushState

    where = [
        FormulaPushState.project_id == project_id,
        FormulaPushState.year == year,
        FormulaPushState.domain == "note",
        FormulaPushState.state == "auto",
        FormulaPushState.last_pushed_value.is_not(None),
    ]
    if section is not None:
        where.append(FormulaPushState.note_section == section)
    return list((await db.execute(sa.select(FormulaPushState).where(*where))).scalars().all())


async def reapply_pushed_cells(
    db: AsyncSession, *, project_id: UUID, year: int, section: str, table_data: dict, touched: Iterable[str],
    gate: Any = None,
) -> list[dict[str, Any]]:
    """把本次同步写过的表里、推送拥有的格恢复为推送值；返回逐格差异（``kind``：cell / fallback_total / total）。

    ``gate``（``note_write_ownership.WriteGate``，底稿披露同步传入）：治理域内只恢复矩阵声明归推送的格，并把每一格记进
    ``gate.blocked_writes``（底稿披露同步对这一格的写入被拒）；域外与不传时沿用 ADR-3 交接（推送写定即归推送）。
    """
    sub = table_data.get("sub_table_data")
    touched = {str(t) for t in touched}
    if not (isinstance(sub, dict) and touched) or note_writer.detect_manual_override(table_data):
        return []
    # 推送地址里的表名是规则表名：主表规则多写章节名（「无形资产」），实际子表键是模板表名（「无形资产情况」）——
    # 推送写入时 ``locate_table`` 按 ``_main_sub_table_name`` 映射过去，这里必须同口径，否则同步后不恢复、附注退回底稿值
    states = [(s, key) for s in await _owned_states(db, project_id, year, section)
              if (parsed := parse_note_addr(s.addr_id))
              and (key := _sub_table_key(table_data, sub, parsed[1], s.rule_id)) in touched]
    if not states:
        return []
    from app.services.formula_settings.push_settings import effective_push_rules

    rules, _issues = await effective_push_rules(db, project_id)
    rule_of = {r.rule_id: r for r in rules}

    # (表, 行号, 字段, 期间, 行名, 推送值)；合计格单列
    cells: list[tuple[str, int, str, str, str, Any]] = []
    totals: list[tuple[str, int, str, str, str, Any]] = []
    for state, table in states:
        _sec, _addr_table, label, period = parse_note_addr(state.addr_id)
        rule = rule_of.get(state.rule_id)
        rows = sub.get(table)
        # 有效规则清单逐条保留停用（status=disabled）/ 失效（invalid）的规则，只认 active（与引擎「本次会推」同口径）
        if rule is None or rule.status != "active" or not isinstance(rows, list):
            continue
        fields = period_fields(rule, period, state.addr_id)
        index = _locate(rows, label)
        if len(fields) != 1 or index is None:
            continue
        # 归属矩阵按规则表名登记（与推送写入时 ``with_ownership(table_key=规则表名)`` 同一个名字）；子表键可能是
        # 模板表名（「无形资产」→「无形资产情况」），按子表键查恒查不到 ⇒ 八、27 等主表合计从不恢复
        if gate is not None and not gate.protects_pushed(_addr_table, fields[0]):
            continue  # 治理域内矩阵没有声明这一格归推送：按基础条目归底稿披露同步，不恢复
        # 推送只写最终合计（``_push_note_total``）；写了「小计」的是兜底写入的科目合计 ⇒ 与数据格一样恢复
        (totals if _is_total(rows[index]) and not _is_subtotal(rows[index]) else cells).append(
            (table, index, fields[0], period, label, state.last_pushed_value))
    data_tables = {c[0] for c in cells}
    # 推送写定的小计在合计构成里直接用格里的数（「合计 = 小计 − 减：坏账准备」，不按空的账龄段重算小计）
    pinned: dict[tuple[str, str], list[int]] = {}
    for table, index, field, *_rest in cells:
        if _is_subtotal(sub[table][index]):
            pinned.setdefault((table, field), []).append(index)

    kept: list[dict[str, Any]] = []
    restored: set[str] = set()

    views: dict[str, note_writer.NoteTable | None] = {}

    def view(table: str) -> note_writer.NoteTable | None:
        if table not in views:
            views[table] = _note_table(table_data, table)
        return views[table]

    def restore(table: str, index: int, field: str, period: str, label: str, pushed: Any, kind: str) -> None:
        nt = view(table)
        if nt is None:
            return
        row = nt.rows[index]
        ok, incoming, _mode = note_writer.read_table_cell(nt, row, field)
        if not ok or values_equal(incoming, pushed):
            return
        note_writer.write_table_cell(nt, row, field, pushed)
        restored.add(table)
        kept.append({"table": table, "row": label, "period": period, "field": field, "kind": kind,
                     "pushed": pushed, "incoming": incoming})

    for cell in cells:
        restore(*cell, kind="cell")
    for table, index, field, period, label, pushed in totals:
        if table not in data_tables:  # 合计行兜底写入的科目合计
            restore(table, index, field, period, label, pushed, kind="fallback_total")
    for table, index, field, period, label, _pushed in totals:
        if table in data_tables and table in restored:  # 推送按本表重算的合计：恢复了数据格才重算
            nt = view(table)
            if nt is None:
                continue
            ok, incoming, _mode = note_writer.read_table_cell(nt, nt.rows[index], field)
            total = note_writer.total_formula(nt.rows, index, _cell_key(nt, field), nt.value_keys,
                                              pinned.get((table, field), ()))
            # 上方各行这一列都没有数 ⇒ 不重算（与 ``_push_note_total`` 同口径，不写 0）
            if ok and total is not None and not values_equal(incoming, total):
                note_writer.write_table_cell(nt, nt.rows[index], field, total)
                kept.append({"table": table, "row": label, "period": period, "field": field, "kind": "total",
                             "pushed": total, "incoming": incoming})
    if gate is not None and gate.governed:
        from app.services.note_write_ownership import FIELD_SUB_TABLE

        for item in kept:  # 每一格都是底稿披露同步被拒的写入（运行时对拍：底稿值 incoming / 保留的推送值 pushed）
            gate.record(gate.check(table=item["table"], field=FIELD_SUB_TABLE, column=item["field"], pushed=True),
                        table=item["table"], field=f"table.cell:{item['field']}", row=item["row"],
                        incoming=item["incoming"], kept=item["pushed"], kind=item["kind"])
    return kept
