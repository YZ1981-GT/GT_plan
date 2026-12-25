"""D1 附注 Word 导出只读确认快照与版本令牌。"""
from __future__ import annotations

import base64
import copy
import hashlib
import hmac
import json
import logging
import time
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from types import SimpleNamespace
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.core import Project
from app.models.report_models import DisclosureNote
from app.schemas.export_unit_policy import ExportUnitPolicy, build_policy
from app.services.d1_note_table_consistency import (
    check_d1_note_table_consistency,
    d1_note_section,
    with_cross_source_checks,
)
from app.services.note_content_digest import note_content_digest
from app.services.note_section_catalog import normalize_report_scope, normalize_template_type

logger = logging.getLogger(__name__)

_CONFIRMATION_TTL_SECONDS = 600
_CONFIRMATION_REQUIRED = "D1_NOTE_EXPORT_CONFIRMATION_REQUIRED"
_CONFIRMATION_STALE = "D1_NOTE_EXPORT_CONFIRMATION_STALE"
#: 快照副本要带上 Word 导出链路读到的全部附注列（守卫 test_d1_note_export_confirmation）：
#: 少了 section_id，模板块按 section_id 兜底认领附注失效，交付件静默少章节（2026-12-24 重药安徽少 12 节）
_NOTE_FIELDS = (
    "id", "note_section", "section_title", "sort_order", "text_content", "table_data",
    "guidance_text", "source_template", "status", "is_empty", "updated_at", "is_deleted",
    "section_id",
)


@dataclass(frozen=True)
class D1NoteExportSnapshot:
    project: SimpleNamespace
    notes: list[SimpleNamespace]
    unit_policy: ExportUnitPolicy
    digest: str
    d1_applicable: bool
    d1_findings: list[dict[str, Any]]


def _canonical(value: Any) -> Any:
    if isinstance(value, Enum):
        return _canonical(value.value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (UUID, Decimal)):
        return str(value)
    if isinstance(value, dict):
        return {str(key): _canonical(item) for key, item in sorted(value.items(), key=lambda pair: str(pair[0]))}
    if isinstance(value, (list, tuple)):
        return [_canonical(item) for item in value]
    return value


def _signing_key() -> bytes:
    from app.core.config import settings

    key = settings.JWT_SECRET_KEY.encode("utf-8")
    if not key:
        raise RuntimeError("JWT_SECRET_KEY must be configured for export confirmation")
    return key


def _encode(claims: dict[str, Any]) -> str:
    raw = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode("utf-8")
    payload = base64.urlsafe_b64encode(raw).rstrip(b"=")
    signature = hmac.new(_signing_key(), payload, hashlib.sha256).digest()
    return f"{payload.decode('ascii')}.{base64.urlsafe_b64encode(signature).rstrip(b'=').decode('ascii')}"


def _decode(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    payload_text, signature_text = token.split(".", 1)
    try:
        payload = payload_text.encode("ascii")
        signature = base64.urlsafe_b64decode(signature_text + "=" * (-len(signature_text) % 4))
        expected = hmac.new(_signing_key(), payload, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            return None
        raw = base64.urlsafe_b64decode(payload_text + "=" * (-len(payload_text) % 4))
        claims = json.loads(raw)
    except (ValueError, UnicodeError, json.JSONDecodeError):
        return None
    if not isinstance(claims, dict):
        return None
    expires_at = claims.get("expires_at")
    if not isinstance(expires_at, int) or expires_at <= int(time.time()):
        return None
    return claims


def _scope_claims(
    *, project_id: UUID, user_id: UUID, year: int, entrypoint: str, digest: str,
    selected_sections: list[str] | None, skip_empty: bool, gate_digest: str,
) -> dict[str, Any]:
    return {
        "project_id": str(project_id), "user_id": str(user_id), "year": year,
        "entrypoint": entrypoint, "digest": digest,
        "selected_sections": selected_sections, "skip_empty": skip_empty,
        "gate_digest": gate_digest,
    }


def note_export_gate_digest(consistency: dict[str, Any]) -> str:
    payload = {
        "never_synced": consistency.get("never_synced") or [],
        "stale": consistency.get("stale") or [],
        "d1_findings": consistency.get("d1_findings") or [],
    }
    encoded = json.dumps(_canonical(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


# D1-1 审定表「本期确认无业务（金额为 0）」标记（D-2，R1.5）：读法下沉到公式中心小模块，公式中心勾稽与本处共用
from app.services.formula_hub.d1_zero_confirmation import D1_ZERO_CONFIRMED_ITEM, d1_zero_confirmed  # noqa: E402,F401


async def _read_d1_1_net(
    db: AsyncSession, project_id: UUID, flags: dict[str, Any] | None = None,
) -> tuple[dict[str, float] | None, str | None]:
    """D1-1 净值小计审定（期末 / 期初）。审定表全零时：已勾选「本期确认无业务」⇒ 0 是已确认值，参与对照；
    未勾选 ⇒ 与「还没填」无法区分，按缺数报。勾选了但审定表有金额 ⇒ 照常用金额，并在 ``flags`` 记矛盾
    （``d1_1_zero_confirmed`` / ``d1_1_zero_conflict``，供同期对照出提示、进确认摘要；不自动清除标记）。
    """
    from app.services.formula_hub import linkage_d1, linkage_fcycle
    from app.services.formula_hub.d1_disclosure_extract import adjudication_net_amounts, adjudication_totals

    wp_ids = await linkage_fcycle.find_wp_ids(db, project_id, "D1")
    if len(wp_ids) != 1:
        return None, "项目没有 D1 底稿" if not wp_ids else "项目有多张 D1 底稿，无法确定取哪一张"
    responses = await linkage_d1._read_responses(db, wp_ids[0])
    confirmed = d1_zero_confirmed(responses)
    nets = adjudication_net_amounts(responses) if responses else None
    conflict = confirmed and nets is not None  # 有数（hasData）却勾了无业务
    if nets is None and confirmed:
        # hasData 只看原值与坏账未审、原值审定；坏账只有调整时净额仍可能非零，按实算
        totals = adjudication_totals(responses)
        nets = {col: totals["grossTotal"][col] - totals["provisionTotal"][col]
                for col in ("currentAudited", "priorAudited")}
        conflict = any(abs(v) >= 0.005 for v in nets.values())
    if flags is not None:
        flags["d1_1_zero_confirmed"] = confirmed
        flags["d1_1_zero_conflict"] = conflict
    if nets is None:
        return None, "D1-1 审定表还没有数"
    return {"期末": nets["currentAudited"], "期初": nets["priorAudited"]}, None


async def _read_tb_net(db: AsyncSession, project_id: UUID, year: int) -> tuple[dict[str, float | None] | None, str | None]:
    from app.services.formula_hub.d1_disclosure_extract import TB_CODES, tb_net_amounts
    from app.services.formula_push.bindings.note_direct import code_note_rows
    from app.services.formula_push.sources import load_tb_audited

    tb = await load_tb_audited(db, project_id, year, TB_CODES)
    if not tb.available:
        return None, "本年度试算表没有数据"
    nets = tb_net_amounts(code_note_rows("D1", "应收票据", TB_CODES, tb.tb_data, None))
    values = {"期末": nets["ending"], "期初": nets["opening"]}
    return values, None if all(v is not None for v in values.values()) else "试算表没有 1121 科目"


async def _read_bs_net(db: AsyncSession, project_id: UUID, year: int) -> tuple[dict[str, Decimal | None] | None, str | None]:
    """报表引擎已存的资产负债表应收票据行（本期 = 期末、上期 = 期初）；只读，不触发生成。

    行次取 D1 科目定位同一常量（``D1_REPORT_ROW_CODE``），并核对行名确为「应收票据」（种子里有准则把同一行次给了
    别的项目）。过期按 ``report_freshness.is_flag_stale``（已标过期或计算版本不是当前版本）判，过期 / 计算失败 / 留空都
    不拿来比。shortcut: 不比生成时公式与当前生效公式（逐行读者的第三条判据要读报表定义），定义写入出口已同事务标过期。
    """
    from app.models.report_models import FinancialReport, FinancialReportType
    from app.services import report_freshness
    from app.services.d_cycle_extraction.d1_account_resolver import D1_REPORT_ROW_CODE as code

    row = (await db.execute(sa.select(FinancialReport).where(
        FinancialReport.project_id == project_id, FinancialReport.year == year,
        FinancialReport.report_type == FinancialReportType.balance_sheet,
        FinancialReport.row_code == code, FinancialReport.is_deleted == sa.false(),
    ))).scalars().first()
    if row is None:
        return None, f"本年度资产负债表没有 {code} 行（报表未生成）"
    if "".join(str(row.row_name or "").split()) != "应收票据":
        return None, f"资产负债表 {code} 行是「{row.row_name}」，不是应收票据"
    if report_freshness.is_flag_stale(row):
        key = "marked" if report_freshness.is_marked_stale(row) else "calc_version"
        return None, f"资产负债表 {code} 已过期（{report_freshness.STALE_REASONS[key]}），请重新生成报表后核对"
    if row.calc_error:
        return None, f"资产负债表 {code} 计算失败：{row.calc_error}"
    values = {"期末": row.current_period_amount, "期初": row.prior_period_amount}
    if any(v is None for v in values.values()):
        return values, f"资产负债表 {code} 留空：{row.blank_reason}" if row.blank_reason else f"资产负债表 {code} 该期没有金额"
    return values, None


async def load_d1_cross_sources(db: AsyncSession, project_id: UUID, year: int) -> dict[str, Any]:
    """只读取同期对照来源：D1-1 净值小计审定、试算表 1121−1231-01 净额、资产负债表应收票据行（期末 / 期初）。

    各自在保存点内读：PG 上一条 SQL 失败会让整个事务 aborted，不能连累随后的渲染。读不到记原因，不当零。
    """
    out: dict[str, Any] = {}
    # d1_1_zero_confirmed / d1_1_zero_conflict 是标量：进确认摘要（改勾选 ⇒ 令牌失效），矛盾由同期对照出提示
    for key, read, label in (("d1_1", lambda: _read_d1_1_net(db, project_id, out), "D1-1 审定表"),
                             ("tb", lambda: _read_tb_net(db, project_id, year), "试算表"),
                             ("bs", lambda: _read_bs_net(db, project_id, year), "资产负债表")):
        try:
            async with db.begin_nested():
                values, reason = await read()
        except Exception as exc:  # noqa: BLE001 —— 读不到按缺失处理，finding 为 unknown，不放行为一致
            logger.warning("D1 附注导出核对：读取%s失败 project=%s: %s", label, project_id, exc)
            values, reason = None, f"读取{label}失败，无法核对"
        out[key], out[f"{key}_reason"] = values, reason
    return out


async def capture_d1_note_export_snapshot(
    db: AsyncSession,
    *, project_id: UUID, year: int, entrypoint: str,
    selected_sections: list[str] | None = None, skip_empty: bool = False,
) -> D1NoteExportSnapshot:
    """单条只读查询捕获 Project、附注和金额单位，供勾稽及同次 Word 渲染共用。"""
    stmt = (
        sa.select(Project, DisclosureNote)
        .outerjoin(
            DisclosureNote,
            sa.and_(
                DisclosureNote.project_id == Project.id,
                DisclosureNote.year == year,
                DisclosureNote.is_deleted == sa.false(),
            ),
        )
        .where(Project.id == project_id, Project.is_deleted == sa.false())
        .order_by(DisclosureNote.sort_order.asc().nulls_last(), DisclosureNote.note_section)
        .execution_options(populate_existing=True)
    )
    rows = list((await db.execute(stmt)).all())
    if not rows:
        raise HTTPException(status_code=404, detail="项目不存在")
    project_fields = ("id", "template_type", "report_scope", "amount_unit", "wizard_state", "client_name", "name")
    project = SimpleNamespace(**{
        field: copy.deepcopy(getattr(rows[0][0], field, None)) for field in project_fields
    })
    # 保存点回滚会使 ORM 过期，渲染必须消费独立的已检查副本。
    notes = [SimpleNamespace(**{
        field: copy.deepcopy(getattr(row[1], field, None)) for field in _NOTE_FIELDS
    }) for row in rows if row[1] is not None]
    template = normalize_template_type(project.template_type)
    report_scope = normalize_report_scope(project.report_scope)
    unit = project.amount_unit if project.amount_unit in {"yuan", "qian", "wan"} else "yuan"
    unit_policy = build_policy(project.id, unit)
    d1_code = d1_note_section(template)
    d1_applicable = report_scope == "standalone" and (
        not selected_sections or d1_code in selected_sections
    )
    d1_findings: list[dict[str, Any]] = []
    cross_sources: dict[str, Any] | None = None
    if d1_applicable:
        d1_notes = [note for note in notes if note.note_section == d1_code]
        if len(d1_notes) != 1:
            reason = "缺少应收票据附注章节，无法核对。" if not d1_notes else "应收票据附注章节重复，无法核对。"
            d1_findings = [{
                "note_section": d1_code, "period": "期初及期末",
                "main_table": "应收票据主表", "category_table": "按计提方法分类表",
                "metric": "勾稽查询", "status": "unknown", "reason": reason,
            }]
        else:
            note = d1_notes[0]
            status = getattr(note.status, "value", note.status)
            if not note.is_empty and status != "not_applicable":
                cross_sources = await load_d1_cross_sources(db, project.id, year)
                d1_findings = with_cross_source_checks(
                    check_d1_note_table_consistency(note.table_data, template, d1_code),
                    note.table_data, template, d1_code, cross_sources,
                )

    payload = {
        "project": {
            "id": project.id, "template_type": project.template_type,
            "report_scope": project.report_scope, "amount_unit": project.amount_unit,
        },
        "year": year, "entrypoint": entrypoint,
        "selected_sections": selected_sections, "skip_empty": skip_empty,
        "notes": [
            {**{field: getattr(note, field, None) for field in _NOTE_FIELDS if field not in {"text_content", "table_data"}},
             "content_digest": note_content_digest(note.text_content, note.table_data)}
            for note in notes
        ],
    }
    if cross_sources is not None:
        # 试算表或 D1-1 变了，已发的确认令牌必须失效（金额按分取整，浮点尾数不影响令牌）
        payload["d1_cross_sources"] = {
            key: {period: None if v is None else f"{float(v):.2f}" for period, v in value.items()}
            if isinstance(value, dict) else value
            for key, value in cross_sources.items()
        }
    encoded = json.dumps(_canonical(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(encoded.encode("utf-8")).hexdigest()
    return D1NoteExportSnapshot(
        project=project, notes=notes, unit_policy=unit_policy, digest=digest,
        d1_applicable=d1_applicable, d1_findings=d1_findings,
    )


def _confirmation_detail(
    snapshot: D1NoteExportSnapshot,
    *,
    user_id: UUID,
    year: int,
    entrypoint: str,
    selected_sections: list[str] | None,
    skip_empty: bool,
    gate_digest: str,
    stale: bool,
    consistency: dict[str, Any] | None = None,
) -> dict[str, Any]:
    claims = _scope_claims(
        project_id=snapshot.project.id,
        user_id=user_id,
        year=year,
        entrypoint=entrypoint,
        digest=snapshot.digest,
        selected_sections=selected_sections,
        skip_empty=skip_empty,
        gate_digest=gate_digest,
    )
    claims["expires_at"] = int(time.time()) + _CONFIRMATION_TTL_SECONDS
    detail = {
        "error_code": _CONFIRMATION_STALE if stale else _CONFIRMATION_REQUIRED,
        "message": "附注数据或勾稽结果已变化，请核对当前内容后重新确认。" if stale else "请先核对当前 D1 勾稽结果并确认导出。",
        "confirmation_token": _encode(claims),
        "snapshot_digest": snapshot.digest,
        "d1_applicable": snapshot.d1_applicable,
        "d1_findings": snapshot.d1_findings,
    }
    if consistency is not None:
        detail.update({key: consistency.get(key) for key in ("never_synced", "stale")})
    return detail


def confirmation_matches(
    snapshot: D1NoteExportSnapshot,
    *, project_id: UUID,
    user_id: UUID,
    year: int,
    entrypoint: str,
    confirmation_token: str | None,
    selected_sections: list[str] | None = None,
    skip_empty: bool = False,
    gate_digest: str = "",
) -> bool:
    if not confirmation_token:
        return False
    claims = _decode(confirmation_token)
    expected = _scope_claims(
        project_id=project_id, user_id=user_id, year=year, entrypoint=entrypoint,
        digest=snapshot.digest, selected_sections=selected_sections,
        skip_empty=skip_empty, gate_digest=gate_digest,
    )
    return claims is not None and all(claims.get(key) == value for key, value in expected.items())


def confirmation_error(
    snapshot: D1NoteExportSnapshot,
    *, project_id: UUID, user_id: UUID, year: int, entrypoint: str,
    confirmation_token: str | None, selected_sections: list[str] | None = None,
    skip_empty: bool = False, gate_digest: str = "",
    consistency: dict[str, Any] | None = None,
) -> HTTPException:
    stale = bool(confirmation_token)
    return HTTPException(
        status_code=409,
        detail=_confirmation_detail(
            snapshot, user_id=user_id, year=year, entrypoint=entrypoint,
            selected_sections=selected_sections, skip_empty=skip_empty,
            gate_digest=gate_digest, stale=stale, consistency=consistency,
        ),
    )


def require_d1_note_export_confirmation(
    snapshot: D1NoteExportSnapshot,
    *,
    project_id: UUID,
    user_id: UUID,
    year: int,
    entrypoint: str,
    confirmation_token: str | None,
    selected_sections: list[str] | None = None,
    skip_empty: bool = False,
    gate_digest: str = "",
) -> D1NoteExportSnapshot:
    """验证签名令牌绑定的项目、范围、当前已存数据和导出前 gate 版本。"""
    if not confirmation_matches(
        snapshot, project_id=project_id, user_id=user_id, year=year,
        entrypoint=entrypoint, confirmation_token=confirmation_token,
        selected_sections=selected_sections, skip_empty=skip_empty,
        gate_digest=gate_digest,
    ):
        raise confirmation_error(
            snapshot, project_id=project_id, user_id=user_id, year=year,
            entrypoint=entrypoint, confirmation_token=confirmation_token,
            selected_sections=selected_sections, skip_empty=skip_empty,
            gate_digest=gate_digest,
        )
    return snapshot


def make_confirmation_token(
    snapshot: D1NoteExportSnapshot,
    *, user_id: UUID, year: int, entrypoint: str,
    selected_sections: list[str] | None = None, skip_empty: bool = False,
    gate_digest: str = "",
) -> str:
    claims = _scope_claims(
        project_id=snapshot.project.id, user_id=user_id, year=year,
        entrypoint=entrypoint, digest=snapshot.digest,
        selected_sections=selected_sections, skip_empty=skip_empty,
        gate_digest=gate_digest,
    )
    claims["expires_at"] = int(time.time()) + _CONFIRMATION_TTL_SECONDS
    return _encode(claims)


__all__ = [
    "D1NoteExportSnapshot", "capture_d1_note_export_snapshot",
    "confirmation_error", "confirmation_matches", "make_confirmation_token",
    "note_export_gate_digest", "require_d1_note_export_confirmation",
]
