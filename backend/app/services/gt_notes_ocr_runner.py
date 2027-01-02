# Run this file only with the GT Notes interpreter:
#   python gt_notes_ocr_runner.py <gt_backend_dir> <infile> <outfile> <filename>
# The platform venv must not import it. Pytest does not collect this module.
# shortcut: 凭证路径不调用 MinerU，避免服务未起时固定等 180 秒；9978 可用后再接到 OCRService.ocr_document。

from __future__ import annotations

import json
import sys
from pathlib import Path


def _text_of(result: object) -> str:
    text = getattr(result, "text", "") or ""
    return str(text).strip()


def _write(outfile: str, text: str, method: str) -> None:
    Path(outfile).write_text(
        json.dumps({"text": text, "method": method}, ensure_ascii=False),
        encoding="utf-8",
    )


def main(argv: list[str]) -> int:
    if len(argv) != 5:
        return 2
    gt_backend, infile, outfile, filename = argv[1:5]
    sys.path.insert(0, gt_backend)
    data = Path(infile).read_bytes()
    text = ""
    method = ""
    try:
        from app.services.ocr import _rapid_ocr_bytes

        text = _text_of(_rapid_ocr_bytes(data, filename))
        method = "rapidocr" if text else ""
    except Exception:
        text = ""
    if not text:
        try:
            from app.services.ocr import _paddle_ocr_bytes

            text = _text_of(_paddle_ocr_bytes(data, filename))
            method = "paddle" if text else ""
        except Exception:
            method = ""
    _write(outfile, text, method)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main(sys.argv))
    except Exception:
        if len(sys.argv) == 5:
            try:
                _write(sys.argv[3], "", "")
            except Exception:
                pass
        raise
