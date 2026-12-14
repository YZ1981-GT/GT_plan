#!/usr/bin/env python3
"""
check_ocr_single_source.py — OCR 单一真源 CI 守卫（spec ocr-unified-source-closure 任务 5）

强制两条纪律（需求 6.1 / 6.5 / 4.1）：

  A. OCR 引擎只经统一路由 ``app.services.unified_ocr_service``：
     禁止 ``from paddleocr import`` / ``import pytesseract`` / ``PaddleOCR(``
     直连，也禁止 ``importlib.import_module("paddleocr")`` / ``__import__("pytesseract")``
     动态加载（复盘 G-2）。白名单：``app/services/unified_ocr_service.py``（唯一引擎封装）。

  B. ``get_paperless_ocr(`` 不得新增调用点（Paperless 降级为归档/检索，
     禁作识别来源；需求 4）。``getattr(svc, "get_paperless_ocr")`` 同样报出（复盘 G-2）。
     白名单：``app/services/attachment_service.py``（定义处，全文检索链保留）。
     存量消费方已全部收口（任务 4/6），基线债务清零。

基线债务已全部清零（ocr_service_v2 paddleocr 直连 ×2 → 任务 4；ocr_fields_service /
confirmation_reply_ocr 的 get_paperless_ocr → 任务 6）。BASELINE_DEBT 保持空集：
任何新增违规（含恢复旧行）strict 模式直接报出。

零依赖（仅 stdlib，含 ast）。显式 UTF-8 读写。

Usage:
    python check_ocr_single_source.py            # 报告模式（退出码恒 0）
    python check_ocr_single_source.py --strict   # 严格模式（基线外违规退出码 1）
    python check_ocr_single_source.py --selftest # 自检：注入临时违规文件须报出
"""
from __future__ import annotations

import argparse
import ast
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent.parent.parent  # GT_plan/
APP_ROOT = PROJECT_ROOT / "backend" / "app"

#: 规则 A 白名单：唯一允许直连 OCR 引擎的文件（相对 backend/app）
PADDLE_WHITELIST = {"services/unified_ocr_service.py"}

#: 规则 B 白名单：get_paperless_ocr 允许出现（定义处 + 消费方基线债务）
PAPERLESS_CALL_WHITELIST = {
    "services/attachment_service.py",  # 定义处
}

#: 基线债务（文件:行 精确匹配，strict 模式豁免；修复后必须删除对应行）
#: 已全部清零：ocr_service_v2 两条 paddleocr 直连（任务 4）、ocr_fields_service /
#: confirmation_reply_ocr 两条 get_paperless_ocr（任务 6）均已收口。新增债务须走 spec。
BASELINE_DEBT: set = set()


def _is_paddle_import(node: ast.AST) -> bool:
    """from paddleocr import ... / import paddleocr / import pytesseract"""
    if isinstance(node, ast.ImportFrom):
        return (node.module or "").split(".")[0] in ("paddleocr", "pytesseract")
    if isinstance(node, ast.Import):
        return any(a.name.split(".")[0] in ("paddleocr", "pytesseract") for a in node.names)
    return False


def _is_paddle_call(node: ast.Call) -> bool:
    """PaddleOCR(...) 构造调用"""
    fn = node.func
    if isinstance(fn, ast.Name):
        return fn.id == "PaddleOCR"
    if isinstance(fn, ast.Attribute):
        return fn.attr == "PaddleOCR"
    return False


def _is_paperless_ocr_call(node: ast.AST) -> bool:
    """get_paperless_ocr(...) 调用（含 self./AttachmentService(db). 前缀形态）"""
    if not isinstance(node, ast.Call):
        return False
    fn = node.func
    if isinstance(fn, ast.Attribute):
        return fn.attr == "get_paperless_ocr"
    # 复盘 G-2：getattr(svc, "get_paperless_ocr") / getattr(svc, "get_paperless_ocr")() 绕过属性调用形态
    if isinstance(fn, ast.Name) and fn.id == "getattr" and len(node.args) >= 2:
        second = node.args[1]
        return isinstance(second, ast.Constant) and second.value == "get_paperless_ocr"
    return False


_PADDLE_MODULE_NAMES = ("paddleocr", "pytesseract")
#: 动态加载 API（复盘 G-2）：这些调用的字符串实参里出现引擎模块名即视为直连分叉
_DYNAMIC_IMPORT_FUNCS = frozenset({
    "import_module", "__import__", "load_module", "find_spec",
})


def _is_dynamic_paddle_import(node: ast.AST) -> bool:
    """importlib.import_module("paddleocr") / __import__("pytesseract") 等动态绕过。

    只看字符串字面量实参；f-string / 变量拼接不在此列（AST 层拿不到值，属已知残余绕过面）。
    """
    if not isinstance(node, ast.Call):
        return False
    fn = node.func
    attr = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else None)
    if attr not in _DYNAMIC_IMPORT_FUNCS:
        return False
    args = list(node.args) + [kw.value for kw in node.keywords]
    return any(
        isinstance(a, ast.Constant) and isinstance(a.value, str)
        and a.value.split(".")[0] in _PADDLE_MODULE_NAMES
        for a in args
    )


def scan_file(filepath: Path, rel: str) -> list[dict]:
    """扫描单文件，返回违规命中（含行号/规则/摘要）。"""
    hits: list[dict] = []
    try:
        source = filepath.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return hits
    try:
        tree = ast.parse(source, filename=str(filepath))
    except SyntaxError as exc:
        hits.append({"line": exc.lineno or 0, "rule": "SYNTAX_ERROR", "detail": str(exc.msg)})
        return hits

    in_whitelist_a = rel in PADDLE_WHITELIST
    for node in ast.walk(tree):
        if not in_whitelist_a:
            if _is_paddle_import(node):
                hits.append({"line": node.lineno, "rule": "DIRECT_OCR_IMPORT",
                             "detail": "paddleocr/pytesseract 直连 import"})
            elif _is_dynamic_paddle_import(node):
                hits.append({"line": node.lineno, "rule": "DYNAMIC_OCR_IMPORT",
                             "detail": "importlib/__import__ 动态加载 OCR 引擎"})
            elif isinstance(node, ast.Call) and _is_paddle_call(node):
                hits.append({"line": node.lineno, "rule": "DIRECT_OCR_CALL",
                             "detail": "PaddleOCR(...) 直连构造"})
        if _is_paperless_ocr_call(node) and rel not in PAPERLESS_CALL_WHITELIST:
            hits.append({"line": node.lineno, "rule": "PAPERLESS_OCR_CALL",
                         "detail": "get_paperless_ocr 新增调用点"})
    return hits


def scan_app(root: Path = APP_ROOT) -> tuple[list[dict], int]:
    violations: list[dict] = []
    files_scanned = 0
    for fpath in sorted(root.rglob("*.py")):
        if "__pycache__" in fpath.parts:
            continue
        files_scanned += 1
        rel = fpath.relative_to(root).as_posix()
        for h in scan_file(fpath, rel):
            violations.append({"file": rel, **h})
    return violations, files_scanned


def _is_baseline(v: dict) -> bool:
    return (v["file"], v["line"]) in BASELINE_DEBT


def report(violations: list[dict], files_scanned: int, strict: bool) -> int:
    new_hits = [v for v in violations if not _is_baseline(v)]
    debt_hits = [v for v in violations if _is_baseline(v)]
    print(f"  Files scanned: {files_scanned}")
    print(f"  Baseline debt hits (exempted): {len(debt_hits)}")
    print(f"  NEW violations: {len(new_hits)}")
    if debt_hits:
        print("\n  [DEBT] 基线内已知存量（修复后请从 BASELINE_DEBT 删除对应行）：")
        for v in debt_hits:
            print(f"    - {v['file']}:{v['line']} [{v['rule']}] {v['detail']}")
    if new_hits:
        print("\n  [VIOLATION] 检测到 OCR 单一真源新增违规：")
        for v in new_hits:
            print(f"    - {v['file']}:{v['line']} [{v['rule']}] {v['detail']}")
        print("\n  修复：OCR 一律走 app.services.unified_ocr_service.UnifiedOCRService；")
        print("  识别内容一律走 attachment_content_extractor 提取管线，不得取 Paperless OCR 结果。")
        if strict:
            print(f"\n[FAIL] {len(new_hits)} 个新增违规。")
            return 1
    else:
        print("\n[OK] 无基线外 OCR 分叉。")
    return 0


def selftest() -> int:
    """守卫自检：在临时目录造违规文件树，注入三类违规 + 一条合法对照，断言全部报出。"""
    with tempfile.TemporaryDirectory(prefix="gt_ocr_guard_") as tmp:
        root = Path(tmp)
        bad = root / "services" / "bad_fork.py"
        bad.parent.mkdir(parents=True)
        bad.write_text(
            "from paddleocr import PaddleOCR\n"
            "import pytesseract\n"
            "def run():\n"
            "    ocr = PaddleOCR(use_angle_cls=True)\n"
            "    return pytesseract.image_to_string('x')\n",
            encoding="utf-8",
        )
        bad2 = root / "services" / "bad_paperless.py"
        bad2.write_text(
            "class Svc:\n"
            "    async def get(self, svc):\n"
            "        return await svc.get_paperless_ocr(1)\n"
            "    async def via_getattr(self, svc):\n"
            "        # 复盘 G-2：getattr 动态取方法名同样要报出\n"
            "        return await getattr(svc, \"get_paperless_ocr\")(1)\n",
            encoding="utf-8",
        )
        bad3 = root / "services" / "bad_dynamic.py"
        bad3.write_text(
            "import importlib\n"
            "def run():\n"
            "    mod = importlib.import_module(\"paddleocr\")\n"
            "    other = __import__(\"pytesseract\")\n"
            "    # 合法对照：动态加载非引擎模块不得报出\n"
            "    safe = importlib.import_module(\"json\")\n"
            "    return mod, other, safe\n",
            encoding="utf-8",
        )
        ok = root / "services" / "unified_ocr_service.py"
        ok.write_text(
            "from paddleocr import PaddleOCR  # 白名单文件内合法\n"
            "x = PaddleOCR(lang='ch')\n",
            encoding="utf-8",
        )
        violations: list[dict] = []
        for fpath in sorted(root.rglob("*.py")):
            rel = fpath.relative_to(root).as_posix()
            for h in scan_file(fpath, rel):
                violations.append({"file": rel, **h})
        rules = {(v["file"], v["rule"]) for v in violations}
        expected = {
            ("services/bad_fork.py", "DIRECT_OCR_IMPORT"),
            ("services/bad_fork.py", "DIRECT_OCR_CALL"),
            ("services/bad_paperless.py", "PAPERLESS_OCR_CALL"),
            ("services/bad_dynamic.py", "DYNAMIC_OCR_IMPORT"),
        }
        missing = expected - rules
        extra = rules - expected
        if missing or extra:
            print(f"[FAIL] 自检未通过：漏报 {sorted(missing)}，误报 {sorted(extra)}")
            return 1
        # 动态 import 只该报 2 处（paddleocr / pytesseract），json 那行是合法对照
        dyn = [v for v in violations if v["file"] == "services/bad_dynamic.py"]
        if len(dyn) != 2:
            print(f"[FAIL] 动态 import 命中 {len(dyn)} 处，应为 2 处（合法对照不得报出）")
            return 1
        print("[OK] 自检通过：五类违规全部报出（含动态 import 与 getattr 绕过），白名单/合法对照零误报。")
        return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="OCR 单一真源守卫")
    parser.add_argument("--strict", action="store_true", help="基线外违规退出码 1")
    parser.add_argument("--selftest", action="store_true", help="守卫自检（注入违规须报出）")
    args = parser.parse_args()

    if args.selftest:
        return selftest()

    print("[OCR Single Source] 扫描 backend/app 是否绕过统一 OCR 路由 / 取 Paperless OCR ...")
    violations, files_scanned = scan_app()
    return report(violations, files_scanned, args.strict)


if __name__ == "__main__":
    sys.exit(main())