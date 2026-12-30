"""附件内容提取管线（spec ocr-unified-source-closure 任务 1，需求 1.1~1.6 / 2.2 / 6.3）。

按格式分流：文本型脚本直读（准确、毫秒级、不耗模型额度），图像型 / 无文字层 PDF
走统一 OCR 路由，混合 PDF 页级合并。判定只依赖文件内容与扩展名初筛（需求 1.5），
PDF 用 pymupdf 实测文字层、不信扩展名（design §2.2）。

设计要点：
- 纯函数为主：``extract()`` 不依赖 DB；OCR 经注入的 ``ocr_call`` 接缝（生产=
  ``UnifiedOCRService.recognize``，测试注入假实现）——本模块不 import OCR 路由，
  保证可单测且不形成 services 内部循环依赖。
- 内容落 ``attachments.ocr_text`` 同列，来源记 ``_extract_meta.method``
  （script|ocr|hybrid|unsupported），需求 2.1/2.2。
- 失败如实失败（中文原因），不写空文本假成功（需求 2.3）。
- 混合 PDF 单文档 ≤50 页、页级 OCR 并发 ≤2（design §4）。
"""

from __future__ import annotations

import asyncio
import importlib
import logging
import os
import tempfile
import zipfile
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: 提取脚本版本（写进 _extract_meta.script_version，供追溯提取逻辑变更）
SCRIPT_VERSION = "1"

#: PDF 分流阈值（design §2.2，吸收 ocr_service_v2 的 50 字符经验并加强）
PDF_PAGE_MIN_CHARS = 20      # 单页文字低于此且含嵌入图 → 该页按图像页处理
PDF_TOTAL_MIN_CHARS = 200    # 全文档文字达到此且图像页占比 ≤50% → 纯文本 PDF
PDF_MAX_PAGES = 50           # 混合 PDF 页数上限，超出如实标失败
PDF_OCR_CONCURRENCY = 2      # 页级 OCR 并发上限

#: 扩展名初筛表（内容探测优先，此表只决定候选提取器）
_TEXT_EXTS = {".csv", ".txt", ".md", ".log"}
_DOCX_EXTS = {".docx", ".doc"}
_XLSX_EXTS = {".xlsx", ".xlsm"}
_XLS_EXTS = {".xls"}
_IMAGE_EXTS = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp"}

#: OCR 注入接缝签名：(临时文件路径, 原始文件名) -> {"text": ..., "engine": ...}
OcrCall = Callable[[str, str], Awaitable[dict[str, Any]]]


class DependencyMissing(RuntimeError):
    """外部依赖没装（如 LibreOffice）：自动重试没用，装好后再手工重试。"""


#: 文件损坏提示里的类型名（按分流类型）
_KIND_LABELS = {"pdf": "PDF", "docx": "Word", "xlsx": "Excel", "xls": "Excel"}


@lru_cache(maxsize=1)
def _damaged_file_errors() -> tuple[type[BaseException], ...]:
    """读取库对「文件损坏 / 格式不对」抛的异常类型。

    PyMuPDF 的 ``FileDataError`` 是 ``RuntimeError`` 子类，不单独接住会落进「依赖缺失」分支：
    英文原文带临时路径写进失败原因，还按可重试白重试 3 次（2026-12-22 真库 17 条）。
    """
    errors: list[type[BaseException]] = [zipfile.BadZipFile]
    for module, attr in (
        ("fitz", "FileDataError"),
        ("docx.opc.exceptions", "PackageNotFoundError"),
        ("openpyxl.utils.exceptions", "InvalidFileException"),
        ("xlrd", "XLRDError"),
    ):
        try:
            errors.append(getattr(importlib.import_module(module), attr))
        except Exception:  # noqa: BLE001 — 某个库没装就少判一类，不影响其他
            continue
    return tuple(errors)


@dataclass(frozen=True)
class ExtractionResult:
    """提取结果。失败时 ``text`` 为空 + ``error`` 中文原因（需求 2.3）。"""

    text: str
    method: str  # script | ocr | hybrid | unsupported | failed
    engine: str  # 实际提取器 / OCR 引擎名
    error: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)
    #: 失败是否值得重试（复盘 C-7）：False = 文件本身就没有可提取内容
    #: （空白图 / 纯 logo / 无文字层且无图的 PDF），重试只会白烧 OCR 额度
    retryable: bool = True

    @property
    def ok(self) -> bool:
        return self.method in ("script", "ocr", "hybrid", "unsupported")


# ---------------------------------------------------------------------------
# 类型判定（内容优先）
# ---------------------------------------------------------------------------


def _detect_pdf_profile(path: str) -> dict[str, Any]:
    """用 pymupdf 实测 PDF 文字层与嵌入图，产出分流画像（design §2.2）。

    Returns: {"kind": "text"|"scan"|"hybrid"|"empty", "pages": [(idx, chars, has_image)], ...}
    """
    import fitz  # pymupdf

    with fitz.open(path) as doc:
        page_count = doc.page_count
        pages: list[tuple[int, int, bool]] = []
        for idx in range(page_count):
            page = doc[idx]
            chars = len((page.get_text() or "").strip())
            has_image = bool(page.get_images())
            pages.append((idx, chars, has_image))
        total_chars = sum(c for _, c, _ in pages)
        image_pages = [i for i, c, img in pages if c < PDF_PAGE_MIN_CHARS and img]
    if page_count == 0 or (total_chars == 0 and not image_pages):
        kind = "empty"
    elif total_chars >= PDF_TOTAL_MIN_CHARS and len(image_pages) / max(page_count, 1) <= 0.5:
        kind = "text"
    elif not image_pages:
        # REVIEW C-6：无嵌入图的 PDF 一律按文本处理，**有意**不逐页判阈值
        # （design §2.2 写的是「其余 → 按页分流合并」）。理由：没有嵌入图就没有可 OCR 的内容，
        # 逐页分流只会把「全文 50 字符 + 无图」这类短文本判成 scan 去白烧一次 OCR 调用。
        kind = "text"
    elif total_chars < PDF_PAGE_MIN_CHARS:
        kind = "scan"
    else:
        kind = "hybrid"
    return {"kind": kind, "page_count": page_count, "pages": pages, "image_pages": image_pages}


def classify(path: str, file_name: str) -> str:
    """分流判定：返回 docx/xlsx/xls/text/pdf/image/unsupported 之一。

    扩展名初筛 + PDF 内容探测；无法识别的扩展名一律 unsupported（需求 1.6）。
    """
    ext = Path(file_name or path).suffix.lower()
    if ext in _DOCX_EXTS:
        return "docx"
    if ext in _XLSX_EXTS:
        return "xlsx"
    if ext in _XLS_EXTS:
        return "xls"
    if ext in _TEXT_EXTS:
        return "text"
    if ext in _IMAGE_EXTS:
        return "image"
    if ext == ".pdf":
        # 内容探测：扩展名叫 .pdf 不代表有文字层，留给 worker 用 pymupdf 实测分流
        return "pdf"
    return "unsupported"


# ---------------------------------------------------------------------------
# 各类型提取器（文本型 = 脚本直读）
# ---------------------------------------------------------------------------


def _read_text_with_encoding(path: str) -> str:
    """直读文本，编码探测 utf-8 → gbk 回退（design §2.2）。"""
    raw = Path(path).read_bytes()
    for encoding in ("utf-8", "gbk"):
        try:
            return raw.decode(encoding)
        except (UnicodeDecodeError, ValueError):
            continue
    return raw.decode("utf-8", errors="replace")


def _extract_docx(path: str) -> str:
    """python-docx：段落 + 表格（表格按行拼接、制表符分隔保留边界）。"""
    from docx import Document

    doc = Document(path)
    parts = [p.text for p in doc.paragraphs if p.text.strip()]
    for table in doc.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                parts.append("\t".join(cells))
    return "\n".join(parts)


def _extract_xlsx(path: str) -> str:
    """openpyxl：逐 sheet → 制表符分隔表格文本。"""
    from openpyxl import load_workbook

    wb = load_workbook(path, read_only=True, data_only=True)
    parts: list[str] = []
    try:
        for ws in wb.worksheets:
            parts.append(f"[{ws.title}]")
            for row in ws.iter_rows(values_only=True):
                cells = ["" if v is None else str(v) for v in row]
                if any(c.strip() for c in cells):
                    parts.append("\t".join(cells))
    finally:
        wb.close()
    return "\n".join(parts)


def _extract_xls(path: str) -> str:
    """xlrd：旧版 .xls，同 openpyxl 口径。"""
    import xlrd

    book = xlrd.open_workbook(path)
    parts: list[str] = []
    for sheet in book.sheets():
        parts.append(f"[{sheet.name}]")
        for r in range(sheet.nrows):
            cells = [str(sheet.cell_value(r, c)).strip() for c in range(sheet.ncols)]
            if any(cells):
                parts.append("\t".join(cells))
    return "\n".join(parts)


def _convert_doc_via_libreoffice(path: str) -> str:
    """.doc 旧格式：LibreOffice headless 转 docx 后同 .docx 提取。

    外部依赖不可用时抛 RuntimeError（中文提示），调用方如实标失败（design §4）。
    """
    import shutil
    import subprocess

    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        raise DependencyMissing("旧版 .doc 需要 LibreOffice 转换，本机未安装；请转存为 .docx 后重新上传")
    with tempfile.TemporaryDirectory(prefix="gt_doc_conv_") as tmp:
        result = subprocess.run(
            [soffice, "--headless", "--convert-to", "docx", "--outdir", tmp, path],
            capture_output=True,
            timeout=120,
        )
        if result.returncode != 0:
            raise RuntimeError("LibreOffice 转换 .doc 失败，请转存为 .docx 后重新上传")
        converted = Path(tmp) / (Path(path).stem + ".docx")
        if not converted.exists():
            raise RuntimeError("LibreOffice 未产出转换文件，请转存为 .docx 后重新上传")
        return _extract_docx(str(converted))


def _extract_pdf_text_pages(path: str, profile: dict[str, Any]) -> str:
    """pymupdf 逐页取文字层（纯文本 / 混合 PDF 的文字部分）。"""
    import fitz

    parts: list[str] = []
    with fitz.open(path) as doc:
        for idx in range(doc.page_count):
            text = (doc[idx].get_text() or "").strip()
            if text:
                parts.append(text)
    return "\n".join(parts)


def render_pdf_pages_png(
    content: bytes,
    pages: list[int] | None = None,
    *,
    dpi: int = 150,
    max_pages: int = 3,
) -> list[bytes]:
    """在内存里把 PDF 页渲染成 PNG 字节（不落临时文件）。

    ``pages`` 是 0 起的页号，None 表示从第一页起顺序取；越界页跳过，最多 ``max_pages`` 张。
    PDF 打不开时抛 pymupdf 的异常，由调用方决定退回。
    """
    import fitz

    images: list[bytes] = []
    with fitz.open(stream=content, filetype="pdf") as doc:
        indexes = range(doc.page_count) if pages is None else pages
        for idx in indexes:
            if len(images) >= max_pages:
                break
            if 0 <= idx < doc.page_count:
                images.append(doc[idx].get_pixmap(dpi=dpi).tobytes("png"))
    return images


async def _ocr_pdf_image_pages(
    path: str, profile: dict[str, Any], file_name: str, ocr_call: OcrCall
) -> list[str]:
    """对 PDF 的图像页逐页渲染成 PNG 送 OCR，并发上限 PDF_OCR_CONCURRENCY。"""
    image_pages = [i for i in profile["image_pages"] if i < profile["page_count"]]
    if not image_pages:
        return []
    semaphore = asyncio.Semaphore(PDF_OCR_CONCURRENCY)
    results: dict[int, str] = {}

    async def _one(page_idx: int) -> None:
        async with semaphore:
            def _render() -> str:
                rendered = render_pdf_pages_png(
                    Path(path).read_bytes(), [page_idx], dpi=200, max_pages=1
                )
                if not rendered:
                    raise IndexError(f"page {page_idx} not in document")
                tmp = tempfile.NamedTemporaryFile(
                    suffix=".png", prefix=f"gt_pdf_p{page_idx}_", delete=False
                )
                tmp.write(rendered[0])
                tmp.close()
                return tmp.name

            tmp_path = await asyncio.to_thread(_render)
            try:
                outcome = await ocr_call(tmp_path, file_name)
                results[page_idx] = (outcome.get("text") or "").strip()
            finally:
                try:
                    os.unlink(tmp_path)
                except OSError:
                    pass

    # 逐页容错（复盘 R-6）：单页失败不牵连同批其他页；全败才让异常上抛按失败处理
    outcomes = await asyncio.gather(
        *(_one(i) for i in image_pages), return_exceptions=True
    )
    errors = [o for o in outcomes if isinstance(o, BaseException)]
    if errors and len(errors) == len(image_pages):
        raise errors[0]
    for exc in errors:
        logger.warning("PDF 图像页 OCR 失败（保留其他页结果）：%s", exc)
    return [results[i] for i in sorted(results) if results.get(i)]


# ---------------------------------------------------------------------------
# 主入口
# ---------------------------------------------------------------------------


async def extract(
    path: str,
    file_name: str,
    *,
    ocr_call: OcrCall | None = None,
) -> ExtractionResult:
    """按格式分流提取附件内容（design §2.1/§2.2）。

    Args:
        path: 附件原件的本地路径（Paperless 存储须先由调用方下载字节落盘）
        file_name: 原始文件名（扩展名初筛用）
        ocr_call: OCR 注入接缝；缺省时惰性构造 ``UnifiedOCRService().recognize``。
            签名 (临时文件路径, 原始文件名) -> {"text": ..., "engine": ...}

    Returns:
        ExtractionResult：成功含文本与 method；失败 error 为中文原因、text 恒空。
    """
    if not Path(path).exists():
        return ExtractionResult(text="", method="failed", engine="", error="附件原件不存在或已被删除")

    kind = classify(path, file_name)
    name = file_name or Path(path).name

    try:
        if kind == "unsupported":
            return ExtractionResult(
                text="", method="unsupported", engine="",
                meta={"note": "该类型不支持提取，附件保持可用"},
            )
        if kind == "text":
            return ExtractionResult(
                text=_read_text_with_encoding(path), method="script", engine="text-reader",
                meta={"script_version": SCRIPT_VERSION},
            )
        if kind == "docx":
            if Path(name).suffix.lower() == ".doc":
                text = await asyncio.to_thread(_convert_doc_via_libreoffice, path)
            else:
                text = await asyncio.to_thread(_extract_docx, path)
            return ExtractionResult(
                text=text, method="script", engine="python-docx",
                meta={"script_version": SCRIPT_VERSION},
            )
        if kind == "xlsx":
            return ExtractionResult(
                text=await asyncio.to_thread(_extract_xlsx, path),
                method="script", engine="openpyxl",
                meta={"script_version": SCRIPT_VERSION},
            )
        if kind == "xls":
            return ExtractionResult(
                text=await asyncio.to_thread(_extract_xls, path),
                method="script", engine="xlrd",
                meta={"script_version": SCRIPT_VERSION},
            )
        if kind == "image":
            call = ocr_call or _default_ocr_call
            outcome = await call(path, name)
            text = (outcome.get("text") or "").strip()
            if not text:
                return ExtractionResult(
                    text="", method="failed", engine=outcome.get("engine", ""),
                    error="OCR 未识别出任何文字内容", retryable=False,
                )
            return ExtractionResult(
                text=text, method="ocr", engine=outcome.get("engine", "unified-ocr"),
                meta={"script_version": SCRIPT_VERSION},
            )
        # PDF：内容探测分流
        profile = await asyncio.to_thread(_detect_pdf_profile, path)
        call = ocr_call or _default_ocr_call
        if profile["kind"] == "text":
            return ExtractionResult(
                text=_extract_pdf_text_pages(path, profile), method="script", engine="pymupdf",
                meta={"script_version": SCRIPT_VERSION, "pages": profile["page_count"]},
            )
        if profile["kind"] == "scan":
            if profile["page_count"] > PDF_MAX_PAGES:
                return ExtractionResult(
                    text="", method="failed", engine="",
                    error=f"扫描件共 {profile['page_count']} 页，超过单文档 {PDF_MAX_PAGES} 页上限，请拆分后重新上传",
                )
            pages_text = await _ocr_pdf_image_pages(path, profile, name, call)
            text = "\n".join(pages_text).strip()
            if not text:
                return ExtractionResult(
                    text="", method="failed", engine="",
                    error="扫描件 OCR 未识别出任何文字内容", retryable=False,
                )
            return ExtractionResult(
                text=text, method="ocr", engine="pymupdf+unified-ocr",
                meta={"script_version": SCRIPT_VERSION, "pages": profile["page_count"]},
            )
        if profile["kind"] == "hybrid":
            if profile["page_count"] > PDF_MAX_PAGES:
                return ExtractionResult(
                    text="", method="failed", engine="",
                    error=f"混合 PDF 共 {profile['page_count']} 页，超过单文档 {PDF_MAX_PAGES} 页上限，请拆分后重新上传",
                )
            text_parts = [t for t in (_extract_pdf_text_pages(path, profile),) if t.strip()]
            ocr_parts = await _ocr_pdf_image_pages(path, profile, name, call)
            text = "\n".join([*text_parts, *ocr_parts]).strip()
            if not text:
                # 文字层空 + 所有图像页 OCR 都空 ⇒ 真的没内容，重试无意义（复盘 C-7）
                return ExtractionResult(
                    text="", method="failed", engine="",
                    error="混合 PDF 文字层与 OCR 均未产出内容", retryable=False,
                )
            return ExtractionResult(
                text=text, method="hybrid", engine="pymupdf+unified-ocr",
                meta={
                    "script_version": SCRIPT_VERSION,
                    "pages": profile["page_count"],
                    "image_pages": len(profile["image_pages"]),
                },
            )
        # empty：无可提取内容
        return ExtractionResult(
            text="", method="failed", engine="",
            error="PDF 无可提取的文字层且无嵌入图像", retryable=False,
        )
    except DependencyMissing as exc:
        # 依赖没装：自动重试也装不上，直接终态失败，中文原因直达用户
        return ExtractionResult(text="", method="failed", engine="", error=str(exc), retryable=False)
    except _damaged_file_errors() as exc:
        # 文件本身损坏 / 格式不对：重试没用；原因不带库的英文原文与临时路径
        logger.warning("附件文件损坏 file=%s: %s", name, exc)
        label = _KIND_LABELS.get(kind, "")
        return ExtractionResult(
            text="", method="failed", engine="",
            error=f"{label}文件已损坏或格式不正确，无法读取内容，请检查原件后重新上传",
            retryable=False,
        )
    except RuntimeError as exc:
        # 识别服务不可用等运行期故障：中文原因直达用户，保持可重试
        return ExtractionResult(text="", method="failed", engine="", error=str(exc))
    except Exception as exc:  # noqa: BLE001 — 提取失败如实失败，不假成功
        logger.warning("附件提取失败 file=%s: %s", name, exc)
        return ExtractionResult(
            text="", method="failed", engine="",
            error=f"提取失败：{type(exc).__name__}，请检查文件是否损坏",
        )


async def _default_ocr_call(image_path: str, file_name: str) -> dict[str, Any]:
    """生产 OCR 接缝：统一路由（本机优先、内网兜底）。"""
    from app.services.unified_ocr_service import UnifiedOCRService

    return await UnifiedOCRService().recognize(image_path)


__all__ = ["ExtractionResult", "extract", "classify", "SCRIPT_VERSION"]