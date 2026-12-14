"""守卫自检用例：check_ocr_single_source.py 的扫描判据与基线豁免。

跑守卫脚本内建 --selftest + 直接调 scan_file 验证：
  1. paddleocr/pytesseract 直连 import / PaddleOCR() 构造报出；
  2. get_paperless_ocr 调用点在白名单外报出、白名单内不报；
  3. BASELINE_DEBT 里的存量行 strict 模式豁免、同文件新行不豁免。
"""
from __future__ import annotations

import importlib.util
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[3]
GUARD = REPO_ROOT / "backend" / "scripts" / "check" / "check_ocr_single_source.py"


def _load_guard():
    spec = importlib.util.spec_from_file_location("check_ocr_single_source", GUARD)
    mod = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def guard():
    return _load_guard()


def test_selftest_passes(guard):
    """内建自检：三类违规全部报出、白名单零误报。"""
    assert guard.selftest() == 0


def test_direct_import_reported(guard, tmp_path):
    f = tmp_path / "bad.py"
    f.write_text("from paddleocr import PaddleOCR\nimport pytesseract\n", encoding="utf-8")
    hits = guard.scan_file(f, "services/bad.py")
    rules = {h["rule"] for h in hits}
    assert "DIRECT_OCR_IMPORT" in rules


def test_paddle_call_reported(guard, tmp_path):
    f = tmp_path / "bad2.py"
    f.write_text("def f():\n    return PaddleOCR(lang='ch')\n", encoding="utf-8")
    hits = guard.scan_file(f, "services/bad2.py")
    assert any(h["rule"] == "DIRECT_OCR_CALL" for h in hits)


def test_whitelist_file_no_report(guard, tmp_path):
    f = tmp_path / "unified_ocr_service.py"
    f.write_text(
        "from paddleocr import PaddleOCR\nx = PaddleOCR(lang='ch')\n", encoding="utf-8"
    )
    hits = guard.scan_file(f, "services/unified_ocr_service.py")
    assert hits == []


def test_paperless_call_whitelist(guard, tmp_path):
    f = tmp_path / "svc.py"
    f.write_text(
        "async def g(svc):\n    return await svc.get_paperless_ocr(1)\n", encoding="utf-8"
    )
    assert any(h["rule"] == "PAPERLESS_OCR_CALL" for h in guard.scan_file(f, "services/svc.py"))
    # attachment_service.py 是定义处白名单
    assert guard.scan_file(f, "services/attachment_service.py") == []


def test_baseline_debt_exempted_but_new_line_not(guard):
    """基线豁免按 (文件, 行号) 精确匹配；基线清空后任何行都不豁免。"""
    # 任务 4/6 收口后基线债务清零：任何 (文件, 行) 都算新增违规
    assert guard.BASELINE_DEBT == set()
    hit = {"file": "services/ocr_fields_service.py", "line": 153, "rule": "PAPERLESS_OCR_CALL", "detail": ""}
    assert not guard._is_baseline(hit)


def test_cli_strict_exit_code(guard):
    """CLI：当前工作树 strict 模式应通过（基线外零违规）。"""
    proc = subprocess.run(
        [sys.executable, str(GUARD), "--strict"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        cwd=str(REPO_ROOT),
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
def test_dynamic_import_bypass_reported(guard, tmp_path):
    """复盘 G-2：importlib.import_module / __import__ 动态加载引擎要报出；非引擎模块不报。"""
    f = tmp_path / "dyn.py"
    f.write_text(
        "import importlib\n"
        "def run():\n"
        "    a = importlib.import_module(\"paddleocr\")\n"
        "    b = __import__(\"pytesseract\")\n"
        "    c = importlib.import_module(\"json\")\n"
        "    return a, b, c\n",
        encoding="utf-8",
    )
    hits = guard.scan_file(f, "services/dyn.py")
    dyn = [h for h in hits if h["rule"] == "DYNAMIC_OCR_IMPORT"]
    # 两处引擎模块命中，第三处 json 是合法对照
    assert len(dyn) == 2, hits
    assert all(h["detail"] for h in dyn)


def test_dynamic_import_whitelist_file_not_reported(guard, tmp_path):
    """白名单文件（统一路由）内的动态加载不报——它本就是引擎归属地。"""
    f = tmp_path / "unified_ocr_service.py"
    f.write_text(
        "import importlib\ndef f():\n    return importlib.import_module(\"paddleocr\")\n",
        encoding="utf-8",
    )
    assert guard.scan_file(f, "services/unified_ocr_service.py") == []


def test_getattr_paperless_bypass_reported(guard, tmp_path):
    """复盘 G-2：getattr(svc, "get_paperless_ocr") 取方法名同样要报出。"""
    f = tmp_path / "ga.py"
    f.write_text(
        "async def h(svc):\n    return await getattr(svc, \"get_paperless_ocr\")(1)\n",
        encoding="utf-8",
    )
    assert any(h["rule"] == "PAPERLESS_OCR_CALL" for h in guard.scan_file(f, "services/ga.py"))


def test_getattr_other_method_not_reported(guard, tmp_path):
    """getattr 取别的方法名不误报（判据只认 get_paperless_ocr 字面量）。"""
    f = tmp_path / "ga2.py"
    f.write_text(
        "async def h(svc):\n    return await getattr(svc, \"get_text\")(1)\n",
        encoding="utf-8",
    )
    assert guard.scan_file(f, "services/ga2.py") == []