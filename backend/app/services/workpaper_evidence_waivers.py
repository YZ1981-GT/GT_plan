"""底稿证据放行：「线下留存」「不适用」（spec attachment-evidence-policy-closure R3，ADR-AEP-03/04）。

放行按「项目 + 审计年度 + 声明键 + 证据类型」记一条，同一声明键下的底稿共用（ADR-AEP-02）。存储复用门禁逐项
确认表 ``consistency_gate_acknowledgements``（V217）：check_name = ``EVIDENCE-WAIVER:{声明键}:{证据类型}``、
branch_id = 放行方式、status = ``waived``；写入与撤销走 ``gate_acknowledgement_service``（同键旧记录自动撤销、
写审计日志）。``gate_engine`` 按命中规则的指纹匹配确认，这里的 check_name 不会与任何一致性检查重名。

只允许项目合伙人、签字合伙人、系统管理员或系统合伙人放行，与调整分录证据豁免同一判定。已登记函证、按逐笔
回函 / 替代程序判定的函证要求不能放行。只 flush，不 commit。

读侧只认本服务写入的记录（status = waived、放行方式合法、指纹与写入同一算法）：通用门禁确认端点 edit 级即可写
任意 check_name，它写的记录指纹按 blocking 算，对不上 ⇒ 忽略；该端点也拒绝写 / 撤销本前缀的记录。
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.gate_acknowledgement_models import GateAcknowledgement

CHECK_PREFIX = "EVIDENCE-WAIVER:"
WAIVED_STATUS = "waived"
KIND_LABELS: dict[str, str] = {"offline": "线下留存", "not_applicable": "不适用"}
MIN_REASON_CHARS = 10  # 与 gate_acknowledgement_service.acknowledge 的下限一致
_PARTNER_PROJECT_ROLES = frozenset({"partner", "signing_partner"})
_PARTNER_SYSTEM_ROLES = frozenset({"admin", "partner"})


class EvidenceWaiverError(Exception):
    """放行请求不成立；``status_code`` 由路由转成 HTTP 状态。"""

    def __init__(self, status_code: int, error_code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code
        self.message = message

    def as_detail(self) -> dict[str, str]:
        return {"error_code": self.error_code, "message": self.message}


def check_name_for(requirement_key: str, evidence_type: str) -> str:
    return f"{CHECK_PREFIX}{requirement_key}:{evidence_type}"


def parse_check_name(check_name: str | None) -> tuple[str, str] | None:
    """``EVIDENCE-WAIVER:F2:stocktake`` ⇒ ``("F2", "stocktake")``；不是证据放行返回 None。"""
    if not check_name or not check_name.startswith(CHECK_PREFIX):
        return None
    key, sep, evidence_type = check_name[len(CHECK_PREFIX):].rpartition(":")
    return (key, evidence_type) if sep and key and evidence_type else None


def waiver_fingerprint(check_name: str, kind: str) -> str:
    """放行记录的指纹：写入（``create_waiver``）与读取（``load_active_waivers``）共用这一个算法。"""
    from app.services.gate_acknowledgement_service import compute_result_fingerprint

    return compute_result_fingerprint(check_name=check_name, branch_id=kind, status=WAIVED_STATUS, key_numbers={})


def _is_issued_waiver(ack: GateAcknowledgement) -> bool:
    """是不是本服务写入的放行：status、放行方式、指纹三项都对得上（通用确认端点写的记录指纹按 blocking 算）。"""
    kind = ack.branch_id or ""
    return (
        ack.status == WAIVED_STATUS
        and kind in KIND_LABELS
        and ack.result_fingerprint == waiver_fingerprint(ack.check_name, kind)
    )


def waiver_projection(ack: Any) -> dict[str, Any]:
    kind = getattr(ack, "branch_id", "") or ""
    created = getattr(ack, "created_at", None)
    return {
        "kind": kind,
        "kind_label": KIND_LABELS.get(kind, kind),
        "reason": getattr(ack, "reason", "") or "",
        "waived_role": getattr(ack, "acknowledged_role", "") or "",
        "waived_by": str(ack.acknowledged_by) if getattr(ack, "acknowledged_by", None) else None,
        "waived_at": created.isoformat() if created else None,
    }


async def load_active_waivers(
    db: AsyncSession, project_id: UUID, year: int | None,
) -> dict[tuple[str, str], dict[str, Any]]:
    """本项目本年度生效的证据放行：``{(声明键, 证据类型): 放行}``；年度未知时没有放行。"""
    if year is None:
        return {}
    rows = (await db.execute(
        sa.select(GateAcknowledgement).where(
            GateAcknowledgement.project_id == project_id,
            GateAcknowledgement.year == year,
            GateAcknowledgement.revoked_at.is_(None),
            GateAcknowledgement.check_name.startswith(CHECK_PREFIX),
        ).order_by(GateAcknowledgement.created_at)
    )).scalars().all()
    out: dict[tuple[str, str], dict[str, Any]] = {}
    for ack in rows:
        parsed = parse_check_name(ack.check_name)
        if parsed is not None and _is_issued_waiver(ack):  # 不是本服务写入的（伪造 / 通用端点写的）一律忽略
            out[parsed] = waiver_projection(ack)
    return out


async def _partner_role(db: AsyncSession, user: Any, project_id: UUID) -> str:
    """合伙人级判定；返回授予放行权限的那个角色（记入放行记录）。

    项目委派是合伙人 / 签字合伙人 ⇒ 记项目角色；否则凭系统管理员 / 系统合伙人放行 ⇒ 记系统角色
    （原先 ``project_role or system_role``：系统合伙人在本项目委派为经理时记成 manager）。
    """
    from app.services.project_permissions import resolve_project_context

    ctx = await resolve_project_context(db, user, project_id)
    if ctx.project_role in _PARTNER_PROJECT_ROLES:
        return str(ctx.project_role)
    if ctx.system_role in _PARTNER_SYSTEM_ROLES:
        return str(ctx.system_role)
    raise EvidenceWaiverError(
        403, "EVIDENCE_WAIVER_PARTNER_REQUIRED", "证据放行只允许项目合伙人、签字合伙人或管理员操作",
    )


async def can_waive_evidence(db: AsyncSession, user: Any, project_id: UUID) -> bool:
    """当前用户能否在本项目放行证据：底稿附件视图下发给前端，放行按钮只认它。

    与写路径同一实现：路由 ``_gate_waiver_target`` 的项目编辑权限 ``assert_project_permission(..., "edit")``
    （含归档 423）→ ``_resolve_target`` 里的 ``_partner_role``。只把这两步的拒绝收敛成 False，其他异常照常上抛。
    """
    from app.deps import assert_project_permission

    try:
        await assert_project_permission(db, user, project_id, "edit")
        await _partner_role(db, user, project_id)
    except EvidenceWaiverError:
        return False
    except HTTPException as exc:
        if 400 <= exc.status_code < 500:  # 403 权限不足 / 423 已归档 / 404 项目不存在
            return False
        raise
    return True


async def _resolve_target(
    db: AsyncSession, user: Any, project_id: UUID, wp_id: UUID, evidence_type: str,
) -> tuple[str, str, str, int]:
    """返回（底稿编码, 声明键, 操作角色, 审计年度）；底稿不在本项目 404，未声明该类 422。"""
    from app.models.workpaper_models import WorkingPaper, WpIndex
    from app.services.project_audit_year import fetch_project_audit_year
    from app.services.workpaper_evidence_requirements import (
        load_evidence_requirements_config_strict,
        requirement_key_for,
    )

    wp_code = (await db.execute(
        sa.select(WpIndex.wp_code)
        .join(WorkingPaper, WorkingPaper.wp_index_id == WpIndex.id)
        .where(
            WorkingPaper.id == wp_id,
            WorkingPaper.project_id == project_id,
            WorkingPaper.is_deleted == sa.false(),
        )
    )).scalar_one_or_none()
    if not wp_code:
        raise EvidenceWaiverError(404, "WORKPAPER_NOT_FOUND", "底稿不存在")
    role = await _partner_role(db, user, project_id)
    cfg = load_evidence_requirements_config_strict()
    key = requirement_key_for(wp_code, cfg)
    if key is None or evidence_type not in {row["type"] for row in cfg.get(key, [])}:
        raise EvidenceWaiverError(422, "EVIDENCE_TYPE_NOT_DECLARED", "该底稿没有声明这类证据")
    year = await fetch_project_audit_year(db, project_id)
    if year is None:
        raise EvidenceWaiverError(422, "PROJECT_AUDIT_YEAR_MISSING", "项目未设置审计年度，不能放行证据")
    return wp_code, key, role, year


async def _group_has_confirmations(
    db: AsyncSession,
    project_id: UUID,
    key: str,
    *,
    wp_codes: Iterable[str | None] | None = None,
    cfg: dict[str, list[dict[str, str]]] | None = None,
) -> bool:
    """声明组内任一工作簿登记了函证 ⇒ True（放行按组生效，组可跨多个工作簿，如 E1 / E1A）。

    放行写路径（``create_waiver`` 拒绝放行函证）与就绪度读路径（``evidence_readiness`` 判 ``waivable``、
    是否认放行）共用这一个判定。取本项目未删除、声明键等于 ``key`` 的底稿编码，按 ``workbook_code_of`` 去重成
    工作簿，每个工作簿取一个代表编码调 ``confirmation_breakdown``（原先只看被放行那张底稿所在的工作簿）。
    ``wp_codes`` / ``cfg``：读路径传评估上下文里已有的本项目底稿编码与声明配置，省掉重复查询；不传就现查。
    """
    from app.models.workpaper_models import WorkingPaper, WpIndex
    from app.services.confirmation_evidence_status import confirmation_breakdown, workbook_code_of
    from app.services.workpaper_evidence_requirements import (
        load_evidence_requirements_config_strict,
        requirement_key_for,
    )

    if cfg is None:
        cfg = load_evidence_requirements_config_strict()
    if wp_codes is None:
        wp_codes = (await db.execute(
            sa.select(WpIndex.wp_code)
            .join(WorkingPaper, WorkingPaper.wp_index_id == WpIndex.id)
            .where(WorkingPaper.project_id == project_id, WorkingPaper.is_deleted == sa.false())
        )).scalars().all()
    books: dict[str, str] = {}
    for code in sorted(c for c in wp_codes if c):
        if requirement_key_for(code, cfg) == key:
            books.setdefault(workbook_code_of(code), code)
    for code in books.values():
        if await confirmation_breakdown(db, project_id, code) is not None:
            return True
    return False


async def create_waiver(
    db: AsyncSession,
    *,
    user: Any,
    project_id: UUID,
    wp_id: UUID,
    evidence_type: str,
    kind: str,
    reason: str,
) -> dict[str, Any]:
    from app.services import gate_acknowledgement_service as acks

    if kind not in KIND_LABELS:
        raise EvidenceWaiverError(422, "EVIDENCE_WAIVER_KIND_INVALID", "放行方式只能是线下留存或不适用")
    _, key, role, year = await _resolve_target(db, user, project_id, wp_id, evidence_type)
    if evidence_type == "confirmation" and await _group_has_confirmations(db, project_id, key):
        raise EvidenceWaiverError(
            422, "EVIDENCE_WAIVER_NOT_ALLOWED",
            "本组底稿已登记函证，按逐笔回函或替代程序判定，不能放行",
        )
    text = (reason or "").strip()
    if len(text) < MIN_REASON_CHARS:
        raise EvidenceWaiverError(422, "WAIVER_REASON_TOO_SHORT", f"放行理由至少需要 {MIN_REASON_CHARS} 个字")
    name = check_name_for(key, evidence_type)
    await acks.acknowledge(
        db,
        project_id=project_id,
        year=year,
        check_name=name,
        branch_id=kind,
        status=WAIVED_STATUS,
        result_fingerprint=waiver_fingerprint(name, kind),
        reason=text,
        user_id=user.id,
        user_role=role,
    )
    waivers = await load_active_waivers(db, project_id, year)
    return {"requirement_key": key, "evidence_type": evidence_type, "waiver": waivers.get((key, evidence_type))}


async def revoke_waiver(
    db: AsyncSession, *, user: Any, project_id: UUID, wp_id: UUID, evidence_type: str,
) -> dict[str, Any]:
    from app.services import gate_acknowledgement_service as acks

    _, key, _, year = await _resolve_target(db, user, project_id, wp_id, evidence_type)
    rows = (await db.execute(
        sa.select(GateAcknowledgement.id).where(
            GateAcknowledgement.project_id == project_id,
            GateAcknowledgement.year == year,
            GateAcknowledgement.check_name == check_name_for(key, evidence_type),
            GateAcknowledgement.revoked_at.is_(None),
        )
    )).scalars().all()
    for ack_id in rows:
        await acks.revoke(db, ack_id, user.id)
    return {"requirement_key": key, "evidence_type": evidence_type, "revoked": bool(rows)}
