"""voucher 真实账套 PG 用例共用：按项目名找项目、识别凭证字丢失的账套。

项目会被删除重建（2026-12 起旧 UUID 全部失效，用例静默跳过），所以按名字片段找，不写死 UUID。
"""
from __future__ import annotations

import uuid

import pytest
import sqlalchemy as sa


async def project_by_name(db, needle: str) -> uuid.UUID:
    rows = (await db.execute(sa.text(
        "SELECT id FROM projects WHERE name LIKE :n AND NOT coalesce(is_deleted, false)"), {"n": f"%{needle}%"}
    )).scalars().all()
    if len(rows) != 1:
        pytest.skip(f"名字含「{needle}」的未删除项目应恰好 1 个，实得 {len(rows)} 个（数据依赖）")
    return rows[0]


async def skip_if_voucher_type_lost(db, dataset_id, who: str) -> None:
    """凭证字列被别的列顶掉时（整套账一个凭证字，真值在 raw_extra._discarded_mappings），跳过依赖凭证字的用例。"""
    n_types, discarded = (await db.execute(sa.text(
        "SELECT count(DISTINCT voucher_type), bool_or(raw_extra->'_discarded_mappings' ? 'voucher_type') "
        "FROM tb_ledger WHERE dataset_id = :d AND NOT is_deleted"), {"d": dataset_id})).one()
    if n_types <= 1 and discarded:
        pytest.skip(
            f"{who} 现行账套的凭证字被「账簿类型」列顶掉（整套账只有一个凭证字，真值在 raw_extra），"
            "同日同号的不同凭证被并成一张；按修复后的列识别重导后才有混凭证字数据"
        )
