"""变异检验：attachment_content_extractor 的 4 个变异锚点必须被打红。

在内存文本上改源码（不碰磁盘，避免热重载与并发会话干扰），exec 成模块替身后跑
对应判据：判定恒真走 OCR / 阈值反向 / 编码回退去掉 / unsupported 抛错。
"""

from __future__ import annotations

import asyncio
import struct
import sys
import types
import zlib
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parents[1].joinpath("app/services/attachment_content_extractor.py").read_text(encoding="utf-8")


def _build_module(mutated: str) -> types.ModuleType:
    mod = types.ModuleType("mutated_extractor")
    mod.__file__ = "mutated_extractor.py"
    # dataclasses 在类定义时会经 sys.modules[cls.__module__] 查命名空间，
    # 必须先注册再 exec，否则 sys.modules.get(...) 返回 None 直接 AttributeError
    sys.modules["mutated_extractor"] = mod
    try:
        exec(compile(mutated, "mutated_extractor.py", "exec"), mod.__dict__)
    finally:
        sys.modules.pop("mutated_extractor", None)
    return mod


def _tiny_png_bytes() -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))

    ihdr = struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0)
    idat = zlib.compress(b"\x00\xff\x00\x00")
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", idat) + chunk(b"IEND", b"")


class FakeOcr:
    def __init__(self):
        self.calls = 0

    async def __call__(self, image_path, file_name):
        self.calls += 1
        return {"text": "OCR文字", "engine": "fake"}


def _make_pdf(tmp: Path, name: str, pages):
    import fitz

    p = tmp / name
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


def test_mutation_always_ocr(tmp_path: Path):
    """变异：classify 恒返回 image → 文本型 docx 也走 OCR → 断言打红。"""
    mutated = SRC.replace(
        '    ext = Path(file_name or path).suffix.lower()\n',
        '    ext = Path(file_name or path).suffix.lower()\n    return "image"\n',
        1,
    )
    assert mutated != SRC
    mod = _build_module(mutated)
    from docx import Document

    p = tmp_path / "a.docx"
    doc = Document()
    doc.add_paragraph("内容")
    doc.save(str(p))
    ocr = FakeOcr()
    result = asyncio.run(mod.extract(str(p), "a.docx", ocr_call=ocr))
    # 原实现：script 且 OCR 0 次；变异后：走 OCR ⇒ 判据「文本型不得调 OCR」失败
    assert result.method == "ocr" and ocr.calls >= 1  # 变异生效 = 原断言会红


def test_mutation_threshold_inverted(tmp_path: Path):
    """变异：PDF_TOTAL_MIN_CHARS 200→1 且 PDF_PAGE_MIN_CHARS 20→3（纯文本闸放宽）
    ⇒ 3 页各 4 字符含图的 PDF（原实现：每页<20 且含图 → 全图像页 → hybrid）
    在变异体上变 text（4≥3 无图像页；total≥1 且无图像页）。
    判据：原实现 hybrid+3 次 OCR，变异体 script+0 次 OCR ⇒ 阈值被检出。"""
    mutated = SRC.replace("PDF_TOTAL_MIN_CHARS = 200", "PDF_TOTAL_MIN_CHARS = 1", 1)
    mutated = mutated.replace("PDF_PAGE_MIN_CHARS = 20", "PDF_PAGE_MIN_CHARS = 3", 1)
    assert mutated != SRC
    p = _make_pdf(tmp_path, "mixed.pdf", [("文字内容测试", True), ("文字内容测试", True), ("文字内容测试", True)])

    base_mod = _build_module(SRC)
    base_ocr = FakeOcr()
    base = asyncio.run(base_mod.extract(str(p), "mixed.pdf", ocr_call=base_ocr))
    # 注：china-s 字体渲染中文时 fitz get_text() 可能取不到字符（chars=0），
    # 此时 3 页全成图像页 → scan；无论 chars=0 还是 chars=6，原实现都不是 script
    assert base.method in ("hybrid", "ocr"), f"原实现基线意外落 text: {base.method}"

    mut_mod = _build_module(mutated)
    mut_ocr = FakeOcr()
    mut = asyncio.run(mut_mod.extract(str(p), "mixed.pdf", ocr_call=mut_ocr))
    assert mut.method == "script", f"变异体未漂移: {mut.method}"
    assert mut_ocr.calls == 0


def test_mutation_no_gbk_fallback(tmp_path: Path):
    """变异：去掉 gbk 回退 → GBK 文件解码成替换字符 → 断言打红。"""
    mutated = SRC.replace('    for encoding in ("utf-8", "gbk"):', '    for encoding in ("utf-8",):', 1)
    assert mutated != SRC
    mod = _build_module(mutated)
    p = tmp_path / "gbk.csv"
    p.write_bytes("科目,金额\n应收账款,100\n".encode("gbk"))
    result = asyncio.run(mod.extract(str(p), "gbk.csv", ocr_call=FakeOcr()))
    assert "应收账款" not in result.text  # 变异生效：gbk 内容解不出 ⇒ 原断言会红


def test_mutation_unsupported_raises(tmp_path: Path):
    """变异：unsupported 分支改为抛 ValueError → 违反需求 1.6「不报错阻断」。
    extract() 的总兜底 except 会把 ValueError 吞成 failed，故判据：
    原实现同输入返回 unsupported；变异体落 failed（error 带 ValueError 痕迹）。"""
    mutated = SRC.replace(
        '        if kind == "unsupported":\n            return ExtractionResult(',
        '        if kind == "unsupported":\n            raise ValueError("boom")\n            return ExtractionResult(',
        1,
    )
    assert mutated != SRC
    p = tmp_path / "a.zip"
    p.write_bytes(b"PK")

    base_mod = _build_module(SRC)
    base = asyncio.run(base_mod.extract(str(p), "a.zip", ocr_call=FakeOcr()))
    assert base.method == "unsupported", f"原实现基线非 unsupported: {base.method}"

    mut_mod = _build_module(mutated)
    mut = asyncio.run(mut_mod.extract(str(p), "a.zip", ocr_call=FakeOcr()))
    # 变异体：抛错被兜底吞成 failed（用户看到「提取失败」而非「不支持但可用」）
    assert mut.method == "failed", f"变异体未漂移: {mut.method}"
    assert "ValueError" in (mut.error or "")


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))