"""单体附注表格读取层 —— 合并附注明细映射（V186 链路）唯一的来源读取。

合并附注的个别数从各子企业的单体附注拉取（不从试算表取数）。读的必须是单体附注页面 /
Word 导出实际显示的那张表：

1. ``effective_table_data``：workpaper 来源先把 ``sub_table_data`` 投影成 ``_tables``
   （与编辑器、Word 导出、就绪判定同一口径），其余来源直接读 ``_tables``；
2. 选表与认列全部交给标题行库（``note_table_header_library`` / ``note_table_header_match``）：
   名字（映射子表名、合并表标题）缩小候选，多张候选按列语义键重合度定；续表只认标记，列续表
   （补期间 / 补列）按行名对行，行续表（补行）追加在主表后；比例列不加总、说明类列不取数；
   对不上的列不填，列名回报给用户。

产出 V186 标准来源行 ``{label, row_type, values, _occurrence, _group, _group_occurrence}``：``values[k]`` 对应合并
模板第 ``k+1`` 列（第 0 列是行名）；``_occurrence`` 是同名行的出现序号（从 0 起，映射可按（行名, 序号）取行）；
``_group`` / ``_group_occurrence`` 是同名行所在分组与组内序号（``consol_note_row_groups``，映射可按（行名, 分组）取行）；
集团下推的行另带 ``_pushed_row_id``（明细映射按它精确对应，``exact_id``）。合计 / 小计行由 apply 按本表数据重算，
不信任来源合计。

spec: consol-note-pull-from-standalone → consol-note-header-library-and-node-reaggregate（读取层收口）
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.services.note_table_header_library import (
    ColumnKey,
    column_keys,
    continuation_links,
    load_vocabulary,
    norm,
    table_identity,
)
from app.services.note_table_header_match import (
    UnitChoice,
    _unit,
    choose_unit,
    match_columns,
    row_values,
    to_number,
    unit_member_keys,
)

__all__ = ["SourceTable", "pick_standalone_table", "read_source_table"]

# ``table_choice`` 取值：name 按表名 / structure 按表头结构 / single_table 章节只有一张表 /
# transposed 单体与合并行列互换后认到（R14）


@dataclass
class SourceTable:
    """一家企业一个合并章节的来源读取结果。"""

    rows: list[dict[str, Any]] = field(default_factory=list)
    table_name: str | None = None
    matched_columns: list[int] = field(default_factory=list)
    unmatched_columns: list[str] = field(default_factory=list)
    ratio_columns: list[str] = field(default_factory=list)
    reason: str | None = None  # 没读到来源行时的中文原因
    # missing（未生成）/ not_applicable（本期无此情形）/ no_source（合并特有章节）/
    # stale（单体附注上游已变化，必须先刷新）/ unreadable（有附注但读不出表）；空 = 按 rows 推断
    status: str = ""
    # 怎么认到的这张表：name 按表名 / structure 按表头结构 / single_table 章节只有一张表 /
    # transposed 行列互换后认到（R14）
    table_choice: str = ""
    # 并进「合计」行的单体行（「小计」「减：坏账准备」，consol_note_provision_fold）
    folded_rows: list[str] = field(default_factory=list)

    @property
    def status_code(self) -> str:
        """来源读取状态；观察到行不代表读到了合并所需金额列。"""
        return self.status or ("found" if self.rows else "unreadable")

    @property
    def usable(self) -> bool:
        """该来源能否参与映射、apply 与父节点汇总。"""
        return self.status_code == "found"

    def to_status(self) -> dict[str, Any]:
        return {
            "status": self.status_code,
            "reason": self.reason,
            "table_name": self.table_name,
            "table_choice": self.table_choice or None,
            "row_count": len(self.rows),
            "unmatched_columns": self.unmatched_columns,
            "ratio_columns": self.ratio_columns,
            "folded_rows": self.folded_rows,
        }


_SKIP_ROW_TYPES = frozenset({
    "expandable", "dynamic_anchor", "dynamic_marker_end",
    "header", "header_label", "title", "section_header",
})


class _SourceProjectionError(ValueError):
    """底稿披露容器无法投影；合并拉取必须 fail-closed，不能回退历史 `_tables`。"""


def _row_label(row: Any) -> str:
    if isinstance(row, dict):
        return str(row.get("label") or "").strip()
    if isinstance(row, (list, tuple)) and row:
        return str(row[0] or "").strip()
    return ""


def _source_row_type(row: Any, label: str) -> str | None:
    """合计 / 小计 / 数据；可扩位等占位行返回 None（不进来源行）。"""
    if isinstance(row, dict):
        rt = str(row.get("row_type") or "").strip()
        if rt in _SKIP_ROW_TYPES:
            return None
        if rt in ("total", "subtotal"):
            return rt
        if row.get("is_total") is True:
            # is_total 只说明是合计类行，小计 / 合计看行名（同 note_total_terms.row_kind）。底稿披露表投影只带 is_total、
            # 不带 row_type，原先「小 计」被当成合计：R6.6 坏账准备不折叠，建议层把小计也配到模板合计（重复计入）
            return "subtotal" if "小计" in norm(label) else "total"
    key = norm(label).rstrip(":")
    if key in ("合计", "总计"):
        return "total"
    if key.endswith("小计"):
        return "subtotal"
    return "data"


def _tables_of(
    table_data: Any, *, section_number: str | None = None, source_template: str | None = None,
    source_provenance: str | None = None,
) -> list[Any]:
    """用户在单体附注里看到的表格（workpaper 来源先投影 sub_table_data）。

    无 ``_tables`` 的旧单表格式表头为空时，与附注编辑器读时同一补齐口径
    （``note_header_projector``：模板表头列数对得上就用模板，否则按行 ``_cell_meta`` 语义）。
    """
    if not isinstance(table_data, dict):
        return []
    if table_data.get("_source") in {"workpaper", "workpaper_html"}:
        from app.services.note_sub_table_projector import project_sub_tables

        try:
            projected = project_sub_tables(table_data)
        except Exception as exc:  # noqa: BLE001 — 合并取数不允许回退陈旧模板表
            raise _SourceProjectionError(f"底稿披露表投影失败：{type(exc).__name__}: {exc}") from exc
        # formula push 以 ``last_sync_source=formula_push``（模型列）声明 `_tables` 是当前最终展示表；
        # 它有意不写底稿 builder 的 table_data 指纹。显式 provenance 才可读，普通无指纹 workpaper
        # 容器仍 fail-closed，避免把陈旧模板快照当作单体最终数。
        legacy = table_data.get("_tables")
        if not projected and source_provenance == "formula_push" and isinstance(legacy, list) and legacy:
            return legacy
        # 存量兼容：旧同步记录只有物化 `_tables`、没有 `sub_table_data`。仅当两项同步指纹齐全时，
        # 才把该已同步快照视为可读；章节 stale 已在 load_source_tables 进入本读取层前阻断。
        if not projected and table_data.get("_last_sync_wp_id") and table_data.get("_last_sync_at"):
            if isinstance(legacy, list) and legacy:
                return legacy
        return projected or []

    from app.services.note_content_utils import effective_table_data

    etd = effective_table_data(table_data)
    if not isinstance(etd, dict) or not etd:
        return []
    tables = etd.get("_tables")
    if isinstance(tables, list) and tables:
        return tables
    if isinstance(etd.get("rows"), list) and etd["rows"]:  # 无 _tables 的旧单表格式
        headers = etd.get("headers") or []
        if not headers:
            from app.services.note_header_projector import derive_headers_for_legacy_table

            headers = derive_headers_for_legacy_table(
                etd, section_number=section_number, source_template=source_template,
            ) or []
        return [{
            "name": etd.get("name"),
            "headers": headers,
            "rows": etd["rows"],
            "_column_groups": etd.get("_column_groups"),
        }]
    return []


def pick_standalone_table(
    tables: list[Any],
    *,
    table_name: str | None = None,
    title: str | None = None,
    section_title: str | None = None,
) -> tuple[int | None, str | None]:
    """只按名字在单体章节的表格里找合并章节对应的那一张。返回 (序号, None) 或 (None, 中文原因)。

    带合并表头的选表（名字 + 列语义键）用 ``read_source_table``；本函数给只有名字的调用方。
    """
    choice = choose_unit(tables, table_name=table_name, title=title, section_title=section_title)
    return choice.primary, choice.reason


def _occurrence_index(rows: list[Any]) -> dict[tuple[str, int], Any]:
    """按「行名 + 同名序号」索引（列续表与主表对行，不按位置）。"""
    index: dict[tuple[str, int], Any] = {}
    seen: dict[str, int] = {}
    for r in rows:
        key = norm(_row_label(r))
        if not key:
            continue
        index[(key, seen.get(key, 0))] = r
        seen[key] = seen.get(key, 0) + 1
    return index


def _text_columns(target, members) -> dict[int, tuple[int, int]]:
    """文本只认唯一的完整表头路径；主表已确定的文本不被列续表抢占。"""
    aligned = {}
    for key in target[1:]:
        if key.kind != "text" or not key.path or sum(k.path == key.path for k in target) != 1:
            continue
        hits = [(pos, src.index) for pos, keys in enumerate(members) for src in keys[1:]
                if src.kind == "text" and src.path == key.path]
        main = [hit for hit in hits if hit[0] == 0]
        if len(main or hits) == 1:
            aligned[key.index] = (main or hits)[0]
    return aligned


def _raw_cell(row: Any, col: int) -> Any:
    vals = row_values(row)
    value = vals[col - 1] if 1 <= col <= len(vals) else None
    return value.get("value", value.get("manual_value")) if isinstance(value, dict) else value


def _rows_from(
    primary: dict, joined: list[dict[tuple[str, int], Any]], col_map: dict[int, tuple[int, int]], width: int,
    *, texts: dict[int, tuple[int, int]], source_codes: list[int], table_key: str,
) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: dict[str, int] = {}
    for r in primary.get("rows") or []:
        label = _row_label(r)
        key = norm(label)
        if not key:
            continue
        rt = _source_row_type(r, label)
        if rt is None:
            continue
        occurrence = (key, seen.get(key, 0))
        seen[key] = occurrence[1] + 1
        values: list[Any] = [None] * width
        for c, (pos, s) in {**col_map, **texts}.items():
            src = r if pos == 0 else joined[pos - 1].get(occurrence)
            if src is not None and 1 <= c <= width:
                raw = _raw_cell(src, s)
                values[c - 1] = raw if c in texts else to_number(raw)
        item: dict[str, Any] = {"label": label, "row_type": rt, "values": values, "_source_table_key": table_key,
                                "_matched_text_columns": list(texts)}
        if isinstance(r, dict):
            row_id = next((r.get(k) for k in ("row_id", "item_id", "id", "uuid", "_pushed_row_id") if r.get(k)), None)
            if row_id is not None:
                item["_source_row_id"] = str(row_id)
        if len(source_codes) == 1:
            from app.services.uscc_validator import normalize_uscc_input, validate_uscc

            raw_code = _raw_cell(r, source_codes[0])
            code = normalize_uscc_input(raw_code) if isinstance(raw_code, str) else None
            if code and validate_uscc(code)[0]:
                item["_subject_code"] = code
        pushed = r.get("_pushed_row_id") if isinstance(r, dict) else None
        if pushed:  # 集团下推的行（consol_note_template_push_service）：按行身份对应合并模板行
            item["_pushed_row_id"] = str(pushed)
            # 下推类别与可选行开关一起带出：子企业把可选行标成「本企业不适用」（False）⇒ 拉数不取这一行的数
            # （spec note-pull-followup-closure R12；结构指纹不含这两个键，见 extract_source_rows）
            if r.get("_pushed_category"):
                item["_pushed_category"] = str(r["_pushed_category"])
            if "_pushed_optional_active" in r:
                item["_pushed_optional_active"] = r["_pushed_optional_active"] is not False
        out.append(item)
    return out


def read_source_table(
    table_data: Any,
    *,
    consol_table: dict | None,
    table_name: str | None = None,
    title: str | None = None,
    section_title: str | None = None,
    std: str | None = None,
    consol_section_id: str | None = None,
    standalone_section: str | None = None,
    source_provenance: str | None = None,
    forced_table: tuple[str, int, str] | None = None,
) -> SourceTable:
    """读一家企业单体附注章节里与合并章节对应的表（转置口径见 ``_read_transposed``）。

    ``forced_table`` =（表名比较键, 同名第几张, 表名）：工作台确认过表对应时只读这一张表；
    表已不存在 ⇒ ``status="stale"``，不回退自动认表（R7.2）。续表合并不适用于强制选表。

    正常按列语义键认列（``_read_aligned``）；一个金额列都没对上、或连表都没选中时，
    再判一次单体表是否与合并表行列互换（R14），命中才按转置视图重读。
    """
    kwargs: dict[str, Any] = {
        "table_name": table_name, "title": title, "section_title": section_title,
        "std": std, "consol_section_id": consol_section_id, "standalone_section": standalone_section,
        "source_provenance": source_provenance,
    }
    if forced_table is not None:
        # 工作台已确认的表对应（spec consol-note-mapping-workbench R7）：只读这一张表及其列续表，不再自动认表。
        # 「主表+续表」结构的表（如五-5-2 期初数续表）只读主表会因期间列缺失被误判 unreadable，
        # 因此保留完整 tables 让 _read_aligned 能连到续表，只把主表钉成 forced 那一张（choose_unit 的 forced 参数）。
        try:
            tables = _tables_of(table_data, section_number=standalone_section, source_template=std,
                                source_provenance=source_provenance)
        except _SourceProjectionError as exc:
            return SourceTable(reason=str(exc), status="unreadable")
        index = forced_table_index(tables, forced_table, section_title=section_title)
        if index is None:
            return SourceTable(reason=f"单体附注里已没有工作台确认对应的表「{forced_table[2] or forced_table[0]}」，"
                                      "请在明细对应工作台重新确认", status="stale")
        kwargs.update(table_name=None, source_provenance=None, forced_primary=index)
    try:
        direct = _read_aligned(table_data, consol_table=consol_table, **kwargs)
    except _SourceProjectionError as exc:
        return SourceTable(reason=str(exc), status="unreadable")
    if forced_table is not None and direct.table_choice:
        direct.table_choice = "workbench"
        for row in direct.rows:
            row["_source_table_key"] = f"{forced_table[0]}#{forced_table[1]}"
    # 这道前置门是「成功路径零额外开销」，不是正确性判据（`looks_transposed` 已足够严，
    # 摘掉它结果也不变）⇒ 只能白盒断言（见 tests/test_note_table_transpose.py::TestRetryGates）
    if not _may_be_transposed(direct) or not isinstance(consol_table, dict):
        return direct
    alt = _read_transposed(table_data, consol_table=consol_table, **kwargs)
    return alt if alt is not None else direct


def forced_table_index(tables: list[Any], forced: tuple[str, int, str], *, section_title: str | None = None) -> int | None:
    """按（表名比较键, 同名第几张）在章节表格里找工作台确认的那张表；键的算法与工作台来源读取同源。"""
    from app.services.consol_note_workbench_source import table_identity_keys

    for index, (key, ordinal) in enumerate(table_identity_keys(tables, section_title=section_title)):
        if key is not None and (key, ordinal) == (forced[0], int(forced[1])):
            return index
    return None


def _may_be_transposed(result: SourceTable) -> bool:
    """值得试转置：没选中表 / 没有行 / 金额列一列都没对上。"""
    if result.table_name is None and not result.rows:
        return True
    if not result.rows:
        return True
    return not result.matched_columns


def _read_transposed(
    table_data: Any, *, consol_table: dict, **kwargs: Any,
) -> SourceTable | None:
    """把单体表按行列互换成视图再走同一条认列路径；条件不成立或仍拉不到金额则返回 None。"""
    from app.services.note_table_transpose import looks_transposed, transpose_view

    std = kwargs.get("std")
    standalone_section = kwargs.get("standalone_section")
    tables = _tables_of(
        table_data,
        section_number=standalone_section,
        source_template=std,
        source_provenance=kwargs.get("source_provenance"),
    )
    label_header = (consol_table.get("headers") or [None])[0]
    for table in tables:
        if not looks_transposed(consol_table, table):
            continue
        view = transpose_view(table, label_header=label_header)
        if view is None:
            continue
        # 视图只有一张表 ⇒ 选表必中它；认列仍按合并模板列语义键（不放宽）
        alt = _read_aligned({"_tables": [view]}, consol_table=consol_table, **{**kwargs, "table_name": None})
        # 防御性冗余：`looks_transposed` 命中时这两项恒非空（行名取自原列名、列名逐个对应），
        # 故本条件改成恒真行为也不变、变异测不到（已登记）。留着是为了将来放宽启用条件时，
        # 不会用一个更差的结果顶替掉原本说得清的失败原因。
        if alt.rows and alt.matched_columns:
            alt.table_name = str(table.get("name") or "") or alt.table_name
            alt.table_choice = "transposed"
            alt.reason = None
            return alt
    return None


def _read_aligned(
    table_data: Any,
    *,
    consol_table: dict | None,
    table_name: str | None = None,
    title: str | None = None,
    section_title: str | None = None,
    std: str | None = None,
    consol_section_id: str | None = None,
    standalone_section: str | None = None,
    source_provenance: str | None = None,
    forced_primary: int | None = None,
) -> SourceTable:
    """按合并模板列语义键认列读取（原 ``read_source_table`` 本体）。

    ``consol_table`` 为合并附注模板表（``find_table``）；缺失时按单体表自身列输出。
    ``section_title`` 为单体章节标题（旧单表格式的表没有名字时用来确认是主表）。
    ``std`` / ``consol_section_id`` / ``standalone_section`` 用于套标题行库词表里的逐表覆盖。
    ``forced_primary``：工作台确认表对应时钉死主表序号（仍合并它的列续表，不自动认表）。
    """
    tables = _tables_of(
        table_data,
        section_number=standalone_section,
        source_template=std,
        source_provenance=source_provenance,
    )
    if not tables:
        return SourceTable(reason="单体附注该章节没有表格数据")
    vocab = load_vocabulary()
    has_target = isinstance(consol_table, dict) and bool(consol_table.get("headers"))
    target_keys: list[ColumnKey] | None = column_keys(
        consol_table,
        identity=table_identity(f"{std}_consolidated" if std else None, consol_section_id),
        vocab=vocab,
    ) if has_target else None
    variant = f"{std}_standalone" if std else None
    identities = [
        table_identity(variant, f"{standalone_section}#{t.get('name') or ''}" if standalone_section else None)
        if isinstance(t, dict) else None
        for t in tables
    ]
    links = continuation_links(tables, variant=variant, section=standalone_section, vocab=vocab)
    choice = choose_unit(
        tables, target_keys=target_keys, table_name=table_name, title=title, section_title=section_title,
        links=links, identities=identities, vocab=vocab,
    )
    if forced_primary is not None:
        # 工作台确认表对应：跳过按名字 / 结构选表，直接钉主表（列续表经 links 合并，见 _unit）
        members, row_members = _unit(forced_primary, links)
        choice = UnitChoice(forced_primary, members, row_members, "workbench")
    if choice.primary is None:
        return SourceTable(reason=choice.reason)
    primary = tables[choice.primary]
    if target_keys is None:  # 没有合并模板表：按单体主表自身列输出
        target_keys = column_keys(primary, identity=identities[choice.primary], vocab=vocab)
    member_keys = choice.member_keys or unit_member_keys(
        tables, choice.members, target_keys=target_keys, identities=identities, vocab=vocab,
    )
    match = choice.match or match_columns(target_keys, member_keys, vocab)
    width = max(len(target_keys) - 1, 0)
    joined = [_occurrence_index(tables[i].get("rows") or []) for i in choice.members[1:]]

    def read_member(i, row_join, mapping, keys):
        label = norm(tables[i].get("name"))
        ordinal = sum(norm(t.get("name")) == label for t in tables[:i] if isinstance(t, dict))
        return _rows_from(tables[i], row_join, mapping, width, texts=_text_columns(target_keys, keys),
                          source_codes=[k.index for k in keys[0][1:] if k.path and k.path[-1] == "统一社会信用代码"],
                          table_key=f"{label}#{ordinal}")

    rows = read_member(choice.primary, joined, match.col_map, member_keys)
    for extra in choice.row_members:  # 行续表：同样的列补行，按它自己的列对应追加
        extra_keys = unit_member_keys(tables, [extra], target_keys=target_keys, identities=identities, vocab=vocab)
        extra_match = match_columns(target_keys, extra_keys, vocab)
        if extra_match.col_map:
            rows += read_member(extra, [], extra_match.col_map, extra_keys)
    folded: list[str] = []
    if has_target:  # 单体「小计 / 减：坏账准备 / 合计」→ 合并「合计」行的余额 + 坏账准备列（R6.6）
        from app.services.consol_note_provision_fold import fold_provision_rows

        rows, folded = fold_provision_rows(rows, target_keys, sorted(match.col_map),
                                           [_row_label(r) for r in consol_table.get("rows") or []])
    amount_cols = [k.index for k in target_keys[1:] if k.kind == "amount"]
    no_amount = bool(rows and amount_cols and not set(amount_cols) & set(match.col_map))
    # 同名行的出现序号（主表 + 行续表连起来数）：映射可按（行名, 序号）取行（spec note-pull-followup-closure R11）
    # 按去首尾空白的行名数（与映射的 source_label、建议的来源行同一个键）
    seen: dict[str, int] = {}
    for item in rows:
        item["_occurrence"] = seen.get(item["label"], 0)
        seen[item["label"]] = item["_occurrence"] + 1
    # 同名行所在分组与组内序号：映射按（行名, 分组）取行，来源少一组 / 组序不同也不会配到别的组
    # （spec note-chain-followup-optimizations R3；与明细模板同一函数，不进结构指纹）
    from app.services.consol_note_row_groups import row_groups

    for item, (group, group_occurrence) in zip(rows, row_groups([i["label"] for i in rows],
                                                                [i["row_type"] for i in rows])):
        item["_group"], item["_group_occurrence"] = group, group_occurrence

    name = str(primary.get("name") or "") or None
    return SourceTable(
        rows=rows,
        table_name=name,
        matched_columns=sorted(match.col_map),
        unmatched_columns=[target_keys[c].label for c in match.unmatched],
        ratio_columns=[target_keys[c].label for c in match.ratio],
        # 金额列一列都没对上：有行但拉不到数 ⇒ 显式 unreadable（R15 / ADR-11）
        reason=("单体附注对应表格没有行" if not rows else
                f"单体表「{name or '主表'}」的金额列与合并表一列都没对上，拉不到数" if no_amount else None),
        status="unreadable" if no_amount else "",
        table_choice=choice.method,
        folded_rows=folded,
    )
