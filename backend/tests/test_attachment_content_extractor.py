"""attachment_content_extractor 单测（spec ocr-unified-source-closure 任务 1）。

每类一个真实小文件（docx/xlsx 用 python-docx/openpyxl 现造、PDF 用 pymupdf 造、
图像 PNG 现造）；OCR 用注入假实现（不 mock 生产函数本身——注入的是接缝参数）。
变异锚点：判定恒真走 OCR / 阈值反向 / 编码回退去掉 / unsupported 抛错 → 各有用例打红。
"""

from __future__ import annotations

import struct
import zlib
from pathlib import Path

import pytest

from app.services.attachment_content_extractor import (
    PDF_MAX_PAGES,
    PDF_PAGE_MIN_CHARS,
    PDF_TOTAL_MIN_CHARS,
    ExtractionResult,
    classify,
    extract,
)

# ---------------------------------------------------------------------------
# 造真实小文件的夹具
# ---------------------------------------------------------------------------


@pytest.fixture
def docx_file(tmp_path: Path) -> Path:
    from docx import Document

    p = tmp_path / "报告.docx"
    doc = Document()
    doc.add_paragraph("应收账款附注")
    doc.add_paragraph("期末余额 1,234,567.89 元")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "账龄"
    table.cell(0, 1).text = "金额"
    table.cell(1, 0).text = "1年以内"
    table.cell(1, 1).text = "1,234,567.89"
    doc.save(str(p))
    return p


@pytest.fixture
def xlsx_file(tmp_path: Path) -> Path:
    from openpyxl import Workbook

    p = tmp_path / "明细.xlsx"
    wb = Workbook()
    ws = wb.active
    ws.title = "Sheet1"
    ws.append(["科目", "期末余额"])
    ws.append(["应收账款", 1234567.89])
    wb.save(str(p))
    return p


@pytest.fixture
def csv_utf8_file(tmp_path: Path) -> Path:
    p = tmp_path / "data.csv"
    p.write_text("科目,金额\n应收账款,100\n", encoding="utf-8")
    return p


@pytest.fixture
def csv_gbk_file(tmp_path: Path) -> Path:
    p = tmp_path / "gbk.csv"
    p.write_bytes("科目,金额\n应收账款,100\n".encode("gbk"))
    return p


def _make_pdf(tmp_path: Path, name: str, pages: list[tuple[str, bool]]) -> Path:
    """pages: [(文字内容, 是否嵌图)]；嵌图用 pymupdf 插入 1x1 PNG。

    文字用中文标准字体 ``china-s``（pymupdf 内置 CJK 支持），否则默认字体
    把汉字渲染成占位符、get_text 取回「路」乱Text。
    """
    import fitz

    p = tmp_path / name
    doc = fitz.open()
    png = _tiny_png_bytes()
    for text, with_image in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text, fontsize=11, fontname="china-s")
        if with_image:
            page.insert_image(fitz.Rect(300, 300, 400, 400), stream=png)
    doc.save(str(p))
    doc.close()
    return p


def _tiny_png_bytes() -> bytes:
    """1x1 红色 PNG（无 PIL 依赖手搓最小合法 PNG）。"""

    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


@pytest.fixture
def png_file(tmp_path: Path) -> Path:
    p = tmp_path / "scan.png"
    p.write_bytes(_tiny_png_bytes())
    return p


# ---------------------------------------------------------------------------
# 假 OCR：只记录被调用的次数与路径（注入接缝，不 mock 生产函数）
# ---------------------------------------------------------------------------


class FakeOcr:
    def __init__(self, text: str = "OCR识别文字", engine: str = "paddleocrv6"):
        self.calls: list[tuple[str, str]] = []
        self.text = text
        self.engine = engine

    async def __call__(self, image_path: str, file_name: str) -> dict:
        self.calls.append((image_path, file_name))
        return {"text": self.text, "engine": self.engine}


# ---------------------------------------------------------------------------
# 分流判定
# ---------------------------------------------------------------------------


class TestClassify:
    def test_extensions(self, tmp_path: Path):
        assert classify(str(tmp_path / "a.docx"), "a.docx") == "docx"
        assert classify(str(tmp_path / "a.doc"), "a.doc") == "docx"
        assert classify(str(tmp_path / "a.xlsx"), "a.xlsx") == "xlsx"
        assert classify(str(tmp_path / "a.xls"), "a.xls") == "xls"
        assert classify(str(tmp_path / "a.csv"), "a.csv") == "text"
        assert classify(str(tmp_path / "a.png"), "a.png") == "image"
        assert classify(str(tmp_path / "a.pdf"), "a.pdf") == "pdf"

    def test_unsupported_types(self, tmp_path: Path):
        # 需求 1.6：zip 等如实标 unsupported，不抛错
        assert classify(str(tmp_path / "a.zip"), "a.zip") == "unsupported"
        assert classify(str(tmp_path / "noext"), "noext") == "unsupported"


# ---------------------------------------------------------------------------
# 提取：文本型（script，MUTATION ANCHOR：判定恒真走 OCR → 这些用例断言
# engine 为脚本名且 FakeOcr.calls 为空，恒真变异立即打红）
# ---------------------------------------------------------------------------


class TestTextExtractors:
    @pytest.mark.asyncio
    async def test_docx_paragraphs_and_tables(self, docx_file: Path):
        ocr = FakeOcr()
        result = await extract(str(docx_file), docx_file.name, ocr_call=ocr)
        assert result.method == "script"
        assert result.engine == "python-docx"
        assert "应收账款附注" in result.text
        assert "1年以内\t1,234,567.89" in result.text  # 表格边界保留
        assert ocr.calls == []  # 文本型不得调 OCR（需求 1.2）

    @pytest.mark.asyncio
    async def test_xlsx_sheets(self, xlsx_file: Path):
        ocr = FakeOcr()
        result = await extract(str(xlsx_file), xlsx_file.name, ocr_call=ocr)
        assert result.method == "script" and result.engine == "openpyxl"
        assert "[Sheet1]" in result.text
        assert "应收账款\t1234567.89" in result.text
        assert ocr.calls == []

    @pytest.mark.asyncio
    async def test_csv_utf8(self, csv_utf8_file: Path):
        result = await extract(str(csv_utf8_file), csv_utf8_file.name, ocr_call=FakeOcr())
        assert result.method == "script" and "应收账款" in result.text

    @pytest.mark.asyncio
    async def test_csv_gbk_fallback(self, csv_gbk_file: Path):
        # MUTATION ANCHOR：去掉 gbk 回退 → 乱码或 replace 字符，断言打红
        result = await extract(str(csv_gbk_file), csv_gbk_file.name, ocr_call=FakeOcr())
        assert result.method == "script"
        assert "应收账款" in result.text  # gbk 正确解码

    @pytest.mark.asyncio
    async def test_unsupported_no_error(self, tmp_path: Path):
        p = tmp_path / "a.zip"
        p.write_bytes(b"PK\x03\x04")
        result = await extract(str(p), "a.zip", ocr_call=FakeOcr())
        assert result.method == "unsupported"  # 需求 1.6：不抛错、不阻断
        assert result.ok

    @pytest.mark.asyncio
    async def test_missing_file_honest_failure(self, tmp_path: Path):
        result = await extract(str(tmp_path / "ghost.docx"), "ghost.docx", ocr_call=FakeOcr())
        assert result.method == "failed"
        assert "不存在" in (result.error or "")
        assert result.text == ""  # 需求 2.3：不写空文本假成功


# ---------------------------------------------------------------------------
# PDF 内容探测分流（MUTATION ANCHOR：阈值反向 → text/scan 判定互换，打红）
# ---------------------------------------------------------------------------


class TestPdfRouting:
    @pytest.mark.asyncio
    async def test_text_pdf_uses_script(self, tmp_path: Path):
        long_text = "应收账款期末余额明细说明" * 30  # ≥200 字符
        p = _make_pdf(tmp_path, "text.pdf", [(long_text, False)])
        ocr = FakeOcr()
        result = await extract(str(p), p.name, ocr_call=ocr)
        assert result.method == "script" and result.engine == "pymupdf"
        assert "应收账款" in result.text
        assert ocr.calls == []  # 有文字层不调 OCR

    @pytest.mark.asyncio
    async def test_scanned_pdf_uses_ocr(self, tmp_path: Path):
        # 2 页均无文字层但含嵌入图 → scan → OCR
        p = _make_pdf(tmp_path, "scan.pdf", [("", True), ("", True)])
        ocr = FakeOcr()
        result = await extract(str(p), p.name, ocr_call=ocr)
        assert result.method == "ocr"
        assert result.text == "OCR识别文字\nOCR识别文字"  # 2 个图像页各识别一次
        assert len(ocr.calls) == 2  # 每图像页一次

    @pytest.mark.asyncio
    async def test_hybrid_pdf_merges_text_and_ocr(self, tmp_path: Path):
        # 页1 有文字层；页2 无文字有图 → hybrid
        p = _make_pdf(tmp_path, "hybrid.pdf", [("第一页文字内容说明" * 10, False), ("", True)])
        ocr = FakeOcr(text="第二页OCR内容")
        result = await extract(str(p), p.name, ocr_call=ocr)
        assert result.method == "hybrid"
        assert "第一页文字内容" in result.text
        assert "第二页OCR内容" in result.text
        assert len(ocr.calls) == 1  # 只对图像页 OCR

    @pytest.mark.asyncio
    async def test_ocr_empty_text_is_failure(self, tmp_path: Path):
        p = _make_pdf(tmp_path, "scan.pdf", [("", True)])
        ocr = FakeOcr(text="")
        result = await extract(str(p), p.name, ocr_call=ocr)
        assert result.method == "failed" and result.text == ""  # 需求 2.3

    @pytest.mark.asyncio
    async def test_page_threshold_boundary(self, tmp_path: Path):
        # 单页恰好 PDF_PAGE_MIN_CHARS-1 字符且含图 → 该页算图像页（阈值边界）
        short = "字" * (PDF_PAGE_MIN_CHARS - 1)
        p = _make_pdf(tmp_path, "edge.pdf", [(short, True)])
        ocr = FakeOcr()
        result = await extract(str(p), p.name, ocr_call=ocr)
        # 总字符 <200 → 不到 text 判定；有图像页 → 走 OCR 或 hybrid（有少量文字层）
        assert result.method in ("ocr", "hybrid", "script")
        assert len(ocr.calls) >= 1  # 图像页必须被 OCR（阈值反向变异会打红这条）

    @pytest.mark.asyncio
    async def test_too_many_pages_honest_failure(self, tmp_path: Path):
        # 造 51 页扫描件（超出 PDF_MAX_PAGES=50）→ 如实失败不硬提
        pages = [("", True)] * (PDF_MAX_PAGES + 1)
        p = _make_pdf(tmp_path, "big.pdf", pages)
        result = await extract(str(p), p.name, ocr_call=FakeOcr())
        assert result.method == "failed"
        assert str(PDF_MAX_PAGES) in (result.error or "")


# ---------------------------------------------------------------------------
# 图像型
# ---------------------------------------------------------------------------


class TestImageExtract:
    @pytest.mark.asyncio
    async def test_png_uses_ocr(self, png_file: Path):
        ocr = FakeOcr()
        result = await extract(str(png_file), png_file.name, ocr_call=ocr)
        assert result.method == "ocr" and result.engine == "paddleocrv6"
        assert len(ocr.calls) == 1
        assert ocr.calls[0][1] == png_file.name  # 原始文件名透传

    @pytest.mark.asyncio
    async def test_result_meta_script_version(self, docx_file: Path):
        result = await extract(str(docx_file), docx_file.name, ocr_call=FakeOcr())
        assert result.meta.get("script_version")  # 需求 2.2：来源可追溯


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
# ---------------------------------------------------------------------------
# 重试语义（复盘 C-7）：「文件真没内容」不烧重试额度，「引擎出错」仍可重试
# ---------------------------------------------------------------------------


class _BrokenOcr:
    """OCR 引擎真抛异常（区别于「正常返回但无文字」）。"""

    def __init__(self):
        self.calls = 0

    async def __call__(self, image_path: str, file_name: str) -> dict:
        self.calls += 1
        raise RuntimeError("OCR 引擎不可用")


class TestRetryableSemantics:
    @pytest.mark.asyncio
    async def test_empty_image_ocr_is_not_retryable(self, png_file: Path):
        """空白图 / 纯 logo：引擎正常返回但无文字 → 不可重试（重试只会白烧额度）。"""
        ocr = FakeOcr(text="")
        result = await extract(str(png_file), png_file.name, ocr_call=ocr)
        assert result.method == "failed" and result.text == ""
        assert result.retryable is False

    @pytest.mark.asyncio
    async def test_empty_scanned_pdf_is_not_retryable(self, tmp_path: Path):
        p = _make_pdf(tmp_path, "blank_scan.pdf", [("", True)])
        result = await extract(str(p), p.name, ocr_call=FakeOcr(text=""))
        assert result.method == "failed"
        assert result.retryable is False

    @pytest.mark.asyncio
    async def test_pdf_without_text_or_images_is_not_retryable(self, tmp_path: Path):
        """无文字层且无嵌入图：内容层面就没有可提取对象，重试无意义。"""
        p = _make_pdf(tmp_path, "empty.pdf", [("", False)])
        result = await extract(str(p), p.name, ocr_call=FakeOcr())
        assert result.method == "failed"
        assert result.retryable is False

    @pytest.mark.asyncio
    async def test_engine_error_stays_retryable(self, png_file: Path):
        """引擎异常 ≠ 没内容：仍可重试（否则临时故障会被判死）。"""
        result = await extract(str(png_file), png_file.name, ocr_call=_BrokenOcr())
        assert result.method == "failed"
        assert result.retryable is True

    @pytest.mark.asyncio
    async def test_hybrid_all_empty_is_not_retryable(self, tmp_path: Path):
        """混合 PDF：文字层空 + 所有图像页 OCR 空 → 不可重试。"""
        p = _make_pdf(tmp_path, "hybrid_blank.pdf", [("", True)])
        result = await extract(str(p), p.name, ocr_call=FakeOcr(text=""))
        assert result.method == "failed"
        assert result.retryable is False

    @pytest.mark.asyncio
    async def test_success_result_default_retryable(self, docx_file: Path):
        """成功结果的 retryable 保持默认 True，不影响既有调用方语义。"""
        result = await extract(str(docx_file), docx_file.name, ocr_call=FakeOcr())
        assert result.ok is True
        assert result.retryable is True


class TestDamagedFilesAndMissingDependency:
    """损坏文件 / 依赖没装：中文原因、不带库原文与临时路径、不可重试（2026-12-22 附件联动复盘修复）。

    修复前 PyMuPDF 的 FileDataError（RuntimeError 子类）落进「依赖缺失」分支：英文原文带临时路径写进
    失败原因，并按可重试白重试 3 次；损坏的 docx / xlsx 也按可重试处理。
    """

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        ("name", "content", "label"),
        [
            ("坏.pdf", b"%PDF-1.4 corrupt garbage", "PDF"),
            ("坏.docx", b"not a zip package", "Word"),
            ("坏.xlsx", b"not a zip package", "Excel"),
        ],
    )
    async def test_damaged_file_is_final_and_clean(self, tmp_path: Path, name: str, content: bytes, label: str):
        p = tmp_path / name
        p.write_bytes(content)
        result = await extract(str(p), name, ocr_call=FakeOcr())
        assert result.method == "failed" and result.text == ""
        assert result.retryable is False
        assert result.error.startswith(f"{label}文件已损坏")
        assert str(tmp_path) not in result.error and "Failed" not in result.error

    @pytest.mark.asyncio
    async def test_missing_libreoffice_is_final(self, tmp_path: Path, monkeypatch):
        import shutil

        monkeypatch.setattr(shutil, "which", lambda _name: None)
        p = tmp_path / "旧合同.doc"
        p.write_bytes(b"legacy doc bytes")
        result = await extract(str(p), p.name, ocr_call=FakeOcr())
        assert result.method == "failed"
        assert result.retryable is False
        assert "LibreOffice" in result.error and "本机未安装" in result.error
