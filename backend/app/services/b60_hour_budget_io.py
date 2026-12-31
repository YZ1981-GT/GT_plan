"""B60-1 工时表的 Excel 导出 / 导入（spec b60-hour-budget-excel-roundtrip）。

数据在 B60-1 自己底稿名下 ``checklist_responses`` 的 ``B60-1-hour-budget-rows``（remark 是 JSON
行数组，行身份 ``rowUuid``）。导出用权威模板，导入按隐藏 J 列认行，合并规则与在线编辑回写同一个
函数（``merge_projection_into_store_rows``）：只写可编辑列、文件里没有的行保留、新行没填姓名不建。

布局常量、列映射、模板行身份全部取自在线编辑那份定义（``pilot_simple_checklist``），本模块不另抄。
"""
from __future__ import annotations

import hashlib
import json
import uuid
from copy import copy
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any, Final, Iterable, Mapping, Sequence

import sqlalchemy as sa
from openpyxl import load_workbook
from openpyxl.utils import column_index_from_string
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.workpaper_sync import pilot_simple_checklist as _pilot
from app.services.workpaper_sync.canonical_paths import TEMPLATE_ROOT
from app.services.workpaper_sync.contracts import ValueType
from app.services.workpaper_sync.merge import ValueNormalizationError, normalize_value

WP_CODE: Final[str] = "B60-1"
STORE_ITEM_ID: Final[str] = _pilot.STORE_ITEM_ID
ROW_ID_KEY: Final[str] = _pilot.ROW_IDENTITY_STORE_KEY
SHEET: Final[str] = _pilot.MANAGED_SHEET
FIRST_ROW: Final[int] = _pilot.FIRST_DATA_ROW
LAST_TEMPLATE_ROW: Final[int] = _pilot.LAST_DATA_ROW
FOOTER_ROW: Final[int] = _pilot.FOOTER_ROW
UUID_COL: Final[str] = _pilot.UUID_COL
FOOTER_MARKER: Final[str] = _pilot.FOOTER_MARKER

#: (字段, 列, 模式, 值类型, 表头单元格, 表头文字)，顺序即列序 A→I。
FIELDS: Final = _pilot.MANAGED_FIELD_SPECS
EDITABLE: Final[tuple[tuple[str, str, str], ...]] = tuple(
    (key, col, vtype) for key, col, mode, vtype, _cell, _label in FIELDS if mode == "editable"
)
_FORMULA_COLS: Final[tuple[str, ...]] = tuple(col for _k, col, mode, *_ in FIELDS if mode == "formula")
_LAST_COL_INDEX: Final[int] = column_index_from_string(UUID_COL)
#: 同一张表里认不出 J 列身份的行，按行号与内容派生稳定 id（同一文件重复导入得到同一 id）。
_IMPORT_NAMESPACE: Final[uuid.UUID] = uuid.UUID("5d0c8b0e-7f53-4c55-9f0e-b60100000001")
XLSX_MIME: Final[str] = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"


class B601NotFound(LookupError):
    """底稿不存在、已删除，或不是 B60-1。"""


@dataclass(frozen=True)
class ParsedRow:
    row: int
    row_uuid: str
    values: dict[str, Any]
    #: J 列带身份 = 来自「导出数据」，空格就是清空；否则（空白模板 / 新插入的行）只写填了的格。
    explicit: bool = True


@dataclass
class ImportStats:
    total: int = 0
    updated: int = 0
    added: int = 0
    kept: int = 0
    written: bool = False
    warnings: list[str] = field(default_factory=list)


def template_row_uuid(row: int) -> str:
    """模板行身份，与在线编辑插桩写进 J 列的相同（``GTROW-B601-0007``）。"""
    return _pilot.instrumentation_spec().row_uuid(row)


def read_template_bytes() -> bytes:
    """读权威模板并核对哈希；模板被改过就报错，不拿一份未知的模板导出。"""
    data = (TEMPLATE_ROOT / _pilot.TEMPLATE_RELATIVE_PATH).read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if digest != _pilot.TEMPLATE_SHA256:
        raise RuntimeError(f"B60-1 工时表模板已变化（sha256={digest}），请联系管理员核对模板")
    return data


# ═══ 导出 ═══════════════════════════════════════════════════════════════════


def _excel_value(value: Any, vtype: str) -> Any:
    """金额列的数字字符串写成数字（费用预算公式才能算）；其余原样。"""
    if vtype == "amount" and isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            num = normalize_value(text, ValueType.amount)
        except ValueNormalizationError:
            return value
        return int(num) if num == num.to_integral_value() else float(num)
    return value


def _copy_row_style(ws, src: int, dst: int) -> None:
    for col in range(1, _LAST_COL_INDEX + 1):
        s, d = ws.cell(src, col), ws.cell(dst, col)
        if s.has_style:
            d._style = copy(s._style)
    height = ws.row_dimensions[src].height
    if height is not None:
        ws.row_dimensions[dst].height = height


def build_workbook(rows: Sequence[Mapping[str, Any]], *, template: bool = False) -> bytes:
    """权威模板 + 工时行。模板行身份的行写回原行，其余接在第 23 行之后、「合计」之前。

    ``template=True``（导出模板）时 J 列留空：导入时这些行只写填了的格，不会清掉已有数据。
    """
    wb = load_workbook(BytesIO(read_template_bytes()))
    ws = wb[SHEET]
    template_rows = {template_row_uuid(r): r for r in range(FIRST_ROW, LAST_TEMPLATE_ROW + 1)}
    placed: dict[int, Mapping[str, Any]] = {}
    extra: list[Mapping[str, Any]] = []
    seen: set[str] = set()
    for row in rows:
        rid = str(row.get(ROW_ID_KEY) or "").strip()
        if rid and rid in seen:
            continue  # 同一身份只导一次（存量重复行由页面处理，不在文件里复制）
        if rid:
            seen.add(rid)
        if rid in template_rows:
            placed[template_rows[rid]] = row
        else:
            extra.append(row)

    if extra:
        ws.insert_rows(FOOTER_ROW, amount=len(extra))
        for offset in range(len(extra)):
            r = FOOTER_ROW + offset
            _copy_row_style(ws, LAST_TEMPLATE_ROW, r)
            for col in _FORMULA_COLS:
                ws[f"{col}{r}"] = f"=(C{r}+D{r})*E{r}"
        footer = FOOTER_ROW + len(extra)
        ws.print_area = f"A1:H{footer}"
        for offset, row in enumerate(extra):
            placed[FOOTER_ROW + offset] = row

    last_data_row = LAST_TEMPLATE_ROW + len(extra)
    for r in range(FIRST_ROW, last_data_row + 1):
        row = placed.get(r)
        if row is not None:
            # 整行按存储写（缺的字段写空）：不让模板预置的级别冒充这一行的数据
            for key, col, vtype in EDITABLE:
                ws[f"{col}{r}"] = _excel_value(row.get(key), vtype)
            rid = str(row.get(ROW_ID_KEY) or "").strip()
        else:
            rid = "" if template else template_row_uuid(r)
        ws[f"{UUID_COL}{r}"] = rid or None
    ws.column_dimensions[UUID_COL].hidden = True

    out = BytesIO()
    wb.save(out)
    wb.close()
    return out.getvalue()


# ═══ 导入：解析 ══════════════════════════════════════════════════════════════


def _cell_text(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return value if isinstance(value, str) else str(value)


def _cell_amount(value: Any) -> Any:
    if isinstance(value, str):
        text = value.strip()
        return text or None
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def parse_workbook(content: bytes) -> list[ParsedRow]:
    """读「B60-1工时预算与控制表」页的数据行；结构不对抛 ValueError（不写库）。"""
    try:
        wb = load_workbook(BytesIO(content), data_only=True)
    except Exception as exc:  # noqa: BLE001 — 任何读不开都按「不是 xlsx」报给用户
        raise ValueError("文件无法按 xlsx 读取，请上传从本页导出的 B60-1 工时表") from exc
    try:
        if SHEET not in wb.sheetnames:
            raise ValueError(f"文件里没有「{SHEET}」页")
        ws = wb[SHEET]
        wrong = [
            f"{cell}（应为「{label}」）"
            for _key, _col, _mode, _vtype, cell, label in FIELDS
            if str(ws[cell].value or "").strip() != label
        ]
        if wrong:
            raise ValueError("表头与 B60-1 工时表模板不一致：" + "、".join(wrong))
        footer = next(
            (r for r in range(FIRST_ROW, ws.max_row + 1) if str(ws[f"A{r}"].value or "").strip() == FOOTER_MARKER),
            None,
        )
        if footer is None:
            raise ValueError(f"A 列找不到「{FOOTER_MARKER}」行，无法确定数据区")

        raw: list[tuple[int, str, dict[str, Any]]] = []
        for r in range(FIRST_ROW, footer):
            values: dict[str, Any] = {}
            for key, col, vtype in EDITABLE:
                v = ws[f"{col}{r}"].value
                values[key] = _cell_amount(v) if vtype == "amount" else _cell_text(v)
            raw.append((r, (_cell_text(ws[f"{UUID_COL}{r}"].value) or "").strip(), values))
    finally:
        wb.close()

    claimed: dict[str, int] = {}
    dupes: list[str] = []
    for r, rid, _v in raw:
        if not rid:
            continue
        if rid in claimed:
            dupes.append(f"第 {claimed[rid]} 行与第 {r} 行")
        claimed.setdefault(rid, r)
    if dupes:
        raise ValueError("隐藏 J 列的行身份重复（" + "、".join(dupes) + "），请删除复制出来的行后重新导入")

    parsed: list[ParsedRow] = []
    for r, rid, values in raw:
        explicit = bool(rid)
        if not rid:
            # 模板行位置按行号取模板行身份（与在线编辑同一个 id）；模板区以外或已被占用的派生稳定 id
            candidate = template_row_uuid(r) if r <= LAST_TEMPLATE_ROW else ""
            if not candidate or candidate in claimed:
                seed = f"{r}|{values.get('grade') or ''}|{values.get('member_name') or ''}"
                candidate = f"GTROW-B601-IMP-{uuid.uuid5(_IMPORT_NAMESPACE, seed)}"
            rid = candidate
            claimed[rid] = r
        parsed.append(ParsedRow(row=r, row_uuid=rid, values=values, explicit=explicit))
    return parsed


# ═══ 导入：合并 ══════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class _FieldValue:
    row_key: str
    value: Any
    is_protected: bool = False


class _Projection:
    """``merge_projection_into_store_rows`` 只用到 ``stable_keys()`` 与 ``get()``。"""

    def __init__(self, values: dict[str, _FieldValue]) -> None:
        self._values = values

    def stable_keys(self) -> Iterable[str]:
        return list(self._values)

    def get(self, key: str) -> _FieldValue | None:
        return self._values.get(key)


def _same(old: Any, new: Any, vtype: str) -> bool:
    if old in (None, "") or new in (None, ""):
        return old in (None, "") and new in (None, "")
    try:
        return normalize_value(old, ValueType(vtype)) == normalize_value(new, ValueType(vtype))
    except ValueNormalizationError:
        return str(old) == str(new)


def merge_rows(
    parsed: Sequence[ParsedRow], base_rows: Sequence[Mapping[str, Any]], *, fill_empty: bool = False
) -> tuple[list[dict[str, Any]], ImportStats]:
    """把文件行合进现存行。值与原值规范化后相同（``"8"`` 与 ``8``）就喂原值，存储不变。

    ``fill_empty``（批量导入「只填空位」）：已有行里非空的格不动，只填空格；新行照建。
    现存行缺行身份或身份重复时拒绝（合并按身份建索引，会丢行或把两行并成一行）。
    """
    if fill_empty:
        # 判空与批量导入其他科目同一口径（None / 空串 / 纯空白）；惰性导入：bulk_tab 包导入时会导入本模块
        from app.services.bulk_tab.conflict_resolver import is_field_empty
    else:
        is_field_empty = None
    ids = [str(r.get(ROW_ID_KEY) or "").strip() for r in base_rows]
    if not all(ids):
        raise ValueError("现存工时行里有缺行身份的行，无法按行合并，请先在页面上检查工时表")
    if len(set(ids)) != len(ids):
        raise ValueError("现存工时行里有重复的行身份，无法按行合并，请先在页面上检查工时表")
    by_id = dict(zip(ids, base_rows))
    values: dict[str, _FieldValue] = {}
    for prow in parsed:
        base = by_id.get(prow.row_uuid)
        for key, _col, vtype in EDITABLE:
            new = prow.values.get(key)
            if not prow.explicit and new in (None, ""):
                continue  # 空白模板 / 新插入的行：空格不清原值
            if is_field_empty is not None and base is not None and not is_field_empty(base.get(key)):
                continue  # 只填空位：已有内容不覆盖
            if base is not None and key in base and _same(base[key], new, vtype):
                new = base[key]
            values[f"{_pilot.ROWS_TABLE_KEY}/{prow.row_uuid}/{key}"] = _FieldValue(prow.row_uuid, new)

    merged, _applied, _visited, touched = _pilot.merge_projection_into_store_rows(
        projection=_Projection(values), base_rows=list(base_rows)
    )

    in_file = {p.row_uuid for p in parsed}
    stats = ImportStats(total=len(merged))
    stats.added = sum(1 for r in merged if str(r.get(ROW_ID_KEY)) not in by_id)
    stats.updated = len(touched & set(by_id))
    stats.kept = sum(1 for rid in by_id if rid not in in_file)
    # 不用合并函数的改动计数：没填姓名的新行会先计一次改动、再被丢掉
    stats.written = merged != [dict(r) for r in base_rows]
    if stats.kept:
        stats.warnings.append(f"有 {stats.kept} 行在文件里找不到，已保留未删除")
    nameless = [
        p.row
        for p in parsed
        if p.row_uuid not in by_id
        and not str(p.values.get("member_name") or "").strip()
        and any(v not in (None, "") for k, v in p.values.items() if k != "grade")
    ]
    if nameless:
        rows_text = "、".join(f"第 {r} 行" for r in nameless)
        stats.warnings.append(f"{rows_text}没有填姓名，未导入（新行要先填姓名）")
    return merged, stats


# ═══ 数据库入口 ═══════════════════════════════════════════════════════════════


async def _assert_b601(db: AsyncSession, wp_id: Any) -> None:
    row = (
        await db.execute(
            sa.text(
                "SELECT wi.wp_code FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id "
                "WHERE wp.id = :wp_id AND wp.is_deleted = false"
            ),
            {"wp_id": str(wp_id)},
        )
    ).first()
    if row is None:
        raise B601NotFound("底稿不存在或已删除")
    if row[0] != WP_CODE:
        raise ValueError(f"这张底稿是 {row[0]}，工时表导入导出只用于 B60-1")


async def load_rows(db: AsyncSession, wp_id: Any) -> list[dict[str, Any]]:
    await _assert_b601(db, wp_id)
    remark = (
        await db.execute(
            sa.text("SELECT remark FROM checklist_responses WHERE wp_id = :wp_id AND item_id = :item"),
            {"wp_id": str(wp_id), "item": STORE_ITEM_ID},
        )
    ).scalar()
    if not remark:
        return []
    try:
        rows = json.loads(remark)
    except (TypeError, ValueError) as exc:
        raise ValueError("现存工时行数据无法解析，请先在页面上检查工时表") from exc
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        raise ValueError("现存工时行数据不是行数组，请先在页面上检查工时表")
    return rows


async def export_template(db: AsyncSession, wp_id: Any) -> bytes:
    await _assert_b601(db, wp_id)
    return build_workbook([], template=True)


async def export_data(db: AsyncSession, wp_id: Any) -> bytes:
    return build_workbook(await load_rows(db, wp_id))


#: 批量导入的冲突策略（``bulk_tab.single_tab_adapter.ConflictStrategy``）；页面导入只用 overwrite。
_STRATEGIES: Final[frozenset[str]] = frozenset({"overwrite", "fill-empty", "reject"})


async def import_data(db: AsyncSession, wp_id: Any, content: bytes, *, strategy: str = "overwrite") -> ImportStats:
    """解析 → 合并 → 有变化才写；只 flush 不 commit（路由 / 批量导入的 worker 提交）。

    ``strategy``：overwrite = 按行合并；fill-empty = 已有行只填空格；reject = 工时表已有数据且这次会改动时
    抛 ``ConflictRejected``（整表不写），不改动时照常返回。未知策略报错，不回退成覆盖。
    """
    from app.services.checklist_response_writer import ChecklistResponseWriter

    if strategy not in _STRATEGIES:
        raise ValueError(f"不支持的导入策略：{strategy}")
    base = await load_rows(db, wp_id)
    merged, stats = merge_rows(parse_workbook(content), base, fill_empty=strategy == "fill-empty")
    if strategy == "reject" and stats.written and any(
        any(row.get(key) not in (None, "") for key, _col, _vt in EDITABLE) for row in base
    ):
        from app.services.bulk_tab.conflict_resolver import ConflictRejected

        raise ConflictRejected(sheet_code=WP_CODE, conflicting_item_ids=[STORE_ITEM_ID])
    if stats.written:
        writer = await ChecklistResponseWriter.for_workpaper(db, wp_id)
        await writer.upsert(STORE_ITEM_ID, remark=json.dumps(merged, ensure_ascii=False))
    return stats


def download_name(kind: str) -> str:
    return f"B60-1_审计项目工时预算与控制表_{kind}.xlsx"
