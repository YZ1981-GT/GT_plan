"""附件顺带修复（spec attachment-evidence-policy-closure R8.1 / R8.2 / R8.3 / R8.4 / R8.6）。

- R8.1 ``_match_ocr_to_ledger``：年度取附件审计年度、缺省取项目年度，走 ``get_active_filter``；
  同项目多个年度各有 active 数据集时不报错、只匹配本年度（原先不分年度 ``scalar_one_or_none`` 报错被吞）。
- R8.2 Paperless 健康检查读 Settings；未配置地址或令牌时直接返回「未配置」，不发任何请求。
- R8.3 附件上传上限进 Settings（默认 50MB），底稿证据入口读同一项。
- R8.4 ORM ``attachments.storage_type`` 库默认值与真实库一致（local）。
- R8.6 治理「替换版本」端点下线（影响评估端点保留），覆盖台账与 native_authz 审计表同步删除。
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import tests.conftest  # noqa: F401  注册全部模型 + SQLite JSONB 兼容
from app.core.config import settings
from app.models.attachment_models import Attachment
from app.models.audit_platform_models import TbLedger
from app.models.base import Base
from app.models.core import Project
from app.models.dataset_models import DatasetStatus, LedgerDataset
from app.routers.attachments import _match_ocr_to_ledger, check_paperless_health

AMOUNT_TEXT = "银行回单\n交易日期：2025-03-15\n金额：1234.56\n"


# ── R8.1 账务匹配按年度取活跃数据集 ─────────────────────────────────────────────


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    tables = [Project.__table__, Attachment.__table__, LedgerDataset.__table__, TbLedger.__table__]
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=tables))
    async with async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)() as session:
        yield session
    await engine.dispose()


def _dataset(pid, year, status=DatasetStatus.active) -> LedgerDataset:
    return LedgerDataset(id=uuid.uuid4(), project_id=pid, year=year, status=status, source_type="import",
                         activated_at=datetime(2026, 1, 1))


def _ledger(pid, year, dataset_id, summary) -> TbLedger:
    return TbLedger(id=uuid.uuid4(), project_id=pid, year=year, company_code="001",
                    voucher_date=date(year, 3, 15), voucher_no="1", account_code="1002",
                    debit_amount=Decimal("1234.56"), summary=summary, dataset_id=dataset_id)


def _attachment(pid, audit_year) -> Attachment:
    return Attachment(id=uuid.uuid4(), project_id=pid, audit_year=audit_year, file_name="回单.pdf",
                      file_path="x/回单.pdf", file_type="pdf", file_size=1, storage_type="local")


async def _two_year_project(db: AsyncSession, *, project_year: int | None):
    """同一项目 2024 / 2025 各一个 active 数据集（另有 2025 的已替换数据集），三行同金额。"""
    pid = uuid.uuid4()
    db.add(Project(id=pid, name="两年度项目", client_name="客户", audit_year=project_year))
    ds24, ds25, ds25_old = _dataset(pid, 2024), _dataset(pid, 2025), _dataset(pid, 2025, DatasetStatus.superseded)
    db.add_all([ds24, ds25, ds25_old])
    db.add_all([
        _ledger(pid, 2024, ds24.id, "2024 年凭证"),
        _ledger(pid, 2025, ds25.id, "2025 年凭证"),
        _ledger(pid, 2025, ds25_old.id, "2025 年旧数据集凭证"),
    ])
    await db.flush()
    return pid


@pytest.mark.asyncio
async def test_two_active_years_match_only_attachment_year(db):
    pid = await _two_year_project(db, project_year=2024)
    att = _attachment(pid, 2025)
    db.add(att)
    await db.flush()
    matches = await _match_ocr_to_ledger(db, pid, AMOUNT_TEXT, att.id)
    assert [m["summary"] for m in matches] == ["2025 年凭证"]
    assert matches[0]["match_amount"] == 1234.56


@pytest.mark.asyncio
async def test_attachment_without_year_falls_back_to_project_year(db):
    pid = await _two_year_project(db, project_year=2024)
    att = _attachment(pid, None)
    db.add(att)
    await db.flush()
    matches = await _match_ocr_to_ledger(db, pid, AMOUNT_TEXT, att.id)
    assert [m["summary"] for m in matches] == ["2024 年凭证"]


@pytest.mark.asyncio
async def test_no_year_anywhere_returns_empty(db):
    pid = await _two_year_project(db, project_year=None)
    att = _attachment(pid, None)
    db.add(att)
    await db.flush()
    assert await _match_ocr_to_ledger(db, pid, AMOUNT_TEXT, att.id) == []


# ── R8.2 Paperless 健康检查读 Settings ─────────────────────────────────────────


class _NoNetwork:
    def __init__(self, *_a, **_k):
        raise AssertionError("未配置 Paperless 时不得发请求")


@pytest.mark.asyncio
@pytest.mark.parametrize(("url", "token"), [("", ""), ("http://paperless.invalid", ""), ("", "t")])
async def test_health_check_unconfigured_returns_without_probing(monkeypatch, url, token):
    import httpx

    monkeypatch.setattr(settings, "PAPERLESS_URL", url)
    monkeypatch.setattr(settings, "PAPERLESS_TOKEN", token)
    monkeypatch.setattr(httpx, "AsyncClient", _NoNetwork)
    got = await check_paperless_health(current_user=object())
    assert got == {"available": False, "configured": False, "url": "", "message": "未配置 Paperless"}


@pytest.mark.asyncio
async def test_health_check_configured_probes_settings_url_with_token(monkeypatch):
    import httpx

    seen: dict = {}

    class _Client:
        def __init__(self, *_a, **_k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_exc):
            return False

        async def get(self, url, headers=None):
            seen.update(url=url, headers=headers)
            return httpx.Response(200)

    monkeypatch.setattr(settings, "PAPERLESS_URL", "http://paperless.invalid:8000")
    monkeypatch.setattr(settings, "PAPERLESS_TOKEN", "tok-123")
    monkeypatch.setenv("PAPERLESS_URL", "http://env-should-not-be-read:8010")
    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    got = await check_paperless_health(current_user=object())
    assert got["available"] is True and got["url"] == "http://paperless.invalid:8000"
    assert seen == {"url": "http://paperless.invalid:8000/api/", "headers": {"Authorization": "Token tok-123"}}


# ── R8.3 上传上限 / R8.4 ORM 默认值 ────────────────────────────────────────────


def test_attachment_upload_limit_lives_in_settings(monkeypatch):
    from app.core.config import Settings
    from app.services import workpaper_evidence_intake

    assert Settings.model_fields["ATTACHMENT_MAX_UPLOAD_BYTES"].default == 50 * 1024 * 1024
    monkeypatch.setattr(settings, "ATTACHMENT_MAX_UPLOAD_BYTES", 1234)
    assert workpaper_evidence_intake.max_upload_bytes() == 1234


def test_storage_type_server_default_is_local():
    default = Attachment.__table__.c.storage_type.server_default
    assert str(default.arg) == "'local'"


# ── R8.6 治理替换版本端点下线 ──────────────────────────────────────────────────


def test_replace_version_route_is_offline_and_impact_kept():
    import importlib

    from app.services.evidence_governance.version_manager import AttachmentVersionManager

    # 包 __init__ 把同名 router 对象 re-export 成 attachments_router，按模块名取子模块本身
    mod = importlib.import_module("app.routers.evidence_governance.attachments_router")

    routes = {(r.path, m) for r in mod.router.routes for m in getattr(r, "methods", ())}
    prefix = "/api/projects/{project_id}/years/{year}/evidence/attachments"
    assert (prefix + "/{attachment_id}/versions", "POST") not in routes
    assert (prefix + "/{attachment_id}/impact", "GET") in routes
    assert not hasattr(mod, "replace_attachment_version") and not hasattr(mod, "ReplaceVersionRequest")
    assert callable(getattr(AttachmentVersionManager, "assess_impact", None))


def test_replace_version_route_removed_from_coverage_ledger_and_audit_table():
    from app.security import native_authz_audit as audit

    key = ("/api/projects/{project_id}/years/{year}/evidence/attachments/{attachment_id}/versions", "POST")
    http = {(e["route"], e["method"]) for e in audit.load_ledger()["entries"] if e.get("kind") == "http"}
    assert key not in http and key not in audit.GATED_LEAK_RISK
    impact = (key[0].rsplit("/", 1)[0] + "/impact", "GET")
    assert impact in http and impact in audit.GATED_LEAK_RISK
