"""``detect_file_from_path`` 的 calamine 快速路径守卫（2026-12-02）。

## 缺陷实录

``_build_sheet_detection_from_preview`` 自 2026-06-16 写成起就传 ``confidence_level="none"``，
而 ``ConfidenceLevel`` 只有 high / medium / low / manual_required ⇒ pydantic
``ValidationError``（``ValueError`` 子类）被上游 ``except ValueError: raise`` 当成「窄行」
整文件回退 ⇒ **calamine 路径从未成功过一次**，每个 xlsx 都：

1. 先让 calamine 把整张表读进内存（``to_python()``）然后丢掉；
2. 再走 openpyxl ``read_only=True``；``<dimension>`` 谎报时每行只有 1 列 ⇒ 判「窄行」⇒
   ``read_only=False`` 全量加载。

真实文件实测（同一进程、同一机器）：

| 文件 | 修前 detect | 修后 detect |
| --- | --- | --- |
| 陕西华氏序时账 76.5 MB，dimension=``A1`` | 201.3 s，峰值 +9.29 GB | 约 11~17 s，峰值 +1.95 GB |
| 安徽余额表+序时账 61.0 MB，dimension 正常 | 11.2 s，+1.10 GB | 9.2 s，+1.04 GB |

另：真实导出的余额表在合并区**每一格都存了值**（「年初余额」在借、贷两列各存一次）。
calamine 按原样读出，两级表头能拼成「年初余额.借方金额 / 年初余额.贷方金额」；openpyxl
全量加载会把合并区非左上角格换成 ``MergedCell``、丢掉存的值 ⇒ 贷方列表头为空、映射不上。
（calamine 本身**不会**铺开合并区：合并区只有左上角存值的文件两边结果相同。）
29 份真实上传 xlsx 里有 3 份因此自动识别结果改变，全部是贷方列从「未映射」变成「已映射」。

## 守卫

1. 正常文件走 calamine，**不进** openpyxl 分支；
2. ``<dimension>`` 谎报文件行数取真实值、表头行正确，**不进** openpyxl 全量加载；
3. 合并区每格存值的两级表头拼出借 / 贷两列（前提核对：openpyxl 全量加载确实丢贷方表头）；
4. calamine 自身失败时仍回退 openpyxl，且记 warning（此前是 debug，恒失败无人察觉）。
"""

from __future__ import annotations

import logging
import re
import zipfile
from pathlib import Path

import openpyxl
import pytest

from app.services.ledger_import import detector as D
from app.services.ledger_import.identifier import identify

pytest.importorskip("python_calamine")

_DATA_ROWS = 60


_MERGES = ("A1:H1", "A2:H2", "A3:A4", "B3:B4", "C3:D3", "E3:F3", "G3:H3")


def _build_balance_xlsx(path: Path) -> Path:
    """仿真实科目余额表：标题行 + 说明行 + 两级合并表头 + 数据行。

    照真实导出文件的存法：合并区**每一格都存了值**（如 C3、D3 都是「年初余额」），
    再声明 ``<mergeCells>``。openpyxl 的 ``merge_cells`` 会清掉非左上角格的值，
    所以先写值、存盘后再往 XML 里注入合并声明。
    """
    title = "核算组织：测试公司  开始期间：2025年1期"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "sheet1"
    ws.append(["科目余额表"] * 8)
    ws.append([title] * 8)
    ws.append(["科目编码", "科目名称", "年初余额", "年初余额", "本期发生额", "本期发生额", "期末余额", "期末余额"])
    ws.append(["科目编码", "科目名称", "借方金额", "贷方金额", "借方金额", "贷方金额", "借方金额", "贷方金额"])
    for i in range(_DATA_ROWS):
        ws.append([f"1{i:03d}", f"科目{i}", 100.0 + i, 0, 10.0, 5.0, 105.0 + i, 0])
    raw = path.with_suffix(".raw.xlsx")
    wb.save(raw)
    merge_xml = (f'<mergeCells count="{len(_MERGES)}">'
                 + "".join(f'<mergeCell ref="{r}"/>' for r in _MERGES) + "</mergeCells>").encode()
    _rewrite_sheet_xml(raw, path, lambda x: x.replace(b"</sheetData>", b"</sheetData>" + merge_xml, 1))
    raw.unlink()
    return path


def _rewrite_sheet_xml(src: Path, dst: Path, edit) -> Path:
    with zipfile.ZipFile(src) as zin, zipfile.ZipFile(dst, "w", zipfile.ZIP_DEFLATED) as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename.startswith("xl/worksheets/sheet"):
                data = edit(data)
            zout.writestr(item, data)
    return dst


def _lie_about_dimension(src: Path, dst: Path, dimension: str = "A1") -> Path:
    """复制 xlsx，只把 sheet XML 里的 ``<dimension ref>`` 改成 ``dimension``。"""

    def edit(data: bytes) -> bytes:
        data, n = re.subn(rb'<dimension ref="[^"]*"', f'<dimension ref="{dimension}"'.encode(), data)
        assert n == 1, "夹具前提：sheet XML 必须恰有一个 dimension 元素"
        return data

    return _rewrite_sheet_xml(src, dst, edit)


@pytest.fixture
def openpyxl_calls(monkeypatch):
    """记录是否进了 openpyxl 分支（以及用的 read_only 模式）。"""
    calls: list[bool] = []
    real = D._detect_xlsx_from_path_with_mode

    def spy(openpyxl_mod, path, filename, fd, *, read_only):
        calls.append(read_only)
        return real(openpyxl_mod, path, filename, fd, read_only=read_only)

    monkeypatch.setattr(D, "_detect_xlsx_from_path_with_mode", spy)
    return calls


def _detect(path: Path):
    return D.detect_file_from_path(str(path), path.name)


def test_normal_file_uses_calamine_not_openpyxl(tmp_path, openpyxl_calls):
    path = _build_balance_xlsx(tmp_path / "normal.xlsx")
    fd = _detect(path)
    assert openpyxl_calls == [], "calamine 路径应成功，不得回退 openpyxl"
    assert not fd.errors
    (sheet,) = fd.sheets
    assert sheet.row_count_estimate == 4 + _DATA_ROWS
    assert len(sheet.preview_rows) == D.PREVIEW_ROW_LIMIT


def test_lying_dimension_reads_true_rows_without_full_load(tmp_path, openpyxl_calls):
    """前提核对：openpyxl read_only 对谎报文件确实只读到 1 行（否则本例测不到缺陷）。"""
    normal = _build_balance_xlsx(tmp_path / "normal.xlsx")
    lying = _lie_about_dimension(normal, tmp_path / "lying.xlsx")
    ro = openpyxl.load_workbook(lying, read_only=True)
    assert ro.active.max_row == 1
    ro.close()

    fd = _detect(lying)
    assert openpyxl_calls == [], "谎报文件不得走 openpyxl（尤其不得 read_only=False 全量加载）"
    (sheet,) = fd.sheets
    ref = _detect(normal).sheets[0]
    assert sheet.row_count_estimate == 4 + _DATA_ROWS
    assert sheet.data_start_row == ref.data_start_row
    assert sheet.detection_evidence["header_cells"] == ref.detection_evidence["header_cells"]


def test_two_level_merged_header_maps_credit_columns(tmp_path):
    path = _build_balance_xlsx(tmp_path / "bal.xlsx")
    full = openpyxl.load_workbook(path)  # 前提核对：全量加载丢掉 D3（贷方列上的「年初余额」）
    assert full.active["C3"].value == "年初余额" and full.active["D3"].value is None
    full.close()

    fd = _detect(path)
    (sheet,) = fd.sheets
    headers = sheet.detection_evidence["header_cells"]
    assert "年初余额.借方金额" in headers and "年初余额.贷方金额" in headers
    got = identify(sheet.model_copy())
    fields = {m.standard_field for m in got.column_mappings if m.standard_field}
    assert got.table_type == "balance"
    assert {"year_opening_debit", "year_opening_credit", "closing_debit", "closing_credit"} <= fields


def test_calamine_failure_still_falls_back_and_warns(tmp_path, monkeypatch, caplog, openpyxl_calls):
    import python_calamine

    def boom(_path):
        raise RuntimeError("simulated calamine failure")

    monkeypatch.setattr(python_calamine.CalamineWorkbook, "from_path", staticmethod(boom))
    path = _build_balance_xlsx(tmp_path / "bal.xlsx")
    with caplog.at_level(logging.WARNING, logger=D.logger.name):
        fd = _detect(path)
    assert openpyxl_calls and openpyxl_calls[0] is True
    assert fd.sheets and fd.sheets[0].row_count_estimate >= 4 + _DATA_ROWS
    assert any("calamine failed" in r.getMessage() and r.levelno == logging.WARNING
               for r in caplog.records)


# ── 表头不在 A1（左上方有空行空列）：calamine 默认裁掉空区，坐标须与 openpyxl 一致 ──


def _build_offset_xlsx(path: Path) -> Path:
    """表头在 B3：前两行空、A 列空（30 行数据）。"""
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "sheet1"
    for col, text in zip("BCDE", ("科目编码", "科目名称", "期末借方", "期末贷方")):
        ws[f"{col}3"] = text
    for i in range(30):
        ws.cell(row=4 + i, column=2, value=f"1{i:03d}")
        ws.cell(row=4 + i, column=3, value=f"科目{i}")
        ws.cell(row=4 + i, column=4, value=float(i + 1))
        ws.cell(row=4 + i, column=5, value=0.0)
    wb.save(path)
    return path


def test_offset_sheet_detect_uses_absolute_coordinates(tmp_path, openpyxl_calls):
    """calamine 默认（skip_empty_area=True）把起点裁到 B3 ⇒ data_start_row=1、列号整体左移一列；
    解析阶段若回退 openpyxl（按绝对坐标）就跳错行、错列。识别结果必须与 openpyxl 同口径。"""
    path = _build_offset_xlsx(tmp_path / "offset.xlsx")
    fd = _detect(path)
    assert openpyxl_calls == []
    (sheet,) = fd.sheets
    assert sheet.data_start_row == 3, "表头在第 3 行（0 基 2），数据从 0 基第 3 行起"
    assert sheet.row_count_estimate == openpyxl.load_workbook(path).active.max_row == 33
    got = identify(sheet.model_copy())
    cols = {m.standard_field: m.column_index for m in got.column_mappings if m.standard_field}
    assert cols.get("account_code") == 1 and cols.get("account_name") == 2, cols


def test_offset_sheet_calamine_parser_matches_openpyxl(tmp_path):
    """解析阶段两个引擎按同一 data_start_row 读出的行必须逐行相等（原 calamine 解析器少 2 行、错一列）。"""
    from app.services.ledger_import.parsers.excel_parser import iter_excel_rows_from_path
    from app.services.ledger_import.parsers.excel_parser_calamine import iter_excel_rows_from_path_calamine

    path = _build_offset_xlsx(tmp_path / "offset.xlsx")

    def norm(rows):
        def cell(v):
            if v is None or v == "":
                return ""
            try:
                return float(v)
            except (TypeError, ValueError):
                return str(v)
        return [[cell(v) for v in r][:5] for r in rows]

    op = [r for c in iter_excel_rows_from_path(str(path), "sheet1", data_start_row=3) for r in c]
    ca = [r for c in iter_excel_rows_from_path_calamine(str(path), "sheet1", data_start_row=3) for r in c]
    assert len(op) == len(ca) == 30
    assert norm(op) == norm(ca)
    assert norm(ca)[0][:3] == ["", 1000.0, "科目0"]


def test_empty_sheet_detects_without_error(tmp_path, openpyxl_calls):
    """空 sheet：calamine 的 end 为 None ⇒ 行数 0、预览为空，不能抛错让整文件回退 openpyxl。"""
    wb = openpyxl.Workbook()
    wb.active.title = "data"
    wb.active["A1"] = "x"
    wb.create_sheet("empty")
    path = tmp_path / "with_empty.xlsx"
    wb.save(path)
    fd = _detect(path)
    assert openpyxl_calls == [] and not fd.errors
    empty = next(s for s in fd.sheets if s.sheet_name == "empty")
    assert empty.row_count_estimate == 0 and empty.preview_rows == []
