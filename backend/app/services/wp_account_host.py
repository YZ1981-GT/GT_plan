"""子编码底稿 → 科目主底稿（spec trim-refresh-sampling-defect-closure R3）。

子编码底稿（如 D2-6 = 「D2-6至D2-13」整册）与科目主底稿（D2）用同一个整册组件时，页面打开子底稿也渲染整个
科目组件，但读写用子底稿自己的 id；一键刷新、一键抽凭、抽凭台账只写主底稿 ⇒ 同一条目存两份、内容分叉。
这里判定打开子底稿时应否转到主底稿，以及子底稿自己存过的数据是否会因此看不到（有就不转，交给用户处理）。
只读。
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any
from uuid import UUID

import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.c_class_trim_profile import INDEX_KEY, account_of_table, is_sheet_code, sheet_trim_key

#: 子底稿条目与主底稿同名条目比对后的状态
MISSING_IN_HOST = "missing_in_host"
DIFFERS = "differs"
STATE_LABELS = {MISSING_IN_HOST: "主底稿没有", DIFFERS: "与主底稿不同"}


@dataclass
class HostInfo:
    wp_id: str
    wp_code: str
    host_wp_id: str | None = None
    host_wp_code: str | None = None
    #: 转到主底稿后定位的页签名（子底稿第一张未裁剪的表）
    sheet: str | None = None
    #: 整册子底稿：转到整册主底稿后选中的整册页签（与子底稿同编码）；数据仍在子底稿名下
    tab: str | None = None
    #: 子底稿存过主底稿没有 / 不同的数据 ⇒ 不转
    blocked: bool = False
    divergent: list[dict[str, Any]] = field(default_factory=list)
    message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def same_account_component(code: str, account: str, overrides: dict[str, str]) -> bool:
    """子编码与科目主编码映射到同一个本科目组件（组件名以科目编码开头：d2-accounts-receivable / h1-fixed-assets）。

    通用组件（audit-sheet / d-form-table …）各册按自己的数据渲染，不转；同科目的另一个组件
    （F2-21~F2-26 监盘册 f2-stocktake-bundle ≠ F2 的 f2-inventory-main）也不转。
    """
    comp = str(overrides.get(code) or "")
    return bool(comp) and comp == overrides.get(account) and comp.lower().startswith(account.lower() + "-")


#: 按页签各存一张底稿的整册组件：整册按 ``wpIdMap[页签编码]`` 读写各子底稿自己的条目与在线编辑文件
#: （``GtB60Bundle.vue`` 的 B60-1 工时表）⇒ 子底稿不算「同组件子底稿」：不并入主底稿、写入不换成主底稿 id
#: （spec trim-review-pending-decisions R1）。打开时转到整册主底稿并选中同编码页签（``HostInfo.tab``，spec
#: trim-review-retro-improvements R1）：子底稿自己的页面没有整册，工时表页签显示「数据尚未导入」。
#: 守卫 ``tests/test_per_sheet_bundle_registry.py`` 按前端组件是否按页签取底稿 id 核对本登记
PER_SHEET_BUNDLES = frozenset({"b60-strategy"})


def is_per_sheet_bundle(code: str, overrides: dict[str, str]) -> bool:
    return str(overrides.get(str(code or "").strip().upper()) or "") in PER_SHEET_BUNDLES


#: 等同于没填的条目值：空串、空数组、空对象、JSON null（页面打开时自动保存的空明细常是 ``[]``）
_BLANK_TEXT = frozenset({"", "[]", "{}", "null"})
#: 子底稿在线编辑内容（OnlyOffice / Univer 版本）算一项分叉：内容是整份文件，不能自动并入主底稿
ONLINE_CONTENT_ITEM = "在线编辑内容"
ONLINE_CONTENT = "online_content"
STATE_LABELS[ONLINE_CONTENT] = "留在本底稿"


def _blank(value: Any) -> bool:
    return value is None or (isinstance(value, str) and value.strip() in _BLANK_TEXT)


def compare_items(sub: dict[str, tuple[Any, Any]], host: dict[str, tuple[Any, Any]]) -> list[dict[str, Any]]:
    """子底稿条目对比主底稿：空条目不算；主底稿没有的、内容不同的列出。"""
    out: list[dict[str, Any]] = []
    for item_id in sorted(sub):
        remark, conclusion = sub[item_id]
        if _blank(remark) and _blank(conclusion):
            continue
        if item_id not in host:
            state = MISSING_IN_HOST
        elif host[item_id] != (remark, conclusion):
            state = DIFFERS
        else:
            continue
        out.append({"item_id": item_id, "state": state, "label": STATE_LABELS[state]})
    return out


async def _items(db: AsyncSession, wp_id: str, only: list[str] | None = None) -> dict[str, tuple[Any, Any]]:
    sql = "SELECT item_id, remark, conclusion FROM checklist_responses WHERE wp_id = CAST(:wp AS uuid)"
    params: dict[str, Any] = {"wp": wp_id}
    if only is not None:
        if not only:
            return {}
        sql += " AND item_id = ANY(:items)"
        params["items"] = only
    return {r[0]: (r[1], r[2]) for r in (await db.execute(sa.text(sql), params)).all()}


async def _first_sheet(db: AsyncSession, project_id: UUID, wp_code: str) -> str | None:
    """子底稿打开后的第一张可编制页签名：先取与子底稿同编码的表，没有或已裁剪再按页签编码顺序取第一张未裁剪的表。"""
    from app.models.workpaper_models import WorkpaperSheetClassification as Cls
    from app.services.sheet_trim_state import try_load_sheet_trim_state
    from app.services.wp_classification_service import WpClassificationService

    names: list[str] = []
    for candidate in WpClassificationService._build_wp_code_candidates(wp_code):
        names = list((await db.execute(
            sa.select(Cls.sheet_name).where(Cls.wp_code == candidate).order_by(Cls.created_at))).scalars())
        if names:
            break
    keyed = [(sheet_trim_key(n), n) for n in names]
    keyed = [(k, n) for k, n in keyed if k and k != INDEX_KEY and is_sheet_code(k)]
    state = await try_load_sheet_trim_state(db, project_id)

    def usable(key: str) -> bool:
        return state is None or not state.is_trimmed(key)

    own = next((n for k, n in keyed if k == wp_code and usable(k)), None)
    if own:
        return own

    def order(pair: tuple[str, str]) -> tuple:
        parts = pair[0].split("-")
        return tuple(int(p) if p.isdigit() else 0 for p in parts[1:]) or (0,)

    first = next((n for k, n in sorted(keyed, key=order) if usable(k)), None)
    # 全部已裁（整张底稿已裁剪）：仍定位到子底稿自己的表，渲染器跳到已裁页签会自动显示它
    return first or next((n for k, n in keyed if k == wp_code), None) or (keyed[0][1] if keyed else None)


async def _locate_host(db: AsyncSession, wp_id: Any) -> tuple[Any, str, str | None, str | None] | None:
    """``(项目, 底稿编码, 科目编码, 主底稿 id)``；底稿不存在返回 None，不是同组件子底稿时后两项为 None。"""
    from app.services.wp_code_override_loader import load_wp_code_overrides

    row = (await db.execute(sa.text("""
        SELECT wp.project_id, wi.wp_code FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id
        WHERE wp.id = :wp AND COALESCE(wp.is_deleted, false) = false AND COALESCE(wi.is_deleted, false) = false
    """), {"wp": str(wp_id)})).first()
    if row is None:
        return None
    project_id, raw_code = row
    code = str(raw_code or "").strip().upper()
    account = account_of_table(code)
    overrides = load_wp_code_overrides()
    if (not account or account == code or not same_account_component(code, account, overrides)
            or is_per_sheet_bundle(code, overrides)):
        return project_id, code, None, None
    return project_id, code, account, await _host_id(db, project_id, account)


async def _host_id(db: AsyncSession, project_id: Any, account: str) -> str | None:
    """同项目、该科目编码、未删除、最近更新的那张底稿（与一键抽凭同一口径）。"""
    host = (await db.execute(sa.text("""
        SELECT wp.id::text FROM working_paper wp JOIN wp_index wi ON wi.id = wp.wp_index_id
        WHERE wp.project_id = :pid AND wi.wp_code = :code
          AND COALESCE(wp.is_deleted, false) = false AND COALESCE(wi.is_deleted, false) = false
        ORDER BY wp.updated_at DESC NULLS LAST LIMIT 1
    """), {"pid": str(project_id), "code": account})).first()
    return host[0] if host else None


async def _bundle_tab_host(db: AsyncSession, project_id: Any, code: str) -> tuple[str, str] | None:
    """整册子底稿 ⇒ ``(整册主底稿 id, 科目编码)``；不是整册子底稿或没有主底稿返回 None。"""
    from app.services.wp_code_override_loader import load_wp_code_overrides

    overrides = load_wp_code_overrides()
    account = account_of_table(code)
    if (not account or account == code or not is_per_sheet_bundle(code, overrides)
            or not same_account_component(code, account, overrides)):
        return None
    host_id = await _host_id(db, project_id, account)
    return (host_id, account) if host_id else None


async def host_workpaper_id(db: AsyncSession, wp_id: Any) -> UUID | None:
    """写入方用：同组件子底稿返回科目主底稿 id，其余（主底稿 / 不同组件 / 没有主底稿）原样返回；底稿不存在返回 None。

    不做分叉判定 —— 关联、值来源等自动写入一律落到主底稿（子底稿打开即转主底稿，写在子底稿上的没人看得到）。
    """
    located = await _locate_host(db, wp_id)
    if located is None:
        return None
    host_id = located[3]
    return UUID(str(host_id)) if host_id else (wp_id if isinstance(wp_id, UUID) else UUID(str(wp_id)))


async def _online_content_versions(db: AsyncSession, wp_id: str) -> int:
    """带文件产物的内容版本数（在线编辑 / 页面物化的文件，不能逐条比对、不能自动并入主底稿）。

    版本回溯（``rollback``）只记一笔「检查表恢复到某快照」、没有文件产物，数据已在条目里、按条目比对即可：四川
    D3-1 / D3-2 只有两笔回滚到空快照的版本、0 个条目，原先被当成在线编辑内容挡住不转（spec
    trim-review-pending-decisions R3）。
    """
    return int((await db.execute(sa.text(
        "SELECT count(DISTINCT v.id) FROM working_paper_content_version v "
        "JOIN working_paper_content_representation r ON r.content_version_id = v.id "
        "WHERE v.wp_id = CAST(:wp AS uuid) AND r.artifact_id IS NOT NULL"),
        {"wp": wp_id})).scalar() or 0)


async def resolve_account_host(db: AsyncSession, wp_id: UUID) -> HostInfo | None:
    """None = 底稿不存在。主底稿取同项目、同科目编码、未删除、最近更新的那张（与一键抽凭同一口径）。"""
    located = await _locate_host(db, wp_id)
    if located is None:
        return None
    project_id, code, account, host_id = located
    info = HostInfo(wp_id=str(wp_id), wp_code=code)
    if account is None:
        bundle = await _bundle_tab_host(db, project_id, code)
        if bundle:  # 整册按子底稿自己的 id 读写 ⇒ 不比对分叉
            info.host_wp_id, info.host_wp_code = bundle
            info.tab = code
            info.message = f"已打开 {bundle[1]} 整册的 {code} 页签（数据仍存在 {code} 名下）"
        return info
    if host_id is None:
        return info
    info.host_wp_id, info.host_wp_code = host_id, account
    sub_items = await _items(db, str(wp_id))
    info.divergent = compare_items(sub_items, await _items(db, host_id, sorted(sub_items)))
    versions = await _online_content_versions(db, str(wp_id))
    if versions:
        info.divergent.append({"item_id": ONLINE_CONTENT_ITEM, "state": ONLINE_CONTENT,
                               "label": f"{STATE_LABELS[ONLINE_CONTENT]}，共 {versions} 个版本"})
    if info.divergent:
        info.blocked = True
        info.message = (f"本底稿有 {len(info.divergent)} 项数据与科目主底稿 {account} 不一致（主底稿没有、内容不同或"
                        f"有在线编辑内容），暂不转到主底稿；一键刷新、一键抽凭只读写主底稿 {account}，请处理后再打开")
        return info
    info.sheet = await _first_sheet(db, project_id, code)
    info.message = f"已打开科目主底稿 {account}（同一套页签与数据）"
    return info
