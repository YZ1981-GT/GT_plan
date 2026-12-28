"""附注单元格 / 合计行的推送写入（从 ``engine.py`` 原样搬出，设计 ADR-9：engine 已超行数门，接线前先抽模块）。

另新增 R12 的兜底行选择 ``pick_fallback_total``：表里有「减：…准备」行时，账面余额合计（该行之前最近的汇总行）
与账面价值合计（最终合计）语义不同，科目余额对应前者 —— 原先一律拒绝兜底，账龄表主表的合计就一直空着。

搬出的四个函数逻辑未改；``record`` 由调用方注入（``engine._record_note``），避免与 engine 互相 import。
``ctx`` 只用到 ``skip``，按鸭子类型接收。

spec: note-table-structure-formula-pull-closure R12 · ADR-8 / ADR-9
"""
from __future__ import annotations

import dataclasses
import re
from typing import Any, Callable, Protocol

from app.services.formula_push import note_writer
from app.services.formula_push.js_compat import read_number
from app.services.formula_push.policy import Decision, decide_note
from app.services.formula_push.results import BLOCKED, PushItem
from app.services.formula_push.rules import PushRule, note_cell_addr

__all__ = ["PERIOD_LABELS", "SPLIT_FIELD_LABELS", "applicable_note_rows", "fallback_target", "find_provision_row",
           "find_total_by_label", "note_keep_reason",
           "pick_fallback_total", "push_contra_row", "push_note_cell", "push_note_total", "with_ownership"]

PERIOD_LABELS: dict[str, str] = {"end": "期末", "prior": "期初"}
#: 分「账面余额 / 减值准备 / 账面价值」三列写的字段：旧格式表（按列序存数）只认得出期末 / 期初金额列，这几列不按位置猜
SPLIT_FIELD_LABELS: dict[str, str] = {
    "end_gross": "期末账面余额", "end_impairment": "期末减值准备", "end_net": "期末账面价值",
    "prior_gross": "期初账面余额", "prior_impairment": "期初减值准备", "prior_net": "期初账面价值",
}
#: 「减：坏账准备 / 减：减值准备 / 减：存货跌价准备」这类备抵行：它之前是账面余额，之后的合计是账面价值
_PROVISION_RE = re.compile(r"^减[:：]\s*.{0,8}准备$")


class _SkipCtx(Protocol):
    result: Any

    def skip(self, rule_id: str, domain: str, kind: str, addr: str, reason: str) -> Any: ...


def with_ownership(table: note_writer.NoteTable, *, template_type: Any, section: str, table_key: str,
                   table_data: Any) -> note_writer.NoteTable:
    """把写入归属判定挂到定位到的表上：推送只写矩阵声明的审定主表格（spec formula-writer-ownership-and-stale §13）。

    ``section`` 用最终落笔的章节（按标题改投之后），``table_key`` 用规则表名（与矩阵、推送地址同一个名字）。
    """
    from app.services.note_write_ownership import PUSH_WRITER, WriteGate

    gate = WriteGate(PUSH_WRITER, template_type, section, table_data)
    return dataclasses.replace(table, ownership=gate, table_key=table_key)


def _blocked(ctx: _SkipCtx, rule: PushRule, addr: str, table: note_writer.NoteTable, row: dict,
             field_name: str, value: Any, current: Any) -> bool:
    """归属判定拒写 ⇒ 该格记 ``blocked`` 动作与结构化回报、不写，返回 True；放行（或未挂判定）返回 False。"""
    gate = table.ownership
    if gate is None:
        return False
    table_key = table.table_key or ""
    verdict = gate.check(table=table_key, field=gate.container, column=field_name)
    if verdict.allowed:
        return False
    entry = gate.record(verdict, table=table_key, field=f"table.cell:{field_name}",
                        row=note_writer.row_label(row) or None, incoming=value, current=current)
    ctx.result.items.append(PushItem(rule.rule_id, "note", "note", addr, BLOCKED, formula=value, current=current,
                                     reason=entry["reason"] if entry else verdict.code))
    if entry is not None:
        ctx.result.blocked_writes.append(entry)
    return True


#: 分组内合计的写法「分组标题›合计行名」：表里有多个同名合计行（递延所得税表资产段 / 负债段各有一个「小计」）时，
#: 取该分组标题行之后的第一个同名合计行
GROUP_TOTAL_SEP = "›"


def find_total_by_label(rows: Any, label: str) -> int | None:
    """分段合计表：按行名精确、唯一地对上合计行（不做包含匹配）；``分组标题›合计行名`` 取分组内的那一行。"""
    if GROUP_TOTAL_SEP in label:
        header, total = label.split(GROUP_TOTAL_SEP, 1)
        norm = lambda s: str(s or "").replace(" ", "").rstrip("：:")  # noqa: E731
        start = next((i for i, row in enumerate(rows) if isinstance(row, dict)
                      and norm(note_writer.row_label(row)) == norm(header)), None)
        if start is None:
            return None
        return next((i for i in range(start + 1, len(rows)) if isinstance(rows[i], dict)
                     and (rows[i].get("is_total") or rows[i].get("row_type") in ("total", "subtotal"))
                     and norm(note_writer.row_label(rows[i])) == norm(total)), None)
    hits = [
        index for index, row in enumerate(rows)
        if isinstance(row, dict) and (row.get("is_total") or row.get("row_type") == "total")
        and note_writer.row_label(row) == label
    ]
    return hits[0] if len(hits) == 1 else None


def applicable_note_rows(note_rows: list[dict], table: note_writer.NoteTable) -> list[dict]:
    """去掉只在附注明细行全空时才用的取数行（``only_when_note_blank``）。

    D1 底稿没有分类快照时只能把试算表数写进「合计」；附注明细行已有数（前端推过）时合计按明细重算，
    试算表兜底会把明细之和改成科目余额。
    """
    if not any(r.get("only_when_note_blank") for r in note_rows):
        return note_rows
    # 明细行全是 0 也算空（附注生成 / 离屏同步会把空格写成 0；2026-11-30 实测 八、4 两行全 0 ⇒ 合计被重算成 0）
    has_numbers = any(
        read_number(note_writer.read_cell(row, key, table.value_keys)[1]) not in (None, 0)
        for row in table.rows
        if isinstance(row, dict) and not (row.get("is_total") or row.get("row_type") in ("total", "subtotal"))
        for key in table.value_keys
    )
    return [r for r in note_rows if not r.get("only_when_note_blank")] if has_numbers else note_rows


def pick_fallback_total(rows: Any) -> tuple[int | None, str | None]:
    """明细行一个都没命中时，科目余额该写哪个合计行 → ``(行号, 不兜底的原因)``。

    - 只有一个汇总行：就是它（原行为）。
    - 有「减：…准备」行：它之前最近的汇总行是账面余额合计，科目余额（TB 余额是账面余额）写它；
      最终合计是账面价值，不写（国企账龄表 / 其他应收款账龄表就是这个形态，原先整表拒绝兜底 ⇒ 合计一直空着）。
    - 其余多汇总行（分段合计「一、账面原值合计 / … / 四、账面价值合计」）：哪一段由科目决定，引擎不知道 ⇒ 不兜底。
      2026-10-31 真库教训：按「最终合计」兜底把原值写进了账面价值合计（和平 八、26 应为 66,389,073.02）。
    """
    candidates = note_writer.total_row_candidates(rows)
    if not candidates:
        return None, None
    provision = next(
        (i for i, row in enumerate(rows)
         if isinstance(row, dict) and not (row.get("is_total") or row.get("row_type") == "total")
         and _PROVISION_RE.fullmatch(note_writer.row_label(row).replace(" ", ""))),
        None,
    )
    if provision is not None and not any(i < provision for i in candidates):
        # 底稿披露表写进来的「小 计」行没带 is_total（模板里是 subtotal）：账面余额合计就是「减：…准备」之前那一行
        # 「小计」。原先只剩最终合计一个候选 ⇒ 账面余额写进了账面价值合计（2026-11-30 实测 八、5 合计 623,025,343.06，
        # 报表应收账款 596,123,623.29），坏账准备行也因此不写。
        subtotal = [i for i, row in enumerate(rows[:provision])
                    if note_writer.row_label(row).replace(" ", "") == "小计"]
        if len(subtotal) == 1:
            return subtotal[0], None
    if len(candidates) == 1:
        return candidates[0], None
    provision = next(
        (i for i, row in enumerate(rows)
         if isinstance(row, dict) and not (row.get("is_total") or row.get("row_type") == "total")
         and _PROVISION_RE.fullmatch(note_writer.row_label(row).replace(" ", ""))),
        None,
    )
    if provision is not None:
        gross = [i for i in candidates if i < provision]
        if len(gross) == 1:
            return gross[0], None
    labels = "、".join(note_writer.row_label(rows[i]) or "（无名）" for i in candidates)
    return None, f"表里有 {len(candidates)} 个合计行（{labels}），不知道科目余额该写哪一行，不兜底"


def fallback_target(table: note_writer.NoteTable, note_rows: list[dict], rule: PushRule,
                    binding: Any) -> tuple[int | None, str | None]:
    """合计行兜底写哪一行（``pick_fallback_total``），另加一条：取数为 0、表里已有别的明细行 ⇒ 不兜底。

    几张底稿共用一张附注表（国企 八、9「其他应收款」：G2 应收利息 / G3 应收股利 / K1 其他应收款各写一行）时，
    本科目取数为 0 的行按实际内容出行不在表里，原先就把 0 当科目合计写进合计行，紧接着别的规则又按本表重算合计
    ⇒ 每次推送合计格都被写两遍（spec d5-d6-d7-formula-hub-linkage §10）。0 对合计没有贡献，不兜底也不重算。
    """
    single = hasattr(binding, "account_prefixes") and len(binding.account_prefixes) == 1
    source = next((r for r in note_rows if bool(r.get("is_total")) != single and not r.get("is_memo")), None)
    values = [read_number(source.get(key)) for f in rule.target.fields
              for key in [note_writer.NOTE_FIELDS[f][0]] if source is not None and source.get(f"{key}_resolved")]
    others = any(isinstance(row, dict) and not (row.get("is_total") or row.get("row_type") in ("total", "subtotal"))
                 and any(read_number(note_writer.read_cell(row, k, table.value_keys)[1]) not in (None, 0)
                         for k in table.value_keys)
                 for row in table.rows)
    if values and all(v in (None, 0) for v in values) and others:
        return None, "本科目取数为 0，表里已有其他明细行，合计按本表其他行计算"
    if table.table_key == '在建工程' and rule.rule_id in ('H2.note.main', 'H4.note.main'):
        return None, '在建工程与工程物资共用合计行，不能用单一科目余额覆盖'
    return pick_fallback_total(table.rows)


def find_provision_row(rows: Any) -> int | None:
    """表里唯一一行「减：…准备」（非合计行）的行号；没有或多于一行 ⇒ None。"""
    hits = [
        i for i, row in enumerate(rows or [])
        if isinstance(row, dict) and not (row.get("is_total") or row.get("row_type") in ("total", "subtotal"))
        and _PROVISION_RE.fullmatch(note_writer.row_label(row).replace(" ", ""))
    ]
    return hits[0] if len(hits) == 1 else None


def push_contra_row(
    ctx: _SkipCtx, *, rule: PushRule, section: str, table_name: str, table: note_writer.NoteTable,
    note_rows: list[dict], total_idx: int, paper: Any, record: Callable[..., None],
    note_addr_id: Callable[[str, str, str, str], str],
) -> bool:
    """科目余额兜底写进了账面余额合计（「减：…准备」之前那一行）时，把备抵科目（取数行 ``contra=True``）写进该备抵行。

    原先只写账面余额、备抵行留空 ⇒ 最终合计（账面价值）被附注公式算成「账面余额 − 空」，与报表净额不符
    （安徽 2025 八、5：合计 623,025,343.06，报表应收账款 596,123,623.29）。只在备抵行恰好一行、且在兜底合计行之后时写。
    """
    contra = [r for r in note_rows if r.get("contra")]
    index = find_provision_row(table.rows)
    if index is None or index <= total_idx:
        return False
    row = table.rows[index]
    label = note_writer.row_label(row) or "减：准备"
    finals = [i for i in note_writer.total_row_candidates(table.rows) if i > index]
    wrote = False
    for field_name in rule.target.fields:
        value_key, period = note_writer.NOTE_FIELDS[field_name]
        if contra:
            if not all(r.get(f"{value_key}_resolved") for r in contra):
                continue
            value = sum(float(r[value_key]) for r in contra)
            wrote |= push_note_cell(ctx, rule=rule, section=section,
                                    addr=note_cell_addr(rule, section, table_name, label, field_name), table=table, row=row,
                                    field_name=field_name, value=value, paper=paper, record=record)
        else:
            # 单科目没有备抵科目（预付款项 1123、长期股权投资 1511）：准备行不推，按附注里现有的准备数（空 = 0）算账面价值
            # （2026-11-30 实测 八、7 / 八、18 小计有数、合计一直空着）
            ok_p, provision, _ = note_writer.read_table_cell(table, row, field_name)
            if not ok_p:
                continue
            value = read_number(provision) or 0.0
        # 「减：…准备」之后唯一的最终合计 = 账面价值 = 账面余额合计 − 准备。兜底写了账面余额后不再重算合计，
        # 原先最终合计留着旧数（2026-11-30 实测 八、5 合计 623,025,343.06 ≠ 报表 596,123,623.29）
        ok, gross, _ = note_writer.read_table_cell(table, table.rows[total_idx], field_name)
        number = read_number(gross) if ok else None
        if len(finals) == 1 and number is not None:
            final = table.rows[finals[0]]
            wrote |= push_note_cell(
                ctx, rule=rule, section=section,
                addr=note_cell_addr(rule, section, table_name, note_writer.row_label(final) or "合计", field_name),
                table=table, row=final, field_name=field_name, value=round(number - value, 2), paper=paper,
                record=record)
    return wrote


def note_keep_reason(mode: str | None, decision: Decision) -> str | None:
    if not decision.kept:
        return None
    return "附注中该单元格被标记为锁定（或整节人工覆盖），保留原值" if mode == "locked" else \
        "附注中该单元格被标记为人工填写，保留原值"


def push_note_cell(
    ctx: _SkipCtx, *, rule: PushRule, section: str, addr: str, table: note_writer.NoteTable,
    row: dict, field_name: str, value: float, paper: Any, record: Callable[..., None],
) -> bool:
    ok, current, cell_mode = note_writer.read_table_cell(table, row, field_name)
    if not ok:
        period = note_writer.NOTE_FIELDS[field_name][1]
        detail = f"：{table.column_note}" if table.column_note else ""
        reason = f"附注表缺少「{PERIOD_LABELS[period]}」列{detail}"
        if field_name in SPLIT_FIELD_LABELS and isinstance(row.get("values"), list):
            reason = (f"附注表是旧格式（按列序存数），表头只认得出期末 / 期初金额列，找不到唯一的"
                      f"「{SPLIT_FIELD_LABELS[field_name]}」列，不按位置猜，附注保持原值")
        ctx.skip(rule.rule_id, "note", "note", addr, reason)
        return False
    if _blocked(ctx, rule, addr, table, row, field_name, value, current):
        return False
    mode = note_writer.external_mode(table.section_locked, cell_mode)
    decision = decide_note(formula_value=value, current_value=current, cell_mode=mode)
    if decision.writes:
        note_writer.write_table_cell(table, row, field_name, value)
    record(ctx, rule, section, addr, decision, value, current, paper, note_keep_reason(mode, decision))
    return decision.writes


def push_note_total(
    ctx: _SkipCtx, *, rule: PushRule, section: str, table_name: str, table: note_writer.NoteTable, paper: Any,
    record: Callable[..., None], note_addr_id: Callable[[str, str, str, str], str],
) -> bool:
    """合计 = 合计行之前各行之和（人工行一并计入）；上方各行这一列都没有数则不重算（不写 0）。"""
    index = note_writer.find_total_row(table.rows)
    if index is None:
        return False
    total_row = table.rows[index]
    label = note_writer.row_label(total_row) or "合计"
    wrote = False
    for field_name in rule.target.fields:
        _, period = note_writer.NOTE_FIELDS[field_name]
        ok, current, cell_mode = note_writer.read_table_cell(table, total_row, field_name)
        if not ok:
            continue
        value = note_writer.total_formula(table.rows, index, note_writer.cell_key(table, field_name),
                                          table.value_keys)
        addr = note_cell_addr(rule, section, table_name, label, field_name)
        if value is None:
            ctx.skip(rule.rule_id, "note", "note", addr,
                     f"合计行「{label}」上方各行这一列都没有数，合计不按 0 重算，附注保持原值")
            continue
        if _blocked(ctx, rule, addr, table, total_row, field_name, value, current):
            continue
        mode = note_writer.external_mode(table.section_locked, cell_mode)
        decision = decide_note(formula_value=value, current_value=current, cell_mode=mode)
        if decision.writes:
            note_writer.write_table_cell(table, total_row, field_name, value)
            wrote = True
        record(ctx, rule, section, addr, decision, value, current, paper, note_keep_reason(mode, decision))
    return wrote
