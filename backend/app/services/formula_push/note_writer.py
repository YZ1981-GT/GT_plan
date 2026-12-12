"""附注主表单元格定位 / 读写（纯函数，不碰 DB）。

spec: chain-closure-phase2-formula-push-engine · design §五 附注单元格 / §七 写入 / ADR-PUSH-004

附注 ``table_data`` 三种形态（真库实证）：

* **F2** —— ``sub_table_data[表名]`` 行形如 ``{label, end_amount, prior_amount, is_total?}``
  （底稿 sync-from-workpaper 写入）。无单元格模式，人工改值由推送状态表的「上次推送值」判定。
* **F3** —— ``sub_table_data[表名]`` 行形如 ``{label, values:[...], _cell_modes, _cell_meta}``
  （旧 binding 快照经迁移脚本搬入；运行时**没有**任何刷新器写它 —— 已查证）。列序取
  ``_sub_table_columns[表名]`` 去掉标签列后的顺序；``_cell_modes[i] ∈ {manual, locked}`` 视为人工 / 锁定。
* **F1** —— 只有 ``_tables``（真源）/ 顶层 ``rows``（首表镜像），由附注模板生成。原设计不推送；
  formula-push-note-skip-reduction 需求 1.2 起走旧格式兜底：写编辑器显示的那张 ``_tables`` 表、按表头认
  期末 / 期初列（``legacy_value_keys``），写完同步顶层镜像（``sync_first_table_mirror``）。

不建行、不改标签（ADR-PUSH-004）；只改目标数值单元格。合计行 = 合计行之前各非合计行之和。

读写口径与附注渲染的投影器 ``note_sub_table_projector`` 对齐（否则写了也看不见）：

* 只认 ``_source ∈ {workpaper, workpaper_html}`` 的章节 —— 投影器只对这两种来源渲染
  ``sub_table_data``，其余来源显示的是 ``rows`` / ``_tables``；
* 行里已有业务键（``end_amount``）就读写业务键，否则才读写 ``values[i]`` —— 投影器逆投影时
  「已存在的业务键不被覆盖」，两者并存时显示的是业务键。
"""
from __future__ import annotations

import copy
import json
import logging
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from app.services.formula_push.js_compat import js_json_number, read_number
from app.services.formula_push.note_template_columns import fill_template_column_keys, sub_table_template_keys
from app.services.note_table_header_library import column_keys, movement_kind, parse_segment, period_side

logger = logging.getLogger(__name__)

# ─── 附注模板数据（按需加载，进程生命周期内缓存） ──────────────────────────
_DATA_DIR = Path(__file__).resolve().parents[3] / "data"

# ─── 附注行标签别名映射（spec: formula-management-deep-optimization · R1） ────
_ALIAS_PATH = _DATA_DIR / "formula_push_note_row_aliases.json"
_ALIAS_CACHE: dict[str, list[str]] | None = None
_ALIAS_MTIME: float = 0.0
_REVERSE_CACHE: dict[str, str] | None = None
_REVERSE_MTIME: float = 0.0


def _load_aliases() -> dict[str, list[str]]:
    """加载别名表（mtime 变化热重载，进程内缓存）。"""
    global _ALIAS_CACHE, _ALIAS_MTIME
    try:
        mtime = _ALIAS_PATH.stat().st_mtime
    except OSError:
        return {}
    if _ALIAS_CACHE is not None and mtime == _ALIAS_MTIME:
        return _ALIAS_CACHE
    try:
        raw = json.loads(_ALIAS_PATH.read_text(encoding="utf-8"))
        _ALIAS_CACHE = raw.get("aliases") or {}
        _ALIAS_MTIME = mtime
    except (OSError, json.JSONDecodeError, TypeError):
        _ALIAS_CACHE = {}
    return _ALIAS_CACHE


def _build_reverse_aliases() -> dict[str, str]:
    """反向映射：别名 → 标准名。带模块级缓存，与 _ALIAS_MTIME 联动。"""
    global _REVERSE_CACHE, _REVERSE_MTIME
    aliases = _load_aliases()
    # mtime 未变则复用缓存
    if _REVERSE_CACHE is not None and _REVERSE_MTIME == _ALIAS_MTIME:
        return _REVERSE_CACHE
    reverse: dict[str, str] = {}
    for canonical, names in aliases.items():
        for name in names:
            reverse[name] = canonical
        reverse[canonical] = canonical
    _REVERSE_CACHE = reverse
    _REVERSE_MTIME = _ALIAS_MTIME
    return reverse

_TEMPLATE_CACHE: dict[str, list[dict]] = {}


def _load_note_template(template_type: str) -> list[dict]:
    """加载附注模板 sections 列表，缓存。"""
    if template_type in _TEMPLATE_CACHE:
        return _TEMPLATE_CACHE[template_type]
    path = _DATA_DIR / f"note_template_{template_type}.json"
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    sections = data.get("sections") or []
    _TEMPLATE_CACHE[template_type] = sections
    return sections


def template_section_title(template_type: str | None, section_number: str | None) -> str | None:
    """附注模板（种子）里该章节号的章节标题；模板类型 / 章节不存在返回 None。"""
    if not template_type or not section_number:
        return None
    try:
        sections = _load_note_template(template_type)
    except (OSError, json.JSONDecodeError):
        return None
    for sec in sections:
        if sec.get("section_number") == section_number:
            title = str(sec.get("section_title") or "").strip()
            return title or None
    return None


def _find_template_table(
    template_type: str, section_number: str, table_name: str,
) -> dict | None:
    """从附注模板中按 section_number 和 table name 定位到目标表定义。"""
    sections = _load_note_template(template_type)
    for sec in sections:
        if sec.get("section_number") != section_number:
            continue
        for tbl in sec.get("tables") or []:
            if tbl.get("name") == table_name:
                return tbl
    return None


#: 附注字段 → (披露行取值键, addr_id 期间后缀)
#
# 字段由规则 target.fields 按需声明；登记表是字段语义的唯一真源。
# ⚠ 顺序决定 build_main_skeleton 骨架行的键序和 e1_note_skeleton.json 夹具对拍，
#   新增字段必须追加到末尾，不得调换已有顺序。
NOTE_FIELDS: dict[str, tuple[str, str]] = {
    "end_amount": ("ending", "end"),
    "prior_amount": ("opening", "prior"),
    # ── D1~D7 应收票据族六字段（batch-e Task 1~2） ─────────────────────
    # value_key = 字段名本身（六字段每个取不同值，不像 end_amount/prior_amount 只有两个值）
    "end_balance": ("end_balance", "end"),       # 期末余额
    "end_provision": ("end_provision", "end"),   # 期末坏账准备
    "end_book_value": ("end_book_value", "end"), # 期末账面价值
    "prior_balance": ("prior_balance", "prior"),       # 期初余额
    "prior_provision": ("prior_provision", "prior"),   # 期初坏账准备
    "prior_book_value": ("prior_book_value", "prior"), # 期初账面价值
    # ── spec: formula-push-subtable-expansion Phase 1 — 子表级字段扩展 ──
    # 变动表类（期初→增加→减少→期末）
    "opening": ("opening", "prior"),
    "ending": ("ending", "end"),
    "increase_provision": ("increase_provision", "end"),
    "increase_other": ("increase_other", "end"),
    "decrease_reversal": ("decrease_reversal", "end"),
    "decrease_writeoff": ("decrease_writeoff", "end"),
    "decrease_other": ("decrease_other", "end"),
    "provision_amount": ("provision_amount", "end"),
    "reversal_amount": ("reversal_amount", "end"),
    "writeoff_amount": ("writeoff_amount", "end"),
    "transfer_amount": ("transfer_amount", "end"),
    # 分类表类
    "ratio": ("ratio", "end"),
    "loss_rate": ("loss_rate", "end"),
    "carrying_value": ("carrying_value", "end"),
    "book_amount": ("book_amount", "end"),
    "prior_ratio": ("prior_ratio", "prior"),
    "prior_loss_rate": ("prior_loss_rate", "prior"),
    "prior_carrying_value": ("prior_carrying_value", "prior"),
    "prior_book_amount": ("prior_book_amount", "prior"),
    # 存货/固定资产变动表
    "end_gross": ("end_gross", "end"),
    "end_impairment": ("end_impairment", "end"),
    "end_net": ("end_net", "end"),
    "prior_gross": ("prior_gross", "prior"),
    "prior_impairment": ("prior_impairment", "prior"),
    "prior_net": ("prior_net", "prior"),
    # D4 营业收入/成本
    "end_revenue": ("end_revenue", "end"),
    "end_cost": ("end_cost", "end"),
    "prior_revenue": ("prior_revenue", "prior"),
    "prior_cost": ("prior_cost", "prior"),
    "cat_1_revenue": ("cat_1_revenue", "end"),
    "cat_1_cost": ("cat_1_cost", "end"),
    "cat_2_revenue": ("cat_2_revenue", "end"),
    "cat_2_cost": ("cat_2_cost", "end"),
    "cat_3_revenue": ("cat_3_revenue", "end"),
    "cat_3_cost": ("cat_3_cost", "end"),
    "cat_4_revenue": ("cat_4_revenue", "end"),
    "cat_4_cost": ("cat_4_cost", "end"),
    "year1": ("year1", "end"),
    "year2": ("year2", "end"),
    "total": ("total", "end"),
    "end_book_balance": ("end_book_balance", "end"),
    "prior_book_balance": ("prior_book_balance", "prior"),
    "end_provision_rate": ("end_provision_rate", "end"),
    "prior_provision_rate": ("prior_provision_rate", "prior"),
    "end_loss_rate": ("end_loss_rate", "end"),
    # D2 应收账款子表通用字段
    "balance": ("balance", "end"),
    "provision": ("provision", "end"),
    "book_value": ("book_value", "end"),
    "reversal": ("reversal", "end"),
    "write_off": ("write_off", "end"),
    "amount": ("amount", "end"),
    "cumulative_provision": ("cumulative_provision", "end"),
    "end_ratio": ("end_ratio", "end"),
    "ar_amount": ("ar_amount", "end"),
    "contract_asset_amount": ("contract_asset_amount", "end"),
    "total_amount": ("total_amount", "end"),
    "gain_loss": ("gain_loss", "end"),
    "asset_amount": ("asset_amount", "end"),
    "liability_amount": ("liability_amount", "end"),
    # N1 递延所得税「未经抵销」表的递延所得税资产 / 负债列（暂时性差异列不由试算表取数）
    "end_tax": ("end_tax", "end"),
    "prior_tax": ("prior_tax", "prior"),
}

#: 默认骨架字段——不指定 fields 时 build_main_skeleton 沿用此列表（E1 等旧规则向后兼容）。
_DEFAULT_SKELETON_FIELDS: list[str] = ["end_amount", "prior_amount"]


@dataclass(frozen=True)
class MainSkeleton:
    """后端构建的附注主表骨架，与前端 buildE1SyncPayload 产出逐字一致。"""
    rows: list[dict]
    columns: list[dict]


def build_main_skeleton(
    template_type: str, section: str, table_name: str,
    fields: Sequence[str] | None = None,
) -> MainSkeleton | None:
    """按规则声明的附注章节和表名构建主表骨架。

    产出 rows = [{label, *fields: None, is_total?}]，columns 与模板定义一致。
    ``fields`` 指定时只为这些字段建列（D1 六字段等），为 None 时用旧默认（end_amount/prior_amount）。
    找不到模板类型、章节或表返回 None；章节不再由模板类型隐式推导。

    spec: formula-push-all-subjects-rollout · design §六 6.3 · 需求 5.2
    """
    try:
        tbl_def = _find_template_table(template_type, section, table_name)
    except FileNotFoundError:
        # 保留未知模板类型的旧调用语义：无法加载模板时视为没有表定义。
        return None
    if tbl_def is None:
        return None
    # 确定要建的字段列表
    field_names = list(fields) if fields else _DEFAULT_SKELETON_FIELDS
    rows: list[dict] = []
    for row_def in tbl_def.get("rows") or []:
        label = row_def.get("label", "")
        row: dict = {"label": label}
        row.update({fn: None for fn in field_names})
        if row_def.get("is_total"):
            row["is_total"] = True
        rows.append(row)
    columns: list[dict] = []
    for col_def in tbl_def.get("columns") or []:
        col: dict = {}
        for k in ("key", "label", "is_label", "flat", "format"):
            if k in col_def:
                col[k] = col_def[k]
        columns.append(col)
    return MainSkeleton(rows=rows, columns=columns)


@dataclass(frozen=True)
class NoteTable:
    """定位到的附注表。"""

    rows: list            # 原地可改的行列表（调用方传入 table_data 的深拷贝）
    value_keys: list[str]  # F3 列序（去标签列）；F2 为空也可
    section_locked: bool   # 整节人工覆盖（_manual_override）
    column_note: str | None = None  # 旧格式表头认不出期末 / 期初列时的说明（拼进跳过原因）
    ownership: Any = None  # 写入归属判定（``note_write_ownership.WriteGate``；design §13）；None = 不判（测试直调）
    table_key: str | None = None  # 归属矩阵里的表名 = 推送规则表名
    #: 子表（F2）规则字段 → 该表实际列键（``_sub_table_field_keys``）；值为 None = 认不出、不写。None = 不映射
    field_keys: Mapping[str, str | None] | None = None


def cell_key(table: NoteTable, field: str) -> str | None:
    """规则字段在这张表里读写的键；认不出对应列返回 None（调用方跳过并说明，不写进不显示的键）。"""
    if table.field_keys and field in table.field_keys:
        return table.field_keys[field]
    return field


def detect_manual_override(table_data: Any) -> bool:
    """与 ``wp_disclosure_sync_service._detect_manual_override`` 同判据（顶层或 sub_table_data 标记）。"""
    if not isinstance(table_data, dict):
        return False
    if table_data.get("_manual_override") is True:
        return True
    sub = table_data.get("sub_table_data")
    return isinstance(sub, dict) and sub.get("_manual_override") is True


#: 投影器渲染 sub_table_data 的来源（note_sub_table_projector._WORKPAPER_SOURCES）
WORKPAPER_SOURCES: tuple[str, ...] = ("workpaper", "workpaper_html")

#: 明确非底稿来源——只有这些值才判"模板取数维护"；_source=None 视为未标记（放行）。
#: spec: formula-push-note-skip-reduction · 需求 1.3
_KNOWN_NON_WORKPAPER: frozenset[str] = frozenset({"template", "import", "migration"})

# ─── 旧格式（无 sub_table_data）按表头认列 ─────────────────────────────────
#
# 附注模板生成的章节：``_tables`` 是真源（编辑器显示它），顶层 ``rows`` 只是 ``_tables[0].rows`` 的镜像。
# 旧兜底写顶层 ``rows`` 且按位置认列（values[0]=期末、[1]=期初）⇒ 2026-10-17 真库实测被推送过的 101 张旧格式表
# 全部写进镜像、编辑器看不见；其中 43 张按位置会写错列（「期初余额 / 本期增加 / 本期减少 / 期末余额」把期末数写进
# 期初列，「金额 / 比例」把期初数写进比例列）。spec disclosure-note-template-word-realignment Task 26。
#
# 认列走标题行库（spec consol-note-header-library-and-node-reaggregate R5.3，design §14.3）：逐列（期间, 计量, 类别）
# 由 ``column_keys`` 给出 —— 分组表的期间来自 ``_column_groups``，表名带期间的整表按表名期间；不再各写一套期间词表。
#: 列名自己写明期间的价值列（「期末账面价值」「期初余额（账面价值）」「期末公允价值」）也算该期的金额列。
_VALUE_MEASURES: frozenset[str] = frozenset({"账面价值", "公允价值"})
_LEGACY_FIELDS: tuple[tuple[str, str, str], ...] = (
    ("end_amount", "current", "期末"), ("prior_amount", "previous", "期初"),
)


def _norm_header(text: Any) -> str:
    return re.sub(r"<br\s*/?>|\s+", "", str(text or ""))


def _legacy_column(keys: Sequence[Any], side: str) -> int | None:
    """某一期（本期一侧 / 上期一侧）唯一的金额列（数据列下标）；认不出唯一的返回 None。

    算该期金额列的：整列是纯期间（「期末余额」「期末数 / 金额」「本期发生额」）；列名本身是纯期间、上面的分组只是
    表的主题（「计划资产的公允价值 / 期末余额」）；列名自己写明期间的价值列（「期末账面价值」「期初余额（账面价值）」）。
    分组给期间、列名是计量的（「期末数 / 账面余额 | 减值准备 | 账面价值」）不算：同一期几个计量不知道推哪列 ⇒ 不猜；
    变动（本期增加 / 计提…）、比例、说明列都不算。
    """
    hits = []
    for k in keys:
        if k.kind != "amount" or period_side(k.period) != side or movement_kind(k) is not None:
            continue
        if not k.measure:
            hits.append(k)
            continue
        leaf_period, leaf_measure = parse_segment(k.path[-1]) if k.path else (None, None)
        if period_side(leaf_period) == side and (leaf_measure is None or leaf_measure in _VALUE_MEASURES):
            hits.append(k)
    return hits[0].index - 1 if len(hits) == 1 else None


def legacy_value_keys(table: Mapping[str, Any]) -> tuple[list[str], str | None]:
    """旧格式表的数据列（去标签列）→ 字段名：期末金额列 ``end_amount``、期初金额列 ``prior_amount``，其余列占位
    （``_col{i}``，推送不写）。返回 (value_keys, 认不出时的说明)。

    数据列表头全空才沿用按位置（values[0]=期末、[1]=期初）—— 没有表头可认；有表头就按表头，认不出唯一的那列
    就不写（宁可跳过并说明，也不按位置猜）。
    """
    raw_headers = [_norm_header(h) for h in (table.get("headers") or [])]
    headers = raw_headers[1:]
    if not any(headers):
        return ["end_amount", "prior_amount"], None
    view = {"name": table.get("name"), "headers": raw_headers, "_column_groups": table.get("_column_groups")}
    if view["_column_groups"] is None:
        view.pop("_column_groups")  # 没登记分组：交给标题行库按 columns 推（与 column_keys 读模板同口径）
        if isinstance(table.get("columns"), list):
            view["columns"] = table["columns"]
    col_keys = column_keys(view)[1:]
    keys = [f"_col{i}" for i in range(len(headers))]
    missing: list[str] = []
    for field, side, label in _LEGACY_FIELDS:
        hit = _legacy_column(col_keys, side)
        if hit is not None and keys[hit].startswith("_col"):
            keys[hit] = field
        else:
            missing.append(label)
    fill_template_column_keys(table, keys)  # 表头认不出的列按模板列键补认（收入 / 成本分组表）
    note = None if not missing else (
        f"表头里找不到唯一的「{' / '.join(missing)}」金额列（{'、'.join(h for h in headers if h)}），不按位置猜")
    return keys, note


def _main_sub_table_name(table_data: Mapping[str, Any], sub: Mapping[str, Any], table: str) -> str | None:
    """主表规则表名不是子表键时，取本节主表：同名（去空白比）优先，否则按 ``_tables`` 顺序（= 模板顺序）的首张子表。

    与旧格式兜底 ``_pick_table``「同名就推那张，否则首表」同口径。规则表名多是章节名（「无形资产」「应付职工薪酬」），
    底稿披露表写进来的子表名是模板表名（「无形资产情况」「应付职工薪酬列示」）；原来这里只认精确键 ⇒ 去建骨架、
    又因章节已有数据被拒 ⇒ 附注一直是 0（2026-11-30 浏览器实测 八、27 / 八、40）。
    只给主表规则用（子表规则 ``exact``）；写哪一行仍按行名 / 合计行兜底判定，认不出的不写。
    """
    want = _norm_header(table)
    for key, rows in sub.items():
        if _is_sub_table(rows) and _norm_header(key) == want:
            return key
    for t in table_data.get("_tables") or []:
        name = t.get("name") if isinstance(t, dict) else None
        if name in sub and _is_sub_table(sub[name]):
            return name
    return None


def _is_sub_table(value: Any) -> bool:
    """子表两种存法：行列表（F2 / F3），或整表 ``{rows, columns, headers}``。"""
    return isinstance(value, list) or (isinstance(value, dict) and isinstance(value.get("rows"), list))


def _sub_table_field_keys(
    name: str, defs: list[dict], label_def: dict | None, value_keys: list[str],
) -> tuple[dict[str, str | None], str | None]:
    """子表（F2）行按业务键存数，键名由各底稿披露表自定（``current_amount`` / ``end_carrying`` / ``endBalance``…）。

    规则字段 ``end_amount`` / ``prior_amount`` 不在该表列里时，按表头认出期末 / 期初金额列映射过去（与旧格式兜底
    ``legacy_value_keys`` 同一认列口径）；认不出唯一那列 ⇒ 映射为 None、不写。原来直接写 ``row["end_amount"]``，
    该键不在列定义里、编辑器与报表附注列都不显示 ⇒ 推送「成功」而附注仍是 0（2026-11-30 浏览器实测：本项目
    39 张表，含 八、66 管理费用 本期发生额、八、22 固定资产 期末账面价值）。
    """
    missing = [f for f, _side, _label in _LEGACY_FIELDS if f not in value_keys]
    if not defs or not missing:
        return {}, None
    view = {
        "name": name,
        "headers": [(label_def or {}).get("label") or ""] + [d.get("label") or "" for d in defs if d is not label_def],
        "columns": defs,
    }
    mapped, note = legacy_value_keys(view)
    out: dict[str, str | None] = {}
    for f in missing:
        out[f] = value_keys[mapped.index(f)] if f in mapped and mapped.index(f) < len(value_keys) else None
    return out, (note if any(v is None for v in out.values()) else None)


def _find_table(tables: list, name: str) -> int | None:
    """与规则表名同名（去空白比）的那张表的序号；没有返回 None。"""
    want = _norm_header(name)
    for index, table in enumerate(tables):
        if want and isinstance(table, dict) and _norm_header(table.get("name")) == want:
            return index
    return None


def _pick_table(tables: list, name: str) -> int:
    """规则表名与某张表同名（去空白比）就推那张；否则首表（= 顶层镜像那张，原兜底写的就是它）。主表规则用。"""
    index = _find_table(tables, name)
    return 0 if index is None else index


def has_table(table_data: Any, table: str) -> bool:
    """章节里有没有这张表：``sub_table_data`` 的键（精确，与 ``locate_table`` 同口径）、``_tables[].name``（去空白比）；
    旧单表格式看顶层 ``name``。子表规则据此判断章节是否就是目标（spec note-pull-followup-closure R2.3）。"""
    if not isinstance(table_data, dict) or not str(table or "").strip():
        return False
    sub = table_data.get("sub_table_data")
    if isinstance(sub, dict) and sub:
        return table in sub
    tables = table_data.get("_tables")
    if isinstance(tables, list) and tables:
        return _find_table(tables, table) is not None
    return bool(table_data.get("rows")) and _norm_header(table_data.get("name")) == _norm_header(table)


def sync_first_table_mirror(table_data: dict) -> None:
    """旧格式多表：推送改了 ``_tables[0]`` 后把顶层镜像 ``rows`` 同步过去（生成链 / 合计重算同口径）。

    有 ``sub_table_data`` 的章节不动；两边标签不一致（不是镜像关系）也不动。
    """
    sub = table_data.get("sub_table_data")
    tables = table_data.get("_tables")
    if (isinstance(sub, dict) and sub) or not (isinstance(tables, list) and tables and isinstance(tables[0], dict)):
        return
    first, top = tables[0].get("rows"), table_data.get("rows")
    if isinstance(first, list) and isinstance(top, list) and [row_label(r) for r in first] == [row_label(r) for r in top]:
        table_data["rows"] = copy.deepcopy(first)


def locate_table(table_data: Any, table: str, *, exact: bool = False) -> tuple[NoteTable | None, str | None]:
    """定位附注表；返回 (表, None) 或 (None, 中文跳过原因)。

    分级判断（spec: formula-push-note-skip-reduction · 需求 1.1–1.3）：
    - ``_source`` 明确非底稿 → 跳过
    - ``sub_table_data`` 存在且含目标子表 → 按子表定位
    - 无 ``sub_table_data`` 但有顶层 ``rows`` → 旧格式兜底

    ``exact``（子表规则）：旧格式也只认同名表，不回退首表（spec note-pull-followup-closure R2.3）。
    """
    if not isinstance(table_data, dict) or not table_data:
        return None, "附注章节尚无表格数据"

    source = table_data.get("_source")

    # ① 明确非底稿来源 → 跳过
    if source in _KNOWN_NON_WORKPAPER:
        return None, "附注由模板取数维护（尚未与底稿同步），公式推送不改写"

    # ② sub_table_data 存在 → 按子表定位（原有主路径）
    sub = table_data.get("sub_table_data")
    if isinstance(sub, dict) and sub:
        rows = sub.get(table)
        if not _is_sub_table(rows) and not exact:
            main = _main_sub_table_name(table_data, sub, table)
            if main is not None:
                table, rows = main, sub[main]
        if isinstance(rows, dict) and isinstance(rows.get("rows"), list):
            # 整表形态 {rows, columns, headers}（行按 values 列序存数）：与旧格式兜底同一认列口径
            keys, note = legacy_value_keys(rows)
            return NoteTable(rows=rows["rows"], value_keys=keys, section_locked=detect_manual_override(table_data),
                             column_note=note), None
        if not isinstance(rows, list):
            return None, f"附注中没有「{table}」表"
        cols = table_data.get("_sub_table_columns")
        defs = [d for d in ((cols or {}).get(table) or []) if isinstance(d, dict) and d.get("key")] if isinstance(
            cols, dict) else []
        label_def = next((d for d in defs if d.get("is_label")), defs[0] if defs else None)
        value_keys = [d["key"] for d in defs if d is not label_def]
        field_keys, note = _sub_table_field_keys(table, defs, label_def, value_keys)
        return NoteTable(rows=rows, value_keys=value_keys, section_locked=detect_manual_override(table_data),
                         column_note=note, field_keys={**sub_table_template_keys(table_data, table, defs, value_keys),
                                                       **field_keys}), None
    # ③ 无 sub_table_data → 旧格式兜底（需求 1.2）。有 ``_tables`` 就写它（编辑器显示的就是它，顶层 rows 只是首表
    #    镜像、由调用方写完后 ``sync_first_table_mirror``）；列按表头认（见 ``legacy_value_keys``）
    locked = detect_manual_override(table_data)
    tables = table_data.get("_tables")
    if isinstance(tables, list) and tables:
        index = _find_table(tables, table) if exact else _pick_table(tables, table)
        if index is None:
            return None, f"附注中没有「{table}」表"
        target = tables[index]
        rows = target.get("rows") if isinstance(target, dict) else None
        if not (isinstance(rows, list) and rows):
            return None, "附注章节无可定位的表格数据"
        keys, note = legacy_value_keys(target)
        return NoteTable(rows=rows, value_keys=keys, section_locked=locked, column_note=note), None
    rows = table_data.get("rows")
    if isinstance(rows, list) and rows:
        if exact and _norm_header(table_data.get("name")) != _norm_header(table):
            return None, f"附注中没有「{table}」表"
        keys, note = legacy_value_keys(table_data)
        return NoteTable(rows=rows, value_keys=keys, section_locked=locked, column_note=note), None

    return None, "附注章节无可定位的表格数据"


def row_label(row: Any) -> str:
    return str(row.get("label") or "").strip() if isinstance(row, dict) else ""


#: ③ 包含匹配里的调整 / 构成行：「减：长期股权投资减值准备」「其中：…」是另一个项目，去掉前缀后与取数标签相同才算它
_ADJUSTMENT_PREFIXES = ("减：", "减:", "加：", "加:", "其中：", "其中:")
#: 一边 = 另一边 + 这些后缀之一，算同一项目（其他应收款 → 其他应收款项、租赁负债 → 租赁负债净额）
_SAME_ITEM_SUFFIXES = ("项", "项目", "净额")
#: 一边 = 另一边 + 以这些字符开头的限定说明，算同一项目（应收账款——按账龄、固定资产_1601、交易性金融资产（注1））
_QUALIFIER_STARTS = "_（(-—－：:"


def _is_qualified(base: str, longer: str) -> bool:
    if longer == base or not longer.startswith(base):
        return False
    rest = longer[len(base):]
    return rest in _SAME_ITEM_SUFFIXES or rest[0] in _QUALIFIER_STARTS


def _contains_match(label: str, rl: str) -> bool:
    """③ 包含匹配是否认这一行：只认「同一项目的另一种写法」。

    原规则只要两边互相包含：2026-10-17 真库 dry-run 实测 长期股权投资 → 「减：长期股权投资减值准备」、长期借款 →
    「减：一年内到期的长期借款」、其他非流动金融资产 → 「其他」唯一命中照写；资本公积能落到兜底合计行，只因
    「其他资本公积」「其中：国有独享资本公积」同时命中、碰巧放弃（spec disclosure-note-template-word-realignment Task 26）。
    """
    for prefix in _ADJUSTMENT_PREFIXES:
        if rl.startswith(prefix):
            return rl[len(prefix):].strip() == label
    return _is_qualified(label, rl) or _is_qualified(rl, label)


def find_row(rows: Sequence[Any], labels: Sequence[str]) -> int | None:
    """按标签找行：①精确匹配 → ②去常见后缀 → ③包含匹配（唯一命中，见 ``_contains_match``）。

    spec: formula-push-note-skip-reduction · 需求 2.2
    spec: formula-push-note-row-matching · 需求 2.1–2.4
    """
    wanted = [str(label).strip() for label in labels if str(label or "").strip()]
    # ① 精确匹配
    for label in wanted:
        for index, row in enumerate(rows):
            if row_label(row) == label and not (isinstance(row, dict) and row.get("is_total")):
                return index
    # ② 去"小计"后缀再匹配（D1 noteType 带"小计"而附注行不带）
    _STRIP_SUFFIXES = ("小计",)
    for label in wanted:
        for suffix in _STRIP_SUFFIXES:
            if label.endswith(suffix):
                stripped = label[:-len(suffix)]
                if stripped:
                    for index, row in enumerate(rows):
                        if row_label(row) == stripped and not (isinstance(row, dict) and row.get("is_total")):
                            return index
    # ③ 包含匹配：label-in-row 或 row-in-label（spec: formula-push-note-row-matching · 需求 2.1）
    for label in wanted:
        if not label:
            continue
        candidates: list[int] = []
        for index, row in enumerate(rows):
            if isinstance(row, dict) and row.get("is_total"):
                continue  # AC 2.4: 合计行不参与模糊匹配
            rl = row_label(row)
            if not rl:
                continue
            if _contains_match(label, rl):
                candidates.append(index)
        if len(candidates) == 1:
            return candidates[0]  # AC 2.3: 唯一命中
        # len==0 or len>1: fall through

    # ④ 别名表映射（spec: formula-management-deep-optimization · R1.2）
    reverse = _build_reverse_aliases()
    aliases = _load_aliases()
    for label in wanted:
        if not label:
            continue
        canonical = reverse.get(label)
        if canonical is None:
            continue
        name_set = {canonical} | set(aliases.get(canonical, []))
        name_set.discard(label)
        for alias in sorted(name_set):
            for index, row in enumerate(rows):
                if isinstance(row, dict) and row.get("is_total"):
                    continue
                if row_label(row) == alias:
                    return index

    # ⑤ 去科目码后缀：「固定资产_1601」→「固定资产」再走精确+包含匹配
    #    底稿多科目 binding 的 note_label 格式为 「科目名_科目码」，附注行标签是纯中文名。
    for label in wanted:
        if "_" not in label:
            continue
        stem = label.rsplit("_", 1)[0].strip()
        if not stem:
            continue
        # 精确匹配去码后的中文名
        for index, row in enumerate(rows):
            if row_label(row) == stem and not (isinstance(row, dict) and row.get("is_total")):
                return index
        # 包含匹配去码后的中文名（唯一命中）
        candidates_stem: list[int] = []
        for index, row in enumerate(rows):
            if isinstance(row, dict) and row.get("is_total"):
                continue
            rl = row_label(row)
            if rl and _contains_match(stem, rl):
                candidates_stem.append(index)
        if len(candidates_stem) == 1:
            return candidates_stem[0]

    return None


def total_row_candidates(rows: Sequence[Any]) -> list[int]:
    """表里全部汇总行（``is_total`` 或 ``row_type=total``）的下标，按出现顺序。"""
    return [
        index for index, row in enumerate(rows)
        if isinstance(row, dict) and (row.get("is_total") or row.get("row_type") == "total")
    ]


def find_total_row(rows: Sequence[Any]) -> int | None:
    """找整表最终合计，优先级：明确 ``row_type=total`` / 标签「合计、总计」> 其他 is_total。

    一张表可同时有分段「小计」和末尾「合计」。合计按上方各行重算时要的是最终合计；倒序优先最终合计，只有小计时
    仍返回最后一个可用汇总行。🔴 「取数行对不上任何明细行、把科目余额兜底写进合计」不能用它挑行：有多个汇总行时
    科目余额是哪一段（原值合计还是账面价值合计、小计还是减去减值后的合计）由科目决定，引擎不知道，见
    ``engine._push_note`` 的兜底分支（只在恰好一个汇总行时兜底）。
    """
    candidates = total_row_candidates(rows)
    for index in reversed(candidates):
        row = rows[index]
        label = row_label(row).replace(" ", "")
        if row.get("row_type") == "total" or label in {"合计", "总计"}:
            return index
    return candidates[-1] if candidates else None


def _is_f3(row: Any, field: str) -> bool:
    """按位置读写：行无该业务键、但有 ``values`` 列表（投影器同优先级：业务键在先）。"""
    return isinstance(row, dict) and field not in row and isinstance(row.get("values"), list)


def read_cell(row: dict, field: str, value_keys: list[str]) -> tuple[bool, Any, str | None]:
    """读单元格：返回 (可定位, 当前值, 单元格模式)。F3 按列序取 values[i]。"""
    if _is_f3(row, field):
        if field not in value_keys:
            return False, None, None
        i = value_keys.index(field)
        values = row["values"]
        current = values[i] if i < len(values) else None
        mode = (row.get("_cell_modes") or {}).get(str(i))
        return True, current, mode
    return True, row.get(field), None


def write_cell(row: dict, field: str, value: float, value_keys: list[str]) -> None:
    number = js_json_number(value)
    if _is_f3(row, field):
        i = value_keys.index(field)
        values = row["values"]
        while len(values) <= i:
            values.append(None)
        values[i] = number
        return
    row[field] = number


def read_table_cell(table: NoteTable, row: dict, field: str) -> tuple[bool, Any, str | None]:
    """按表的字段映射读（``cell_key``）；映射为 None ⇒ 不可定位。"""
    key = cell_key(table, field)
    if key is None:
        return False, None, None
    return read_cell(row, key, table.value_keys)


def write_table_cell(table: NoteTable, row: dict, field: str, value: float) -> None:
    """按表的字段映射写；映射到别的列时顺手去掉此前误写的规则字段键（编辑器不显示的残留）。"""
    key = cell_key(table, field)
    if key is None:
        return
    write_cell(row, key, value, table.value_keys)
    if key != field and field not in table.value_keys:
        row.pop(field, None)


def external_mode(section_locked: bool, cell_mode: str | None) -> str | None:
    """整节人工覆盖或单元格 locked → locked；单元格 manual → manual；其余 None（按推送状态判）。"""
    if section_locked or cell_mode == "locked":
        return "locked"
    if cell_mode == "manual":
        return "manual"
    return None


def total_formula(rows: Sequence[Any], total_index: int, field: str | None, value_keys: list[str],
                  fixed: Sequence[int] = ()) -> float | None:
    """合计按 ``note_total_terms.resolved_total`` 的构成（「小计 − 减：坏账准备」）求值，判不准退回合计行之前各非合计行
    之和；一个数都没有 ⇒ ``None``（合计不知道，不是 0；2026-10-31 真库空表合计曾被写成 0）。"""
    from app.services.note_total_terms import resolved_total

    if field is None:
        return None

    def read(i: int) -> float | None:
        ok, current, _ = read_cell(rows[i], field, value_keys) if isinstance(rows[i], dict) else (False, None, None)
        return read_number(current) if ok else None

    planned, value = resolved_total(list(rows), total_index, read, fixed)
    if planned:  # 存量格带浮点尾差（23125478.029999997）：去掉 6 位以下的尾差，分与比例都不受影响
        return None if value is None else round(float(value), 6)
    numbers = [n for i, r in enumerate(rows[:total_index])
               if isinstance(r, dict) and not r.get("is_total") and (n := read(i)) is not None]
    total = 0.0
    for number in numbers:  # 逐项相加（不用 sum()：3.12 起是补偿求和，与历史推送值尾差不同）
        total += number
    return total if numbers else None


def has_obscured_data(table_data: dict, table_name: str) -> str | None:
    """检查附注章节是否有会被骨架遮挡的数据（需求 5.2）。

    如果 sub_table_data 以外有非空非零数值（顶层 rows/_tables 有业务数据）、
    或 sub_table_data 里该表以外的子表有人工/锁定单元格，返回中文原因；否则 None。

    只检查该表**缺失**时的「原表格」——即 rows / _tables 里可能存在用户不可见
    但将被骨架覆盖的数据。
    """
    rows = table_data.get("rows")
    if isinstance(rows, list):
        for r in rows:
            if not isinstance(r, dict):
                continue
            for k, v in r.items():
                if k in ("label", "row_type", "is_total", "is_label") or k.startswith("_"):
                    continue
                # spec: formula-push-note-skip-reduction · 需求 4.1
                # values 是列表，逐元素检查（[None, None] 不算有数据）
                if k == "values":
                    if isinstance(v, list) and any(
                        e is not None and e != 0 and e != "" and e != "0"
                        for e in v
                    ):
                        return f"顶层 rows 含非空数值（values={v!r}）"
                    continue
                if v is not None and v != 0 and v != "" and v != "0":
                    return f"顶层 rows 含非空数值（{k}={v!r}）"
    tables = table_data.get("_tables")
    if isinstance(tables, list):
        for t in tables:
            if not isinstance(t, dict):
                continue
            t_rows = t.get("rows")
            if isinstance(t_rows, list) and len(t_rows) > 0:
                for r in t_rows:
                    if not isinstance(r, dict):
                        continue
                    vals = r.get("values")
                    if isinstance(vals, list):
                        for v in vals:
                            if v is not None and v != 0 and v != "" and v != "0":
                                return f"_tables 含非空数值"
    return None
