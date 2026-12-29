"""证据声明分级、同组判定与合伙人放行（spec attachment-evidence-policy-closure R1~R4）。"""
from __future__ import annotations

import json
from datetime import date

import pytest
import pytest_asyncio

from app.models.attachment_models import AttachmentWorkingPaper
from app.routers import attachment_evidence_metadata as waiver_router
from app.services import confirmation_evidence_status
from app.services import workpaper_evidence_requirements as wer
from app.services.evidence_readiness import EvidenceReadinessService
from tests.attachment_security_baseline._world import add_attachment, add_wp, sqlite_attachment_world

URL = "/api/projects/{pid}/evidence-waivers"
REASON = "盘点记录纸质归档于档案柜甲三层"


@pytest_asyncio.fixture
async def world(monkeypatch):
    from app.models.audit_log_models import AuditChainHead, AuditLogEntry

    async with sqlite_attachment_world(monkeypatch) as w:
        def _create(session):
            for table in (AuditLogEntry.__table__, AuditChainHead.__table__):  # 放行 / 撤销写审计日志
                table.create(session.connection(), checkfirst=True)

        await w.db.run_sync(_create)
        w.target.audit_period_end = date(2025, 12, 31)  # 放行按项目审计年度记
        await w.db.flush()
        yield w


def _pass_visibility(world):
    """本世界里统一可见性门不可用（AccessGrant 查询是 PG 语法），换成放行桩并计数；隔离本身由可见性套件在 PG 上测。"""
    return world.stub(waiver_router, "gate_wp", None)


async def _audit_actions(world):
    import sqlalchemy as sa

    from app.models.audit_log_models import AuditLogEntry

    return [row for row in (await world.db.execute(sa.select(AuditLogEntry.action_type))).scalars().all()]


async def _link(world, wp, *, attachment_type, project=None):
    att = await add_attachment(world, project or world.target, attachment_type=attachment_type)
    await world._add(AttachmentWorkingPaper(attachment_id=att.id, wp_id=wp.id, association_type="evidence"))
    return att


def _req(result, evidence_type):
    return next(row for row in result.requirements if row["type"] == evidence_type)


def _body(resp):
    payload = resp.json()
    return payload.get("data", payload) if isinstance(payload, dict) else payload


def _error(resp):
    payload = resp.json()
    detail = payload.get("detail", payload) if isinstance(payload, dict) else payload
    return detail.get("error_code") if isinstance(detail, dict) else detail


async def _assigned(world, alias):
    """项目成员行（manager, edit）+ 角色为 alias 的现行委派；合伙人判定读委派角色。"""
    identity = await world.edit_member()
    await world.eqcr_assignment(alias, user=identity.user)
    return identity


# ── R1 级别 ──────────────────────────────────────────────────────────────────


def test_config_levels_by_evidence_type():
    raw = json.loads(wer._CONFIG_PATH.read_text(encoding="utf-8"))
    pairs = {(item["type"], item["level"]) for key, items in raw.items() if not key.startswith("_") for item in items}
    assert pairs == {
        ("signed", "required"), ("confirmation", "required"), ("bank_statement", "required"),
        ("stocktake", "required"), ("voucher", "recommended"), ("contract", "recommended"),
        ("note", "recommended"),
    }


def test_level_defaults_required_and_invalid_level_rejected():
    parsed = wer._parse_evidence_requirements({"X1": [{"type": "signed", "label": "签字件"}]})
    assert parsed["X1"] == [{"type": "signed", "label": "签字件", "level": "required"}]
    with pytest.raises(ValueError):
        wer._parse_evidence_requirements({"X1": [{"type": "signed", "label": "签字件", "level": "maybe"}]})


def test_requirement_key_for_exact_and_prefix():
    cfg = wer.load_evidence_requirements_config_strict()
    assert wer.requirement_key_for("A16", cfg) == "=A16"
    assert wer.requirement_key_for("A16-1", cfg) is None
    assert wer.requirement_key_for("F2-31", cfg) == "F2"
    assert wer.requirement_key_for("F20", cfg) is None
    assert wer.requirement_key_for("E1A", cfg) == "E1"


async def test_invalid_level_makes_formal_readiness_unknown(world, monkeypatch):
    wp = await add_wp(world, world.target, wp_code="H1-3")

    def broken():
        return wer._parse_evidence_requirements({"H1": [{"type": "stocktake", "label": "盘点", "level": "x"}]})

    monkeypatch.setattr(wer, "load_evidence_requirements_config_strict", broken)
    assert (await EvidenceReadinessService(world.db).evaluate_workpaper(wp.id)).status == "unknown"


async def test_recommended_missing_only_warns(world):
    wp = await add_wp(world, world.target, wp_code="D4-3")
    result = await EvidenceReadinessService(world.db).evaluate_workpaper(wp.id)
    assert result.status == "ready" and result.missing_types == ()
    assert [(w["error_code"], w["evidence_type"], w["blocking"]) for w in result.warnings] == [
        ("EVIDENCE_RECOMMENDED_MISSING", "contract", False),
        ("EVIDENCE_RECOMMENDED_MISSING", "voucher", False),   # D4 在一键抽凭目录，R7.1 叠加凭证影像
    ]
    assert _req(result, "contract")["blocking"] is False


# ── R2 同组共用证据 ──────────────────────────────────────────────────────────


async def test_family_member_evidence_satisfies_whole_family(world):
    h3 = await add_wp(world, world.target, wp_code="H1-3")
    h4 = await add_wp(world, world.target, wp_code="H1-4")
    f2 = await add_wp(world, world.target, wp_code="F2-5")
    service = EvidenceReadinessService(world.db)
    before = await service.evaluate_workpaper(h3.id)
    assert before.status == "not_ready" and _req(before, "stocktake")["blocking"] is True
    await _link(world, h4, attachment_type="stocktake")
    after = await service.evaluate_workpaper(h3.id)
    assert after.status == "ready"
    assert _req(after, "stocktake")["provided_by"] == ["H1-4"]
    assert _req(after, "stocktake")["requirement_key"] == "H1"
    # 别的组（F2）不因 H1 的盘点记录满足
    other_family = await service.evaluate_workpaper(f2.id)
    assert _req(other_family, "stocktake")["satisfied"] is False and other_family.status == "not_ready"


async def test_other_project_evidence_does_not_count(world):
    mine = await add_wp(world, world.target, wp_code="H1-3")
    other = await world.other_project()
    theirs = await add_wp(world, other, wp_code="H1-4")
    await _link(world, theirs, attachment_type="stocktake", project=other)
    result = await EvidenceReadinessService(world.db).evaluate_workpaper(mine.id)
    assert result.status == "not_ready" and _req(result, "stocktake")["provided_by"] == []


async def test_project_evaluation_matches_single_evaluation(world):
    a = await add_wp(world, world.target, wp_code="H1-3")
    b = await add_wp(world, world.target, wp_code="H1-4")
    c = await add_wp(world, world.target, wp_code="E1-2")
    await add_wp(world, world.target, wp_code="B1-1")
    await _link(world, b, attachment_type="stocktake")
    await _link(world, c, attachment_type="bank_statement")
    service = EvidenceReadinessService(world.db)
    project = await service.evaluate_project(world.target.id)
    by_id = {row.wp_id: row for row in project.workpapers}
    for wp in (a, b, c):
        single = await service.evaluate_workpaper(wp.id)
        got = by_id[wp.id]
        assert (got.status, got.requirements, got.missing_types) == (
            single.status, single.requirements, single.missing_types,
        )
    assert by_id[a.id].status == "ready" and by_id[c.id].missing_types == ("confirmation",)
    assert project.status == "not_ready" and project.counts["not_declared"] == 1


# ── R3 合伙人放行 ────────────────────────────────────────────────────────────


async def test_waiver_applies_to_family_and_revoke_restores(world):
    wp = await add_wp(world, world.target, wp_code="H1-3")
    sibling = await add_wp(world, world.target, wp_code="H1-4")
    partner = await _assigned(world, "partner")
    visibility = _pass_visibility(world)
    url = URL.format(pid=world.target.id)
    async with world.client(waiver_router.router, user=partner.user) as client:
        resp = await client.post(url, json={
            "wp_id": str(wp.id), "evidence_type": "stocktake", "kind": "offline", "reason": REASON,
        })
    assert resp.status_code == 200, resp.text
    assert visibility.count == 1
    created = _body(resp)
    assert (created["requirement_key"], created["waiver"]["kind_label"]) == ("H1", "线下留存")

    service = EvidenceReadinessService(world.db)
    for target in (wp, sibling):
        result = await service.evaluate_workpaper(target.id)
        row = _req(result, "stocktake")
        assert result.status == "ready" and row["blocking"] is False
        assert (row["waiver"]["kind"], row["waiver"]["reason"]) == ("offline", REASON)

    async with world.client(waiver_router.router, user=partner.user) as client:
        resp = await client.delete(url, params={"wp_id": str(sibling.id), "evidence_type": "stocktake"})
    assert resp.status_code == 200 and _body(resp)["revoked"] is True
    assert (await service.evaluate_workpaper(wp.id)).status == "not_ready"
    assert await _audit_actions(world) == ["gate_acknowledgement_create", "gate_acknowledgement_revoke"]


@pytest.mark.parametrize(("who", "expected"), [
    ("partner", 200), ("signing_partner", 200), ("admin", 200), ("manager", 403), ("auditor", 403),
])
async def test_waiver_role_matrix(world, who, expected):
    wp = await add_wp(world, world.target, wp_code="H1-3")
    if who == "admin":
        identity = await world.identity("admin_non_member")
    elif who == "auditor":
        identity = await world.member("edit", "auditor")
    else:
        identity = await _assigned(world, who)
    _pass_visibility(world)
    async with world.client(waiver_router.router, user=identity.user) as client:
        resp = await client.post(URL.format(pid=world.target.id), json={
            "wp_id": str(wp.id), "evidence_type": "stocktake", "kind": "not_applicable", "reason": REASON,
        })
    assert resp.status_code == expected, resp.text
    if expected == 403:
        assert _error(resp) == "EVIDENCE_WAIVER_PARTNER_REQUIRED"


async def test_waiver_validations(world, monkeypatch):
    partner = await _assigned(world, "partner")
    h1 = await add_wp(world, world.target, wp_code="H1-3")
    d0 = await add_wp(world, world.target, wp_code="D0")

    async def breakdown(db, project_id, wp_code):
        return {"total": 1, "replied": 0, "alternative": 0, "missing": 1, "missing_items": []}

    monkeypatch.setattr(confirmation_evidence_status, "confirmation_breakdown", breakdown)
    _pass_visibility(world)
    url = URL.format(pid=world.target.id)
    bodies = [
        {"wp_id": str(h1.id), "evidence_type": "stocktake", "kind": "offline", "reason": "太短"},
        # H1 自 R7.1 起声明了凭证影像，用它没声明的合同类验证「未声明不能放行」
        {"wp_id": str(h1.id), "evidence_type": "contract", "kind": "offline", "reason": REASON},
        {"wp_id": str(h1.id), "evidence_type": "stocktake", "kind": "later", "reason": REASON},
        {"wp_id": str(d0.id), "evidence_type": "confirmation", "kind": "not_applicable", "reason": REASON},
    ]
    async with world.client(waiver_router.router, user=partner.user) as client:
        responses = [await client.post(url, json=body) for body in bodies]
    assert [r.status_code for r in responses] == [422, 422, 422, 422]
    assert [_error(r) for r in responses] == [
        "WAIVER_REASON_TOO_SHORT", "EVIDENCE_TYPE_NOT_DECLARED",
        "EVIDENCE_WAIVER_KIND_INVALID", "EVIDENCE_WAIVER_NOT_ALLOWED",
    ]
    assert (await EvidenceReadinessService(world.db).evaluate_workpaper(h1.id)).status == "not_ready"


async def test_waiver_rejected_on_archived_project(world):
    identity = await world.identity("archived_edit_member")
    await world.eqcr_assignment("partner", user=identity.user, project=identity.project)
    wp = await add_wp(world, identity.project, wp_code="H1-3")
    visibility = _pass_visibility(world)
    async with world.client(waiver_router.router, user=identity.user) as client:
        resp = await client.post(URL.format(pid=identity.project.id), json={
            "wp_id": str(wp.id), "evidence_type": "stocktake", "kind": "offline", "reason": REASON,
        })
    assert resp.status_code == 423, resp.text
    assert visibility.count == 0  # 归档判定在可见性门之前


async def test_waiver_needs_visible_workpaper(world):
    """底稿不属于本项目 ⇒ 服务层按项目反查底稿得 404（WORKPAPER_NOT_FOUND），且不建放行。

    本世界里可见性门是放行桩（``_pass_visibility``），这里测的不是它；可见性门被调用、其 404 原样透出见
    ``test_waiver_visibility_gate_404_is_passed_through``。
    """
    partner = await _assigned(world, "partner")
    other = await world.other_project()
    foreign = await add_wp(world, other, wp_code="H1-3")
    _pass_visibility(world)
    async with world.client(waiver_router.router, user=partner.user) as client:
        resp = await client.post(URL.format(pid=world.target.id), json={
            "wp_id": str(foreign.id), "evidence_type": "stocktake", "kind": "offline", "reason": REASON,
        })
    assert resp.status_code == 404, resp.text
    assert _error(resp) == "WORKPAPER_NOT_FOUND"
    assert await _audit_actions(world) == []


async def test_waiver_visibility_gate_404_is_passed_through(world, monkeypatch):
    """放行 / 撤销都先过可见性门：门收到请求里的底稿、按读族 GET 判；门拒绝（404）原样透出，库里不留确认记录。"""
    import sqlalchemy as sa

    from app.models.gate_acknowledgement_models import GateAcknowledgement
    from app.services.wp_visibility.denial import ExternalNotFound

    partner = await _assigned(world, "partner")
    wp = await add_wp(world, world.target, wp_code="H1-3")  # 本项目底稿：服务层本来会放行，404 只能来自可见性门
    calls: list[dict] = []

    async def deny(db, user, **kwargs):
        calls.append(kwargs)
        raise ExternalNotFound()

    monkeypatch.setattr(waiver_router, "gate_wp", deny)
    url = URL.format(pid=world.target.id)
    async with world.client(waiver_router.router, user=partner.user) as client:
        created = await client.post(url, json={
            "wp_id": str(wp.id), "evidence_type": "stocktake", "kind": "offline", "reason": REASON,
        })
        revoked = await client.delete(url, params={"wp_id": str(wp.id), "evidence_type": "stocktake"})
    assert (created.status_code, revoked.status_code) == (404, 404), (created.text, revoked.text)
    assert created.json()["detail"] == revoked.json()["detail"] == ExternalNotFound().detail
    assert [(c["wp_id"], c["method"], c["action"]) for c in calls] == [(wp.id, "GET", "attach_read")] * 2
    count = (await world.db.execute(sa.select(sa.func.count()).select_from(GateAcknowledgement))).scalar_one()
    assert count == 0 and await _audit_actions(world) == []
