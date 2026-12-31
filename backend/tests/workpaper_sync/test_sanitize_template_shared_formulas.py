# -*- coding: utf-8 -*-
"""`sanitize_template_shared_formulas.py`：受管 sheet 共享公式展开（G1 / G9 / H5 / H4 / H2 / H3）。

钉住：①合成工作簿上横向 / 纵向共享组展开后逐格公式与 openpyxl 读法一致、只改受管 sheet、
残留 0 ②冻结计数不等 / 逐格不一致时拒绝写盘 ③仓库里登记的各册模板已是净化态（受管 sheet
无共享公式），且 provider 冻结的 sha 就是磁盘字节。
"""
from __future__ import annotations

import hashlib
import importlib
import io
import sys
import zipfile
from pathlib import Path

import openpyxl
import pytest

_BACKEND = Path(__file__).resolve().parents[2]
if str(_BACKEND) not in sys.path:
    sys.path.insert(0, str(_BACKEND))

from scripts.fix import sanitize_template_shared_formulas as S  # noqa: E402

_SHEET_XML = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
    "<sheetData>"
    '<row r="1"><c r="A1"><v>1</v></c><c r="B1"><v>2</v></c><c r="C1"><v>3</v></c><c r="D1"><v>4</v></c></row>'
    '<row r="2"><c r="A2"><v>5</v></c><c r="B2"><v>6</v></c>'
    '<c r="C2"><f t="shared" ref="C2:D2" si="0">A2+B2</f><v>11</v></c>'
    '<c r="D2"><f t="shared" si="0"/><v>17</v></c></row>'
    '<row r="3"><c r="A3"><v>7</v></c><c r="B3"><v>8</v></c>'
    '<c r="C3"><f t="shared" ref="C3:C4" si="1">SUM(A3:B3)&amp;""</f><v>15</v></c></row>'
    '<row r="4"><c r="A4"><v>9</v></c><c r="B4"><v>1</v></c>'
    '<c r="C4"><f t="shared" si="1"/><v>10</v></c></row>'
    "</sheetData></worksheet>"
)


def _workbook(sheet_xml: str) -> bytes:
    """两张表：受管表 `明细表X-2`（带共享组）+ 另一张表（同样带共享组，必须原样保留）。"""
    files = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
            '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            '<Override PartName="/xl/worksheets/sheet2.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
            "</Relationships>"
        ),
        "xl/workbook.xml": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<sheets><sheet name="其他" sheetId="1" r:id="rId1"/><sheet name="明细表X-2" sheetId="2" r:id="rId2"/></sheets>'
            "</workbook>"
        ),
        "xl/_rels/workbook.xml.rels": (
            '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
            '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
            "</Relationships>"
        ),
        "xl/worksheets/sheet1.xml": _SHEET_XML,
        "xl/worksheets/sheet2.xml": sheet_xml,
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, text)
    return buf.getvalue()


def _formulas(data: bytes, sheet: str) -> dict[str, str]:
    wb = openpyxl.load_workbook(io.BytesIO(data))
    ws = wb[sheet]
    out = {c.coordinate: c.value for row in ws.iter_rows() for c in row
           if isinstance(c.value, str) and c.value.startswith("=")}
    wb.close()
    return out


def _sheet_xml(data: bytes, part: str) -> str:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        return z.read(part).decode("utf-8")


def test_unshare_expands_horizontal_and_vertical_groups_only_in_managed_sheet() -> None:
    src = _workbook(_SHEET_XML)
    out, unshared = S.unshare_sheet(src, "明细表X-2")
    assert unshared == 4
    assert S.shared_left(out, "明细表X-2") == 0
    #: 展开后的显式公式 == openpyxl 对共享组的读法（横向组列平移、纵向组行平移）
    assert _formulas(out, "明细表X-2") == _formulas(src, "明细表X-2")
    assert _formulas(out, "明细表X-2") == {
        "C2": "=A2+B2", "D2": "=B2+C2", "C3": '=SUM(A3:B3)&""', "C4": '=SUM(A4:B4)&""',
    }
    #: 另一张表原样保留（仍是共享组）
    assert _sheet_xml(out, "xl/worksheets/sheet1.xml") == _SHEET_XML
    assert S.shared_left(out, "其他") == 4
    #: 转义保持合法 XML（& 写回 &amp;）
    assert '&amp;""' in _sheet_xml(out, "xl/worksheets/sheet2.xml")


def test_verify_rejects_count_mismatch_and_formula_drift(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(S, "_gate", lambda data: (True, "PASS"))
    src = _workbook(_SHEET_XML)
    out, unshared = S.unshare_sheet(src, "明细表X-2")
    ok = S.Target("X/x.xlsx", "明细表X-2", 4)
    assert S.verify(src, out, ok, unshared) == []
    assert any("冻结期望" in p for p in S.verify(src, out, S.Target("X/x.xlsx", "明细表X-2", 5), unshared))
    drifted = _workbook(_SHEET_XML.replace("A2+B2", "A2-B2"))
    problems = S.verify(src, drifted, ok, 4)
    assert any("逐格不一致" in p for p in problems)
    assert any("共享公式残留" in p for p in problems)


def test_verify_rejects_merged_range_change(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(S, "_gate", lambda data: (True, "PASS"))
    merged_xml = _SHEET_XML.replace(
        "</sheetData>", '</sheetData><mergeCells count="1"><mergeCell ref="E5:F5"/></mergeCells>'
    )
    src = _workbook(merged_xml)
    out, unshared = S.unshare_sheet(_workbook(_SHEET_XML), "明细表X-2")
    assert S.verify(src, out, S.Target("X/x.xlsx", "明细表X-2", 4), unshared) == ["合并区变了"]


def test_verify_rejects_gate_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(S, "_gate", lambda data: (False, "REJECT embedded_objects"))
    src = _workbook(_SHEET_XML)
    out, unshared = S.unshare_sheet(src, "明细表X-2")
    assert any("安全门" in p for p in S.verify(src, out, S.Target("X/x.xlsx", "明细表X-2", 4), unshared))


def test_run_one_backs_up_outside_templates_and_is_idempotent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(S, "_gate", lambda data: (True, "PASS"))
    monkeypatch.setattr(S, "_TPL_ROOT", tmp_path / "tpl")
    monkeypatch.setattr(S, "_BACKUP_DIR", tmp_path / "bak")
    target = S.Target("X/x.xlsx", "明细表X-2", 4)
    tpl = tmp_path / "tpl" / "X" / "x.xlsx"
    tpl.parent.mkdir(parents=True)
    src = _workbook(_SHEET_XML)
    tpl.write_bytes(src)
    assert S.run_one(target, apply=False) and tpl.read_bytes() == src
    assert S.run_one(target, apply=True)
    assert S.backup_path(target).read_bytes() == src
    assert list(tpl.parent.iterdir()) == [tpl]
    sanitized = tpl.read_bytes()
    assert S.shared_left(sanitized, "明细表X-2") == 0
    assert S.run_one(target, apply=True) and tpl.read_bytes() == sanitized
    S.backup_path(target).unlink()
    assert S.run_one(target, apply=True) and tpl.read_bytes() == sanitized


_PROVIDERS = {
    "G/G1 交易性金融资产.xlsx": "app.services.workpaper_sync.phase5_g1_trading_financial_assets",
    "G/G9 其他非流动金融资产.xlsx": "app.services.workpaper_sync.phase5_g9_other_noncurrent",
    "H/H5 油气资产.xlsx": "app.services.workpaper_sync.phase5_h5_oil_gas_assets",
    "H/H4 工程物资.xlsx": "app.services.workpaper_sync.phase5_h4_engineering_materials",
    "H/H2 在建工程.xlsx": "app.services.workpaper_sync.phase5_h2_construction_in_progress",
    "H/H3 投资性房地产.xlsx": "app.services.workpaper_sync.phase5_h3_investment_property",
}


def test_multi_sheet_target_expands_every_listed_sheet_and_checks_each_count(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """一册两张受管表（H3 成本 / 公允）：一条 Target 两张都展开；任一张计数不对都不写盘。"""
    monkeypatch.setattr(S, "_gate", lambda data: (True, "PASS"))
    src = _workbook(_SHEET_XML)
    both = S.Target("X/x.xlsx", "明细表X-2", 4, also=(("其他", 4),))
    out, counts = S.unshare_sheets(src, both)
    assert counts == {"明细表X-2": 4, "其他": 4}
    assert S.shared_left(out, "明细表X-2") == S.shared_left(out, "其他") == 0
    assert _formulas(out, "其他") == _formulas(src, "其他")
    assert S.verify(src, out, both, counts) == []
    wrong = S.Target("X/x.xlsx", "明细表X-2", 4, also=(("其他", 5),))
    assert any("[其他] 展开成员数" in p for p in S.verify(src, out, wrong, counts))
    #: 只展开第一张 ⇒ 第二张残留必报
    half, _ = S.unshare_sheet(src, "明细表X-2")
    assert any("[其他] 共享公式残留" in p for p in S.verify(src, half, both, {"明细表X-2": 4, "其他": 4}))
    monkeypatch.setattr(S, "_TPL_ROOT", tmp_path / "tpl")
    monkeypatch.setattr(S, "_BACKUP_DIR", tmp_path / "bak")
    tpl = tmp_path / "tpl" / "X" / "x.xlsx"
    tpl.parent.mkdir(parents=True)
    tpl.write_bytes(src)
    assert S.run_one(both, apply=True)
    assert S.shared_left(tpl.read_bytes(), "明细表X-2") == S.shared_left(tpl.read_bytes(), "其他") == 0
    tpl.write_bytes(src)
    S.backup_path(both).unlink()
    assert not S.run_one(wrong, apply=True) and tpl.read_bytes() == src


def test_one_target_per_workbook() -> None:
    """同一册分两条 Target 会各自从备份重算、后写的盖掉先写的展开结果。"""
    paths = [t.relative_path for t in S.TARGETS]
    assert len(paths) == len(set(paths))


@pytest.mark.parametrize("target", S.TARGETS, ids=lambda t: t.managed_sheet)
def test_repo_templates_are_sanitized_and_provider_sha_tracks_disk(target: S.Target) -> None:
    data = (_BACKEND / "wp_templates" / target.relative_path).read_bytes()
    for sheet, _expected in target.sheets:
        assert S.shared_left(data, sheet) == 0, sheet
    mod = importlib.import_module(_PROVIDERS[target.relative_path])
    #: 契约里这一册的受管 sheet 必须全部登记在 Target 里（漏一张 ⇒ 那张表新增行仍会撞横向组）
    from app.services.workpaper_sync.contracts import load_contract

    assert {s.excel_name for s in load_contract(mod.ADAPTER_ID).sheets} == {sheet for sheet, _ in target.sheets}
    assert hashlib.sha256(data).hexdigest() == mod.TEMPLATE_SHA256
    assert mod.PRE_SANITIZE_TEMPLATE_SHA256 != mod.TEMPLATE_SHA256
