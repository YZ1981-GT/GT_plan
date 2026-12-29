"""附件证据口径复盘修复（spec attachment-evidence-policy-closure；问题清单 tmp_attachment_policy/review_findings.md）。

每条修复至少一个能区分新旧行为的用例：
- A1 通用门禁确认端点碰不到证据放行：读侧只认放行服务写入的记录；通用创建拒绝放行前缀；通用撤销核对项目、拒绝放行前缀。
- A3 放行记录的角色是授予放行权限的那个：项目合伙人 / 签字合伙人记项目角色，否则记系统角色。
- A4 底稿附件视图下发 ``can_waive_evidence``，与放行写路径同一判定；判定过程不写任何记录。
- A5 兼容端点 ``check_sufficiency`` 只把阻断的必传项报成「缺少」，建议项透出为不阻断提示。
- A7 声明组内任一工作簿登记了函证，就不能放行函证。
- A9b 两人同时放行同一项撞部分唯一索引 ``idx_cga_active`` ⇒ 409，不再 500。
- A10c 签字 / 导出门禁文案列出缺哪类必传证据、属哪个组，并提示可由合伙人标记。
- B7 账务匹配只认该年度的 active 数据集，没有就不匹配。

世界夹具同 ``tests/attachment_security_baseline/_world.py``：SQLite 内存库，项目门禁真实执行；统一可见性门在
SQLite 上不可用（AccessGrant 查询是 PG 语法），换成放行桩。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal

import pytest
import pytest_asyncio
import sqlalchemy as sa

from app.models.attachment_models import AttachmentWorkingPaper
from app.models.audit_platform_models import TbLedger
from app.models.base import UserRole
from app.models.dataset_models import DatasetStatus, LedgerDataset
from app.models.gate_acknowledgement_models import GateAcknowledgement
from app.models.phase14_enums import GateSeverity
from app.models.wp_optimization_models import WorkpaperProcedure
from app.routers import attachment_evidence_metadata as waiver_router
from app.routers import attachments as attachments_router
from app.routers import gate_acknowledgements as gate_ack_router
from app.routers.attachments import _match_ocr_to_ledger
from app.services import workpaper_evidence_waivers as waivers
from app.services.evidence_readiness import (
    EvidenceReadinessService,
    ProjectEvidenceReadiness,
    WorkpaperEvidenceReadiness,
)
from app.services.gate_acknowledgement_service import compute_result_fingerprint
from app.services.gate_rules_evidence import EvidenceReadinessRule
from app.services.wp_evidence_service import WpEvidenceService
from tests.attachment_security_baseline._world import add_attachment, add_confirmation, add_wp, sqlite_attachment_world

WAIVER_URL = "/api/projects/{pid}/evidence-waivers"
ACK_URL = "/api/projects/{pid}/consistency-gate/acknowledgements"
REASON = "盘点记录纸质归档于档案柜甲三层"
H1_STOCKTAKE = "EVIDENCE-WAIVER:H1:stocktake"
YEAR = 2025


@pytest_asyncio.fixture
async def world(monkeypatch):
    from app.models.audit_log_models import AuditChainHead, AuditLogEntry

    async with sqlite_attachment_world(monkeypatch) as w:
        def _create(session):
            # 放行 / 确认写审计日志；check_sufficiency 读程序表；账务匹配读数据集与序时账
            for table in (AuditLogEntry.__table__, AuditChainHead.__table__, WorkpaperProcedure.__table__,
                          LedgerDataset.__table__, TbLedger.__table__):
                table.create(session.connection(), checkfirst=True)

        await w.db.run_sync(_create)
        w.target.audit_period_end = date(YEAR, 12, 31)  # 放行与账务匹配都按项目审计年度
        await w.db.flush()
        yield w


# ── 工具 ─────────────────────────────────────────────────────────────────────


def _pass_visibility(world, module=waiver_router):
    return world.stub(module, "gate_wp", None)


async def _assigned(world, alias, *, global_role=UserRole.auditor):
    """项目成员行（manager, edit）+ 角色为 alias 的现行委派；合伙人判定读委派角色。"""
    identity = await world.member("edit", "manager", global_role=global_role)
    await world.eqcr_assignment(alias, user=identity.user)
    return identity


async def _waive(world, user, wp, evidence_type="stocktake", kind="offline"):
    """走放行服务本身（路由调的就是它）建一条放行。"""
    return await waivers.create_waiver(
        world.db, user=user, project_id=world.target.id, wp_id=wp.id,
        evidence_type=evidence_type, kind=kind, reason=REASON,
    )


async def _link(world, wp, *, attachment_type, **values):
    att = await add_attachment(world, world.target, attachment_type=attachment_type, **values)
    await world._add(AttachmentWorkingPaper(attachment_id=att.id, wp_id=wp.id, association_type="evidence"))
    return att


async def _status(world, wp):
    return (await EvidenceReadinessService(world.db).evaluate_workpaper(wp.id)).status


async def _acks(world):
    return (await world.db.execute(sa.select(GateAcknowledgement))).scalars().all()


async def _audit_actions(world):
    from app.models.audit_log_models import AuditLogEntry

    return (await world.db.execute(sa.select(AuditLogEntry.action_type))).scalars().all()


def _body(resp):
    payload = resp.json()
    return payload.get("data", payload) if isinstance(payload, dict) else payload


def _error(resp):
    detail = resp.json().get("detail")
    return detail.get("error_code") if isinstance(detail, dict) else detail


def _ack(project_id, check_name, user_id, **values):
    """直接落库的一条门禁确认（模拟通用端点写的、或别的项目的记录）。"""
    values.setdefault("branch_id", "")
    values.setdefault("status", "not_executed")
    values.setdefault("result_fingerprint", "fp")
    return GateAcknowledgement(
        project_id=project_id, year=YEAR, check_name=check_name, reason="试算表尚未导入，确认后继续",
        acknowledged_by=user_id, acknowledged_role="manager", **values,
    )


# ── A1 通用门禁确认端点碰不到证据放行 ────────────────────────────────────────


@pytest.mark.parametrize("variant", ["generic_endpoint_fingerprint", "kind_not_allowed", "status_not_waived"])
async def test_a1_read_side_ignores_records_not_issued_by_waiver_service(world, variant):
    """只按前缀筛时这三种记录都会被当成放行（底稿判 ready）；现在只认 status、放行方式、指纹都对得上的。"""
    wp = await add_wp(world, world.target, wp_code="H1-3")
    member = await world.edit_member()
    fields = {
        # 通用确认端点的写法：客户端把 status / branch_id 填成放行的样子，指纹按 blocking 算
        "generic_endpoint_fingerprint": {
            "status": "waived", "branch_id": "offline",
            "result_fingerprint": compute_result_fingerprint(H1_STOCKTAKE, "offline", GateSeverity.blocking, {}),
        },
        "kind_not_allowed": {
            "status": "waived", "branch_id": "later",
            "result_fingerprint": waivers.waiver_fingerprint(H1_STOCKTAKE, "later"),
        },
        "status_not_waived": {
            "status": "passed", "branch_id": "offline",
            "result_fingerprint": waivers.waiver_fingerprint(H1_STOCKTAKE, "offline"),
        },
    }[variant]
    await world._add(_ack(world.target.id, H1_STOCKTAKE, member.user.id, **fields))
    assert await waivers.load_active_waivers(world.db, world.target.id, YEAR) == {}
    assert await _status(world, wp) == "not_ready"


async def test_a1_waiver_issued_by_service_is_read(world):
    """对照：放行服务写入的记录照常生效（写入与读取共用 waiver_fingerprint）。"""
    wp = await add_wp(world, world.target, wp_code="H1-3")
    partner = await _assigned(world, "partner")
    await _waive(world, partner.user, wp, kind="not_applicable")
    loaded = await waivers.load_active_waivers(world.db, world.target.id, YEAR)
    assert {key: row["kind"] for key, row in loaded.items()} == {("H1", "stocktake"): "not_applicable"}
    assert await _status(world, wp) == "ready"


@pytest.mark.parametrize("mode", ["enforce", "observe"])
async def test_a1_generic_create_rejects_waiver_prefix_in_any_mode(world, monkeypatch, mode):
    """通用确认端点 edit 级即可写任意 check_name，且会撤销同键旧记录：放行前缀一律 422，合伙人的放行不受影响。"""
    monkeypatch.setenv("CONSISTENCY_GATE_ENFORCEMENT", mode)
    wp = await add_wp(world, world.target, wp_code="H1-3")
    partner = await _assigned(world, "partner")
    await _waive(world, partner.user, wp)
    member = await world.edit_member()
    async with world.client(gate_ack_router.router, user=member.user) as client:
        resp = await client.post(ACK_URL.format(pid=world.target.id), json={
            "year": YEAR, "check_name": H1_STOCKTAKE, "branch_id": "offline", "status": "waived",
            "key_numbers": {}, "reason": "补一条记录盖掉合伙人的放行",
        })
    assert resp.status_code == 422, resp.text
    assert resp.json()["detail"] == "证据放行只能在底稿附件里由合伙人操作"
    assert [(row.check_name, row.revoked_at) for row in await _acks(world)] == [(H1_STOCKTAKE, None)]
    assert await _status(world, wp) == "ready"


async def test_a1_generic_create_still_confirms_ordinary_checks(world, monkeypatch):
    """对照：普通门禁项在 enforce 模式下照常确认（上面的 422 来自前缀判定，不是端点在本世界走不通）。"""
    monkeypatch.setenv("CONSISTENCY_GATE_ENFORCEMENT", "enforce")
    member = await world.edit_member()
    async with world.client(gate_ack_router.router, user=member.user) as client:
        resp = await client.post(ACK_URL.format(pid=world.target.id), json={
            "year": YEAR, "check_name": "R1-TB-BALANCE", "status": "not_executed", "key_numbers": {},
            "reason": "试算表尚未导入，确认后继续",
        })
    assert resp.status_code == 200, resp.text
    assert [row.check_name for row in await _acks(world)] == ["R1-TB-BALANCE"]


async def test_a1_generic_revoke_checks_project_and_rejects_waivers(world):
    """撤销端点原先不核对项目、也不区分放行：别的项目的记录、合伙人的放行都能被 edit 级成员撤掉。"""
    wp = await add_wp(world, world.target, wp_code="H1-3")
    partner = await _assigned(world, "partner")
    await _waive(world, partner.user, wp)
    (waiver_id,) = [row.id for row in await _acks(world)]
    member = await world.edit_member()
    other = await world.other_project()
    foreign = await world._add(_ack(other.id, "R1-TB-BALANCE", member.user.id))
    mine = await world._add(_ack(world.target.id, "R1-TB-BALANCE", member.user.id))
    url = ACK_URL.format(pid=world.target.id) + "/{ack_id}/revoke"
    statuses = []
    async with world.client(gate_ack_router.router, user=member.user) as client:
        for ack_id in (foreign.id, uuid.uuid4(), waiver_id, mine.id):
            statuses.append((await client.post(url.format(ack_id=ack_id))).status_code)
    assert statuses == [404, 404, 422, 200]
    revoked = {row.id: row.revoked_at is not None for row in await _acks(world)}
    assert revoked == {foreign.id: False, waiver_id: False, mine.id: True}
    assert await _status(world, wp) == "ready"


# ── A3 放行记录授予权限的角色 ────────────────────────────────────────────────


@pytest.mark.parametrize(("who", "expected"), [
    ("system_partner_as_manager", "partner"),  # 原先记 project_role or system_role ⇒ manager
    ("project_partner", "partner"),
    ("signing_partner", "signing_partner"),
    ("admin", "admin"),
])
async def test_a3_waiver_records_the_granting_role(world, who, expected):
    wp = await add_wp(world, world.target, wp_code="H1-3")
    if who == "system_partner_as_manager":  # 系统合伙人、本项目委派是经理：凭系统角色放行
        identity = await _assigned(world, "manager", global_role=UserRole.partner)
    elif who == "admin":
        identity = await world.identity("admin_non_member")
    else:
        identity = await _assigned(world, who.removeprefix("project_"))
    _pass_visibility(world)
    async with world.client(waiver_router.router, user=identity.user) as client:
        resp = await client.post(WAIVER_URL.format(pid=world.target.id), json={
            "wp_id": str(wp.id), "evidence_type": "stocktake", "kind": "offline", "reason": REASON,
        })
    assert resp.status_code == 200, resp.text
    assert _body(resp)["waiver"]["waived_role"] == expected
    assert [row.acknowledged_role for row in await _acks(world)] == [expected]


# ── A4 底稿附件视图下发 can_waive_evidence ──────────────────────────────────


@pytest.mark.parametrize(("who", "wp_code", "expected"), [
    ("partner", "H1-3", True),
    ("manager", "H1-3", False),
    ("archived_partner", "H1-3", False),  # 项目已归档：编辑权限 423 ⇒ 不能放行
    ("partner", "B1-1", False),  # 底稿没有证据声明：不下发能放行
    ("admin", "H1-3", True),
])
async def test_a4_view_can_waive_matches_write_path(world, who, wp_code, expected):
    """视图里的 can_waive_evidence 与同一身份调放行端点的结果一致；视图请求本身不写任何确认 / 审计记录。"""
    if who == "archived_partner":
        identity = await world.identity("archived_edit_member")
        await world.eqcr_assignment("partner", user=identity.user)
    elif who == "admin":
        identity = await world.identity("admin_non_member")
    else:
        identity = await _assigned(world, who)
    wp = await add_wp(world, world.target, wp_code=wp_code)
    _pass_visibility(world, attachments_router)
    _pass_visibility(world)
    async with world.client(attachments_router.router, user=identity.user) as client:
        view = await client.get(f"/api/working-papers/{wp.id}/attachments")
    assert view.status_code == 200, view.text
    payload = view.json()
    assert payload["can_waive_evidence"] is expected
    assert ("evidence_requirements" in payload) is (wp_code != "B1-1")
    assert await _acks(world) == [] and await _audit_actions(world) == []
    async with world.client(waiver_router.router, user=identity.user) as client:
        resp = await client.post(WAIVER_URL.format(pid=world.target.id), json={
            "wp_id": str(wp.id), "evidence_type": "stocktake", "kind": "offline", "reason": REASON,
        })
    assert (resp.status_code == 200) is expected, resp.text


# ── A5 兼容端点 check_sufficiency ───────────────────────────────────────────


async def test_a5_sufficiency_reports_only_blocking_and_surfaces_recommended(world):
    partner = await _assigned(world, "partner")
    e1 = await add_wp(world, world.target, wp_code="E1-2")
    await _waive(world, partner.user, e1, evidence_type="bank_statement")  # 已放行：不再报缺
    f2 = await add_wp(world, world.target, wp_code="F2-5")
    service = WpEvidenceService(world.db)

    waived = await service.check_sufficiency(e1.id)
    assert (waived["status"], waived["sufficient"]) == ("not_ready", False)
    # E1 / F2 在一键抽凭目录，R7.1 叠加凭证影像（建议级）
    voucher = {"type": "voucher", "message": "建议补充：记账凭证/原始单据影像", "blocking": False}
    assert waived["warnings"] == [{"type": "confirmation", "message": "缺少银行询证函回函"}, voucher]

    mixed = await service.check_sufficiency(f2.id)  # 盘点必传缺 + 合同建议缺
    assert (mixed["status"], mixed["sufficient"]) == ("not_ready", False)
    assert mixed["warnings"] == [
        {"type": "stocktake", "message": "缺少存货盘点/监盘记录"},
        {"type": "contract", "message": "建议补充：购销合同/入库单据", "blocking": False},
        voucher,
    ]

    await _link(world, f2, attachment_type="stocktake")  # 必传齐了：ready，建议项照样提示
    ready = await service.check_sufficiency(f2.id)
    assert (ready["status"], ready["sufficient"]) == ("ready", True)
    assert ready["warnings"] == [
        {"type": "contract", "message": "建议补充：购销合同/入库单据", "blocking": False}, voucher,
    ]


# ── A7 组内任一工作簿登记了函证就不能放行函证 ───────────────────────────────


async def test_a7_confirmation_waiver_rejected_when_any_workbook_in_group_has_confirmations(world):
    partner = await _assigned(world, "partner")
    e1 = await add_wp(world, world.target, wp_code="E1-2")  # 工作簿 E1
    e1a = await add_wp(world, world.target, wp_code="E1A-2")  # 工作簿 E1A，同属声明组 E1
    _pass_visibility(world)
    url = WAIVER_URL.format(pid=world.target.id)
    body = {"wp_id": str(e1.id), "evidence_type": "confirmation", "kind": "not_applicable", "reason": REASON}
    async with world.client(waiver_router.router, user=partner.user) as client:
        before = await client.post(url, json=body)  # 组内没有函证：可以放行
        undo = await client.delete(url, params={"wp_id": str(e1.id), "evidence_type": "confirmation"})
        await add_confirmation(world, world.target, wp=e1a)  # 函证登记在同组的另一个工作簿
        after = await client.post(url, json=body)
    assert (before.status_code, undo.status_code) == (200, 200), (before.text, undo.text)
    assert after.status_code == 422 and _error(after) == "EVIDENCE_WAIVER_NOT_ALLOWED", after.text
    assert [row for row in await _acks(world) if row.revoked_at is None] == []


# ── A9b 并发同键放行 ⇒ 409 ──────────────────────────────────────────────────


async def test_a9b_concurrent_same_waiver_is_409_and_rolled_back(world):
    """两人同时放行同一项：后到的撞部分唯一索引 idx_cga_active ⇒ 回滚后 409（原先 IntegrityError 未捕获 ⇒ 500）。

    并发用 before_flush 模拟：本请求查完同键旧记录、插入新记录之前，「另一个请求」先插了一条同键有效放行。
    世界只有一条连接，那条记录随本请求一起回滚（真实并发里它属于另一个已提交的事务）。
    """
    from sqlalchemy import event

    await world.db.execute(sa.text(  # 与 V217 同定义；ORM 没声明，世界里默认没有
        "CREATE UNIQUE INDEX idx_cga_active ON consistency_gate_acknowledgements (project_id, year, check_name) "
        "WHERE revoked_at IS NULL"
    ))
    partner = await _assigned(world, "partner")
    wp = await add_wp(world, world.target, wp_code="H1-3")
    _pass_visibility(world)
    pid = world.target.id
    await world.db.commit()  # 冲突后路由整体回滚：世界里已建的数据先提交，免得一起被回滚
    armed, raced = [False], []

    def other_request_first(session, _flush_context, _instances):
        for obj in list(session.new):
            if armed[0] and isinstance(obj, GateAcknowledgement):
                armed[0] = False
                session.connection().execute(GateAcknowledgement.__table__.insert().values(
                    id=uuid.uuid4(), project_id=obj.project_id, year=obj.year, check_name=obj.check_name,
                    branch_id="offline", status="waived", result_fingerprint=obj.result_fingerprint,
                    reason="另一位合伙人同时放行了这一项", acknowledged_by=obj.acknowledged_by, acknowledged_role="partner",
                ))
                raced.append(obj.check_name)

    url = WAIVER_URL.format(pid=pid)
    body = {"wp_id": str(wp.id), "evidence_type": "stocktake", "kind": "offline", "reason": REASON}
    event.listen(world.db.sync_session, "before_flush", other_request_first)
    try:
        async with world.client(waiver_router.router, user=partner.user) as client:
            first = await client.post(url, json=body)
            again = await client.post(url, json=body)  # 同键重放：同一次 flush 先撤旧再插新，索引不误拦
            undo = await client.delete(url, params={"wp_id": str(wp.id), "evidence_type": "stocktake"})
            armed[0] = True
            raced_resp = await client.post(url, json=body)
    finally:
        event.remove(world.db.sync_session, "before_flush", other_request_first)
    assert [r.status_code for r in (first, again, undo)] == [200, 200, 200], (first.text, again.text, undo.text)
    assert raced == [H1_STOCKTAKE]
    assert raced_resp.status_code == 409, raced_resp.text
    assert _error(raced_resp) == "EVIDENCE_WAIVER_CONFLICT"
    rows = (await world.db.execute(
        sa.select(GateAcknowledgement.reason, GateAcknowledgement.revoked_at)
        .where(GateAcknowledgement.project_id == pid)
    )).all()
    assert sorted((reason, revoked is None) for reason, revoked in rows) == [(REASON, False), (REASON, False)]


# ── A10c 签字 / 导出门禁文案 ────────────────────────────────────────────────


async def test_a10c_gate_message_lists_missing_required_kinds_and_partner_option(world):
    partner = await _assigned(world, "partner")
    for code in ("H1-3", "H1-4", "F2-5"):  # H1 两张缺盘点；F2 缺盘点（必传）和合同（建议，不列）
        await add_wp(world, world.target, wp_code=code)
    e1 = await add_wp(world, world.target, wp_code="E1-2")
    await _waive(world, partner.user, e1, evidence_type="bank_statement")  # 已放行，不列
    a16 = await add_wp(world, world.target, wp_code="A16")  # 签字件齐了，只有关键证据识别结果未确认
    await _link(world, a16, attachment_type="signed", ocr_status="completed", ocr_text="待确认", is_key_evidence=True)
    hit = await EvidenceReadinessRule().check(world.db, {"project_id": world.target.id})
    assert hit is not None and hit.error_code == "EVIDENCE_NOT_READY"
    head, sep, tail = hit.message.partition("；涉及 ")
    assert head == (
        "必传证据未齐：银行询证函回函（E1 组）、存货盘点/监盘记录（F2 组）、固定资产盘点记录（H1 组）、"
        "关键证据识别结果未人工确认"
    )
    count, _, codes = tail.partition(" 张底稿：")
    assert sep and count == "5" and set(codes.split("、")) == {"H1-3", "H1-4", "F2-5", "E1-2", "A16"}
    assert hit.suggested_action == "请在底稿附件中补齐必传证据；确属线下留存或不适用的，由项目合伙人在附件抽屉标记后重试"


async def test_a10c_caps_listed_kinds_and_keeps_unknown_branch(monkeypatch):
    project_id = uuid.uuid4()

    def req(key, label, blocking=True):
        return {"type": "signed", "label": label, "requirement_key": key, "blocking": blocking}

    def blocker(code, reqs, missing=(), status="not_ready"):
        return WorkpaperEvidenceReadiness(
            wp_id=uuid.uuid4(), project_id=project_id, wp_code=code, status=status,
            requirements=tuple(reqs), missing_types=tuple(missing),
        )

    first = blocker("X1-1", [req(f"K{i}", f"类{i}") for i in range(1, 6)] + [req("K9", "建议项", blocking=False)])
    second = blocker("X2-1", [req("K1", "类1"), req("K6", "类6"), req("K7", "类7"), req("K8", "类8")],
                     missing=("signed", "key_evidence_ocr_confirmation"))
    state = {"result": ProjectEvidenceReadiness(project_id=project_id, status="not_ready", workpapers=(first, second))}

    async def evaluate(self, pid):
        assert pid == project_id
        return state["result"]

    monkeypatch.setattr(EvidenceReadinessService, "evaluate_project", evaluate)
    hit = await EvidenceReadinessRule().check(object(), {"project_id": project_id})
    assert hit.message == (
        "必传证据未齐：类1（K1 组）、类2（K2 组）、类3（K3 组）、类4（K4 组）、类5（K5 组）、类6（K6 组）等 8 类、"
        "关键证据识别结果未人工确认；涉及 2 张底稿：X1-1、X2-1"
    )
    state["result"] = ProjectEvidenceReadiness(
        project_id=project_id, status="unknown", workpapers=(blocker("X3-1", [req("K1", "类1")], status="unknown"),),
    )
    hit = await EvidenceReadinessRule().check(object(), {"project_id": project_id})
    assert (hit.error_code, hit.message, hit.suggested_action) == (
        "EVIDENCE_READINESS_UNKNOWN", "证据状态无法判断，禁止继续正式签发或归档", "请在底稿附件中补齐并确认要求的证据后重试",
    )


# ── B7 账务匹配只认该年度 active 数据集 ─────────────────────────────────────

AMOUNT_TEXT = "银行回单\n交易日期：2025-03-15\n金额：1234.56\n"


async def test_b7_ledger_match_needs_active_dataset_of_that_year(world):
    """该年度没有 active 数据集就不匹配：原先退化成「项目 + 年度 + 未删」会把已替换数据集的行带进来，
    更早的写法不分年度取 active，会匹配到别的年度。"""
    pid = world.target.id

    async def dataset(year, status):
        return await world._add(LedgerDataset(
            id=uuid.uuid4(), project_id=pid, year=year, status=status, source_type="import",
            activated_at=datetime(2026, 1, 1),
        ))

    async def ledger(year, ds, summary):
        await world._add(TbLedger(
            id=uuid.uuid4(), project_id=pid, year=year, company_code="001", voucher_date=date(year, 3, 15),
            voucher_no="1", account_code="1002", debit_amount=Decimal("1234.56"), summary=summary, dataset_id=ds.id,
        ))

    await ledger(YEAR, await dataset(YEAR, DatasetStatus.superseded), "2025 已替换数据集")
    await ledger(YEAR - 1, await dataset(YEAR - 1, DatasetStatus.active), "2024 有效")
    dated = await add_attachment(world, world.target, audit_year=YEAR)
    undated = await add_attachment(world, world.target)  # 附件没有审计年度：取项目年度 2025
    for att in (dated, undated):
        assert await _match_ocr_to_ledger(world.db, pid, AMOUNT_TEXT, att.id) == []

    await ledger(YEAR, await dataset(YEAR, DatasetStatus.active), "2025 有效")  # 对照：有了就只匹配它
    for att in (dated, undated):
        matches = await _match_ocr_to_ledger(world.db, pid, AMOUNT_TEXT, att.id)
        assert [m["summary"] for m in matches] == ["2025 有效"] and matches[0]["match_amount"] == 1234.56


# ── P1-2 视图里的「能否放行」与写路径同一判定（组内任一工作簿登记了函证）──────
# 原先读路径 waivable = 「本底稿所在工作簿有没有逐笔判定（breakdown）」，写路径按整个声明组判：声明组跨多个工作簿
# （E1 / E1A）、只有别的工作簿登记了函证时，E1-2 的函证行显示「标记」、点了却 422，历史放行记录也照样生效。

E1_CONFIRMATION = "EVIDENCE-WAIVER:E1:confirmation"


def _req_of(result, evidence_type):
    return next(row for row in result.requirements if row["type"] == evidence_type)


async def _e1_group(world, *, e1a_confirmation: bool):
    """同一项目 E1-2（工作簿 E1，没有函证）+ E1A-2（工作簿 E1A，同属声明组 E1）。"""
    e1 = await add_wp(world, world.target, wp_code="E1-2")
    e1a = await add_wp(world, world.target, wp_code="E1A-2")
    if e1a_confirmation:
        await add_confirmation(world, world.target, wp=e1a)
    return e1, e1a


async def _historical_e1_waiver(world):
    """直接落库一条格式合法的 E1 函证放行（指纹按 waiver_fingerprint 算），模拟函证登记之前放行的历史记录。"""
    member = await world.edit_member()
    await world._add(_ack(
        world.target.id, E1_CONFIRMATION, member.user.id, status="waived", branch_id="offline",
        result_fingerprint=waivers.waiver_fingerprint(E1_CONFIRMATION, "offline"),
    ))
    assert set(await waivers.load_active_waivers(world.db, world.target.id, YEAR)) == {("E1", "confirmation")}


async def _single_and_project(world, wp):
    service = EvidenceReadinessService(world.db)
    single = await service.evaluate_workpaper(wp.id)
    project = await service.evaluate_project(world.target.id)
    in_project = next(row for row in project.workpapers if row.wp_id == wp.id)
    assert (in_project.status, in_project.requirements, in_project.missing_types) == (
        single.status, single.requirements, single.missing_types,
    )
    return single, in_project


async def test_p1_2_waivable_follows_group_confirmations_like_write_path(world):
    partner = await _assigned(world, "partner")
    e1, e1a = await _e1_group(world, e1a_confirmation=True)
    for result in await _single_and_project(world, e1):
        confirmation = _req_of(result, "confirmation")
        assert "breakdown" not in confirmation  # 本工作簿 E1 没有逐笔判定：只能靠组判定
        assert confirmation["waivable"] is False
        assert _req_of(result, "bank_statement")["waivable"] is True  # 非函证类要求不受影响
    e1a_result = await EvidenceReadinessService(world.db).evaluate_workpaper(e1a.id)
    assert "breakdown" in _req_of(e1a_result, "confirmation") and _req_of(e1a_result, "confirmation")["waivable"] is False
    with pytest.raises(waivers.EvidenceWaiverError) as rejected:  # 写路径同一结论
        await _waive(world, partner.user, e1, evidence_type="confirmation")
    assert rejected.value.error_code == "EVIDENCE_WAIVER_NOT_ALLOWED"


async def test_p1_2_historical_waiver_not_honoured_when_another_workbook_has_confirmations(world):
    e1, _ = await _e1_group(world, e1a_confirmation=True)
    await _historical_e1_waiver(world)
    for result in await _single_and_project(world, e1):
        confirmation = _req_of(result, "confirmation")
        assert (confirmation["waivable"], confirmation["waiver"], confirmation["blocking"]) == (False, None, True)
        assert result.status == "not_ready" and result.missing_types == ("bank_statement", "confirmation")


async def test_p1_2_control_group_without_confirmations_stays_waivable(world):
    """对照：组内都没登记函证（别的声明组 E0 登记了也不算）⇒ waivable=True，同一条放行照常生效，写路径也放行。"""
    partner = await _assigned(world, "partner")
    e1, _ = await _e1_group(world, e1a_confirmation=False)
    await add_confirmation(world, world.target, wp=await add_wp(world, world.target, wp_code="E0-1"))
    await _historical_e1_waiver(world)
    for result in await _single_and_project(world, e1):
        confirmation = _req_of(result, "confirmation")
        assert confirmation["waivable"] is True and confirmation["blocking"] is False
        assert confirmation["waiver"]["kind"] == "offline"
        assert result.missing_types == ("bank_statement",)
    created = await _waive(world, partner.user, e1, evidence_type="confirmation", kind="not_applicable")
    assert created["waiver"]["kind"] == "not_applicable"


async def test_p1_2_project_evaluation_checks_each_group_once(world, monkeypatch):
    """项目级评估按声明键缓存组判定：同组多张底稿只查一次；声明里没有函证的组（H1）不查。"""
    for code in ("E1-2", "E1-3", "E1A-2", "D0-1", "D0-5", "H1-3"):
        await add_wp(world, world.target, wp_code=code)
    real = waivers._group_has_confirmations
    calls: list[str] = []

    async def counting(db, project_id, key, **kwargs):
        calls.append(key)
        return await real(db, project_id, key, **kwargs)

    monkeypatch.setattr(waivers, "_group_has_confirmations", counting)
    result = await EvidenceReadinessService(world.db).evaluate_project(world.target.id)
    assert result.counts["unknown"] == 0
    assert sorted(calls) == ["D0", "E1"]
