"""`<dimension>` 谎报导致 openpyxl read_only 静默丢行 —— 守卫（2026-12-02）。

## 缺陷实录

Excel 导出偶尔把 sheet 的 `<dimension ref>` 写成只有 `A1`（正确应如 `A1:AS348803`）。
`openpyxl.load_workbook(read_only=True)` 完全信任这个元数据：

| 文件 | zip 真实 `<row>` 数 | `<dimension>` | read_only 读到 |
| --- | --- | --- | --- |
| 陕西华氏 72.9 MB | 497,711 | `A1` | **1 行** |
| 安徽 58.2 MB | 348,803 | `A1:AS348803` | 348,803 行 |

原 `excel_parser._iter_with_fallback` 的判据是 `if yielded > 0: return` ——
dimension 谎报时 openpyxl 仍返回 **1 行**（不是 0 行）⇒ 判据不成立 ⇒ 不回退 ⇒
**静默只导入 1 行、无任何报错**。

## 守卫覆盖

1. `resolve_sheet_xml` 按 workbook.xml + rels 解析 sheet → XML 路径（不能假设 sheetN.xml）；
2. `count_declared_rows` 数真实 `<row>` 数（不依赖 dimension，也不解压整表进内存）；
3. `dimension_is_suspect` 认 `A1` / `A1:A1`；
4. `_read_only_rows_look_truncated` 的判据：可疑小行数 + zip 真实行数 ⇒ 判定截断；
5. **反向断言**：行数正常的文件不得被判截断（否则每次导入都退化成全量加载）。

所有用例都用**临时合成 xlsx**（不依赖 storage 里的真实大文件），
保证在干净检出 / CI 上也能跑。
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path

import pytest

from app.services.ledger_import.parsers import excel_parser as P
from app.services.ledger_import.parsers.xlsx_dimension_guard import (
    count_declared_rows,
    dimension_is_suspect,
    resolve_sheet_xml,
)


# ───────────────────────── 合成 xlsx 夹具（可控 dimension） ─────────────────────────


def _build_xlsx(
    tmp_path: Path,
    *,
    rows: int,
    dimension: str | None,
    sheet_name: str = "Sheet1",
    file_name: str = "t.xlsx",
) -> Path:
    """造一个最小 xlsx：`rows` 行数据，`<dimension ref>` 由参数控制。

    `dimension=None` ⇒ 不写 dimension 元素。
    """
    # sheet XML：rowCount 行 + 每行 2 格
    row_xml = "".join(
        f'<row r="{i + 1}"><c r="A{i + 1}" t="inlineStr"><is><t>{i}</t></is></c>'
        f'<c r="B{i + 1}"><v>{i * 2}</v></c></row>'
        for i in range(rows)
    )
    dim_xml = f'<dimension ref="{dimension}"/>' if dimension else ""
    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f"{dim_xml}<sheetData>{row_xml}</sheetData></worksheet>"
    )

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<sheets><sheet name="{sheet_name}" sheetId="1" r:id="rId1"/></sheets></workbook>'
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        'Target="worksheets/sheet1.xml"/></Relationships>'
    )
    content_types = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        "</Types>"
    )
    root_rels = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/></Relationships>'
    )

    out = tmp_path / file_name
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", content_types)
        z.writestr("_rels/.rels", root_rels)
        z.writestr("xl/workbook.xml", workbook_xml)
        z.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        z.writestr("xl/worksheets/sheet1.xml", sheet_xml)
    return out


# ───────────────────────── resolve_sheet_xml ─────────────────────────


def test_resolve_sheet_xml_maps_by_name_not_position(tmp_path):
    """按 workbook.xml 的 name→r:id→rels 解析，不能假设「第 N 个 sheet 就是 sheetN.xml」。"""
    path = _build_xlsx(tmp_path, rows=5, dimension="A1:B5", sheet_name="列表数据")
    with zipfile.ZipFile(path) as z:
        assert resolve_sheet_xml(z, "列表数据") == "xl/worksheets/sheet1.xml"
        assert resolve_sheet_xml(z, "不存在的表") is None


# ───────────────────────── count_declared_rows ─────────────────────────


def test_count_declared_rows_ignores_lying_dimension(tmp_path):
    """谎报 A1 的文件：数 `<row>` 得到真实行数，而不是信 dimension 的 1。"""
    path = _build_xlsx(tmp_path, rows=500, dimension="A1")
    r = count_declared_rows(path, "Sheet1")
    assert r.ok, r.reason
    assert r.dimension == "A1"
    assert r.rows == 500, f"应数出 500 行，实际 {r.rows}"


def test_count_declared_rows_correct_dimension(tmp_path):
    """dimension 正常的文件同样数出行数（与 dimension 值无关）。"""
    path = _build_xlsx(tmp_path, rows=120, dimension="A1:B120")
    r = count_declared_rows(path, "Sheet1")
    assert r.ok and r.rows == 120


def test_count_declared_rows_missing_dimension(tmp_path):
    """完全没有 dimension 元素也要能数（不依赖元数据）。"""
    path = _build_xlsx(tmp_path, rows=42, dimension=None)
    r = count_declared_rows(path, "Sheet1")
    assert r.ok and r.dimension is None and r.rows == 42


def test_count_declared_rows_unknown_sheet_returns_not_ok(tmp_path):
    """拿不到 sheet XML ⇒ ok=False（调用方必须视为「不可判断」而不是「行数正常」）。"""
    path = _build_xlsx(tmp_path, rows=10, dimension="A1:B10")
    r = count_declared_rows(path, "不存在")
    assert r.ok is False
    assert r.rows is None


# ───────────────────────── dimension_is_suspect ─────────────────────────


@pytest.mark.parametrize("dim,expected", [
    ("A1", True), ("A1:A1", True), (" A1 ", True),
    ("A1:B500", False), (None, False), ("", False),
])
def test_dimension_is_suspect(dim, expected):
    assert dimension_is_suspect(dim) is expected


# ───────────────────────── 核心判据：截断检测 ─────────────────────────


def test_truncation_detected_when_read_only_returns_one_row(tmp_path):
    """谎言文件：read_only 只读到 1 行，zip 里有 500 行 ⇒ 必须判截断。"""
    path = _build_xlsx(tmp_path, rows=500, dimension="A1")
    assert P._read_only_rows_look_truncated(str(path), "Sheet1", 1, f"path={path}") is True


def test_no_truncation_for_normal_file(tmp_path):
    """🔴 反向断言：行数**接近**真实值时不得判截断。

    用 95% 而不是 100%：这样才真正走到「>= 90% 视为正常」那条判据 ——
    拿 100% 会让「判据被删掉」的变异也照样通过（它本来就不满足 `yielded < 3`）。
    """
    path = _build_xlsx(tmp_path, rows=500, dimension="A1:B500")
    # 475/500 = 95% ⇒ 必须判「不截断」
    assert P._read_only_rows_look_truncated(str(path), "Sheet1", 475, f"path={path}") is False


def test_truncation_detected_when_rows_much_less_than_declared(tmp_path):
    """读到行数远少于 zip 真实行数（如 50%）⇒ 必须判截断（哪怕不是 1 行）。

    这条与「dimension 只报一格」的预检互补：dimension 没谎报（`A1:B500`）
    但 read_only 仍因别的原因少读时，靠「比例 < 90%」兜住。
    """
    path = _build_xlsx(tmp_path, rows=500, dimension="A1:B500")
    assert P._read_only_rows_look_truncated(str(path), "Sheet1", 250, f"path={path}") is True


# ───────────────────── 预检：dimension 谎报时直接走全量 ─────────────────────


def test_precheck_detects_lying_dimension(tmp_path):
    """`_expect_dimension_lie` 必须认出 `A1` 谎报，且不误判正常文件。"""
    lying = _build_xlsx(tmp_path, rows=100, dimension="A1", file_name="lying.xlsx")
    normal = _build_xlsx(tmp_path, rows=100, dimension="A1:B100", file_name="normal.xlsx")
    assert P._expect_dimension_lie(str(lying)) is True
    assert P._expect_dimension_lie(str(normal)) is False


def test_precheck_ignores_bytes_source():
    """bytes 入口拿不到路径 ⇒ 预检返回 False（交给运行时判据兜底）。"""
    assert P._expect_dimension_lie(io.BytesIO(b"not a zip")) is False


def test_precheck_does_not_over_trigger_on_normal_file(tmp_path, caplog):
    """🔴 反向断言：正常文件**不得**被判成「dimension 谎报」而走全量加载。

    🔴 必须**经 parser 端到端**断言（不能只调 `_expect_dimension_lie`）：
    只调函数时，把调用处改成 `if True:` 的变异照样绿（实测 M2 存活）。
    走 `iter_excel_rows_from_path` 才能覆盖「预检结果是否真的被用作分支条件」。
    """
    import logging as _logging

    normal = _build_xlsx(tmp_path, rows=200, dimension="A1:B200", file_name="ok.xlsx")
    with caplog.at_level(_logging.WARNING,
                         logger="app.services.ledger_import.parsers.excel_parser"):
        rows = sum(len(c) for c in P.iter_excel_rows_from_path(
            str(normal), "Sheet1", data_start_row=0, chunk_size=50_000))
    assert rows == 200
    assert "只报一格" not in caplog.text, (
        f"正常 dimension（A1:B200）触发了全量加载 —— 所有导入都会退化：{caplog.text[-400:]}"
    )
    # 纯函数层面的断言（辅助，不是主判据）
    assert P._expect_dimension_lie(str(normal)) is False


def test_no_truncation_for_genuinely_small_sheet(tmp_path):
    """文件本身只有 2 行 ⇒ 读到 2 行不是截断。"""
    path = _build_xlsx(tmp_path, rows=2, dimension="A1")
    assert P._read_only_rows_look_truncated(str(path), "Sheet1", 2, f"path={path}") is False


def test_bytes_source_uses_weak_rule_only(tmp_path):
    """bytes 入口拿不到路径 ⇒ 只能靠「读到 < 3 行」这条弱判据。

    读到 1 行 ⇒ 判截断（True）；读到 500 行 ⇒ 不判（False）。
    """
    path = _build_xlsx(tmp_path, rows=500, dimension="A1")
    buf = io.BytesIO(path.read_bytes())
    assert P._read_only_rows_look_truncated(buf, "Sheet1", 1, "bytes") is True
    assert P._read_only_rows_look_truncated(buf, "Sheet1", 500, "bytes") is False


def test_guard_failure_does_not_block_import(tmp_path):
    """守卫自身异常（文件不存在）⇒ 退回弱判据，不因守卫失败让正常导入退化。

    读到 500 行（不小）⇒ False，导入照常。
    """
    assert P._read_only_rows_look_truncated(
        str(tmp_path / "not-exist.xlsx"), "Sheet1", 500, "path=missing") is False


# ───────────────────── 端到端：谎言文件经 parser 读到全部行 ─────────────────────


def _count_via_parser(path: Path, *, data_start_row: int) -> int:
    """按真实导入参数（``data_start_row`` 由表头检测给出）统计读到的行数。"""
    return sum(len(c) for c in P.iter_excel_rows_from_path(
        str(path), "Sheet1", data_start_row=data_start_row, chunk_size=50_000))


def test_parser_recovers_all_rows_for_lying_dimension(tmp_path):
    """最关键的一条：`iter_excel_rows_from_path` 在谎报文件上必须读到全部行。

    🔴 **必须用 `data_start_row=0`（⇒ `min_row=1`）**，这是能暴露缺陷的唯一参数：

    | data_start_row | min_row | read_only 读到 | 原判据 yielded>0 |
    | --- | --- | --- | --- |
    | 0 | 1 | **1 行** | 1>0 ⇒ 不回退 ⇒ **漏掉 499 行**（缺陷现场） |
    | 1 | 2 | **0 行** | 0 ⇒ 回退 ⇒ 侥幸正确 |

    用 1 会让本用例在「判据退回 yielded>0」的变异下**照样绿**（实测证实：
    变异 M1 存活就是因为参数选了 1）。真实导入里 `data_start_row` 由表头检测给出，
    可能是 0（无表头 / 表头判在第 0 行）；`min_row=1` 时缺陷必现。
    """
    path = _build_xlsx(tmp_path, rows=500, dimension="A1")
    assert _count_via_parser(path, data_start_row=0) == 500, (
        "dimension 谎报未被纠正（应读 500 行）"
    )


def test_parser_normal_file_unaffected(tmp_path):
    """🔴 反向断言：正常文件在同参数下读到的行数不变（修复不得改变正常路径）。"""
    path = _build_xlsx(tmp_path, rows=300, dimension="A1:B300")
    assert _count_via_parser(path, data_start_row=0) == 300


def test_parser_lying_vs_normal_read_same_count(tmp_path):
    """同一份数据，只有 dimension 不同 ⇒ 读出的行数必须完全相同（缺陷的核心）。"""
    lying = _build_xlsx(tmp_path, rows=400, dimension="A1", file_name="lying.xlsx")
    normal = _build_xlsx(tmp_path, rows=400, dimension="A1:B400", file_name="normal.xlsx")
    n_lying = _count_via_parser(lying, data_start_row=0)
    n_normal = _count_via_parser(normal, data_start_row=0)
    assert n_lying == n_normal == 400, (
        f"dimension 谎报({n_lying}) 与正常({n_normal}) 读到的行数应相同且为 400"
    )
