"""xlsx `<dimension>` 谎报守卫：openpyxl ``read_only`` 静默丢行的检测与回退判据。

## 缺陷（2026-12-02 实测）

Excel 导出偶尔把 sheet 的 `<dimension ref>` 写成只有 ``A1``（正确应如 ``A1:AS348803``）。
`openpyxl.load_workbook(read_only=True)` **完全信任** 这个元数据：

| 文件 | zip 内真实 ``<row>`` 数 | ``<dimension>`` | openpyxl read_only 读到 |
| --- | --- | --- | --- |
| 陕西华氏 72.9 MB | 497,711 | ``A1`` | **1 行** |
| 安徽 58.2 MB | 348,803 | ``A1:AS348803`` | 348,803 行 |

`read_only=False`（全量加载）与 `python-calamine` **都忽略 dimension**，读到全部行。

## 为什么原「0 行回退」拦不住

`excel_parser._iter_with_fallback` 的判据是 ``if yielded > 0: return`` ——
dimension 谎报时 openpyxl 仍返回 **1 行**（不是 0 行）⇒ 判据不成立 ⇒ **不回退** ⇒
**静默只导入 1 行，无任何报错**。

## 本模块提供的判据

:func:`count_declared_rows` 从 zip 里**直接数 `sheetData` 的 `<row>` 元素**（不解压整表，
只流式读目标 sheet 的 XML），给出「这个 sheet 真实有多少行」的独立口径。

调用方据此判断：read_only 读到的行数 << zip 声明的行数 ⇒ 元数据不可信 ⇒ 回退全量加载。

## 为什么不用 `<dimension>`

它**本身就是不可信的那个来源**。数 `<row>` 元素是唯一不依赖元数据的口径。

## 性能

只做**一次流式扫描**目标 sheet 的 XML（`iterparse` 级别），50 万行约 1~3 秒 ——
相对于 openpyxl 全量解析 40 秒，代价可忽略；且仅在「可疑」（读到的行数异常少）时调用。
"""

from __future__ import annotations

import logging
import re
import zipfile
from pathlib import Path
from typing import Any

__all__ = [
    "CountResult",
    "count_declared_rows",
    "dimension_is_suspect",
    "resolve_sheet_xml",
]

logger = logging.getLogger(__name__)

#: `<dimension ref="A1">` / `"A1:A1"` 这两种写法都表示「只有一格」，几乎必然是谎报。
_SINGLE_CELL_DIMS = frozenset({"A1", "A1:A1"})

_DIMENSION_RE = re.compile(rb'<dimension\s+ref="([^"]*)"')
_SHEET_DATA_RE = re.compile(rb"<sheetData[\s/>]")
_ROW_TAG_RE = re.compile(rb"<row[\s/>]")


class CountResult:
    """``count_declared_rows`` 的结果。

    ``rows``：``sheetData`` 里 ``<row>`` 元素个数；``None`` 表示无法确定（读取失败等）。
    ``dimension``：`<dimension ref>` 原值（可能缺失）。
    ``ok``：扫描本身成功与否（False 时 ``reason`` 说明原因）。
    """

    __slots__ = ("rows", "dimension", "ok", "reason")

    def __init__(self, rows: int | None, dimension: str | None, ok: bool, reason: str | None = None):
        self.rows = rows
        self.dimension = dimension
        self.ok = ok
        self.reason = reason

    def __repr__(self) -> str:  # pragma: no cover - 调试用
        return (f"CountResult(rows={self.rows}, dimension={self.dimension!r}, "
                f"ok={self.ok}, reason={self.reason!r})")


def resolve_sheet_xml(zf: zipfile.ZipFile, sheet_name: str) -> str | None:
    """按 sheet 名找到它在 zip 里的 ``xl/worksheets/*.xml`` 路径。

    xlsx 的 sheet 名 → XML 路径映射在 ``xl/workbook.xml`` 的 ``<sheet name r:id>``
    + ``xl/_rels/workbook.xml.rels`` 的 ``rId → target``。**必须按映射解析**，
    不能假设「第 N 个 sheet 就是 sheetN.xml」（实测目录顺序与声明顺序不一致的样本存在）。
    """
    try:
        wb_xml = zf.read("xl/workbook.xml").decode("utf-8", "replace")
        rels_xml = zf.read("xl/_rels/workbook.xml.rels").decode("utf-8", "replace")
    except KeyError:
        return None

    # <sheet name="..." sheetId="1" r:id="rId3"/>
    m = re.search(
        r'<sheet\b[^>]*\bname="([^"]*)"[^>]*\br:id="([^"]*)"', wb_xml
    )
    target_rid = None
    for sm in re.finditer(r'<sheet\b[^>]*/?>', wb_xml):
        tag = sm.group(0)
        nm = re.search(r'\bname="([^"]*)"', tag)
        rid = re.search(r'\br:id="([^"]*)"', tag)
        if nm and rid and nm.group(1) == sheet_name:
            target_rid = rid.group(1)
            break
    if target_rid is None:
        # 名字里有 XML 转义字符（&amp; 等）时退化：按顺序取同名位置
        names = re.findall(r'<sheet\b[^>]*\bname="([^"]*)"', wb_xml)
        if sheet_name in names:
            idx = names.index(sheet_name)
            rids = re.findall(r'<sheet\b[^>]*\br:id="([^"]*)"', wb_xml)
            if idx < len(rids):
                target_rid = rids[idx]
    _ = m
    if target_rid is None:
        return None

    # <Relationship Id="rId3" Type=".../worksheet" Target="worksheets/sheet1.xml"/>
    for rm in re.finditer(r'<Relationship\b[^>]*/?>', rels_xml):
        tag = rm.group(0)
        rid = re.search(r'\bId="([^"]*)"', tag)
        tgt = re.search(r'\bTarget="([^"]*)"', tag)
        if rid and tgt and rid.group(1) == target_rid:
            target = tgt.group(1).lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            return target
    return None


def _count_rows_streaming(fh: Any) -> int:
    """流式读 sheet XML，数 ``<row`` 出现次数（只读 sheetData 区段）。"""
    n = 0
    carry = b""
    in_data = False
    while True:
        block = fh.read(1 << 20)          # 1 MB 块
        if not block:
            break
        buf = carry + block
        if not in_data:
            m = _SHEET_DATA_RE.search(buf)
            if m is None:
                carry = buf[-64:]
                continue
            in_data = True
            buf = buf[m.end():]
        n += len(_ROW_TAG_RE.findall(buf))
        carry = buf[-8:]                   # 保留尾部，避免 `<row` 被块边界切断
    return n


def count_declared_rows(path: str | Path, sheet_name: str) -> CountResult:
    """数目标 sheet 在 zip 里真实的 ``<row>`` 个数（不看 ``<dimension>``）。

    纯只读，不解压整册、不进内存。失败时返回 ``ok=False``，调用方应**视为不可判断**
    （不能当成「行数正常」放行）。
    """
    p = Path(path)
    if not p.is_file():
        return CountResult(None, None, False, "file not found")
    try:
        with zipfile.ZipFile(p) as zf:
            sheet_xml = resolve_sheet_xml(zf, sheet_name)
            if sheet_xml is None:
                return CountResult(None, None, False, "sheet xml not resolved")
            with zf.open(sheet_xml) as fh:
                head = fh.read(4096)
                dim_m = _DIMENSION_RE.search(head)
                dimension = dim_m.group(1).decode("utf-8", "replace") if dim_m else None
                fh.seek(0)
                rows = _count_rows_streaming(fh)
            return CountResult(rows, dimension, True)
    except Exception as exc:  # noqa: BLE001 - 守卫失败不应打断导入，但要标记不可判断
        logger.warning("count_declared_rows failed for %s / %s: %s", p, sheet_name, exc)
        return CountResult(None, None, False, f"{type(exc).__name__}: {exc}")


def dimension_is_suspect(dimension: str | None) -> bool:
    """``<dimension>`` 是否指向「只有一格」——这类值对多行表几乎必然是谎报。"""
    return (dimension or "").strip() in _SINGLE_CELL_DIMS
