"""批量数据导出的 v2 增量基线。

基线只记录数据模式下成功计算的 Tab 哈希。生成 ZIP 与持久化刻意分离：
调用方必须在产物成功生成（异步路径还需原子落盘）后，才在自己的事务中持久化。
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Mapping
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm.attributes import flag_modified

from app.models.core import Project

BASELINE_KEY = "_last_bulk_export_manifest"
BASELINE_VERSION = 2
BASELINE_MODE = "data"


@dataclass(frozen=True)
class BaselineUpdate:
    """一次成功数据导出计算出的哈希增量。"""

    exported_at: str
    file_hashes: Mapping[str, str]


def data_baseline_hashes(wizard_state: object) -> dict[str, str]:
    """读取有效 v2 data-only 基线；旧版、模板或损坏记录均视为无基线。"""
    if not isinstance(wizard_state, dict):
        return {}
    payload = wizard_state.get(BASELINE_KEY)
    if not isinstance(payload, dict):
        return {}
    if payload.get("version") != BASELINE_VERSION or payload.get("mode") != BASELINE_MODE:
        return {}
    hashes = payload.get("file_hashes")
    if not isinstance(hashes, dict):
        return {}
    return {
        addr_id: digest
        for addr_id, digest in hashes.items()
        if isinstance(addr_id, str)
        and addr_id
        and isinstance(digest, str)
        and digest
    }


async def load_data_baseline(
    db: AsyncSession,
    project_id: UUID,
) -> dict[str, str]:
    """加载当前项目的有效数据基线，不锁行、不修改状态。"""
    project = await db.get(Project, project_id)
    if project is None:
        raise LookupError("项目不存在，无法读取批量导出增量基线")
    return data_baseline_hashes(project.wizard_state)


def merge_incremental_baseline(
    wizard_state: object,
    update: BaselineUpdate,
) -> tuple[dict, dict[str, str]]:
    """纯逻辑累计合并，返回新的 wizard_state 与完整哈希集合。"""
    new_hashes = dict(update.file_hashes)
    if not new_hashes:
        raise ValueError("批量数据导出没有可登记的 Tab 哈希")
    if wizard_state is None:
        merged_state: dict = {}
    elif isinstance(wizard_state, dict):
        merged_state = deepcopy(wizard_state)
    else:
        raise ValueError("项目向导状态格式异常，无法安全保存增量导出基线")

    merged_hashes = data_baseline_hashes(merged_state)
    merged_hashes.update(new_hashes)
    merged_state[BASELINE_KEY] = {
        "version": BASELINE_VERSION,
        "mode": BASELINE_MODE,
        "exported_at": update.exported_at,
        "file_hashes": merged_hashes,
    }
    return merged_state, merged_hashes


async def persist_incremental_baseline(
    db: AsyncSession,
    project_id: UUID,
    update: BaselineUpdate,
) -> dict[str, str]:
    """锁定项目行并累计合并 v2 基线，只 flush，不 commit。

    ``populate_existing`` 强制覆盖 session identity map 中的旧快照，避免路由前置读取
    Project 后仍用陈旧 ``wizard_state`` 覆盖其他事务刚提交的键。
    """
    statement = (
        select(Project)
        .where(Project.id == project_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    project = (await db.execute(statement)).scalar_one_or_none()
    if project is None:
        raise LookupError("项目不存在，无法保存批量导出增量基线")

    wizard_state, merged_hashes = merge_incremental_baseline(
        project.wizard_state,
        update,
    )
    project.wizard_state = wizard_state
    flag_modified(project, "wizard_state")
    await db.flush()
    return merged_hashes
