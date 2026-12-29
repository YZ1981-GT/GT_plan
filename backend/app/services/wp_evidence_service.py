"""底稿证据链管理服务（``evidence_links``：底稿表页 / 单元格 / 行槽位 → 附件 → 页码）

- 链接可带凭证键（凭证检查行的原件按凭证身份挂，spec attachment-voucher-evidence-binding）：同一（底稿, 凭证, 附件,
  位置）只一条，重复请求返回已有的；
- 列表带附件元数据，附件已软删的不返回；
- 新链接只能挂本底稿已有的附件（统一视图任一来源，spec attachment-evidence-intake 需求 3.2）；
- 删除按路径底稿限定；解除整稿关联时连带删除本底稿链接（需求 4.2）；
- 证据充分性检查（必做程序有附件）。
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Iterable
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.attachment_models import Attachment
from app.models.wp_optimization_models import EvidenceLink, WorkpaperProcedure

logger = logging.getLogger(__name__)


class WpEvidenceService:
    """证据链管理服务"""

    def __init__(self, db: AsyncSession):
        self.db = db

    # ─── 查询 ────────────────────────────────────────────────────────────────

    async def list_links(
        self, wp_id: UUID, *, sheet_name: str | None = None, cell_ref: str | None = None,
    ) -> list[dict]:
        """底稿证据链接 + 附件元数据（新→旧）。"""
        stmt = (
            sa.select(EvidenceLink, Attachment)
            .join(Attachment, Attachment.id == EvidenceLink.attachment_id)
            .where(EvidenceLink.wp_id == wp_id, Attachment.is_deleted == sa.false())
            .order_by(EvidenceLink.created_at.desc(), EvidenceLink.id)
        )
        if sheet_name is not None:
            stmt = stmt.where(EvidenceLink.sheet_name == sheet_name)
        if cell_ref is not None:
            stmt = stmt.where(EvidenceLink.cell_ref == cell_ref)
        rows = (await self.db.execute(stmt)).all()
        return [{**self._to_dict(link), "attachment": self._attachment_brief(att)} for link, att in rows]

    async def assert_attachments_in_wp(self, wp: Any, attachment_ids: Iterable[UUID]) -> None:
        """每个附件须未删除、与底稿同项目且已在本底稿（整稿关联 / reference / 证据链接 / 函证挂载），否则 404。"""
        from app.services.attachment_ocr_writeback import is_attachment_linked_to_wp

        for att_id in dict.fromkeys(attachment_ids):
            project_id = (await self.db.execute(
                sa.select(Attachment.project_id).where(Attachment.id == att_id, Attachment.is_deleted == sa.false())
            )).scalar_one_or_none()
            in_wp = project_id == wp.project_id and (
                await is_attachment_linked_to_wp(self.db, att_id, wp.id)
                or await self._confirmation_linked(att_id, wp.id)
            )
            if not in_wp:
                raise HTTPException(status_code=404, detail="附件不存在或不在本底稿，请先上传或在附件面板关联")

    async def _confirmation_linked(self, attachment_id: UUID, wp_id: UUID) -> bool:
        from app.models.confirmation_models import Confirmation, ConfirmationAttachmentLink

        count = (await self.db.execute(
            sa.select(sa.func.count())
            .select_from(ConfirmationAttachmentLink)
            .join(Confirmation, Confirmation.id == ConfirmationAttachmentLink.confirmation_id)
            .where(ConfirmationAttachmentLink.attachment_id == attachment_id, Confirmation.wp_id == wp_id)
        )).scalar()
        return int(count or 0) > 0

    # ─── 创建 ────────────────────────────────────────────────────────────────

    async def create_link(
        self,
        *,
        wp_id: UUID,
        attachment_id: UUID,
        created_by: UUID,
        sheet_name: str | None = None,
        cell_ref: str | None = None,
        page_ref: str | None = None,
        evidence_type: str | None = None,
        check_conclusion: str | None = None,
        voucher_key: str | None = None,
        contract_key: str | None = None,
    ) -> dict:
        """创建单条证据链接（只 flush）。带凭证键/合同键的链接按（底稿, 键, 附件, 位置）幂等。"""
        if voucher_key is not None:
            link, _existed = await self.create_voucher_link(
                wp_id=wp_id, attachment_id=attachment_id, created_by=created_by, voucher_key=voucher_key,
                sheet_name=sheet_name, cell_ref=cell_ref, page_ref=page_ref,
                evidence_type=evidence_type, check_conclusion=check_conclusion,
            )
            return link
        if contract_key is not None:
            link, _existed = await self.create_contract_link(
                wp_id=wp_id, attachment_id=attachment_id, created_by=created_by, contract_key=contract_key,
                sheet_name=sheet_name, cell_ref=cell_ref, page_ref=page_ref,
                evidence_type=evidence_type, check_conclusion=check_conclusion,
            )
            return link
        link = EvidenceLink(
            id=uuid.uuid4(),
            wp_id=wp_id,
            sheet_name=sheet_name,
            cell_ref=cell_ref,
            attachment_id=attachment_id,
            page_ref=page_ref,
            evidence_type=evidence_type,
            check_conclusion=check_conclusion,
            created_by=created_by,
        )
        self.db.add(link)
        await self.db.flush()
        return self._to_dict(link)

    async def _voucher_link(
        self, wp_id: UUID, voucher_key: str, attachment_id: UUID, sheet_name: str | None, cell_ref: str | None,
    ) -> EvidenceLink | None:
        return (await self.db.execute(
            sa.select(EvidenceLink).where(
                EvidenceLink.wp_id == wp_id, EvidenceLink.voucher_key == voucher_key,
                EvidenceLink.attachment_id == attachment_id,
                sa.func.coalesce(EvidenceLink.sheet_name, "") == (sheet_name or ""),
                sa.func.coalesce(EvidenceLink.cell_ref, "") == (cell_ref or ""),
            ).limit(1)
        )).scalar_one_or_none()

    async def create_voucher_link(
        self,
        *,
        wp_id: UUID,
        attachment_id: UUID,
        created_by: UUID,
        voucher_key: str,
        sheet_name: str | None = None,
        cell_ref: str | None = None,
        page_ref: str | None = None,
        evidence_type: str | None = None,
        check_conclusion: str | None = None,
    ) -> tuple[dict, bool]:
        """带凭证键的链接（只 flush）：同一（底稿, 凭证, 附件, 位置）已有 ⇒ 返回已有的（第二项 True）。

        先查再插；并发下撞唯一索引 ``uq_evidence_links_voucher_position`` 时回滚到保存点再读回（spec
        attachment-voucher-evidence-binding 需求 1.3）。
        """
        existing = await self._voucher_link(wp_id, voucher_key, attachment_id, sheet_name, cell_ref)
        if existing is not None:
            return self._to_dict(existing), True
        link = EvidenceLink(
            id=uuid.uuid4(), wp_id=wp_id, sheet_name=sheet_name, cell_ref=cell_ref, attachment_id=attachment_id,
            page_ref=page_ref, evidence_type=evidence_type, check_conclusion=check_conclusion,
            created_by=created_by, voucher_key=voucher_key,
        )
        try:
            async with self.db.begin_nested():
                self.db.add(link)
                await self.db.flush()
        except IntegrityError:
            existing = await self._voucher_link(wp_id, voucher_key, attachment_id, sheet_name, cell_ref)
            if existing is None:
                raise
            return self._to_dict(existing), True
        return self._to_dict(link), False

    # ─── 合同键链接（镜像凭证键，Spec F FEAT-001 F2）────────────────────────

    async def _contract_link(
        self, wp_id: UUID, contract_key: str, attachment_id: UUID, sheet_name: str | None, cell_ref: str | None,
    ) -> EvidenceLink | None:
        return (await self.db.execute(
            sa.select(EvidenceLink).where(
                EvidenceLink.wp_id == wp_id, EvidenceLink.contract_key == contract_key,
                EvidenceLink.attachment_id == attachment_id,
                sa.func.coalesce(EvidenceLink.sheet_name, "") == (sheet_name or ""),
                sa.func.coalesce(EvidenceLink.cell_ref, "") == (cell_ref or ""),
            ).limit(1)
        )).scalar_one_or_none()

    async def create_contract_link(
        self,
        *,
        wp_id: UUID,
        attachment_id: UUID,
        created_by: UUID,
        contract_key: str,
        sheet_name: str | None = None,
        cell_ref: str | None = None,
        page_ref: str | None = None,
        evidence_type: str | None = None,
        check_conclusion: str | None = None,
    ) -> tuple[dict, bool]:
        """带合同键的链接（只 flush）：同一（底稿, 合同, 附件, 位置）已有 ⇒ 返回已有的（第二项 True）。"""
        existing = await self._contract_link(wp_id, contract_key, attachment_id, sheet_name, cell_ref)
        if existing is not None:
            return self._to_dict(existing), True
        link = EvidenceLink(
            id=uuid.uuid4(), wp_id=wp_id, sheet_name=sheet_name, cell_ref=cell_ref, attachment_id=attachment_id,
            page_ref=page_ref, evidence_type=evidence_type, check_conclusion=check_conclusion,
            created_by=created_by, contract_key=contract_key,
        )
        try:
            async with self.db.begin_nested():
                self.db.add(link)
                await self.db.flush()
        except IntegrityError:
            existing = await self._contract_link(wp_id, contract_key, attachment_id, sheet_name, cell_ref)
            if existing is None:
                raise
            return self._to_dict(existing), True
        return self._to_dict(link), False

    async def bind_contract_identity(
        self,
        *,
        wp_id: UUID,
        attachment_id: UUID,
        created_by: UUID,
        contract_key: str,
        sheet_name: str | None = None,
        cell_ref: str | None = None,
        page_ref: str | None = None,
    ) -> tuple[dict, bool]:
        """幂等绑定/改绑合同身份。

        先按 ``(wp, attachment, position)`` 查既有行。找到时原地替换 contract_key，
        清除互斥的 voucher_key，并统一 evidence_type；不存在才新建。这样合同号修订不会
        留下同一位置的旧合同身份。
        """
        existing = (await self.db.execute(
            sa.select(EvidenceLink).where(
                EvidenceLink.wp_id == wp_id,
                EvidenceLink.attachment_id == attachment_id,
                sa.func.coalesce(EvidenceLink.sheet_name, "") == (sheet_name or ""),
                sa.func.coalesce(EvidenceLink.cell_ref, "") == (cell_ref or ""),
            ).order_by(EvidenceLink.created_at, EvidenceLink.id).limit(1)
        )).scalar_one_or_none()
        if existing is not None:
            existing.contract_key = contract_key
            existing.voucher_key = None
            existing.evidence_type = "contract"
            existing.page_ref = page_ref
            await self.db.flush()
            return self._to_dict(existing), True
        return await self.create_contract_link(
            wp_id=wp_id,
            attachment_id=attachment_id,
            created_by=created_by,
            contract_key=contract_key,
            sheet_name=sheet_name,
            cell_ref=cell_ref,
            page_ref=page_ref,
            evidence_type="contract",
        )

    async def batch_link(self, *, wp_id: UUID, created_by: UUID, links: list[dict]) -> list[dict]:
        """批量创建证据链接（字段已由调用方校验）。"""
        return [await self.create_link(wp_id=wp_id, created_by=created_by, **item) for item in links]

    # ─── 删除 ────────────────────────────────────────────────────────────────

    async def delete_link(self, link_id: UUID, *, wp_id: UUID) -> bool:
        """删除属于 ``wp_id`` 的证据链接；不属于 ⇒ False（路由回 404）。"""
        link = (await self.db.execute(
            sa.select(EvidenceLink).where(EvidenceLink.id == link_id, EvidenceLink.wp_id == wp_id)
        )).scalar_one_or_none()
        if link is None:
            return False
        await self.db.delete(link)
        await self.db.flush()
        return True

    async def delete_links_for_attachment(self, wp_id: UUID, attachment_id: UUID) -> int:
        """删除某附件在本底稿的全部证据链接（解除整稿关联时用），返回删除条数。"""
        result = await self.db.execute(
            sa.delete(EvidenceLink).where(EvidenceLink.wp_id == wp_id, EvidenceLink.attachment_id == attachment_id)
        )
        return int(result.rowcount or 0)

    # ─── 充分性检查 ───────────────────────────────────────────────────────────

    async def check_sufficiency(self, wp_id: UUID) -> dict:
        """兼容 API：充分性结论来自四态单一来源，旧计数字段仅作展示。"""
        from app.services.evidence_readiness import EvidenceReadinessService

        proc_q = sa.select(WorkpaperProcedure).where(
            WorkpaperProcedure.wp_id == wp_id,
            WorkpaperProcedure.is_mandatory == True,  # noqa: E712
            WorkpaperProcedure.status != "not_applicable",
        )
        procs = (await self.db.execute(proc_q)).scalars().all()
        total_links = int((await self.db.execute(
            sa.select(sa.func.count()).select_from(EvidenceLink).where(EvidenceLink.wp_id == wp_id)
        )).scalar_one() or 0)
        readiness = await EvidenceReadinessService(self.db).evaluate_workpaper(wp_id)
        warnings: list[dict] = []
        if readiness.status == "unknown":
            warnings.extend(dict(row) for row in readiness.errors)
        elif readiness.status == "not_ready":
            # 只报阻断的必传项：已放行（线下留存 / 不适用）和建议项不算缺
            for requirement in readiness.requirements:
                if requirement.get("blocking"):
                    warnings.append({
                        "type": requirement["type"],
                        "message": f"缺少{requirement['label']}",
                    })
            if "key_evidence_ocr_confirmation" in readiness.missing_types:
                warnings.append({
                    "type": "key_evidence_ocr_confirmation",
                    "message": "关键证据识别结果未人工确认",
                })
        # 建议项未满足 / 抽凭样本缺原始凭证影像：ready / not_ready 都透出为不阻断提示（其他状态的 readiness.warnings 为空）
        from app.services.evidence_readiness import VOUCHER_SAMPLES_MISSING

        warnings.extend(
            {"type": row["evidence_type"], "message": row["message"], "blocking": False}
            for row in readiness.warnings
            if row.get("error_code") in {"EVIDENCE_RECOMMENDED_MISSING", VOUCHER_SAMPLES_MISSING}
        )
        return {
            "wp_id": str(wp_id),
            "status": readiness.status,
            "requirements": [dict(row) for row in readiness.requirements],
            "missing_types": list(readiness.missing_types),
            "total_mandatory": len(procs),
            "total_links": total_links,
            "sufficient": readiness.status in {"ready", "not_declared"},
            "warnings": warnings,
            "errors": [dict(row) for row in readiness.errors],
        }

    # ─── 内部方法 ─────────────────────────────────────────────────────────────

    @staticmethod
    def _attachment_brief(att: Attachment) -> dict:
        return {
            "id": str(att.id),
            "file_name": att.file_name,
            "file_size": att.file_size,
            "file_type": att.file_type,
            "attachment_type": att.attachment_type,
            "ocr_status": att.ocr_status,
            "created_at": att.created_at.isoformat() if att.created_at else None,
        }

    @staticmethod
    def _to_dict(link: EvidenceLink) -> dict:
        return {
            "id": str(link.id),
            "wp_id": str(link.wp_id),
            "sheet_name": link.sheet_name,
            "cell_ref": link.cell_ref,
            "attachment_id": str(link.attachment_id),
            "page_ref": link.page_ref,
            "evidence_type": link.evidence_type,
            "check_conclusion": link.check_conclusion,
            "voucher_key": link.voucher_key,
            "contract_key": link.contract_key,
            "created_by": str(link.created_by),
            "created_at": link.created_at.isoformat() if link.created_at else None,
        }
