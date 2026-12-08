"""Task 26 真库采集的 schema：V151 + 之后改过这批同步表的迁移（伴生模块）。

宿主 `test_task26_oo_to_html_pg.py` 原先只在临时 schema 里执行 V151。ORM 之后又给这批表加了列
（V264 `schema_anomaly`、V265 `export_surface_class` 等、V276 作废三列、V280 `deferred_leave_at` …），
只跑 V151 时 ORM 一写就 `UndefinedColumnError`，S1~S20 全部采集失败。这里按版本号顺序补上之后的
迁移语句；只保留作用在同步表 / 桩表上的语句（V265 里 `export_tasks` / `word_export_task_versions`
等不在临时 schema 里的表跳过）。

宿主在行数门白名单上（无余量），所以拼装逻辑住这里，宿主只换一行调用。
"""
from __future__ import annotations

import re
from pathlib import Path

from app.core.migration_runner import MigrationRunner

#: V151 之后改动过这批同步表的迁移（按版本号；与 :func:`later_versions_touching` 现算对拍，不漏）
FOLLOWUP_VERSIONS: tuple[int, ...] = (152, 153, 165, 264, 265, 276, 280)
#: 刻意不执行的（版本 → 原因）
SKIPPED_VERSIONS: dict[int, str] = {
    159: "只为 create_all 先建表的引导路径补 V151 自带的约束；且写死 public. schema，临时 schema 里执行必失败",
}
#: 临时 schema 里不存在、语句须跳过的表
_ABSENT_TABLES: tuple[str, ...] = ("export_tasks", "word_export_task_versions", "custom_workbook_unit_authorities")


def _migration(directory: Path, version: int) -> Path:
    found = sorted(directory.glob(f"V{version}__*.sql"))
    if len(found) != 1:
        raise FileNotFoundError(f"V{version} 迁移文件应恰好一个，实际 {[p.name for p in found]}")
    return found[0]


def forward_statements(v151: Path) -> list[str]:
    """V151 全部语句 + 后续迁移里作用在同步表上的语句（顺序执行）。"""
    out = MigrationRunner._split_sql_statements(v151.read_text(encoding="utf-8"))
    for version in FOLLOWUP_VERSIONS:
        text = _migration(v151.parent, version).read_text(encoding="utf-8")
        for stmt in MigrationRunner._split_sql_statements(text):
            if any(re.search(rf"\b{t}\b", stmt) for t in _ABSENT_TABLES):
                continue
            out.append(stmt)
    return out


def sync_tables(v151: Path) -> set[str]:
    return set(re.findall(r"CREATE TABLE(?: IF NOT EXISTS)?\s+\"?(\w+)", v151.read_text(encoding="utf-8"), re.I))


def later_versions_touching(v151: Path) -> list[int]:
    """现算：V151 之后哪些迁移提到了 V151 建的表（与 FOLLOWUP_VERSIONS 对拍）。"""
    tables = sync_tables(v151)
    hits = []
    for path in v151.parent.glob("V*.sql"):
        version = int(re.match(r"V(\d+)", path.name).group(1))
        if version > 151 and any(re.search(rf"\b{t}\b", path.read_text(encoding="utf-8", errors="replace"))
                                 for t in tables):
            hits.append(version)
    return sorted(hits)
