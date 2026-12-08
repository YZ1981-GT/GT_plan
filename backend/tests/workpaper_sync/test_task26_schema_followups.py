"""Task 26 真库采集的 schema 拼装（`task26_schema_followups`）不漏迁移。

宿主原先只执行 V151，ORM 后续加的列（V265 `export_surface_class` 等）在临时 schema 里不存在，
S1~S20 全部采集失败。本守卫现算「V151 之后提到这批同步表的迁移」，必须全部被执行或写明为何跳过。
"""
from __future__ import annotations

from pathlib import Path

from tests.workpaper_sync import task26_schema_followups as F

V151 = Path(__file__).resolve().parents[2] / "migrations" / "V151__workpaper_sync_content_application_bundle_scope.sql"


def test_every_later_migration_touching_sync_tables_is_applied_or_explained():
    touched = F.later_versions_touching(V151)
    assert touched, "分母为空：扫描器失效"
    declared = set(F.FOLLOWUP_VERSIONS) | set(F.SKIPPED_VERSIONS)
    assert set(touched) == declared, (
        f"现算 {touched}；登记 {sorted(declared)}。新迁移改了同步表 ⇒ 加进 FOLLOWUP_VERSIONS，"
        "不能执行的写进 SKIPPED_VERSIONS 并写明原因"
    )
    assert not set(F.FOLLOWUP_VERSIONS) & set(F.SKIPPED_VERSIONS)
    assert all(reason.strip() for reason in F.SKIPPED_VERSIONS.values())


def test_forward_statements_include_followup_columns_and_drop_absent_tables():
    stmts = F.forward_statements(V151)
    text = "\n".join(stmts)
    for column in ("export_surface_class", "deferred_leave_at", "schema_anomaly", "abandon_reason"):
        assert column in text, column
    assert "export_tasks" not in text and "word_export_task_versions" not in text
    assert "public.working_paper_content_application" not in text, "V159 写死 public.，不应混进来"
