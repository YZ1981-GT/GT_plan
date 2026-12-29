"""底稿证据就绪度的唯一事实来源。

展示、QC、签发和归档只能把这里的四态映射成自己的严重度，不能重新以“附件数 > 0”
等近似条件判断。``unknown`` 表示本次无法证明就绪，不等于无声明或已满足。

判定口径（spec attachment-evidence-policy-closure）：
- 同一项目里命中同一个声明键的底稿算一组，组内任一张提供某类证据，整组这一类都算满足（ADR-AEP-02）；
- 必传项未满足且未放行 ⇒ ``not_ready``（阻断签字、导出包、归档）；建议项未满足只进 ``warnings``（ADR-AEP-01）；
- 合伙人「线下留存 / 不适用」放行按已处理计（ADR-AEP-03/04）；声明组内任一工作簿登记了函证时，函证要求按
  逐笔判定、不能放行（与放行写路径同一判定 ``workpaper_evidence_waivers._group_has_confirmations``）。
"""
from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any, Literal
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

Status = Literal["ready", "not_ready", "not_declared", "unknown"]
logger = logging.getLogger(__name__)


def _uuid(value: Any) -> UUID:
    return value if isinstance(value, UUID) else UUID(str(value))


def _available(items: Any) -> list[dict[str, Any]]:
    return [row for row in items or () if row.get("state", "available") == "available"]


#: 抽凭样本逐笔缺原始凭证影像的提示（spec voucher-sampling-subject-rules R7.2 / ADR-9）：只提示，不进 missing_types
VOUCHER_SAMPLES_MISSING = "EVIDENCE_VOUCHER_SAMPLES_MISSING"


def voucher_sample_gap(req: dict[str, Any]) -> tuple[int, int] | None:
    """凭证类要求的（登记样本数, 其中没有凭证级证据链接的笔数）；无缺口、已放行或没有登记样本 ⇒ None。"""
    samples = req.get("samples") if req.get("type") == "voucher" else None
    if not isinstance(samples, dict) or req.get("waiver") is not None:
        return None
    total, missing = int(samples.get("total") or 0), int(samples.get("missing") or 0)
    return (total, missing) if missing > 0 else None


@dataclass(frozen=True)
class WorkpaperEvidenceReadiness:
    wp_id: UUID
    project_id: UUID | None
    wp_code: str | None
    wp_name: str | None = None
    assignee: UUID | None = None
    status: Status = "unknown"
    requirements: tuple[dict[str, Any], ...] = ()
    missing_types: tuple[str, ...] = ()
    warnings: tuple[dict[str, Any], ...] = ()
    errors: tuple[dict[str, Any], ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {
            "wp_id": str(self.wp_id),
            "project_id": str(self.project_id) if self.project_id else None,
            "wp_code": self.wp_code,
            "wp_name": self.wp_name,
            "assignee": str(self.assignee) if self.assignee else None,
            "status": self.status,
            "requirements": [dict(row) for row in self.requirements],
            "missing_types": list(self.missing_types),
            "warnings": [dict(row) for row in self.warnings],
            "errors": [dict(row) for row in self.errors],
        }


@dataclass(frozen=True)
class ProjectEvidenceReadiness:
    project_id: UUID
    status: Status
    workpapers: tuple[WorkpaperEvidenceReadiness, ...] = ()
    counts: dict[str, int] = field(default_factory=dict)

    @property
    def blockers(self) -> tuple[WorkpaperEvidenceReadiness, ...]:
        return tuple(row for row in self.workpapers if row.status in {"not_ready", "unknown"})

    def voucher_sample_gaps(self) -> tuple[int, int, list[WorkpaperEvidenceReadiness]]:
        """全项目凭证类要求的抽凭样本（登记数, 缺原始凭证影像数, 有缺口的底稿）；已放行的要求不计。"""
        total = missing = 0
        rows: list[WorkpaperEvidenceReadiness] = []
        for row in self.workpapers:
            for req in row.requirements:
                samples = req.get("samples") if req.get("type") == "voucher" else None
                if not isinstance(samples, dict) or req.get("waiver") is not None:
                    continue
                total += int(samples.get("total") or 0)
                gap = voucher_sample_gap(req)
                if gap is not None:
                    missing += gap[1]
                    rows.append(row)
        return total, missing, rows

    def as_dict(self) -> dict[str, Any]:
        return {
            "project_id": str(self.project_id),
            "status": self.status,
            "counts": dict(self.counts),
            "workpapers": [row.as_dict() for row in self.workpapers],
        }


@dataclass
class _EvidenceContext:
    """一次评估共用的事实：声明配置、本项目底稿编码与声明键、组内附件项、本年度放行、组内是否登记了函证。"""

    cfg: dict[str, list[dict[str, str]]]
    wp_codes: dict[UUID, str | None]
    key_of: dict[UUID, str | None]
    items: dict[UUID, list[dict[str, Any]]]
    waivers: dict[tuple[str, str], dict[str, Any]]
    #: 声明键 → 组内任一工作簿是否登记了函证；用到时才算，一次评估每个组只查一次
    group_confirmations: dict[str, bool] = field(default_factory=dict)
    #: 项目评估预取的抽凭样本逐笔统计（底稿 → samples）；None = 未预取，逐张查（单张评估）
    voucher_samples: dict[UUID, dict[str, Any]] | None = None

    def family(self, key: str) -> list[UUID]:
        return [wid for wid, k in self.key_of.items() if k == key]

    async def group_has_confirmations(self, db: AsyncSession, project_id: Any, key: str) -> bool:
        """与放行写路径同一判定（``workpaper_evidence_waivers._group_has_confirmations``），按声明键缓存。"""
        if key not in self.group_confirmations:
            from app.services.workpaper_evidence_waivers import _group_has_confirmations

            self.group_confirmations[key] = await _group_has_confirmations(
                db, _uuid(project_id), key, wp_codes=self.wp_codes.values(), cfg=self.cfg,
            )
        return self.group_confirmations[key]


class EvidenceReadinessService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def evaluate_workpaper(
        self,
        wp_id: UUID,
        *,
        preloaded_items: list[dict[str, Any]] | None = None,
        wp_meta: dict[str, Any] | None = None,
        context: _EvidenceContext | None = None,
    ) -> WorkpaperEvidenceReadiness:
        """在 SAVEPOINT 中严格判定；任一依赖失败收敛为 ``unknown``。"""
        project_id = wp_meta.get("project_id") if wp_meta else None
        wp_code = wp_meta.get("wp_code") if wp_meta else None
        wp_name = wp_meta.get("wp_name") if wp_meta else None
        assignee = wp_meta.get("assigned_to") if wp_meta else None
        savepoint = None
        try:
            savepoint = await self.db.begin_nested()
            if wp_meta is None:
                wp_meta = await self._load_wp_meta(wp_id)
                if wp_meta is None:
                    raise LookupError("底稿不存在")
            project_id = wp_meta.get("project_id")
            wp_code = wp_meta.get("wp_code")
            wp_name = wp_meta.get("wp_name")
            assignee = wp_meta.get("assigned_to")
            result = await self._evaluate_strict(
                wp_id, wp_meta, preloaded_items=preloaded_items, context=context,
            )
            await savepoint.commit()
            return result
        except Exception as exc:  # 保存点已回滚，正式消费方看到 unknown 而非伪通过
            if savepoint is not None:
                try:
                    await savepoint.rollback()
                except Exception:
                    logger.warning("证据就绪度保存点回滚失败 wp=%s", wp_id, exc_info=True)
            logger.warning("证据就绪度判定失败 wp=%s", wp_id, exc_info=True)
            return WorkpaperEvidenceReadiness(
                wp_id=wp_id,
                project_id=project_id,
                wp_code=wp_code,
                wp_name=wp_name,
                assignee=assignee,
                status="unknown",
                errors=({
                    "error_code": "EVIDENCE_READINESS_UNAVAILABLE",
                    "message": f"证据状态无法判断（{type(exc).__name__}）",
                },),
            )

    async def _load_wp_meta(self, wp_id: UUID) -> dict[str, Any] | None:
        from app.models.core import Project
        from app.models.workpaper_models import WorkingPaper, WpIndex

        row = (await self.db.execute(
            sa.select(
                WorkingPaper.project_id,
                WpIndex.wp_code,
                WpIndex.wp_name,
                WorkingPaper.assigned_to,
                Project.audit_year,
            )
            .join(WpIndex, WpIndex.id == WorkingPaper.wp_index_id)
            .join(Project, Project.id == WorkingPaper.project_id)
            .where(WorkingPaper.id == wp_id, WorkingPaper.is_deleted == sa.false())
        )).first()
        if row is None:
            return None
        return {
            "project_id": row.project_id,
            "wp_code": row.wp_code,
            "wp_name": row.wp_name,
            "assigned_to": row.assigned_to,
            "audit_year": row.audit_year,
        }

    async def _load_context(
        self,
        project_id: UUID,
        cfg: dict[str, list[dict[str, str]]],
        *,
        family_key: str | None = None,
        wp_id: UUID | None = None,
        wp_code: str | None = None,
        skip_own_items: bool = False,
    ) -> _EvidenceContext:
        """本项目底稿编码与声明键 + 附件项 + 本年度放行。

        ``family_key`` 给定（单张评估）只取该组底稿的附件；不给（项目评估）一次取全部已声明底稿的附件。
        """
        from app.models.workpaper_models import WorkingPaper, WpIndex
        from app.services.attachment_service import AttachmentService
        from app.services.attachment_wp_view import collect_items_for_wps
        from app.services.project_audit_year import fetch_project_audit_year
        from app.services.workpaper_evidence_requirements import requirement_key_for
        from app.services.workpaper_evidence_waivers import load_active_waivers

        rows = (await self.db.execute(
            sa.select(WorkingPaper.id, WpIndex.wp_code)
            .join(WpIndex, WpIndex.id == WorkingPaper.wp_index_id)
            .where(WorkingPaper.project_id == project_id, WorkingPaper.is_deleted == sa.false())
        )).all()
        wp_codes: dict[UUID, str | None] = {_uuid(wid): code for wid, code in rows}
        me = _uuid(wp_id) if wp_id is not None else None
        if me is not None:
            wp_codes.setdefault(me, wp_code)
        key_of = {wid: requirement_key_for(code, cfg) for wid, code in wp_codes.items()}
        if family_key is None:
            wanted = [wid for wid, key in key_of.items() if key]
        else:
            wanted = [
                wid for wid, key in key_of.items()
                if key == family_key and not (skip_own_items and wid == me)
            ]
        items = await collect_items_for_wps(AttachmentService(self.db), wanted, strict=True)
        waivers: dict[tuple[str, str], dict[str, Any]] = {}
        if family_key is not None or any(key_of.values()):  # 没有已声明底稿就用不到放行
            year = await fetch_project_audit_year(self.db, project_id)
            waivers = await load_active_waivers(self.db, _uuid(project_id), year)
        voucher_samples = None
        if family_key is None:  # 项目评估：凭证类声明的底稿一次取完样本统计（一键抽凭目录全部声明凭证影像）
            from app.services.voucher_evidence import voucher_sample_breakdowns

            with_voucher = [
                wid for wid in wanted if any(d["type"] == "voucher" for d in cfg[key_of[wid]])
            ]
            voucher_samples = await voucher_sample_breakdowns(self.db, _uuid(project_id), with_voucher)
        return _EvidenceContext(
            cfg=cfg, wp_codes=wp_codes, key_of=key_of, items=items, waivers=waivers,
            voucher_samples=voucher_samples,
        )

    async def _evaluate_strict(
        self,
        wp_id: UUID,
        wp_meta: dict[str, Any],
        *,
        preloaded_items: list[dict[str, Any]] | None,
        context: _EvidenceContext | None = None,
    ) -> WorkpaperEvidenceReadiness:
        from app.services.attachment_wp_view import (
            _apply_confirmation_breakdown,
            _apply_voucher_samples,
        )
        from app.services.workpaper_evidence_requirements import (
            REQUIRED,
            item_satisfies_type,
            load_evidence_requirements_config_strict,
            requirement_key_for,
        )

        project_id = wp_meta["project_id"]
        wp_code = wp_meta.get("wp_code")
        cfg = context.cfg if context is not None else load_evidence_requirements_config_strict()
        key = requirement_key_for(wp_code, cfg)
        if key is None:
            return WorkpaperEvidenceReadiness(
                wp_id=wp_id, project_id=project_id, wp_code=wp_code,
                wp_name=wp_meta.get("wp_name"), assignee=wp_meta.get("assigned_to"),
                status="not_declared",
            )
        if context is None:
            context = await self._load_context(
                project_id, cfg, family_key=key, wp_id=wp_id, wp_code=wp_code,
                skip_own_items=preloaded_items is not None,
            )

        me = _uuid(wp_id)
        own = _available(preloaded_items if preloaded_items is not None else context.items.get(me))
        family = context.family(key)
        if me not in family:
            family.append(me)
        pool = {wid: (own if wid == me else _available(context.items.get(wid))) for wid in family}

        requirements: list[dict[str, Any]] = []
        for decl in cfg[key]:
            evidence_type = decl["type"]
            providers = sorted({
                str(context.wp_codes.get(wid) or "")
                for wid, rows in pool.items()
                if any(item_satisfies_type(row, evidence_type) for row in rows)
            } - {""})
            requirements.append({
                "type": evidence_type,
                "label": decl["label"],
                "level": decl.get("level", REQUIRED),
                "requirement_key": key,
                "satisfied": bool(providers),
                "provided_by": providers,
                "waiver": None,
                "waivable": True,
                "blocking": False,
            })
        await _apply_confirmation_breakdown(
            self.db, wp_id, wp_meta, requirements, strict=True,
        )
        if context.voucher_samples is None:
            await _apply_voucher_samples(
                self.db, wp_id, wp_meta, requirements, strict=True,
            )
        elif me in context.voucher_samples:  # 与 _apply_voucher_samples 同一结果，项目评估已批量取好
            for req in requirements:
                if req["type"] == "voucher":
                    req["samples"] = context.voucher_samples[me]

        # 声明组内任一工作簿登记了函证 ⇒ 函证按逐笔回函 / 替代程序判定，不能放行、也不认已有的放行记录。
        # 与放行写路径同一判定；不能只看 breakdown：它按本底稿所在工作簿加，组可跨多个工作簿（如 E1 / E1A）
        confirmation_locked = any(req["type"] == "confirmation" for req in requirements) and (
            await context.group_has_confirmations(self.db, project_id, key)
        )
        warnings: list[dict[str, Any]] = []
        for req in requirements:
            req["waivable"] = not (confirmation_locked and req["type"] == "confirmation")
            req["waiver"] = context.waivers.get((key, req["type"])) if req["waivable"] else None
            unmet = not req["satisfied"] and req["waiver"] is None
            req["blocking"] = unmet and req["level"] == REQUIRED
            if unmet and not req["blocking"]:
                warnings.append({
                    "evidence_type": req["type"],
                    "error_code": "EVIDENCE_RECOMMENDED_MISSING",
                    "message": f"建议补充：{req['label']}",
                    "blocking": False,
                })
            gap = voucher_sample_gap(req)
            if gap is not None:
                warnings.append({
                    "evidence_type": req["type"],
                    "error_code": VOUCHER_SAMPLES_MISSING,
                    "message": f"抽凭 {gap[0]} 笔中 {gap[1]} 笔没有原始凭证影像",
                    "total": gap[0],
                    "missing": gap[1],
                    "blocking": False,
                })

        missing = [str(req["type"]) for req in requirements if req["blocking"]]
        key_unconfirmed: list[str] = []
        for item in own:
            has_ocr = bool(item.get("ocr_text_length")) or item.get("ocr_status") == "completed"
            if not has_ocr or item.get("ocr_confirmed"):
                continue
            issue = {
                "attachment_id": str(item.get("id") or ""),
                "file_name": str(item.get("file_name") or "未命名附件"),
                "error_code": "EVIDENCE_OCR_UNCONFIRMED",
                "message": "识别结果尚未人工确认",
            }
            if item.get("is_key_evidence"):
                key_unconfirmed.append(str(item.get("id") or ""))
                issue["blocking"] = True
            else:
                issue["blocking"] = False
            warnings.append(issue)

        if key_unconfirmed:
            missing.append("key_evidence_ocr_confirmation")
        status: Status = "not_ready" if missing else "ready"
        return WorkpaperEvidenceReadiness(
            wp_id=wp_id,
            project_id=project_id,
            wp_code=wp_code,
            wp_name=wp_meta.get("wp_name"),
            assignee=wp_meta.get("assigned_to"),
            status=status,
            requirements=tuple(requirements),
            missing_types=tuple(dict.fromkeys(missing)),
            warnings=tuple(warnings),
        )

    async def evaluate_project(self, project_id: UUID) -> ProjectEvidenceReadiness:
        from app.models.core import Project
        from app.models.workpaper_models import WorkingPaper, WpIndex
        from app.services.workpaper_evidence_requirements import load_evidence_requirements_config_strict

        savepoint = None
        try:
            savepoint = await self.db.begin_nested()
            rows = (await self.db.execute(
                sa.select(
                    WorkingPaper.id,
                    WpIndex.wp_code,
                    WpIndex.wp_name,
                    WorkingPaper.assigned_to,
                    Project.audit_year,
                )
                .outerjoin(WpIndex, WpIndex.id == WorkingPaper.wp_index_id)
                .outerjoin(Project, Project.id == WorkingPaper.project_id)
                .where(
                    WorkingPaper.project_id == project_id,
                    WorkingPaper.is_deleted == sa.false(),
                )
                .order_by(WorkingPaper.id)
            )).all()
            context = await self._load_context(project_id, load_evidence_requirements_config_strict())
            await savepoint.commit()
        except Exception as exc:
            if savepoint is not None:
                try:
                    await savepoint.rollback()
                except Exception:
                    logger.warning("项目证据底稿清单保存点回滚失败 project=%s", project_id, exc_info=True)
            logger.warning("项目证据底稿清单读取失败 project=%s", project_id, exc_info=True)
            unknown = WorkpaperEvidenceReadiness(
                wp_id=UUID(int=0), project_id=project_id, wp_code=None, status="unknown",
                errors=({
                    "error_code": "EVIDENCE_READINESS_UNAVAILABLE",
                    "message": f"无法读取项目底稿（{type(exc).__name__}）",
                },),
            )
            return ProjectEvidenceReadiness(
                project_id=project_id, status="unknown", workpapers=(unknown,),
                counts={"unknown": 1},
            )

        results_list: list[WorkpaperEvidenceReadiness] = []
        for row in rows:
            # 底稿索引缺失（孤儿行）走单张加载，收敛为 unknown，不悄悄当成无声明
            meta = None if row.wp_code is None else {
                "project_id": project_id,
                "wp_code": row.wp_code,
                "wp_name": row.wp_name,
                "assigned_to": row.assigned_to,
                "audit_year": row.audit_year,
            }
            results_list.append(await self.evaluate_workpaper(
                row.id, wp_meta=meta, context=context if meta is not None else None,
            ))
        results = tuple(results_list)
        counts = {name: sum(row.status == name for row in results) for name in (
            "ready", "not_ready", "not_declared", "unknown",
        )}
        if counts["unknown"]:
            status: Status = "unknown"
        elif counts["not_ready"]:
            status = "not_ready"
        elif counts["ready"]:
            status = "ready"
        else:
            status = "not_declared"
        return ProjectEvidenceReadiness(
            project_id=project_id, status=status, workpapers=results, counts=counts,
        )
