"""合并附注明细映射工作台 —— Excel 空模板 / 半成品导出与导入解析（spec consol-note-mapping-workbench 任务 7 / R6）。

工作簿：「说明」「表对应」「行对应」三个可见表 + 隐藏的「选项清单」（合并表、目标行下拉的来源）。
企业节点、表名键、分组键是定位用的技术列（隐藏），用户只改「合并表」「处理方式」「目标行」「忽略原因」。
不含金额（导出面登记为 template 分类）。导入只解析与校验，返回差异预览，不落库（R6.3）。
"""
from __future__ import annotations

from hashlib import sha256
from io import BytesIO
from json import dumps
from typing import Any

__all__ = ["MATCH_LABELS", "build_workbook", "parse_workbook", "ImportFormatError"]

SHEET_INFO, SHEET_TABLES, SHEET_ROWS, SHEET_LISTS = "说明", "表对应", "行对应", "选项清单"
TABLE_HEADERS = ["企业节点", "企业名称", "单体章节", "单体表名", "同名第几张", "表名键", "合并表", "匹配方式"]
ROW_HEADERS = ["企业节点", "企业名称", "单体表名", "表名键", "同名第几张", "分组键", "所在分组", "组内序号", "行名",
               "合并表", "处理方式", "目标行", "忽略原因", "匹配方式", "置信度"]
_SOURCE_MARK = "来源表结构标识"
_HIDDEN = {"企业节点", "表名键", "分组键", _SOURCE_MARK}
_CONTEXT_MARK = "工作台校验信息 v1"
ACTION_LABELS = {"map": "固定映射", "map_merge": "固定映射", "float": "浮动保留", "ignore": "忽略"}
_ACTIONS = {"映射": "map", "固定映射": "map", "浮动保留": "float", "忽略": "ignore"}
MATCH_LABELS = {
    "confirmed": "已确认", "template": "规则模板", "static_map": "章节映射", "name_exact": "表名相同",
    "title_path": "标题相近", "title_similar": "标题相似", "manual": "手工",
    "exact": "行名相同", "alias": "别名", "global_alias": "通用别名", "exact_id": "下推行", "aging_bucket": "账龄区间",
    "history": "历史规则", "previous_year": "上年规则", "fuzzy": "模糊", "position": "按位置", "total_row": "合计行",
    "total_ignored": "合计 / 小计忽略",
}
_SEP = "｜"
_INFO_LINES = [
    "合并附注明细对应规则模板",
    "1.「表对应」：每行是一家企业单体附注里的一张表，在「合并表」列下拉选它对应的合并附注表；留空 = 不对应。",
    "   一张单体表要对应多张合并表时，复制该行再选另一张合并表。同一企业的一张合并表只能对应一张单体表。",
    "2.「行对应」：每行是单体表里的一行，「合并表」须与该表在「表对应」里选的一致；「处理方式」选固定映射、浮动保留或忽略。",
    "   固定映射须选本合并表的目标行；浮动保留不填目标行；忽略时可写忽略原因。",
    "   多行映射到同一目标行时自动按合并映射累加。",
    "3. 灰色隐藏列（企业节点 / 表名键 / 分组键）用于定位，请勿修改或删除。",
    "4. 导入后先显示差异预览，确认后才放进工作台草稿；在工作台点「确认映射」才真正生效。",
]


class ImportFormatError(ValueError):
    """工作簿结构不对（缺表 / 缺列），整份拒收。"""


def target_option(target: dict[str, Any]) -> str:
    return f"{target['consol_section_id']}{_SEP}{target.get('title', '')}"


def row_option(target: dict[str, Any], index: int, row: dict[str, Any]) -> str:
    group = f"（{row['group_label']}）" if row.get("group_label") else ""
    return f"{target['consol_section_id']}{_SEP}{index + 1}. {row.get('canonical_name', '')}{group}"


def _source_tables(data: dict[str, Any]):
    for entity in data.get("entities") or []:
        if entity.get("status") != "found":
            continue
        for section in entity.get("sections") or []:
            for table in section.get("tables") or []:
                yield entity, section, table


def _sheet(wb: Any, title: str, headers: list[str]) -> Any:
    from openpyxl.styles import Font, PatternFill

    ws = wb.create_sheet(title)
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)
        if cell.value in _HIDDEN:
            cell.fill = PatternFill("solid", fgColor="DDDDDD")
    for idx, name in enumerate(headers, start=1):
        letter = ws.cell(row=1, column=idx).column_letter
        ws.column_dimensions[letter].width = 28 if name in ("单体表名", "合并表", "目标行", "行名", "所在分组") else 12
        ws.column_dimensions[letter].hidden = name in _HIDDEN
    ws.freeze_panes = "A2"
    return ws


def _validation(ws: Any, column: str, formula: str, last_row: int) -> None:
    from openpyxl.worksheet.datavalidation import DataValidation

    dv = DataValidation(type="list", formula1=formula, allow_blank=True, showErrorMessage=True,
                        errorTitle="不在选项里", error="请从下拉选项里选择")
    ws.add_data_validation(dv)
    dv.add(f"{column}2:{column}{max(last_row, 2)}")


def _mapping_baseline(data: dict[str, Any], key: str) -> list[dict[str, Any]]:
    draft = (data.get("draft") or {}).get("payload") or {}
    value = draft.get(key)
    return value if isinstance(value, list) else (data.get(key) or [])


def _digest(value: Any) -> str:
    return sha256(dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _table_ref(entity, table):
    return entity["node_key"], table["table_key"], int(table["ordinal"])


def _source_mark(entity, section, table):
    return _digest([entity.get("project_id"), section.get("note_section"), table.get("name"),
                    table.get("heading_path"), table.get("headers"), table.get("column_paths")])


def _scope(data):
    return [data.get(k) for k in ("project_id", "year", "node_key", "consol_parent")]


def _template_mark(data):
    targets = [[t["consol_section_id"], t.get("template_version_id"), t.get("headers"), t.get("template_rows")]
               for t in data.get("targets") or []]
    return _digest([data.get("template_type"), sorted(targets, key=lambda t: t[0])])


def _table_key(mapping):
    return mapping["entity_node_key"], mapping["consol_section_id"]


def _table_value(mapping):
    return mapping["source_table_key"], int(mapping["source_table_ordinal"])


def _row_key(row):
    return (*_table_key(row), *_table_value(row), row["source_label"], row["source_group"],
            int(row["source_group_occurrence"]))


def _row_value(row):
    action = row["mapping_action"]
    return (_ACTIONS.get(ACTION_LABELS.get(action)) or action, row.get("target_row_id") or None,
            (row.get("ignore_reason") or "导入：忽略") if action == "ignore" else None)


def _baseline(data):
    return ([m for m in _mapping_baseline(data, "table_mappings") if m.get("match_type") != "unmatched"],
            [r for r in _mapping_baseline(data, "row_mappings") if r.get("mapping_action")])


def _baseline_mark(data):
    tables, rows = _baseline(data)
    confirmed = sorted([_table_key(m), _table_value(m), m.get("source_note_section") or ""]
                       for m in data.get("confirmed_table_mappings", []))
    return _digest([
        confirmed,
        sorted(dumps(r, ensure_ascii=False) for r in data.get("confirmed_row_mappings", [])),
        sorted([_table_key(m), _table_value(m), m.get("source_note_section") or ""] for m in tables),
        sorted(([_row_key(r), _row_value(r)] for r in rows), key=lambda r: dumps(r, ensure_ascii=False)),
    ])


def _check_scope(data):
    if data.get("scope_valid") is False:
        raise ImportFormatError("所选企业节点已失效，请重新选择工作台范围")


def _check_workbook_context(data, wb):
    if SHEET_INFO not in wb.sheetnames:
        return
    info = wb[SHEET_INFO]
    if info["B1"].value != _CONTEXT_MARK:
        return  # 旧模板没有版本字段，仍逐行按当前身份校验
    if info["C1"].value != dumps(_scope(data), ensure_ascii=False):
        raise ImportFormatError("工作簿所属项目、年度、企业范围或科目已变化，请重新导出模板")
    if info["D1"].value != _template_mark(data):
        raise ImportFormatError("合并表或目标行模板版本已变化，请重新导出模板")
    if info["E1"].value and info["E1"].value != _baseline_mark(data):
        raise ImportFormatError("导出后已保存的对应发生变化，请重新导出半成品并核对")


def build_workbook(data: dict[str, Any], *, kind: str) -> bytes:
    """``kind="blank"`` 只有来源与选项；``"prefilled"`` 另带当前表对应 / 行对应（含预设）与匹配方式、置信度。"""
    from openpyxl import Workbook
    from openpyxl.utils import get_column_letter
    from openpyxl.workbook.defined_name import DefinedName

    _check_scope(data)
    prefilled = kind == "prefilled"
    targets = {t["consol_section_id"]: t for t in data.get("targets") or []}
    wb = Workbook()
    info = wb.active
    info.title = SHEET_INFO
    for line in [*_INFO_LINES, "", f"科目：{data.get('consol_parent', '')}",
                 f"类型：{'半成品（含当前对应与预设）' if prefilled else '空模板'}"]:
        info.append([line])
    info.column_dimensions["A"].width = 110
    if data.get("project_id") is not None:
        info.append([f"项目：{data['project_id']} · 年度：{data['year']} · 范围：{data.get('node_key') or '整棵企业树'}"])
    for col, value in enumerate((_CONTEXT_MARK, dumps(_scope(data), ensure_ascii=False), _template_mark(data),
                                 _baseline_mark(data) if prefilled else None), start=2):
        info.cell(1, col, value)
        info.column_dimensions[get_column_letter(col)].hidden = True

    lists = wb.create_sheet(SHEET_LISTS)
    target_opts = [target_option(t) for t in targets.values()]

    def named_range(name, column, first, last):
        wb.defined_names.add(DefinedName(name, attr_text=f"'{SHEET_LISTS}'!${column}${first}:${column}${last}"))

    named_range("WbEmpty", "E", 1, 1)
    row_start = 1
    for i, target in enumerate(targets.values(), start=1):
        lists.cell(row=i, column=1, value=target_option(target))
        template_rows = target.get("template_rows") or []
        name = f"WbTargetRows_{i}" if template_rows else "WbEmpty"
        lists.cell(row=i, column=4, value=name)
        if template_rows:
            for index, row in enumerate(template_rows):
                lists.cell(row=row_start + index, column=2, value=row_option(target, index, row))
            named_range(name, "B", row_start, row_start + len(template_rows) - 1)
            row_start += len(template_rows)
    named_range("WbTargets", "A", 1, max(len(target_opts), 1))
    named_range("WbTargetRanges", "D", 1, max(len(target_opts), 1))
    named_range("WbActions", "C", 1, 3)
    for i, label in enumerate(("固定映射", "浮动保留", "忽略"), start=1):
        lists.cell(row=i, column=3, value=label)
    lists.sheet_state = "hidden"

    sources, duplicates = _source_index(data)
    mapped: dict[tuple, list[dict[str, Any]]] = {}
    decisions: dict[tuple, dict[str, Any]] = {}
    if prefilled:
        saved_tables, saved_rows = _baseline(data)
        for m in saved_tables:
            ref = (m["entity_node_key"], *_table_value(m))
            hit = sources.get(ref)
            if hit is None or ref in duplicates or m["consol_section_id"] not in targets or (
                m.get("source_note_section") and m["source_note_section"] != hit[1].get("note_section")
            ):
                info.append([f"需复核：{m['entity_node_key']} · {m['consol_section_id']} 的已保存表对应来源或目标已失效。"])
            mapped.setdefault(ref, []).append(m)
        decisions = {_row_key(r): r for r in saved_rows}

    ws_t = _sheet(wb, SHEET_TABLES, [*TABLE_HEADERS, _SOURCE_MARK])
    ws_r = _sheet(wb, SHEET_ROWS, [*ROW_HEADERS, _SOURCE_MARK])
    for entity, section, table in _source_tables(data):
        ref = _table_ref(entity, table)
        mark = _source_mark(entity, section, table)
        chapter = section.get("note_section", "")
        base = [entity["node_key"], entity.get("company_name", ""), chapter,
                table.get("name", ""), int(table["ordinal"]) + 1, table["table_key"]]
        matching = [m for m in mapped.get(ref, []) if not m.get("source_note_section") or m["source_note_section"] == chapter]
        for m in matching or [None]:
            target = targets.get(m["consol_section_id"]) if m else None
            ws_t.append([*base, target_option(target) if target else "",
                         MATCH_LABELS.get(m["match_type"], m["match_type"]) if m else "", mark])
            for row in table.get("rows") or []:
                d = decisions.get((ref[0], m["consol_section_id"], ref[1], ref[2], row["label"], row["group"],
                                   int(row["group_occurrence"]))) if m else None
                tgt_index = next((i for i, tr in enumerate(target["template_rows"])
                                  if d and tr["target_row_id"] == d.get("target_row_id")), None) if target else None
                ws_r.append([
                    ref[0], entity.get("company_name", ""), table.get("name", ""), ref[1], ref[2] + 1,
                    row["group"], row.get("group_label", ""), int(row["group_occurrence"]), row["label"],
                    target_option(target) if target else "",
                    ACTION_LABELS.get(d.get("mapping_action"), "") if d else "",
                    row_option(target, tgt_index, target["template_rows"][tgt_index]) if tgt_index is not None else "",
                    (d or {}).get("ignore_reason", "") if d and d.get("mapping_action") == "ignore" else "",
                    MATCH_LABELS.get(d["match_type"], d["match_type"]) if d else "",
                    round(float(d.get("confidence") or 0), 3) if d else "",
                    mark,
                ])
    col = {name: get_column_letter(i) for i, name in enumerate(ROW_HEADERS, start=1)}
    tcol = get_column_letter(TABLE_HEADERS.index("合并表") + 1)
    _validation(ws_t, tcol, "WbTargets", ws_t.max_row + 200)
    _validation(ws_r, col["合并表"], "WbTargets", ws_r.max_row + 200)
    _validation(ws_r, col["目标行"],
                f'INDIRECT(IFERROR(INDEX(WbTargetRanges,MATCH(${col["合并表"]}2,WbTargets,0)),"WbEmpty"))',
                ws_r.max_row + 200)
    _validation(ws_r, col["处理方式"], "WbActions", ws_r.max_row + 200)
    buf = BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _read_sheet(wb: Any, title: str, headers: list[str]) -> list[tuple[int, dict[str, Any]]]:
    if title not in wb.sheetnames:
        raise ImportFormatError(f"缺少工作表「{title}」，请用工作台导出的模板填写")
    rows = list(wb[title].iter_rows(values_only=True))
    if not rows:
        raise ImportFormatError(f"工作表「{title}」是空的")
    head = [str(v or "").strip() for v in rows[0]]
    missing = [h for h in headers if h not in head]
    if missing:
        raise ImportFormatError(f"工作表「{title}」缺少列：{'、'.join(missing)}")
    index = {h: head.index(h) for h in [*headers, _SOURCE_MARK] if h in head}
    out = []
    for number, values in enumerate(rows[1:], start=2):
        record = {h: (values[i] if i < len(values) else None) for h, i in index.items()}
        if any(v not in (None, "") for v in record.values()):
            out.append((number, record))
    return out


def _integer(value: Any, default: int) -> int:
    if isinstance(value, bool) or (isinstance(value, float) and not value.is_integer()):
        return default
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _text(value: Any) -> str:
    return "" if value is None else str(value).strip()


def _source_index(data):
    tables = {}
    duplicates = set()
    for entity, section, table in _source_tables(data):
        ref = _table_ref(entity, table)
        if ref in tables:
            duplicates.add(ref)
        tables[ref] = (entity, section, table)
    return tables, duplicates


def _source_error(ref, rec, tables, duplicates):
    if ref in duplicates:
        return "同名同序号的来源跨章节重复，现有映射无法区分"
    if ref not in tables:
        return "找不到这张单体表（企业或表已变化，请重新导出模板）"
    entity, section, table = tables[ref]
    if ((_text(rec.get("单体章节")) and _text(rec["单体章节"]) != section.get("note_section"))
            or (_text(rec.get(_SOURCE_MARK)) and _text(rec[_SOURCE_MARK]) != _source_mark(entity, section, table))
            or (_text(rec.get("单体表名")) and _text(rec["单体表名"]) != table.get("name"))):
        return "单体表章节、名称或结构已变化，请重新导出模板"
    return None


def _table_ordinal(rec):
    return _integer(rec["同名第几张"], 0) - 1


def _parse_tables(records, targets, invalid, tables, duplicates):
    option_to_sid = {target_option(t): sid for sid, t in targets.items()}
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for number, rec in records:
        option = _text(rec["合并表"])
        if not option:
            continue
        ref = (_text(rec["企业节点"]), _text(rec["表名键"]), _table_ordinal(rec))
        sid = option_to_sid.get(option) or (option if option in targets else None)
        source_error = _source_error(ref, rec, tables, duplicates)
        if source_error:
            invalid.append({"sheet": SHEET_TABLES, "row": number, "reason": source_error})
        elif sid is None:
            invalid.append({"sheet": SHEET_TABLES, "row": number, "reason": f"「{option}」不是本科目的合并表"})
        elif (ref[0], sid) in out and (out[(ref[0], sid)]["source_table_key"], out[(ref[0], sid)]["source_table_ordinal"]) != ref[1:]:
            invalid.append({"sheet": SHEET_TABLES, "row": number, "reason": "同一企业的这张合并表已对应了另一张单体表"})
        else:
            entity, section, table = tables[ref]
            out[(ref[0], sid)] = {"entity_node_key": ref[0], "consol_section_id": sid, "source_table_key": ref[1],
                                  "source_table_ordinal": ref[2], "source_table_name": table.get("name", ""),
                                  "source_note_section": section.get("note_section", ""), "match_type": "manual",
                                  "confidence": 1.0, "auto": False}
    return list(out.values())


def _parse_rows(records, targets, table_mappings, invalid, tables, duplicates):
    mapped = {(m["entity_node_key"], m["consol_section_id"], m["source_table_key"], m["source_table_ordinal"])
              for m in table_mappings}
    option_to_sid = {target_option(t): sid for sid, t in targets.items()}
    row_targets = {row_option(t, i, r): (sid, r["target_row_id"])
                   for sid, t in targets.items() for i, r in enumerate(t.get("template_rows") or [])}
    out: list[dict[str, Any]] = []
    seen: dict[tuple, int] = {}
    for number, rec in records:
        action_label = _text(rec["处理方式"])
        if not action_label:
            continue
        node, table_key, ordinal = _text(rec["企业节点"]), _text(rec["表名键"]), _table_ordinal(rec)
        label, group = _text(rec["行名"]), _text(rec["分组键"])
        group_occ = _integer(rec["组内序号"], -1)
        option = _text(rec["合并表"])
        sid = option_to_sid.get(option) or option

        def bad(reason, _n=number):
            invalid.append({"sheet": SHEET_ROWS, "row": _n, "reason": reason})

        ref = (node, table_key, ordinal)
        source_error = _source_error(ref, rec, tables, duplicates)
        if source_error:
            bad(source_error)
            continue
        table = tables[ref][2]
        hits = [r for r in table.get("rows") or [] if r["label"] == label and r["group"] == group
                and int(r["group_occurrence"]) == group_occ]
        if len(hits) != 1:
            bad("这一行的位置不唯一或已失效（单体附注已变化，请重新导出模板）")
            continue
        row = hits[0]
        if (node, sid, table_key, ordinal) not in mapped:
            bad("该行所在单体表在「表对应」里没有对应到这张合并表")
            continue
        action = _ACTIONS.get(action_label)
        if not action:
            bad(f"处理方式「{action_label}」无效，只能填固定映射、浮动保留或忽略")
            continue
        if action == "float" and (_text(rec["目标行"]) or row["row_type"] in ("header", "total", "subtotal")):
            bad("浮动保留只适用于明细行，且不能填写目标行")
            continue
        if not targets[sid].get("template_version_id") and not targets[sid].get("template_rows"):
            bad("合并表尚未绑定明细模板")
            continue
        item = {"entity_node_key": node, "consol_section_id": sid, "source_table_key": table_key,
                "source_table_ordinal": ordinal, "source_label": label, "source_group": group,
                "source_group_occurrence": group_occ, "source_occurrence": int(row["occurrence"]),
                "row_type": row["row_type"], "match_type": "manual", "confidence": 1.0, "auto": False}
        if action == "ignore":
            item.update(mapping_action="ignore", target_row_id=None, ignore_reason=_text(rec["忽略原因"]) or "导入：忽略")
        elif action == "float":
            item.update(mapping_action="float", target_row_id=None)
        else:
            hit = row_targets.get(_text(rec["目标行"]))
            if hit is None or hit[0] != sid:
                bad("目标行为空或不属于所选合并表")
                continue
            item.update(mapping_action="map", target_row_id=hit[1])
        key = (node, sid, table_key, ordinal, label, group, group_occ)
        if key in seen:
            bad(f"与第 {seen[key]} 行重复")
            continue
        seen[key] = number
        out.append(item)
    return out


def _diff(current: list[dict[str, Any]], incoming: list[dict[str, Any]], key, value) -> dict[str, int]:
    cur = {key(m): value(m) for m in current}
    new = {key(m): value(m) for m in incoming}
    return {"added": sum(1 for k in new if k not in cur),
            "changed": sum(1 for k in new if k in cur and cur[k] != new[k]),
            "removed": sum(1 for k in cur if k not in new)}


def parse_workbook(data: dict[str, Any], content: bytes) -> dict[str, Any]:
    """解析导入的工作簿：返回对应关系、无效行（逐行中文原因）、未处理行提示与相对当前工作台的差异。"""
    from openpyxl import load_workbook

    from app.services.consol_note_table_presets import normalize_merge

    _check_scope(data)
    try:
        wb = load_workbook(BytesIO(content), data_only=True, read_only=True)
    except Exception as exc:  # noqa: BLE001 —— 不是 xlsx / 文件损坏
        raise ImportFormatError("文件不是有效的 Excel 工作簿（.xlsx）") from exc
    targets = {t["consol_section_id"]: t for t in data.get("targets") or []}
    invalid: list[dict[str, Any]] = []
    source, duplicates = _source_index(data)
    try:
        _check_workbook_context(data, wb)
        tables = _parse_tables(_read_sheet(wb, SHEET_TABLES, TABLE_HEADERS), targets, invalid, source, duplicates)
        rows = normalize_merge(_parse_rows(_read_sheet(wb, SHEET_ROWS, ROW_HEADERS), targets, tables,
                                           invalid, source, duplicates))
    finally:
        wb.close()

    decided: dict[tuple, int] = {}
    for r in rows:
        ref = (*_table_key(r), *_table_value(r))
        decided[ref] = decided.get(ref, 0) + 1
    warnings = []
    for m in tables:
        count = len(source[(m["entity_node_key"], *_table_value(m))][2]["rows"])
        done = decided.get((*_table_key(m), *_table_value(m)), 0)
        if done < count:
            warnings.append({"entity_node_key": m["entity_node_key"], "consol_section_id": m["consol_section_id"],
                             "reason": f"「{m['source_table_name']}」还有 {count - done} 行未处理，确认映射前需补齐"})

    saved_tables, saved_rows = _baseline(data)
    # 无金额。采用时用同一文件复核当前身份、存量对应和草稿版本。
    draft = data.get("draft") or {}
    return {
        "table_mappings": tables,
        "row_mappings": rows,
        "invalid": invalid,
        "warnings": warnings,
        "draft_version": draft.get("version"),
        "preview_revision": _digest([
            _scope(data), _template_mark(data), _baseline_mark(data), draft.get("version"), draft.get("updated_at"),
            sorted([ref, _source_mark(*item),
                    [[r["label"], r["group"], r["group_occurrence"], r["row_type"]] for r in item[2].get("rows", [])]]
                   for ref, item in source.items()),
            sorted(duplicates), tables, rows, invalid, warnings,
        ]),
        "diff": {
            "tables": _diff(saved_tables, tables, _table_key, _table_value),
            "rows": _diff(saved_rows, rows, _row_key, _row_value),
        },
    }
