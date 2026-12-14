"""附件内容提取管线单测（spec ocr-unified-source-closure 任务 1）。

每类文件现造一个真实小文件；OCR 经 ``recognize`` 参数注入替身；
变异（判定恒真走 OCR / 阈值反向 / 编码回退去掉）须打红。
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from app.services import attachment_content_extractor as ace
from app.services.attachment_content_extractor import (
    ExtractionFailed,
    ExtractionResult,
    extract,
)


def _run(coro):
    return asyncio.run(coro)


def _fake_ocr(text: str = "OCR识别出的文字", engine: str = "paddleocrv6"):
    """mock 统一路由：记录收到的路径，返回 {text, engine, route}。"""
    calls: list[str] = []

    async def recognize(path: str) -> dict:
        calls.append(path)
        return {"text": text, "engine": engine, "route": {"deployment": "server", "model_name": engine}}

    recognize.calls = calls  # type: ignore[attr-defined]
    return recognize


# ---------------------------------------------------------------------------
# 夹具：现造真实文件
# ---------------------------------------------------------------------------


@pytest.fixture()
def docx_file(tmp_path: Path) -> Path:
    import docx

    p = tmp_path / "合同.docx"
    d = docx.Document()
    d.add_paragraph("采购合同")
    d.add_paragraph("甲方：杭州智能科技有限公司")
    table = d.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "金额"
    table.cell(0, 1).text = "1500000.00"
    table.cell(1, 0).text = "签订日期"
    table.cell(1, 1).text = "2025-01-08"
    d.save(str(p))
    return p


@pytest.fixture()
def xlsx_file(tmp_path: Path) -> Path:
    import openpyxl

    p = tmp_path / "余额表.xlsx"
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "科目余额"
    ws.append(["科目", "借方", "贷方"])
    ws.append(["银行存款", 100000, 0])
    ws.append(["应收账款", 250000, 0])
    wb.save(str(p))
    return p


@pytest.fixture()
def image_png(tmp_path: Path) -> Path:
    from PIL import Image

    p = tmp_path / "照片.png"
    Image.new("RGB", (64, 32), "white").save(str(p))
    return p


def _png_bytes() -> bytes:
    import io

    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "black").save(buf, format="PNG")
    return buf.getvalue()


def _make_pdf(tmp_path: Path, name: str, pages: list[tuple[str, bool]]) -> Path:
    """pages: (文字, 是否有嵌入图)；嵌入图用 8x8 PNG 注入。

    文字用 insert_textbox + fontname="china-s"（内置 CJK 字体）写入；
    默认 Helvetica 不支持中文，写出来是占位问号会让「有文字层」判定失真。
    """
    import fitz

    p = tmp_path / name
    doc = fitz.open()
    data = _png_bytes()
    for text, has_image in pages:
        page = doc.new_page()
        if text:
            page.insert_textbox(fitz.Rect(40, 40, 550, 780), text, fontsize=11, fontname="china-s")
        if has_image:
            page.insert_image(fitz.Rect(300, 300, 400, 400), stream=data)
    doc.save(str(p))
    doc.close()
    return p


# ---------------------------------------------------------------------------
# 分流判定（design §2.2 九类）
# ---------------------------------------------------------------------------


class TestRouting:
    def test_docx_script(self, docx_file):
        ocr = _fake_ocr()
        r = _run(extract(str(docx_file), "合同.docx", recognize=ocr))
        assert r.method == "script"
        assert r.engine == "python-docx"
        assert "采购合同" in r.text and "1500000.00" in r.text
        assert ocr.calls == []  # 文本型不得调 OCR

    def test_xlsx_script(self, xlsx_file):
        ocr = _fake_ocr()
        r = _run(extract(str(xlsx_file), "余额表.xlsx", recognize=ocr))
        assert r.method == "script"
        assert r.engine == "openpyxl"
        assert "科目余额" in r.text and "250000" in r.text
        assert ocr.calls == []

    def test_csv_utf8(self, tmp_path):
        p = tmp_path / "数据.csv"
        p.write_text("科目,金额\n银行存款,100\n", encoding="utf-8")
        r = _run(extract(str(p), "数据.csv", recognize=_fake_ocr()))
        assert r.method == "script"
        assert "银行存款" in r.text

    def test_text_gbk_fallback(self, tmp_path):
        """编码回退：GBK 文件 utf-8 解码失败后必须回退，而不是抛错或乱码。"""
        p = tmp_path / "GBK文本.txt"
        p.write_bytes("中文内容测试\n".encode("gbk"))
        r = _run(extract(str(p), "GBK文本.txt", recognize=_fake_ocr()))
        assert r.method == "script"
        assert "中文内容测试" in r.text
        assert r.meta.get("encoding") == "gbk"

    def test_text_pdf_script(self, tmp_path):
        p = _make_pdf(tmp_path, "文本层.pdf", [("电子发票号码：04785123 价税合计：32205.00 元", False)])
        ocr = _fake_ocr()
        r = _run(extract(str(p), "文本层.pdf", recognize=ocr))
        assert r.method == "script"
        assert r.engine == "pymupdf-text"
        assert "04785123" in r.text
        assert ocr.calls == []

    def test_image_goes_ocr(self, image_png):
        ocr = _fake_ocr()
        r = _run(extract(str(image_png), "照片.png", recognize=ocr))
        assert r.method == "ocr"
        assert r.engine == "paddleocrv6"
        assert len(ocr.calls) == 1

    def test_scanned_pdf_goes_ocr(self, tmp_path):
        """无文字层 + 每页有嵌入图 → 扫描 PDF，整份逐页 OCR。"""
        p = _make_pdf(tmp_path, "扫描.pdf", [("", True), ("", True)])
        ocr = _fake_ocr()
        r = _run(extract(str(p), "扫描.pdf", recognize=ocr))
        assert r.method == "ocr"
        assert len(ocr.calls) == 2  # 两页各 OCR 一次

    def test_hybrid_pdf(self, tmp_path):
        """混合 PDF：文字页直读 + 图像页 OCR，按页序合并。"""
        long_text = "第一页有完整文字层内容" * 5
        p = _make_pdf(tmp_path, "混合.pdf", [(long_text, False), ("", True)])
        ocr = _fake_ocr("第二页OCR内容")
        r = _run(extract(str(p), "混合.pdf", recognize=ocr))
        assert r.method == "hybrid"
        assert "第一页有完整文字层内容" in r.text
        assert "第二页OCR内容" in r.text
        # 页序：文字页在前，OCR 页在后
        assert r.text.index("第一页") < r.text.index("第二页")
        assert len(ocr.calls) == 1
        assert r.meta.get("ocr_pages") == 1

    def test_doc_without_libreoffice_fails(self, tmp_path, monkeypatch):
        """.doc 依赖 LibreOffice：不可用时如实失败（中文提示），不静默。"""
        p = tmp_path / "旧文档.doc"
        p.write_bytes(b"\xd0\xcf\x11\xe0fake-ole-body")
        monkeypatch.setattr(ace.shutil, "which", lambda _name: None)
        with pytest.raises(ExtractionFailed) as ei:
            _run(extract(str(p), "旧文档.doc", recognize=_fake_ocr()))
        assert "LibreOffice" in str(ei.value)

    def test_xls_script(self, tmp_path):
        """.xls 走 xlrd 直读（xlrd 2.x 只读不写；用 xlwt 造，缺依赖则跳过）。"""
        pytest.importorskip("xlwt")
        xlrd = pytest.importorskip("xlrd")
        if xlrd.__version__ >= "2.0":
            pytest.skip("xlrd>=2.0 读 .xls 需环境另有写入器")
        p = tmp_path / "旧表.xls"
        wb = xlwt.Workbook()
        ws = wb.add_sheet("Sheet1")
        ws.write(0, 0, "科目")
        ws.write(1, 0, "现金")
        ws.write(1, 1, 5000)
        wb.save(str(p))
        ocr = _fake_ocr()
        r = _run(extract(str(p), "旧表.xls", recognize=ocr))
        assert r.method == "script"
        assert r.engine == "xlrd"
        assert "现金" in r.text
        assert ocr.calls == []

    def test_empty_text_file_fails(self, tmp_path):
        """空文本文件 → 如实失败，不写空文本假成功。"""
        p = tmp_path / "空.txt"
        p.write_bytes(b"")
        with pytest.raises(ExtractionFailed):
            _run(extract(str(p), "空.txt", recognize=_fake_ocr()))

    def test_unsupported_type(self, tmp_path):
        p = tmp_path / "压缩包.zip"
        p.write_bytes(b"PK\x03\x04fake")
        r = _run(extract(str(p), "压缩包.zip", recognize=_fake_ocr()))
        assert r.method == "unsupported"
        assert r.ok is True  # 不抛错，附件保持可用
        assert r.text == ""

    def test_missing_file_raises(self, tmp_path):
        with pytest.raises(ExtractionFailed):
            _run(extract(str(tmp_path / "不存在.pdf"), "不存在.pdf", recognize=_fake_ocr()))


# ---------------------------------------------------------------------------
# 阈值与边界
# ---------------------------------------------------------------------------


class TestThresholds:
    def test_image_page_with_short_text_is_hybrid(self, tmp_path):
        """单页文字 < 20 字符且含嵌入图 → 该页按图像页；与文字页并存 → 混合合并。

        （design §2.2：「太短了」+ 嵌入图这一页是图像页，整份有文字页 ⇒ hybrid，
        图像页那部分走 OCR。）
        """
        p = _make_pdf(tmp_path, "短.pdf", [("这一页文字层足够长超过二十个字符门槛用于直读", False), ("太短了", True)])
        ocr = _fake_ocr("图像页OCR")
        r = _run(extract(str(p), "短.pdf", recognize=ocr))
        assert r.method == "hybrid"
        assert len(ocr.calls) == 1  # 只有图像页那页走 OCR
        assert "图像页OCR" in r.text

    def test_mixed_with_many_image_pages(self, tmp_path):
        """文字页 + 多数图像页 → 混合，图像页逐页 OCR。"""
        pages = [("文字页内容足够长的一段文字说明" * 3, False)] + [("", True)] * 3
        p = _make_pdf(tmp_path, "图多.pdf", pages)
        ocr = _fake_ocr("图像页内容")
        r = _run(extract(str(p), "图多.pdf", recognize=ocr))
        assert r.method == "hybrid"
        assert len(ocr.calls) == 3

    def test_pdf_over_page_limit_fails(self, tmp_path):
        """超过 50 页上限如实失败（中文提示拆分），不静默截断。"""
        import fitz

        p = tmp_path / "超长.pdf"
        doc = fitz.open()
        for _ in range(51):
            doc.new_page()
        doc.save(str(p))
        doc.close()
        with pytest.raises(ExtractionFailed) as ei:
            _run(extract(str(p), "超长.pdf", recognize=_fake_ocr()))
        assert "50" in str(ei.value)

    def test_empty_docx_fails(self, tmp_path):
        import docx

        p = tmp_path / "空.docx"
        docx.Document().save(str(p))
        with pytest.raises(ExtractionFailed):
            _run(extract(str(p), "空.docx", recognize=_fake_ocr()))

    def test_empty_ocr_output_fails(self, image_png):
        """OCR 返回空文本 → 如实失败，不写空文本假成功。"""

        async def recognize(path: str) -> dict:
            return {"text": "", "engine": "x"}

        with pytest.raises(ExtractionFailed):
            _run(extract(str(image_png), "照片.png", recognize=recognize))

    def test_ocr_error_propagates(self, image_png):
        """OCR 服务故障原样向上传播（统一路由已带中文原因），不静默。"""

        async def recognize(path: str) -> dict:
            raise RuntimeError("OCR 服务不可用")

        with pytest.raises(RuntimeError):
            _run(extract(str(image_png), "照片.png", recognize=recognize))

    def test_corrupted_pdf_fails(self, tmp_path):
        p = tmp_path / "坏.pdf"
        p.write_bytes(b"%PDF-1.4 corrupt garbage")
        with pytest.raises(ExtractionFailed):
            _run(extract(str(p), "坏.pdf", recognize=_fake_ocr()))


# ---------------------------------------------------------------------------
# 结果形状
# ---------------------------------------------------------------------------


class TestResultShape:
    def test_result_properties(self):
        r = ExtractionResult(text="", method="unsupported")
        assert r.is_unsupported is True
        assert r.ok is True  # unsupported 不算失败
        assert ExtractionResult(text="x", method="script").ok is True

    def test_meta_no_timestamp(self, docx_file):
        """meta 不含时间戳（extracted_at 由 worker 写库时加，保持对拍稳定）。"""
        r = _run(extract(str(docx_file), "合同.docx", recognize=_fake_ocr()))
        assert "extracted_at" not in r.meta

    def test_engine_name_traced(self, image_png):
        r = _run(extract(str(image_png), "照片.png", recognize=_fake_ocr()))
        assert r.engine == "paddleocrv6"  # 需求 2.2：引擎名可追溯