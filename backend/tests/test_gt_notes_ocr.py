"""致同本地 OCR 补凭证文字：失败时原样返回，不启动致同解释器。"""

from __future__ import annotations

import subprocess

import pytest

from app.services import gt_notes_ocr

PNG = b"\x89PNG\r\n\x1a\n" + b"fake"
LONG = "记账凭证 记-12 2025-03-05 " + "摘要说明" * 12 + " 合计 1,200.50 元"


def _pdf(pages: list[str]) -> bytes:
    import fitz

    doc = fitz.open()
    for text in pages:
        page = doc.new_page()
        if text:
            page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture(autouse=True)
def _reset_python_cache():
    previous = gt_notes_ocr._PYTHON
    gt_notes_ocr._PYTHON = None
    yield
    gt_notes_ocr._PYTHON = previous


@pytest.mark.asyncio
async def test_disabled_returns_original_text(monkeypatch) -> None:
    from app.core.config import settings

    called = {"run": 0}

    def _run(content, filename):
        called["run"] += 1
        return LONG, "rapidocr"

    monkeypatch.setattr(settings, "GT_NOTES_OCR_ENABLED", False)
    monkeypatch.setattr(gt_notes_ocr, "run_gt_ocr", _run)
    text = await gt_notes_ocr.enrich_voucher_text("a.png", PNG, "扫描件")
    assert text == "扫描件"
    assert called["run"] == 0


@pytest.mark.asyncio
async def test_missing_interpreter_returns_original_text(monkeypatch) -> None:
    called = {"run": 0}
    monkeypatch.setattr(gt_notes_ocr, "_resolve_python", lambda: "")
    monkeypatch.setattr(gt_notes_ocr, "run_gt_ocr", lambda content, filename: called.__setitem__("run", 1))
    text = await gt_notes_ocr.enrich_voucher_text("a.png", PNG, "扫描件")
    assert text == "扫描件"
    assert called["run"] == 0


@pytest.mark.asyncio
async def test_timeout_returns_original_text(monkeypatch) -> None:
    def _timeout(content, filename):
        raise subprocess.TimeoutExpired(cmd="python", timeout=1)

    monkeypatch.setattr(gt_notes_ocr, "_resolve_python", lambda: r"C:\missing\python.exe")
    monkeypatch.setattr(gt_notes_ocr, "run_gt_ocr", _timeout)
    text = await gt_notes_ocr.enrich_voucher_text("a.png", PNG, "扫描件")
    assert text == "扫描件"


@pytest.mark.asyncio
async def test_bad_json_returns_original_text(monkeypatch) -> None:
    monkeypatch.setattr(gt_notes_ocr, "_resolve_python", lambda: r"C:\missing\python.exe")
    monkeypatch.setattr(
        gt_notes_ocr, "run_gt_ocr",
        lambda content, filename: gt_notes_ocr._parse_ocr_output("{not json"),
    )
    text = await gt_notes_ocr.enrich_voucher_text("a.png", PNG, "扫描件")
    assert text == "扫描件"
    assert gt_notes_ocr._parse_ocr_output("") == ("", "")
    assert gt_notes_ocr._parse_ocr_output("[1]") == ("", "")


@pytest.mark.asyncio
async def test_longer_ocr_text_replaces_image_text(monkeypatch) -> None:
    monkeypatch.setattr(gt_notes_ocr, "_resolve_python", lambda: r"C:\missing\python.exe")
    monkeypatch.setattr(gt_notes_ocr, "run_gt_ocr", lambda content, filename: (LONG, "rapidocr"))
    assert await gt_notes_ocr.enrich_voucher_text("a.png", PNG, "扫描件") == LONG


@pytest.mark.asyncio
async def test_shorter_ocr_text_keeps_original(monkeypatch) -> None:
    monkeypatch.setattr(gt_notes_ocr, "_resolve_python", lambda: r"C:\missing\python.exe")
    monkeypatch.setattr(gt_notes_ocr, "run_gt_ocr", lambda content, filename: ("仅三字", "rapidocr"))
    assert await gt_notes_ocr.enrich_voucher_text("a.png", PNG, "扫描件已经有一些文字") == "扫描件已经有一些文字"


@pytest.mark.asyncio
async def test_oversized_image_skips_ocr(monkeypatch) -> None:
    called = {"run": 0}

    def _run(content, filename):
        called["run"] += 1
        return LONG, "rapidocr"

    monkeypatch.setattr(gt_notes_ocr, "_MAX_IMAGE_BYTES", 8)
    monkeypatch.setattr(gt_notes_ocr, "_resolve_python", lambda: r"C:\missing\python.exe")
    monkeypatch.setattr(gt_notes_ocr, "run_gt_ocr", _run)
    text = await gt_notes_ocr.enrich_voucher_text("a.png", PNG, "扫描件")
    assert text == "扫描件"
    assert called["run"] == 0


def test_image_byte_limit_is_eight_megabytes() -> None:
    assert gt_notes_ocr._MAX_IMAGE_BYTES == 8 * 1024 * 1024


@pytest.mark.asyncio
async def test_single_pdf_page_ocr_replaces_that_page(monkeypatch) -> None:
    monkeypatch.setattr(gt_notes_ocr, "_resolve_python", lambda: r"C:\missing\python.exe")
    monkeypatch.setattr(gt_notes_ocr, "run_gt_ocr", lambda content, filename: (LONG, "rapidocr"))
    assert await gt_notes_ocr.enrich_voucher_text("a.pdf", _pdf([""]), "", pages=[1]) == LONG


@pytest.mark.asyncio
async def test_multi_page_ocr_appends_without_wiping_existing_text(monkeypatch) -> None:
    monkeypatch.setattr(gt_notes_ocr, "_resolve_python", lambda: r"C:\missing\python.exe")
    monkeypatch.setattr(gt_notes_ocr, "run_gt_ocr", lambda content, filename: (LONG, "paddle"))
    original = "\n"
    updated = await gt_notes_ocr.enrich_voucher_text("a.pdf", _pdf(["", ""]), original)
    assert original.strip() == ""
    assert LONG in updated
    assert updated != LONG
