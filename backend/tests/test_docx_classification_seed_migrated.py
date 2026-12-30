"""种子清单里的每个底稿编码都要有迁移把归类行写进库（spec page-4xx-and-open-without-write R1.7）。

`scripts/seed/seed_docx_document_classification.py` 只能手工跑；后来追加进 ``DOCX_DOCS`` 的编码在已有库里从没补上，
真实项目上 20 个编码 ``/api/wp-classifications`` 404（B60C 退到 Excel 编辑器、M1A 不走专属组件）。
迁移在启动时对每个库自动执行，所以清单里的编码必须出现在某个迁移的 ``workpaper_sheet_classification`` 插入里。
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
SEED = BACKEND / "scripts" / "seed" / "seed_docx_document_classification.py"
MIGRATIONS = BACKEND / "migrations"


def _seed_codes() -> list[str]:
    tree = ast.parse(SEED.read_text("utf-8"))
    for node in tree.body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "DOCX_DOCS":
            return [d["wp_code"] for d in ast.literal_eval(node.value)]
    raise AssertionError("种子脚本里找不到 DOCX_DOCS")


def _migrated_codes() -> set[str]:
    codes: set[str] = set()
    for path in sorted(MIGRATIONS.glob("V*.sql")):
        text = path.read_text("utf-8")
        if not re.search(r"INSERT\s+INTO\s+workpaper_sheet_classification", text, re.I):
            continue
        codes.update(re.findall(r"\(\s*'([^']+)'\s*,\s*'[^']*'\s*,\s*'[^']*'\s*\)", text))
    return codes


def test_every_seed_code_has_a_migration() -> None:
    seed = _seed_codes()
    assert len(seed) >= 32, "种子清单读少了（AST 解析口径变了？）"
    missing = [code for code in seed if code not in _migrated_codes()]
    assert missing == [], f"这些编码只在手工种子里、没有迁移，已有库里不会补上：{missing}"


def test_known_404_codes_are_covered() -> None:
    """真实项目巡检实测 404 的 20 个编码（2026-12-30）。"""
    observed = {
        "B1-3", "B1-4", "B1-7", "B5附件", "B60-2-1", "B60-2-2", "B60-2-3", "B60-3",
        "B60A", "B60B", "B60C", "B60D", "K14", "K15", "K16", "K17", "K18", "M1A", "S12A", "S33-REV",
    }
    assert observed <= _migrated_codes()
