"""子底稿数据归一 ``merge_sub`` 的真实 PostgreSQL 集成测试（spec trim-review-followup-closure R4.3 / R4.4）。

在同一 PG 服务器上的一次性库里自造数据（``CREATE DATABASE`` → 先建枚举再全量 ORM 建表 → 补建没有 ORM 模型的
``checklist_responses`` 与 ORM 不建的抽凭登记部分唯一索引 → 跑 → ``DROP DATABASE … WITH (FORCE)``），
不读写共享库 audit_platform 的业务表。判定规则的纯函数单测见 ``test_wp_sub_merge.py``。
"""
from __future__ import annotations

import json
import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

import pytest
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.core.config import settings
from app.services.wp_sub_merge import merge_sub
from tests._pg_url import require_pg_enabled

pytestmark = pytest.mark.pg_only

#: 与共享库现行结构一致（information_schema 现扫：item_id varchar(64)、conclusion text、content_version）
_CHECKLIST_DDL = (
    """
    CREATE TABLE checklist_responses (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        project_id UUID NOT NULL REFERENCES projects(id),
        wp_id UUID NOT NULL REFERENCES working_paper(id),
        item_id VARCHAR(64) NOT NULL,
        conclusion TEXT,
        remark TEXT,
        wp_ref VARCHAR(100),
        updated_by UUID REFERENCES users(id),
        created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
        content_version INTEGER NOT NULL DEFAULT 1,
        UNIQUE (wp_id, item_id)
    )
    """,
    "CREATE INDEX idx_checklist_resp_wp ON checklist_responses(wp_id)",
    # 生产库的同批次同凭证防重索引（迁移建、ORM 不建）：改挂主底稿时若撞号会在这里报错
    "CREATE UNIQUE INDEX uq_sampled_vouchers_batch ON sampled_vouchers (project_id, year, voucher_no, "
    "COALESCE(voucher_date, '1900-01-01'::date), COALESCE(company_code, ''::character varying), "
    "COALESCE(voucher_type, ''::character varying), working_paper_id, batch_id) WHERE (is_deleted = false)",
)

OVERRIDES = {"D2": "d2-accounts-receivable", "D2-6": "d2-accounts-receivable"}


@asynccontextmanager
async def _throwaway():
    """同一 PG 服务器上的一次性库（照 test_deliverable_version_file_integrity_pg.py::_throwaway）。

    PG 上不能只建部分表：projects 有外键指向 accounting_standards 等表，必须全量建表。
    """
    import importlib
    import pkgutil

    import app.models as models_pkg
    from app.models.base import Base

    for info in pkgutil.walk_packages(models_pkg.__path__, "app.models."):
        try:
            importlib.import_module(info.name)
        except Exception:  # noqa: BLE001 —— 个别模型模块导入失败不影响本用例所需表
            pass
    head = str(settings.DATABASE_URL).rsplit("/", 1)[0]
    tmp = f"gt_wsm_{uuid.uuid4().hex[:10]}"
    admin = create_async_engine(head + "/postgres", poolclass=NullPool, isolation_level="AUTOCOMMIT")
    try:
        async with admin.connect() as c:
            await c.exec_driver_sql(f'CREATE DATABASE "{tmp}"')
    except Exception as exc:  # noqa: BLE001
        await admin.dispose()
        if require_pg_enabled(os.getenv("GT_REQUIRE_PG")):
            raise
        pytest.skip(f"PG 不可用：{exc}")
    eng = create_async_engine(head + "/" + tmp, poolclass=NullPool)
    try:
        async with eng.begin() as conn:
            try:
                await conn.exec_driver_sql("CREATE EXTENSION IF NOT EXISTS vector")
            except Exception:  # noqa: BLE001
                pass
        async with eng.begin() as conn:
            enums = {
                col.type.name: col.type
                for table in Base.metadata.sorted_tables for col in table.columns
                if isinstance(col.type, sa.Enum) and col.type.name
            }
            for enum in enums.values():
                await conn.run_sync(lambda sc, e=enum: e.create(sc, checkfirst=True))
            await conn.run_sync(Base.metadata.create_all)
            for ddl in _CHECKLIST_DDL:
                await conn.exec_driver_sql(ddl)
        yield async_sessionmaker(eng, class_=AsyncSession, expire_on_commit=False)
    finally:
        await eng.dispose()
        async with admin.connect() as c:
            await c.exec_driver_sql(f'DROP DATABASE IF EXISTS "{tmp}" WITH (FORCE)')
        await admin.dispose()


def _vrow(batch: str, vno: str, **extra) -> dict:
    """页面抽凭行：``_gt.vk`` 凭证键 + ``_gt.b`` 抽凭批次。"""
    return {"_gt": {"vk": json.dumps(["2025", "X", "2025-03-01", "记", vno], ensure_ascii=False), "b": batch},
            "voucherNo": vno, **extra}


class World:
    def __init__(self) -> None:
        self.uid = uuid.uuid4()
        self.pid = uuid.uuid4()
        self.host = uuid.uuid4()
        self.sub = uuid.uuid4()
        # 抽凭批次列是 UUID（SampledVoucher / SamplingRecord / WorkpaperExtractionLog.batch_id）
        self.h1, self.s1, self.s2, self.z = (str(uuid.uuid4()) for _ in range(4))
        self.host_rows = [_vrow(self.h1, "0006")]
        self.sub_rows = [_vrow(self.s1, "0087", line=1), _vrow(self.s1, "0087", line=2), _vrow(self.s2, "0101")]
        #: 子底稿条目（item_id → (remark, 是否有操作人)）与主底稿条目（item_id → remark）
        self.sub_items = {
            "D2-vc-post-rows": ("[]", True),                                   # a) 空值 → blank
            "D2-seed-meta": ('{"seeded": 1}', True),                           # b) 与主底稿相同 → same
            "D2-detail-rows": (json.dumps([{"rowId": "new"}]), False),         # c) 无操作人 → derived
            "D2-vc-methodology": ("按金额分层后随机抽取", True),                 # d) 主底稿没有 → copy
            "D2-vc-current-rows": (json.dumps(self.sub_rows, ensure_ascii=False), True),  # e) 抽凭行 → merge
            "D2-x-note": ("子底稿说明", True),                                  # f) 其余不同 → conflict
        }
        self.host_items = {
            "D2-seed-meta": '{"seeded": 1}',
            "D2-detail-rows": json.dumps([{"rowId": "old"}]),
            "D2-vc-current-rows": json.dumps(self.host_rows, ensure_ascii=False),
            "D2-x-note": "主底稿说明",
        }

    def key(self, wp: uuid.UUID, tail: str) -> str:
        return f"wp:{wp}:{tail}"


async def _seed(db: AsyncSession) -> World:
    from app.models.audit_platform_models import WorkpaperExtractionLog
    from app.models.base import ProjectStatus, ProjectType, UserRole
    from app.models.core import Project, User
    from app.models.formula_value_models import FormulaValueProvenance
    from app.models.workpaper_models import (
        SampledVoucher, SamplingRecord, WorkingPaper, WpIndex, WpSourceType,
    )
    from app.services.checklist_response_writer import ChecklistResponseWriter

    w = World()
    db.add(User(id=w.uid, username=f"wsm_{w.uid.hex[:8]}", email=f"wsm_{w.uid.hex[:8]}@test.com",
                hashed_password="x", role=UserRole.admin))
    await db.flush()
    db.add(Project(id=w.pid, name="【测试】子底稿归一", client_name="【测试】客户",
                   project_type=ProjectType.annual, status=ProjectStatus.execution, created_by=w.uid))
    await db.flush()
    for wp_id, code, name in ((w.host, "D2", "应收账款"), (w.sub, "D2-6", "应收账款明细（D2-6至D2-13）")):
        idx = uuid.uuid4()
        db.add(WpIndex(id=idx, project_id=w.pid, wp_code=code, wp_name=name, audit_cycle="D"))
        await db.flush()
        db.add(WorkingPaper(id=wp_id, project_id=w.pid, wp_index_id=idx, file_path=f"{code}.xlsx",
                            source_type=WpSourceType.template, created_by=w.uid))
    await db.flush()

    host_writer = await ChecklistResponseWriter.for_workpaper(db, w.host, updated_by=w.uid)
    for item_id, remark in w.host_items.items():
        await host_writer.upsert(item_id, remark=remark)
    sub_writer = await ChecklistResponseWriter.for_workpaper(db, w.sub, updated_by=w.uid)
    for item_id, (remark, has_actor) in w.sub_items.items():
        await sub_writer.upsert(item_id, remark=remark, **({} if has_actor else {"updated_by": None}))

    for no, batch in (("0087", w.s1), ("0088", w.s1), ("0101", w.s2), ("0500", w.z)):
        # 同批次同凭证在生产库有唯一索引 ⇒ s1 的两条登记用两张凭证；z 批次不在任何抽凭行里
        db.add(SampledVoucher(id=uuid.uuid4(), project_id=w.pid, year=2025, voucher_no=no,
                              account_code="1122", working_paper_id=w.sub, batch_id=uuid.UUID(batch),
                              sampled_by=w.uid))
    db.add(SamplingRecord(id=uuid.uuid4(), project_id=w.pid, working_paper_id=w.sub, sampling_purpose="细节测试",
                          population_description="应收账款借方发生额", sample_size=2,
                          batch_id=uuid.UUID(w.s1), created_by=w.uid))
    db.add(WorkpaperExtractionLog(id=uuid.uuid4(), project_id=w.pid, workpaper_id=w.sub, user_id=w.uid,
                                  extraction_type="voucher_sampling", extraction_criteria={"accounts": ["1122"]},
                                  total_matched=10, filled_count=2, fill_mode="append",
                                  batch_id=uuid.UUID(w.s1)))
    for wp_id, tail in ((w.sub, "D2-x-note"), (w.sub, "D2-vc-current-rows:r1:amount"), (w.host, "D2-x-note")):
        db.add(FormulaValueProvenance(id=uuid.uuid4(), project_id=w.pid, year=2025, domain="wp",
                                      value_key=w.key(wp_id, tail), value=1, provenance={"source": "test"}))
    await db.flush()
    return w


async def _items(db: AsyncSession, wp: uuid.UUID) -> dict[str, tuple]:
    rows = (await db.execute(sa.text(
        "SELECT item_id, remark, conclusion, updated_by, content_version FROM checklist_responses "
        "WHERE wp_id = :wp ORDER BY item_id"), {"wp": wp})).all()
    return {r[0]: tuple(r[1:]) for r in rows}


async def _owners(db: AsyncSession, table: str, column: str) -> dict[str, list[str]]:
    """批次 → 所属底稿 id 列表（升序）。"""
    rows = (await db.execute(sa.text(
        f"SELECT batch_id::text, {column}::text FROM {table} ORDER BY 1, 2"))).all()  # noqa: S608
    out: dict[str, list[str]] = {}
    for batch, wp in rows:
        out.setdefault(batch, []).append(wp)
    return out


async def _provenance_keys(db: AsyncSession) -> list[str]:
    return list((await db.execute(sa.text(
        "SELECT value_key FROM formula_value_provenance ORDER BY value_key"))).scalars())


@pytest.fixture
def overrides(monkeypatch):
    monkeypatch.setattr("app.services.wp_code_override_loader.load_wp_code_overrides", lambda: dict(OVERRIDES))


@pytest.mark.asyncio
async def test_merge_sub_applies_rules(overrides):
    async with _throwaway() as factory:
        async with factory() as db:
            w = await _seed(db)
            await db.commit()

        async with factory() as db:
            host_before = await _items(db, w.host)
            report = await merge_sub(db, str(w.sub))
            await db.flush()
            assert report is not None and report.skipped is None
            assert (report.host_wp_id, report.host_code, report.sub_code) == (str(w.host), "D2", "D2-6")
            assert report.online_versions == 0

            moved = sorted([w.s1, w.s2])
            assert report.items == [
                {"item_id": "D2-detail-rows", "action": "derived"},
                {"item_id": "D2-seed-meta", "action": "same"},
                {"item_id": "D2-vc-current-rows", "action": "merge", "batches": moved},
                {"item_id": "D2-vc-methodology", "action": "copy"},
                {"item_id": "D2-vc-post-rows", "action": "blank"},
                {"item_id": "D2-x-note", "action": "conflict"},
            ]
            assert report.moved_batches == moved
            # 子底稿名下的抽凭三表全部改挂（含不在任何抽凭行里的 z 批次：一键抽凭与台账只认主底稿）
            assert report.moved_rows == {"sampled_vouchers": 4, "sampling_records": 1, "workpaper_extraction_log": 1}
            assert report.kept_rows == {}
            assert report.provenance_deleted == 2

            # 子底稿条目全部删除；主底稿：复制 1 条、抽凭行并入，其余以主底稿为准
            assert await _items(db, w.sub) == {}
            host = await _items(db, w.host)
            assert sorted(host) == ["D2-detail-rows", "D2-seed-meta", "D2-vc-current-rows", "D2-vc-methodology",
                                    "D2-x-note"]
            assert host["D2-vc-methodology"][0] == w.sub_items["D2-vc-methodology"][0]
            # 复制 / 合并保留编制人，不记成系统写入（updated_by 为空会被下次归一当成派生条目）
            assert host["D2-vc-methodology"][2] == w.uid
            assert host["D2-vc-current-rows"][2] == w.uid
            for unchanged in ("D2-detail-rows", "D2-x-note", "D2-seed-meta"):
                assert host[unchanged] == host_before[unchanged], unchanged
            rows = json.loads(host["D2-vc-current-rows"][0])
            assert rows == w.host_rows + w.sub_rows  # h1 在前，s1 两行（同凭证两条分录）+ s2 一行接在后面
            assert [r["_gt"]["b"] for r in rows] == [w.h1, w.s1, w.s1, w.s2]

            # 抽凭登记 / 抽样记录 / 抽凭日志：全部改挂主底稿
            assert await _owners(db, "sampled_vouchers", "working_paper_id") == {
                w.s1: [str(w.host)] * 2, w.s2: [str(w.host)], w.z: [str(w.host)]}
            assert await _owners(db, "sampling_records", "working_paper_id") == {w.s1: [str(w.host)]}
            assert await _owners(db, "workpaper_extraction_log", "workpaper_id") == {w.s1: [str(w.host)]}

            # 子底稿值来源删除，主底稿的留着
            assert await _provenance_keys(db) == [w.key(w.host, "D2-x-note")]

            # 备份：子底稿条目 6 + 合并前主底稿条目 1 + 抽凭三表 3/1/1 + 子底稿值来源 2
            kinds: dict[str, int] = {}
            for entry in report.backup:
                kinds[entry["kind"]] = kinds.get(entry["kind"], 0) + 1
            assert kinds == {"checklist_sub": 6, "checklist_host_before": 1, "sampling_row": 6, "provenance_sub": 2}
            sampling = [e for e in report.backup if e["kind"] == "sampling_row"]
            assert sorted(e["table"] for e in sampling) == sorted(
                ["sampled_vouchers"] * 4 + ["sampling_records", "workpaper_extraction_log"])
            for e in sampling:  # 备份的是改挂前的行
                assert str(e["row"].get("working_paper_id") or e["row"].get("workpaper_id")) == str(w.sub)
            assert sorted(e["row"]["value_key"] for e in report.backup if e["kind"] == "provenance_sub") == sorted(
                [w.key(w.sub, "D2-x-note"), w.key(w.sub, "D2-vc-current-rows:r1:amount")])
            sub_backup = {e["item_id"]: e for e in report.backup if e["kind"] == "checklist_sub"}
            assert {k: v["remark"] for k, v in sub_backup.items()} == {k: v[0] for k, v in w.sub_items.items()}
            assert sub_backup["D2-detail-rows"]["updated_by"] is None
            assert sub_backup["D2-x-note"]["updated_by"] == str(w.uid)
            await db.rollback()


@pytest.mark.asyncio
async def test_host_edit_lock_skips(overrides):
    from app.models.editing_lock_models import EditingLock

    async with _throwaway() as factory:
        async with factory() as db:
            w = await _seed(db)
            now = datetime.now(timezone.utc)
            db.add(EditingLock(id=uuid.uuid4(), resource_type="workpaper", resource_id=str(w.host),
                               holder_id=w.uid, holder_name="编制人", acquired_at=now - timedelta(minutes=1),
                               heartbeat_at=now, released_at=None))
            await db.commit()

        async with factory() as db:
            sub_before, host_before = await _items(db, w.sub), await _items(db, w.host)
            owners_before = await _owners(db, "sampled_vouchers", "working_paper_id")
            report = await merge_sub(db, str(w.sub))
            await db.flush()
            assert report is not None and report.skipped and "D2" in report.skipped
            assert (report.items, report.backup, report.moved_batches, report.provenance_deleted) == ([], [], [], 0)
            assert await _items(db, w.sub) == sub_before and len(sub_before) == 6
            assert await _items(db, w.host) == host_before
            assert await _owners(db, "sampled_vouchers", "working_paper_id") == owners_before
            assert len(await _provenance_keys(db)) == 3
            await db.rollback()


@pytest.mark.asyncio
async def test_colliding_sampling_row_stays_on_sub(overrides):
    """主底稿已有同批次同凭证的登记 ⇒ 子底稿那条改挂会撞唯一索引：留在子底稿并报告，其余照常改挂、不整体失败。"""
    from app.models.workpaper_models import SampledVoucher

    async with _throwaway() as factory:
        async with factory() as db:
            w = await _seed(db)
            db.add(SampledVoucher(id=uuid.uuid4(), project_id=w.pid, year=2025, voucher_no="0101",
                                  account_code="1122", working_paper_id=w.host, batch_id=uuid.UUID(w.s2),
                                  sampled_by=w.uid))
            await db.commit()

        async with factory() as db:
            report = await merge_sub(db, str(w.sub))
            await db.flush()
            assert report.moved_rows["sampled_vouchers"] == 3
            assert report.kept_rows == {"sampled_vouchers": 1}
            owners = await _owners(db, "sampled_vouchers", "working_paper_id")
            assert owners[w.s2] == sorted([str(w.host), str(w.sub)])
            await db.rollback()


@pytest.mark.asyncio
async def test_not_a_sub_returns_none(overrides):
    async with _throwaway() as factory:
        async with factory() as db:
            w = await _seed(db)
            await db.commit()

        async with factory() as db:
            assert await merge_sub(db, str(w.host)) is None  # 主底稿自己不是子底稿
            assert await merge_sub(db, str(uuid.uuid4())) is None  # 底稿不存在
            assert len(await _items(db, w.sub)) == 6 and len(await _items(db, w.host)) == 4
            await db.rollback()


@pytest.mark.asyncio
async def test_per_sheet_bundle_sub_is_not_merged(overrides, monkeypatch):
    """整册组件（B60：页签各存一张底稿）的子底稿不并入主底稿；这里把 D2 组件临时登记为整册来验证跳过分支。"""
    import app.services.wp_account_host as host_mod

    monkeypatch.setattr(host_mod, "PER_SHEET_BUNDLES", frozenset({"d2-accounts-receivable"}))
    async with _throwaway() as factory:
        async with factory() as db:
            w = await _seed(db)
            await db.commit()

        async with factory() as db:
            assert await merge_sub(db, str(w.sub)) is None
            assert len(await _items(db, w.sub)) == 6 and len(await _items(db, w.host)) == 4
            await db.rollback()
