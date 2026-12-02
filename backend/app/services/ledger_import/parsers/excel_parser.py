"""Excel 流式解析器（openpyxl）。

职责（见 design.md §11 / Sprint 2 Task 21 / Sprint 6 Task S6-11）：

- 按 chunk 生成行数据（50,000 行/chunk，经验值兼顾内存与 COPY 效率）。
- 复用 `detector.detect_header_row` 的表头结果，从 `data_start_row` 开始流式读。
- openpyxl read_only=True + iter_rows 避免将整个文件加载到内存。
- read_only 对部分 xlsx（合并表头/特殊样式）返回 0 行，自动回退 read_only=False。
- bytes 入口和 path 入口共用底层 `_iter_from_workbook` 函数（S6-11 合并双实现）。

每个 chunk 是一个 list[list[Any]]，每行是一个 list of cell values
（str/int/float/None — 不在此处强制转 str，由 writer 负责类型转换）。
"""

from __future__ import annotations

import io
import logging
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Generator

import openpyxl

__all__ = ["iter_excel_rows", "iter_excel_rows_from_path", "CHUNK_SIZE"]

logger = logging.getLogger(__name__)

CHUNK_SIZE = 50_000  # rows per chunk (design §11)


@contextmanager
def _open_workbook(source, *, read_only: bool):
    """统一的 workbook 打开/关闭上下文（bytes 或 path）。"""
    wb = None
    try:
        wb = openpyxl.load_workbook(source, read_only=read_only, data_only=True)
        yield wb
    finally:
        if wb is not None:
            try:
                wb.close()
            except Exception:  # noqa: BLE001
                pass


def _iter_from_workbook(
    wb,
    sheet_name: str,
    *,
    data_start_row: int,
    chunk_size: int,
    forward_fill_cols: list[int] | None = None,
) -> Generator[list[list[Any]], None, None]:
    """已打开的 workbook → 流式 yield chunk。

    forward_fill_cols：合并单元格向下填充（None → 上一行非空值）。
    """
    if sheet_name not in wb.sheetnames:
        raise RuntimeError(
            f"Sheet '{sheet_name}' not found. Available: {wb.sheetnames}"
        )

    ws = wb[sheet_name]
    # openpyxl 1-based；data_start_row 0-based
    min_row = data_start_row + 1
    chunk: list[list[Any]] = []

    # forward-fill 上一行记忆值（跨 chunk 保持）
    prev_values: dict[int, Any] = {}
    ff_cols = set(forward_fill_cols or [])

    for row_tuple in ws.iter_rows(min_row=min_row, values_only=True):
        row_list = list(row_tuple)
        # 执行 forward-fill
        if ff_cols:
            for col_idx in ff_cols:
                if col_idx < len(row_list):
                    val = row_list[col_idx]
                    if val is None or (isinstance(val, str) and not val.strip()):
                        # 空值 → 用上一行值填
                        if col_idx in prev_values:
                            row_list[col_idx] = prev_values[col_idx]
                    else:
                        # 非空值 → 更新记忆
                        prev_values[col_idx] = val

        chunk.append(row_list)
        if len(chunk) >= chunk_size:
            yield chunk
            chunk = []

    if chunk:
        yield chunk


def _expect_dimension_lie(source) -> bool:
    """零成本预检：这个文件的 ``<dimension>`` 是否只报一格（``A1`` / ``A1:A1``）。

    只读 zip 前 4KB 拿到 ``<dimension ref>``，不解析整表、不进内存。

    bytes 入口拿不到路径 ⇒ 返回 ``False``（交给下面的运行时判据兜底）。
    """
    if not isinstance(source, (str, Path)):
        return False
    try:
        import zipfile

        from .xlsx_dimension_guard import _DIMENSION_RE, dimension_is_suspect, resolve_sheet_xml
    except Exception:  # noqa: BLE001
        return False
    try:
        with zipfile.ZipFile(str(source)) as zf:
            # 任一 worksheet 的 dimension 只报一格就足够怀疑（通常只有一张表）
            for info in zf.infolist():
                if not (info.filename.startswith("xl/worksheets/")
                        and info.filename.endswith(".xml")):
                    continue
                with zf.open(info.filename) as fh:
                    head = fh.read(4096)
                m = _DIMENSION_RE.search(head)
                if m and dimension_is_suspect(m.group(1).decode("utf-8", "replace")):
                    return True
            _ = resolve_sheet_xml      # 保留导入以便调用方按需扩展
            return False
    except Exception:  # noqa: BLE001 - 预检失败不得打断导入
        return False


def _iter_full_load(
    source, sheet_name: str, data_start_row: int, chunk_size: int, *,
    forward_fill_cols: list[int] | None = None,
) -> Generator[list[list[Any]], None, None]:
    """``read_only=False`` 全量加载（忽略 ``<dimension>``，读到全部行）。"""
    try:
        if isinstance(source, io.BytesIO):
            source.seek(0)
        with _open_workbook(source, read_only=False) as wb:
            yield from _iter_from_workbook(
                wb, sheet_name,
                data_start_row=data_start_row,
                chunk_size=chunk_size,
                forward_fill_cols=forward_fill_cols,
            )
    except RuntimeError:
        raise
    except Exception as exc:
        logger.exception("Excel parsing (full-load) failed for '%s'", sheet_name)
        raise RuntimeError(
            f"Excel parsing failed for sheet '{sheet_name}': {exc}"
        ) from exc


def _iter_with_fallback(
    source,
    source_desc: str,
    sheet_name: str,
    data_start_row: int,
    chunk_size: int,
    *,
    forward_fill_cols: list[int] | None = None,
) -> Generator[list[list[Any]], None, None]:
    """尝试 read_only=True 流式；读到行数与文件宣告不符时回退 read_only=False。

    🔴 原判据是「0 行才回退」，但 xlsx 的 ``<dimension ref="A1">`` 谎报时
    ``read_only=True`` 会返回 **1 行**（不是 0 行）⇒ 判据不成立 ⇒ 静默只导入 1 行。
    实测：陕西华氏 72.9 MB / 497,711 行的表，dimension 写成 A1，
    read_only 只读到 1 行，全量加载与 calamine 都读到 497,711 行。
    """
    # 🔴 **先预检再流式**，不能「边 yield 边判断」：
    # 截断成立说明这次读的产物是废的，而已经 yield 出去的 chunk 收不回来
    # （踩过：lying 文件 dsr=0 读到「1 行 + 回退 400 行」= 401，重复了一行）。
    # 也不能「全缓冲后判断」—— 那会让 read_only 的内存优势消失。
    if _expect_dimension_lie(source):
        logger.warning(
            "Excel <dimension> 只报一格（%s，sheet='%s'），直接走全量加载（read_only 会截断）",
            source_desc, sheet_name,
        )
        yield from _iter_full_load(
            source, sheet_name, data_start_row, chunk_size,
            forward_fill_cols=forward_fill_cols,
        )
        return

    yielded = 0
    try:
        with _open_workbook(source, read_only=True) as wb:
            for chunk in _iter_from_workbook(
                wb, sheet_name,
                data_start_row=data_start_row,
                chunk_size=chunk_size,
                forward_fill_cols=forward_fill_cols,
            ):
                yielded += len(chunk)
                yield chunk
    except RuntimeError:
        raise
    except Exception as exc:
        logger.exception("Excel parsing (read_only) failed for '%s'", sheet_name)
        raise RuntimeError(
            f"Excel parsing failed for sheet '{sheet_name}': {exc}"
        ) from exc

    if yielded > 0 and not _read_only_rows_look_truncated(
        source, sheet_name, yielded, source_desc, data_start_row=data_start_row,
    ):
        return

    # Fallback: read_only=False（dimension 谎报 / 某些 xlsx read_only 返回 0 行）
    #
    # 🔴 这里 `yielded` 必然为 0 —— 非 0 且判截断时已经在上面的预检拦掉了，
    # 但预检只看 `<dimension>`；若 dimension 正常而 read_only 仍 0 行（合并表头等），
    # 走到这里也安全：0 行时调用方一个 chunk 都没收到，回退不会重复。
    logger.warning(
        "Excel read_only 未读到行（%d 行，%s，sheet='%s'），回退全量加载",
        yielded, source_desc, sheet_name,
    )
    yield from _iter_full_load(
        source, sheet_name, data_start_row, chunk_size,
        forward_fill_cols=forward_fill_cols,
    )


def iter_excel_rows(
    content: bytes,
    sheet_name: str,
    *,
    data_start_row: int = 1,
    chunk_size: int = CHUNK_SIZE,
    forward_fill_cols: list[int] | None = None,
) -> Generator[list[list[Any]], None, None]:
    """Yield chunks from xlsx bytes. read_only + 自动回退。

    Parameters
    ----------
    forward_fill_cols : list[int] | None
        0-based 列索引，这些列的 None 值会被上一行的非空值填充。
        典型场景：科目编码列（银行存款 4 行只在第 1 行显示）。默认 None = 不填充。
    """
    source = io.BytesIO(content)
    yield from _iter_with_fallback(
        source, "bytes", sheet_name, data_start_row, chunk_size,
        forward_fill_cols=forward_fill_cols,
    )


def iter_excel_rows_from_path(
    path: str,
    sheet_name: str,
    *,
    data_start_row: int = 1,
    chunk_size: int = CHUNK_SIZE,
    forward_fill_cols: list[int] | None = None,
) -> Generator[list[list[Any]], None, None]:
    """Yield chunks from xlsx path. 不全量读入内存（read_only）+ 自动回退。

    forward_fill_cols：S6-12 合并单元格向下填充（如合并的科目编码列）。
    """
    yield from _iter_with_fallback(
        path, f"path={path}", sheet_name, data_start_row, chunk_size,
        forward_fill_cols=forward_fill_cols,
    )


def _read_only_rows_look_truncated(
    source, sheet_name: str, yielded: int, source_desc: str,
    *, data_start_row: int = 0,
) -> bool:
    """判断 ``read_only`` 读到的行数是否明显少于文件里真实的行数。

    只在**能拿到文件路径**且 ``yielded`` 看起来可疑（< 3 行，或维度只报一格）时才做
    zip 扫描 —— 正常导入不该为每个 sheet 付一次 XML 扫描。

    返回 ``True`` ⇒ 调用方应回退全量加载。

    🔴 判据失败时（扫不到、解析失败）返回 ``False``，即**保持原行为**：宁可维持现状，
    也不因守卫自身异常而让所有导入都退化成全量加载（那会把 40 秒变 40 秒 × N）。
    """
    path = source if isinstance(source, (str, Path)) else None
    if isinstance(source, io.BytesIO) or path is None:
        # bytes 入口拿不到路径 ⇒ 无法数 zip 真实行数；只用「读到 < 3 行」这个弱判据
        return yielded < 3

    try:
        from .xlsx_dimension_guard import count_declared_rows, dimension_is_suspect

        result = count_declared_rows(path, sheet_name)
    except Exception:  # noqa: BLE001 - 守卫不得打断导入
        return yielded < 3

    if result.ok and result.rows is not None:
        # 能拿到真实行数 ⇒ 用比例判据（最强，不依赖 dimension 是否说谎）
        #
        # 🔴 必须扣掉被 `data_start_row` 跳过的表头行：`data_start_row=1` 时
        # 调用方本就应该少读到 1 行（跳过第 0 行）。不扣会把「4 行文件读 3 行」
        # 误判成截断 ⇒ 回退 ⇒ 已 yield 的行 + 全量行 = 重复（实测回归：
        # test_basic_rows_match 从 1 个 chunk 变 2 个，内容重复）。
        expected = max(result.rows - data_start_row, 0)
        if expected < 3:
            return False        # 该读的就很少，不算截断
        if yielded >= expected * 0.9:
            return False        # 读到 90% 以上，正常
        logger.warning(
            "Excel 行数截断检测：sheet='%s' (%s) 读到 %d 行，但按 data_start_row=%d "
            "应有 %d 行（zip 共 %d 行，<dimension ref=%r>）⇒ 判定 read_only 截断，回退全量加载",
            sheet_name, source_desc, yielded, data_start_row, expected,
            result.rows, result.dimension,
        )
        return True
        logger.warning(
            "Excel 行数截断检测：sheet='%s' (%s) 读到 %d 行，但文件里真实有 %d 行"
            "（<dimension ref=%r>）⇒ 判定 read_only 截断，回退全量加载",
            sheet_name, source_desc, yielded, result.rows, result.dimension,
        )
        return True

    # 拿不到真实行数 ⇒ 退化到「读到 < 3 行」或「dimension 只报一格」两条弱判据
    return yielded < 3 or dimension_is_suspect(result.dimension)
