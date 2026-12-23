"""migration-runner-resilience spec / Sprint 2 / Task 2.5

SchemaDriftDetector 单元测试。

策略：
- 大部分逻辑（_diff_tables / _diff_columns / _normalize_type / _camel_to_snake）
  是纯函数，直接测
- 涉及 PG information_schema 的部分用 pg_only mark + 真 PG 跑（CI 可选）
"""

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from app.core.schema_drift_detector import (
    DriftItem,
    SchemaDriftDetector,
    db_compare_type,
    run_drift_check_with_timeout,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
async def sqlite_engine():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    yield engine
    await engine.dispose()


# ---------------------------------------------------------------------------
# 纯函数测试
# ---------------------------------------------------------------------------

class TestNormalizeType:
    """_normalize_type：PG 别名归一。"""

    def test_varchar_with_length(self):
        assert SchemaDriftDetector._normalize_type("VARCHAR(100)") == "VARCHAR"

    def test_character_varying_alias(self):
        assert SchemaDriftDetector._normalize_type("CHARACTER VARYING") == "VARCHAR"

    def test_timestamp_with_tz(self):
        assert SchemaDriftDetector._normalize_type("TIMESTAMP WITH TIME ZONE") == "TIMESTAMPTZ"

    def test_int_aliases(self):
        assert SchemaDriftDetector._normalize_type("INT") == "INTEGER"
        assert SchemaDriftDetector._normalize_type("INT4") == "INTEGER"
        assert SchemaDriftDetector._normalize_type("INT8") == "BIGINT"

    def test_bool_alias(self):
        assert SchemaDriftDetector._normalize_type("BOOL") == "BOOLEAN"

    def test_empty_input(self):
        assert SchemaDriftDetector._normalize_type("") == ""


class TestCamelToSnake:
    def test_basic(self):
        assert SchemaDriftDetector._camel_to_snake("CamelCase") == "camel_case"

    def test_with_acronym(self):
        assert SchemaDriftDetector._camel_to_snake("APIResponse") == "api_response"

    def test_enum_suffix(self):
        assert SchemaDriftDetector._camel_to_snake("OpinionTypeEnum") == "opinion_type_enum"


class TestDiffTables:
    """_diff_tables：表级差异检测。"""

    def test_orm_extra_table(self, sqlite_engine):
        det = SchemaDriftDetector(sqlite_engine)
        orm = {"users": {}, "orders": {}}
        db = {"users": {}}
        items = det._diff_tables(orm, db)
        assert len(items) == 1
        assert items[0].drift_type == "orm_extra"
        assert items[0].table == "orders"
        assert items[0].column is None

    def test_db_extra_table(self, sqlite_engine):
        det = SchemaDriftDetector(sqlite_engine)
        orm = {"users": {}}
        db = {"users": {}, "legacy_t": {}}
        items = det._diff_tables(orm, db)
        assert len(items) == 1
        assert items[0].drift_type == "db_extra"
        assert items[0].table == "legacy_t"

    def test_no_diff(self, sqlite_engine):
        det = SchemaDriftDetector(sqlite_engine)
        orm = {"users": {}, "orders": {}}
        db = {"users": {}, "orders": {}}
        assert det._diff_tables(orm, db) == []


class TestDiffColumns:
    """_diff_columns：列级差异检测。"""

    def test_orm_extra_column(self, sqlite_engine):
        det = SchemaDriftDetector(sqlite_engine)
        orm = {"users": {"id": {"type": "INTEGER", "nullable": False},
                         "email": {"type": "VARCHAR", "nullable": False}}}
        db = {"users": {"id": {"type": "INTEGER", "nullable": False}}}
        items = det._diff_columns(orm, db)
        assert len(items) == 1
        assert items[0].drift_type == "orm_extra"
        assert items[0].table == "users"
        assert items[0].column == "email"

    def test_db_extra_column(self, sqlite_engine):
        det = SchemaDriftDetector(sqlite_engine)
        orm = {"users": {"id": {"type": "INTEGER", "nullable": False}}}
        db = {"users": {"id": {"type": "INTEGER", "nullable": False},
                        "deprecated_col": {"type": "TEXT", "nullable": True}}}
        items = det._diff_columns(orm, db)
        assert len(items) == 1
        assert items[0].drift_type == "db_extra"
        assert items[0].column == "deprecated_col"

    def test_type_mismatch(self, sqlite_engine):
        """真实类型不一致（如 INTEGER vs VARCHAR）应报 type_mismatch。

        注：TIMESTAMP↔TIMESTAMPTZ 被 _types_compatible 刻意视为兼容（消除假阳性），
        故此处用 INTEGER vs VARCHAR 这种真正不兼容的组合验证 mismatch 检出。
        """
        det = SchemaDriftDetector(sqlite_engine)
        orm = {"users": {"age": {"type": "INTEGER", "nullable": True}}}
        db = {"users": {"age": {"type": "VARCHAR", "nullable": True}}}
        items = det._diff_columns(orm, db)
        assert len(items) == 1
        assert items[0].drift_type == "type_mismatch"
        assert "INTEGER" in items[0].detail
        assert "VARCHAR" in items[0].detail

    def test_timestamp_tz_compatible_no_false_positive(self, sqlite_engine):
        """TIMESTAMP ↔ TIMESTAMPTZ 视为兼容（时区差异不影响存取），不报 mismatch。"""
        det = SchemaDriftDetector(sqlite_engine)
        orm = {"users": {"created_at": {"type": "TIMESTAMP", "nullable": True}}}
        db = {"users": {"created_at": {"type": "TIMESTAMPTZ", "nullable": True}}}
        items = det._diff_columns(orm, db)
        assert items == []

    def test_alias_normalized_no_false_positive(self, sqlite_engine):
        """VARCHAR(100) vs CHARACTER VARYING 应归一，不报 mismatch。"""
        det = SchemaDriftDetector(sqlite_engine)
        orm = {"users": {"name": {"type": "VARCHAR(100)", "nullable": True}}}
        db = {"users": {"name": {"type": "CHARACTER VARYING", "nullable": True}}}
        items = det._diff_columns(orm, db)
        assert items == []


class TestKnownAllowlist:
    """KNOWN_ALLOWLIST：系统/历史残留表不参与 drift。"""

    def test_allowlist_contains_system_tables(self):
        assert "schema_version" in SchemaDriftDetector.KNOWN_ALLOWLIST
        assert "schema_migration_failures" in SchemaDriftDetector.KNOWN_ALLOWLIST
        assert "schema_drift_log" in SchemaDriftDetector.KNOWN_ALLOWLIST
        assert "alembic_version" in SchemaDriftDetector.KNOWN_ALLOWLIST

    def test_v154_override_version_table_allowlisted_and_unmapped(self):
        """V154 版本台账：在 allowlist **且** 无 ORM 模型 —— 两条双向锁死。

        为什么两条一起断言而不是只断言 allowlist：

        单断言「在 allowlist」是**单向**的。将来有人给这张表补了 ORM 模型
        （合理动机：想用 ORM 查版本列表），allowlist 条目会留在原地，于是
        该表的**列级**漂移（ORM 加了列但迁移漏跑 → orm_extra）会被整表跳过
        —— allowlist 从「屏蔽已知噪音」退化成「掩盖真漂移」。这正是 memory
        里记的假绿第③源（守卫把错状态当基线锁死）。

        所以判据是：要么两者都成立（当前设计：裸 SQL + allowlist），
        要么两者都不成立（补了 ORM 模型就必须同时删 allowlist 条目）。

        表名不写字面量，从服务层的单一真源取 —— 避免两处各写一遍字面量后
        改一处漏一处（那样这条守卫会变成永真）。
        """
        from app.services.wp_template_override import OVERRIDE_VERSION_TABLE

        assert OVERRIDE_VERSION_TABLE in SchemaDriftDetector.KNOWN_ALLOWLIST, (
            f"{OVERRIDE_VERSION_TABLE} 不在 allowlist —— 启动会报 db_extra 漂移噪音。"
            "若已为它补 ORM 模型，请改本测试的另一半断言而不是删这一半"
        )

        # ORM 侧必须查不到它。用 detector 自己的 _import_all_models 保证
        # Base.metadata 完整（只 import app.models.__init__ 会漏 30+ 模块，
        # 那样这条断言会因 metadata 不完整而恒真 = 守卫缺陷）。
        SchemaDriftDetector._import_all_models()
        from app.models.base import Base

        mapped = {t.lower() for t in Base.metadata.tables.keys()}
        assert OVERRIDE_VERSION_TABLE not in mapped, (
            f"{OVERRIDE_VERSION_TABLE} 已被 ORM 映射，但仍留在 KNOWN_ALLOWLIST 里 —— "
            "整表被跳过后，它的列级漂移（如 ORM 加列而迁移漏跑）永远检测不到。"
            "请从 KNOWN_ALLOWLIST 删除该条目，并复核 V154 的三条触发器约束"
            "（不可变 / 禁删 / is_current 部分唯一索引）是否仍由 DB 承载"
        )

    def test_v155_oo_content_revision_table_allowlisted_and_unmapped(self):
        """V155 OO 内容修订号表：在 allowlist **且** 无 ORM 模型 —— 两条双向锁死。

        与上面 V154 那条同构（理由见其 docstring），本表的设计裁决理由不同：
        `revision` 的推进靠 `ON CONFLICT DO UPDATE SET revision = <表名>.revision + 1`
        在 DB 侧原子自增。映射进 ORM 后 `row.revision = x` 能绕过原子性，读-改-写竞态
        下两次改写会拿到同一个号 ⇒ doc_key 不轮转 ⇒ 退回「服务端已写盘、OO 仍显示空
        模板」那个缺陷。

        表名同样从服务层的单一真源取，不写字面量 —— 两处各写一遍字面量后改一处漏一处，
        这条守卫会退化成永真。
        """
        from app.services.onlyoffice_room_identity import OO_CONTENT_REVISION_TABLE

        assert OO_CONTENT_REVISION_TABLE in SchemaDriftDetector.KNOWN_ALLOWLIST, (
            f"{OO_CONTENT_REVISION_TABLE} 不在 allowlist —— 启动会报 db_extra 漂移噪音。"
            "若已为它补 ORM 模型，请改本测试的另一半断言而不是删这一半"
        )

        SchemaDriftDetector._import_all_models()
        from app.models.base import Base

        mapped = {t.lower() for t in Base.metadata.tables.keys()}
        assert OO_CONTENT_REVISION_TABLE not in mapped, (
            f"{OO_CONTENT_REVISION_TABLE} 已被 ORM 映射，但仍留在 KNOWN_ALLOWLIST 里 —— "
            "整表被跳过后，它的列级漂移（如 ORM 加列而迁移漏跑）永远检测不到。"
            "请从 KNOWN_ALLOWLIST 删除该条目，并复核 revision 自增是否仍由 DB 侧"
            "ON CONFLICT DO UPDATE 承载（而非 Python 侧读-改-写）"
        )

    def test_level_backfill_record_table_allowlisted_and_unmapped(self):
        """级别回填记录表（spec partner-manager-edit-permission 需求 4.5 / 4.9）：在 allowlist **且** 无 ORM 模型 —— 两条双向锁死。

        与上面 V154 / V155 两条同构（为什么两条一起断言，见 V154 那条的 docstring）。这张表只由级别回填迁移
        ``V<n>__partner_manager_edit_level_backfill.sql`` 建、配对回滚脚本 ``R<n>__…`` 读完即删，业务代码零读写；正向已执行、
        回滚脚本未执行期间它一直留在库里，不登记就是每次启动一条 INFO 级 db_extra。

        没有服务层常量可取：表名的单一真源是迁移脚本本身。按文件名后缀找到 V / R 两个脚本，用执行器的分句函数切句、去掉
        行注释后取 V 建的表与 R 删的表 —— 两者须是同一张、且 V 只建这一张；迁移里改了表名而 allowlist 没跟着改，本条打红。
        """
        import re
        from pathlib import Path

        from app.core.migration_runner import MigrationRunner

        migrations = Path(__file__).resolve().parents[1] / "migrations"
        forward = sorted(migrations.glob("V*__partner_manager_edit_level_backfill.sql"))
        rollback = sorted(migrations.glob("R*__rollback_partner_manager_edit_level_backfill.sql"))
        assert len(forward) == len(rollback) == 1, f"级别回填迁移应各恰有一个 V / R 脚本，实际 V={forward} R={rollback}"

        def tables(path: Path, verb: str) -> set[str]:
            found = set()
            for stmt in MigrationRunner._split_sql_statements(path.read_text(encoding="utf-8")):
                code = "\n".join(line.split("--", 1)[0] for line in stmt.splitlines()).strip()
                match = re.match(rf"{verb}\s+(\w+)", code, re.IGNORECASE)
                if match:
                    found.add(match.group(1).lower())
            return found

        created = tables(forward[0], r"CREATE\s+TABLE\s+IF\s+NOT\s+EXISTS")
        assert len(created) == 1, f"{forward[0].name} 应恰建一张表，实际 {created}"
        (table,) = created
        assert tables(rollback[0], r"DROP\s+TABLE\s+IF\s+EXISTS") == {table}, (
            f"{rollback[0].name} 删的表应与 {forward[0].name} 建的 {table} 是同一张")

        assert table in SchemaDriftDetector.KNOWN_ALLOWLIST, (
            f"{table} 不在 allowlist —— 正向迁移执行后、回滚脚本执行前，每次启动都会报 db_extra 漂移噪音。"
            "若已为它补 ORM 模型，请改本测试的另一半断言而不是删这一半"
        )

        SchemaDriftDetector._import_all_models()
        from app.models.base import Base

        mapped = {t.lower() for t in Base.metadata.tables.keys()}
        assert table not in mapped, (
            f"{table} 已被 ORM 映射，但仍留在 KNOWN_ALLOWLIST 里 —— 整表被跳过后，它的列级漂移永远检测不到。"
            "请从 KNOWN_ALLOWLIST 删除该条目"
        )

    def test_dropped_dead_tables_not_in_allowlist(self):
        """已删死表的豁免条目必须同步移除 —— 反向锁死（2026-12-23 死表盘点第二/三轮）。

        与上面三条「在 allowlist 且无 ORM」相反，这条断言的是**不在**：V295 删了
        ai_chat_mcp_call_log / ai_chat_mcp_token_revocations，V296 删了
        _note_ai_text_backup / _note_wrong_year_orphan_backup，_note_text_ch8_backup
        是表已不在库的死条目 —— 五个名字都不得再留在 KNOWN_ALLOWLIST。
        变异检验坐实：无此守卫时把条目加回去全绿（allowlist 只是屏蔽噪音的清单，
        没人断言它不膨胀）⇒ 死豁免会无声累积。
        """
        dropped = {
            "ai_chat_mcp_call_log",          # V295
            "ai_chat_mcp_token_revocations",  # V295
            "_note_ai_text_backup",           # V296
            "_note_wrong_year_orphan_backup",  # V296
            "_note_text_ch8_backup",           # 表已不在库，死条目
        }
        leaked = dropped & {t.lower() for t in SchemaDriftDetector.KNOWN_ALLOWLIST}
        assert not leaked, (
            f"已删死表仍留在 KNOWN_ALLOWLIST: {sorted(leaked)} —— "
            "删表/清死条目时必须同批移除豁免，否则豁免无声累积"
        )


class TestNonPgSkip:
    """非 PG 方言（SQLite 测试）退化为返回空。"""

    async def test_scan_returns_empty_on_sqlite(self, sqlite_engine):
        det = SchemaDriftDetector(sqlite_engine)
        items = await det.scan()
        assert items == []

    async def test_write_log_noop_on_sqlite(self, sqlite_engine):
        det = SchemaDriftDetector(sqlite_engine)
        # 不应抛异常
        await det.write_log([
            DriftItem(table="t1", column="c1", drift_type="orm_extra", detail="test")
        ])

    async def test_query_drift_returns_empty_on_sqlite(self, sqlite_engine):
        items = await SchemaDriftDetector.query_drift(sqlite_engine)
        assert items == []


class TestRunDriftCheckWithTimeout:
    """run_drift_check_with_timeout：超时和异常不阻塞启动，但必须留下 critical 的 scan_failure。

    过去这两种情况返回 []，启动与 /api/health 会把「扫描坏了」读成「没有漂移」
    （spec enterprise-embedding-rerank-closure R14.2）。
    """

    async def test_timeout_reports_scan_failure_without_raising(self, sqlite_engine):
        """真实超时（wait_for 取消慢扫描）：不抛异常，写入并返回一条超时的 scan_failure。"""
        async def slow_scan(self):
            await asyncio.sleep(2)
            return []

        with patch.object(SchemaDriftDetector, "scan", new=slow_scan), \
                patch.object(SchemaDriftDetector, "write_log", new=AsyncMock()) as write:
            items = await run_drift_check_with_timeout(sqlite_engine, timeout_seconds=0.1)
        assert [(item.table, item.column, item.drift_type) for item in items] == [
            ("(schema_scan)", None, "scan_failure"),
        ]
        assert "超时" in items[0].detail
        write.assert_awaited_once_with(items)
        assert count_critical(items) == 1

    async def test_exception_reports_scan_failure_without_leaking_text(self, sqlite_engine):
        """scan 抛异常：不阻塞启动；结果只带异常类型，不带异常正文（可能含连接串 / 凭证）。"""
        async def boom_scan(self):
            raise RuntimeError("postgresql://secret@host/hidden")

        with patch.object(SchemaDriftDetector, "scan", new=boom_scan), \
                patch.object(SchemaDriftDetector, "write_log", new=AsyncMock()) as write:
            items = await run_drift_check_with_timeout(sqlite_engine)
        assert [(item.table, item.column, item.drift_type) for item in items] == [
            ("(schema_scan)", None, "scan_failure"),
        ]
        assert "RuntimeError" in items[0].detail
        assert "secret@host" not in items[0].detail
        write.assert_awaited_once_with(items)
        assert count_critical(items) == 1

    async def test_write_failure_still_returns_scan_result_without_raising(self, sqlite_engine):
        """快照写库失败只记日志：扫描结果照常返回给启动日志，不能吞成 []，也不能让启动任务抛错。"""
        sample_items = [DriftItem(table="t1", column="c1", drift_type="orm_extra", detail="test")]

        async def good_scan(self):
            return sample_items

        with patch.object(SchemaDriftDetector, "scan", new=good_scan), \
                patch.object(SchemaDriftDetector, "write_log", new=AsyncMock(side_effect=RuntimeError("db down"))):
            items = await run_drift_check_with_timeout(sqlite_engine)
        assert items == sample_items

    async def test_normal_returns_items(self, sqlite_engine):
        """正常 scan + write_log 走通。"""
        sample_items = [
            DriftItem(table="t1", column="c1", drift_type="orm_extra", detail="test"),
        ]

        async def good_scan(self):
            return sample_items

        async def noop_write(self, items):
            pass

        with patch.object(SchemaDriftDetector, "scan", new=good_scan), \
             patch.object(SchemaDriftDetector, "write_log", new=noop_write):
            items = await run_drift_check_with_timeout(sqlite_engine)
            assert items == sample_items


# ---------------------------------------------------------------------------
# spec migration-integrity-and-enum-drift-closure（Requirement 3 / 4）
# ---------------------------------------------------------------------------

import ast  # noqa: E402
import typing  # noqa: E402
from pathlib import Path  # noqa: E402

from app.core.migration_drift_ledger import KNOWN_CHECKSUM_DRIFTS  # noqa: E402
from app.core.migration_runner import ChecksumDrift, MigrationRunner  # noqa: E402
from app.core.schema_drift_detector import CRITICAL_DRIFT_TYPES, DriftType, count_critical  # noqa: E402

_APP = Path(__file__).resolve().parents[1] / "app"


def _orm_table_names() -> frozenset[str]:
    SchemaDriftDetector._import_all_models()
    from app.models.base import Base

    return frozenset(Base.metadata.tables)


class TestSuppressionsOnlyTouchDbExtra:
    """三张过滤名单只描述「DB 有、ORM 无」的对象；ORM 表上的发现一律不得被它们吞掉。"""

    def test_orm_tables_are_never_suppressed(self, sqlite_engine):
        det = SchemaDriftDetector(sqlite_engine)
        orm = _orm_table_names()
        assert "notifications" in orm and det._is_external_tenant_table("notifications"), (
            "回归锚点：外部租户前缀 notification 命中 ORM 表 notifications（此前其漂移被静默吞掉）"
        )
        for drift_type in ("orm_extra", "type_mismatch", "enum_mismatch"):
            items = [DriftItem(t, "c", drift_type, "x") for t in sorted(orm)]
            assert det._apply_suppressions(items, orm) == items, drift_type
            # 列级 allowlist 描述的是「DB 多出、ORM 不映射」的列；其中有的后来被 ORM 映射了
            # （working_paper.content_revision），这些列上的 critical 发现同样不得被吞
            listed = [DriftItem(t, c, drift_type, "x") for t, c in sorted(det.KNOWN_COLUMN_ALLOWLIST)]
            assert det._apply_suppressions(listed, orm) == listed, drift_type
        # db_extra 出现在 ORM 表上（DB 多出的列）也不因外部租户前缀而被吞
        extra = [DriftItem("notifications", "legacy_col", "db_extra", "x")]
        assert det._apply_suppressions(extra, orm) == extra

    def test_db_extra_filters_still_apply(self, sqlite_engine):
        det = SchemaDriftDetector(sqlite_engine)
        orm = _orm_table_names()
        dropped = [
            DriftItem("qrtz_triggers", None, "db_extra", "metabase"),
            DriftItem("schema_version", None, "db_extra", "system"),
            DriftItem("working_paper", "content_revision", "db_extra", "raw sql column"),
        ]
        assert "qrtz_triggers" not in orm
        assert det._apply_suppressions(dropped, orm) == []


class TestChecksumDriftScan:
    async def test_only_unexplained_drift_is_reported(self, sqlite_engine):
        known = KNOWN_CHECKSUM_DRIFTS[0]
        live = [
            ChecksumDrift(known.version, f"V{known.version}__x.sql", known.stored, known.current),
            ChecksumDrift("999", "V999__edited.sql", "a" * 64, "b" * 64),
        ]
        with patch.object(MigrationRunner, "detect_checksum_drift", new=AsyncMock(return_value=live)):
            items = await SchemaDriftDetector(sqlite_engine)._diff_checksums()
        assert [(i.table, i.column, i.drift_type) for i in items] == [("V999", None, "checksum_drift")]
        assert "V999__edited.sql" in items[0].detail
        assert count_critical(items) == 1

    async def test_scan_failure_is_visible_not_silent(self, sqlite_engine):
        with patch.object(MigrationRunner, "detect_checksum_drift",
                          new=AsyncMock(side_effect=RuntimeError("duplicate version 171"))):
            items = await SchemaDriftDetector(sqlite_engine)._diff_checksums()
        assert [(i.table, i.drift_type) for i in items] == [("(checksum_scan)", "checksum_drift")]
        assert "duplicate version 171" in items[0].detail

    async def test_enum_scan_failure_is_visible_not_silent(self, sqlite_engine):
        # SQLite 没有 information_schema ⇒ 目录查询失败，必须报成一条可见的 critical 项而不是「无漂移」
        items = await SchemaDriftDetector(sqlite_engine)._diff_enums()
        assert [(i.table, i.drift_type) for i in items] == [("(enum_scan)", "enum_mismatch")]
        assert count_critical(items) == 1


def _string_constants(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}


def _referenced_names(path: Path) -> set[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
    names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom):
            names |= {a.name for a in n.names}
    return names


class TestCriticalTypesSingleSource:
    def test_critical_set(self):
        assert CRITICAL_DRIFT_TYPES == {"orm_extra", "enum_mismatch", "checksum_drift", "scan_failure"}
        assert CRITICAL_DRIFT_TYPES <= set(typing.get_args(DriftType))

    @pytest.mark.parametrize("rel", ["api/health.py", "core/startup_registry.py"])
    def test_consumers_use_the_single_source(self, rel):
        """AST 判定（注释 / docstring 不参与）：不再手写类型字面量，改用 count_critical。"""
        path = _APP / rel
        assert "count_critical" in _referenced_names(path)
        assert not (_string_constants(path) & set(typing.get_args(DriftType))), (
            f"{rel} 仍手写漂移类型字面量；critical 集合只允许引用 CRITICAL_DRIFT_TYPES / count_critical"
        )

    def test_main_startup_check_uses_the_single_source(self):
        """main.py 不再自带启动漂移自检（preexisting-test-failures-closure G11 已改为执行
        startup_registry）⇒ 不得重新出现手写的 critical 类型字面量。"""
        path = _APP / "main.py"
        assert not (_string_constants(path) & {"orm_extra", "enum_mismatch"})

    async def test_health_counts_checksum_drift_as_critical(self):
        from app.api.health import _query_schema_drift

        stored = [
            DriftItem("V128", None, "checksum_drift", "edited"),
            DriftItem("legacy_t", None, "db_extra", "info"),
        ]
        with patch.object(SchemaDriftDetector, "query_drift", new=AsyncMock(return_value=stored)):
            info = await _query_schema_drift()
        assert (info["count"], info["critical_count"]) == (2, 1)


class TestScanWiring:
    async def test_scan_wires_all_sources(self):
        """scan() 必须真的汇入五类来源，且 ORM 表（notifications）上的发现不被外部租户前缀吞掉。"""
        from types import SimpleNamespace

        det = SchemaDriftDetector(SimpleNamespace(dialect=SimpleNamespace(name="postgresql")))
        orm = {"notifications": {"id": {"type": "UUID", "nullable": False},
                                 "title": {"type": "VARCHAR", "nullable": True}}}
        db = {"notifications": {"id": {"type": "UUID", "nullable": False}},
              "qrtz_triggers": {"x": {"type": "TEXT", "nullable": True}}}
        enum_item = DriftItem("notifications", "kind", "enum_mismatch", "e")
        checksum_item = DriftItem("V999", None, "checksum_drift", "c")
        with patch.object(SchemaDriftDetector, "_collect_orm_tables", return_value=orm), \
             patch.object(SchemaDriftDetector, "_collect_db_tables", new=AsyncMock(return_value=db)), \
             patch.object(SchemaDriftDetector, "_diff_enums", new=AsyncMock(return_value=[enum_item])), \
             patch.object(SchemaDriftDetector, "_diff_checksums", new=AsyncMock(return_value=[checksum_item])):
            items = await det.scan()
        assert {(i.table, i.column, i.drift_type) for i in items} == {
            ("notifications", "title", "orm_extra"),
            ("notifications", "kind", "enum_mismatch"),
            ("V999", None, "checksum_drift"),
        }
        assert count_critical(items) == 3


# ── pgvector 的 information_schema 类型归一（spec enterprise-embedding-rerank-closure R14.1） ──


def test_public_pgvector_udt_is_compared_as_vector_not_user_defined(sqlite_engine):
    """pgvector 的 information_schema.data_type 固定是 USER-DEFINED；只 public.vector 能归一，未知 UDT 不得被隐藏。"""
    assert db_compare_type("USER-DEFINED", "public", "vector") == "VECTOR"
    assert db_compare_type("USER-DEFINED", "public", "halfvec") == "USER-DEFINED"
    assert db_compare_type("USER-DEFINED", "custom", "vector") == "USER-DEFINED"
    assert db_compare_type("USER-DEFINED", "public", "business_enum") == "USER-DEFINED"

    det = SchemaDriftDetector(sqlite_engine)
    orm = {"knowledge_index": {"embedding_vec": {"type": "VECTOR(1024)", "nullable": True}}}
    real_pgvector = {"knowledge_index": {"embedding_vec": {
        "type": db_compare_type("USER-DEFINED", "public", "vector"), "nullable": True,
    }}}
    assert det._diff_columns(orm, real_pgvector) == []

    unknown_udt = {"knowledge_index": {"embedding_vec": {
        "type": db_compare_type("USER-DEFINED", "public", "halfvec"), "nullable": True,
    }}}
    mismatch = det._diff_columns(orm, unknown_udt)
    assert len(mismatch) == 1 and mismatch[0].drift_type == "type_mismatch"


class _FakeColumnsEngine:
    """只够 ``_collect_db_tables`` 用的引擎替身：``begin()`` → ``execute()`` → ``fetchall()``。"""

    def __init__(self, rows):
        self._rows = rows
        self.sql: list[str] = []

    def begin(self):
        engine = self

        class _Conn:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *exc):
                return False

            async def execute(self, statement):
                engine.sql.append(str(statement))

                class _Result:
                    def fetchall(self_inner):
                        return list(engine._rows)

                return _Result()

        return _Conn()


async def test_collect_db_tables_routes_information_schema_rows_through_db_compare_type():
    """生产采集口必须经 db_compare_type：只测纯函数时，采集口照旧用 data_type 也会全绿。"""
    engine = _FakeColumnsEngine([
        ("knowledge_index", "embedding_vec", "USER-DEFINED", "public", "vector", "YES"),
        ("knowledge_index", "kind", "USER-DEFINED", "public", "business_enum", "NO"),
        ("knowledge_index", "title", "character varying", "pg_catalog", "varchar", "NO"),
    ])
    collected = await SchemaDriftDetector(engine)._collect_db_tables()
    assert collected == {"knowledge_index": {
        "embedding_vec": {"type": "VECTOR", "nullable": True},
        "kind": {"type": "USER-DEFINED", "nullable": False},
        "title": {"type": "CHARACTER VARYING", "nullable": False},
    }}
    assert "udt_schema" in engine.sql[0] and "udt_name" in engine.sql[0]


async def test_query_drift_read_failure_is_critical_not_empty():
    """PG 上读不出快照：返回 critical scan_failure（只带异常类型），health 不能因此报 healthy。"""
    class _BrokenPgEngine:
        class dialect:  # noqa: N801 - 模拟 AsyncEngine.dialect.name
            name = "postgresql"

        def begin(self):
            raise RuntimeError("postgresql://secret@host/hidden")

    items = await SchemaDriftDetector.query_drift(_BrokenPgEngine())
    assert [(i.table, i.column, i.drift_type) for i in items] == [
        ("(schema_drift_log)", None, "scan_failure"),
    ]
    assert "RuntimeError" in items[0].detail
    assert "secret@host" not in items[0].detail
    assert count_critical(items) == 1
