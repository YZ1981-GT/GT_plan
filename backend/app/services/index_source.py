"""
IndexSource Protocol + BusinessDataSource + KnowledgeDocSource

可扩展索引源注册表：替代 KnowledgeIndexService._fetch_project_texts 硬编码。
每个 IndexSource 实现一种数据源的文本提取逻辑，注册后由内核统一调度。

设计：
- IndexSource 是 @runtime_checkable Protocol，source_type + fetch_texts
- BusinessDataSource 包装现有 11 类 KnowledgeSourceType 业务数据（行为不变）
- KnowledgeDocSource 读 KnowledgeDocument.content_text 建向量索引
"""

from __future__ import annotations

from typing import Protocol, runtime_checkable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.ai_models import KnowledgeSourceType, DocumentScan
from app.models.audit_platform_models import (
    Adjustment,
    TrialBalance,
)
from app.models.knowledge_models import KnowledgeDocument, KnowledgeFolder


@runtime_checkable
class IndexSource(Protocol):
    """可扩展索引源协议。

    每个实现提供一种数据源的文本提取能力：
    - source_type: 标识源类型的字符串
    - fetch_texts: 异步获取项目下该源的所有文本条目
    """

    source_type: str

    async def fetch_texts(self, project_id: UUID) -> list[tuple[str, str, str]]:
        """返回 [(item_type, item_id, text)]。

        item_type: KnowledgeSourceType 枚举值字符串
        item_id: 源记录 ID（字符串化 UUID）
        text: 待索引的文本内容
        """
        ...


def _enum_value(value: object) -> object:
    """枚举按 ``.value`` 渲染：``f"{AccountCategory.asset}"`` 会输出 ``AccountCategory.asset``，
    把类名噪声写进索引正文，稀释向量语义。非枚举原样返回。"""
    return getattr(value, "value", value)


class BusinessDataSource:
    """业务数据索引源 — 包装现有 KnowledgeSourceType 业务数据。

    行为与原 _fetch_project_texts 完全一致，仅从硬编码提取为注册式。
    实际索引 3 类（DocumentScan / Adjustment 头表 / TrialBalance）；
    AuditReport / AuditFinding 无对应枚举成员，见下方说明。
    Contract 表已在 V231 删除（Spec F FEAT-001），对应索引段一并移除。
    """

    source_type: str = "business_data"

    def __init__(self, db: AsyncSession):
        self._db = db

    async def fetch_texts(self, project_id: UUID) -> list[tuple[str, str, str]]:
        """提取项目下所有业务数据文本，返回 [(source_type_enum, source_id, text)]。

        注意：返回的 tuple 第一个元素是 KnowledgeSourceType 枚举实例（非字符串），
        与原 _fetch_project_texts 行为一致，供 build_index 直接使用。
        """
        texts: list[tuple] = []

        # -- DocumentScan --
        doc_result = await self._db.execute(
            select(DocumentScan).where(
                DocumentScan.project_id == project_id,
                DocumentScan.is_deleted == False,  # noqa: E712
            )
        )
        for doc in doc_result.scalars().all():
            content = (
                f"文档 {getattr(doc, 'file_name', '') or ''}，"
                f"类型 {getattr(doc, 'document_type', '未知')}。"
            )
            texts.append((KnowledgeSourceType.document_scan, doc.id, content))

        # -- Adjustment（调整分录**头表**）--
        # 原实现查 AdjustmentEntry（明细行）却用头表的字段名（entry_description/account_code），
        # 明细行没有这两个字段 ⇒ 每次 build_index 都在这里 AttributeError。
        # 头表的 description 是人工写的调整说明，语义检索价值最高，直接索引头表。
        adj_result = await self._db.execute(
            select(Adjustment).where(
                Adjustment.project_id == project_id,
                Adjustment.is_deleted == False,  # noqa: E712
            )
        )
        for adj in adj_result.scalars().all():
            content = (
                f"调整分录 {adj.adjustment_no}（{_enum_value(adj.adjustment_type)}），"
                f"说明 {adj.description or ''}，"
                f"科目 {adj.account_code or ''} {adj.account_name or ''}，"
                f"借方 {adj.debit_amount or 0}，贷方 {adj.credit_amount or 0}。"
            )
            texts.append((KnowledgeSourceType.adjustment, adj.id, content))

        # -- TrialBalance（四表重构后的字段：standard_account_code / unadjusted_amount 等）--
        tb_result = await self._db.execute(
            select(TrialBalance).where(
                TrialBalance.project_id == project_id,
                TrialBalance.is_deleted == False,  # noqa: E712
            )
        )
        for tb in tb_result.scalars().all():
            content = (
                f"试算表 {tb.year} 年 {tb.company_code}，"
                f"科目 {tb.standard_account_code} {tb.account_name or ''}"
                f"（{_enum_value(tb.account_category)}），"
                f"未审金额 {tb.unadjusted_amount or 0}，"
                f"AJE 调整 {tb.aje_adjustment or 0}，"
                f"RJE 调整 {tb.rje_adjustment or 0}，"
                f"审定金额 {tb.audited_amount or 0}。"
            )
            texts.append((KnowledgeSourceType.trial_balance, tb.id, content))

        # -- AuditReport / AuditFinding -- 暂无对应枚举成员，索引段移除。
        # ``knowledge_source_type_enum`` 只有 trial_balance/journal/auxiliary/contract/
        # document_scan/workpaper/adjustment/elimination/confirmation/review_comment/
        # prior_year_summary/knowledge_doc/address_coordinate，没有 report / finding
        # （Python 枚举与库内 enum 一致）。原代码写 ``KnowledgeSourceType.report`` /
        # ``.finding`` 必抛 AttributeError。要索引这两类，需先加枚举值（迁移）再恢复本段。

        return texts


class KnowledgeDocSource:
    """知识文件索引源 — 读 KnowledgeDocument.content_text 建向量。

    source_type=knowledge_doc，接入 KnowledgeIndexService 内核后，
    用户上传的知识文件即可享受向量语义检索。

    项目关联逻辑：
    - KnowledgeDocument 通过 KnowledgeFolder.project_ids (JSONB) 关联项目
    - 文件夹 access_level=public 的文档对所有项目可见
    - 文件夹 access_level=project_group 的文档仅对 project_ids 中的项目可见
    - 文档级 access_level 可覆盖文件夹级（None 表示继承文件夹）
    """

    source_type: str = "knowledge_doc"

    def __init__(self, db: AsyncSession):
        self._db = db

    async def fetch_texts(self, project_id: UUID) -> list[tuple[str, str, str]]:
        """提取项目可访问的知识文件文本，返回 [(source_type_enum, doc_id, text)]。

        查询逻辑：
        1. 文件夹 access_level=public → 所有文档对该项目可见
        2. 文件夹 access_level=project_group 且 project_ids 包含 project_id → 可见
        3. 文档级 access_level 覆盖文件夹级（public 直接可见，project_group 检查 doc.project_ids）
        4. 只取有 content_text 且未删除的文档
        """
        import sqlalchemy as sa
        from sqlalchemy.orm import aliased

        from app.services.knowledge_access_policy import (
            KnowledgeAccessPolicy,
            KnowledgeResource,
            KnowledgeRetrievalMode,
        )

        texts: list[tuple] = []
        successor = aliased(KnowledgeDocument)

        # 未删除、有内容、所在文件夹未删除、且是版本链最新版的知识文档（join folder 取判权三元组）
        result = await self._db.execute(
            select(
                KnowledgeDocument.id,
                KnowledgeDocument.content_text,
                KnowledgeDocument.access_level,
                KnowledgeDocument.project_ids,
                KnowledgeDocument.created_by,
                KnowledgeFolder.access_level.label("folder_access_level"),
                KnowledgeFolder.project_ids.label("folder_project_ids"),
                KnowledgeFolder.created_by.label("folder_created_by"),
            )
            .join(KnowledgeFolder, KnowledgeDocument.folder_id == KnowledgeFolder.id)
            .where(
                KnowledgeDocument.is_deleted == False,  # noqa: E712
                KnowledgeFolder.is_deleted == False,  # noqa: E712
                KnowledgeDocument.content_text.isnot(None),
                KnowledgeDocument.content_text != "",
                ~sa.exists().where(
                    successor.previous_version_id == KnowledgeDocument.id,
                    successor.is_deleted == sa.false(),
                ),
            )
        )

        for row in result.all():
            # 可见性唯一走单一判定面：project 模式、无用户（索引按项目分区建，不含私有文档）
            if not KnowledgeAccessPolicy.can_retrieve(
                KnowledgeRetrievalMode.project,
                None,
                project_id,
                KnowledgeResource.of_row(row.access_level, row.project_ids, row.created_by),
                KnowledgeResource.of_row(
                    row.folder_access_level, row.folder_project_ids, row.folder_created_by
                ),
            ):
                continue

            texts.append((
                KnowledgeSourceType.knowledge_doc,
                row.id,
                row.content_text,
            ))

        return texts
