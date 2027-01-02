"""凭证文字层不够时，用致同扫描系统的本机 OCR 补文字。

本模块可被平台 venv 导入，不 import 致同包。识别在致同解释器子进程里完成
（RapidOCR，文字仍空再 Paddle）。不调用 MinerU。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

_MAX_IMAGE_BYTES = 8 * 1024 * 1024
_IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".gif", ".webp"}
_WS = re.compile(r"\s+")
_SECRET_LINE = re.compile(
    r"(api[_-]?key|token|secret|password|authorization|config\.local)",
    re.IGNORECASE,
)

# None = 还没探测；"" = 探测过但没有能 import rapidocr 的解释器。
_PYTHON: str | None = None
_LAST_ERROR = ""


def last_ocr_error() -> str:
    """最近一次子进程失败的 stderr 摘要（已去掉疑似密钥行）。成功时为空。"""
    return _LAST_ERROR


def _settings():
    from app.core.config import settings

    return settings


def _needs(text: str) -> bool:
    from app.services.voucher_evidence_extract import text_needs_vision

    return text_needs_vision(text)


def _compact_len(value: str) -> int:
    return len(_WS.sub("", value or ""))


def _redact(text: str) -> str:
    kept: list[str] = []
    for line in (text or "").splitlines():
        if _SECRET_LINE.search(line):
            continue
        kept.append(line[:240])
    return "\n".join(kept[-20:])


def _where_python() -> list[str]:
    try:
        completed = subprocess.run(
            ["where.exe", "python"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return []
    return [line.strip() for line in (completed.stdout or "").splitlines() if line.strip()]


def _imports_rapid(python: str) -> bool:
    try:
        completed = subprocess.run(
            [python, "-c", "import rapidocr_onnxruntime"],
            capture_output=True,
            timeout=60,
            cwd=tempfile.gettempdir(),
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return completed.returncode == 0


def _resolve_python() -> str:
    """显式路径 → 致同 venv → 当前解释器 → where python。能导入 rapidocr 才采用。"""
    global _PYTHON
    if _PYTHON is not None:
        return _PYTHON
    settings = _settings()
    candidates: list[str] = []
    explicit = (settings.GT_NOTES_PYTHON or "").strip()
    if explicit:
        candidates.append(explicit)
    candidates.append(str(Path(settings.GT_NOTES_ROOT) / ".venv" / "Scripts" / "python.exe"))
    candidates.append(sys.executable)
    candidates.extend(_where_python())
    seen: set[str] = set()
    found = ""
    for candidate in candidates:
        key = os.path.normcase(candidate)
        if not candidate or key in seen:
            continue
        seen.add(key)
        if not Path(candidate).is_file():
            continue
        if _imports_rapid(candidate):
            found = candidate
            break
    _PYTHON = found
    return _PYTHON


def _child_env(gt_backend: str) -> dict[str, str]:
    env = os.environ.copy()
    platform_backend = Path(__file__).resolve().parents[2]
    cleaned: list[str] = []
    for part in env.get("PYTHONPATH", "").split(os.pathsep):
        if not part:
            continue
        try:
            if Path(part).resolve() == platform_backend:
                continue
        except OSError:
            continue
        cleaned.append(part)
    env["PYTHONPATH"] = os.pathsep.join([gt_backend, *cleaned])
    return env


def _kill_process(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.kill()
    try:
        subprocess.run(
            ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
            capture_output=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        pass
    try:
        proc.wait(timeout=5)
    except (OSError, subprocess.TimeoutExpired):
        pass


def _parse_ocr_output(raw: str) -> tuple[str, str]:
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError):
        return "", ""
    if not isinstance(payload, dict):
        return "", ""
    text = payload.get("text")
    method = payload.get("method")
    if not isinstance(text, str):
        return "", ""
    return text, method if isinstance(method, str) else ""


def _remember_error(stderr: bytes | str, returncode: int | None) -> None:
    global _LAST_ERROR
    if isinstance(stderr, bytes):
        decoded = stderr.decode("utf-8", errors="replace")
    else:
        decoded = stderr or ""
    summary = _redact(decoded).strip()
    if returncode not in (None, 0) and not summary:
        summary = f"exit {returncode}"
    _LAST_ERROR = summary[-800:]


def run_gt_ocr(content: bytes, filename: str) -> tuple[str, str]:
    """在致同解释器里识别。失败返回 ("", "")，不抛。"""
    global _LAST_ERROR
    _LAST_ERROR = ""
    python = _resolve_python()
    if not python:
        return "", ""
    settings = _settings()
    gt_backend = str(Path(settings.GT_NOTES_ROOT) / "backend")
    runner = str(Path(__file__).with_name("gt_notes_ocr_runner.py"))
    timeout = max(1, int(settings.GT_NOTES_OCR_TIMEOUT_SECONDS))
    try:
        with tempfile.TemporaryDirectory(prefix="gtocr_") as folder:
            folder_path = Path(folder)
            infile = folder_path / "in.bin"
            outfile = folder_path / "out.json"
            infile.write_bytes(content)
            proc = subprocess.Popen(
                [python, runner, gt_backend, str(infile), str(outfile), filename],
                cwd=gt_backend,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                env=_child_env(gt_backend),
            )
            try:
                _stdout, stderr = proc.communicate(timeout=timeout)
            except subprocess.TimeoutExpired:
                _kill_process(proc)
                _LAST_ERROR = "timeout"
                return "", ""
            if not outfile.is_file():
                _remember_error(stderr, proc.returncode)
                return "", ""
            text, method = _parse_ocr_output(outfile.read_text(encoding="utf-8"))
            if not text:
                _remember_error(stderr, proc.returncode)
            return text, method
    except Exception as exc:  # noqa: BLE001 — OCR 失败退回原文字 / 图像模型
        _LAST_ERROR = type(exc).__name__
        return "", ""


def _is_pdf(filename: str, content: bytes) -> bool:
    if content.startswith(b"%PDF"):
        return True
    return Path(filename).suffix.lower() == ".pdf"


def _is_image(filename: str, content: bytes) -> bool:
    if Path(filename).suffix.lower() in _IMAGE_SUFFIXES:
        return True
    return content.startswith((b"\x89PNG", b"\xff\xd8\xff", b"GIF87a", b"GIF89a"))


def _page_texts(content: bytes) -> list[str]:
    import fitz

    doc = fitz.open(stream=content, filetype="pdf")
    try:
        return [page.get_text("text") or "" for page in doc]
    finally:
        doc.close()


def _slice_pdf(content: bytes, pages: list[int]) -> bytes:
    import fitz

    src = fitz.open(stream=content, filetype="pdf")
    out = fitz.open()
    try:
        for number in pages:
            out.insert_pdf(src, from_page=number - 1, to_page=number - 1)
        return out.tobytes()
    finally:
        out.close()
        src.close()


def _selected_pages(
    content: bytes, pages: list[int] | None, limit: int,
) -> tuple[list[str], list[int]]:
    texts = _page_texts(content)
    if not texts or limit <= 0:
        return texts, []
    candidates = range(1, min(len(texts), limit) + 1) if pages is None else pages
    chosen: list[int] = []
    for number in candidates:
        if len(chosen) >= limit:
            break
        if isinstance(number, bool) or not isinstance(number, int):
            continue
        if number < 1 or number > len(texts):
            continue
        if _needs(texts[number - 1]):
            chosen.append(number)
    return texts, chosen


def _merge_pdf_text(text: str, page_texts: list[str], chosen: list[int], ocr_text: str) -> str:
    """只送了一页就替换该页；多页对不齐时把 OCR 全文接在弱页后面，不冲掉已有文字层。"""
    joined = "\n".join(page_texts)
    if len(chosen) == 1 and page_texts:
        index = chosen[0] - 1
        page_text = page_texts[index]
        if text == page_text:
            return ocr_text
        if text == joined:
            copied = list(page_texts)
            copied[index] = ocr_text
            return "\n".join(copied)
        if page_text.strip() and page_text in text:
            return text.replace(page_text, ocr_text, 1)
    elif page_texts and text == joined:
        copied = list(page_texts)
        last = chosen[-1] - 1
        previous = copied[last]
        copied[last] = f"{previous}\n{ocr_text}" if previous.strip() else f"{previous}{ocr_text}"
        return "\n".join(copied)
    if text.strip():
        return f"{text}\n{ocr_text}"
    return ocr_text


def _enrich_blocking(
    name: str, content: bytes | None, text: str, pages: list[int] | None,
) -> str:
    original = text or ""
    try:
        if not content or not _needs(original):
            return original
        settings = _settings()
        if not bool(settings.GT_NOTES_OCR_ENABLED):
            return original
        if not _resolve_python():
            return original
        filename = name or "voucher.bin"
        if _is_pdf(filename, content):
            _page_list, chosen = _selected_pages(
                content, pages, max(0, int(settings.GT_NOTES_OCR_MAX_PAGES)),
            )
            if not chosen:
                return original
            ocr_text, method = run_gt_ocr(_slice_pdf(content, chosen), "pages.pdf")
            if _compact_len(ocr_text) <= _compact_len(original):
                return original
            logger.info("凭证致同 OCR 补了 PDF 文字 method=%s pages=%s", method or "?", len(chosen))
            return _merge_pdf_text(original, _page_list, chosen, ocr_text)
        if _is_image(filename, content):
            if len(content) > _MAX_IMAGE_BYTES:
                return original
            ocr_text, method = run_gt_ocr(content, filename)
            if _compact_len(ocr_text) <= _compact_len(original):
                return original
            logger.info("凭证致同 OCR 补了图片文字 method=%s", method or "?")
            return ocr_text
        return original
    except Exception as exc:  # noqa: BLE001 — 任何异常都退回原文字
        logger.info("凭证致同 OCR 未用上 reason=%s", type(exc).__name__)
        return original


async def enrich_voucher_text(
    name: str,
    content: bytes | None,
    text: str,
    *,
    pages: list[int] | None = None,
) -> str:
    """文字不够且有原件时，用致同 OCR 补文字。补不上或开关关闭时原样返回。

    ``pages`` 为 1 起的 PDF 页号。只对这些页里文字不够的页做 OCR，最多
    ``GT_NOTES_OCR_MAX_PAGES`` 页。不传则只看前 N 页。
    """
    try:
        return await asyncio.to_thread(_enrich_blocking, name, content, text, pages)
    except Exception as exc:  # noqa: BLE001
        logger.info("凭证致同 OCR 未用上 reason=%s", type(exc).__name__)
        return text or ""
